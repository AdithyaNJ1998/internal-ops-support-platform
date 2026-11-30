import { useEffect, useState } from 'react';
import { query, request } from '../../apiClient';
import OpsNav from '../../components/OpsNav';
import { planLabel } from '../../plans';
import { formatDateTime } from '../../format';
import { can, useSession } from '../../session';
import type { CustomerListItem, CustomerProfile, Paged } from '../../types';
import { errText, useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';
import './FixTools.css';

// Fix tools for internal ops (Reda's "suggested fix tools"). Each tool shows a preview of exactly
// what will change, asks for a reason, and only then runs. The change happens in Voushify; our backend
// logs who ran what (the "Recent runs" list). Needs the "Fix tools" permission (Super Admin by default).
type Profile = CustomerProfile & { ticket_counts: { total: number; open: number } };
interface MergePreview { keep: Profile; merge: Profile; will_move: { voushes: number; tickets: number }; warnings: string[] }
interface Run { id: number; tool: string; staff_email: string; input: Record<string, unknown>; result: Record<string, unknown> | null; created_at: string }

const TOOL_LABELS: Record<string, string> = { merge_accounts: 'Merge accounts', set_account_status: 'Account status' };

export default function FixTools() {
  usePageTitle('Fix tools', 'Voushify Ops');
  const { staff: me } = useSession();
  const allowed = can(me, 'useFixTools');
  const runs = useApi(() => (allowed ? request<Run[]>('staff', 'GET', '/staff/fix-tools/runs') : Promise.resolve([])), [allowed]);
  if (!allowed) {
    return (<><OpsNav /><main className="ops-page"><p className="card">Your role cannot use the fix tools.</p></main></>);
  }
  return (
    <>
      <OpsNav />
      <main className="ops-page">
        <div>
          <h2 className="page-title">Fix tools</h2>
          <p className="muted small">Fixes on customer accounts in Voushify. Check the preview carefully: these changes cannot be undone from here.</p>
        </div>
        <div className="fix-grid">
          <MergeTool onDone={runs.reload} />
          <StatusTool onDone={runs.reload} />
        </div>
        <section className="card">
          <h3>Recent runs</h3>
          {runs.error && <p className="error" role="alert">{runs.error}</p>}
          {runs.data && runs.data.length === 0 && <p className="muted small">No fix tools have been used yet.</p>}
          {runs.data && runs.data.length > 0 && (
            <div className="table-wrap">
              <table className="ticket-table">
                <thead><tr><th>When</th><th>Tool</th><th>By</th><th>What</th><th>Reason</th></tr></thead>
                <tbody>
                  {runs.data.map((r) => (
                    <tr key={r.id}>
                      <td>{formatDateTime(r.created_at)}</td>
                      <td>{TOOL_LABELS[r.tool] ?? r.tool}</td>
                      <td>{r.staff_email}</td>
                      <td>{describe(r)}</td>
                      <td className="muted small">{String(r.input.reason ?? '')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </main>
    </>
  );
}

function describe(r: Run) {
  const res = r.result ?? {};
  if (r.tool === 'merge_accounts') {
    const t = (res.moved_tickets as string[] | undefined) ?? [];
    return `${String(res.merged)} merged into ${String(res.kept)} (${String(res.moved_voushes ?? 0)} voushes, ${t.length} tickets)`;
  }
  if (r.tool === 'set_account_status') return `${String(res.user)}: ${String(res.before)} → ${String(res.after)}`;
  return '';
}

// Find a customer by name, email, handle or ID (live from Voushify) and pick one.
export function CustomerPicker({ label, onChange }: { label: string; onChange: (id: string) => void }) {
  const [q, setQ] = useState('');
  const [picked, setPicked] = useState<string | null>(null);
  const [matches, setMatches] = useState<CustomerListItem[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    const term = q.trim();
    if (term.length < 2 || term === picked) { setMatches(null); return; }
    const id = setTimeout(() => {
      request<Paged<CustomerListItem>>('staff', 'GET', `/staff/customers${query({ q: term, page_size: 6 })}`)
        .then((r) => { setMatches(r.items); setErr(null); })
        .catch((e: unknown) => setErr(errText(e)));
    }, 300);
    return () => clearTimeout(id);
  }, [q, picked]);
  return (
    <div className="fix-pick">
      <span className="field-label">{label}</span>
      <div className="fix-pick-row">
        <input type="search" aria-label={label} placeholder="Name, email or Voushify ID" value={q}
          onChange={(e) => { setQ(e.target.value); onChange(e.target.value.trim()); }} />
      </div>
      {err && <span className="error">{err}</span>}
      {matches && matches.length > 0 && (
        <ul className="fix-matches">
          {matches.map((c) => (
            <li key={c.id}>
              <button type="button" onClick={() => { const id = String(c.id); setPicked(id); setQ(id); onChange(id); setMatches(null); }}>
                <strong>{c.name}</strong> <span className="muted small">{c.email} · {c.id}{c.account_status && c.account_status !== 'active' ? ` · ${c.account_status}` : ''}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {matches && matches.length === 0 && <span className="muted small">No customer matches.</span>}
    </div>
  );
}

function Account({ p, kind }: { p: Profile; kind: 'keep' | 'close' | 'one' }) {
  return (
    <div className={`fix-account fix-account--${kind}`}>
      <strong>{kind === 'keep' ? 'Keep: ' : kind === 'close' ? 'Close: ' : ''}{p.name}</strong>
      <dl>
        <dt>ID</dt><dd>{p.id}</dd>
        <dt>Email</dt><dd>{p.email}</dd>
        <dt>Plan</dt><dd>{planLabel(p.plan)}</dd>
        <dt>Account</dt><dd>{p.account_status ?? '-'}</dd>
        <dt>Voushes</dt><dd>{p.voush_counts?.total ?? 0}</dd>
        <dt>Tickets</dt><dd>{p.ticket_counts.total} ({p.ticket_counts.open} open)</dd>
      </dl>
    </div>
  );
}

function MergeTool({ onDone }: { onDone: () => void }) {
  const [keep, setKeep] = useState('');
  const [merge, setMerge] = useState('');
  const [preview, setPreview] = useState<MergePreview | null>(null);
  const [reason, setReason] = useState('');
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  async function look() {
    setError(null); setDone(null); setPreview(null); setSure(false);
    setBusy(true);
    try {
      setPreview(await request<MergePreview>('staff', 'GET', `/staff/fix-tools/merge-accounts/preview${query({ keep, merge })}`));
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  async function run() {
    if (!preview) return;
    setError(null); setBusy(true);
    try {
      const r = await request<{ moved_voushes: number; moved_tickets: string[] }>('staff', 'POST', '/staff/fix-tools/merge-accounts',
        { keep_user_id: preview.keep.id, merge_user_id: preview.merge.id, reason: reason.trim() });
      setDone(`Done. ${preview.merge.name} (${preview.merge.id}) was merged into ${preview.keep.name}: ${r.moved_voushes} voushes and ${r.moved_tickets.length} tickets moved.`);
      setPreview(null); setReason(''); setSure(false);
      onDone();
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }

  return (
    <section className="card fix-card">
      <h3>Merge two customer accounts</h3>
      <p className="muted small">For someone who signed up twice. Their voushes and support tickets move to the account you keep; the other account is closed and can no longer sign in.</p>
      <CustomerPicker label="Account to keep" onChange={(v) => { setKeep(v); setPreview(null); }} />
      <CustomerPicker label="Account to merge in and close" onChange={(v) => { setMerge(v); setPreview(null); }} />
      <div className="fix-actions">
        <button type="button" className="btn btn-secondary" disabled={busy || !keep || !merge} onClick={() => void look()}>Preview merge</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {done && <p className="fix-done" role="status">{done}</p>}
      {preview && (
        <>
          <div className="fix-compare">
            <Account p={preview.keep} kind="keep" />
            <Account p={preview.merge} kind="close" />
          </div>
          <p className="small">This moves <strong>{preview.will_move.voushes} voushes</strong> and <strong>{preview.will_move.tickets} tickets</strong> to {preview.keep.name}, and closes {preview.merge.id}.</p>
          {preview.warnings.map((w) => <p key={w} className="fix-warn">{w}</p>)}
          <label className="field"><span className="field-label">Reason (kept in the log)</span>
            <textarea rows={2} value={reason} maxLength={500} placeholder="e.g. Customer emailed from both addresses, ticket VS-1042" onChange={(e) => setReason(e.target.value)} />
          </label>
          <label className="checkbox"><input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} /> I checked these accounts belong to the same person.</label>
          <div className="fix-actions">
            <button type="button" className="btn btn-primary" disabled={busy || !sure || reason.trim().length < 5} onClick={() => void run()}>
              {busy ? 'Merging...' : 'Merge accounts'}
            </button>
            <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => setPreview(null)}>Cancel</button>
          </div>
        </>
      )}
    </section>
  );
}

function StatusTool({ onDone }: { onDone: () => void }) {
  const [userId, setUserId] = useState('');
  const [user, setUser] = useState<Profile | null>(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const target = user?.account_status === 'active' ? 'suspended' : 'active';

  async function look() {
    setError(null); setDone(null); setUser(null); setBusy(true);
    try {
      setUser((await request<{ user: Profile }>('staff', 'GET', `/staff/fix-tools/account-status/preview${query({ user_id: userId })}`)).user);
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  async function run() {
    if (!user) return;
    setError(null); setBusy(true);
    try {
      await request('staff', 'POST', '/staff/fix-tools/account-status', { user_id: user.id, account_status: target, reason: reason.trim() });
      setDone(`Done. ${user.name}'s account is now ${target}.`);
      setUser(null); setReason('');
      onDone();
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }

  return (
    <section className="card fix-card">
      <h3>Reactivate or suspend an account</h3>
      <p className="muted small">Turn a suspended account back on (for example after an appeal), or suspend one (for example a spam account).</p>
      <CustomerPicker label="Customer" onChange={(v) => { setUserId(v); setUser(null); }} />
      <div className="fix-actions">
        <button type="button" className="btn btn-secondary" disabled={busy || !userId} onClick={() => void look()}>Look up</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {done && <p className="fix-done" role="status">{done}</p>}
      {user && (
        <>
          <Account p={user} kind="one" />
          {user.account_status === 'merged' ? (
            <p className="fix-warn">This account was merged into another one and cannot be changed.</p>
          ) : (
            <>
              <label className="field"><span className="field-label">Reason (kept in the log)</span>
                <textarea rows={2} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
              </label>
              <div className="fix-actions">
                <button type="button" className="btn btn-primary" disabled={busy || reason.trim().length < 5} onClick={() => void run()}>
                  {target === 'active' ? 'Reactivate account' : 'Suspend account'}
                </button>
                <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => setUser(null)}>Cancel</button>
              </div>
            </>
          )}
        </>
      )}
    </section>
  );
}
