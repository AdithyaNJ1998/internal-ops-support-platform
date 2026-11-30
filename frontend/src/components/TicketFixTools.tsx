import { useState } from 'react';
import { request } from '../apiClient';
import { formatDateTime } from '../format';
import { CustomerPicker } from '../pages/ops/FixTools';
import { errText, useApi } from '../useApi';
import '../pages/ops/FixTools.css';

// "Fix tools" card in the ticket page's right column (Reda, 13 and 27 Oct). Suggested tools match the
// ticket's topic; the rest are under "Other tools". The backend sends each tool's form fields, so a new
// tool added in routes/ticket_fix_tools.py shows up here without changes. Every run asks for a reason,
// then a second click to confirm, and is added to the ticket's activity.
type Option = string | { value: string; label: string };
interface Field { name: string; label: string; type: 'text' | 'email' | 'number' | 'select' | 'customer'; options?: Option[] }
interface Tool { key: string; label: string; description: string; fields: Field[]; unavailable: string | null; needs_approval?: boolean }
interface RecentRun { tool: string; by: string; summary: string | null; at: string }
interface ToolList {
  can_use: boolean;
  customer: { id: string; name: string } | null;
  customer_error: string | null;
  suggested: Tool[];
  other: Tool[];
  recent: RecentRun[];
}

const optValue = (o: Option) => (typeof o === 'string' ? o : o.value);
const optLabel = (o: Option) => (typeof o === 'string' ? o.charAt(0).toUpperCase() + o.slice(1) : o.label);

export default function TicketFixTools({ base, onDone }: { base: string; onDone: () => void }) {
  const list = useApi(() => request<ToolList>('staff', 'GET', `${base}/fix-tools`), [base]);
  const [open, setOpen] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const d = list.data;
  if (!d) {
    return (
      <section className="card">
        <h3>Fix tools</h3>
        <p className="muted small">{list.error ? `Could not load fix tools: ${list.error}` : 'Loading...'}</p>
      </section>
    );
  }
  function finished(summary: string) {
    setDone(summary);
    setOpen(null);
    list.reload();
    onDone();
  }
  const row = (t: Tool) => (
    <ToolRow key={t.key} tool={t} base={base} canUse={d.can_use} open={open === t.key}
      onToggle={() => { setOpen(open === t.key ? null : t.key); setDone(null); }} onDone={finished} />
  );
  return (
    <section className="card tft">
      <h3>Fix tools</h3>
      {d.customer_error && <p className="muted small">Voushify profile unavailable: {d.customer_error}</p>}
      {!d.can_use && (
        <p className="muted small">Your role has no fix tools. An admin can give them to your role on the Staff and roles page.</p>
      )}
      {done && <p className="fix-done">Done. {done}.</p>}
      {d.can_use && (
        <>
          <span className="tft-head">Suggested for this ticket</span>
          {d.suggested.length ? <ul className="tft-list">{d.suggested.map(row)}</ul> : <p className="muted small">No suggestions for this topic. See other tools below.</p>}
          {d.other.length > 0 && (
            <details className="tft-more" open={d.suggested.length === 0 || d.other.some((t) => t.key === open)}>
              <summary>Other tools ({d.other.length})</summary>
              <ul className="tft-list">{d.other.map(row)}</ul>
            </details>
          )}
        </>
      )}
      {d.recent.length > 0 && (
        <>
          <span className="tft-head">Used on this ticket</span>
          <ul className="tft-recent">
            {d.recent.map((r, i) => (
              <li key={i} className="small"><strong>{r.tool}</strong>: {r.summary}
                <div className="muted">{r.by} · {formatDateTime(r.at)}</div></li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function ToolRow({ tool, base, canUse, open, onToggle, onDone }: {
  tool: Tool; base: string; canUse: boolean; open: boolean; onToggle: () => void; onDone: (summary: string) => void;
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('');
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (name: string, v: string) => { setValues((old) => ({ ...old, [name]: v })); setConfirm(false); };
  const missing = tool.fields.filter((f) => f.type !== 'customer' ? !(values[f.name] ?? '').trim() : !(values[f.name] ?? '').trim());
  const reasonOk = reason.trim().length >= 5;
  const filled = missing.length === 0 && reasonOk;

  async function run() {
    setBusy(true); setError(null);
    try {
      const r = await request<{ summary: string }>('staff', 'POST', `${base}/fix-tools/${tool.key}`, { values, reason: reason.trim() });
      setValues({}); setReason(''); setConfirm(false);
      onDone(r.summary);
    } catch (e) { setError(errText(e)); setConfirm(false); } finally { setBusy(false); }
  }

  return (
    <li className={open ? 'is-open' : ''}>
      <button type="button" className="tft-tool" onClick={onToggle} aria-expanded={open}>
        <span>{tool.label}{tool.needs_approval && <span className="pill pill--medium tft-approval">Needs approval</span>}</span>
        {tool.unavailable && <span className="muted small">{tool.unavailable}</span>}
      </button>
      {open && (
        <div className="tft-form">
          <p className="muted small">{tool.description}</p>
          {tool.needs_approval && <p className="muted small">This changes money, plans or access, so a manager approves it first. Nothing changes until then.</p>}
          {tool.fields.map((f) => (
            f.type === 'customer' ? (
              <CustomerPicker key={f.name} label={f.label} onChange={(id) => set(f.name, id)} />
            ) : f.type === 'select' ? (
              <label key={f.name} className="tft-field">{f.label}
                <select value={values[f.name] ?? ''} onChange={(e) => set(f.name, e.target.value)} disabled={!canUse}>
                  <option value="">Choose...</option>
                  {(f.options ?? []).map((o) => <option key={optValue(o)} value={optValue(o)}>{optLabel(o)}</option>)}
                </select>
              </label>
            ) : (
              <label key={f.name} className="tft-field">{f.label}
                <input type={f.type} value={values[f.name] ?? ''} min={f.type === 'number' ? 0 : undefined}
                  step={f.type === 'number' ? '0.01' : undefined} onChange={(e) => set(f.name, e.target.value)} disabled={!canUse} />
              </label>
            )
          ))}
          <label className="tft-field">Reason (saved on the ticket, at least 5 characters)
            <textarea rows={2} value={reason} onChange={(e) => { setReason(e.target.value); setConfirm(false); }}
              placeholder="Why are you doing this? (5+ characters)" minLength={5} disabled={!canUse} />
            <span className="muted small">{reason.trim().length}/5 characters minimum</span>
          </label>
          {!filled && (missing.length > 0 || (reason.trim() && !reasonOk)) && (
            <p className="muted small">{missing.length ? `Still needed: ${missing.map((f) => f.label).join(', ')}.` : 'The reason needs at least 5 characters.'}</p>
          )}
          {error && <p className="error small">{error}</p>}
          <div className="fix-actions">
            {!confirm ? (
              <button type="button" className="btn btn-primary btn-sm" disabled={!canUse || !filled || !!tool.unavailable}
                onClick={() => setConfirm(true)}>{tool.needs_approval ? 'Ask a manager' : tool.label}</button>
            ) : (
              <>
                <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={run}>{busy ? 'Working...' : tool.needs_approval ? 'Yes, send the request' : 'Yes, do it'}</button>
                <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={() => setConfirm(false)}>Cancel</button>
              </>
            )}
          </div>
          {confirm && <p className="fix-warn">{tool.needs_approval ? 'A manager will see this on the Approvals tab and on this ticket.' : 'This changes the customer\'s real Voushify account. Click "Yes, do it" to go ahead.'}</p>}
        </div>
      )}
    </li>
  );
}
