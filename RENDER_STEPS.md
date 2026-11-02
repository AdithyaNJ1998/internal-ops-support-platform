# Deploying internal-ops-support-platform on Render (manual route)

Use this if the Blueprint route (New > Blueprint, pointing at `render.yaml`) fails. The free Postgres database is
created first, then the web service. Never put secret values in the repo or in chat. Type them into Render only.

Repo: https://github.com/AdithyaNJ1998/internal-ops-support-platform (branch `main`).
Render needs access to the private repo: connect GitHub in Render and grant it this one repository.

## Route A: Blueprint

1. Render dashboard > New > Blueprint.
2. Pick the repo `AdithyaNJ1998/internal-ops-support-platform`, branch `main`. Render reads `render.yaml`.
3. When prompted, enter `DEMO_PASSWORD` and `CORS_ORIGINS` (these are the two `sync: false` values).
4. Apply. Render creates database `internal-ops-db` and web service `internal-ops-api`. `JWT_SECRET` is generated and
   `DATABASE_URL` is wired from the database.

## Route B: manual

### 1. Database

- Dashboard > New > PostgreSQL
- Name: `internal-ops-db`
- Database: `internal_ops`
- User: `internal_ops`
- Region: Oregon (US West)
- PostgreSQL version: default
- Instance type: Free
- Create Database, wait until it is Available.
- Copy the **Internal Database URL** (it starts with `postgresql://` and uses a host starting with `dpg-`).
  The web service must be in the same region (Oregon) to use the internal URL.

### 2. Web service

- Dashboard > New > Web Service > Build and deploy from a Git repository
- Repository: `AdithyaNJ1998/internal-ops-support-platform`
- Branch: `main`
- Name: `internal-ops-api`
- Language / Runtime: Python 3
- Region: Oregon (US West)
- Root directory: leave empty
- Build command: `pip install -r requirements.txt`
- Start command: `python scripts/setup_db.py && uvicorn main:app --host 0.0.0.0 --port $PORT`
- Instance type: Free
- Advanced > Health check path: `/api/health`
- Advanced > Auto-deploy: on commit (or off if you prefer manual deploys)

### 3. Environment variables (Environment tab)

| Name | Value | Notes |
|---|---|---|
| `PYTHON_VERSION` | `3.13.5` | Tested version. Must be a full x.y.z. |
| `ENV` | `dev` | Only so `setup_db.py` applies the demo password to the demo users. |
| `DEV_AUTH_ENABLED` | `false` | Keeps the X-Dev-User-Id bypass off. |
| `DATABASE_URL` | the Internal Database URL from step 1 | Secret. Paste from Render, do not commit. |
| `JWT_SECRET` | a long random value | Secret. Use Render's Generate button, or run `python -c "import secrets; print(secrets.token_urlsafe(48))"`. |
| `DEMO_PASSWORD` | your chosen demo login password | Secret. Gives all 14 demo users this password. If empty, no demo password is set. |
| `CORS_ORIGINS` | `https://your-frontend.example.com` | Comma separated browser origins, no trailing slash. Placeholder until the frontend URL is known. |
| `UPLOAD_DIR` | `/tmp/uploads` | Not persistent on the free plan. |
| `DB_POOL_MAX` | `5` | Keeps connections low on the free database. |

Optional: `JWT_EXPIRE_MINUTES` (default 60), `MAX_UPLOAD_BYTES` (default 5242880), `MAX_ATTACHMENTS_PER_TICKET` (default 10).

### 4. Deploy and check

- Create Web Service. The deploy log should show `applied 001_schema.sql` through `applied 004_demo_data.sql`,
  `set the demo password on 14 user(s)` (first deploy only), `done`, then `Uvicorn running`.
- Open `https://internal-ops-api.onrender.com/api/health`. Expected: `{"status":"ok"}`.
  (If the name is taken Render adds a suffix. Use the URL shown on the service page.)
- API docs: `/docs`. Log in with `alex@example.com` (agent) and the `DEMO_PASSWORD` you set.

## Things to know on the free plan

- The web service sleeps after about 15 minutes idle. The first request after that takes roughly a minute.
- The free Postgres database expires 30 days after creation (with a short grace period). Upgrade or recreate before then.
- No persistent disk: attachments in `/tmp/uploads` disappear on every restart or deploy.
- Restarts are safe. `setup_db.py` re-applies the SQL files, which only create missing things, and skips the demo data
  once it exists. Edits made through the app are kept. It never drops anything (`--reset` is not used).
- To connect from your own computer with psql, use the database's External Database URL and, if you used the Blueprint,
  remove `ipAllowList: []` from the database block or add your IP in the database's Networking settings.
- The demo data and `ENV=dev` are for demos only. For real use set `ENV=production`, and start with `python scripts/setup_db.py --no-demo`.
