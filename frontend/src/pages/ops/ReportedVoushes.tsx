import { useState } from 'react';
import { query, request } from '../../apiClient';
import OpsNav from '../../components/OpsNav';
import { formatDateTime } from '../../format';
import type { Paged, ReportedVoush } from '../../types';
import { useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';
import { can, useSession } from '../../session';
import { errText } from '../../useApi';

// Public voushes that a viewer reported, read live from the Voushify API.
const SIZE = 20;

export default function ReportedVoushes() {
  usePageTitle('Reported voushes', 'Voushify Ops');
  const [page, setPage] = useState(1);
  const { staff: me } = useSession();
  const canModerate = can(me, 'moderateVoushes');
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  async function resolve(id: string, action: 'remove' | 'dismiss') {
    setBusy(id);
    setActionError(null);
    try {
      await request('staff', 'POST', `/staff/reported-voushes/${encodeURIComponent(id)}/resolve`, { action });
      r.reload();
    } catch (e) {
      setActionError(errText(e));
    } finally {
      setBusy(null);
    }
  }
  const r = useApi(() => request<Paged<ReportedVoush>>('staff', 'GET', `/staff/reported-voushes${query({ page, page_size: SIZE })}`), [page]);
  return (
    <>
      <OpsNav />
      <main className="ops-page">
        <section className="card queue-card">
          <h2>Reported public voushes</h2>
          <p className="muted small">From Voushify. Only public voushes that someone reported are listed here.</p>
          {actionError && <p className="error" role="alert">{actionError}</p>}
          {r.error && <p className="error" role="alert">{r.error}</p>}
          {r.loading && !r.data && <p className="muted empty-row">Loading...</p>}
          {!r.error && r.data && r.data.items.length === 0 && <p className="muted empty-row">Nothing reported.</p>}
          {r.data && r.data.items.length > 0 && (
            <div className="table-wrap">
              <table className="ticket-table">
                <thead>
                  <tr><th>Voush</th><th>About</th><th>Written by</th><th>Report reason</th><th>Reported</th>{canModerate && <th>Action</th>}</tr>
                </thead>
                <tbody>
                  {r.data.items.map((v) => (
                    <tr key={v.id}>
                      <td style={{ maxWidth: 420 }}>{v.text}<div className="muted small">{v.id}</div></td>
                      <td>{v.voushee_name}<div className="muted small">{v.voushee_email}</div></td>
                      <td>{v.author_name ?? '-'}</td>
                      <td>{(v.reports?.map((r) => r.reason).filter(Boolean).join('; ')) || v.report_reason || '-'}</td>
                      <td>{v.reported_at ? formatDateTime(v.reported_at) : '-'}</td>
                      {canModerate && (
                        <td>
                          <div className="row-actions">
                            <button type="button" className="btn btn-secondary btn-sm" disabled={busy === v.id} onClick={() => resolve(v.id, 'remove')}>Remove voush</button>
                            <button type="button" className="btn btn-secondary btn-sm" disabled={busy === v.id} onClick={() => resolve(v.id, 'dismiss')}>Dismiss report</button>
                          </div>
                        </td>
                      )}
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
      </main>
    </>
  );
}
