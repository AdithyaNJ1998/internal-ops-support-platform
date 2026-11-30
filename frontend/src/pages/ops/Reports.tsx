import { useState } from 'react';
import { download, query, request } from '../../apiClient';
import OpsNav from '../../components/OpsNav';
import { can, useSession } from '../../session';
import { errText, useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';
import { zonedToday } from '../../format';

// Reports by staff member and by category (Reda, 27 Oct). Any date range; CSV for whoever has
// "Export reports" (Super Admin by default). Numbers come from /api/staff/reports.
interface Base { resolved: number; reopened: number; avg_resolve_hours: number | null; thumbs_up: number; thumbs_down: number; satisfaction: number | null }
interface AgentRow extends Base { id: number; name: string; role: string; assigned: number; replies: number; notes: number; open_now: number }
interface CategoryRow extends Base { key: string; label: string; group_label: string; created: number; open_now: number }
interface Report { date_from: string; date_to: string; by_agent: AgentRow[]; by_category: CategoryRow[]; can_export: boolean }

const iso = (d: Date) => d.toISOString().slice(0, 10);
function preset(kind: string): [string, string] {
  // Calendar dates in the report time zone, not the browser's local date.
  const now = zonedToday();
  const to = iso(now);
  const back = (days: number) => { const d = new Date(now); d.setUTCDate(d.getUTCDate() - days); return iso(d); };
  if (kind === 'today') return [to, to];
  if (kind === 'week') { const d = new Date(now); d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7)); return [iso(d), to]; }
  if (kind === '7') return [back(6), to];
  if (kind === '30') return [back(29), to];
  if (kind === 'month') { const d = new Date(now); d.setUTCDate(1); return [iso(d), to]; }
  if (kind === 'quarter') { const d = new Date(now); d.setUTCMonth(Math.floor(d.getUTCMonth() / 3) * 3, 1); return [iso(d), to]; }
  const year = new Date(now); year.setUTCMonth(0, 1); return [iso(year), to];
}
const PRESETS = [['today', 'Today'], ['week', 'This week'], ['7', 'Last 7 days'], ['30', 'Last 30 days'], ['month', 'This month'], ['quarter', 'This quarter'], ['year', 'This year']];
// The per-period CSV that used to sit on Overview (one row per person for each day, week, month...).
const PERIODS = [
  ['day', 'Daily (last 30 days)'], ['week', 'Weekly (last 12 weeks)'], ['month', 'Monthly (last 12 months)'],
  ['quarter', 'Quarterly (last 8 quarters)'], ['year', 'Yearly (last 3 years)'],
];
const hours = (h: number | null) => (h == null ? '-' : `${h.toFixed(1)} h`);
const sat = (r: Base) => (r.satisfaction == null ? <span className="muted">-</span> : <>{r.satisfaction}% <span className="muted small">({r.thumbs_up}👍 {r.thumbs_down}👎)</span></>);
const roleLabel = (r: string) => (r === 'superadmin' ? 'Super Admin' : r.charAt(0).toUpperCase() + r.slice(1));

