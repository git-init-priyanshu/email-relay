import os

from dotenv import load_dotenv

load_dotenv()


# AWS
AWS_REGION = os.getenv("AWS_REGION", "us-west-2")
S3_BUCKET = os.getenv("S3_BUCKET", "ontimehire")
S3_PREFIX = os.getenv("S3_PREFIX", "ses/")
QUARANTINE_PREFIX = os.getenv("QUARANTINE_PREFIX", "quarantine/")

# SES delivery
SES_CONFIGURATION_SET = os.getenv("SES_CONFIGURATION_SET", "")

# SendGrid SMTP relay (used when EMAIL_BACKEND == "sendgrid")
SENDGRID_API_KEY = os.getenv("SENDGRID_API_KEY", "")
SENDGRID_SMTP_HOST = os.getenv("SENDGRID_SMTP_HOST", "smtp.sendgrid.net")
SENDGRID_SMTP_PORT = int(os.getenv("SENDGRID_SMTP_PORT", "587"))

# Relay
RELAY_DOMAIN = os.getenv("RELAY_DOMAIN", "mail.qualitytalentgroup.com")

# Secret used to HMAC-sign our own relayed hops (X-Relay-Signature). Lets the
# relay recognise its own alias->alias hops and skip the DMARC/auth quarantine
# that forwarding legitimately breaks. Empty disables the bypass entirely, so an
# unsigned message can never spoof its way past DMARC.
RELAY_SECRET = os.getenv("RELAY_SECRET", "")

# Maximum To+Cc participants placed on a masked copy before we collapse the
# header down to just the recipient and the sender.
MAX_HEADER_RECIPIENTS = int(os.getenv("MAX_HEADER_RECIPIENTS", "20"))

# Drop a message once it has been relayed this many times (loop guard). Must be
# >= 2: a candidate-to-candidate reply relays twice (alias -> alias -> mailbox).
MAX_RELAY_HOPS = int(os.getenv("MAX_RELAY_HOPS", "3"))

# What to do with messages SES flags as spam: "drop" or "relay".
SPAM_ACTION = os.getenv("SPAM_ACTION", "drop")

# Quarantine a DMARC FAIL only when the From domain's published policy is one of
# these. p=none (monitoring) is delivered, matching normal MTA behaviour.
DMARC_ENFORCED_POLICIES = {
    p.strip().lower()
    for p in os.getenv("DMARC_ENFORCED_POLICIES", "quarantine,reject").split(",")
    if p.strip()
}

# Email relay provisioning API (mints a relay alias for an unmapped sender)
EMAIL_RELAY_API_URL = os.getenv(
    "EMAIL_RELAY_API_URL", "http://localhost:8000/email-relay/get/"
)
EMAIL_RELAY_API_KEY = os.getenv("EMAIL_RELAY_API_KEY", "")

# Database
DB_HOST = os.getenv("DB_HOST")
DB_NAME = os.getenv("DB_NAME")
DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")
DB_PORT = os.getenv("DB_PORT", "5432")
