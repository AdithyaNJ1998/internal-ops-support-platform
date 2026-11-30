# Voushify admin portal and customer ticket pages (frontend)

React + TypeScript + Vite. One app with two areas, both talking only to the admin-portal backend
(`voushify_backend`); there is no mock-data mode any more.

- **Voushify Ops** (`/ops/...`) for the team: sign in with a `@voushify.com` email and password.
  Home (company report with period filter and CSV export for Admin/Super Admin), tickets queue with a
  category filter and search (reference, customer, status, date range; reported voushes are tickets too),
  ticket detail (reply, internal note, assign, status, manager-only reopen, fix tools for the role with
  manager approval for refunds/plan changes/suspending), Approvals, Staff and roles (custom roles),
  Reports, Categories.
- **Customer ticket pages** (`/support/...`): customers sign in to Voushify, which sends them to
  `/support/handoff?token=...`. They can raise a ticket (topic, subject, description, up to 3 images), see
  their tickets, read the conversation, reply and reopen.

## Run it locally (step by step)

1. Start the backend first (see the backend README; one server on port 8000 is enough).
2. Install and configure:

       npm install
       cp .env.example .env.local      # Windows: copy .env.example .env.local   (default: backend on :8000)

3. Start: `npm run dev`, then open
   - http://localhost:5173/ops/login and sign in as `alex.admin@voushify.com` / `Voushify-Demo-1!`
     (other example staff are listed in the backend README)
   - http://localhost:5173/support and click "Sign in with Voushify": the backend's mock sign-in page
     (http://localhost:8000/mock-voushify/mock/login) lets you pick a customer.

Checks: `npm run build` (typecheck + production build) and `npm run lint`.

## Settings (`.env.local`, all public)

| Variable | Meaning |
|---|---|
| `VITE_API_BASE` | Backend API, e.g. `http://localhost:8000/api` |
| `VITE_VOUSHIFY_SIGNIN_URL` | Optional. Where a signed-out customer signs in to Voushify. Default: `<backend>/mock-voushify/mock/login` |

No secrets belong here: the Voushify API key stays on the backend.

## Deploying

The app is meant to run on Vercel. Set the project root to this `frontend/` directory, set `VITE_API_BASE`
to the backend URL ending in `/api`, and leave the build as `npm run build`. `vercel.json` rewrites every
path to `index.html`. A production build fails if `VITE_API_BASE` is missing.

`render.yaml` in this folder is an optional static-site definition. The backend blueprint lives at the
repository root. Add this site's URL to the backend `CORS_ORIGINS` and `SUPPORT_APP_URL`.
