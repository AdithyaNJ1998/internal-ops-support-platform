import { useEffect, useRef, useState } from 'react';
import { download, request } from '../../apiClient';
import OpsNav from '../../components/OpsNav';
import { planLabel } from '../../plans';
import { Link } from '../../router';
import { can, useSession } from '../../session';
import type { BusinessReport, Overview } from '../../types';
import { errText, useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';

// Home (Nov 3 meeting). Admin and Super Admin (permission viewBusinessReport) see the company report:
// paying users, free vs paid plans, active users, monthly run rate, visits and the vouch lifecycle, live
// from the Voushify API, with a period filter (daily, WTD, MTD, weekly, monthly) and a CSV export
// (summary or detailed). "Custom dates" lets you pick any start and end date (up to 366 days) and view or
// export exactly those days. Managers see the support ticket card only.
const PERIODS = [
  { key: 'today', label: 'Daily (today)' },
  { key: 'wtd', label: 'Week to date' },
  { key: 'mtd', label: 'Month to date' },
  { key: 'last7', label: 'Weekly (last 7 days)' },
  { key: 'last30', label: 'Monthly (last 30 days)' },
  { key: 'custom', label: 'Custom dates' },
];
const PERIOD_KEY = 'voushify-home-period';

// YYYY-MM-DD in the browser's time zone (the date inputs use the same format).
function isoDay(daysAgo = 0) {
  const d = new Date();
  d.setDate(d.getDate() - daysAgo);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function savedPeriod() {
  try {
    const p = localStorage.getItem(PERIOD_KEY);
    return p && PERIODS.some((x) => x.key === p) ? p : 'mtd';
  } catch {
    return 'mtd';
  }
}

const money = (n: number) => `$${Math.round(n).toLocaleString()}`;
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export default function Home() {
  usePageTitle('Home', 'Voushify Ops');
  const { staff: me } = useSession();
  const allowed = can(me, 'viewHome');
  const business = can(me, 'viewBusinessReport');
  const o = useApi(() => (allowed ? request<Overview>('staff', 'GET', '/staff/overview') : Promise.resolve(null)), [allowed]);

  if (!allowed) {
    return (
      <>
        <OpsNav />
        <main className="ops-page">
          <section className="card empty-detail">
            <h1 className="page-title">Home</h1>
            <p className="muted">Your role doesn't have access to the Home dashboard.</p>
            <Link className="btn btn-primary" to="/ops/tickets">Go to tickets</Link>
          </section>
        </main>
      </>
    );
  }
  const d = o.data;
  const tickets = (
    <section className="card">
      <h3 className="card-title">Support tickets</h3>
      {o.error && <p className="error" role="alert">{o.error}</p>}
      {!d && o.loading && <p className="muted" role="status">Loading...</p>}
      {d && (
        <Bars rows={[
          { label: 'Open tickets', count: d.open, color: 'var(--c-progress)' },
          { label: 'Waiting on customer', count: d.waiting, color: 'var(--c-waiting2)' },
          { label: 'Waiting for approval', count: d.by_status.request_sent ?? 0, color: 'var(--c-orange)' },
        ]} />
      )}
      <Link className="btn btn-secondary btn-sm" to="/ops/tickets">Go to tickets</Link>
    </section>
  );
  return (
    <>
      <OpsNav />
      <main className="ops-page">
        {business ? <CompanyReport tickets={tickets} /> : (
          <>
            <div className="page-head"><h1 className="page-title">Home</h1></div>
            <p className="muted small">Company figures (users and revenue) are for Admin and Super Admin.</p>
            <div className="manager-grid">{tickets}</div>
          </>
        )}
      </main>
    </>
  );
}

function CompanyReport({ tickets }: { tickets: React.ReactNode }) {
  const [period, setPeriod] = useState(savedPeriod);
  const [from, setFrom] = useState(() => isoDay(6));
  const [to, setTo] = useState(() => isoDay(0));
  const custom = period === 'custom';
  const qs = `period=${period}${custom ? `&date_from=${from}&date_to=${to}` : ''}`;
  const badDates = custom && (!from || !to || from > to);
  const r = useApi(() => (badDates ? Promise.resolve(null) : request<BusinessReport>('staff', 'GET', `/staff/business/summary?${qs}`)), [qs, badDates]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    try { localStorage.setItem(PERIOD_KEY, period); } catch { /* ignore */ }
  }, [period]);
  async function exportCsv(kind: 'summary' | 'detailed') {
    setError(null);
    try {
      const name = custom ? `voushify-company-${kind}-${from}-to-${to}.csv` : `voushify-company-${kind}-${period}.csv`;
      await download('staff', `/staff/business/export.csv?${qs}&kind=${kind}`, name);
    } catch (e) {
      setError(errText(e));
    }
  }
  const d = r.data;
  const k = (key: string) => d?.kpis.find((x) => x.key === key);
  const totalPlans = d ? Object.values(d.by_plan).reduce((a, b) => a + b, 0) : 0;
  return (
    <>
      <div className="page-head home-head">
        <h1 className="page-title">Command center</h1>
        {d?.source === 'mock' && <span className="pill pill--sample" title="Made-up figures from the mock Voushify API until the real one exists">Mock Voushify data</span>}
        <div className="home-controls">
          <label className="filter">
            <span>Period</span>
            <select value={period} onChange={(e) => setPeriod(e.target.value)} aria-label="Period">
              {PERIODS.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
            </select>
          </label>
          {custom && (
            <>
              <label className="filter">
                <span>From</span>
                <input type="date" value={from} max={to || isoDay(0)} onChange={(e) => setFrom(e.target.value)} aria-label="Start date" />
              </label>
              <label className="filter">
                <span>To</span>
                <input type="date" value={to} min={from} max={isoDay(0)} onChange={(e) => setTo(e.target.value)} aria-label="End date" />
              </label>
            </>
          )}
          <ExportMenu disabled={badDates} onPick={(kind) => void exportCsv(kind)} />
        </div>
      </div>
      {d && <p className="muted small">{d.date_from === d.date_to ? d.date_from : `${d.date_from} to ${d.date_to}`}, compared with {d.previous.date_from} to {d.previous.date_to}.</p>}
      {badDates && <p className="error" role="alert">Pick a start date on or before the end date.</p>}
      {(r.error || error) && <p className="error" role="alert">{r.error || error}</p>}
      {!d && r.loading && <p className="muted" role="status">Loading company figures...</p>}
      {d && (
        <>
          <div className="kpi-grid">
            <Kpi k={k('paying_users')} sub={`${d.paid_share_pct}% of all users`} />
            <Kpi k={k('monthly_run_rate')} format={money} sub={`${money(k('annual_run_rate')?.value ?? 0)} a year`} />
            <Kpi k={k('active_users')} sub={`${Math.round(k('avg_daily_active_users')?.value ?? 0).toLocaleString()} a day on average`} />
            <Kpi k={k('total_users')} sub={`${(k('free_users')?.value ?? 0).toLocaleString()} free`} />
            <Kpi k={k('new_signups')} sub={`${k('new_paying')?.value ?? 0} new paying, ${k('cancelled')?.value ?? 0} back to free`} />
            <Kpi k={k('visits')} sub={`${k('avg_minutes_per_visit')?.value ?? 0} min per visit`} />
          </div>

          <section className="card">
            <h3 className="card-title">Daily active users</h3>
            <DailyChart days={d.daily.map((x) => ({ date: x.date, value: x.active_users }))} />
            <p className="muted small">A drop that lasts a day or two shows here even when the 30-day number looks fine.</p>
          </section>

          <div className="manager-grid">
            <section className="card">
              <h3 className="card-title">Customers by plan (end of period)</h3>
              <Bars rows={Object.entries(d.by_plan)
                .filter(([plan, n]) => plan.toLowerCase() !== 'free' && planLabel(plan) !== '-' && n > 0)
                .map(([plan, n]) => ({
                  label: `${planLabel(plan)}${d.plan_prices[plan] ? ` ($${d.plan_prices[plan]}/mo)` : ''}`, count: n,
                  color: plan.toLowerCase() === 'student' ? 'var(--c-unassigned)' : 'var(--c-green)',
                }))} />
              <p className="muted small">{totalPlans.toLocaleString()} users in all.</p>
            </section>
            <section className="card">
              <h3 className="card-title">Type of visits</h3>
              <Bars rows={Object.entries(d.visits_by_type).map(([t, n]) => ({ label: cap(t), count: n, color: 'var(--c-progress)' }))} />
            </section>
            <section className="card">
              <h3 className="card-title">Vouch requests</h3>
              <Bars rows={[
                { label: 'Request sent', count: d.vouch_requests.sent ?? 0, color: 'var(--c-progress)' },
                { label: 'Accepted', count: d.vouch_requests.accepted ?? 0, color: 'var(--c-unassigned)' },
                { label: 'Completed', count: d.vouch_requests.completed ?? 0, color: 'var(--c-green)' },
                { label: 'Declined', count: d.vouch_requests.declined ?? 0, color: 'var(--c-red)' },
                { label: 'Unanswered', count: d.vouch_requests.unanswered ?? 0, color: 'var(--c-waiting2)' },
                { label: 'Expired', count: d.vouch_requests.expired ?? 0, color: 'var(--c-orange)' },
              ]} />
            </section>
            {tickets}
          </div>
        </>
      )}
    </>
  );
}

// "Export CSV" dropdown: summary (one row per figure) or detailed (one row per day).
function ExportMenu({ onPick, disabled }: { onPick: (kind: 'summary' | 'detailed') => void; disabled?: boolean }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [open]);
  return (
    <div className="menu" ref={ref}>
      <button type="button" className="btn btn-secondary btn-sm" aria-haspopup="menu" aria-expanded={open} disabled={disabled} onClick={() => setOpen(!open)}>Export CSV ▾</button>
      {open && (
        <ul className="menu-list" role="menu">
          <li><button type="button" role="menuitem" onClick={() => { setOpen(false); onPick('summary'); }}>Summary<span className="muted small">One row per figure, with the previous period</span></button></li>
          <li><button type="button" role="menuitem" onClick={() => { setOpen(false); onPick('detailed'); }}>Detailed<span className="muted small">One row per day</span></button></li>
        </ul>
      )}
    </div>
  );
}

function Kpi({ k, sub, format }: { k?: { label: string; value: number; change_pct: number | null }; sub: string; format?: (n: number) => string }) {
  if (!k) return null;
  const ch = k.change_pct;
  return (
    <div className="kpi">
      <div className="kpi-label">{k.label.replace(' (USD)', '')}</div>
      <div className="kpi-value">{format ? format(k.value) : k.value.toLocaleString()}</div>
      <div className="muted small">
        {ch !== null && <span className={`kpi-change ${ch < 0 ? 'kpi-change--down' : 'kpi-change--up'}`}>{ch > 0 ? '+' : ''}{ch}%</span>} {sub}
      </div>
    </div>
  );
}

function DailyChart({ days }: { days: { date: string; value: number }[] }) {
  if (days.length === 0) return <p className="muted small">No days in this period.</p>;
  const max = Math.max(1, ...days.map((d) => d.value));
  const w = 100 / days.length;
  return (
    <div className="daily-chart" role="img" aria-label={`Daily active users: ${days.map((d) => `${d.date} ${d.value}`).join(', ')}`}>
      <svg viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true">
        {days.map((d, i) => {
          const h = (d.value / max) * 38;
          return <rect key={d.date} x={i * w + w * 0.12} y={40 - h} width={w * 0.76} height={h} rx={0.6} fill="var(--c-progress)"><title>{`${d.date}: ${d.value.toLocaleString()}`}</title></rect>;
        })}
      </svg>
      <div className="daily-chart-axis muted small"><span>{days[0].date}</span><span>max {max.toLocaleString()}</span><span>{days[days.length - 1].date}</span></div>
    </div>
  );
}

function Bars({ rows }: { rows: { label: string; count: number; color: string }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.count));
  return (
    <ul className="bars">
      {rows.map((r) => (
        <li key={r.label} style={{ gridTemplateColumns: '150px 1fr 64px' }}>
          <span className="bar-label">{r.label}</span>
          <span className="bar-track">
            <span className="bar-fill" style={{ width: `${(r.count / max) * 100}%`, background: r.color }} />
          </span>
          <span className="bar-count">{r.count.toLocaleString()}</span>
        </li>
      ))}
    </ul>
  );
}
