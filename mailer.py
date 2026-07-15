import base64

from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import (
    Attachment,
    Bcc,
    Cc,
    Disposition,
    Email,
    FileContent,
    FileName,
    FileType,
    Mail,
    ReplyTo,
    To,
)

import config


def _build_attachments(attachments: list[dict]) -> list[Attachment]:
    built = []
    for item in attachments:
        content = item.get("content") or b""
        if not content:
            continue
        attachment = Attachment(
            FileContent(base64.b64encode(content).decode("ascii")),
            FileName(item.get("filename") or "attachment"),
            FileType(item.get("content_type") or "application/octet-stream"),
            Disposition("inline" if item.get("inline") else "attachment"),
        )
        if item.get("inline") and item.get("content_id"):
            attachment.content_id = item["content_id"]
        built.append(attachment)
    return built


def send_relayed_email(
    *,
    from_alias: str,
    from_name: str,
    to_email: str,
    subject: str,
    text: str,
    html: str,
    cc_emails: list[str] | None = None,
    bcc_emails: list[str] | None = None,
    attachments: list[dict] | None = None,
) -> int:
    message = Mail(
        from_email=Email(from_alias, from_name or None),
        to_emails=To(to_email),
        subject=subject or "(no subject)",
        plain_text_content=text or None,
        html_content=html or None,
    )
    message.reply_to = ReplyTo(from_alias)

    cc_seen = set()
    for cc_email in cc_emails or []:
        if cc_email and cc_email != to_email:
            message.add_cc(Cc(cc_email))
            cc_seen.add(cc_email)

    for bcc_email in bcc_emails or []:
        if bcc_email and bcc_email != to_email and bcc_email not in cc_seen:
            message.add_bcc(Bcc(bcc_email))

    for attachment in _build_attachments(attachments or []):
        message.add_attachment(attachment)

    client = SendGridAPIClient(config.SENDGRID_API_KEY)
    response = client.send(message)
    if response.status_code >= 300:
        raise RuntimeError(
            f"SendGrid rejected the message: {response.status_code} {response.body}"
        )
    return response.status_code
