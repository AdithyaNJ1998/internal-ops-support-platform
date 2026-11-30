import { useState } from 'react';
import { request } from '../../apiClient';
import CustomerNav from '../../components/CustomerNav';
import { Link } from '../../router';
import { useSession } from '../../session';
import type { Ticket } from '../../types';
import { errText, useApi } from '../../useApi';
import { formatDate } from '../../format';
import { usePageTitle } from '../../usePageTitle';

export default function HelpSupport() {
  usePageTitle('Help and Support');
  const { customer } = useSession();
  const t = useApi(() => request<{ items: Ticket[] }>('customer', 'GET', '/customer/tickets'), []);
  const open = (t.data?.items ?? []).filter((x) => x.status !== 'resolved').length;
  return (
    <>
      <CustomerNav />
      <main className="help-page">
        <div className="help-main">
          <h1>Help and Support</h1>
          <p>Hi {customer?.name?.split(' ')[0] || 'there'}. Tell us what is wrong and our team will reply here and by email.</p>
          <section className="card">
            <h2>Common questions</h2>
            <h3>How do I contact support?</h3>
            <p>Choose Contact support, pick the topic that fits, and describe what happened. You can attach up to 3 screenshots, 5 MB each.</p>
            <h3>Where is my reply?</h3>
            <p>Replies show on My tickets. If email is turned on for this environment, you also get a copy. Keep the ticket number (VS-####) in the subject if you answer by email.</p>
            <h3>Can I reopen a ticket?</h3>
            <p>Yes. Open the resolved ticket and choose Reopen, or send a reply. A ticket that has been waiting on you is closed automatically after the waiting period, and you can still reopen it.</p>
            <h3>Why would you ask to read a voush?</h3>
            <p>Public reported voushes can be read by the team. Network and restricted voushes stay hidden until you grant consent for that ticket.</p>
          </section>
        </div>
        <aside className="help-side">
          <section className="support-card support-card--pro" aria-labelledby="still-need-help">
            <h2 id="still-need-help">Still need help?</h2>
            {t.error ? <p className="error" role="alert">Could not load your tickets. {t.error}</p> : t.loading && !t.data ? <p className="muted">Checking your open tickets...</p> : <p className="muted">You have {open} open ticket{open === 1 ? '' : 's'}.</p>}
            <Link className="btn btn-primary" to="/support/tickets/new">Contact support</Link>{' '}
            <Link className="btn btn-secondary" to="/support/tickets">My tickets</Link>
          </section>
          {PLAN_UPGRADES && <UpgradeCard />}
        </aside>
      </main>
    </>
  );
}

interface PlanInfo {
  plan: string | null;
  can_request_upgrade: boolean;
  upgrade_to: string;
  latest_request: { status: 'pending' | 'approved' | 'declined' | 'cancelled'; created_at: string; decided_at: string | null; decision_note: string | null } | null;
}
const cap = (s: string | null | undefined) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : '');

// Upgrade to Pro (Reda, 27 Oct): the customer asks here, a manager approves it in the Ops portal.
// Upgrade to Pro requests are off for now (Vishu, 3 Nov): approval and payment still need Reda's decision.
// Set to true to bring back the card; the Approvals page is in pages/ops/Approvals.tsx.
const PLAN_UPGRADES = false;

function UpgradeCard() {
  const p = useApi(() => request<PlanInfo>('customer', 'GET', '/customer/plan'), []);
  const [note, setNote] = useState('');
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const d = p.data;
  if (!d) return null;
  const last = d.latest_request;
  if (!d.can_request_upgrade && last?.status !== 'pending') return null; // already Pro or above
  async function send() {
    setBusy(true); setError(null);
    try {
      p.setData(await request<PlanInfo>('customer', 'POST', '/customer/plan-requests', { note: note.trim() || null }));
      setOpen(false); setNote('');
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  return (
    <section className="support-card support-card--basic" aria-labelledby="upgrade-title">
      <h2 id="upgrade-title">Upgrade to {cap(d.upgrade_to)}</h2>
      <p className="muted">You are on the {cap(d.plan) || 'current'} plan.</p>
      {last?.status === 'pending' ? (
        <p><strong>Request sent {formatDate(last.created_at)}.</strong> Our team will review it and your plan changes as soon as it is approved.</p>
      ) : (
        <>
          {last?.status === 'declined' && <p className="plan-note">Your last request was not approved{last.decision_note ? `: ${last.decision_note}` : '.'} You can ask again.</p>}
          {last?.status === 'approved' && <p className="plan-note">Your last request was approved.</p>}
          {!open ? (
            <button type="button" className="btn btn-primary" onClick={() => setOpen(true)}>Request upgrade to {cap(d.upgrade_to)}</button>
          ) : (
            <div className="upgrade-form">
              <label className="field"><span className="field-label">Anything we should know? (optional)</span>
                <textarea rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
              </label>
              {error && <p className="error" role="alert">{error}</p>}
              <div className="rating-actions">
                <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void send()}>{busy ? 'Sending...' : 'Send request'}</button>
                <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => setOpen(false)}>Cancel</button>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}
