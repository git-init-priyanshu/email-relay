import hashlib
import hmac
import re
import secrets

import config
from db_util import run_query
from sql_queries import (
    FIND_CONTACT_BY_PAIR_QUERY,
    FIND_CONTACT_BY_REVERSE_QUERY,
    FIND_MAILBOX_BY_ALIAS_QUERY,
    FIND_ORIGINAL_BY_RELAY_ID_QUERY,
    INSERT_CONTACT_QUERY,
    IS_ALIAS_MAILBOX_QUERY,
)


def dedupe_recipients(recipients):
    seen = set()
    deduped = []
    for recipient in recipients or []:
        address = (recipient or "").strip()
        if address and address.lower() not in seen:
            seen.add(address.lower())
            deduped.append(address)
    return deduped


def is_relay_domain(address):
    return (address or "").strip().lower().endswith("@" + config.RELAY_DOMAIN.lower())


def relay_signature(relay_id):
    """HMAC of a relay id under RELAY_SECRET, or None if signing is disabled."""
    if not config.RELAY_SECRET or not relay_id:
        return None
    return hmac.new(
        config.RELAY_SECRET.encode(), relay_id.encode(), hashlib.sha256
    ).hexdigest()


def is_trusted_internal_hop(relay_id, signature):
    """True only for a hop we ourselves signed. Unforgeable without RELAY_SECRET,
    so an external message cannot pose as an internal hop to skip DMARC."""
    expected = relay_signature(relay_id)
    if not expected or not signature:
        return False
    return hmac.compare_digest(expected, signature)


def find_mailbox(alias_email):
    """Real inbox behind a relay alias, or None if the alias is unknown."""
    rows = run_query(
        FIND_MAILBOX_BY_ALIAS_QUERY,
        params=((alias_email or "").strip().lower(),),
        fetch=True,
    )
    return rows[0][0] if rows else None


def find_contact_by_reverse(reverse_alias):
    """Resolve a reverse alias to (alias_email, contact_address), or None."""
    rows = run_query(
        FIND_CONTACT_BY_REVERSE_QUERY,
        params=((reverse_alias or "").strip().lower(),),
        fetch=True,
    )
    return (rows[0][0], rows[0][1]) if rows else None


def is_authorized_mailbox(alias_email, sender):
    """True when `sender` is a real mailbox allowed to send as `alias_email`.

    Anti-spoof gate for replies: without it anyone who learned a reverse alias
    could send as the alias owner.
    """
    rows = run_query(
        IS_ALIAS_MAILBOX_QUERY,
        params=(
            (alias_email or "").strip().lower(),
            (sender or "").strip().lower(),
        ),
        fetch=True,
    )
    return bool(rows)


def _generate_reverse_alias(contact_address):
    base = re.sub(r"[^a-z0-9]+", ".", (contact_address or "").split("@")[0].lower())
    base = base.strip(".")[:30] or "contact"
    return f"{base}_{secrets.token_hex(4)}@{config.RELAY_DOMAIN}"


def get_or_create_contact(alias_email, contact_address):
    """Reverse alias for the (alias_email, contact_address) pair, minted once.

    Reused on repeat so a given pair always presents the same masked address.
    The unique indexes make concurrent creation and token collisions safe: a
    losing insert is a no-op and we re-select the winner.
    """
    alias_l = (alias_email or "").strip().lower()
    contact_l = (contact_address or "").strip().lower()

    for _ in range(5):
        rows = run_query(
            FIND_CONTACT_BY_PAIR_QUERY, params=(alias_l, contact_l), fetch=True
        )
        if rows:
            return rows[0][0]
        run_query(
            INSERT_CONTACT_QUERY,
            params=(alias_email, contact_address, _generate_reverse_alias(contact_address)),
        )
    raise RuntimeError(f"Could not create contact for ({alias_email}, {contact_address})")


def _dedupe_pairs(pairs):
    seen = set()
    result = []
    for name, addr in pairs:
        key = (addr or "").strip().lower()
        if key and key not in seen:
            seen.add(key)
            result.append((name, addr))
    return result


def rewrite_forward_participants(alias_email, alias_mailbox, pairs, cap):
    """Rewrite a To/Cc list for a forwarded copy delivered to `alias_email`.

    The alias owner's own address is revealed to their real mailbox; every other
    party is swapped for a per-pair reverse alias (minting a Contact on the fly)
    so the owner can reply to them without ever seeing a real address.
    """
    alias_l = (alias_email or "").strip().lower()
    result = []
    for name, addr in _dedupe_pairs(pairs):
        addr_l = addr.strip().lower()
        if not addr_l:
            continue
        if addr_l == alias_l:
            result.append((name, alias_mailbox))
        else:
            result.append((name, get_or_create_contact(alias_email, addr)))
        if len(result) >= cap:
            break
    return result


def rewrite_reply_participants(alias_email, pairs):
    """Rewrite a To/Cc list for a reply sent as `alias_email`.

    Every reverse alias is swapped back to the real address it stands for; the
    alias's own address is dropped (it is the sender now); a bare external kept
    as display text. Unknown relay-domain addresses are dropped.
    """
    alias_l = (alias_email or "").strip().lower()
    result = []
    for name, addr in _dedupe_pairs(pairs):
        addr_l = addr.strip().lower()
        if not addr_l or addr_l == alias_l:
            continue
        contact = find_contact_by_reverse(addr)
        if contact:
            result.append((name, contact[1]))  # contact_address
        elif is_relay_domain(addr):
            continue  # unknown relay address, do not expose or relay
        else:
            result.append((name, addr))
    return result


def translate_message_ids(header_value):
    """Map any relay Message-IDs in a threading header back to originals.

    Lets a reply carrying In-Reply-To/References that point at our generated
    relay ids thread against the original message the other party sent.
    Unknown ids pass through unchanged.
    """
    if not header_value:
        return header_value
    out = []
    changed = False
    for token in header_value.split():
        rows = run_query(FIND_ORIGINAL_BY_RELAY_ID_QUERY, params=(token,), fetch=True)
        if rows:
            out.append(rows[0][0])
            changed = True
        else:
            out.append(token)
    return " ".join(out) if changed else header_value
