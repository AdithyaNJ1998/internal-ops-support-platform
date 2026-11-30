import { useEffect, useState } from 'react';
import { query, request } from '../../apiClient';
import OpsNav from '../../components/OpsNav';
import { StatusPill } from '../../components/Pills';
import { formatDateTime, formatFullDate, initials, labelize } from '../../format';
import { planLabel } from '../../plans';
import { Link, navigate, useLocation } from '../../router';
import type { CustomerDetail, CustomerListItem, Paged } from '../../types';
import { useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';

// Customers, read live from the Voushify ops API through our backend. We never store customer records;
// only their tickets come from our database. Voush text is only shown inside a ticket (Voushify's rule).
const SIZE = 20;

function verificationSummary(p: { verified?: boolean; email_verified?: boolean; phone_verified?: boolean; id_verified?: boolean }) {
  if (p.email_verified !== undefined || p.phone_verified !== undefined || p.id_verified !== undefined) {
    const bit = (name: string, on?: boolean) => `${name} ${on ? 'yes' : 'no'}`;
    return `${bit('Email', p.email_verified)}, ${bit('phone', p.phone_verified)}, ${bit('ID', p.id_verified)}`;
  }
  if (p.verified !== undefined) return p.verified ? 'Verified' : 'Not verified';
  return '';
}

export default function Customers({ userId }: { userId?: string }) {
  return (
    <>
      <OpsNav />
      <main className="ops-page">{userId ? <Detail userId={userId} /> : <List />}</main>
    </>
  );
}

function List() {
  usePageTitle('Customers', 'Voushify Ops');
  const { query: params } = useLocation();
  const urlQ = params.get('q') ?? '';
  const [q, setQ] = useState(urlQ);
  const [term, setTerm] = useState(urlQ);
  const [page, setPage] = useState(1);
  useEffect(() => {
    setQ(urlQ);
    setTerm(urlQ);
    setPage(1);
  }, [urlQ]);
  useEffect(() => {
    const id = setTimeout(() => { setTerm(q.trim()); setPage(1); }, 300);
    return () => clearTimeout(id);
  }, [q]);
  const r = useApi(() => request<Paged<CustomerListItem>>('staff', 'GET', `/staff/customers${query({ q: term || null, page, page_size: SIZE })}`), [term, page]);
  return (
    <section className="card queue-card">
      <h2>Customers</h2>
      <p className="muted small">From Voushify. Search by name, email, handle or Voushify ID.</p>
      <input className="search" type="search" placeholder="Search customers" aria-label="Search customers" value={q} onChange={(e) => setQ(e.target.value)} />
      {r.error && <p className="error" role="alert">{r.error}</p>}
      {r.loading && !r.data && <p className="muted empty-row">Loading...</p>}
      {r.data && r.data.items.length === 0 && <p className="muted empty-row">No customer matches.</p>}
      {r.data && r.data.items.length > 0 && (
        <div className="table-wrap">
          <table className="ticket-table">
            <thead>
              <tr><th>Customer</th><th>Plan</th><th>Account</th><th>Voushes</th><th>Open tickets</th><th>Joined</th></tr>
            </thead>
            <tbody>
              {r.data.items.map((c) => (
                <tr key={c.id}>
                  <td><Link className="ticket-link" to={`/ops/customers/${encodeURIComponent(String(c.id))}`}>{c.name}</Link><div className="muted small truncate">{c.email}</div></td>
                  <td>{planLabel(c.plan)}</td>
                  <td>{c.account_status ? labelize(c.account_status) : '-'}<div className="muted small">{verificationSummary(c)}</div></td>
                  <td>{c.voush_counts?.total ?? '-'}</td>
                  <td>{c.ticket_counts.open}</td>
                  <td>{c.joined_at ? formatFullDate(c.joined_at) : '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {r.data && r.data.total > SIZE && (
        <div className="row-end">
          <button type="button" className="btn btn-secondary btn-sm" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
          <button type="button" className="btn btn-secondary btn-sm" disabled={page * SIZE >= r.data.total} onClick={() => setPage(page + 1)}>Next</button>
        </div>
      )}
    </section>
  );
}

function Detail({ userId }: { userId: string }) {
  const r = useApi(() => request<CustomerDetail>('staff', 'GET', `/staff/customers/${encodeURIComponent(userId)}`), [userId]);
  const p = r.data?.profile;
  usePageTitle(p?.name ?? 'Customer', 'Voushify Ops');
  return (
    <>
      <p><button type="button" className="btn btn-secondary btn-sm" onClick={() => navigate('/ops/customers')}>Back to customers</button></p>
      {r.error && <p className="error" role="alert">{r.error}</p>}
      {r.loading && !r.data && <p className="muted empty-row">Loading...</p>}
      {p && r.data && (
        <div className="manager-grid">
          <section className="card">
            <h3>Customer</h3>
            <div className="customer-head">
              <span className="avatar avatar--lg">{initials(p.name || 'C')}</span>
              <div>
                <strong>{p.name}</strong>
                <div className="muted small">{p.email}</div>
              </div>
            </div>
            <dl className="kv">
              <dt>Voushify ID</dt><dd>{p.id}</dd>
              {p.handle && (<><dt>Handle</dt><dd>@{p.handle}</dd></>)}
              {p.plan && (<><dt>Plan</dt><dd>{planLabel(p.plan)}</dd></>)}
              {p.account_status && (<><dt>Account</dt><dd>{labelize(p.account_status)}</dd></>)}
              <dt>Verification</dt><dd>{verificationSummary(p)}</dd>
              {p.joined_at && (<><dt>Joined</dt><dd>{formatFullDate(p.joined_at)}</dd></>)}
            </dl>
            <h3 className="mt">Voushes</h3>
            {p.voush_counts ? (
              <dl className="kv">
                <dt>Total</dt><dd>{p.voush_counts.total}</dd>
                <dt>Public</dt><dd>{p.voush_counts.public}</dd>
                <dt>Network</dt><dd>{p.voush_counts.network}</dd>
                <dt>Restricted</dt><dd>{p.voush_counts.restricted}</dd>
              </dl>
            ) : <p className="muted small">Not available from Voushify.</p>}
            <p className="muted small">Voush text is shown inside a voush-related ticket, following Voushify's visibility rules.</p>
          </section>
          <section className="card">
            <h3>Tickets</h3>
            {r.data.tickets.length === 0 && <p className="muted">No tickets yet.</p>}
            <ul className="article-list">
              {r.data.tickets.map((t) => (
                <li key={t.id} className="article">
                  <span>
                    <Link className="ticket-link" to={`/ops/tickets/${t.reference}?from=${encodeURIComponent(`/ops/customers/${encodeURIComponent(userId)}`)}`}>{t.reference}</Link> {t.subject}
                    <br />
                    <span className="muted small">{t.topic_label} · Opened {formatDateTime(t.created_at)}{t.owner_name ? ` · ${t.owner_name}` : ''}</span>
                  </span>
                  <StatusPill status={t.status} />
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}
    </>
  );
}
