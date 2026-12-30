import Link from 'next/link';

export default function SiteFooter() {
  return (
    <footer className="lp-footer">
      <div className="lp-footer-inner">
        <div className="lp-footer-brand">
          <img src="/images/logo.svg" alt="" width={34} height={34} />
          <div className="lp-footer-brand-text">
            <span className="lp-footer-name">Luna</span>
            <span className="lp-footer-tagline">The open-source AI engine you own</span>
          </div>
        </div>
        <nav className="lp-footer-links" aria-label="Footer navigation">
          <a href="https://github.com/Sehastrajit-S/Luna" target="_blank" rel="noopener noreferrer">GitHub</a>
          <Link href="/demo">Demo</Link>
          <Link href="/downloads">Downloads</Link>
          <Link href="/setup">Setup</Link>
          <Link href="/meeting-mode">Meeting mode</Link>
          <Link href="/workflow">Workflow</Link>
          <Link href="/getting-started">Docs</Link>
          <Link href="/architecture">Architecture</Link>
        </nav>
      </div>
    </footer>
  );
}
