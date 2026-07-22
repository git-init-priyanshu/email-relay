import requests

import aws
import config
from db_util import DatabaseError, run_query, run_transaction
from email_parser import parse_email
import mailer
from sql_queries import (
    FIND_ACTUAL_BY_RELAY_QUERY,
    FIND_RELAY_BY_ACTUAL_QUERY,
    FIND_ROUTE_QUERY,
    INSERT_ROUTE_QUERY,
)


def resolve_actual_recipient(relay_email):
    normalized = (relay_email or "").strip().lower()
    if not normalized:
        return None

    rows = run_query(FIND_ACTUAL_BY_RELAY_QUERY, params=([normalized],), fetch=True)
    if not rows:
        return None
    return rows[0][1]  # actual_email


def mint_sender_alias(from_email, from_name):
    response = requests.post(
        config.EMAIL_RELAY_API_URL,
        json={
            "name": from_name or "",
            "email": from_email,
            "force": True,
        },
        headers={"X-Relay-Api-Key": config.EMAIL_RELAY_API_KEY},
        timeout=10,
    )
    response.raise_for_status()
    return response.json()["relay_email"]


def resolve_sender_alias(incoming_from, from_name):
    rows = run_query(
        FIND_RELAY_BY_ACTUAL_QUERY,
        params=(incoming_from.lower(),),
        fetch=True,
    )
    if rows:
        return rows[0][0]  # relay_email

    forward_from = mint_sender_alias(incoming_from, from_name)
    if not forward_from:
        raise RuntimeError(f"Could not mint relay alias for sender {incoming_from}")
    return forward_from


def resolve_route(incoming_from, incoming_to, forward_from):
    rows = run_query(
        FIND_ROUTE_QUERY,
        params=(incoming_from.lower(), incoming_to.lower()),
        fetch=True,
    )
    if rows:
        return rows[0]  # (forward_from, forward_to)

    forward_to = resolve_actual_recipient(incoming_to)
    if not forward_to:
        raise RuntimeError(f"No relay mapping for recipient {incoming_to}")

    # TODO: concurrent inserts with differently-cased incoming_from/incoming_to
    # can both pass the lookup above and each insert their own row, since
    # ON CONFLICT (incoming_from, incoming_to) is case-sensitive while lookups
    # are lower()-based. Normalize case before insert or add a lower() unique index.
    run_transaction(
        [
            # Forward route: this message's sender/recipient to their forwarding pair.
            (
                INSERT_ROUTE_QUERY,
                (incoming_from, incoming_to, forward_from, forward_to),
            ),
            # Reverse route: the recipient's reply is this forward route swapped.
            (
                INSERT_ROUTE_QUERY,
                (forward_to, forward_from, incoming_to, incoming_from),
            ),
        ]
    )
    return (forward_from, forward_to)


def dedupe_recipients(recipients):
    seen = set()
    deduped = []
    for recipient in recipients:
        address = (recipient or "").strip()
        if address and address.lower() not in seen:
            seen.add(address.lower())
            deduped.append(address)
    return deduped


def process_email(location):
    bucket = location["bucket"]
    key = location["key"]

    raw = aws.download_email(bucket, key)
    parsed_email = parse_email(raw)
    print(parsed_email["from_email"], parsed_email["recipients"])

    incoming_from = (parsed_email["from_email"] or "").strip()
    # Envelope recipients (from SES) are authoritative; fall back to header addresses.
    recipients = location.get("recipients") or parsed_email["recipients"]
    incoming_tos = dedupe_recipients(recipients)
    if not incoming_from or not incoming_tos:
        return "no_mapping"

    forward_from = resolve_sender_alias(incoming_from, parsed_email["from_name"]) # Gets aliased email of from

    forwarded = False
    for incoming_to in incoming_tos:
        try:
            route_from, forward_to = resolve_route(
                incoming_from, incoming_to, forward_from
            )
        except DatabaseError:
            raise
        except Exception as e:
            print(f"No mapping for {incoming_from} -> {incoming_to}: {e}")
            continue

        try:
            mailer.send_relayed_email(
                from_alias=route_from,
                from_name=parsed_email["from_name"],
                to_email=forward_to,
                subject=parsed_email["subject"],
                text=parsed_email["text"],
                html=parsed_email["html"],
                cc_emails=parsed_email["cc"],
                bcc_emails=parsed_email["bcc"],
                attachments=parsed_email["attachments"],
            )
            forwarded = True
        except Exception as e:
            print(f"Failed to enqueue delivery to {forward_to}: {e}")

    return "forwarded" if forwarded else "no_mapping"


def process_record(sqs_record):
    location = aws.extract_email_location(sqs_record)
    process_email(location)


def main(records):
    batch_item_failures = []

    for record in records:
        try:
            process_record(record)
        except Exception as e:
            print(f"Failed to process SQS record {record.get('messageId')}: {e}")
            batch_item_failures.append({"itemIdentifier": record.get("messageId")})

    return {"batchItemFailures": batch_item_failures}
