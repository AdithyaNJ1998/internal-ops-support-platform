// Address of the admin-portal backend. Every screen talks to it; there is no mock data mode.
// Set VITE_API_BASE in .env.local (your laptop) or in the host's dashboard (Vercel / Render).
// Production builds must set it. There is no silent localhost fallback in a production build.
const configured = (import.meta.env.VITE_API_BASE as string | undefined)?.trim();
if (import.meta.env.PROD && !configured) {
  throw new Error('VITE_API_BASE is not set. Production builds must include the backend API URL.');
}
export const API_BASE: string = (configured || 'http://localhost:8000/api').replace(/\/+$/, '');

// Where customers sign in to Voushify. Voushify then sends them back to /support/handoff?token=...
// Until the real Voushify exists, the backend serves a mock sign-in page at /mock-voushify/mock/login
// (when it runs with VOUSHIFY_API_BASE_URL=inprocess), so by default we point there: it works on any
// laptop and on Render with only VITE_API_BASE set. VITE_VOUSHIFY_SIGNIN_URL overrides it.
function backendOrigin(): string {
  return new URL(API_BASE, window.location.href).origin;
}
export const VOUSHIFY_SIGNIN_URL: string =
  (import.meta.env.VITE_VOUSHIFY_SIGNIN_URL as string | undefined) || `${backendOrigin()}/mock-voushify/mock/login`;
