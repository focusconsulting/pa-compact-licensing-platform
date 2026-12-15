-- Migration: what NCCPA and FSMB answered about a PA
-- Created: 2026-12-15
-- Rules: Rule 4 §4.3(c)

-- One row for each time the Worker asked NCCPA or FSMB about a PA whose application a state
-- is reviewing. A row is written once and never changed: asking again writes a new row.
-- result holds only the fields the reviewing state is shown. raw_response holds the
-- provider's whole answer, which no route returns; it is NULL when the provider gave none.
-- event_id is the event that caused the lookup, so the same event never asks twice.
CREATE TABLE credential_lookups (
    id              BIGSERIAL   PRIMARY KEY,
    practitioner_id BIGINT      NOT NULL,
    application_id  BIGINT      NOT NULL,
    event_id        UUID        NOT NULL,
    provider        TEXT        NOT NULL,
    outcome         TEXT        NOT NULL,
    fetched_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    result          JSONB       NOT NULL DEFAULT '{}'::jsonb,
    raw_response    JSONB,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by      BIGINT      NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL,
    updated_by      BIGINT      NOT NULL,
    CONSTRAINT chk_credential_lookups_provider CHECK (provider IN ('nccpa', 'fsmb')),
    CONSTRAINT chk_credential_lookups_outcome
        CHECK (outcome IN ('found', 'no_match', 'several_matches', 'no_report', 'failed')),
    CONSTRAINT uq_credential_lookups_event_provider UNIQUE (event_id, provider),
    CONSTRAINT fk_credential_lookups_practitioner_id FOREIGN KEY (practitioner_id) REFERENCES practitioners (id),
    CONSTRAINT fk_credential_lookups_application_id FOREIGN KEY (application_id) REFERENCES participation_applications (id),
    CONSTRAINT fk_credential_lookups_event_id FOREIGN KEY (event_id) REFERENCES domain_events (event_id),
    CONSTRAINT fk_credential_lookups_created_by FOREIGN KEY (created_by) REFERENCES users (id) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT fk_credential_lookups_updated_by FOREIGN KEY (updated_by) REFERENCES users (id) DEFERRABLE INITIALLY IMMEDIATE
);

CREATE INDEX idx_credential_lookups_practitioner_id ON credential_lookups (practitioner_id);
CREATE INDEX idx_credential_lookups_application_id ON credential_lookups (application_id, provider, fetched_at DESC);

CREATE TRIGGER trg_credential_lookups_audit_columns
    BEFORE INSERT ON credential_lookups
    FOR EACH ROW EXECUTE FUNCTION set_audit_columns();
-- Rejects every update and delete, except while a PA's record is being expunged.
CREATE TRIGGER trg_credential_lookups_append_only
    BEFORE UPDATE OR DELETE ON credential_lookups
    FOR EACH ROW EXECUTE FUNCTION prevent_mutation();

-- The ID FSMB gives a person (its FID), saved the first time a search finds exactly one match.
ALTER TABLE practitioners
    ADD COLUMN fsmb_fid CHAR(9);

-- A license FSMB reported, recorded when a state finds the PA eligible.
ALTER TABLE qualifying_licenses
    DROP CONSTRAINT chk_qualifying_licenses_source,
    ADD CONSTRAINT chk_qualifying_licenses_source CHECK (source IN ('manual', 'upload', 'api', 'fsmb'));
