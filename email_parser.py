from email import message_from_bytes, policy


def _body(message, subtype):
    part = message.get_body(preferencelist=(subtype,))
    return part.get_content() if part else ""


def parse_email(raw_bytes):
    message = message_from_bytes(raw_bytes, policy=policy.default)

    from_header = message["From"]
    sender = from_header.addresses[0] if from_header and from_header.addresses else None
    from_name = sender.display_name if sender else ""
    from_email = sender.addr_spec if sender else ""
    to_and_cc = message.get_all("To", []) + message.get_all("Cc", [])
    recipients = []
    for header in to_and_cc:
        for address in header.addresses:
            if address.addr_spec:
                recipients.append(address.addr_spec)

    attachments = []
    for msg in message.iter_attachments():
        content = msg.get_payload(decode=True) or ""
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
        "recipients": recipients,
        "subject": message.get("Subject", ""),
        "text": _body(message, "plain"),
        "html": _body(message, "html"),
        "attachments": attachments,
    }
