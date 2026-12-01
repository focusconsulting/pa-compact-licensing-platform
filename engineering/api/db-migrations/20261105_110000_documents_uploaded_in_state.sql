-- Migration: the state a document was uploaded for
-- Created: 2026-11-05

-- The state in the request's path when state staff upload; NULL for a PA's upload.
-- A document that no record owns yet belongs to that state. The uploader's own state
-- is not used: staff can hold permissions in another state, and their state can change.
ALTER TABLE documents ADD COLUMN uploaded_in_state TEXT REFERENCES states (code);

CREATE INDEX idx_documents_uploaded_in_state ON documents (uploaded_in_state);
