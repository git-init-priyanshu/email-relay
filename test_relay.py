"""In-memory end-to-end tests for the reverse-alias relay.

Drives the real helpers, header rewriters, and forward/reply handlers. Only the
edges are stubbed: an in-memory table engine stands in for Postgres, and the
mailer re-injects relay-domain sends back into a fake SQS queue (as SES would)
so multi-hop flows run to completion. Run: `python test_relay.py`.
"""
import re
import sys
from email.message import EmailMessage
from email.utils import formataddr

import aws
import config
import helpers
import mailer
import main
import sql_queries as q

DOMAIN = config.RELAY_DOMAIN
aA = f"cand-a_aaaa@{DOMAIN}"
aB = f"cand-b_bbbb@{DOMAIN}"
A_REAL = "a@real.example"
B_REAL = "b@real.example"
EMPLOYER = "employer@ext.example"

# --- in-memory tables -------------------------------------------------------
MAPPING = {}                 # alias_lower -> actual
CONTACTS = []                # list of [alias, contact, reverse]
MSG_IDS = {}                 # relay_id -> original_id


def _run_query(query, params=None, fetch=False):
    p = params or ()
    if query == q.FIND_MAILBOX_BY_ALIAS_QUERY:
        actual = MAPPING.get(p[0])
        return [(actual,)] if actual else []
    if query == q.IS_ALIAS_MAILBOX_QUERY:
        return [(1,)] if MAPPING.get(p[0]) == p[1] else []
    if query == q.FIND_CONTACT_BY_REVERSE_QUERY:
        for alias, contact, rev in CONTACTS:
            if rev.lower() == p[0]:
                return [(alias, contact)]
        return []
    if query == q.FIND_CONTACT_BY_PAIR_QUERY:
        for alias, contact, rev in CONTACTS:
            if alias.lower() == p[0] and contact.lower() == p[1]:
                return [(rev,)]
        return []
    if query == q.INSERT_CONTACT_QUERY:
        alias, contact, rev = p
        rev_dup = any(r.lower() == rev.lower() for _, _, r in CONTACTS)
        pair_dup = any(
            a.lower() == alias.lower() and c.lower() == contact.lower()
            for a, c, _ in CONTACTS
        )
        if not rev_dup and not pair_dup:  # ON CONFLICT DO NOTHING
            CONTACTS.append([alias, contact, rev])
        return True
    if query == q.INSERT_MESSAGE_ID_QUERY:
        MSG_IDS.setdefault(p[1], p[0])
        return True
    if query == q.FIND_ORIGINAL_BY_RELAY_ID_QUERY:
        orig = MSG_IDS.get(p[0])
        return [(orig,)] if orig else []
    raise AssertionError(f"unexpected query: {query[:40]!r}")


# --- fake S3 / SQS / SES ----------------------------------------------------
S3 = {}
QUEUE = []
DELIVERIES = []
_n = [0]


def _raw(from_addr, to_pairs, cc_pairs, hops, subject, body):
    m = EmailMessage()
    m["From"] = from_addr
    if to_pairs:
        m["To"] = ", ".join(formataddr((n or "", a)) for n, a in to_pairs)
    if cc_pairs:
        m["Cc"] = ", ".join(formataddr((n or "", a)) for n, a in cc_pairs)
    m["Subject"] = subject
    m["X-Relay-Hops"] = str(hops)
    _n[0] += 1
    m["Message-ID"] = f"<msg{_n[0]}@ext>"
    m.set_content(body)
    return m.as_bytes()


def enqueue(from_addr, to_pairs, cc_pairs=None, hops=0):
    cc_pairs = cc_pairs or []
    _n[0] += 1
    key = f"k{_n[0]}"
    S3[key] = _raw(from_addr, to_pairs, cc_pairs, hops, "Subject", "body")
    rcpts = [a for _, a in to_pairs + cc_pairs if helpers.is_relay_domain(a)]
    QUEUE.append((key, rcpts))


def _send(*, forward_from, from_name, forward_to, to_header, cc_header, subject,
          text, html, attachments, in_reply_to, references, relay_hops,
          envelope_to, ses_client=None):
    _n[0] += 1
    if helpers.is_relay_domain(forward_to):
        key = f"k{_n[0]}"
        S3[key] = _raw(forward_from, to_header, cc_header, relay_hops, subject, text)
        QUEUE.append((key, [forward_to]))
    else:
        DELIVERIES.append({"to": forward_to, "from": forward_from,
                           "to_header": [a for _, a in to_header],
                           "cc_header": [a for _, a in cc_header]})
    return f"<relay{_n[0]}@{DOMAIN}>"


