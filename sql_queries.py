# Alias -> mailbox lookups (forward delivery + reply authorization).
FIND_MAILBOX_BY_ALIAS_QUERY = """
    SELECT actual_email
    FROM email_relay_mapping
    WHERE lower(relay_email) = %s;
"""

IS_ALIAS_MAILBOX_QUERY = """
    SELECT 1
    FROM email_relay_mapping
    WHERE lower(relay_email) = %s AND lower(actual_email) = %s;
"""

# Per-pair reverse-alias (Contact) lookups.
FIND_CONTACT_BY_REVERSE_QUERY = """
    SELECT alias_email, contact_address
    FROM email_relay_contact
    WHERE lower(reverse_alias) = %s;
"""

FIND_CONTACT_BY_PAIR_QUERY = """
    SELECT reverse_alias
    FROM email_relay_contact
    WHERE lower(alias_email) = %s AND lower(contact_address) = %s;
"""

# ON CONFLICT DO NOTHING covers both unique indexes (pair and reverse_alias),
# so a concurrent insert or a reverse-alias collision is a no-op; the caller
# re-selects to get the winning row.
INSERT_CONTACT_QUERY = """
    INSERT INTO email_relay_contact (alias_email, contact_address, reverse_alias)
    VALUES (%s, %s, %s)
    ON CONFLICT DO NOTHING;
"""

# Message-ID threading translation.
INSERT_MESSAGE_ID_QUERY = """
    INSERT INTO email_relay_message_id (original_id, relay_id)
    VALUES (%s, %s)
    ON CONFLICT (relay_id) DO NOTHING;
"""

FIND_ORIGINAL_BY_RELAY_ID_QUERY = """
    SELECT original_id
    FROM email_relay_message_id
    WHERE relay_id = %s;
"""

FIND_RELAY_BY_ORIGINAL_ID_QUERY = """
    SELECT relay_id
    FROM email_relay_message_id
    WHERE original_id = %s;
"""
