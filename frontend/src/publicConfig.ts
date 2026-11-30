// A few public settings the screens need (time zone, whether email is on, auto-resolve days).
import { API_BASE } from './config';
import { setReportTimezone } from './format';

let mail = false;
let days = 5;

export function mailEnabled() {
  return mail;
}

export function autoResolveDays() {
  return days;
}

export async function loadPublicConfig() {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 1500);
  try {
    const res = await fetch(`${API_BASE}/health`, { signal: ctrl.signal });
    if (!res.ok) return;
    const body = (await res.json()) as { report_timezone?: string; mail_enabled?: boolean; auto_resolve_days?: number };
    if (body.report_timezone) setReportTimezone(body.report_timezone);
    mail = !!body.mail_enabled;
    if (typeof body.auto_resolve_days === 'number') days = body.auto_resolve_days;
  } catch {
    // The screens still render. Dates stay on the default report time zone.
  } finally {
    clearTimeout(timer);
  }
}
