# Internal Ops Support Platform

A backend API for running customer support and internal operations at a startup or enterprise. Customers raise and
follow support tickets; internal staff (agents, managers, admins, super admins) triage, own, resolve and close them,
manage customer accounts, review reports, and control who can do what through an editable role/permission matrix.

Built with **FastAPI** and **PostgreSQL**. Interactive API docs are served at `/docs`.

## Features

What the code actually does:

- **Authentication**: email + password login (argon2 hashes) returning short-lived signed JWTs. Role and active flag
  are re-read from the database on every request, so a deactivated employee loses access immediately.
- **Customer ticket portal**: create tickets in plan-allowed categories, list/summary of own tickets, threaded public
  messages, activity timeline, file attachments, thumbs up/down rating (once), and reopen within 7 days of resolution.
- **Staff ticket workflow**: search/filter tickets (query, status, priority, type, owner, tab, paging), atomic
  "take ownership", assign, change status/priority, public replies and private internal notes, resolve, close.
  Statuses: `new`, `in_progress`, `waiting_on_customer`, `resolved`, `closed`.
- **Ownership rules** enforced in one reusable function: agents act only on their own tickets, managers on any open
  ticket, closed tickets are view-only, and after Resolved only Close is allowed.
- **Plan-based access**: plans `free`, `basic`, `pro`, `premium` decide which ticket categories a customer may use.
  The plan always comes from the signed-in account, never from the request.
- **Customer management (staff)**: search customers, view a customer profile, change plan, merge duplicate accounts.
- **Endorsement privacy**: customer endorsements are visible to staff according to visibility and per-ticket consent;
  hidden ones are returned without the sensitive fields.
- **Manager dashboards and reports**: overview, reports over a chosen number of days, CSV export, home and sales views.
- **Access management**: list/update employees, read/edit the role-permission matrix (Super Admin), admin audit log.
- **Ticket categories**: public list, plus admin create/update/delete.
- **Auditing**: every ticket write adds a `ticket_activity` row in the same transaction; admin changes go to
  `admin_audit_log`.
- **Safe uploads**: size, extension and file-signature checks, random storage names, served as downloads.
- **Consistent errors**: every error is `{"detail": "a plain sentence"}`.

## Tech stack / architecture

| Layer | Technology |
|---|---|
| API | FastAPI + Uvicorn |
| Database | PostgreSQL 14+ via psycopg 3 with a connection pool |
| Auth | JWT (PyJWT), argon2 password hashing |
| Config | pydantic-settings, `.env` file |
| Tests | pytest + FastAPI TestClient against a throwaway PostgreSQL database |
| Deploy | Render Blueprint (`render.yaml`), or any host that can run Uvicorn |

```
main.py            FastAPI app, CORS, error handlers, router registration
config.py          settings loaded from environment / .env
database.py        PostgreSQL connection pool
security.py        password hashing and JWT helpers
auth.py            current-user resolution (token or dev header)
permissions.py     roles, permissions, plan ranks
workflow.py        ticket status and ownership rules
tickets_core.py    shared ticket queries and reference parsing
endorsements.py    endorsement reads with privacy rules
audit.py           audit/activity helpers
routes/            auth, customers (tickets), attachments, staff_tickets, staff_customers,
                   staff_reports, admin, ticket_categories
db/                001_schema.sql, 002_plan_basic.sql, 003_seed.sql, 004_demo_data.sql, reset_dev.sql
scripts/setup_db.py  applies the SQL files in order (idempotent)
tests/             pytest suite
render.yaml        Render Blueprint; RENDER_STEPS.md has the manual route
```

## Prerequisites

- Python 3.11+
- PostgreSQL 14+ and a user that can create databases (needed for tests)

## Setup and install

```bash
git clone https://github.com/AdithyaNJ1998/internal-ops-support-platform.git
cd internal-ops-support-platform
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # edit DB_* values and JWT_SECRET
createdb internal_ops
python scripts/setup_db.py           # schema, reference data and demo data
```

- `python scripts/setup_db.py --no-demo` skips demo people and tickets.
- `python scripts/setup_db.py --reset` drops all support tables first (local development only).

## Environment variables

See `.env.example` for a full template. Never commit a real `.env`.

