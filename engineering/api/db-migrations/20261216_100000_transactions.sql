-- Migration: card payments for privilege requests
-- Created: 2026-12-16
-- Conventions: engineering/adrs/0005-data-model-conventions.md
-- Dictionary:  engineering/docs/data-model.md

-- One payment a PA started for one or more privilege requests. The API makes the row's
-- public_id and idempotency_key before it calls the provider to create the checkout, then
-- writes the row and its line items once the call returns, so every row has the
-- provider's reference. The provider's signed event later marks it paid or expired. A PA
-- who starts again gets a new row.
CREATE TABLE transactions (
    id               BIGSERIAL   PRIMARY KEY,
    public_id        UUID        NOT NULL DEFAULT gen_random_uuid() UNIQUE,
    practitioner_id  BIGINT      NOT NULL,
    status           TEXT        NOT NULL DEFAULT 'initiated',
    -- The sum of the transaction's line items.
    amount_cents     INTEGER     NOT NULL,
    -- The provider's ID for the checkout, such as a Stripe Checkout Session ID.
    provider_ref     TEXT        NOT NULL UNIQUE,
    -- Sent with the request that creates the checkout, so a retried request cannot
    -- create a second one.
    idempotency_key  UUID        NOT NULL DEFAULT gen_random_uuid() UNIQUE,
    paid_at          TIMESTAMPTZ,
    expired_at       TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by       BIGINT      NOT NULL,
    updated_at       TIMESTAMPTZ NOT NULL,
    updated_by       BIGINT      NOT NULL,
    CONSTRAINT chk_transactions_status
        CHECK (status IN ('initiated', 'paid', 'expired')),
    CONSTRAINT chk_transactions_amount_cents CHECK (amount_cents > 0),
    CONSTRAINT chk_transactions_paid CHECK (status <> 'paid' OR paid_at IS NOT NULL),
    CONSTRAINT chk_transactions_expired CHECK (status <> 'expired' OR expired_at IS NOT NULL),
    CONSTRAINT fk_transactions_practitioner_id FOREIGN KEY (practitioner_id) REFERENCES practitioners (id),
    CONSTRAINT fk_transactions_created_by FOREIGN KEY (created_by) REFERENCES users (id) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT fk_transactions_updated_by FOREIGN KEY (updated_by) REFERENCES users (id) DEFERRABLE INITIALLY IMMEDIATE
);

CREATE INDEX idx_transactions_practitioner_id ON transactions (practitioner_id);

-- What a transaction charged, one fee for one request per row. The amount is copied from
-- the fee schedule when the checkout is created, so the row keeps what was charged after
-- the schedule changes. A fee of $0 has no row.
CREATE TABLE transaction_line_items (
    id                    BIGSERIAL   PRIMARY KEY,
    transaction_id        BIGINT      NOT NULL,
    privilege_request_id  BIGINT      NOT NULL,
    -- The state the fee is paid to; NULL is the Commission.
    state_code            CHAR(2),
    fee_type              TEXT        NOT NULL,
    amount_cents          INTEGER     NOT NULL,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by            BIGINT      NOT NULL,
    updated_at            TIMESTAMPTZ NOT NULL,
    updated_by            BIGINT      NOT NULL,
    CONSTRAINT uq_transaction_line_items_fee
        UNIQUE NULLS NOT DISTINCT (transaction_id, privilege_request_id, state_code, fee_type),
    CONSTRAINT chk_transaction_line_items_fee_type
        CHECK (fee_type IN ('participation', 'privilege', 'renewal')),
    CONSTRAINT chk_transaction_line_items_amount_cents CHECK (amount_cents > 0),
    CONSTRAINT fk_transaction_line_items_transaction_id FOREIGN KEY (transaction_id) REFERENCES transactions (id),
    CONSTRAINT fk_transaction_line_items_privilege_request_id FOREIGN KEY (privilege_request_id) REFERENCES privilege_requests (id),
    CONSTRAINT fk_transaction_line_items_state_code FOREIGN KEY (state_code) REFERENCES states (code),
    CONSTRAINT fk_transaction_line_items_created_by FOREIGN KEY (created_by) REFERENCES users (id) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT fk_transaction_line_items_updated_by FOREIGN KEY (updated_by) REFERENCES users (id) DEFERRABLE INITIALLY IMMEDIATE
);

CREATE INDEX idx_transaction_line_items_privilege_request_id ON transaction_line_items (privilege_request_id);
-- A state's list of the fees paid to it.
CREATE INDEX idx_transaction_line_items_state_code ON transaction_line_items (state_code);

SELECT add_audit_columns_trigger(t)
FROM unnest(ARRAY ['transactions', 'transaction_line_items']) AS t;

-- Line items are written once with their transaction and never change.
SELECT create_history_table('transactions');
