-- Alias -> mailbox. One relay alias maps to one real inbox. Candidate aliases
-- are provisioned out of band by the ATS submission service; the relay only
-- reads this table (to deliver a forward and to authorize a reply).
CREATE TABLE IF NOT EXISTS email_relay_mapping (
    relay_email  text NOT NULL,
    actual_email text NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS email_relay_mapping_relay_lower_idx
    ON email_relay_mapping (lower(relay_email));
CREATE INDEX IF NOT EXISTS email_relay_mapping_actual_lower_idx
    ON email_relay_mapping (lower(actual_email));

-- Per-pair reverse aliases (SimpleLogin "Contact" model). One row per
-- (alias, other party): the reverse_alias is the masked address the alias
-- owner sees for that party and replies to. Because it is keyed on the pair,
-- the same external person writing to two different aliases gets two different
-- reverse aliases, so reverse aliases never link one owner's aliases together.
--
--   forward direction: mail from contact_address to alias_email
--                      -> From header rewritten to reverse_alias
--   reply direction:   mail to reverse_alias
--                      -> recovers (alias_email as From, contact_address as To)
--
-- contact_address is the party as seen: a real external address, or another
-- relay alias (candidate-to-candidate), which re-enters as a forward.
CREATE TABLE IF NOT EXISTS email_relay_contact (
    alias_email     text NOT NULL,
    contact_address text NOT NULL,
    reverse_alias   text NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS email_relay_contact_reverse_lower_uidx
    ON email_relay_contact (lower(reverse_alias));
CREATE UNIQUE INDEX IF NOT EXISTS email_relay_contact_pair_lower_uidx
    ON email_relay_contact (lower(alias_email), lower(contact_address));

-- Message-ID translation for threading: maps the original sender's Message-ID
-- to the relay Message-ID we generated, so replies referencing a relay id can
-- be threaded back to the original without leaking either side's real domain.
CREATE TABLE IF NOT EXISTS email_relay_message_id (
    original_id text NOT NULL,
    relay_id    text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS email_relay_message_id_relay_idx
    ON email_relay_message_id (relay_id);
CREATE INDEX IF NOT EXISTS email_relay_message_id_original_idx
    ON email_relay_message_id (original_id);
