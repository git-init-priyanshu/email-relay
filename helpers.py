import requests

import config
from db_util import run_query
from sql_queries import (
    FIND_ALIASES_BY_ACTUAL_QUERY,
    FIND_ORIGINAL_BY_RELAY_ID_QUERY,
)


def relay_headers(
    participants: list[tuple[str, str]],
    alias_lookup: dict[str, str],
    relay_domain: str,
) -> list[tuple[str, str]]:
    """Rewrite a To/Cc participant list into masked display addresses.

    participants: [(display_name, addr), ...] parsed from To or Cc.
    alias_lookup: {lower(actual_email): relay_email} for known people.
    Returns [(display_name, addr), ...] safe for the masked copy:
      - addr already on relay_domain  -> keep as-is
      - addr has a known alias        -> replace with alias (keep display name)
      - unknown external addr         -> keep as-is (already visible on the thread)
    Case-insensitive matching; original order preserved; deduped by lower(addr).
    """
    suffix = "@" + relay_domain.lower()
    seen: set[str] = set()
    result: list[tuple[str, str]] = []

    for name, addr in participants:
        addr_lower = (addr or "").strip().lower()
        if not addr_lower:
            continue

        if addr_lower.endswith(suffix):
            masked = addr
        elif addr_lower in alias_lookup:
            masked = alias_lookup[addr_lower]
        else:
            masked = addr

        masked_lower = masked.lower()
        if masked_lower in seen:
            continue
        seen.add(masked_lower)
        result.append((name, masked))

    return result


def dedupe_recipients(recipients):
    seen = set()
    deduped = []
    for recipient in recipients or []:
        address = (recipient or "").strip()
        if address and address.lower() not in seen:
            seen.add(address.lower())
            deduped.append(address)
    return deduped


def mint_sender_alias(from_email, from_name):
    response = requests.post(
        config.EMAIL_RELAY_API_URL,
        json={
            "name": from_name or "",
            "email": from_email,
            "force": True,
        },
        headers={"X-Relay-Api-Key": config.EMAIL_RELAY_API_KEY},
        timeout=10,
    )
    response.raise_for_status()
    return response.json()["relay_email"]


def build_alias_lookup(addrs):
    """Batch-map real addresses to their aliases: {lower(actual): relay}."""
    lowered = sorted({(a or "").strip().lower() for a in addrs if (a or "").strip()})
    if not lowered:
        return {}
    rows = run_query(FIND_ALIASES_BY_ACTUAL_QUERY, params=(lowered,), fetch=True)
    return {actual.lower(): relay for relay, actual in rows}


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


def _reveal_own_alias(participants, incoming_to, forward_to):
    """Swap this recipient's own relay alias for their real address.

    They know their own address; showing the alias is confusing. Other relay
    users stay masked behind their aliases.
    """
    alias_lower = incoming_to.lower()
    return [
        (name, forward_to if addr.lower() == alias_lower else addr)
        for name, addr in participants
    ]


def compose_headers(parsed_email_data, alias_lookup, incoming_to, forward_from, forward_to):
    """Build To/Cc lists for one recipient's relayed copy.

    Masks other relay users behind aliases, but shows this recipient their own
    real address and keeps external co-recipients visible.
    """
    relay_domain = config.RELAY_DOMAIN
    to_header = relay_headers(parsed_email_data["to"], alias_lookup, relay_domain)
    cc_header = relay_headers(parsed_email_data["cc"], alias_lookup, relay_domain)

    to_header = _reveal_own_alias(to_header, incoming_to, forward_to)
    cc_header = _reveal_own_alias(cc_header, incoming_to, forward_to)

    present = {a.lower() for _, a in to_header} | {a.lower() for _, a in cc_header}
    if forward_to.lower() not in present:
        to_header = to_header + [("", forward_to)]

    if len(to_header) + len(cc_header) > config.MAX_HEADER_RECIPIENTS:
        print(f"Header recipients capped for {forward_to}")
        to_header = [("", forward_to)]
        cc_header = [(parsed_email_data["from_name"] or "", forward_from)]

    return to_header, cc_header
