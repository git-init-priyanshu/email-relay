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

FIND_ROUTE_QUERY = """
    SELECT forward_from, forward_to
    FROM email_relay_route
    WHERE lower(incoming_from) = %s AND lower(incoming_to) = %s;
"""

INSERT_ROUTE_QUERY = """
    INSERT INTO email_relay_route (incoming_from, incoming_to, forward_from, forward_to)
    VALUES (%s, %s, %s, %s)
    ON CONFLICT (lower(incoming_from), lower(incoming_to)) DO NOTHING;
"""