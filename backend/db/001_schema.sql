-- Voushify admin portal schema. Holds ONLY admin-portal data: staff, tickets, messages,
-- internal notes, events, attachments and consent requests. Customer profiles, voushes and
-- plans live in Voushify and are read through the Voushify ops API, never copied here.
-- Safe to re-run: everything is CREATE ... IF NOT EXISTS.

CREATE TABLE IF NOT EXISTS staff (
    id            bigserial PRIMARY KEY,
    email         text NOT NULL,
    name          text NOT NULL,
    password_hash text NOT NULL,
    role          text NOT NULL CHECK (role IN ('agent', 'manager', 'admin', 'superadmin')),
    is_active     boolean NOT NULL DEFAULT true,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS staff_email_lower_uq ON staff (lower(email));

-- VS-1001, VS-1002, ...
CREATE SEQUENCE IF NOT EXISTS ticket_reference_seq START 1001;

CREATE TABLE IF NOT EXISTS tickets (
    id               bigserial PRIMARY KEY,
    reference        text NOT NULL UNIQUE DEFAULT ('VS-' || nextval('ticket_reference_seq')),
    customer_user_id text NOT NULL,           -- the Voushify user id (no other customer data kept)
    customer_email   text NOT NULL,           -- needed to email the customer about this ticket
    customer_name    text NOT NULL DEFAULT '',
    topic            text NOT NULL CHECK (topic IN ('account_login', 'verification', 'voush_requests',
                                                     'sharing_reports', 'billing', 'other')),
    subject          text NOT NULL,
    description      text NOT NULL,
    status           text NOT NULL DEFAULT 'open'
                     CHECK (status IN ('open', 'in_progress', 'waiting_on_user', 'resolved')),
    owner_id         bigint REFERENCES staff(id),
    reopen_count     integer NOT NULL DEFAULT 0 CHECK (reopen_count >= 0),
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    resolved_at      timestamptz
);
CREATE INDEX IF NOT EXISTS tickets_customer_idx ON tickets (customer_user_id);
CREATE INDEX IF NOT EXISTS tickets_status_idx ON tickets (status);
CREATE INDEX IF NOT EXISTS tickets_created_idx ON tickets (created_at);

CREATE TABLE IF NOT EXISTS ticket_messages (
    id          bigserial PRIMARY KEY,
    ticket_id   bigint NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    author_type text NOT NULL CHECK (author_type IN ('user', 'ops')),
    staff_id    bigint REFERENCES staff(id),
    visibility  text NOT NULL DEFAULT 'public' CHECK (visibility IN ('public', 'internal')),
    via         text NOT NULL DEFAULT 'web' CHECK (via IN ('web', 'email')),
    body        text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT user_messages_are_public CHECK (author_type = 'ops' OR visibility = 'public'),
    CONSTRAINT ops_messages_have_staff CHECK (author_type = 'user' OR staff_id IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS ticket_messages_ticket_idx ON ticket_messages (ticket_id, created_at);

CREATE TABLE IF NOT EXISTS ticket_events (
    id         bigserial PRIMARY KEY,
    ticket_id  bigint NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    staff_id   bigint REFERENCES staff(id),       -- NULL when the customer or the system did it
    kind       text NOT NULL,                     -- created, status_changed, owner_changed, reopened, consent_requested
    old_value  text,
    new_value  text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ticket_events_ticket_idx ON ticket_events (ticket_id, created_at);

CREATE TABLE IF NOT EXISTS ticket_attachments (
    id           bigserial PRIMARY KEY,
    ticket_id    bigint NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    storage_key  text NOT NULL UNIQUE,            -- file name on the private disk, never a public URL
    filename     text NOT NULL,
    content_type text NOT NULL,
    size_bytes   integer NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ticket_attachments_ticket_idx ON ticket_attachments (ticket_id);

CREATE TABLE IF NOT EXISTS consent_requests (
    id                  bigserial PRIMARY KEY,
    ticket_id           bigint NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    voushify_consent_id text NOT NULL UNIQUE,     -- the id Voushify returned; Voushify owns the answer
    requested_by        bigint NOT NULL REFERENCES staff(id),
    status              text NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'granted', 'declined', 'expired', 'closed')),
    created_at          timestamptz NOT NULL DEFAULT now(),
    checked_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS consent_requests_ticket_idx ON consent_requests (ticket_id, created_at);
