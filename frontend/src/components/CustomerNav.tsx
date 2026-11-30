import { useState } from 'react';
import { Link, useLocation } from '../router';
import { customerLogout, useSession } from '../session';

export default function CustomerNav() {
  const { customer } = useSession();
  const { path } = useLocation();
  const [open, setOpen] = useState(false);
  return (
    <header className="topnav">
      <Link className="brand" to="/support">
        <span className="brand-mark">V</span>
        <span className="brand-name">Voushify</span>
      </Link>
      <button type="button" className="menu-toggle" aria-expanded={open} aria-controls="topnav-links" onClick={() => setOpen((v) => !v)}>
        {open ? 'Close' : 'Menu'}
      </button>
      <nav id="topnav-links" className={`topnav-links${open ? ' open' : ''}`} aria-label="Main">
        <Link to="/support" className={path === '/support' ? 'current' : ''} onClick={() => setOpen(false)}>
          Help
        </Link>
        <Link to="/support/tickets" className={path.startsWith('/support/tickets') ? 'current' : ''} onClick={() => setOpen(false)}>
          My tickets
        </Link>
      </nav>
      <div className="topnav-user">
        {customer?.name || customer?.email}{' '}
        <button type="button" className="navlink" onClick={customerLogout}>
          Sign out
        </button>
      </div>
    </header>
  );
}
