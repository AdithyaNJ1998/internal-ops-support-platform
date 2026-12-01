# Voushify admin portal backend

FastAPI + PostgreSQL (psycopg 3). It runs the staff ops dashboard API and the customer ticket pages.

**What lives here:** staff, roles, tickets, ticket messages, internal notes, ticket events, ticket images
and consent requests. **What does not:** customer profiles, voushes, plans and voush attachments. Those stay
in Voushify and are read live through the Voushify ops API (`voushify_client.py`), never copied.
The real Voushify ops API does not exist yet, so a mock with made-up data is included (`mock_voushify/`).

## Run it locally (step by step)

You need Python 3.11+ and PostgreSQL 14+.

1. Get the code and a virtual environment:

       python -m venv .venv
       source .venv/bin/activate        # Windows: .venv\Scripts\activate
       pip install -r requirements-dev.txt

2. Settings: `cp .env.example .env` (Windows: `copy .env.example .env`), then edit `.env`:
   - the `DB_*` values (or `DATABASE_URL`) for your Postgres
   - `JWT_SECRET`: paste the output of `python -c "import secrets; print(secrets.token_urlsafe(48))"`
   - `INBOUND_EMAIL_SECRET`: any long random string (only needed to test inbound email)

3. Create the database and tables, with example staff and demo tickets:

       createdb voushify_admin          # or create it in pgAdmin
       python scripts/setup_db.py

   Run `python scripts/setup_db.py` again after every `git pull`: it applies new files in `db/` and never
   deletes data (`--reset` starts over, dev only). To change the database, add the next numbered file
   (`db/014_....sql`), written so it can run twice (`IF NOT EXISTS`); setup_db picks it up by itself.

4. Start the backend:

       uvicorn main:app --reload --port 8000

   With `VOUSHIFY_API_BASE_URL=inprocess` (the default) the mock Voushify runs inside the backend and its
   customer sign-in page is at http://localhost:8000/mock-voushify/mock/login, so this one server is all
   you need. (Optional: run the mock on its own with `uvicorn mock_voushify.app:app --port 8100` and set
   `VOUSHIFY_API_BASE_URL=http://localhost:8100`, to call it over HTTP like the real API.)
   The real ops API base URL must end in `/api` (for example `https://host/api`). The client appends
   `/ops/v1`, so the calls land on `/api/ops/v1`. Do not put `/ops/v1` in `VOUSHIFY_API_BASE_URL`.

5. Open http://localhost:8000/docs for the API docs.

