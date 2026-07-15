"""Fetch raw messages from the inbound-email SQS queue and replay them through
the Lambda handler locally.

boto3's receive_message() returns capitalized keys (Body, MessageId, ...), but
the Lambda event-source format the handler expects uses lowercase keys
(body, messageId, ...). This script bridges the two so lambda_handler runs
exactly as it would in AWS.

Run with the default AWS credential chain:  python test.py
"""

import boto3

from lambda_function import lambda_handler

QUEUE_URL = (
    "https://sqs.us-west-2.amazonaws.com/147975688526/"
    "mail-dot-qualitytalentgroup-received-emails"
)
REGION = "us-west-2"


sqs = boto3.client("sqs", region_name=REGION)


def fetch_messages():
    # Note: the IAM user cannot call sqs:GetQueueAttributes, so we only
    # receive_message() here and never inspect queue attributes.
    # VisibilityTimeout must exceed the full processing time (S3 download +
    # DB lookup + SendGrid send) so the receipt handle is still valid when we
    # delete successful messages below.
    response = sqs.receive_message(
        QueueUrl=QUEUE_URL,
        MaxNumberOfMessages=10,
        WaitTimeSeconds=5,
        VisibilityTimeout=120,
        MessageAttributeNames=["All"],
        AttributeNames=["All"],
    )
    return response.get("Messages", [])


def to_lambda_record(message):
    """Translate a boto3 receive_message item into an SQS event-source record."""
    return {
        "messageId": message["MessageId"],
        "receiptHandle": message["ReceiptHandle"],
        "body": message["Body"],
        "attributes": message.get("Attributes", {}),
        "messageAttributes": message.get("MessageAttributes", {}),
        "eventSource": "aws:sqs",
        "eventSourceARN": "arn:aws:sqs:us-west-2:147975688526:"
        "mail-dot-qualitytalentgroup-received-emails",
        "awsRegion": REGION,
    }


def main():
    messages = fetch_messages()
    print(f"Fetched {len(messages)} message(s) from the queue.")
    if not messages:
        return

    # for message in messages:
    #     print("-" * 40)
    #     print("MessageId:    ", message["MessageId"])
    #     print("ReceiptHandle:", message["ReceiptHandle"])
    #     print("Raw Body:     ", message["Body"])

    records = [to_lambda_record(m) for m in messages]
    event = {"Records": records}

    result = lambda_handler(event, None)

    # Emulate the Lambda event source mapping: with "report batch item
    # failures" enabled, every message NOT reported in batchItemFailures is
    # deleted, while failures reappear after the visibility timeout for retry.
    failed = {f["itemIdentifier"] for f in result.get("batchItemFailures", [])}
    to_delete = [
        {"Id": r["messageId"], "ReceiptHandle": r["receiptHandle"]}
        for r in records
        if r["messageId"] not in failed
    ]
    if to_delete:
        sqs.delete_message_batch(QueueUrl=QUEUE_URL, Entries=to_delete)

    print(f"Deleted {len(to_delete)} message(s), left {len(failed)} failure(s) for retry.")


if __name__ == "__main__":
    main()
