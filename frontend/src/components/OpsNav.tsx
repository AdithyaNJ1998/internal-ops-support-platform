import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { request } from '../apiClient';
import { initials } from '../format';
import { Link, navigate, useLocation } from '../router';
import { can, staffLogout, useSession } from '../session';
import { loadTopicLabels } from '../categories';

export default function OpsNav() {
  const navRef = useRef<HTMLElement | null>(null);
  // The bar is 68px on a wide screen and three rows on a narrow one, so sticky offsets below it
  // read this variable instead of hard-coding 68px.
  useEffect(() => {
    const el = navRef.current;
    if (!el) return;
    const publish = () => document.documentElement.style.setProperty('--opsnav-h', `${el.getBoundingClientRect().height}px`);
    publish();
    const ro = new ResizeObserver(publish);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const { staff: me } = useSession();
  const { path } = useLocation();
  const [q, setQ] = useState('');
  const [devTools, setDevTools] = useState(false);
  const [waiting, setWaiting] = useState(0);
  const approver = can(me, 'approveActions') || can(me, 'approvePlanChange');
  // Approvals tab shows how many requests wait for a decision.
  useEffect(() => {
    if (!approver) { setWaiting(0); return; }
    request<{ actions: number; plans: number }>('staff', 'GET', '/staff/approvals/count')
      .then((r) => setWaiting(r.actions + r.plans)).catch(() => setWaiting(0));
  }, [approver, path]);
  useEffect(() => {
    void loadTopicLabels();
  }, []);
  // Test tools only exist on a dev backend (ENV=dev) and only for Super Admin.
  useEffect(() => {
    if (me?.role !== 'superadmin') { setDevTools(false); return; }
    request<{ enabled: boolean }>('staff', 'GET', '/dev/status').then((r) => setDevTools(r.enabled)).catch(() => setDevTools(false));
  }, [me?.role]);

  const tabs = [
    // Home shows company numbers (users, revenue). Agents don't get it, and Reda (Nov) dropped it for
    // Managers too: it duplicates the Tickets overview they already have.
    ...(can(me, 'viewHome') && me?.role !== 'manager' ? [{ to: '/ops/home', label: 'Home' }] : []),
    { to: '/ops/customers', label: 'Customers' },
    { to: '/ops/tickets', label: 'Tickets' },
    // Reported voushes are tickets now (Nov 3), filtered on the Tickets page; no separate tab.
    ...(approver ? [{ to: '/ops/approvals', label: waiting ? `Approvals (${waiting})` : 'Approvals' }] : []),
    // Staff and roles: Admin and Super Admin by default (Nov 3); give a role "Manage staff and roles" to add it.
    ...(can(me, 'manageRoles') ? [{ to: '/ops/staff', label: 'Staff and roles' }] : []),
    ...(can(me, 'viewReports') ? [{ to: '/ops/reports', label: 'Reports' }] : []),
    ...(can(me, 'manageCategories') ? [{ to: '/ops/categories', label: 'Categories' }] : []),
    ...(devTools ? [{ to: '/ops/test-tools', label: 'Test tools' }] : []),
  ];

  const onCustomers = path.startsWith('/ops/customers');
  // Quick search: a VS-#### reference opens the ticket. On Customers, other text searches customers.
  // Everywhere else it filters the ticket queue, and the queue reads the query whenever it changes.
  function search(e: FormEvent) {
    e.preventDefault();
    const term = q.trim();
    if (!onCustomers && /^(vs-)?\d{3,}$/i.test(term)) {
      navigate(`/ops/tickets/${term.toUpperCase().startsWith('VS-') ? term.toUpperCase() : `VS-${term}`}`);
      return;
    }
    if (onCustomers) {
      navigate(`/ops/customers${term ? `?q=${encodeURIComponent(term)}` : ''}`);
      return;
    }
    navigate(`/ops/tickets${term ? `?tab=all_open&field=customer&q=${encodeURIComponent(term)}` : ''}`);
  }

  return (
    <header className="opsnav" ref={navRef}>
      <Link className="ops-brand" to="/ops/tickets">
        Voushify Ops
      </Link>
      <nav className="opsnav-links" aria-label="Main">
        {tabs.map((t) => (
          <Link key={t.to} to={t.to} className={path.startsWith(t.to) || (t.to === '/ops/tickets' && path === '/ops/overview') ? 'active' : ''} aria-current={path.startsWith(t.to) || (t.to === '/ops/tickets' && path === '/ops/overview') ? 'page' : undefined}>
            {t.label}
          </Link>
        ))}
      </nav>
      <form className="ops-search" onSubmit={search} role="search">
        <input type="search" placeholder={onCustomers ? 'Search customers' : 'Search tickets'} title={onCustomers ? 'Customer name, email or id' : 'Ticket number (like VS-1042) or customer name'} aria-label={onCustomers ? 'Search customers' : 'Search tickets or customers'} value={q} onChange={(e) => setQ(e.target.value)} />
      </form>
      {me && (
        <span className="avatar avatar--nav" title={`${me.name} · ${me.role_label}`}>
          {initials(me.name)}
        </span>
      )}
      <button type="button" className="ops-signout" onClick={staffLogout}>
        Sign out
      </button>
    </header>
  );
}
