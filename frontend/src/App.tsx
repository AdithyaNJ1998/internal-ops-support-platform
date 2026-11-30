import { useEffect } from 'react';
import Handoff from './pages/customer/Handoff';
import HelpSupport from './pages/customer/HelpSupport';
import MyTickets from './pages/customer/MyTickets';
import SignedOut from './pages/customer/SignedOut';
import SubmitTicket from './pages/customer/SubmitTicket';
import Home from './pages/ops/Home';
import Reports from './pages/ops/Reports';
import TestTools from './pages/ops/TestTools';
import Categories from './pages/ops/Categories';
import Customers from './pages/ops/Customers';
import Approvals from './pages/ops/Approvals';
import ReportedVoushes from './pages/ops/ReportedVoushes';
import StaffLogin from './pages/ops/StaffLogin';
import StaffManagement from './pages/ops/StaffManagement';
import TicketDetail from './pages/ops/TicketDetail';
import TicketsHome from './pages/ops/TicketsHome';
import NotFound from './pages/NotFound';
import { navigate, useLocation } from './router';
import { hydrate, useSession } from './session';

const OPS_EXACT = new Set([
  '/ops/login', '/ops/home', '/ops/customers', '/ops/overview', '/ops/reported-voushes',
  '/ops/staff', '/ops/categories', '/ops/reports', '/ops/approvals', '/ops/test-tools', '/ops/tickets',
]);

function opsKnown(path: string) {
  if (OPS_EXACT.has(path)) return true;
  if (path.startsWith('/ops/tickets/') && path.length > '/ops/tickets/'.length) return true;
  if (path.startsWith('/ops/customers/') && path.length > '/ops/customers/'.length) return true;
  return false;
}

function supportKnown(path: string) {
  if (path === '/support' || path === '/support/tickets' || path === '/support/tickets/new') return true;
  if (path === '/support/handoff' || path === '/support/signed-out') return true;
  return path.startsWith('/support/tickets/') && path.length > '/support/tickets/'.length;
}

function OpsRoutes({ path }: { path: string }) {
  if (path.startsWith('/ops/tickets/')) return <TicketDetail key={path} reference={decodeURIComponent(path.slice('/ops/tickets/'.length))} />;
  if (path === '/ops/home') return <Home />;
  if (path === '/ops/customers') return <Customers />;
  if (path.startsWith('/ops/customers/')) return <Customers key={path} userId={decodeURIComponent(path.slice('/ops/customers/'.length))} />;
  if (path === '/ops/overview') return <TicketsHome key="overview" initialView="overview" />;
  if (path === '/ops/reported-voushes') return <ReportedVoushes />; // old link; they are tickets now
  if (path === '/ops/staff') return <StaffManagement />;
  if (path === '/ops/categories') return <Categories />;
  if (path === '/ops/reports') return <Reports />;
  // Sensitive actions (refunds, plan changes, suspend) and customer plan upgrade requests.
  if (path === '/ops/approvals') return <Approvals />;
  if (path === '/ops/test-tools') return <TestTools />;
  return <TicketsHome key="tickets" />;
}

function CustomerRoutes({ path }: { path: string }) {
  if (path === '/support/tickets/new') return <SubmitTicket />;
  if (path === '/support/tickets') return <MyTickets />;
  if (path.startsWith('/support/tickets/')) return <MyTickets reference={decodeURIComponent(path.slice('/support/tickets/'.length))} />;
  return <HelpSupport />;
}

export default function App() {
  const { path } = useLocation();
  const s = useSession();

  useEffect(() => {
    void hydrate();
  }, []);
  useEffect(() => {
    if (path === '/' || path === '') navigate('/support');
  }, [path]);
  // Reda (Nov): Managers don't have the Home tab, so a direct link goes to their queue.
  useEffect(() => {
    if (path === '/ops/home' && s.staff?.role === 'manager') navigate('/ops/tickets');
  }, [path, s.staff?.role]);

  if (!s.ready) {
    return (
      <main className="login-page" role="status">
        <p className="muted">Loading...</p>
      </main>
    );
  }
  if (path.startsWith('/ops')) {
    if (!opsKnown(path)) return <NotFound home="/ops/tickets" />;
    if (!s.staff || path === '/ops/login') return <StaffLogin />;
    // Reda (Nov): Managers don't get the Home tab; send a direct link to their queue instead.
    if (path === '/ops/home' && s.staff.role === 'manager') return <TicketsHome key="tickets" />;
    return <OpsRoutes path={path} />;
  }
  if (path.startsWith('/support') && !supportKnown(path)) return <NotFound home="/support" />;
  if (path === '/support/handoff') return <Handoff />;
  if (!s.customer || path === '/support/signed-out') return <SignedOut />;
  return <CustomerRoutes path={path} />;
}
