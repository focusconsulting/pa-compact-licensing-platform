-- Migration: spell out "state of qualifying license" in names that abbreviated it to "sql"
-- Created: 2026-12-30

-- Earlier migrations shortened "state of qualifying license" to "sql", which reads as the
-- database language. This migration renames each column, constraint, index, and stored value
-- that used the short form. Renaming a column, constraint, or index does not rewrite a table.

ALTER TABLE states RENAME COLUMN can_be_sql TO can_be_qualifying_license_state;
ALTER TABLE states RENAME COLUMN can_be_sql_note TO can_be_qualifying_license_state_note;
ALTER TABLE states
    RENAME CONSTRAINT chk_states_live_requires_sql TO chk_states_live_requires_qualifying_license_state;
ALTER TABLE states
    RENAME CONSTRAINT states_can_be_sql_note_check TO states_can_be_qualifying_license_state_note_check;

ALTER TABLE practitioners
    RENAME COLUMN current_sql_state_code TO current_qualifying_license_state_code;
ALTER TABLE practitioners
    RENAME CONSTRAINT fk_practitioners_current_sql_state_code
    TO fk_practitioners_current_qualifying_license_state_code;
ALTER INDEX idx_practitioners_current_sql_state_code
    RENAME TO idx_practitioners_current_qualifying_license_state_code;

ALTER TABLE participation_applications
    RENAME COLUMN sql_state_code TO qualifying_license_state_code;
ALTER TABLE participation_applications
    RENAME CONSTRAINT fk_participation_applications_sql_state_code
    TO fk_participation_applications_qualifying_license_state_code;
ALTER INDEX idx_participation_applications_sql_queue
    RENAME TO idx_participation_applications_qualifying_license_state_queue;

-- The kind of an application that designates a new state of qualifying license
-- (Rule 3 §3.6(a)) was stored as 'change_sql'.
ALTER TABLE participation_applications DROP CONSTRAINT chk_participation_applications_kind;
UPDATE participation_applications
SET kind = 'change_qualifying_license_state'
WHERE kind = 'change_sql';
ALTER TABLE participation_applications
    ADD CONSTRAINT chk_participation_applications_kind
        CHECK (kind IN ('initial', 'change_qualifying_license_state'));

-- The reason a privilege ended because its holder designated a new state of qualifying
-- license (Rule 3 §3.6(d)) was stored as 'sql_changed'.
ALTER TABLE privileges DROP CONSTRAINT chk_privileges_deactivation_reason;
UPDATE privileges
SET deactivation_reason = 'qualifying_license_state_changed'
WHERE deactivation_reason = 'sql_changed';
ALTER TABLE privileges
    ADD CONSTRAINT chk_privileges_deactivation_reason CHECK (deactivation_reason IN
        ('qualifying_license_adverse_action', 'eligibility_withdrawn', 'qualifying_license_inactive',
         'qualifying_license_terminated', 'qualifying_license_state_changed', 'state_deactivated',
         'commission_deactivated'));
