-- Migration: a PA's requests to change their email address
-- Created: 2026-12-16
-- Rules: Rule 4 §4.3(e)(2)

-- One row for each time a PA asks to change their email. The Worker emails a code to the new
-- address and stores only the code's hash. The PA confirms with the code within 15 minutes,
-- and five wrong codes cancel the request. A newer request cancels an open one.
-- previous_email is the sign-in email when the PA asked: the Worker changes the account in the
-- sign-in service from it to new_email once the PA confirms.
-- The row is working state, like a queued email, so it has no history table: the change it
-- leads to is recorded in the practitioner's history.
CREATE TABLE email_change_requests (
    id               BIGSERIAL   PRIMARY KEY,
    public_id        UUID        NOT NULL DEFAULT gen_random_uuid(),
    user_id          BIGINT      NOT NULL,
    previous_email   TEXT        NOT NULL,
    new_email        TEXT        NOT NULL,
    code_hash        TEXT,
    code_expires_at  TIMESTAMPTZ,
    failed_attempts  SMALLINT    NOT NULL DEFAULT 0,
    confirmed_at     TIMESTAMPTZ,
    cancelled_at     TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by       BIGINT      NOT NULL,
    updated_at       TIMESTAMPTZ NOT NULL,
    updated_by       BIGINT      NOT NULL,
    CONSTRAINT uq_email_change_requests_public_id UNIQUE (public_id),
    CONSTRAINT chk_email_change_requests_failed_attempts CHECK (failed_attempts >= 0),
    CONSTRAINT chk_email_change_requests_one_ending CHECK (confirmed_at IS NULL OR cancelled_at IS NULL),
    CONSTRAINT fk_email_change_requests_user_id FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT fk_email_change_requests_created_by FOREIGN KEY (created_by) REFERENCES users (id) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT fk_email_change_requests_updated_by FOREIGN KEY (updated_by) REFERENCES users (id) DEFERRABLE INITIALLY IMMEDIATE
);

CREATE INDEX idx_email_change_requests_user_id ON email_change_requests (user_id, created_at DESC);
CREATE UNIQUE INDEX uq_email_change_requests_one_open
    ON email_change_requests (user_id)
    WHERE confirmed_at IS NULL AND cancelled_at IS NULL;

SELECT add_audit_columns_trigger('email_change_requests');