6. Optional, to see the emails: run [Mailpit](https://mailpit.axllent.org/) (`mailpit`), set
   `MAIL_HOST=localhost`, `MAIL_PORT=1025`, `MAIL_USE_TLS=false` in `.env`, restart the backend and open
   http://localhost:8025.

### Example staff (development only)

Password for all: `Voushify-Demo-1!` (from `DEMO_PASSWORD`, set when `ENV` is not `production`).

| Email | Role |
|---|---|
| ava.agent@voushify.com, ben.agent@voushify.com | Agent |
| mia.manager@voushify.com | Manager |
| alex.admin@voushify.com | Admin |
| sam.superadmin@voushify.com | Super Admin |

### Being a customer locally

Customers sign in to Voushify, never to us. Locally the mock plays Voushify: open
http://localhost:8000/mock-voushify/mock/login (or "Sign in with Voushify" on the ticket pages), pick a person, and it redirects to the ticket pages
(`SUPPORT_APP_URL/support/handoff?token=...`). The same page lets you grant or decline consent requests as
that customer.

## Tests

    pytest

The tests create a throwaway database `voushify_test_<random>` (your DB user needs CREATEDB), use the
in-process mock, capture emails instead of sending them, and drop the database afterwards.

## How it works

- **Staff sign-in:** email + password (argon2 hashes), only `@voushify.com` addresses. A signed JWT
  (`typ=staff`, 8 hours by default) goes in `Authorization: Bearer`. No Google/Microsoft sign-in and no
  dev header login.
- **Roles** (Nov 3) live in the `roles` table: built-in Agent < Manager < Admin < Super Admin, the predefined
  Finance and Senior developer, and any role a Super Admin adds on the Staff and roles page (ticking what it
  can do from a checklist). A role's "Gets tickets" switch decides who is auto-assigned.
  Permissions are defined once in `permissions.PERMISSIONS` (key, label, group): to plug in a new action add
  one line there and `require("yourPermission")` on the route; the Staff page shows it, no migration needed.
  Defaults are in `permissions.DEFAULT_MATRIX`. Every ticket is auto-assigned ("Take ownership" is gone);
  the owner works on it, managers can work on any. Reopening a resolved ticket is manager-only
  (`reopenTickets`); customers can still reopen their own. Staff and roles: Admin and Super Admin.
- **Approvals** (Nov 3): fix tools that change money, plans or access (refund, change plan, suspend) need a
  manager's approval when the person lacks `approveActions`. Ticket statuses: Request sent -> Accepted or
  Declined -> Completed (the requester carries out the approved change). Approvals tab:
  `GET /api/staff/approvals`. Customers see these as "In progress".
  A request nobody answers in `APPROVAL_EXPIRE_HOURS` (default 72) expires, which is not a decline; the ticket
  goes back to In progress and the agent can ask again.
- **Resolving needs a note** on what was done or decided. The customer gets it as a reply and by email; on a
  reported-voush ticket it is an internal "Decision" note.
- **Fix tools by role:** each tool names its permission (`useFixTools`, `manageBilling`, `suspendAccounts`,
  `moderateVoushes`); a role only sees the tools it may use.
  Agent types (db/014): Billing agent (billing tools), Trust agent (reported voushes, suspend), IT agent
  (account fix tools). Auto-assign gives a ticket to someone whose role can use a tool suggested for its
  category first, so billing tickets reach billing agents.
- **Reported voushes are tickets** (topic Sharing and reports, source `reported_voush`), made automatically
  at startup, every 15 minutes and when the ticket list opens (`reported_tickets.py`). Internal notes only;
  the voushee never sees them. `REPORTED_VOUSH_TICKETS=false` turns it off.
- **Home company report** (`viewBusinessReport`: Admin, Super Admin, Finance): paying users, free vs paid,
  active users, monthly run rate, visits, vouch requests, for today / week to date / month to date / last 7
  / last 30 days or custom dates you pick (up to 366 days), compared with the period before; CSV summary or detailed (`routes/business.py`). The
  numbers come from `GET /ops/v1/metrics/users?date_from=&date_to=` on the Voushify ops API (made-up figures
  from `mock_voushify/metrics.py` until the real API exists).
- **Customer handoff:** Voushify redirects the signed-in customer to `/support/handoff?token=…` (short-lived,
  single-use). The page posts it to `POST /api/customer/session`; we verify it with the Voushify API and
  issue a customer JWT (`typ=customer`, 2 hours) that only sees that customer's own tickets.
- **Tickets:** reference `VS-1001`, `VS-1002`, … Statuses open, in_progress, waiting_on_user, resolved. Topics
  (categories) live in the `ticket_categories` table (`db/005_ticket_categories.sql`), grouped as Payment and
  billing, Technical issue, Voush operations, Satisfaction and suggestions, and Referrals (hidden placeholder).
  Staff with `manageCategories` (Manager, Admin and Super Admin by default) add, rename, hide and reorder them. Hiding a category moves its tickets to Others; restoring it moves those tickets back. Voush topics are not moved, because voush access depends on the topic.
  Only voush_requests and sharing_reports can ever show voush content (`VOUSH_TOPICS` in `tickets.py`). A resolved ticket that gets a
  customer reply (web or email) or is reopened goes back to open/in progress and `reopen_count` goes up
  (shown as once / twice / more than twice). Up to 3 images per ticket on a private disk, served only to that
  customer and to staff through signed-in routes.
- **Voush visibility** (voush_requests and sharing_reports tickets only; other topics show none):
  public + reported → text shown; network/restricted → text only after the customer granted consent for this
  ticket; anything else → never shown. Consent is created in Voushify by our backend
  (`POST /api/staff/tickets/{ref}/consent`), the customer answers inside Voushify, and we poll its status.
- **Email:** ticket received, staff reply and consent request, over SMTP like the Voushify app, subject
  `[VS-####] …`. Replies come back through `POST /api/inbound/email` `{from, subject, body}` with header
  `X-Inbound-Secret`; the reference in the subject picks the ticket, and the sender must be the ticket's
  customer (otherwise 404, nothing stored).

## API overview

| Area | Calls |
|---|---|
| Staff auth | `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/password` |
| Staff management (manageRoles) | `GET/POST /api/admin/staff`, `PATCH /api/admin/staff/{id}` (role, is_active, name, password), `GET /api/roles`, `GET /api/staff/assignees` |
| Tickets | `GET /api/staff/tickets?status=&reference=&customer=&date_from=&date_to=&owner=&topic=`, `GET /api/staff/tickets/{ref}`, `POST …/status`, `POST …/assign`, `POST …/take`, `POST …/messages {body, internal}`, `GET …/attachments/{id}`, `GET /api/staff/overview` |
| Voushify data | `GET /api/staff/tickets/{ref}/customer`, `GET …/voushes`, `GET/POST …/consent`, `GET /api/staff/reported-voushes` |
| Customer | `POST /api/customer/session {token}`, `GET /api/customer/me`, `GET /api/customer/topics`, `GET/POST /api/customer/tickets` (multipart, `images` ×3), `GET /api/customer/tickets/{ref}`, `POST …/messages`, `POST …/reopen`, `POST …/images`, `GET …/attachments/{id}` |
| Categories | `GET /api/staff/categories`, `POST /api/admin/categories`, `PATCH /api/admin/categories/{key}`, `PUT /api/admin/categories/order` (manageCategories) |
| Inbound email | `POST /api/inbound/email` |

## Teammates: run it on your machine

Everything a teammate needs is in the repos: no files from someone else's laptop.

1. `git pull` both repos (backend and frontend), same branch.
2. Backend: venv + `pip install -r requirements-dev.txt`, `.env` from `.env.example` (set `DB_PASSWORD` and
   `JWT_SECRET`), create the database, `python scripts/setup_db.py`, `uvicorn main:app --reload --port 8000`.
3. Frontend: `npm install`, `.env.local` from `.env.example`, `npm run dev`.
4. Staff: http://localhost:5173/ops/login (example staff above). Customers: http://localhost:5173/support.

## Shared demo on Render (one database for everyone)

For a team demo before the real Voushify API exists, deploy the backend with `ENV=staging` and
`VOUSHIFY_API_BASE_URL=inprocess` (mock inside the backend; demo logins and test tools work, the mock
sign-in page is at `<backend>/mock-voushify/mock/login`), run `python scripts/setup_db.py` once with demo
data, and point the frontend's `VITE_API_BASE` at it. Everyone then shares that one database.
Note: the mock keeps its changes (merges, plan changes) in memory, so a restart puts them back.

## Deploying on Render

`render.yaml` defines the web service, a Postgres database and a 1 GB disk for images.
- Build: `pip install -r requirements.txt`
- Before each deploy: `python scripts/setup_db.py --no-demo` (creates missing tables, never drops)
- Start: `uvicorn main:app --host 0.0.0.0 --port $PORT --proxy-headers`
- Set in the dashboard: `CORS_ORIGINS` (the frontend URL), `SUPPORT_APP_URL`, `VOUSHIFY_API_BASE_URL`
  (the real ops API, ending in `/api`), `VOUSHIFY_API_KEY`, `MAIL_USERNAME`, `MAIL_PASSWORD` (Brevo SMTP).
  `JWT_SECRET` and `INBOUND_EMAIL_SECRET`
  are generated; give the inbound secret to whatever forwards replies (e.g. Brevo inbound parsing).
- First Super Admin: open a Render shell and run
  `python scripts/setup_db.py --create-superadmin you@voushify.com "Your Name"`.
- `ENV=production` refuses to start with the in-process mock.

All settings are listed with comments in `.env.example`.
