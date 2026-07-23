import os

from dotenv import load_dotenv

load_dotenv()


def _require(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


# AWS
AWS_REGION = os.getenv("AWS_REGION", "us-west-2")
S3_BUCKET = os.getenv("S3_BUCKET", "ontimehire")
S3_PREFIX = os.getenv("S3_PREFIX", "ses/")
QUARANTINE_PREFIX = os.getenv("QUARANTINE_PREFIX", "quarantine/")

# Delivery backend: "ses" or "sendgrid".
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "sendgrid")

# SES delivery
SES_CONFIGURATION_SET = os.getenv("SES_CONFIGURATION_SET", "")

# SendGrid SMTP relay (used when EMAIL_BACKEND == "sendgrid")
SENDGRID_API_KEY = os.getenv("SENDGRID_API_KEY", "")
SENDGRID_SMTP_HOST = os.getenv("SENDGRID_SMTP_HOST", "smtp.sendgrid.net")
SENDGRID_SMTP_PORT = int(os.getenv("SENDGRID_SMTP_PORT", "587"))

# Relay
RELAY_DOMAIN = os.getenv("RELAY_DOMAIN", "mail.qualitytalentgroup.com")

# Maximum To+Cc participants placed on a masked copy before we collapse the
# header down to just the recipient and the sender.
MAX_HEADER_RECIPIENTS = int(os.getenv("MAX_HEADER_RECIPIENTS", "20"))

# Drop a message once it has been relayed this many times (loop guard).
MAX_RELAY_HOPS = int(os.getenv("MAX_RELAY_HOPS", "2"))

# What to do with messages SES flags as spam: "drop" or "relay".
SPAM_ACTION = os.getenv("SPAM_ACTION", "drop")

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
