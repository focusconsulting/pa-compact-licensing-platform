-- Migration: the sworn statement on a participation application
-- Created: 2026-11-12
-- Rules: Rule 3 §3.4(a)(1)

-- The name the PA typed to swear the application is true, and when. Both are set when the
-- PA submits and again on each resubmission, so only a draft has neither.
ALTER TABLE participation_applications
    ADD COLUMN sworn_name TEXT,
    ADD COLUMN sworn_at   TIMESTAMPTZ,
    ADD CONSTRAINT chk_participation_applications_sworn CHECK (
        status = 'draft' OR (sworn_name IS NOT NULL AND sworn_at IS NOT NULL)
    );
