import Overview from './Overview';
import { useEffect, useRef, useState } from 'react';
import type { FormEvent, KeyboardEvent } from 'react';
import { query, request } from '../../apiClient';
import { onTabListKey } from '../../a11y';
import OpsNav from '../../components/OpsNav';
import { EscalatedPill, ReopenPill, SourcePill, StatusPill } from '../../components/Pills';
import { age, initials } from '../../format';
import { Link, navigate, useLocation } from '../../router';
import { can, useSession } from '../../session';
import type { Category, Status, TicketList } from '../../types';
import { STATUSES } from '../../types';
import { useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';

type Tab = 'all_open' | 'mine' | 'escalated' | 'reported' | 'resolved';
const TABS: Tab[] = ['all_open', 'mine', 'escalated', 'reported', 'resolved'];
// Status tabs; the other statuses (accepted, declined, completed) are in the Status search.
const STATUS_TABS: Status[] = ['open', 'in_progress', 'waiting_on_user', 'request_sent'];
const ACTIVE_STATUSES = (Object.keys(STATUSES) as Status[]).filter((s) => s !== 'resolved');
type Field = 'reference' | 'customer' | 'status' | 'date';

const PAGE = 50;
const RANGE_LABELS: Record<string, string> = {
  today: 'Today', week: 'This week', month: 'This month', quarter: 'This quarter', year: 'This year',
};

function isTab(value: string | null): value is Tab {
  return !!value && (TABS as string[]).includes(value);
}

export default function TicketsHome({ initialView = 'tickets' }: { initialView?: 'tickets' | 'overview' } = {}) {
  usePageTitle('Tickets', 'Voushify Ops');
  const { staff: me } = useSession();
  const { query: qs } = useLocation();
  const qsKey = qs.toString();
  const handles = !!me?.handles_tickets;
  const [tab, setTab] = useState<Tab>('all_open');
  const [selectedStatus, setSelectedStatus] = useState<Status | null>(null);
  const [category, setCategory] = useState('');
  const [catText, setCatText] = useState('');
  const [catOpen, setCatOpen] = useState(false);
  const [catHi, setCatHi] = useState(0);
  const catFocus = useRef(false);
  const cats = useApi(() => request<Category[]>('staff', 'GET', '/staff/categories'), []);
  const [field, setField] = useState<Field>('reference');
  const [text, setText] = useState('');
  const [statusPick, setStatusPick] = useState<Status>('open');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [applied, setApplied] = useState<Record<string, string>>({});
  const [offset, setOffset] = useState(0);
  const [view, setView] = useState<'tickets' | 'overview'>(initialView);

  function categoryLabel(value: string) {
    if (!value) return '';
    if (value.startsWith('group:')) return `All of ${value.slice(6)}`;
    return (cats.data ?? []).find((c) => c.key === value)?.label ?? value;
  }

  // The queue follows the address bar, so the nav search, overview drill-down and tab links all apply.
  useEffect(() => {
    const params = new URLSearchParams(qsKey);
    const urlStatus = params.get('status') as Status | null;
    const tabParam = params.get('tab');
    const owner = params.get('owner');
    const nextTab: Tab = isTab(tabParam)
      ? tabParam
      : urlStatus === 'resolved'
        ? 'resolved'
        : params.get('source') === 'reported_voush'
          ? 'reported'
          : params.get('escalated') === 'true'
            ? 'escalated'
            : owner === 'me'
              ? 'mine'
              : 'all_open';
    setTab(nextTab);
    setSelectedStatus(urlStatus && urlStatus !== 'resolved' && (ACTIVE_STATUSES as Status[]).includes(urlStatus) ? urlStatus : null);
    const nextCategory = params.get('group') ? `group:${params.get('group')}` : (params.get('category') ?? '');
    setCategory(nextCategory);
    if (!catFocus.current) setCatText(nextCategory ? categoryLabel(nextCategory) : '');
    const urlField = params.get('field');
    const nextField: Field = urlField === 'customer' || urlField === 'status' || urlField === 'date' || urlField === 'reference' ? urlField : 'reference';
    setField(nextField);
    const q = params.get('q') ?? '';
    setText(q);
    const next: Record<string, string> = {};
    if (q && (nextField === 'customer' || nextField === 'reference')) next[nextField] = q;
    if (owner) next.owner = owner;
    if (params.get('range')) next.range = params.get('range')!;
    if (params.get('date_from')) next.date_from = params.get('date_from')!;
    if (params.get('date_to')) next.date_to = params.get('date_to')!;
    if (params.get('source') && nextTab !== 'reported') next.source = params.get('source')!;
    if (params.get('escalated') === 'true' && nextTab !== 'escalated') next.escalated = 'true';
    setApplied(next);
    setFrom(params.get('date_from') ?? '');
    setTo(params.get('date_to') ?? '');
    if (urlStatus && (ACTIVE_STATUSES as Status[]).includes(urlStatus)) setStatusPick(urlStatus);
    setOffset(Number(params.get('offset') || 0) || 0);
    // categoryLabel reads the category list; the URL string is the trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qsKey, cats.data]);

  function writeQuery(patch: Record<string, string | null>, resetOffset = true) {
    const next = new URLSearchParams(qsKey);
    for (const [key, value] of Object.entries(patch)) {
      if (value == null || value === '') next.delete(key);
      else next.set(key, value);
    }
    if (resetOffset) next.delete('offset');
    const textParams = next.toString();
    navigate(textParams ? `/ops/tickets?${textParams}` : '/ops/tickets');
  }

  const tabParams: Record<string, string> =
    tab === 'mine' ? { owner: 'me' }
      : tab === 'escalated' ? { escalated: 'true' }
        : tab === 'reported' ? { source: 'reported_voush' }
          : {};
  tabParams.status = tab === 'resolved' ? 'resolved' : selectedStatus || ACTIVE_STATUSES.join(',');
  const catParams: Record<string, string> = category.startsWith('group:') ? { group: category.slice(6) } : category ? { topic: category } : {};
  const params: Record<string, string | number> = {
    ...tabParams,
    ...catParams,
    ...applied,
    status: tab === 'resolved'
      ? 'resolved'
      : applied.status && applied.status !== 'resolved'
        ? applied.status
        : tabParams.status,
    limit: PAGE,
    offset,
  };
  // A specific owner from a drill-down replaces the "assigned to me" owner.
  if (applied.owner && applied.owner !== 'me') params.owner = applied.owner;
  const list = useApi(
    () => request<TicketList>('staff', 'GET', `/staff/tickets${query(params)}`),
    [JSON.stringify(params)],
  );

  function runSearch(e: FormEvent) {
    e.preventDefault();
    const patch: Record<string, string | null> = {
      field, q: null, status: selectedStatus, date_from: null, date_to: null, tab: tab === 'all_open' ? null : tab,
    };
    if (field === 'status') patch.status = statusPick;
    else if (field === 'date') {
      patch.date_from = from || null;
      patch.date_to = to || null;
      patch.status = selectedStatus;
    } else if (text.trim()) {
      patch.q = text.trim();
    }
    writeQuery(patch);
  }

  function clear() {
    setCatText('');
    writeQuery({
      q: null, field: null, status: null, date_from: null, date_to: null, owner: null, range: null,
      category: null, group: null, source: null, escalated: null,
    });
  }

  if (!me || !can(me, 'viewTickets')) {
    return (
      <>
        <OpsNav />
        <main className="ops-page"><p className="card">Your role does not have access to the ticket queue.</p></main>
      </>
    );
  }

  const counts = list.data?.counts;
  const canWorkTickets = handles && can(me, 'reply');
  const tabs: { id: Tab; label: string }[] = [
    { id: 'all_open', label: 'All Tickets' },
    ...(canWorkTickets ? [{ id: 'mine' as Tab, label: 'Assigned to me' }] : []),
    { id: 'escalated', label: 'Escalated' },
    { id: 'reported', label: 'Reported voushes' },
    ...(me.can_view_resolved ? [{ id: 'resolved' as Tab, label: 'Resolved' }] : []),
  ];
  const groups = [...new Set((cats.data ?? []).filter((c) => c.is_active).map((c) => c.group_label))];
  const suggestions = [
    { value: '', label: 'All categories' },
    ...groups.map((g) => ({ value: `group:${g}`, label: `All of ${g}` })),
    ...(cats.data ?? []).filter((c) => c.is_active).map((c) => ({ value: c.key, label: c.label })),
  ].filter((option) => {
    const needle = catText.trim().toLowerCase();
    if (!needle || needle === categoryLabel(category).toLowerCase()) return true;
    return option.label.toLowerCase().includes(needle);
  });

  function resolveCategory(value: string): string | null {
    const v = value.trim().toLowerCase();
    if (!v || v === 'all categories') return '';
    const all = (cats.data ?? []).filter((c) => c.is_active);
    if (v.startsWith('all of ')) {
      const g = all.find((c) => c.group_label.toLowerCase() === v.slice(7));
      return g ? `group:${g.group_label}` : null;
    }
    const byKey = all.find((c) => c.key.toLowerCase() === v);
    if (byKey) return byKey.key;
    const byLabel = all.find((c) => c.label.toLowerCase() === v);
    if (byLabel) return byLabel.key;
    const byGroup = all.find((c) => c.group_label.toLowerCase() === v);
    return byGroup ? `group:${byGroup.group_label}` : null;
  }

  function chooseCategory(value: string, label: string) {
    setCatText(value ? label : '');
    setCatOpen(false);
    writeQuery(value.startsWith('group:')
      ? { group: value.slice(6), category: null }
      : { category: value || null, group: null });
  }

  function onCategoryKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setCatOpen(true);
      setCatHi((n) => Math.min(suggestions.length - 1, (catOpen ? n + 1 : 0)));
      return;
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault();
      setCatOpen(true);
      setCatHi((n) => Math.max(0, n - 1));
      return;
    }
    if (event.key === 'Enter' && catOpen && suggestions[catHi]) {
      event.preventDefault();
      chooseCategory(suggestions[catHi].value, suggestions[catHi].label);
      return;
    }
    if (event.key === 'Escape') setCatOpen(false);
  }

  const searching = Object.keys(applied).length > 0 || !!category;
  const showToggle = can(me, 'managerOverview');
  const currentView = showToggle ? view : 'tickets';
  function pickView(v: 'tickets' | 'overview') {
    setView(v);
    navigate(v === 'overview' ? '/ops/overview' : '/ops/tickets');
  }
  const viewIds = ['tickets', 'overview'] as const;

  const header = (
    <>
      <OpsNav />
      <div className="hello-bar">
        <span className="avatar avatar--lg">{initials(me.name)}</span>
        <h1>Hello {me.name.split(' ')[0]}!</h1>
      </div>
      {showToggle && (
        <div className="ops-page">
          <div className="tabs" role="tablist" aria-label="Tickets view" onKeyDown={(e) => onTabListKey(e, [...viewIds], currentView, (id) => pickView(id))}>
            {viewIds.map((v) => (
              <button key={v} type="button" role="tab" id={`view-tab-${v}`} aria-selected={currentView === v} aria-controls="tickets-view-panel" tabIndex={currentView === v ? 0 : -1} className={currentView === v ? 'active' : ''} onClick={() => pickView(v)}>
                {v === 'tickets' ? 'Tickets' : 'Overview'}
              </button>
            ))}
          </div>
        </div>
      )}
    </>
  );
  if (currentView === 'overview') {
    return (
      <>
        {header}
        <div role="tabpanel" id="tickets-view-panel" aria-labelledby="view-tab-overview">
          <Overview embedded />
        </div>
      </>
    );
  }

  const chips: { label: string }[] = [];
  if (category) chips.push({ label: `Category: ${categoryLabel(category)}` });
  if (applied.customer) chips.push({ label: `Customer: ${applied.customer}` });
  if (applied.reference) chips.push({ label: `Reference: ${applied.reference}` });
  if (applied.owner) chips.push({ label: `Owner: ${applied.owner === 'me' ? 'me' : applied.owner === 'none' ? 'Unassigned' : applied.owner}` });
  if (applied.range) chips.push({ label: `Period: ${RANGE_LABELS[applied.range] ?? applied.range}` });
  if (applied.date_from || applied.date_to) chips.push({ label: `Dates: ${applied.date_from || '…'} to ${applied.date_to || '…'}` });
  if (applied.status) chips.push({ label: `Status: ${STATUSES[applied.status as Status] ?? applied.status}` });
  const partialCategory = catText.trim() && resolveCategory(catText) === null;

  return (
    <>
      {header}
      <main className="ops-page" role="tabpanel" id="tickets-view-panel" aria-labelledby="view-tab-tickets">
        <section className="card queue-card">
          <div className="queue-head">
            <div className="tabs" role="tablist" aria-label="Ticket queue" onKeyDown={(e) => onTabListKey(e, tabs.map((t) => t.id), tab, (id) => writeQuery({ tab: id === 'all_open' ? null : id, status: null }))}>
              {tabs.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  id={`queue-tab-${t.id}`}
                  aria-selected={tab === t.id}
                  aria-controls="queue-panel"
                  tabIndex={tab === t.id ? 0 : -1}
                  className={tab === t.id ? 'active' : ''}
                  onClick={() => writeQuery({ tab: t.id === 'all_open' ? null : t.id, status: null })}
                >
                  {t.label}
                </button>
              ))}
            </div>

            {tab !== 'resolved' && (
              <div className="tabs tabs--status" role="tablist" aria-label="Status" onKeyDown={(e) => onTabListKey(e, STATUS_TABS, selectedStatus ?? STATUS_TABS[0], (id) => writeQuery({ status: id }))}>
                <span className="tabs-label">Status</span>
                {STATUS_TABS.map((s) => (
                  <button
                    key={s}
                    type="button"
                    role="tab"
                    id={`status-tab-${s}`}
                    aria-selected={selectedStatus === s}
                    aria-controls="queue-panel"
                    tabIndex={selectedStatus === s ? 0 : -1}
                    className={selectedStatus === s ? 'active' : ''}
                    onClick={() => writeQuery({ status: s })}
                  >
                    {STATUSES[s]}{counts ? ` (${counts[s] ?? 0})` : ''}
                  </button>
                ))}
              </div>
            )}
          </div>

          <form className="search-row filter-bar" onSubmit={runSearch} role="search" aria-label="Search tickets">
            <label className="filter">
              <span>Category</span>
              <input
                type="text"
                role="combobox"
                aria-expanded={catOpen}
                aria-controls="queue-category-list"
                aria-autocomplete="list"
                aria-activedescendant={catOpen && suggestions[catHi] ? `queue-cat-${catHi}` : undefined}
                value={catText}
                placeholder="All categories"
                aria-label="Filter by category (type to search)"
                onFocus={() => { catFocus.current = true; setCatOpen(true); setCatHi(0); }}
                onBlur={() => { catFocus.current = false; window.setTimeout(() => setCatOpen(false), 150); }}
                onKeyDown={onCategoryKey}
                onChange={(e) => {
                  const v = e.target.value;
                  setCatText(v);
                  setCatOpen(true);
                  setCatHi(0);
                  const next = resolveCategory(v);
                  // Partial text must not keep the previous category.
                  if (next !== null) chooseCategory(next, next ? categoryLabel(next) : '');
                  else if (category) writeQuery({ category: null, group: null });
                }}
              />
              {catOpen && suggestions.length > 0 && (
                <ul id="queue-category-list" role="listbox" className="combo-list">
                  {suggestions.map((option, i) => (
                    <li key={option.value || 'all'} id={`queue-cat-${i}`} role="option" aria-selected={i === catHi}>
                      <button type="button" className={i === catHi ? 'active' : ''} onMouseDown={(e) => { e.preventDefault(); chooseCategory(option.value, option.label); }}>
                        {option.label}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </label>
            <label className="filter">
              <span>Search by</span>
              <select value={field} onChange={(e) => setField(e.target.value as Field)}>
                <option value="reference">Reference</option>
                <option value="customer">Customer (name, email or ID)</option>
                {tab !== 'resolved' && <option value="status">Status</option>}
                <option value="date">Date range</option>
              </select>
            </label>
            {field === 'status' ? (
              <label className="filter">
                <span>Status</span>
                <select value={statusPick} onChange={(e) => setStatusPick(e.target.value as Status)}>
                  {ACTIVE_STATUSES.map((s) => <option key={s} value={s}>{STATUSES[s]}</option>)}
                </select>
              </label>
            ) : field === 'date' ? (
              <>
                <label className="filter"><span>From</span><input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
                <label className="filter"><span>To</span><input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
              </>
            ) : (
              <label className="filter">
                <span>{field === 'reference' ? 'Reference' : 'Customer'}</span>
                <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder={field === 'reference' ? 'VS-1042' : 'maya@example.com'} />
              </label>
            )}
            <button type="submit" className="btn btn-primary btn-sm">Search</button>
            <button type="button" className="btn btn-secondary btn-sm" onClick={clear} disabled={!searching && !catText}>Clear</button>
          </form>
          {(searching || partialCategory) && (
            <p className="search-note">
              {chips.map((chip) => <span key={chip.label} className="filter-chip">{chip.label}</span>)}
              {partialCategory && <span className="filter-chip">No category matches "{catText.trim()}". Showing every category.</span>}
              <span> Applied within the "{tabs.find((t) => t.id === tab)?.label}" tab.</span>
              {category && <> <button type="button" className="link-btn" onClick={() => { setCatText(''); chooseCategory('', ''); }}>Show all categories</button></>}
            </p>
          )}

          <div role="tabpanel" id="queue-panel" aria-labelledby={`queue-tab-${tab}`}>
            {list.error && <p className="error" role="alert">{list.error}</p>}
            {list.data?.reported_sync_error && (
              <p className="error" role="alert">Could not refresh reported voushes from Voushify. {list.data.reported_sync_error}</p>
            )}
            {list.loading ? (
              <p className="muted empty-row">Loading tickets...</p>
            ) : list.data && list.data.items.length === 0 ? (
              <p className="muted empty-row">{list.data.reported_sync_error && tab === 'reported' ? 'Reported voushes could not be loaded.' : 'No tickets here.'}</p>
            ) : list.data && (
              <div className="table-wrap">
                <table className="ticket-table">
                  <thead>
                    <tr>
                      <th>Ticket</th><th>Topic / subject</th><th>Customer</th>{tab !== 'resolved' && <th>Status</th>}<th>Reopened</th><th>Owner</th><th>Age</th>
                    </tr>
                  </thead>
                  <tbody>
                    {list.data.items.map((t) => {
                      const hours = (Date.now() - new Date(t.created_at).getTime()) / 3600_000;
                      return (
                        <tr key={t.id}>
                          <td><Link className="ticket-link" to={`/ops/tickets/${t.reference}`}>{t.reference}</Link></td>
                          <td>{t.topic_label} <SourcePill source={t.source} /><div className="muted small truncate">{t.subject}</div></td>
                          <td>{t.customer_name}<div className="muted small truncate">{t.customer_email}</div></td>
                          {tab !== 'resolved' && <td><StatusPill status={t.status} /></td>}
                          <td>{t.reopen_label ? <ReopenPill label={t.reopen_label.replace('Reopened ', '')} /> : <span className="muted">-</span>} <EscalatedPill show={t.escalated} /></td>
                          <td>{t.owner_name ?? <span className="muted">Unassigned</span>}</td>
                          <td className={!t.owner_id && hours >= 24 && t.status !== 'resolved' ? 'overdue' : ''}>{age(t.created_at)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            {list.data && !list.loading && list.data.total > PAGE && (
              <div className="row-end">
                <span className="muted small">{offset + 1}-{Math.min(offset + PAGE, list.data.total)} of {list.data.total}</span>
                <button type="button" className="btn btn-secondary btn-sm" disabled={offset === 0} onClick={() => { setOffset(offset - PAGE); writeQuery({ offset: String(Math.max(0, offset - PAGE)) }, false); }}>Previous</button>
                <button type="button" className="btn btn-secondary btn-sm" disabled={offset + PAGE >= list.data.total} onClick={() => { setOffset(offset + PAGE); writeQuery({ offset: String(offset + PAGE) }, false); }}>Next</button>
              </div>
            )}
          </div>
          <p className="muted small rules">Tickets are assigned automatically, including the ones made from reported voushes. One without an owner (only when nobody is free) is shown in red after 24 h.</p>
        </section>
      </main>
    </>
  );
}
