-- One relay alias per person.
CREATE TABLE IF NOT EXISTS email_relay_mapping (
    relay_email  text NOT NULL,
    actual_email text NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS email_relay_mapping_relay_lower_idx
    ON email_relay_mapping (lower(relay_email));
CREATE INDEX IF NOT EXISTS email_relay_mapping_actual_lower_idx
    ON email_relay_mapping (lower(actual_email));

-- Cached forward + reverse routes. Columns are stored lowercased (see
-- main.resolve_route); the unique constraint is on the lowercased pair so
-- concurrent differently-cased sends cannot insert duplicate rows.
CREATE TABLE IF NOT EXISTS email_relay_route (
    incoming_from text NOT NULL,
    incoming_to   text NOT NULL,
    forward_from  text NOT NULL,
    forward_to    text NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS email_relay_route_from_to_lower_idx
    ON email_relay_route (lower(incoming_from), lower(incoming_to));

-- Message-ID translation for threading: maps the original sender's Message-ID
-- to the relay Message-ID we generated, so replies referencing a relay id can
-- be threaded back to the original.
CREATE TABLE IF NOT EXISTS email_relay_message_id (
    original_id text NOT NULL,
    relay_id    text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS email_relay_message_id_relay_idx
    ON email_relay_message_id (relay_id);
CREATE INDEX IF NOT EXISTS email_relay_message_id_original_idx
    ON email_relay_message_id (original_id);
