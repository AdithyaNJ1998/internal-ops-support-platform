import { useEffect, useRef, useState } from 'react';
import { VOUSHIFY_SIGNIN_URL } from '../../config';
import { navigate, useLocation } from '../../router';
import { customerHandoff } from '../../session';
import { usePageTitle } from '../../usePageTitle';

// Voushify sends a signed-in customer here with ?token=... (short-lived, single use).
export default function Handoff() {
  usePageTitle('Signing you in');
  const { query } = useLocation();
  const [error, setError] = useState<string | null>(null);
  const done = useRef(false);
  useEffect(() => {
    if (done.current) return;
    done.current = true;
    const token = query.get('token');
    const next = query.get('next');
    window.history.replaceState(null, '', '/support/handoff'); // keep the token out of history
    if (!token) {
      setError('This link has no sign-in token.');
      return;
    }
    customerHandoff(token)
      .then(() => navigate(next && next.startsWith('/support/') ? next : '/support/tickets'))
      .catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not sign you in.'));
  }, [query]);
  return (
    <main className="login-page">
      <section className="login-card" role={error ? 'alert' : 'status'}>
        {error ? (
          <>
            <h1>Sign-in link not valid</h1>
            <p>{error}</p>
            <a className="login-submit" href={VOUSHIFY_SIGNIN_URL}>Open Support from Voushify</a>
          </>
        ) : (
          <p className="muted">Signing you in...</p>
        )}
      </section>
    </main>
  );
}
