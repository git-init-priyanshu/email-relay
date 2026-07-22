import json

import boto3

import config


def _s3_client():
    return boto3.client("s3", region_name=config.AWS_REGION)


def extract_email_location(sqs_record):
    envelope = json.loads(sqs_record["body"])
    notification = json.loads(envelope["Message"])
    receipt = notification["receipt"]
    action = receipt["action"]

    # TODO: receipt carries spfVerdict/dkimVerdict/spamVerdict/virusVerdict;
    # we discard them. Drop or quarantine messages that fail these checks
    # instead of relaying/minting aliases for forged senders.
    return {
        "bucket": action["bucketName"],
        "key": action["objectKey"],
        "recipients": receipt.get("recipients") or notification["mail"].get("destination", []),
    }


def download_email(bucket, key):
    response = _s3_client().get_object(Bucket=bucket, Key=key)
    return response["Body"].read()
