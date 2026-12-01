# Internal Ops Support Platform

Customers raise support tickets. Staff assign them, resolve them, and report on the queue.

This repository is the ops dashboard and its API in one place:

- `frontend/` — React, TypeScript and Vite. Staff use `/ops`. Customers use `/support`.
- `backend/` — FastAPI and PostgreSQL (psycopg 3). Customer profiles and voushes are read live from the Voushify ops API. Until that API is available, the backend ships a mock (`mock_voushify`) and a customer handoff at `/mock-voushify/mock/login`.

The look and behaviour follow the capstone team's dashboard. Fixes from the QA pass are listed in the pull request.

## Demo logins

Password for every demo account: `Voushify-Demo-1!`

| Email | Role |
|---|---|
| ava.agent@voushify.com | Agent |
| ben.agent@voushify.com | Agent |
| mia.manager@voushify.com | Manager |
| alex.admin@voushify.com | Admin |
| sam.superadmin@voushify.com | Super Admin |

Demo passwords are created only when `ENV` is not `production`. The Render blueprint uses `ENV=staging` so these logins work on the shared demo.

Customers do not have passwords here. Open `http://localhost:8000/mock-voushify/mock/login`, pick a person, and the mock sends them to `/support/handoff`.

## Run it locally

You need Python 3.11+, Node 20+ and PostgreSQL 14+.

```bash
# Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
# Set DB_* (or DATABASE_URL) and JWT_SECRET, then:
createdb voushify_admin
python scripts/setup_db.py
uvicorn main:app --reload --port 8000

# Frontend, in another terminal
cd frontend
npm ci
cp .env.example .env.local
npm run dev
```

- Staff: http://localhost:5173/ops/login
- Customers: http://localhost:5173/support
- API docs: http://localhost:8000/docs
- Mock Voushify sign-in: http://localhost:8000/mock-voushify/mock/login

`pytest` in `backend/` creates a throwaway database (the DB user needs CREATEDB). Frontend checks: `npm run build`, `npx tsc --noEmit`, `npx eslint .`.

A production frontend build **fails** if `VITE_API_BASE` is unset. Local `npm run dev` still defaults to `http://localhost:8000/api`.

## Deploy

### Frontend on Vercel

1. Import this repository. Set the root directory to `frontend`.
2. Framework preset: Vite. Build command: `npm run build`. Output: `dist`.
3. Set `VITE_API_BASE` to the Render API origin plus `/api`, for example `https://internal-ops-api.onrender.com/api`.
4. `frontend/vercel.json` rewrites every path to `index.html`, so refreshing `/ops/tickets/VS-1042` stays in the app.

### Backend and Postgres on Render

1. New Blueprint. Point it at this repository. Render reads the root `render.yaml`.
2. That file creates the web service `internal-ops-api` (`rootDir: backend`) and the database `internal-ops-db`.
3. The pre-deploy command is `python scripts/setup_db.py`, which applies schema, migrations and the demo seed (staff logins and sample tickets).
4. Set `CORS_ORIGINS` to the Vercel origin, for example `https://your-app.vercel.app`. `CORS_ORIGIN_REGEX` already allows `https://*.vercel.app` so preview URLs work.
5. Set `SUPPORT_APP_URL` to the same Vercel origin. Email links and the mock sign-in redirect use it.
6. `ENV=staging` keeps demo logins and the in-process mock. For a real cutover, set `ENV=production`, set `VOUSHIFY_API_BASE_URL` to the real ops API (it must end in `/api`; the client appends `/ops/v1`) and `VOUSHIFY_API_KEY`, and change the pre-deploy command to `python scripts/setup_db.py --no-demo`.

Do not commit `.env` files. Copy `backend/.env.example` and `frontend/.env.example`.

## What staff can do

Agents work tickets and use the fix tools their role allows. Managers assign, reopen, approve sensitive changes, see the team overview, and edit categories. Admins manage staff and roles and can view the queue; they do not reply or resolve. Super Admin has every permission.

Reported voushes become tickets on Sharing and reports. Removing a reported voush uses the Voushify action `remove`.
