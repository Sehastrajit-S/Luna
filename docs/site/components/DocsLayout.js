import Head from 'next/head';
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { useRouter } from 'next/router';
import SiteNav from './SiteNav';
import SiteFooter from './SiteFooter';

export const SITE_URL = 'https://www.luna-ai-engine.com';

const SunIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" />
  </svg>
);

const MoonIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M20.99 12.74A8.99 8.99 0 1111.26 3.01a7 7 0 009.73 9.73z" />
  </svg>
);

const navGroups = [
  {
    label: 'Overview',
    items: [
      { href: '/getting-started', label: 'Getting Started' },
      { href: '/install',         label: 'Install guide' },
      { href: '/architecture',    label: 'Architecture' },
      { href: '/workflow',        label: 'Workflow' },
    ],
  },
  {
    label: 'Setup',
    items: [
      { href: '/setup',     label: 'Local & Remote' },
      { href: '/remote',    label: 'Remote access (Tailscale)' },
      { href: '/docker',    label: 'Docker' },
      { href: '/releasing', label: 'Releasing' },
    ],
  },
  {
    label: 'Features',
    items: [
      { href: '/voice',        label: 'Voice' },
      { href: '/meeting-mode', label: 'Meeting mode' },
      { href: '/news',         label: 'News' },
      { href: '/store-prices', label: 'Store prices' },
      { href: '/library',      label: 'Library' },
      { href: '/memory',       label: 'Memory' },
      { href: '/agent',        label: 'Agent & Skills' },
      { href: '/integrations', label: 'Integrations' },
      { href: '/health',       label: 'Health Platforms' },
    ],
  },
  {
    label: 'Build with Luna',
    items: [
      { href: '/sdk-overview',              label: 'SDK Overview' },
      { href: '/services/llm',              label: 'LLM Service' },
      { href: '/services/memory-manager',   label: 'Memory Manager' },
      { href: '/services/personality',      label: 'Personality Engine' },
      { href: '/services/scheduler',        label: 'Scheduler' },
      { href: '/services/state-engine',     label: 'State Engine' },
      { href: '/services/command-parser',   label: 'Command Parser' },
      { href: '/services/tool-runner',      label: 'Tool Runner' },
      { href: '/services/memory-graph',     label: 'Memory Graph' },
      { href: '/mcp',                       label: 'MCP Servers' },
    ],
  },
  {
    label: 'Skills',
    items: [
      { href: '/skills',          label: 'Using Skills' },
      { href: '/skills-authoring',label: 'Building Skills' },
    ],
  },
  {
    label: 'UI Components',
    items: [
      { href: '/ui/chat',     label: 'Chat' },
      { href: '/ui/voice',    label: 'Voice Orb' },
      { href: '/ui/settings', label: 'Settings' },
      { href: '/ui/sidebar',  label: 'Sidebar & Layout' },
    ],
  },
  {
    label: 'Platform',
    items: [
      { href: '/cli',               label: 'CLI' },
      { href: '/environment',       label: 'Environment' },
      { href: '/database',          label: 'Database Setup' },
      { href: '/variants',          label: 'Personal vs Business' },
      { href: '/project-structure', label: 'Project Structure' },
      { href: '/api-reference',     label: 'API Reference' },
    ],
  },
  {
    label: 'Performance',
    items: [
      { href: '/benchmarks', label: 'Benchmarks' },
    ],
  },
  {
    label: 'Community',
    items: [
      { href: '/contributing',    label: 'Contributing' },
      { href: '/troubleshooting', label: 'Troubleshooting' },
    ],
  },
];

