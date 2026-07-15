from main import main


# NOTE: reserved concurrency = 1, so a single Lambda instance pulls from SQS at a time. No parallel invocations, so concurrency is not a concern here.
def lambda_handler(event, context):
    records = event.get("Records", [])
    return main(records)


if __name__ == "__main__":
    lambda_handler({"Records": []}, None)
