import { useState } from 'react';
import type { FormEvent } from 'react';
import { blobUrl, request } from '../../apiClient';
import Images from '../../components/Images';
import Modal from '../../components/Modal';
import TicketFixTools from '../../components/TicketFixTools';
import OpsNav from '../../components/OpsNav';
import { EscalatedPill, ReopenPill, SourcePill, StatusPill, TopicPill } from '../../components/Pills';
import { onTabListKey } from '../../a11y';
import { formatDateTime, humanizeText, initials, labelize, withoutOpeningCopy } from '../../format';
import { planLabel } from '../../plans';
import { Link, useLocation } from '../../router';
import { can, useSession } from '../../session';
import type { ActionRequest, AssignmentStint, Category, CustomerProfile, StaffMember, StaffTicketDetail, Status, TimelineEvent, VoushPanel } from '../../types';
import { MANUAL_STATUSES, STATUSES } from '../../types';
import { errText, useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';

function eventText(e: TimelineEvent) {
  const st = (v: string | null) => (v && v in STATUSES ? STATUSES[v as Status] : v);
  switch (e.kind) {
    case 'created': return 'Ticket created';
    case 'status_changed': return `Status ${st(e.old_value)} → ${st(e.new_value)}`;
    case 'reopened': return `Reopened (${st(e.old_value)} → ${st(e.new_value)})`;
    case 'owner_changed':
      if (!e.new_value) return `Unassigned from ${e.old_value ?? 'owner'}`;
      return e.actor === 'System' || e.actor === 'Customer/system' ? `Auto-assigned to ${e.new_value}` : `Owner set to ${e.new_value}`;
    case 'topic_changed': return `Category changed to ${e.new_value ?? ''}`;
    case 'consent_closed': return 'Open consent requests closed because the ticket was resolved';
    case 'consent_requested': return 'Consent to read voushes requested';
    case 'rated': return `Customer rated it: ${e.new_value ?? ''}`;
    case 'auto_resolved': return `Resolved automatically (${e.new_value ?? 'no reply from the customer'})`;
    case 'fix_tool_used': return `Used fix tool: ${e.old_value ?? ''}${e.new_value ? ` (${e.new_value})` : ''}`;
    case 'customer_merged': return `Customer account ${e.old_value ?? ''} merged into ${e.new_value ?? ''}`;
    case 'escalated': return `Escalated to a manager (${e.new_value ?? 'reopened 3 times'})`;
    case 'approval_requested': return `Asked a manager to approve: ${e.new_value ?? ''}`;
    case 'approval_accepted': return `Approved: ${e.old_value ?? ''}${e.new_value ? ` ("${e.new_value}")` : ''}`;
    case 'approval_declined': return `Declined: ${e.old_value ?? ''}${e.new_value ? ` ("${e.new_value}")` : ''}`;
    case 'approval_completed': return `Carried out the approved change: ${e.new_value ?? e.old_value ?? ''}`;
    case 'approval_cancelled': return `Withdrew the approval request: ${e.old_value ?? ''}`;
    case 'approval_expired': return `Approval request expired, no manager answered within ${e.new_value ?? 'the time limit'}: ${e.old_value ?? ''}`;
    case 'auto_created': return `Created automatically (${e.new_value ?? 'reported voush'})`;
    default: return e.kind.startsWith('consent_') ? `Customer consent ${labelize(e.kind.slice(8))}` : labelize(e.kind);
  }
}

export default function TicketDetail({ reference }: { reference: string }) {
  const base = `/staff/tickets/${encodeURIComponent(reference)}`;
  const { query: qs } = useLocation();
  // Where "back" goes: the page that linked here (only same-app paths), otherwise the queue.
  const fromParam = qs.get('from') ?? '';
  const backTo = fromParam.startsWith('/ops/') ? fromParam : '/ops/tickets';
  const backLabel = backTo === '/ops/tickets' ? 'All tickets' : 'Back';
  const t = useApi(() => request<StaffTicketDetail>('staff', 'GET', base), [base]);
  usePageTitle(t.data ? `${t.data.reference} ${t.data.subject}` : reference, 'Voushify Ops');
  return (
    <>
      <OpsNav />
      <main className="ops-page">
        <Link className="back-link" to={backTo}>&lt; {backLabel}</Link>
        {t.loading && !t.data ? (
          <section className="card" role="status"><p className="muted">Loading ticket...</p></section>
        ) : t.error && !t.data ? (
          <section className="card"><h2>{t.error}</h2></section>
        ) : t.data && <Body ticket={t.data} base={base} reload={t.reload} />}
      </main>
    </>
  );
}

function Body({ ticket, base, reload }: { ticket: StaffTicketDetail; base: string; reload: () => void }) {
  const { staff: me } = useSession();
  const a = ticket.access;
  // Tickets made from a reported voush have no customer to write to: internal notes only.
  const notesOnly = ticket.source === 'reported_voush';
  const [mode, setMode] = useState<'public' | 'internal'>(notesOnly ? 'internal' : 'public');
  const [draft, setDraft] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [fixRuns, setFixRuns] = useState(0);
  // Resolving asks what was done (Nov 3): the customer gets it as a reply and by email.
  const [resolving, setResolving] = useState(false);
  const assignees = useApi(() => (a.can_assign ? request<StaffMember[]>('staff', 'GET', '/staff/assignees') : Promise.resolve([])), [a.can_assign]);
  const categories = useApi(() => (a.can_reply || can(me, 'manageCategories') ? request<Category[]>('staff', 'GET', '/staff/categories') : Promise.resolve([])), [a.can_reply, me]);

  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      reload();
      return true;
    } catch (e) {
      setError(errText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function send(e: FormEvent) {
    e.preventDefault();
    if (!draft.trim()) return;
    if (await act(() => request('staff', 'POST', `${base}/messages`, { body: draft.trim(), internal: mode === 'internal' }))) setDraft('');
  }

  return (
    <section className="detail-main">
      <header className="card detail-header">
        <div>
          <h1 className="detail-title">{ticket.reference} · {ticket.subject}</h1>
          <div className="detail-subject">
            <StatusPill status={ticket.status} /> <TopicPill label={ticket.topic_label} /> <SourcePill source={ticket.source} /> <ReopenPill label={ticket.reopen_label} /> <EscalatedPill show={ticket.escalated} />
          </div>
        </div>
        <div className="detail-actions">
          {/* Only when automatic assignment is switched off on the backend (AUTO_ASSIGN=false). */}
          {a.can_take && (
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void act(() => request('staff', 'POST', `${base}/take`))}>
              Take this ticket
            </button>
          )}
          {a.can_assign && (
            <label className="filter">
              <span>Owner</span>
              <select value={ticket.owner_id ?? ''} disabled={busy}
                onChange={(e) => void act(() => request('staff', 'POST', `${base}/assign`, { owner_id: e.target.value ? Number(e.target.value) : null }))}>
                {ticket.owner_id == null && <option value="">Unassigned</option>}
                {ticket.owner_id != null && assignees.data && !assignees.data.some((s) => s.id === ticket.owner_id) && (
                  <option value={ticket.owner_id} disabled>{ticket.owner_name ?? 'Current owner'}</option>
                )}
                {(assignees.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}{s.id === me?.id ? ' (you)' : ''} ({s.role_label})</option>)}
              </select>
            </label>
          )}
          {(a.can_reply || a.can_reopen) && (
            <label className="filter">
              <span>Status</span>
              {/* Reopening a resolved ticket is for managers (Nov 3). Approval statuses are set by the approval flow. */}
              <select value={ticket.status} disabled={busy || (ticket.status === 'resolved' && !a.can_reopen)}
                title={ticket.status === 'resolved' && !a.can_reopen ? 'Only a manager can reopen a resolved ticket.' : undefined}
                onChange={(e) => {
                  if (e.target.value === 'resolved' && ticket.status !== 'resolved') setResolving(true);
                  else void act(() => request('staff', 'POST', `${base}/status`, { status: e.target.value }));
                }}>
                {!MANUAL_STATUSES.includes(ticket.status) && <option value={ticket.status} disabled>{STATUSES[ticket.status]}</option>}
                {MANUAL_STATUSES.filter((s) => s !== 'resolved' || a.can_resolve || ticket.status === 'resolved')
                  .map((s) => <option key={s} value={s}>{STATUSES[s]}</option>)}
              </select>
            </label>
          )}
        </div>
      </header>

      {resolving && (
        <ResolveModal internal={notesOnly} busy={busy} error={error} onClose={() => { setResolving(false); setError(null); }}
          onSave={async (note) => { if (await act(() => request('staff', 'POST', `${base}/status`, { status: 'resolved', note }))) setResolving(false); }} />
      )}
      {a.message && <p className="card access-note" role="status">{a.message}</p>}
      {error && !resolving && <p className="error" role="alert">{error}</p>}
      {ticket.approval && <ApprovalCard r={ticket.approval} base={base} canApprove={!!a.can_approve} meId={me?.id} onDone={reload} />}

      <div className="detail-cols">
        <div className="detail-center">
          <section className="card">
            <h3>Request</h3>
            <p style={{ whiteSpace: 'pre-wrap' }}>{humanizeText(ticket.description)}</p>
            <Images who="staff" base={base} items={ticket.attachments} />
          </section>
          <section className="card activity-card">
            <h3>Conversation and activity</h3>
            <ul className="activity">
              {withoutOpeningCopy(ticket.description, ticket.timeline).map((m) =>
                m.type === 'event' ? (
                  <li key={`e${m.id}`} className="activity-item activity-item--event">
                    <p className="small muted"><strong>{m.actor}</strong> · {eventText(m)} · {formatDateTime(m.created_at)}</p>
                  </li>
                ) : (
                  <li key={`m${m.id}`} className={`activity-item activity-item--${m.visibility === 'internal' ? 'internal' : 'public'}${m.author_type === 'user' ? ' activity-item--customer' : ''}`}>
                    <div className="msg-meta">
                      <span className="avatar avatar--sm">{initials(m.author_type === 'user' ? ticket.customer_name || 'C' : m.author)}</span>
                      <strong>{m.author_type === 'user' ? ticket.customer_name || 'Customer' : m.author}</strong>
                      <span className="muted small">
                        {m.visibility === 'internal' ? 'Internal note' : m.author_type === 'user' ? 'Customer' : 'Reply to customer'}
                        {m.via === 'email' ? ' · by email' : ''} · {formatDateTime(m.created_at)}
                      </span>
                    </div>
                    <p style={{ whiteSpace: 'pre-wrap' }}>{m.body}</p>
                  </li>
                ),
              )}
            </ul>
          </section>
          {a.can_reply && (
            <form className="card compose-card" onSubmit={send}>
              <div className="tabs tabs--small" role="tablist" aria-label="Reply or note" onKeyDown={(e) => onTabListKey(e, notesOnly ? ['internal'] : ['public', 'internal'], mode, setMode)}>
                {!notesOnly && <button type="button" role="tab" id="reply-tab-public" aria-controls="reply-panel" aria-selected={mode === 'public'} tabIndex={mode === 'public' ? 0 : -1} className={mode === 'public' ? 'active' : ''} onClick={() => setMode('public')}>Reply to customer</button>}
                <button type="button" role="tab" id="reply-tab-internal" aria-controls="reply-panel" aria-selected={mode === 'internal'} tabIndex={mode === 'internal' ? 0 : -1} className={mode === 'internal' ? 'active' : ''} onClick={() => setMode('internal')}>Internal note</button>
              </div>
              <textarea id="reply-panel" role="tabpanel" aria-labelledby={mode === 'public' ? 'reply-tab-public' : 'reply-tab-internal'} rows={4} className={mode === 'internal' ? 'note-input' : ''} value={draft} onChange={(e) => setDraft(e.target.value)}
                aria-label={mode === 'public' ? 'Reply to customer' : 'Internal note'}
                placeholder={mode === 'public' ? `Write a reply to ${ticket.customer_name || 'the customer'}...` : 'Private note, only the team can see this'} />
              <div className="row-end">
                <span className="muted small">{mode === 'public' ? 'Shown on the ticket page and emailed to the customer.' : 'Never shown to the customer.'}</span>
                <button type="submit" className="btn btn-primary" disabled={!draft.trim() || busy}>{mode === 'public' ? 'Send reply' : 'Add note'}</button>
              </div>
            </form>
          )}
          {ticket.status === 'resolved' && (
            <p className="resolved-note">Resolved {ticket.resolved_at ? formatDateTime(ticket.resolved_at) : ''}. If the customer replies or reopens it, it goes back to the queue for someone else.{a.can_reopen ? ' As a manager you can also reopen it with the Status menu.' : ''}</p>
          )}
        </div>

        <aside className="detail-side">
          <CustomerCard key={`c${fixRuns}`} base={base} ticket={ticket} />
          <TicketFixTools base={base} onDone={() => { setFixRuns((n) => n + 1); reload(); }} />
          <VoushCard key={`v${fixRuns}-${ticket.updated_at}`} base={base} ticket={ticket} onChange={reload} />
          <section className="card">
            <h3>Details</h3>
            <dl className="kv kv--stacked">
              <dt>Topic</dt><dd>{(a.can_reply || can(me, 'manageCategories')) ? (
                <select aria-label="Category" value={ticket.topic} disabled={busy}
                  onChange={(e) => void act(() => request('staff', 'POST', `${base}/topic`, { topic: e.target.value }))}>
                  {(categories.data ?? []).filter((c) => c.is_active || c.key === ticket.topic).map((c) => (
                    <option key={c.key} value={c.key}>{c.label}{c.is_active ? '' : ' (deleted)'}</option>
                  ))}
                  {!(categories.data ?? []).some((c) => c.key === ticket.topic) && <option value={ticket.topic}>{ticket.topic_label}</option>}
                </select>
              ) : ticket.topic_label}</dd>
              <dt>Owner</dt><dd>{ticket.owner_name ?? 'Unassigned'}</dd>
              <dt>Created</dt><dd>{formatDateTime(ticket.created_at)}</dd>
              <dt>Updated</dt><dd>{formatDateTime(ticket.updated_at)}</dd>
              <dt>Customer rating</dt><dd>{ticket.rating ? `${ticket.rating === 'up' ? '👍 Solved' : '👎 Not solved'}${ticket.rating_comment ? ` · "${ticket.rating_comment}"` : ''}` : ticket.status === 'resolved' ? 'Not rated yet' : '-'}</dd>
              <dt>Reopened</dt><dd>{ticket.reopen_label?.replace('Reopened ', '') ?? 'Never'}</dd>
              {(ticket.previous_owners?.length ?? 0) > 0 && (
                <><dt>Previous owners</dt><dd title="They worked on it before the customer reopened it, so it goes to someone else.">{ticket.previous_owners!.join(', ')}</dd></>
              )}
            </dl>
          </section>
          <AssignmentHistory history={ticket.assignment_history ?? []} />
        </aside>
      </div>
    </section>
  );
}