export default function DocsLayout({ title, description, toc, children }) {
  const router = useRouter();
  const [theme, setTheme] = useState('light');
  const [menu, setMenu] = useState(false);       // the page list, on a phone
  const [reading, setReading] = useState('');

  useEffect(() => { setMenu(false); }, [router.asPath]);

  // Marks where you are in "On this page".
  useEffect(() => {
    const marks = (toc || []).map((item) => document.getElementById(item.id)).filter(Boolean);
    const look = () => {
      const passed = marks.filter((mark) => mark.getBoundingClientRect().top < 160);
      setReading((passed[passed.length - 1] || marks[0])?.id || '');
    };
    look();
    window.addEventListener('scroll', look, { passive: true });
    return () => window.removeEventListener('scroll', look);
  }, [toc]);

  useEffect(() => {
    const saved = window.localStorage.getItem('luna-docs-theme');
    const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
    const initialTheme = saved || (prefersDark ? 'dark' : 'light');
    setTheme(initialTheme);
    document.documentElement.dataset.theme = initialTheme;
  }, []);

  const toggleTheme = () => {
    const nextTheme = theme === 'dark' ? 'light' : 'dark';
    setTheme(nextTheme);
    document.documentElement.dataset.theme = nextTheme;
    window.localStorage.setItem('luna-docs-theme', nextTheme);
  };

  const isActive = (href) =>
    router.pathname === href || router.asPath === href || router.asPath.startsWith(`${href}/`);

  return (
    <>
      <Head>
        <title>{`${title} · Luna Docs`}</title>
        <meta name="description" content={description} />
        <link rel="canonical" href={`${SITE_URL}${router.asPath.split(/[?#]/)[0]}`} />
        <meta property="og:type" content="article" />
        <meta property="og:site_name" content="Luna" />
        <meta property="og:title" content={`${title} · Luna Docs`} />
        <meta property="og:description" content={description} />
        <meta property="og:url" content={`${SITE_URL}${router.asPath.split(/[?#]/)[0]}`} />
        <meta property="og:image" content={`${SITE_URL}/images/og.png`} />
        <meta name="twitter:card" content="summary_large_image" />
        <meta name="twitter:title" content={`${title} · Luna Docs`} />
        <meta name="twitter:description" content={description} />
        <meta name="twitter:image" content={`${SITE_URL}/images/og.png`} />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
      </Head>

      <div className="docs-wrap">

        <SiteNav docs>
          <button type="button" className="theme-toggle" onClick={toggleTheme} aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`} title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}>
            {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
          </button>
          <button type="button" className="docs-menu" onClick={() => setMenu(!menu)} aria-expanded={menu} aria-controls="docs-pages" aria-label="All pages">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d={menu ? 'M5 5l14 14M19 5L5 19' : 'M4 7h16M4 12h16M4 17h16'} /></svg>
          </button>
        </SiteNav>

        <div className="docs-body">

          {/* Sidebar */}
          <aside className="docs-sidebar" id="docs-pages" data-open={menu}>
            <nav aria-label="Documentation">
              {navGroups.map((group) => (
                <div key={group.label} className="docs-nav-group">
                  <p className="docs-nav-group-label">{group.label}</p>
                  {group.items.map((item) => (
                    <Link
                      key={item.href}
                      href={item.href}
                      className={`docs-nav-link${isActive(item.href) ? ' active' : ''}`}
                    >
                      {item.label}
                    </Link>
                  ))}
                </div>
              ))}
            </nav>
          </aside>

          {/* Main */}
          <main className="docs-main">
            <div className="docs-main-layout">
              <div className="docs-main-content">
                <div className="docs-page-header">
                  <h1 className="docs-page-title">{title}</h1>
                  {description && <p className="docs-page-desc">{description}</p>}
                </div>
                <div className="docs-content">
                  {children}
                </div>
              </div>

              {toc && toc.length > 0 && (
                <aside className="docs-toc-panel">
                  <p className="docs-toc-label">On this page</p>
                  {toc.map((item) => (
                    <a key={item.id} href={`#${item.id}`} className="docs-toc-link" aria-current={reading === item.id ? 'true' : undefined}>
                      {item.label}
                    </a>
                  ))}
                </aside>
              )}
            </div>
          </main>

        </div>
        <SiteFooter />
      </div>
    </>
  );
}
