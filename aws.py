import json

import boto3

import config


def _s3_client():
    return boto3.client("s3", region_name=config.AWS_REGION)


def _verdict(receipt, key):
    """SES receipt verdict status, tolerant of missing keys (missing -> GRAY)."""
    verdict = receipt.get(key) or {}
    return (verdict.get("status") or "GRAY").upper()


def extract_email_location(sqs_record):
    notifications_wrapper = json.loads(sqs_record["body"])
    notification = json.loads(notifications_wrapper["Message"])
    receipt = notification["receipt"]
    action = receipt["action"]

    return {
        "bucket": action["bucketName"],  # S3 bucket name
        "key": action["objectKey"],  # S3 object key
        "recipients": receipt.get("recipients"),
        # DMARC policy the From domain published (none/quarantine/reject). Only
        # enforce a DMARC FAIL when the owner asked for it; p=none means monitor.
        "dmarc_policy": (receipt.get("dmarcPolicy") or "").strip().lower() or None,
        # SES auth/content checks; PASS/FAIL/GRAY, GRAY when not evaluated.
        "spf_verdict": _verdict(
            receipt, "spfVerdict"
        ),  # Sending server IP authorized for envelope domain
        "dkim_verdict": _verdict(
            receipt, "dkimVerdict"
        ),  # Cryptographic signature valid, survives forwarding
        "dmarc_verdict": _verdict(
            receipt, "dmarcVerdict"
        ),  # SPF/DKIM aligned with From domain; anti-spoof
        "spam_verdict": _verdict(
            receipt, "spamVerdict"
        ),  # SES spam scoring, content heuristics
        "virus_verdict": _verdict(
            receipt, "virusVerdict"
        ),  # SES malware scan of attachments/body
    }


def download_email(bucket, key):
    response = _s3_client().get_object(Bucket=bucket, Key=key)
    return response["Body"].read()


def quarantine_email(bucket, key):
    """Copy the raw object under the quarantine prefix and return the new key."""
    prefix = config.QUARANTINE_PREFIX
    dest_key = f"{prefix}{key}" if not key.startswith(prefix) else key
    _s3_client().copy_object(
        Bucket=bucket,
        CopySource={"Bucket": bucket, "Key": key},
        Key=dest_key,
    )
    return dest_key
