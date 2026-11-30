-- Reda, 27 Oct: when a customer reopens a ticket it must go to a different person, and on the
-- third reopen it is escalated. Safe to re-run.
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS escalated boolean NOT NULL DEFAULT false;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS escalated_at timestamptz;
CREATE INDEX IF NOT EXISTS tickets_escalated_idx ON tickets (escalated) WHERE escalated;

-- Everyone who owned a ticket before the customer reopened it. They cannot take or be given it again.
CREATE TABLE IF NOT EXISTS ticket_past_owners (
    ticket_id   bigint NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    staff_id    bigint NOT NULL REFERENCES staff(id) ON DELETE CASCADE,
    released_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ticket_id, staff_id)
);
