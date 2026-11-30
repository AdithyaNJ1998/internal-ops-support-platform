import { useState } from 'react';
import { request } from '../../apiClient';
import OpsNav from '../../components/OpsNav';
import { planLabel } from '../../plans';
import { formatDateTime } from '../../format';
import { onTabListKey } from '../../a11y';
import { Link } from '../../router';
import { can, useSession } from '../../session';
import { errText, useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';
import type { ActionRequest } from '../../types';

// Upgrade to Pro approvals (Reda, 27 Oct). Customers ask on Help and Support; approving changes their
// plan in Voushify, declining needs a short reason that the customer sees.
interface PlanRequest {
  id: number; customer_user_id: string; customer_name: string; customer_email: string; from_plan: string | null;
  to_plan: string; note: string | null; status: string; decided_by: string | null; decision_note: string | null;
  created_at: string; decided_at: string | null;
}
const cap = (s: string | null) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : '-');

function PlanUpgrades() {
  const { staff: me } = useSession();
  const [view, setView] = useState<'pending' | 'decided'>('pending');
  const list = useApi(() => (can(me, 'approvePlanChange')
    ? request<{ items: PlanRequest[]; pending: number }>('staff', 'GET', `/staff/plan-requests?status=${view}`) : Promise.resolve(null)), [view]);
  const [busy, setBusy] = useState<number | null>(null);
  const [declining, setDeclining] = useState<number | null>(null);
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  if (!can(me, 'approvePlanChange')) return null;
  async function decide(r: PlanRequest, action: 'approve' | 'decline') {
    setBusy(r.id); setError(null); setDone(null);
    try {
      await request('staff', 'POST', `/staff/plan-requests/${r.id}/${action}`, { note: action === 'decline' ? reason.trim() : null });
      setDone(`${r.customer_name} ${action === 'approve' ? `is now on ${cap(r.to_plan)}` : 'was told the request was declined'}.`);
      setDeclining(null); setReason('');
      list.reload();
    } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }
  const items = list.data?.items ?? [];
  return (
    <>
        <section className="card queue-card">
          <h2>Plan upgrade requests from customers</h2>
          <p className="muted small">Customers ask for an upgrade on Help and Support. Approving changes their plan in Voushify straight away.</p>
          <div className="tabs" role="tablist" aria-label="Plan requests" onKeyDown={(e) => onTabListKey(e, ['pending', 'decided'] as const, view, setView)}>
            <button type="button" role="tab" id="plan-tab-pending" aria-controls="plan-panel" aria-selected={view === 'pending'} tabIndex={view === 'pending' ? 0 : -1} className={view === 'pending' ? 'active' : ''} onClick={() => setView('pending')}>
              Waiting{list.data ? ` (${list.data.pending})` : ''}
            </button>
            <button type="button" role="tab" id="plan-tab-decided" aria-controls="plan-panel" aria-selected={view === 'decided'} tabIndex={view === 'decided' ? 0 : -1} className={view === 'decided' ? 'active' : ''} onClick={() => setView('decided')}>Decided</button>
          </div>
          <div role="tabpanel" id="plan-panel" aria-labelledby={view === 'pending' ? 'plan-tab-pending' : 'plan-tab-decided'}>
          {done && <p className="fix-done approvals-msg">{done}</p>}
          {(error || list.error) && <p className="error approvals-msg" role="alert">{error || list.error}</p>}
          {list.loading && <p className="muted empty-row">Loading...</p>}
          {!list.loading && list.data && items.length === 0 && <p className="muted empty-row">{view === 'pending' ? 'No requests waiting.' : 'Nothing decided yet.'}</p>}
          {!list.loading && items.length > 0 && (
            <div className="table-wrap">
              <table className="ticket-table">
                <thead><tr><th>Customer</th><th>Plan</th><th>Their note</th><th>Asked</th><th>{view === 'pending' ? 'Action' : 'Decision'}</th></tr></thead>
                <tbody>
                  {items.map((r) => (
                    <tr key={r.id}>
                      <td><Link className="ticket-link" to={`/ops/customers/${encodeURIComponent(r.customer_user_id)}`}>{r.customer_name || r.customer_user_id}</Link><div className="muted small">{r.customer_email}</div></td>
                      <td>{planLabel(r.from_plan)} → <strong>{planLabel(r.to_plan)}</strong></td>
                      <td className="small">{r.note ?? <span className="muted">-</span>}</td>
                      <td className="small">{formatDateTime(r.created_at)}</td>
                      <td>
                        {view === 'pending' ? (
                          declining === r.id ? (
                            <div className="decline-box">
                              <input type="text" aria-label="Reason for declining" placeholder="Reason (the customer sees this)" value={reason} onChange={(e) => setReason(e.target.value)} />
                              <div className="row-actions">
                                <button type="button" className="btn btn-primary btn-sm" disabled={busy === r.id || reason.trim().length < 3} onClick={() => void decide(r, 'decline')}>Decline</button>
                                <button type="button" className="btn btn-secondary btn-sm" onClick={() => setDeclining(null)}>Cancel</button>
                              </div>
                            </div>
                          ) : (
                            <div className="row-actions">
                              <button type="button" className="btn btn-primary btn-sm" disabled={busy === r.id} onClick={() => void decide(r, 'approve')}>Approve</button>
                              <button type="button" className="btn btn-secondary btn-sm" disabled={busy === r.id} onClick={() => { setDeclining(r.id); setReason(''); }}>Decline</button>
                            </div>
                          )
                        ) : (
                          <div className="small"><strong>{cap(r.status)}</strong> by {r.decided_by ?? '-'}{r.decided_at ? ` · ${formatDateTime(r.decided_at)}` : ''}
                            {r.decision_note && <div className="muted">{r.decision_note}</div>}</div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          </div>
        </section>
    </>
  );
}

// Approvals tab (Nov 3): sensitive actions agents asked for (suspend account, refunds, plan changes),
// and, for roles that may approve them, customers' plan upgrade requests.
export default function Approvals() {
  usePageTitle('Approvals', 'Voushify Ops');
  const { staff: me } = useSession();
  if (!can(me, 'approveActions') && !can(me, 'approvePlanChange')) {
    return (<><OpsNav /><main className="ops-page"><p className="card">Your role cannot approve anything.</p></main></>);
  }
  return (
    <>
      <OpsNav />
      <main className="ops-page">
        {can(me, 'approveActions') && <ActionRequests />}
        <PlanUpgrades />
      </main>
    </>
  );
}

const fmt = (v: Record<string, string>) => Object.entries(v).filter(([, x]) => String(x).trim()).map(([k, x]) => `${k.replace(/_/g, ' ')}: ${x}`).join(', ');

function ActionRequests() {
  const { staff: me } = useSession();
  const [view, setView] = useState<'pending' | 'decided'>('pending');
  const list = useApi(() => request<{ items: ActionRequest[]; pending: number }>('staff', 'GET', `/staff/approvals?status=${view}`), [view]);
  const [busy, setBusy] = useState<number | null>(null);
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  async function decide(r: ActionRequest, action: 'approve' | 'decline') {
    setBusy(r.id); setError(null); setDone(null);
    try {
      await request('staff', 'POST', `/staff/approvals/${r.id}/${action}`, { note: (notes[r.id] ?? '').trim() || null });
      setDone(`${r.tool_label} for ${r.customer_name || r.customer_user_id} ${action === 'approve' ? `approved. ${r.requested_by} can carry it out on ${r.ticket_reference}` : 'declined'}.`);
      list.reload();
    } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }
  const items = list.data?.items ?? [];
  const statusText: Record<string, string> = { approved: 'Approved, waiting to be carried out', declined: 'Declined', completed: 'Done', cancelled: 'Withdrawn', expired: 'Expired (nobody answered)' };
  return (
    <section className="card queue-card">
      <h2>Sensitive actions</h2>
      <p className="muted small">Agents ask before they suspend an account, refund or change a plan. Approving does not change anything yet: the agent then carries it out from the ticket.</p>
      <div className="tabs" role="tablist" aria-label="Sensitive actions" onKeyDown={(e) => onTabListKey(e, ['pending', 'decided'] as const, view, setView)}>
        <button type="button" role="tab" id="action-tab-pending" aria-controls="action-panel" aria-selected={view === 'pending'} tabIndex={view === 'pending' ? 0 : -1} className={view === 'pending' ? 'active' : ''} onClick={() => setView('pending')}>
          Waiting{list.data ? ` (${list.data.pending})` : ''}
        </button>
        <button type="button" role="tab" id="action-tab-decided" aria-controls="action-panel" aria-selected={view === 'decided'} tabIndex={view === 'decided' ? 0 : -1} className={view === 'decided' ? 'active' : ''} onClick={() => setView('decided')}>Decided</button>
      </div>
      <div role="tabpanel" id="action-panel" aria-labelledby={view === 'pending' ? 'action-tab-pending' : 'action-tab-decided'}>
      {done && <p className="fix-done approvals-msg">{done}</p>}
      {(error || list.error) && <p className="error approvals-msg" role="alert">{error || list.error}</p>}
      {list.loading && <p className="muted empty-row">Loading...</p>}
      {!list.loading && list.data && items.length === 0 && <p className="muted empty-row">{view === 'pending' ? 'Nothing waiting for approval.' : 'Nothing decided yet.'}</p>}
      {!list.loading && items.length > 0 && (
        <div className="table-wrap">
          <table className="ticket-table">
            <thead><tr><th>Ticket</th><th>Action</th><th>Asked by</th><th>Why</th><th>{view === 'pending' ? 'Decision' : 'Outcome'}</th></tr></thead>
            <tbody>
              {items.map((r) => (
                <tr key={r.id}>
                  <td><Link className="ticket-link" to={`/ops/tickets/${r.ticket_reference}`}>{r.ticket_reference}</Link><div className="muted small">{r.customer_name} · {r.customer_email}</div></td>
                  <td><strong>{r.tool_label}</strong>{Object.keys(r.values).length > 0 && <div className="muted small">{fmt(r.values)}</div>}</td>
                  <td className="small">{r.requested_by}<div className="muted">{formatDateTime(r.created_at)}</div></td>
                  <td className="small">{r.reason}</td>
                  <td>
                    {view === 'pending' ? (
                      r.requested_by_id === me?.id ? <span className="muted small">Your own request: someone else approves it.</span> : (
                        <div className="decline-box">
                          <input type="text" aria-label="Note" placeholder="Note (needed to decline)" value={notes[r.id] ?? ''} onChange={(e) => setNotes({ ...notes, [r.id]: e.target.value })} />
                          <div className="row-actions">
                            <button type="button" className="btn btn-primary btn-sm" disabled={busy === r.id} onClick={() => void decide(r, 'approve')}>Approve</button>
                            <button type="button" className="btn btn-secondary btn-sm" disabled={busy === r.id || (notes[r.id] ?? '').trim().length < 3} onClick={() => void decide(r, 'decline')}>Decline</button>
                          </div>
                        </div>
                      )
                    ) : (
                      <div className="small"><strong>{statusText[r.status] ?? r.status}</strong>{r.decided_by ? ` · ${r.decided_by}` : ''}{r.decided_at ? ` · ${formatDateTime(r.decided_at)}` : ''}
                        {r.decision_note && <div className="muted">"{r.decision_note}"</div>}
                        {r.result && <div className="muted">{r.result}</div>}</div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      </div>
    </section>
  );
}
