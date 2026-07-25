from email import message_from_bytes, policy
from email.utils import getaddresses


def _body(message, subtype):
    part = message.get_body(preferencelist=(subtype,))
    return part.get_content() if part else ""


def _pairs(message, header_name):
    """Return [(display_name, address), ...] for a recipient header.

    E.g. `To: Alice Boss <alice@x.com>, bob@y.com`
    becomes `[("Alice Boss", "alice@x.com"), ("", "bob@y.com")]`.
    """
    raw = [str(header) for header in message.get_all(header_name, [])]
    return [(name, addr) for name, addr in getaddresses(raw) if addr]


def _hops(value):
    try:
        return int((value or "0").strip())
    except (TypeError, ValueError):
        return 0


def parse_email(raw_bytes):
    message = message_from_bytes(raw_bytes, policy=policy.default)

    message_id = (message.get("Message-ID") or "").strip() or None
    from_header = message["From"]
    subject = message.get("Subject", "")
    in_reply_to = (message.get("In-Reply-To") or "").strip() or None
    references = (message.get("References") or "").strip() or None
    relay_id = (message.get("X-Relay-Id") or "").strip() or None
    relay_signature = (message.get("X-Relay-Signature") or "").strip() or None
    relay_hops = _hops(message.get("X-Relay-Hops"))

    sender = from_header.addresses[0] if from_header and from_header.addresses else None
    from_name = sender.display_name if sender else ""
    from_email = sender.addr_spec if sender else ""

    attachments = []
    for msg in message.iter_attachments():
        content = msg.get_payload(decode=True) or b""
        if not content:
            continue
        attachments.append(
            {
                "filename": msg.get_filename() or "attachment",
                "content_type": msg.get_content_type(),
                "content": content,
                "content_id": (msg.get("Content-ID") or "").strip("<>") or None,
                "inline": msg.get_content_disposition() == "inline",
            }
        )

    return {
        "from_name": from_name,
        "from_email": from_email,
        "to": _pairs(message, "To"),
        "cc": _pairs(message, "Cc"),
        "subject": subject,
        "text": _body(message, "plain"),
        "html": _body(message, "html"),
        "attachments": attachments,
        "message_id": message_id,
        "in_reply_to": in_reply_to,
        "references": references,
        "relay_id": relay_id,
        "relay_signature": relay_signature,
        "relay_hops": relay_hops,
    }
