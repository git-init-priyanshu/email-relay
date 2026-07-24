import aws
import config
from db_util import DatabaseError, run_query, run_transaction
from email_parser import parse_email
from helpers import (
    build_alias_lookup,
    compose_headers,
    dedupe_recipients,
    mint_sender_alias,
    translate_message_ids,
)
import mailer
from sql_queries import (
    FIND_ACTUAL_BY_RELAY_QUERY,
    FIND_RELAY_BY_ACTUAL_QUERY,
    FIND_ROUTE_QUERY,
    INSERT_MESSAGE_ID_QUERY,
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


def resolve_route(incoming_from, incoming_to, forward_from):
    rows = run_query(
        FIND_ROUTE_QUERY,
        params=(incoming_from.lower(), incoming_to.lower()),
        fetch=True,
    )
    if rows:
        return rows[0]  # (forward_from, forward_to)

    # New conversation
    forward_to = resolve_actual_recipient(incoming_to)
    if not forward_to:
        raise RuntimeError(f"No relay mapping for recipient {incoming_to}")

    run_transaction(
        [
            # Forward route: this message's sender/recipient to their forwarding pair.
            (
                INSERT_ROUTE_QUERY,
                (
                    incoming_from.lower(),
                    incoming_to.lower(),
                    forward_from.lower(),
                    forward_to.lower(),
                ),
            ),
            # Reverse route: the recipient's reply is this forward route swapped.
            (
                INSERT_ROUTE_QUERY,
                (
                    forward_to.lower(),
                    forward_from.lower(),
                    incoming_to.lower(),
                    incoming_from.lower(),
                ),
            ),
        ]
    )
    return (forward_from, forward_to)


def forward_to_recipients(
    incoming_tos,
    incoming_from,
    forward_from,
    parsed_email_data,
    alias_lookup,
    in_reply_to,
    references,
    out_hops,
    message_id,
):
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

        if forward_to.lower() == incoming_from.lower():
            print(f"Self-send skipped for {incoming_to}")
            continue

        to_header, cc_header = compose_headers(
            parsed_email_data, alias_lookup, incoming_to, forward_from, forward_to
        )

        relay_msg_id = mailer.send_relayed_email(
            forward_from=route_from,
            from_name=parsed_email_data["from_name"],
            forward_to=forward_to,
            to_header=to_header,
            cc_header=cc_header,
            subject=parsed_email_data["subject"],
            text=parsed_email_data["text"],
            html=parsed_email_data["html"],
            attachments=parsed_email_data["attachments"],
            in_reply_to=in_reply_to,
            references=references,
            relay_hops=out_hops,
            envelope_to=incoming_to,
        )
        forwarded = True

        if message_id:
            run_query(INSERT_MESSAGE_ID_QUERY, params=(message_id, relay_msg_id))

    return "forwarded" if forwarded else "no_mapping"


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


def perform_checks(record_data, parsed_email_data, incoming_from, message_id):
    bucket = record_data["bucket"]
    key = record_data["key"]

    if not incoming_from:
        return "no_mapping"

    if incoming_from.endswith("@" + config.RELAY_DOMAIN.lower()):
        print(f"Sender {incoming_from} on relay domain, not relaying {key}")
        return "relay_domain_sender"

    # Envelope recipients (SES RCPT TO) are the only routing input.
    if not record_data.get("recipients"):
        print(f"No envelope recipients for {key}")
        return "no_envelope"

    if parsed_email_data["relay_hops"] >= config.MAX_RELAY_HOPS:
        print(
            f"Loop detected (hops={parsed_email_data['relay_hops']}) msgid={message_id} key={key}"
        )
        return "loop_detected"

    if record_data.get("virus_verdict") == "FAIL":
        print(f"Virus verdict FAIL, dropping {key}")
        return "virus"

    if record_data.get("dmarc_verdict") == "FAIL":
        aws.quarantine_email(bucket, key)
        print(f"DMARC FAIL, quarantined {key}")
        return "dmarc_fail"

    if (
        record_data.get("spf_verdict") == "FAIL"
        and record_data.get("dkim_verdict") == "FAIL"
    ):
        aws.quarantine_email(bucket, key)
        print(f"SPF and DKIM FAIL, quarantined {key}")
        return "auth_fail"

    if record_data.get("spam_verdict") == "FAIL" and config.SPAM_ACTION == "drop":
        print(f"Spam verdict FAIL, dropping {key}")
        return "spam"

    return None


def process_email(record_data):
    raw_email_data = aws.download_email(record_data["bucket"], record_data["key"])
    parsed_email_data = parse_email(raw_email_data)

    message_id = parsed_email_data["message_id"]
    incoming_from = (parsed_email_data["from_email"] or "").strip().lower()

    rejection_reason = perform_checks(
        record_data, parsed_email_data, incoming_from, message_id
    )
    if rejection_reason:
        return rejection_reason

    envelope = record_data.get("recipients")

    # Skipping non-relay envelope recipient because they alreay received email from sender
    incoming_tos = []
    for address in dedupe_recipients(envelope):
        if address.lower().endswith("@" + config.RELAY_DOMAIN.lower()):
            incoming_tos.append(address)
    if not incoming_tos:
        return "no_mapping"

    forward_from = resolve_sender_alias(incoming_from, parsed_email_data["from_name"])

    alias_lookup = build_alias_lookup(
        [addr for _, addr in parsed_email_data["to"] + parsed_email_data["cc"]]
    )
    in_reply_to = translate_message_ids(parsed_email_data["in_reply_to"])
    references = translate_message_ids(parsed_email_data["references"])
    out_hops = parsed_email_data["relay_hops"] + 1

    return forward_to_recipients(
        incoming_tos,
        incoming_from,
        forward_from,
        parsed_email_data,
        alias_lookup,
        in_reply_to,
        references,
        out_hops,
        message_id,
    )


def process_record(sqs_record):
    record_data = aws.extract_email_location(sqs_record)
    process_email(record_data)


def main(records):
    batch_item_failures = []

    for record in records:
        try:
            process_record(record)
        except Exception as e:
            print(f"Failed to process SQS record {record.get('messageId')}: {e}")
            batch_item_failures.append({"itemIdentifier": record.get("messageId")})

    # SQS partial batch response: Lambda retries only these message IDs,
    # leaving successfully processed records off the queue.
    return {"batchItemFailures": batch_item_failures}
