# Email Relay

Two-way masked email relay for OnTimeHire. Employers and candidates communicate
without ever seeing each other's real address, and replies route back through the
relay in both directions.

## How it works

```
Employer/Candidate
      │  sends to  <alias>@mail.qualitytalentgroup.com
      ▼
Amazon SES (receipt rule on mail.qualitytalentgroup.com)
      │  stores raw MIME
      ▼
S3  s3://ontimehire/ses/<key>
      │  notification
      ▼
SQS  mail-dot-qualitytalentgroup-received-emails
      │  event source mapping
      ▼
Lambda (lambda_function.lambda_handler)
      │  1. locate object in S3, download raw email
      │  2. parse From / recipients / body / attachments
      │  3. To relay alias -> sender's real inbox (delivery target)
      │  4. From real address -> sender's relay alias (minted via API if new)
      │  5. enqueue send job (S3 pointer + resolved route)
      ▼
SQS  send queue (SEND_QUEUE_URL)
      │  event source mapping (redelivery + DLQ handle retries)
      ▼
Lambda (lambda_function.send_handler)
      │  re-download raw email, parse, From/Reply-To = sender's relay alias
      ▼
SendGrid  ── delivers masked email
```

### Masking model

Every person is masked by a single relay alias. `email_relay_mapping` stores one
row per person:

| Column         | Meaning                                    |
| -------------- | ------------------------------------------ |
| `relay_email`  | The person's alias on the relay domain     |
| `actual_email` | The person's real inbox                    |

Routing rule (symmetric): mail arriving at a `relay_email` is delivered to its
`actual_email`, and the `From`/`Reply-To` is set to the **sender's** own relay
alias — so the reply comes back through the relay. When the sender has no mapping
yet (e.g. an employer emailing a candidate alias for the first time), one is
minted by `POST`ing `candidate_name`, `message_id`, and `actual_email` to
`EMAIL_RELAY_API_URL`; that service persists the row and returns the alias. See
`main.resolve_sender_alias` and `relay_api.create_relay_email`.

## Files

| File                  | Responsibility                                        |
| --------------------- | ----------------------------------------------------- |
| `config.py`           | Environment configuration                             |
| `db_util.py`          | Cached PostgreSQL connection + `run_query` helper     |
| `sql_queries.py`      | SQL statements as named constants                     |
| `schema.sql`          | Table definitions                                     |
| `relay_api.py`        | Provisioning API client (`create_relay_email`)        |
| `aws.py`              | boto3 S3 client + SQS/S3/SES payload → object location |
| `email_parser.py`     | Raw MIME → structured fields                           |
| `mailer.py`           | SendGrid delivery                                     |
| `main.py`             | Orchestration: mapping lookup, alias minting, enqueue delivery |
| `lambda_function.py`  | Both Lambda handlers: receive (`lambda_handler`) and send (`send_handler`) |

## Setup

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env .env.local   # fill DB + SENDGRID_API_KEY; keep secrets out of git
```

The `email_relay_mapping` table is defined in `schema.sql`; create it once
against the target database.

## Deploy (Lambda)

1. Package `*.py` + dependencies (`pip install -r requirements.txt -t build/`) into a zip,
   or use a container image. `psycopg2-binary` must match the Lambda architecture.
2. Set env vars: `DB_*`, `SENDGRID_API_KEY`, `RELAY_DOMAIN`, `AWS_REGION`,
   `S3_BUCKET`, `S3_PREFIX`, `EMAIL_RELAY_API_URL`.
3. Add the SQS queue as an **event source mapping** and enable
   **Report batch item failures** (the handler returns `batchItemFailures`).
4. IAM role needs: `sqs:ReceiveMessage/DeleteMessage/GetQueueAttributes` on the
   queue, `s3:GetObject` on `arn:aws:s3:::ontimehire/ses/*`, plus VPC access if the
   RDS instance is private.

## Notes

- SendGrid must have domain authentication for `mail.qualitytalentgroup.com` to
  send `From` the relay aliases; otherwise messages will be rejected/spam-filed.
- Sender display names are preserved; only email addresses are masked.
```