helpers.run_query = _run_query
main.run_query = _run_query
aws.download_email = lambda bucket, key: S3[key]
mailer.send_relayed_email = _send


def drain(limit=50):
    steps = 0
    while QUEUE:
        steps += 1
        assert steps < limit, "LOOP DETECTED: queue never drained"
        key, rcpts = QUEUE.pop(0)
        main.process_email({
            "bucket": "b", "key": key, "recipients": rcpts,
            "virus_verdict": "PASS", "dmarc_verdict": "PASS",
            "spf_verdict": "PASS", "dkim_verdict": "PASS", "spam_verdict": "PASS",
        })
    return steps


def setup():
    MAPPING.clear(); CONTACTS.clear(); MSG_IDS.clear()
    S3.clear(); QUEUE.clear(); DELIVERIES.clear()
    MAPPING[aA.lower()] = A_REAL
    MAPPING[aB.lower()] = B_REAL


def got(mbox):
    return [d for d in DELIVERIES if d["to"] == mbox]


# --- tests ------------------------------------------------------------------
def test_forward_masks_every_party():
    setup()
    enqueue(EMPLOYER, [("", aA), ("", aB)])
    drain()
    a = got(A_REAL)[0]
    assert a["from"] == helpers.get_or_create_contact(aA, EMPLOYER)
    assert A_REAL in a["to_header"]                                   # own real revealed
    assert helpers.get_or_create_contact(aA, aB) in a["to_header"]   # co-candidate masked
    assert B_REAL not in a["to_header"] and EMPLOYER not in a["to_header"]
    print("ok  forward masks every party")


def test_reply_all_two_hop_converges():
    setup()
    enqueue(EMPLOYER, [("", aA), ("", aB)])
    drain()
    a = got(A_REAL)[0]
    DELIVERIES.clear()
    to = [("", a["from"])]
    cc = [("", x) for x in a["to_header"] if x != A_REAL]
    enqueue(A_REAL, to, cc)
    steps = drain()
    assert got(EMPLOYER)[0]["from"] == aA, "employer sees A's alias"
    assert got(B_REAL)[0]["from"] == helpers.get_or_create_contact(aB, aA), \
        "B sees per-pair reverse of A, not A's real or employer-facing alias"
    assert steps <= 3, f"took {steps} hops"
    print(f"ok  reply-all converges via alias->alias in {steps} drain steps")


def test_reply_identity_is_stable():
    setup()
    enqueue(EMPLOYER, [("", aA), ("", aB)])
    drain()
    a = got(A_REAL)[0]
    enqueue(A_REAL, [("", a["from"])],
            [("", x) for x in a["to_header"] if x != A_REAL])
    drain()
    b = got(B_REAL)[-1]
    DELIVERIES.clear()
    enqueue(B_REAL, [("", b["from"])],
            [("", x) for x in b["to_header"] if x != B_REAL])
    drain()
    assert got(A_REAL)[0]["from"] == helpers.get_or_create_contact(aA, aB), \
        "A sees the same reverse it first minted for B"
    print("ok  reverse-alias identity stable across back-and-forth")


def test_reply_requires_authorized_mailbox():
    setup()
    enqueue(EMPLOYER, [("", aA)])
    drain()
    rev = got(A_REAL)[0]["from"]        # rev(aA, employer)
    DELIVERIES.clear()
    enqueue("attacker@evil.example", [("", rev)])   # not aA's mailbox
    drain()
    assert DELIVERIES == [], "spoofed reply must be dropped"
    print("ok  reply from non-mailbox rejected (anti-spoof)")


def test_unknown_relay_recipient_dropped():
    setup()
    enqueue(EMPLOYER, [("", f"nobody_zzzz@{DOMAIN}")])
    drain()
    assert DELIVERIES == [], "unknown relay address must not relay"
    print("ok  unknown relay recipient dropped (no open relay)")


def test_case_insensitive_recipient_dedup():
    setup()
    enqueue(EMPLOYER, [("", aA), ("", aA.upper())])
    drain()
    assert len(got(A_REAL)) == 1, "mixed-case duplicate must forward once"
    print("ok  mixed-case recipients treated as one person")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"\n{len(tests)} passed")
    sys.exit(0)
