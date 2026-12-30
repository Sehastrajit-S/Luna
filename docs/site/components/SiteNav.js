import Link from 'next/link';
import { useRouter } from 'next/router';
import GitHubIcon from './GitHubIcon';

// The bar at the top of every page. `children` are extra buttons at its right end.
export default function SiteNav({ docs = false, children }) {
  const { pathname } = useRouter();
  const here = (href) => (pathname === href ? 'page' : undefined);
  return (
    <nav className={`site-nav${docs ? ' site-nav-wide' : ''}`} aria-label="Main navigation">
      <div className="site-nav-inner">
        <Link href="/" className="site-nav-brand" aria-label="Luna home">
          <img src="/images/logo.svg" alt="" width={36} height={36} />
          <span className="site-nav-logo">Luna</span>
        </Link>
        <div className="site-nav-links">
          <a href="https://github.com/Sehastrajit-S/Luna" target="_blank" rel="noopener noreferrer" className="site-nav-link">
            <GitHubIcon /><span>GitHub</span>
          </a>
          <Link href="/demo" className="site-nav-link">Demo</Link>
          <Link href="/workflow" className="site-nav-link" aria-current={here('/workflow')}>Workflow</Link>
          <Link href="/getting-started" className="site-nav-link site-nav-docs" aria-current={docs ? 'true' : undefined}>Docs</Link>
          <Link href="/downloads" className="site-nav-cta" aria-current={here('/downloads')}>Download</Link>
          {children}
        </div>
      </div>
    </nav>
  );
}
