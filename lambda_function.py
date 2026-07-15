import json

import aws
import mailer
from email_parser import parse_email
from main import main


def lambda_handler(event, context):
    records = event.get("Records", [])
    return main(records)


def send_handler(event, context):
    batch_item_failures = []

    for record in event.get("Records", []):
        try:
            payload = json.loads(record["body"])
            raw = aws.download_email(payload["bucket"], payload["key"])
            parsed_email = parse_email(raw)

            mailer.send_relayed_email(
                from_alias=payload["forward_from"],
                from_name=parsed_email["from_name"],
                to_email=payload["forward_to"],
                subject=parsed_email["subject"],
                text=parsed_email["text"],
                html=parsed_email["html"],
                attachments=parsed_email["attachments"],
            )
        except Exception as e:
            print(f"Failed to deliver SQS record {record.get('messageId')}: {e}")
            batch_item_failures.append({"itemIdentifier": record.get("messageId")})

    return {"batchItemFailures": batch_item_failures}


if __name__ == "__main__":
    lambda_handler({"Records": []}, None)