// Who had this ticket before and who has it now, oldest first.
function AssignmentHistory({ history }: { history: AssignmentStint[] }) {
  const how = (h: AssignmentStint) => (h.how === 'auto' ? 'Auto-assigned' : h.how === 'took it' ? 'Took it' : h.how.charAt(0).toUpperCase() + h.how.slice(1));
  const ended = (h: AssignmentStint) => (h.ended === 'reopened' ? 'released when the customer reopened it' : 'reassigned');
  return (
    <section className="card">
      <h3>Assignment history</h3>
      {history.length === 0 ? (
        <p className="muted small">Nobody has been assigned yet.</p>
      ) : (
        <ol className="assign-history">
          {history.map((h, i) => (
            <li key={i} className={h.until ? '' : 'is-current'}>
              <strong>{h.owner}</strong>{!h.until && <span className="assign-now">Now</span>}
              <div className="muted small">
                {how(h)} {formatDateTime(h.since)}
                {h.until && <>, {ended(h)} {formatDateTime(h.until)}</>}
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

// Live from the Voushify API; nothing about the customer is stored by us beyond the ticket.
function CustomerCard({ base, ticket }: { base: string; ticket: StaffTicketDetail }) {
  const p = useApi(() => request<CustomerProfile>('staff', 'GET', `${base}/customer`), [base]);
  return (
    <section className="card">
      <h3>Customer</h3>
      <div className="customer-head">
        <span className="avatar avatar--lg">{initials(p.data?.name || ticket.customer_name || 'C')}</span>
        <div>
          <strong>{p.data?.name || ticket.customer_name}</strong>
          <div className="muted small">{ticket.customer_email}</div>
        </div>
      </div>
      {p.error && <p className="muted small">Voushify profile unavailable: {p.error}</p>}
      {p.data && (
        <dl className="kv">
          <dt>Voushify ID</dt><dd>{p.data.id}</dd>
          {p.data.handle && (<><dt>Handle</dt><dd>@{p.data.handle}</dd></>)}
          {p.data.plan && (<><dt>Plan</dt><dd>{planLabel(p.data.plan)}</dd></>)}
          {p.data.account_status && (<><dt>Account</dt><dd>{labelize(p.data.account_status)}</dd></>)}
          <Verification profile={p.data} />
          {p.data.voush_counts && (<><dt>Voushes</dt><dd>{p.data.voush_counts.total} (public {p.data.voush_counts.public}, network {p.data.voush_counts.network}, restricted {p.data.voush_counts.restricted})</dd></>)}
        </dl>
      )}
    </section>
  );
}

const CONSENT_TEXT: Record<string, string> = {
  pending: 'Waiting for the customer to answer in Voushify.',
  granted: 'The customer allowed the team to read their network and restricted voushes on this ticket.',
  declined: 'The customer declined. Network and restricted voushes stay hidden.',
  expired: 'The request expired without an answer.',
  closed: 'Closed because the ticket was resolved.',
};

function Verification({ profile }: { profile: CustomerProfile }) {
  const parts = [
    ['Email', profile.email_verified],
    ['Phone', profile.phone_verified],
    ['ID', profile.id_verified],
  ] as const;
  if (parts.some(([, on]) => on !== undefined)) {
    return (
      <>
        <dt>Verification</dt>
        <dd>{parts.map(([name, on]) => `${name} ${on ? 'yes' : 'no'}`).join(', ')}</dd>
      </>
    );
  }
  if (profile.verified !== undefined) {
    return (<><dt>Verified</dt><dd>{profile.verified ? 'Yes' : 'No'}</dd></>);
  }
  return null;
}

// Voush documents/videos come through our backend with the staff token, never from Voushify directly.
// Open the window before the download finishes, or the browser treats it as a blocked popup.
async function openAttachment(path: string, setError: (e: string | null) => void) {
  const popup = window.open('', '_blank', 'noopener');
  try {
    const url = await blobUrl('staff', path);
    if (popup) popup.location.href = url;
    else {
      const a = document.createElement('a');
      a.href = url;
      a.target = '_blank';
      a.rel = 'noopener';
      document.body.appendChild(a);
      a.click();
      a.remove();
    }
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (e) {
    popup?.close();
    setError(errText(e));
  }
}

function reportSummary(voush: { reports?: { reason: string | null }[]; report_reason: string | null }) {
  const reasons = (voush.reports ?? []).map((r) => r.reason).filter((r): r is string => !!r);
  if (reasons.length) return `: ${reasons.join('; ')}`;
  return voush.report_reason ? `: ${voush.report_reason}` : '';
}

function VoushCard({ base, ticket, onChange }: { base: string; ticket: StaffTicketDetail; onChange: () => void }) {
  if (!ticket.voush_topic) {
    return (
      <section className="card">
        <h3>Voushes</h3>
        <p className="muted small">This topic ({ticket.topic_label}) does not show voush content.</p>
      </section>
    );
  }
  return <VoushPanelCard base={base} onChange={onChange} />;
}

function VoushPanelCard({ base, onChange }: { base: string; onChange: () => void }) {
  const v = useApi(() => request<VoushPanel>('staff', 'GET', `${base}/voushes`), [base]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function requestConsent() {
    setBusy(true);
    setError(null);
    try {
      await request('staff', 'POST', `${base}/consent`);
      v.reload();
      onChange();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const consent = v.data?.consent;
  return (
    <section className="card">
      <h3>Voushes</h3>
      {v.loading && !v.data && <p className="muted small">Loading from Voushify...</p>}
      {v.error && <p className="error">{v.error}</p>}
      {v.data && (
        <>
          <ul className="voush-list">
            {v.data.items.map((x) => (
              <li key={x.id} className="voush-item">
                <span className="pill pill--plan">{labelize(x.type)}</span>{' '}
                {x.reported && <span className="pill pill--high">Reported{reportSummary(x)}</span>}
                {x.text_visible ? (
                  <>
                    <p><strong>{x.author_name}</strong>: {x.text}</p>
                    {x.attachments.length > 0 && (
                      <ul className="small">
                        {x.attachments.map((a) => (
                          <li key={a.id}>
                            <button type="button" className="btn btn-secondary btn-sm"
                              onClick={() => openAttachment(`${base}/voushes/${x.id}/attachments/${a.id}`, setError)}>
                              {a.kind === 'video' ? 'Video' : 'Document'}: {a.file_name}
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </>
                ) : (
                  <p className="voush-hidden small">Text hidden. {x.hidden_reason}</p>
                )}
              </li>
            ))}
            {v.data.items.length === 0 && <li className="muted small">No voushes.</li>}
          </ul>
          <div className="consent-box">
            <span className="small">
              <strong>Consent:</strong> {consent ? `${labelize(consent.status)}. ${CONSENT_TEXT[consent.status] ?? ''}` : 'Not requested.'}
            </span>
            <div className="row-end">
              {consent?.status === 'pending' && (
                <button type="button" className="btn btn-secondary btn-sm" onClick={v.reload}>Check status</button>
              )}
              {v.data.can_request_consent && (
                <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => void requestConsent()}>
                  Request consent
                </button>
              )}
            </div>
            {error && <p className="error" role="alert">{error}</p>}
          </div>
        </>
      )}
    </section>
  );
}

// Resolve: say what was done or decided (Nov 3 meeting: "the agent has to log it" and the person who
// raised the ticket learns what happened). Reported-voush tickets have no customer to tell, so it is an
// internal note there.
function ResolveModal({ internal, busy, error, onClose, onSave }: { internal: boolean; busy: boolean; error: string | null; onClose: () => void; onSave: (note: string) => Promise<void> }) {
  const [note, setNote] = useState('');
  return (
    <Modal labelledBy="resolve-title" onClose={onClose}>
      <form className="resolve-form" onSubmit={(e) => { e.preventDefault(); void onSave(note.trim()); }}>
        <h2 id="resolve-title">Resolve this ticket</h2>
        <p className="small">{internal
          ? 'What did you decide, and why? This is saved as an internal note in the activity.'
          : 'What was done or decided? The customer gets this as a reply and by email.'}</p>
        {error && <p className="error small" role="alert">{error}</p>}
        <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={5} required minLength={3} maxLength={5000} autoFocus
          aria-label="What was done" />
        <div className="modal-actions">
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={busy || note.trim().length < 3}>{busy ? 'Resolving...' : 'Resolve'}</button>
        </div>
      </form>
    </Modal>
  );
}

// The approval flow for sensitive fix tools (Nov 3): Request sent -> Accepted / Declined -> Completed.
const fmtValues = (v: Record<string, string>) => Object.entries(v).filter(([, x]) => String(x).trim()).map(([k, x]) => `${k.replace(/_/g, ' ')}: ${x}`).join(', ');

function ApprovalCard({ r, base, canApprove, meId, onDone }: { r: ActionRequest; base: string; canApprove: boolean; meId?: number; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const mine = r.requested_by_id === meId;
  if (r.status === 'cancelled') return null;
  async function go(path: string, body?: unknown) {
    setBusy(true); setError(null);
    try { await request('staff', 'POST', path, body); onDone(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  const what = `${r.tool_label}${Object.keys(r.values).length ? ` (${fmtValues(r.values)})` : ''}`;
  return (
    <section className={`card approval-card approval-card--${r.status}`} aria-label="Approval">
      <h3>Manager approval: {what}</h3>
      <p className="small">Asked by <strong>{r.requested_by}</strong> {formatDateTime(r.created_at)}: "{r.reason}"</p>
      {r.status === 'pending' && (
        <>
          <p className="small muted">Waiting for a manager. Nothing has changed in Voushify yet.</p>
          {canApprove && !mine && (
            <div className="approval-actions">
              <input type="text" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (needed to decline)" aria-label="Decision note" />
              <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => void go(`/staff/approvals/${r.id}/approve`, { note: note.trim() || null })}>Approve</button>
              <button type="button" className="btn btn-secondary btn-sm" disabled={busy || note.trim().length < 3} onClick={() => void go(`/staff/approvals/${r.id}/decline`, { note: note.trim() })}>Decline</button>
            </div>
          )}
          {(mine || canApprove) && <button type="button" className="link-btn small" disabled={busy} onClick={() => void go(`${base}/approval/cancel`)}>Withdraw request</button>}
        </>
      )}
      {r.status === 'approved' && (
        <>
          <p className="small">Approved by <strong>{r.decided_by}</strong> {r.decided_at ? formatDateTime(r.decided_at) : ''}{r.decision_note ? `: "${r.decision_note}"` : ''}.</p>
          {(mine || canApprove) ? (
            <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => void go(`${base}/approval/run`)}>{busy ? 'Working...' : `Carry it out: ${r.tool_label}`}</button>
          ) : <p className="small muted">{r.requested_by} can carry it out now.</p>}
        </>
      )}
      {r.status === 'declined' && <p className="small">Declined by <strong>{r.decided_by}</strong>{r.decision_note ? `: "${r.decision_note}"` : ''}. Tell the customer, or ask again with a different change.</p>}
      {r.status === 'expired' && <p className="small">Expired: no manager answered{r.decided_at ? ` by ${formatDateTime(r.decided_at)}` : ''}. Nothing changed in Voushify. Ask again from the fix tools if it's still needed.</p>}
      {r.status === 'completed' && <p className="small">Done by {r.completed_by} {r.completed_at ? formatDateTime(r.completed_at) : ''}: {r.result}. Reply to the customer and resolve the ticket.</p>}
      {error && <p className="error small" role="alert">{error}</p>}
    </section>
  );
}
