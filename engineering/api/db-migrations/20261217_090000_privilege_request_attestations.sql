-- Migration: the statements a PA accepts and swears to when applying for privileges
-- Created: 2026-12-17
-- Rules: Rule 3 §3.3(a)(9)–(13), §3.8

-- The name the PA typed to swear the request is true, and when. Both are set when the
-- request is created, so a request has both or neither; requests made before this
-- migration have neither.
ALTER TABLE privilege_requests
    ADD COLUMN sworn_name TEXT,
    ADD COLUMN sworn_at   TIMESTAMPTZ,
    ADD CONSTRAINT chk_privilege_requests_sworn CHECK ((sworn_name IS NULL) = (sworn_at IS NULL));

-- What a PA accepted for each privilege request. Written once, with the request, and never
-- changed, so there is no history table.
CREATE TABLE privilege_request_attestations (
    privilege_request_id  BIGINT      NOT NULL,
    attestation_code      TEXT        NOT NULL,
    attestation_version   INTEGER     NOT NULL,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by            BIGINT      NOT NULL,
    updated_at            TIMESTAMPTZ NOT NULL,
    updated_by            BIGINT      NOT NULL,
    PRIMARY KEY (privilege_request_id, attestation_code, attestation_version),
    CONSTRAINT fk_privilege_request_attestations_request FOREIGN KEY (privilege_request_id) REFERENCES privilege_requests (id),
    CONSTRAINT fk_privilege_request_attestations_attestation FOREIGN KEY (attestation_code, attestation_version) REFERENCES attestations (code, version),
    CONSTRAINT fk_privilege_request_attestations_created_by FOREIGN KEY (created_by) REFERENCES users (id) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT fk_privilege_request_attestations_updated_by FOREIGN KEY (updated_by) REFERENCES users (id) DEFERRABLE INITIALLY IMMEDIATE
);

CREATE INDEX idx_privilege_request_attestations_attestation
    ON privilege_request_attestations (attestation_code, attestation_version);

CREATE TRIGGER trg_privilege_request_attestations_audit_columns
    BEFORE INSERT ON privilege_request_attestations
    FOR EACH ROW EXECUTE FUNCTION set_audit_columns();
CREATE TRIGGER trg_privilege_request_attestations_append_only
    BEFORE UPDATE OR DELETE ON privilege_request_attestations
    FOR EACH ROW EXECUTE FUNCTION prevent_mutation();

-- Drafted from Rule 3; the wording awaits the Commission's legal review. The sort order puts
-- the new statements around the two seeded with the catalogue. `jurisprudence` is asked for
-- only in the states whose jurisprudence requirement is an attestation.
INSERT INTO attestations (code, version, applies_to, sort_order, text, created_by)
SELECT a.code, 1, 'privilege', a.sort_order, a.text, u.id
FROM (VALUES
    -- Rule 3 §3.3(a)(10)
    ('patient_location_compliance', 0,
     'I will comply with the laws and regulations of the state where my patient is located when I provide care.'),
    -- Rule 3 §3.3(a)(13)
    ('adverse_action_self_report', 3,
     'I will self-report to the PA Compact Commission any final disciplinary/adverse action taken by any state in which I hold a license or a Compact Privilege within 30 days after any final disciplinary/adverse action is taken.'),
    -- Rule 3 §3.3(a)(9), §3.8
    ('jurisprudence', 4,
     'If a jurisprudence requirement exists for the state(s) from which I have chosen to receive a privilege to practice, I attest that I have reviewed the jurisprudence requirements for that state, have successfully completed or will successfully complete the jurisprudence requirement for that state within the time frame required by that state, and understand that failure to successfully and timely complete any jurisprudence requirement may lead to revocation of my privilege to practice and disciplinary action from that state which could jeopardize my participation in the compact.')
) AS a (code, sort_order, text)
CROSS JOIN users u
WHERE u.email = 'system@pa-compact.invalid';
