-- Migration: the scanned version of a document
-- Created: 2026-11-05

-- The object version the scan result belongs to. An upload link can be used
-- again until it expires, making a new version; only this one is ever served.
ALTER TABLE documents ADD COLUMN scanned_version_id TEXT;
