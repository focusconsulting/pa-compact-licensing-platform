-- Migration: state configuration
-- Created: 2026-12-07

-- A state goes live only once it can be a state of qualifying license, so a
-- live state both accepts applications to join and issues privileges. The note
-- says why a state cannot be one yet, such as a background check not in place.
ALTER TABLE states
    ADD COLUMN can_be_sql BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN can_be_sql_note TEXT CHECK (char_length(can_be_sql_note) <= 200),
    ADD COLUMN practice_requirements_document_id BIGINT,
    ADD CONSTRAINT fk_states_practice_requirements_document_id
        FOREIGN KEY (practice_requirements_document_id) REFERENCES documents (id),
    ADD CONSTRAINT chk_states_one_practice_requirements
        CHECK (practice_requirements_url IS NULL OR practice_requirements_document_id IS NULL);

-- A state that is already live took applications to join before this column existed.
UPDATE states SET can_be_sql = TRUE WHERE is_live;

ALTER TABLE states
    ADD CONSTRAINT chk_states_live_requires_sql CHECK (NOT is_live OR can_be_sql);

CREATE INDEX idx_states_practice_requirements_document_id ON states (practice_requirements_document_id);

-- Each state's contact for other states, shown to staff in every member state.
-- A contact that is removed is retired, not deleted, because its history refers to it.
ALTER TABLE state_contacts
    DROP CONSTRAINT chk_state_contacts_purpose,
    ADD CONSTRAINT chk_state_contacts_purpose
        CHECK (purpose IN ('applications', 'privileges', 'discipline', 'administrator')),
    ADD COLUMN name TEXT CHECK (char_length(name) <= 200),
    ADD COLUMN phone TEXT CHECK (char_length(phone) <= 40),
    ADD COLUMN retired_at TIMESTAMPTZ,
    ADD CONSTRAINT chk_state_contacts_administrator_named
        CHECK (purpose <> 'administrator' OR name IS NOT NULL);

CREATE UNIQUE INDEX uq_state_contacts_one_administrator
    ON state_contacts (state_code) WHERE purpose = 'administrator' AND retired_at IS NULL;
