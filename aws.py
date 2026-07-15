import json

import boto3

import config


def _s3_client():
    return boto3.client("s3", region_name=config.AWS_REGION)


def _sqs_client():
    return boto3.client("sqs", region_name=config.AWS_REGION)


def enqueue_send(payload):
    _sqs_client().send_message(
        QueueUrl=config.SEND_QUEUE_URL,
        MessageBody=json.dumps(payload),
    )


def extract_email_location(sqs_record):
    envelope = json.loads(sqs_record["body"])
    notification = json.loads(envelope["Message"])
    receipt = notification["receipt"]
    action = receipt["action"]

    return {
        "bucket": action["bucketName"],
        "key": action["objectKey"],
        "recipients": receipt.get("recipients") or notification["mail"].get("destination", []),
    }


def download_email(bucket, key):
    response = _s3_client().get_object(Bucket=bucket, Key=key)
    return response["Body"].read()