export default function Reports() {
  usePageTitle('Reports', 'Voushify Ops');
  const { staff: me } = useSession();
  const [range, setRange] = useState<[string, string]>(preset('30'));
  const [pick, setPick] = useState('30');
  const r = useApi(() => (can(me, 'viewReports')
    ? request<Report>('staff', 'GET', `/staff/reports${query({ date_from: range[0], date_to: range[1] })}`) : Promise.resolve(null)), [range[0], range[1]]);
  const [err, setErr] = useState<string | null>(null);
  const [period, setPeriod] = useState('month');
  const [busy, setBusy] = useState(false);
  if (!can(me, 'viewReports')) {
    return (<><OpsNav /><main className="ops-page"><p className="card">Your role cannot see reports.</p></main></>);
  }
  async function exportCsv(group: 'agent' | 'category') {
    setErr(null);
    try {
      await download('staff', `/staff/reports/export.csv${query({ group, date_from: range[0], date_to: range[1] })}`,
        `voushify-report-by-${group}-${range[0]}-to-${range[1]}.csv`);
    } catch (e) { setErr(errText(e)); }
  }
  async function exportPeriods() {
    setErr(null); setBusy(true);
    try {
      await download('staff', `/staff/performance.csv${query({ period })}`, `voushify-team-performance-${period}.csv`);
    } catch (e) { setErr(errText(e)); } finally { setBusy(false); }
  }
  const d = r.data;
  const max = Math.max(1, ...(d?.by_agent ?? []).map((a) => a.resolved));
  return (
    <>
      <OpsNav />
      <main className="ops-page">
        <div className="overview-head">
          <h2 className="page-title">Reports</h2>
          <div className="report-range">
            <select aria-label="Quick range" value={pick} onChange={(e) => { setPick(e.target.value); if (e.target.value !== 'custom') setRange(preset(e.target.value)); }}>
              {PRESETS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              <option value="custom">Custom dates</option>
            </select>
            <label className="filter"><span>From</span><input type="date" value={range[0]} max={range[1]} onChange={(e) => { setPick('custom'); setRange([e.target.value, range[1]]); }} /></label>
            <label className="filter"><span>To</span><input type="date" value={range[1]} min={range[0]} onChange={(e) => { setPick('custom'); setRange([range[0], e.target.value]); }} /></label>
          </div>
        </div>
        {(r.error || err) && <p className="error" role="alert">{r.error || err}</p>}
        {!d && r.loading && <p className="muted">Loading...</p>}
        {d && (
          <>
            <section className="card">
              <div className="team-perf-head">
                <div><h3>By staff member</h3><p className="muted small">Credited to whoever did it. Assigned: tickets that became theirs. Resolved: times they marked a ticket Resolved. Reopened: of those, how many the customer reopened. Satisfaction: thumbs up or down on tickets they resolved. Open now is today's count.</p></div>
                {d.can_export && (
                  <div className="team-perf-export">
                    <button type="button" className="btn btn-primary btn-sm" onClick={() => void exportCsv('agent')}>Export CSV</button>
                    <select aria-label="Export by period" value={period} onChange={(e) => setPeriod(e.target.value)}>
                      {PERIODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                    </select>
                    <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={() => void exportPeriods()}>{busy ? 'Exporting...' : 'Export by period'}</button>
                  </div>
                )}
              </div>
              <div className="table-wrap">
                <table className="ticket-table perf-table">
                  <thead><tr><th>Staff member</th><th className="num">Assigned</th><th>Resolved</th><th className="num">Reopened</th><th className="num">Avg time to resolve</th><th>Satisfaction</th><th className="num">Replies</th><th className="num">Notes</th><th className="num">Open now</th></tr></thead>
                  <tbody>
                    {d.by_agent.map((a) => (
                      <tr key={a.id}>
                        <td>{a.name}<div className="muted small">{roleLabel(a.role)}</div></td>
                        <td className="num">{a.assigned}</td>
                        <td><span className="perf-bar"><span className="bar-track"><span className="bar-fill" style={{ width: `${(a.resolved / max) * 100}%` }} /></span><strong>{a.resolved}</strong></span></td>
                        <td className="num">{a.reopened}</td>
                        <td className="num">{hours(a.avg_resolve_hours)}</td><td>{sat(a)}</td><td className="num">{a.replies}</td>
                        <td className="num">{a.notes}</td><td className="num">{a.open_now}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
            <section className="card">
              <div className="team-perf-head">
                <div><h3>By category</h3><p className="muted small">Created and resolved in these dates. Open now is today's count.</p></div>
                {d.can_export && <button type="button" className="btn btn-primary btn-sm" onClick={() => void exportCsv('category')}>Export CSV</button>}
              </div>
              <div className="table-wrap">
                <table className="ticket-table perf-table">
                  <thead><tr><th>Category</th><th className="num">Created</th><th className="num">Resolved</th><th className="num">Reopened</th><th className="num">Open now</th><th className="num">Avg time to resolve</th><th>Satisfaction</th></tr></thead>
                  <tbody>
                    {d.by_category.map((c) => (
                      <tr key={c.key}>
                        <td>{c.label}<div className="muted small">{c.group_label}</div></td>
                        <td className="num">{c.created}</td><td className="num">{c.resolved}</td><td className="num">{c.reopened}</td>
                        <td className="num">{c.open_now}</td><td className="num">{hours(c.avg_resolve_hours)}</td><td>{sat(c)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}
      </main>
    </>
  );
}