| Variable | Purpose |
|---|---|
| `ENV` | `dev` enables demo password setup (and, with the next flag, the dev header) |
| `DEV_AUTH_ENABLED` | With `ENV=dev`, allows `X-Dev-User-Id: <id>` instead of a token. Keep `false` otherwise |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | PostgreSQL connection |
| `DATABASE_URL` | Optional full URL; replaces the five `DB_*` values |
| `DB_POOL_MIN`, `DB_POOL_MAX` | Connection pool size |
| `JWT_SECRET` | **Required.** Long random value: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `JWT_EXPIRE_MINUTES` | Token lifetime |
| `CORS_ORIGINS` | Comma-separated allowed browser origins |
| `UPLOAD_DIR`, `MAX_UPLOAD_BYTES`, `MAX_ATTACHMENTS_PER_TICKET` | Attachment storage and limits |
| `DEMO_PASSWORD` | Password given to demo users by `setup_db.py` (dev only) |

## Running locally

```bash
uvicorn main:app --reload --port 8000
```

Open http://localhost:8000/docs. Health check: `GET /api/health` returns `{"status":"ok"}`.

### Usage examples

```bash
# Log in (demo staff user) and keep the token
TOKEN=$(curl -s -X POST http://localhost:8000/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"alex@example.com","password":"<DEMO_PASSWORD>"}' | python -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')

# Who am I
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/auth/me

# Staff: list open tickets
curl -H "Authorization: Bearer $TOKEN" "http://localhost:8000/api/staff/tickets?status=new&limit=20"

# Staff: resolve a ticket
curl -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"resolution":"Fixed the configuration."}' http://localhost:8000/api/staff/tickets/OPS-1042/resolve
```

Check `/docs` for the exact request and response schemas of each endpoint.

## Running the tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Tests create a throwaway database `internal_ops_test_<random>` on the server from your `.env`, load schema and demo
data, and drop it afterwards. They never touch `DB_NAME`.

## Demo logins (development only)

`scripts/setup_db.py` gives every demo user the password in `DEMO_PASSWORD` (default `OpsDemo-Pass-1!`)
when `ENV=dev`. This is demo data only. Never use it, or the demo data, in a real environment.

| Who | Email | Role or plan |
|---|---|---|
| Alex Garcia | alex@example.com | Agent |
| Sam Patel | sam@example.com | Agent |
| Chris Wong | chris@example.com | Agent |
| Morgan Lee | morgan@example.com | Manager |
| Jordan Park | jordan@example.com | Admin |
| Taylor Reed | taylor@example.com | Super Admin |
| Priya S. | priya@email.com | Customer, Pro (also dan.k, mei.l, omar.r, lena.b @email.com) |
| Nina T. | nina.t@email.com | Customer, Basic |
| Ravi M. | ravi.m@email.com | Customer, Free |
| Priya S. (old account) | priya.old@email.com | Duplicate account for the merge demo |

## How it works

- Ticket reference is `OPS-<id>` (for example OPS-1042). The first new ticket is OPS-1046. Routes use the reference.
- Plans are free, basic, pro, premium. Free has no support access. Basic may raise only the two Basic
  categories (placeholders until confirmed). Pro raises the three main categories. Premium counts as Pro.
  The plan always comes from the signed-in account, never from the request.
- Statuses: new, in_progress, waiting_on_customer, resolved, closed. Nothing closes a ticket automatically.
  Closing is a manual step and only from resolved.
- Ownership rule (one reusable function, used by every staff write): agents act only on tickets they own,
  an unowned ticket must be taken first (atomic, so exactly one agent wins), managers act on any open ticket,
  closed tickets are view only, and after Resolved only Close is allowed.
- Customers see public messages and a short list of events. Private notes never leave the server.
- Every write adds a `ticket_activity` row in the same transaction. Admin changes go in `admin_audit_log`.
- Reopen: a customer can reopen a Resolved or Closed ticket within 7 days of `resolved_at`, with a reason.
  It returns to In progress with the same owner. Rating: thumbs up or down, once.
- The permission matrix is stored in `role_permissions` and a Super Admin edits it.
- Errors always look like `{"detail": "a plain sentence"}`.

## Endpoints (all under /api)

Auth: `POST /auth/login`, `GET /auth/me`.

