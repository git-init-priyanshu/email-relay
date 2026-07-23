import smtplib
import uuid
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

import boto3

import config


def _ses_client():
    return boto3.client("ses", region_name=config.AWS_REGION)


def _format_list(participants: list[tuple[str, str]]) -> str:
    return ", ".join(
        formataddr((name or "", addr)) for name, addr in participants if addr
    )


def _attach(message: EmailMessage, attachments: list[dict]) -> None:
    for item in attachments:
        content = item.get("content") or b""
        if not content:
            continue
        maintype, _, subtype = (
            item.get("content_type") or "application/octet-stream"
        ).partition("/")
        message.add_attachment(
            content,
            maintype=maintype or "application",
            subtype=subtype or "octet-stream",
            filename=item.get("filename") or "attachment",
        )
        part = list(message.iter_attachments())[-1]
        if item.get("inline"):
            part.replace_header("Content-Disposition", "inline")
            if item.get("content_id"):
                part["Content-ID"] = f"<{item['content_id']}>"


def build_raw_message(
    *,
    from_name: str,
    forward_from: str,
    to_header: list[tuple[str, str]],
    cc_header: list[tuple[str, str]],
    subject: str,
    text: str,
    html: str,
    attachments: list[dict] | None = None,
    in_reply_to: str | None = None,
    references: str | None = None,
    relay_hops: int = 0,
    envelope_to: str | None = None,
    relay_id: str | None = None,
    relay_message_id: str | None = None,
) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((from_name or "", forward_from))
    message["Reply-To"] = forward_from
    message["Subject"] = subject or "(no subject)"
    message["To"] = _format_list(to_header)
    if cc_header:
        message["Cc"] = _format_list(cc_header)

    message["Message-ID"] = relay_message_id or make_msgid(domain=config.RELAY_DOMAIN)
    if in_reply_to:
        message["In-Reply-To"] = in_reply_to
    if references:
        message["References"] = references

    message["X-Relay-Id"] = relay_id or str(uuid.uuid4())
    message["X-Relay-Hops"] = str(relay_hops)
    if envelope_to:
        message["X-Relay-Envelope-To"] = envelope_to
    if config.SES_CONFIGURATION_SET:
        message["X-SES-CONFIGURATION-SET"] = config.SES_CONFIGURATION_SET

    message.set_content(text or "")
    if html:
        message.add_alternative(html, subtype="html")

    _attach(message, attachments or [])
    return message


def _send_via_ses(message, forward_from, forward_to, ses_client=None):
    """Deliver through SES SendRawEmail. Envelope = Destinations, headers = MIME."""
    client = ses_client or _ses_client()
    client.send_raw_email(
        Source=forward_from,
        Destinations=[forward_to],
        RawMessage={"Data": message.as_bytes()},
    )


def _send_via_sendgrid(message, forward_from, forward_to):
    """Deliver through SendGrid SMTP relay. RCPT TO = envelope, headers = MIME."""
    with smtplib.SMTP(config.SENDGRID_SMTP_HOST, config.SENDGRID_SMTP_PORT) as smtp:
        smtp.starttls()
        smtp.login("apikey", config.SENDGRID_API_KEY)
        smtp.sendmail(forward_from, [forward_to], message.as_bytes())


def send_relayed_email(
    *,
    forward_from: str,
    from_name: str,
    forward_to: str,
    to_header: list[tuple[str, str]],
    cc_header: list[tuple[str, str]],
    subject: str,
    text: str,
    html: str,
    attachments: list[dict] | None = None,
    in_reply_to: str | None = None,
    references: str | None = None,
    relay_hops: int = 0,
    envelope_to: str | None = None,
    ses_client=None,
) -> str:
    relay_message_id = make_msgid(domain=config.RELAY_DOMAIN)
    message = build_raw_message(
        from_name=from_name,
        forward_from=forward_from,
        to_header=to_header,
        cc_header=cc_header,
        subject=subject,
        text=text,
        html=html,
        attachments=attachments,
        in_reply_to=in_reply_to,
        references=references,
        relay_hops=relay_hops,
        envelope_to=envelope_to,
        relay_message_id=relay_message_id,
    )

    print("from, to, to_header, cc_header")
    print(forward_from, forward_to, to_header, cc_header)

    if config.EMAIL_BACKEND == "sendgrid":
        _send_via_sendgrid(message, forward_from, forward_to)
    else:
        _send_via_ses(message, forward_from, forward_to, ses_client=ses_client)

    print(f"Relayed to {forward_to} as {forward_from} (msgid {relay_message_id})")
    return relay_message_id
