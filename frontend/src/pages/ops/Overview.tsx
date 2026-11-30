import { useState } from 'react';
import { request } from '../../apiClient';
import OpsNav from '../../components/OpsNav';
import { age, labelize } from '../../format';
import { Link } from '../../router';
import { can, useSession } from '../../session';
import type { Overview as Data, StaffMember, Category } from '../../types';
import { STATUSES, TOPICS } from '../../types';
import { errText, useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';

const TYPE_COLORS = ['var(--c-progress)', 'var(--c-red)', 'var(--c-green)', 'var(--c-unassigned)', 'var(--c-waiting2)'];
const RANGES = [
  { value: 'today', label: 'Today' }, { value: 'week', label: 'This week' }, { value: 'month', label: 'This month' },
  { value: 'quarter', label: 'This quarter' }, { value: 'year', label: 'This year' },
] as const;
type Range = typeof RANGES[number]['value'];
const pct = (n: number, total: number) => (total > 0 ? Math.round((n / total) * 100) : 0);

// Ticket overview · Manager view. Every figure comes from /api/staff/overview (our tickets tables).
export default function Overview({ embedded = false }: { embedded?: boolean } = {}) {
  usePageTitle(embedded ? 'Tickets' : 'Overview', 'Voushify Ops');
  const { staff: me } = useSession();
  const allowed = can(me, 'managerOverview') || can(me, 'viewHome');
  const canAssign = can(me, 'assign');
  const [range, setRange] = useState<Range>('month');
  const rangeLabel = RANGES.find((r) => r.value === range)!.label;
  const o = useApi(() => (allowed ? request<Data>('staff', 'GET', `/staff/overview?range=${range}`) : Promise.resolve(null)), [allowed, range]);
  const assignees = useApi(() => (canAssign ? request<StaffMember[]>('staff', 'GET', '/staff/assignees') : Promise.resolve([])), [canAssign]);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const d = o.data;
  const categories = useApi(
  () => request<Category[]>('staff', 'GET', '/staff/categories'),
  []
  );

  async function reassign(ref: string, ownerId: number) {
    setBusy(ref);
    setErr(null);
    try {
      await request('staff', 'POST', `/staff/tickets/${encodeURIComponent(ref)}/assign`, { owner_id: ownerId });
      o.reload();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(null);
    }
  }

  const types = d
  ? Object.entries(d.period_by_topic)
      .filter(([, count]) => count > 0)
      .map(([key, count], i) => ({
        key,
        label:
          categories.data?.find(c => c.key === key)?.label
          ?? key,
        count,
        color: TYPE_COLORS[i % TYPE_COLORS.length]!,
      }))
      .sort((a, b) => b.count - a.count)
  : [];
  const reopenRate = d
    ? pct(d.period_metrics.reopened, d.period_metrics.ever_resolved)
    : 0;  
  const reasonText = (a: Data['needs_attention'][number]) => {
    if (a.reason === 'waiting') return `Waiting on customer ${age(a.updated_at)}`;
    if (a.reason === 'unassigned') return `Unassigned ${age(a.created_at)}`;
    return `${STATUSES[a.status] ?? labelize(a.status)} ${age(a.created_at)}`;
  };

  return (
    <>
      {!embedded && <OpsNav />}
      <main className="ops-page">
        <div className="overview-head">
          <h2 className="page-title">Ticket overview · Manager view</h2>
          {allowed && (
            <label className="overview-range">
              <span className="muted small">Period</span>
              <select aria-label="Overview period" value={range} onChange={(e) => setRange(e.target.value as Range)}>
                {RANGES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
              </select>
            </label>
          )}
        </div>
        {!allowed && <p className="card muted">Your role does not have the team overview.</p>}
        {o.error && <p className="error" role="alert">{o.error}</p>}
        {allowed && !d && o.loading && <p className="muted" role="status">Loading overview...</p>}
        {d && (
          <>
            <div className="kpi-grid kpi-grid--6">
            <Kpi
              label="Total tickets"
              value={d.period_total ?? d.total_month}
              sub={`Created ${rangeLabel.toLowerCase()} · ${d.total} all time`}
            />

            <Kpi
              label="Not resolved"
              value={d.period_metrics.unresolved}
              sub={`${d.period_metrics.in_progress} in progress`}
            />

            <Kpi
              label="Resolved"
              value={d.period_metrics.resolved}
              sub={`Created ${rangeLabel.toLowerCase()} · now resolved`}
            />

            <Kpi
              label="Reopened"
              value={d.period_metrics.reopened}
              sub={`${reopenRate}% of ever-resolved tickets`}
            />

            <Kpi
              label="Avg time to resolve"
              value={
                d.period_metrics.avg_resolve_hours == null
                  ? '-'
                  : `${d.period_metrics.avg_resolve_hours.toFixed(1)} h`
              }
              sub={rangeLabel}
            />

            <Kpi
              label="Waiting on customer"
              value={d.period_metrics.waiting}
              sub="Timer paused"
            />
            </div>
            <p className="muted small kpi-note">
              KPI cards and charts reflect tickets created during the selected
              period ({rangeLabel}, New York time), based on their current status.
              Needs Attention shows unresolved tickets requiring attention,
              regardless of the selected period.
              Average resolution time is calculated for currently resolved
              tickets created during the selected period.
            </p>

            <div className="manager-grid">
              <section className="card">
                <h3>Tickets by owner and status</h3>
                <p className="muted small">
                  Tickets created {rangeLabel.toLowerCase()}, grouped by
                  assigned owner and current status.
                </p>
                <StackedOwnerBars
                  rows={d.owner_status ?? []}
                  range={range}
                />
                <h3 className="mt">Unresolved tickets by type</h3>
                <Bars rows={types} />
              </section>
              <section className="card">
                <h3>Needs attention</h3>
                {err && <p className="error" role="alert">{err}</p>}
                {d.needs_attention.length === 0 && <p className="muted">Nothing needs attention right now.</p>}
                <ul className="attention-list">
                  {d.needs_attention.map((a) => {
                    const people = assignees.data ?? [];
                    return (
                      <li key={a.reference} className={`attention attention--${a.reason === 'waiting' ? 'warn' : 'danger'}`}>
                        <div className="attention-top">
                          <Link className="ticket-link" to={`/ops/tickets/${a.reference}`}>{a.reference}</Link>
                          <span>{TOPICS[a.topic]}</span>
                        </div>
                        <div className="attention-bottom">
                          <span className="muted small">{reasonText(a)}</span>
                          {canAssign ? (
                            <div className="assign assign--compact">
                              <select aria-label={`Owner of ${a.reference}`} value={a.owner_id ?? ''} disabled={busy === a.reference}
                                onChange={(e) => e.target.value && void reassign(a.reference, Number(e.target.value))}>
                                {a.owner_id == null && <option value="">Unassigned</option>}
                                {a.owner_id != null && !people.some((s) => s.id === a.owner_id) && (
                                  <option value={a.owner_id} disabled>{a.owner_name ?? 'Current owner'}</option>
                                )}
                                {people.map((s) => <option key={s.id} value={s.id}>{s.name}{s.id === me?.id ? ' (you)' : ''}</option>)}
                              </select>
                            </div>
                          ) : <span className="muted small">{a.owner_name ?? 'Unassigned'}</span>}
                        </div>
                      </li>
                    );
                  })}
                </ul>
                <p className="muted small">Shown: waiting on the customer for two days or more, or open for three days or more.</p>
              </section>
            </div>

            {can(me, 'viewReports') && (
              <section className="card reports-link">
                <div>
                  <h3>Team performance</h3>
                  <p className="muted small">Per-person and per-category numbers, any date range, and CSV exports are on the Reports tab.</p>
                </div>
                <Link className="btn btn-secondary btn-sm" to="/ops/reports">See full reports</Link>
              </section>
            )}
          </>
        )}
      </main>
    </>
  );
}

function Kpi({ label, value, sub, danger = false }: { label: string; value: string | number; sub: string; danger?: boolean }) {
  return (
    <div className="kpi">
      <div className="kpi-label">{label}</div>
      <div className={`kpi-value${danger ? ' overdue' : ''}`}>{value}</div>
      <div className="muted small">{sub}</div>
    </div>
  );
}

function Bars({ rows }: { rows: { key?: string; label: string; count: number; color: string }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.count));
  return (
    <ul className="bars">
      {rows.map((r) => (
        <li key={r.key ?? r.label}>
          <Link className="bar-label bar-link" to={r.key ? `/ops/tickets?category=${encodeURIComponent(r.key)}` : '/ops/tickets'}>{r.label}</Link>
          <Link className="bar-track bar-link" to={r.key ? `/ops/tickets?category=${encodeURIComponent(r.key)}` : '/ops/tickets'} title={`View ${r.count} unresolved ${r.label} tickets`} aria-label={`View ${r.count} unresolved ${r.label} tickets`}>
            <span className="bar-fill" style={{ width: `${(r.count / max) * 100}%`, background: r.color }} />
          </Link>
          <span className="bar-count">{r.count}</span>
        </li>
      ))}
    </ul>
  );
}
const OWNER_STATUS_STYLES: Record<
  string,
  { label: string; color: string }
> = {
  open: {
    label: 'Open',
    color: 'var(--st-open)',
  },
  in_progress: {
    label: 'In progress',
    color: 'var(--st-progress)',
  },
  waiting_on_user: {
    label: 'Waiting on user',
    color: 'var(--st-waiting)',
  },
  request_sent: {
    label: 'Request sent',
    color: 'var(--st-request)',
  },
  accepted: {
    label: 'Accepted',
    color: '#64748b',
  },
  declined: {
    label: 'Declined',
    color: '#b45353',
  },
  completed: {
    label: 'Completed',
    color: '#8074a8',
  },
  resolved: { 
    label: 'Resolved', 
    color: 'var(--st-resolved)' 
  },
};

function StackedOwnerBars({
  rows,
  range,
}: {
  rows: Data['owner_status'];
  range: Range;
}) {
  const grouped = new Map<
    number | null,
    {
      name: string;
      total: number;
      counts: Record<string, number>;
    }
  >();

  for (const row of rows) {
    const owner = grouped.get(row.owner_id) ?? {
      name: row.owner_name,
      total: 0,
      counts: {},
    };

    owner.counts[row.status] =
      (owner.counts[row.status] ?? 0) + row.n;

    owner.total += row.n;
    grouped.set(row.owner_id, owner);
  }

  const owners = [...grouped.entries()].sort(
    (a, b) => b[1].total - a[1].total
  );

  const statuses = [
    ...new Set([
      ...Object.keys(OWNER_STATUS_STYLES),
      ...rows.map((r) => r.status),
    ]),
  ].filter((status) =>
    rows.some((r) => r.status === status && r.n > 0)
  );

  const max = Math.max(
    1,
    ...owners.map(([, owner]) => owner.total)
  );

  const total = owners.reduce(
    (sum, [, owner]) => sum + owner.total,
    0
  );
  const resolvedTotal = rows
  .filter(row => row.status === 'resolved')
  .reduce((sum, row) => sum + row.n, 0);

const unresolvedTotal = total - resolvedTotal;

  return (
    <div className="owner-chart">
      <div className="owner-chart-legend">
        {statuses.map((status) => (
          <span key={status} className="owner-legend-item">
            <span
              className="owner-legend-dot"
              style={{
                background:
                  OWNER_STATUS_STYLES[status]?.color ??
                  '#94a3b8',
              }}
            />
            {OWNER_STATUS_STYLES[status]?.label ?? status}
          </span>
        ))}
      </div>

      {owners.length === 0 && (
        <p className="muted small">
          No tickets created during the selected period.
        </p>
      )}

      <ul className="owner-chart-bars">
        {owners.map(([id, owner]) => (
          <li key={id ?? 'unassigned'}>
            <Link className="owner-chart-name" to={`/ops/tickets?owner=${id ?? 'none'}&range=${range}`}>
              {owner.name}
            </Link>

            <div className="owner-chart-track">
              {statuses.map((status) => {
                const count = owner.counts[status] ?? 0;

                if (!count) return null;

                const style = OWNER_STATUS_STYLES[status];

                return (
                  <Link
                    key={status}
                    to={`/ops/tickets?owner=${id ?? 'none'}&status=${encodeURIComponent(status)}&range=${range}`}
                    className="owner-chart-segment"
                    style={{
                      width: `${(count / max) * 100}%`,
                      background: style?.color ?? '#94a3b8',
                      cursor: 'pointer',
                      textDecoration: 'none',
                      color: '#fff',
                    }}
                    title={`${owner.name}: ${style?.label ?? status} — ${count}. Click to view tickets.`}
                    aria-label={`View ${count} ${style?.label ?? status} tickets for ${owner.name}`}
                  >
                    <span className="sr-only">{style?.label ?? status} </span>{count}
                  </Link>
                );
              })}
            </div>

            <strong className="owner-chart-count">
              {owner.total}
            </strong>
          </li>
        ))}
      </ul>

      <div className="owner-chart-total">
        <span>Unresolved tickets</span>
        <strong>{unresolvedTotal}</strong>
      </div>

      <div className="owner-chart-total">
        <span>Resolved tickets</span>
        <strong>{resolvedTotal}</strong>
      </div>

      <div className="owner-chart-total">
        <strong>Total tickets</strong>
        <strong>{total}</strong>
      </div>
    </div>
  );
}