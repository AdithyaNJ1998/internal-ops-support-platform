import OpsNav from '../components/OpsNav';
import { Link } from '../router';
import { useSession } from '../session';
import { usePageTitle } from '../usePageTitle';

export default function NotFound({ home }: { home: string }) {
  usePageTitle('Page not found');
  const { staff } = useSession();
  const ops = home.startsWith('/ops');
  return (
    <>
      {ops && staff && <OpsNav />}
      <main className="ops-page">
        <section className="card">
          <h1>Page not found</h1>
          <p>That address is not a page in this app.</p>
          <p><Link className="btn btn-primary" to={home}>{ops ? 'Back to tickets' : 'Back to help'}</Link></p>
        </section>
      </main>
    </>
  );
}
