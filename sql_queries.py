FIND_ACTUAL_BY_RELAY_QUERY = """
    SELECT relay_email, actual_email
    FROM email_relay_mapping
    WHERE lower(relay_email) = ANY(%s);
"""

FIND_RELAY_BY_ACTUAL_QUERY = """
    SELECT relay_email
    FROM email_relay_mapping
    WHERE lower(actual_email) = %s;
"""

FIND_ALIASES_BY_ACTUAL_QUERY = """
    SELECT relay_email, actual_email
    FROM email_relay_mapping
    WHERE lower(actual_email) = ANY(%s);
"""

FIND_ROUTE_QUERY = """
    SELECT forward_from, forward_to
    FROM email_relay_route
    WHERE lower(incoming_from) = %s AND lower(incoming_to) = %s;
"""

INSERT_ROUTE_QUERY = """
    INSERT INTO email_relay_route (incoming_from, incoming_to, forward_from, forward_to)
    VALUES (%s, %s, %s, %s)
    ON CONFLICT (incoming_from, incoming_to) DO NOTHING;
"""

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