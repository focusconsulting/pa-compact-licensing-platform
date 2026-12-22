-- Migration: stop if any payment.declined event is still being delivered
-- Created: 2026-12-16

-- The payment.declined event type is removed from the code: Stripe Checkout tells the API
-- nothing about a declined card. The Worker cannot deliver an event whose type the code no
-- longer has, so this migration stops the release while any such event is waiting.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM domain_events e
        WHERE e.type = 'payment.declined'
          AND (
              e.dispatched_at IS NULL
              OR EXISTS (
                  SELECT 1 FROM domain_event_deliveries d
                  WHERE d.event_id = e.event_id AND d.handled_at IS NULL
              )
          )
    ) THEN
        RAISE EXCEPTION 'payment.declined events are still being delivered';
    END IF;
END
$$;
