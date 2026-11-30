import { useState } from 'react';
import type { FormEvent } from 'react';
import { navigate } from '../../router';
import { staffLogin } from '../../session';
import { usePageTitle } from '../../usePageTitle';
import './StaffLogin.css';

// Sign-in for the Voushify team: email + password, @voushify.com addresses only.
const DOMAIN = '@voushify.com';
type Errors = { email?: string; password?: string };

export default function StaffLogin() {
  usePageTitle('Sign in', 'Voushify Ops');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [show, setShow] = useState(false);
  const [errors, setErrors] = useState<Errors>({});
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Errors = {};
    const em = email.trim().toLowerCase();
    if (!em) errs.email = 'Enter your email.';
    else if (!em.endsWith(DOMAIN) || em.split('@').length !== 2) errs.email = `Use your ${DOMAIN} work email.`;
    if (!password) errs.password = 'Enter your password.';
    setErrors(errs);
    setMessage('');
    if (Object.keys(errs).length) return;
    setBusy(true);
    try {
      await staffLogin(em, password);
      if (window.location.pathname === '/ops/login' || window.location.pathname === '/ops') navigate('/ops/tickets');
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Could not sign in.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-page">
      <section className="login-card">
        <div className="login-brand">
          <span className="login-mark" aria-hidden="true">V</span>
          <span className="login-brand-name">Voushify Ops</span>
        </div>
        <h1>Sign in</h1>
        <p className="login-sub">For the Voushify team only. Use your {DOMAIN} email.</p>
        <form className="login-form" onSubmit={submit} noValidate>
          <div className={`login-field${errors.email ? ' login-field--error' : ''}`}>
            <label htmlFor="login-email">Email</label>
            <input id="login-email" type="email" autoComplete="username" placeholder={`name${DOMAIN}`} value={email}
              onChange={(e) => setEmail(e.target.value)} aria-invalid={!!errors.email} aria-describedby={errors.email ? 'login-email-error' : undefined} />
            {errors.email && <p id="login-email-error" className="login-error">{errors.email}</p>}
          </div>
          <div className={`login-field${errors.password ? ' login-field--error' : ''}`}>
            <label htmlFor="login-password">Password</label>
            <div className="login-password">
              <input id="login-password" type={show ? 'text' : 'password'} autoComplete="current-password" value={password}
                onChange={(e) => setPassword(e.target.value)} aria-invalid={!!errors.password} />
              <button type="button" className="login-show" onClick={() => setShow((v) => !v)}>
                {show ? 'Hide' : 'Show'}
              </button>
            </div>
            {errors.password && <p className="login-error">{errors.password}</p>}
          </div>
          <button type="submit" className="login-submit" disabled={busy}>
            {busy ? 'Signing in...' : 'Sign in'}
          </button>
        </form>
        {message && <p className="login-message" role="alert">{message}</p>}
        <p className="login-help">Forgot your password? Ask an admin to reset it.</p>
      </section>
    </main>
  );
}
