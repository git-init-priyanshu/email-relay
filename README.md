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
      │  stores raw MIME + SPF/DKIM/DMARC/spam/virus verdicts
      ▼
S3  s3://ontimehire/ses/<key>
      │  notification
      ▼
SQS  mail-dot-qualitytalentgroup-received-emails
      │  event source mapping (reserved concurrency = 1)
      ▼
Lambda (lambda_function.lambda_handler → main.main → main.process_email)
      │  1. gate on SES verdicts (virus/DMARC/SPF+DKIM/spam)
      │  2. download raw MIME from S3, parse fields
      │  3. loop / self-send / relay-domain-sender guards
      │  4. envelope recipients (RCPT TO) are the ONLY delivery targets
      │  5. From/Reply-To = sender's relay alias (minted via API if new)
      │  6. rewrite To/Cc headers to aliases (never a real inbox)
      │  7. deliver each copy with SES send_raw_email (one Destination each)
      ▼
Amazon SES send_raw_email  ── delivers one masked copy per real inbox
```

### Envelope vs. headers

Email has two address sets: the **envelope** (`RCPT TO`, what SES reports as
`recipients`) decides who actually receives mail; the **headers** (`To:`/`Cc:`)
are display text. The relay delivers **only** to envelope recipients on the relay
domain, and rewrites every To/Cc address to an alias so no real inbox is ever
visible and every reply path routes back through the relay. `Bcc:` is never
emitted and parsed bcc addresses are never delivered.

### Masking model

Every person is masked by a single relay alias. `email_relay_mapping` stores one
row per person:

| Column         | Meaning                                    |
| -------------- | ------------------------------------------ |
| `relay_email`  | The person's alias on the relay domain     |
| `actual_email` | The person's real inbox                    |

Mail arriving at a `relay_email` is delivered to its `actual_email`; `From`/
`Reply-To` is set to the **sender's** own relay alias so the reply comes back
through the relay. When the sender has no mapping yet, one is minted by `POST`ing
`{name, email, force}` to `EMAIL_RELAY_API_URL`, which persists the row and
returns the alias. See `main.resolve_sender_alias`.

`email_relay_route` caches resolved routes; `main.resolve_route` inserts the
forward route and its swapped reverse route together, lowercased.

### Sender authentication

Aliases are one-per-person and publicly guessable, so relaying a spoofed `From:`
would let an attacker send mail that appears to come from a person's authentic
relay alias. `process_email` therefore gates on the SES receipt verdicts before
minting or relaying:

| Verdict                     | Action                                  |
| --------------------------- | --------------------------------------- |
| `virus = FAIL`              | drop (`virus`)                          |
| `dmarc = FAIL`              | copy to `quarantine/`, drop (`dmarc_fail`) |
| `spf = FAIL AND dkim = FAIL`| copy to `quarantine/`, drop (`auth_fail`)  |
| `spam = FAIL`               | `SPAM_ACTION` = `drop` (default) or `relay` |

Loop guard: every outbound copy carries `X-Relay-Id` and `X-Relay-Hops`; a
message at `X-Relay-Hops >= MAX_RELAY_HOPS` is dropped (`loop_detected`). A
sender already on the relay domain is not relayed (`relay_domain_sender`), and a
resolved `forward_to` equal to the sender is skipped (`self_send`).

### Threading

Outbound messages get a fresh `Message-ID` on the relay domain; the pair
`(original_id, relay_id)` is stored in `email_relay_message_id`. When a reply
arrives whose `In-Reply-To`/`References` point at a relay id, they are translated
back to the original id before forwarding, so the thread stays intact without
leaking sender infrastructure.

## Files

| File                  | Responsibility                                        |
| --------------------- | ----------------------------------------------------- |
| `config.py`           | Environment configuration                             |
| `db_util.py`          | Cached PostgreSQL connection + `run_query`/`run_transaction` |
| `sql_queries.py`      | SQL statements as named constants                     |
| `schema.sql`          | Table definitions + case-insensitive indexes          |
| `aws.py`              | boto3 S3 client + SES receipt parsing + quarantine     |
| `email_parser.py`     | Raw MIME → structured fields (To/Cc as name/addr pairs) |
| `helpers.py`          | Alias minting, header rewriting, recipient/threading helpers |
| `mailer.py`           | SES `send_raw_email` delivery                          |
| `main.py`             | Orchestration: verdicts, guards, routing, delivery     |
| `lambda_function.py`  | Lambda entrypoint (`lambda_handler`)                   |

## Setup

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env .env.local   # fill DB_*; keep secrets out of git
```

Create the tables once against the target database:

```bash
psql "$DATABASE_URL" -f schema.sql
```

### Migration notes (existing deployments)

- **Case-insensitive uniqueness** — replace any case-sensitive unique constraint
  on `email_relay_route (incoming_from, incoming_to)` with a lowercased unique
  index (`email_relay_route_from_to_lower_idx` in `schema.sql`). Existing rows
  are already stored lowercased by new writes; dedupe legacy mixed-case rows
  before adding the index.
- **New table** — create `email_relay_message_id` (see `schema.sql`) for
  threading translation.

## Environment variables

| Variable                | Default                       | Purpose                          |
| ----------------------- | ----------------------------- | -------------------------------- |
| `AWS_REGION`            | `us-west-2`                   | SES/S3 region                    |
| `S3_BUCKET`             | `ontimehire`                  | raw MIME bucket                  |
| `S3_PREFIX`             | `ses/`                        | inbound key prefix               |
| `QUARANTINE_PREFIX`     | `quarantine/`                 | prefix for quarantined objects   |
| `SES_CONFIGURATION_SET` | *(empty)*                     | optional SES configuration set   |
| `RELAY_DOMAIN`          | `mail.qualitytalentgroup.com` | alias domain                     |
| `MAX_HEADER_RECIPIENTS` | `20`                          | To+Cc cap before collapse        |
| `MAX_RELAY_HOPS`        | `2`                           | loop-guard hop limit             |
| `SPAM_ACTION`           | `drop`                        | `drop` or `relay` on spam verdict|
| `EMAIL_RELAY_API_URL` / `EMAIL_RELAY_API_KEY` | — | alias provisioning API |
| `DB_HOST/DB_NAME/DB_USER/DB_PASSWORD/DB_PORT` | — | PostgreSQL           |

## Deploy (Lambda)

1. Package `*.py` + dependencies (`pip install -r requirements.txt -t build/`)
   into a zip or container image. `psycopg2-binary` must match the Lambda
   architecture.
2. Set the env vars above (`DB_*`, `RELAY_DOMAIN`, `AWS_REGION`, `S3_BUCKET`,
   `S3_PREFIX`, `EMAIL_RELAY_API_URL`, …).
3. Add the SQS queue as an **event source mapping** with **Report batch item
   failures** enabled (the handler returns `batchItemFailures`).
4. IAM role needs: `sqs:ReceiveMessage/DeleteMessage/GetQueueAttributes` on the
   queue, `s3:GetObject` and `s3:PutObject` on `arn:aws:s3:::ontimehire/*`
   (PutObject for the quarantine copy), `ses:SendRawEmail`, plus VPC access if the
   RDS instance is private.

## Notes

- SES must have domain (DKIM) verification for `mail.qualitytalentgroup.com` and
  be out of the sandbox to send `From` the relay aliases.
- Sender display names are preserved; only email addresses are masked.

## Tests

```bash
pytest
```

Tests inject fakes for AWS/DB (`conftest.py`) — no live credentials needed.
