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

# Relay
RELAY_DOMAIN = os.getenv("RELAY_DOMAIN", "mail.qualitytalentgroup.com")

# SQS queue consumed by the send lambda (lambda_function.send_handler)
SEND_QUEUE_URL = os.getenv("SEND_QUEUE_URL", "")

# SendGrid
SENDGRID_API_KEY = os.getenv("SENDGRID_API_KEY", "")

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
