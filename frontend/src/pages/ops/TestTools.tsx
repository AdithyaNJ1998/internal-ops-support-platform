import { useState } from 'react';
import type { FormEvent } from 'react';
import { request } from '../../apiClient';
import OpsNav from '../../components/OpsNav';
import { Link } from '../../router';
import { useSession } from '../../session';
import type { Category, Ticket } from '../../types';
import { errText, useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';

// Testing and data-pull tools (Reda, 27 Oct, item 11). The backend only answers when ENV=dev and the
// user is Super Admin, so this page shows nothing useful anywhere else.
const CUSTOMERS = [
  ['u_1001', 'Maya Patel (Pro)'], ['u_1002', 'Leo Martins (Basic)'], ['u_1003', 'Sara Kim (Premium)'],
  ['u_1004', 'Omar Haddad (Free, suspended)'], ['u_1005', 'Priya Nair (Basic, not verified)'],
  ['u_1006', 'Jonah Reed (Free)'], ['u_1007', 'Elena Rossi (Premium)'], ['u_1008', 'Kofi Mensah (Pro)'],
  ['u_1009', 'Maya Patel (old account, Free)'],
];

interface DevStatus { enabled: boolean; env: string; auto_resolve_days: number }

function Result({ ok, error }: { ok: string | null; error: string | null }) {
  if (error) return <p className="error tool-msg" role="alert">{error}</p>;
  if (ok) return <p className="fix-done tool-msg">{ok}</p>;
  return null;
}

export default function TestTools() {
  usePageTitle('Test tools', 'Voushify Ops');
  const { staff: me } = useSession();
  const status = useApi(() => request<DevStatus>('staff', 'GET', '/dev/status'), []);
  const cats = useApi(() => request<Category[]>('staff', 'GET', '/staff/categories'), []);
  const active = (cats.data ?? []).filter((c) => c.is_active);

  // Create a ticket as a customer
  const [userId, setUserId] = useState('u_1002');
  const [topic, setTopic] = useState('billing');
  const [subject, setSubject] = useState('Test ticket from Test tools');
  const [description, setDescription] = useState('Made with Test tools to try a flow end to end.');
  const [made, setMade] = useState<Ticket | null>(null);
  const [mkErr, setMkErr] = useState<string | null>(null);

  // Pull a customer
  const [pullId, setPullId] = useState('u_1001');
  const [pulled, setPulled] = useState<string | null>(null);
  const [pullErr, setPullErr] = useState<string | null>(null);

  // Age a ticket
  const [ageRef, setAgeRef] = useState('');
  const [days, setDays] = useState(6);
  const [ageMsg, setAgeMsg] = useState<string | null>(null);
  const [ageErr, setAgeErr] = useState<string | null>(null);

  // Auto-resolve and reset
  const [runMsg, setRunMsg] = useState<string | null>(null);
  const [runErr, setRunErr] = useState<string | null>(null);
  const [confirm, setConfirm] = useState('');
  const [resetMsg, setResetMsg] = useState<string | null>(null);
  const [resetErr, setResetErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  async function run<T>(key: string, fn: () => Promise<T>, onOk: (r: T) => void, onErr: (m: string | null) => void) {
    setBusy(key); onErr(null);
    try { onOk(await fn()); } catch (e) { onErr(errText(e)); } finally { setBusy(null); }
  }

  if (status.loading && !status.data) {
    return (<><OpsNav /><main className="ops-page"><p className="card muted">Loading...</p></main></>);
  }
  if (!status.data?.enabled) {
    return (
      <><OpsNav /><main className="ops-page"><p className="card">
        Test tools are only for Super Admin on a development server (ENV=dev).
        {me ? ` You are signed in as ${me.name}.` : ''}
      </p></main></>
    );
  }

  return (
    <>
      <OpsNav />
      <main className="ops-page test-tools">
        <section className="card">
          <h2>Test tools</h2>
          <p className="muted small">
            Development only. These change real data in this database, so never point them at production.
            Tickets waiting on the customer close by themselves after {status.data.auto_resolve_days} days.
          </p>
        </section>

        <div className="tools-grid">
          <section className="card">
            <h3>Create a ticket as a customer</h3>
            <form className="tool-form" onSubmit={(e: FormEvent) => {
              e.preventDefault();
              void run('make', () => request<Ticket>('staff', 'POST', '/dev/tickets', { user_id: userId, topic, subject, description }),
                (t) => setMade(t), setMkErr);
            }}>
              <label>Customer
                <select value={userId} onChange={(e) => setUserId(e.target.value)}>
                  {CUSTOMERS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                </select>
              </label>
              <label>Category
                <select value={topic} onChange={(e) => setTopic(e.target.value)}>
                  {active.map((c) => <option key={c.key} value={c.key}>{c.group_label}: {c.label}</option>)}
                </select>
              </label>
              <label>Subject<input value={subject} onChange={(e) => setSubject(e.target.value)} /></label>
              <label>Description<textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} /></label>
              <button type="submit" className="btn btn-primary" disabled={busy === 'make'}>Create ticket</button>
            </form>
            {made && (
              <p className="fix-done tool-msg">
                Created <Link className="ticket-link" to={`/ops/tickets/${made.reference}`}>{made.reference}</Link>
                {made.owner_name ? `, given to ${made.owner_name}` : ''}.
              </p>
            )}
            <Result ok={null} error={mkErr} />
          </section>

          <section className="card">
            <h3>Pull a customer's data</h3>
            <p className="muted small">Their Voushify record plus every ticket and upgrade request we hold on them.</p>
            <form className="tool-form tool-inline" onSubmit={(e: FormEvent) => {
              e.preventDefault();
              void run('pull', () => request<unknown>('staff', 'GET', `/dev/customers/${encodeURIComponent(pullId.trim())}`),
                (r) => setPulled(JSON.stringify(r, null, 2)), setPullErr);
            }}>
              <input aria-label="Customer id" list="dev-customers" value={pullId} onChange={(e) => setPullId(e.target.value)} />
              <datalist id="dev-customers">{CUSTOMERS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}</datalist>
              <button type="submit" className="btn btn-secondary" disabled={busy === 'pull'}>Pull</button>
            </form>
            <Result ok={null} error={pullErr} />
            {pulled && <pre className="json-out">{pulled}</pre>}
          </section>

          <section className="card">
            <h3>Move a ticket into the past</h3>
            <p className="muted small">Shifts the ticket and its history back, for example to test the {status.data.auto_resolve_days}-day auto-resolve.</p>
            <form className="tool-form tool-inline" onSubmit={(e: FormEvent) => {
              e.preventDefault();
              void run('age', () => request<Ticket>('staff', 'POST', `/dev/tickets/${encodeURIComponent(ageRef.trim())}/age`, { days }),
                (t) => setAgeMsg(`${t.reference} now looks ${days} day${days === 1 ? "" : "s"} older.`), setAgeErr);
            }}>
              <input aria-label="Ticket reference" placeholder="VS-1001" value={ageRef} onChange={(e) => setAgeRef(e.target.value)} />
              <input aria-label="Days" type="number" min={1} max={365} value={days} onChange={(e) => setDays(Number(e.target.value) || 1)} />
              <button type="submit" className="btn btn-secondary" disabled={busy === 'age' || !ageRef.trim()}>Move back</button>
            </form>
            <Result ok={ageMsg} error={ageErr} />
          </section>

          <section className="card">
            <h3>Run auto-resolve now</h3>
            <p className="muted small">The server also does this every 15 minutes by itself.</p>
            <button type="button" className="btn btn-secondary" disabled={busy === 'auto'} onClick={() => void run('auto',
              () => request<{ resolved: string[] }>('staff', 'POST', '/dev/auto-resolve'),
              (r) => setRunMsg(r.resolved.length ? `Resolved ${r.resolved.join(', ')}.` : 'Nothing was waiting long enough.'), setRunErr)}>
              Run auto-resolve
            </button>
            <Result ok={runMsg} error={runErr} />
          </section>

          <section className="card danger-card">
            <h3>Reset demo data</h3>
            <p className="muted small">Deletes every ticket, message and upgrade request, then loads the demo tickets again. Staff, roles and categories stay.</p>
            <form className="tool-form tool-inline" onSubmit={(e: FormEvent) => {
              e.preventDefault();
              void run('reset', () => request<{ tickets: number }>('staff', 'POST', '/dev/reset-demo', { confirm }),
                (r) => { setResetMsg(`Done. ${r.tickets} demo tickets loaded.`); setConfirm(''); }, setResetErr);
            }}>
              <input aria-label="Type RESET to confirm" placeholder="Type RESET" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
              <button type="submit" className="btn btn-primary" disabled={busy === 'reset' || confirm !== 'RESET'}>Reset</button>
            </form>
            <Result ok={resetMsg} error={resetErr} />
          </section>
        </div>
      </main>
    </>
  );
}
