import { useState } from 'react';
import type { FormEvent } from 'react';
import { request, upload } from '../../apiClient';
import CustomerNav from '../../components/CustomerNav';
import Images from '../../components/Images';
import { StatusPill } from '../../components/Pills';
import { formatDate, formatDateTime, humanizeText, withoutOpeningCopy } from '../../format';
import { autoResolveDays } from '../../publicConfig';
import { Link } from '../../router';
import type { Attachment, CustomerTicketDetail, Ticket } from '../../types';
import { errText, useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';

export default function MyTickets({ reference }: { reference?: string }) {
  usePageTitle(reference ?? 'My tickets');
  const list = useApi(() => request<{ items: Ticket[] }>('customer', 'GET', '/customer/tickets'), [reference]);
  return (
    <>
      <CustomerNav />
      <main className="mytickets-page">
        <section className="card ticket-list-card">
          <div className="list-head">
            <h1>My tickets</h1>
            <Link className="btn btn-primary btn-sm" to="/support/tickets/new">New ticket</Link>
          </div>
          {list.error && <p className="error">{list.error}</p>}
          {list.loading && !list.data && <p className="muted">Loading your tickets...</p>}
          <ul className="ticket-cards">
            {(list.data?.items ?? []).map((t) => (
              <li key={t.id}>
                <Link to={`/support/tickets/${t.reference}`} className={`ticket-card${t.reference === reference ? ' selected' : ''}`}>
                  <div className="ticket-card-top">
                    <strong>{t.reference}</strong>
                    <StatusPill status={t.status} />
                  </div>
                  <div className="truncate">{t.subject}</div>
                  <div className="muted small">{t.topic_label} · {formatDate(t.created_at)}</div>
                </Link>
              </li>
            ))}
            {list.data && list.data.items.length === 0 && <li className="muted empty">You have no tickets yet.</li>}
          </ul>
        </section>
        {reference ? <Detail reference={reference} onChange={list.reload} /> : (
          <section className="card empty-detail"><p className="muted">Choose a ticket to see the conversation.</p></section>
        )}
      </main>
    </>
  );
}

function Detail({ reference, onChange }: { reference: string; onChange: () => void }) {
  const base = `/customer/tickets/${encodeURIComponent(reference)}`;
  const t = useApi(() => request<CustomerTicketDetail>('customer', 'GET', base), [base]);
  const [draft, setDraft] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function run(fn: () => Promise<CustomerTicketDetail | Attachment[]>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      t.reload();
      onChange();
      return true;
    } catch (e) {
      setError(errText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function reply(e: FormEvent) {
    e.preventDefault();
    if (draft.trim() && (await run(() => request('customer', 'POST', `${base}/messages`, { body: draft.trim() })))) setDraft('');
  }
  async function addImages(files: FileList | null, input: HTMLInputElement) {
    const picked = Array.from(files ?? []);
    input.value = '';
    if (!picked.length) return;
    const max = 5 * 1024 * 1024;
    if (picked.some((f) => f.size > max)) {
      setError('Each image must be 5 MB or smaller.');
      return;
    }
    if (picked.length + (t.data?.attachments.length ?? 0) > 3) {
      setError('A ticket can have at most 3 images.');
      return;
    }
    const form = new FormData();
    picked.forEach((f) => form.append('images', f));
    await run(() => upload('customer', `${base}/images`, form));
  }

  if (t.loading && !t.data) return <section className="card"><p className="muted">Loading...</p></section>;
  if (!t.data) return <section className="card"><h2>{t.error ?? 'Ticket not found'}</h2></section>;
  const d = t.data;
  return (
    <section className="card conversation-card">
      <header className="detail-head">
        <h2>{d.reference} · {d.subject}</h2>
        <div><StatusPill status={d.status} /> <span className="muted small">{d.topic_label} · opened {formatDateTime(d.created_at)}</span></div>
      </header>
      <p style={{ whiteSpace: 'pre-wrap' }}>{humanizeText(d.description)}</p>
      <Images who="customer" base={base} items={d.attachments} />
      {d.attachments.length < 3 && (
        <label className="field">
          <span className="field-label small">Add screenshots ({3 - d.attachments.length} left)</span>
          <input type="file" aria-label="Add screenshots" accept="image/png,image/jpeg,image/gif,image/webp" multiple disabled={busy} onChange={(e) => void addImages(e.target.files, e.currentTarget)} />
        </label>
      )}
      <ul className="conversation">
        {withoutOpeningCopy(d.description, d.timeline).map((m) => (
          <li key={m.id} className={`activity-item ${m.author_type === 'user' ? 'activity-item--customer' : ''}`}>
            <div className="msg-meta">
              <strong>{m.author_type === 'user' ? 'You' : 'Voushify Support'}</strong>
              <span className="muted small">{formatDateTime(m.created_at)}{m.via === 'email' ? ' · by email' : ''}</span>
            </div>
            <p style={{ whiteSpace: 'pre-wrap' }}>{m.body}</p>
          </li>
        ))}
      </ul>
      {d.status === 'waiting_on_user' && (
        <p className="plan-note">We are waiting for your reply. If we don't hear from you within {autoResolveDays()} days, this ticket closes by itself. You can always reopen it.</p>
      )}
      {d.status === 'resolved' && <Rating ticket={d} busy={busy} onRate={(rating, comment) => void run(() => request('customer', 'POST', `${base}/rating`, { rating, comment }))}
        onReopen={() => void run(() => request('customer', 'POST', `${base}/reopen`))} />}
      {error && <p className="error" role="alert">{error}</p>}
      <form className="reply-box" onSubmit={reply}>
        <textarea rows={3} value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Your reply"
          placeholder={d.status === 'resolved' ? 'Still need help? Replying reopens this ticket.' : 'Write a reply...'} />
        <div className="row-end">
          <button type="submit" className="btn btn-primary" disabled={!draft.trim() || busy}>Send reply</button>
        </div>
      </form>
    </section>
  );
}

// "Did this solve your problem?" on a resolved ticket (Reda, 27 Oct). Thumbs down asks what is still
// wrong and offers to reopen; the team sees the rating on the ticket and in Reports.
function Rating({ ticket, busy, onRate, onReopen }: {
  ticket: Ticket; busy: boolean; onRate: (rating: 'up' | 'down', comment?: string) => void; onReopen: () => void;
}) {
  const [down, setDown] = useState(false);
  const [comment, setComment] = useState('');
  if (ticket.rating === 'up') {
    return (
      <div className="rating-box">
        <p><strong>Thanks for letting us know!</strong> Glad it is solved. 👍</p>
        <button type="button" className="btn btn-secondary" disabled={busy} onClick={onReopen}>Reopen ticket</button>
      </div>
    );
  }
  if (ticket.rating === 'down' && !down) {
    return (
      <div className="rating-box">
        <p><strong>Sorry this did not solve it.</strong>{ticket.rating_comment ? ` You said: "${ticket.rating_comment}"` : ''}</p>
        <div className="rating-actions">
          <button type="button" className="btn btn-primary" disabled={busy} onClick={onReopen}>Reopen ticket</button>
          <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => onRate('up')}>Actually, it is solved</button>
        </div>
      </div>
    );
  }
  return (
    <div className="rating-box">
      <p><strong>Did this solve your problem?</strong></p>
      <div className="rating-actions">
        <button type="button" className="btn btn-secondary rating-btn" aria-label="Yes, solved" disabled={busy} onClick={() => onRate('up')}>👍 Yes</button>
        <button type="button" className="btn btn-secondary rating-btn" aria-label="No, not solved" disabled={busy} onClick={() => setDown(true)}>👎 No</button>
        {!down && <button type="button" className="btn btn-secondary" disabled={busy} onClick={onReopen}>Reopen ticket</button>}
      </div>
      {down && (
        <div className="rating-down">
          <label className="field"><span className="field-label">What is still wrong? (optional)</span>
            <textarea rows={2} maxLength={1000} value={comment} onChange={(e) => setComment(e.target.value)} />
          </label>
          <div className="rating-actions">
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => { onRate('down', comment.trim() || undefined); setDown(false); }}>Send</button>
            <button type="button" className="btn btn-secondary" disabled={busy} onClick={onReopen}>Reopen ticket instead</button>
          </div>
        </div>
      )}
    </div>
  );
}
