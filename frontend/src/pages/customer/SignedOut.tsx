import { VOUSHIFY_SIGNIN_URL } from '../../config';
import { usePageTitle } from '../../usePageTitle';

export default function SignedOut() {
  usePageTitle('Voushify Support');
  return (
    <main className="login-page">
      <section className="login-card">
        <h1>Voushify Support</h1>
        <p>Sign in to Voushify and choose Help &gt; Contact support to see or raise your tickets.</p>
        <a className="login-submit" href={VOUSHIFY_SIGNIN_URL}>Sign in with Voushify</a>
      </section>
    </main>
  );
}
