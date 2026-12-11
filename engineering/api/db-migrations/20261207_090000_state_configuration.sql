-- Migration: state configuration
-- Created: 2026-12-07

-- A state can be live for privileges before it can be a state of qualifying
-- license, for example while its background check is not in place. The note
-- says why it cannot yet.
ALTER TABLE states
    ADD COLUMN accepts_sql_applications BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN sql_applications_note TEXT CHECK (char_length(sql_applications_note) <= 200),
    ADD COLUMN practice_requirements_document_id BIGINT,
    ADD CONSTRAINT fk_states_practice_requirements_document_id
        FOREIGN KEY (practice_requirements_document_id) REFERENCES documents (id),
    ADD CONSTRAINT chk_states_one_practice_requirements
        CHECK (practice_requirements_url IS NULL OR practice_requirements_document_id IS NULL),
    ADD CONSTRAINT chk_states_sql_requires_live CHECK (NOT accepts_sql_applications OR is_live);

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
