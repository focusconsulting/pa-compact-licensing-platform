-- Local users, loaded by `just seed` (local tooling, never a migration; constitution Principle IV).
-- Safe to rerun. Each user signs in through the local Cognito mock, which is seeded with the same emails.

INSERT INTO users (email, given_name, family_name, role, state_code, is_active, created_by)
SELECT v.email, v.given_name, v.family_name, v.role, v.state_code, v.is_active, system.id
FROM (VALUES ('alex.admin@example.org', 'Alex', 'Admin', 'admin', NULL, TRUE),
             ('blair.admin@example.org', 'Blair', 'Admin', 'admin', NULL, TRUE),
             ('casey.admin@example.org', 'Casey', 'Admin', 'admin', NULL, TRUE),
             ('devon.admin@example.org', 'Devon', 'Admin', 'admin', NULL, TRUE),
             ('inactive@example.com', 'Inactive', 'User', 'admin', NULL, FALSE),
             ('backfill@example.com', 'Backfill', 'User', 'compact_admin', NULL, TRUE))
         AS v (email, given_name, family_name, role, state_code, is_active)
CROSS JOIN (SELECT id FROM users WHERE email = 'system@pa-compact.invalid') AS system
ON CONFLICT (email) DO NOTHING;
