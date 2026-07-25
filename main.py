import aws
import config
import mailer
from db_util import DatabaseError, run_query
from email_parser import parse_email
from helpers import (
    dedupe_recipients,
    find_contact_by_reverse,
    find_mailbox,
    get_or_create_contact,
    is_authorized_mailbox,
    is_relay_domain,
    is_trusted_internal_hop,
    rewrite_forward_participants,
    rewrite_reply_participants,
    translate_message_ids,
)
from sql_queries import INSERT_MESSAGE_ID_QUERY


def perform_checks(record_data, parsed_email_data, incoming_from, message_id):
    # bucket = record_data["bucket"]
    key = record_data["key"]

    if not incoming_from:
        return "no_mapping"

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

    # Our own alias->alias hops legitimately break DMARC/SPF alignment (From is
    # rewritten to the relay domain). Trust them only when they carry a valid
    # signature we minted; external mail can never forge this.
    internal_hop = is_trusted_internal_hop(
        parsed_email_data.get("relay_id"), parsed_email_data.get("relay_signature")
    )

    if (
        not internal_hop
        and record_data.get("dmarc_verdict") == "FAIL"
        and (record_data.get("dmarc_policy") in config.DMARC_ENFORCED_POLICIES)
    ):
        # aws.quarantine_email(bucket, key)
        print(f"DMARC FAIL (policy={record_data.get('dmarc_policy')}), dropping {key}")
        return "dmarc_fail"

    if (
        not internal_hop
        and record_data.get("spf_verdict") == "FAIL"
        and record_data.get("dkim_verdict") == "FAIL"
    ):
        # aws.quarantine_email(bucket, key)
        print(f"SPF and DKIM FAIL, quarantined {key}")
        return "auth_fail"

    if record_data.get("spam_verdict") == "FAIL" and config.SPAM_ACTION == "drop":
        print(f"Spam verdict FAIL, dropping {key}")
        return "spam"

    return None


def _threading(parsed_email_data):
    return (
        translate_message_ids(parsed_email_data["in_reply_to"]),
        translate_message_ids(parsed_email_data["references"]),
    )


def _store_message_id(original_id, relay_msg_id):
    if original_id:
        run_query(INSERT_MESSAGE_ID_QUERY, params=(original_id, relay_msg_id))


def handle_forward(alias, alias_mailbox, parsed, out_hops):
    """Inbound mail addressed to a relay alias: deliver to the owner's mailbox.

    The sender becomes a Contact of the alias (From rewritten to its reverse
    alias); every other To/Cc party becomes its own reverse alias so the owner
    can reply to anyone on the thread.
    """
    from_reverse = get_or_create_contact(alias, parsed["from_email"])

    to_header = rewrite_forward_participants(
        alias, alias_mailbox, parsed["to"], config.MAX_HEADER_RECIPIENTS
    )
    cc_header = rewrite_forward_participants(
        alias, alias_mailbox, parsed["cc"], config.MAX_HEADER_RECIPIENTS
    )

    in_reply_to, references = _threading(parsed)
    relay_msg_id = mailer.send_relayed_email(
        forward_from=from_reverse,
        from_name=parsed["from_name"],
        forward_to=alias_mailbox,
        to_header=to_header,
        cc_header=cc_header,
        subject=parsed["subject"],
        text=parsed["text"],
        html=parsed["html"],
        attachments=parsed["attachments"],
        in_reply_to=in_reply_to,
        references=references,
        relay_hops=out_hops,
        envelope_to=alias,
    )
    _store_message_id(parsed["message_id"], relay_msg_id)
    print(f"Forwarded {alias} -> {alias_mailbox} as {from_reverse}")
    return True


def handle_reply(reverse_alias, contact, parsed, incoming_from, out_hops):
    """Inbound mail addressed to a reverse alias: the alias owner is replying.

    Recovers (alias, target) from the Contact, authorizes the sender as a
    mailbox of the alias, then sends as the alias to the target's address.
    Reverse aliases in To/Cc are swapped back to the addresses they mask.
    """
    alias, target = contact

    if not is_authorized_mailbox(alias, incoming_from):
        print(f"Unauthorized reply as {alias} from {incoming_from}, dropping")
        return False

    to_header = rewrite_reply_participants(alias, parsed["to"])
    cc_header = rewrite_reply_participants(alias, parsed["cc"])

    present = {a.lower() for _, a in to_header} | {a.lower() for _, a in cc_header}
    if target.lower() not in present:
        to_header = to_header + [("", target)]

    in_reply_to, references = _threading(parsed)
    relay_msg_id = mailer.send_relayed_email(
        forward_from=alias,
        from_name=parsed["from_name"],
        forward_to=target,
        to_header=to_header,
        cc_header=cc_header,
        subject=parsed["subject"],
        text=parsed["text"],
        html=parsed["html"],
        attachments=parsed["attachments"],
        in_reply_to=in_reply_to,
        references=references,
        relay_hops=out_hops,
        envelope_to=reverse_alias,
    )
    _store_message_id(parsed["message_id"], relay_msg_id)
    print(f"Replied as {alias} -> {target} (via {reverse_alias})")
    return True


def process_email(record_data):
    raw_email_data = aws.download_email(record_data["bucket"], record_data["key"])
    parsed = parse_email(raw_email_data)

    message_id = parsed["message_id"]
    incoming_from = (parsed["from_email"] or "").strip().lower()

    rejection_reason = perform_checks(record_data, parsed, incoming_from, message_id)
    if rejection_reason:
        return rejection_reason

    out_hops = parsed["relay_hops"] + 1
    relay_recipients = [
        address
        for address in dedupe_recipients(record_data.get("recipients"))
        if is_relay_domain(address)
    ]
    if not relay_recipients:
        return "no_mapping"

    handled = False
    for recipient in relay_recipients:
        try:
            contact = find_contact_by_reverse(recipient)
            if contact:
                handled |= handle_reply(
                    recipient, contact, parsed, incoming_from, out_hops
                )
                continue

            mailbox = find_mailbox(recipient)
            if mailbox:
                handled |= handle_forward(recipient, mailbox, parsed, out_hops)
                continue

            print(f"Unknown relay recipient {recipient}, dropping")
        except DatabaseError:
            raise
        except Exception as e:
            print(f"Failed to handle recipient {recipient}: {e}")

    return "forwarded" if handled else "no_mapping"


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