Customer: `GET /ticket-categories`, `POST /tickets`, `GET /tickets`, `GET /tickets/summary`, `GET /tickets/{ref}`,
`GET|POST /tickets/{ref}/messages`, `GET /tickets/{ref}/activity`, `POST /tickets/{ref}/rating`,
`POST /tickets/{ref}/reopen`, `POST /tickets/{ref}/attachments`, `GET /tickets/{ref}/attachments/{id}`.

Staff tickets: `GET /staff/employees`, `GET /staff/tickets` (q, status, priority, type, owner, tab, limit, offset),
`GET /staff/tickets/{ref}`, and `POST /staff/tickets/{ref}/` followed by `assign`, `status`, `priority`,
`messages`, `resolve`, `close`, `fix-tools/{tool_id}` or `attachments`. Download with
`GET /staff/tickets/{ref}/attachments/{id}`.

Manager and reports: `GET /staff/overview`, `GET /staff/reports?days=`, `GET /staff/reports/export.csv`,
`GET /staff/home`, `GET /staff/sales`. Home and Sales mark every number as database, estimate or sample.

Customers: `GET /staff/customers?q=`, `GET /staff/customers/{id}`, `POST /staff/customers/{id}/plan`,
`POST /staff/customers/{id}/merge`.

Access management: `GET /admin/employees`, `PATCH /admin/employees/{id}`, `GET|PUT /admin/permissions`,
`GET /admin/audit`.

Categories (admin and above for writes): `GET /ticket-categories/all`, `POST|PUT|DELETE /ticket-categories`.

## API endpoints (all under `/api`)

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/login`, `GET /auth/me` |
| Categories | `GET /ticket-categories`, `GET /ticket-categories/all`, `GET /ticket-categories/{id}`, `POST /ticket-categories`, `PUT/DELETE /ticket-categories/{id}` (admin+) |
| Customer tickets | `POST /tickets`, `GET /tickets`, `GET /tickets/summary`, `GET /tickets/{ref}`, `GET/POST /tickets/{ref}/messages`, `GET /tickets/{ref}/activity`, `POST /tickets/{ref}/rating`, `POST /tickets/{ref}/reopen` |
| Customer attachments | `POST /tickets/{ref}/attachments`, `GET /tickets/{ref}/attachments/{id}` |
| Staff tickets | `GET /staff/employees`, `GET /staff/tickets`, `GET /staff/tickets/{ref}`, `POST /staff/tickets/{ref}/assign`, `/status`, `/priority`, `/messages`, `/resolve`, `/close`, `/fix-tools/{tool_id}` |
| Staff attachments | `POST /staff/tickets/{ref}/attachments`, `GET /staff/tickets/{ref}/attachments/{id}` |
| Reports | `GET /staff/overview`, `GET /staff/reports?days=`, `GET /staff/reports/export.csv`, `GET /staff/home`, `GET /staff/sales` |
| Customers | `GET /staff/customers?q=`, `GET /staff/customers/{id}`, `POST /staff/customers/{id}/plan`, `POST /staff/customers/{id}/merge` |
| Access management | `GET /admin/employees`, `PATCH /admin/employees/{id}`, `GET/PUT /admin/permissions`, `GET /admin/audit` |

## Deployment

`render.yaml` is a Render Blueprint defining a web service (`internal-ops-api`) and a PostgreSQL database
(`internal-ops-db`). The start command runs `python scripts/setup_db.py` (idempotent) then Uvicorn. Render
generates `JWT_SECRET`, wires `DATABASE_URL` from the database, and prompts for `DEMO_PASSWORD` and `CORS_ORIGINS`.
See `RENDER_STEPS.md` for the manual route. On other hosts: provide the env vars, run `python scripts/setup_db.py`,
then `uvicorn main:app --host 0.0.0.0 --port $PORT`.

Notes: local-disk uploads (`UPLOAD_DIR`) are not persistent on most free hosts; use persistent storage in production.
Never run with `ENV=dev` / `DEV_AUTH_ENABLED=true` or the demo data in a real environment.

## Not done yet

Object storage for attachments, email notifications, login rate limiting, and password reset.
Endorsement data and Home/Sales analytics beyond what is in this database are sample data.

## License

MIT. See [LICENSE](LICENSE).
