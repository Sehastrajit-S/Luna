import { useEffect, useState } from 'react';
import Head from 'next/head';
import Link from 'next/link';
import GiantMoon from '../components/GiantMoon';
import SiteNav from '../components/SiteNav';
import SiteFooter from '../components/SiteFooter';
import PlatformIcon from '../components/PlatformIcon';
import { SITE_URL } from '../components/DocsLayout';
import { DOWNLOADS, INSTALL_COMMANDS, detectPlatform } from '../components/DownloadButton';
import s from '../styles/download.module.css';

const TITLE = 'Download Luna for Windows, Mac, Linux and Android';
const DESCRIPTION = 'Download Luna for Windows, macOS, Linux and Android, or run it with Docker. Free and open source.';

// `first`: the one thing to know before opening it.
const choices = [
  { id: 'windows', name: 'Windows', ...DOWNLOADS.windows, first: 'If Windows asks, choose More info, then Run anyway.' },
  { id: 'mac', name: 'Mac', ...DOWNLOADS.mac, first: 'If macOS blocks it, go to System Settings, Privacy & Security, and choose Open Anyway.' },
  { id: 'linux', name: 'Linux', ...DOWNLOADS.linux, first: 'Make the file executable, then run it.' },
  { id: 'android', name: 'Android', ...DOWNLOADS.android, first: 'Connects to Luna on your computer.' },
  { id: 'ios', name: 'iPhone', ...DOWNLOADS.ios, first: 'Connects to Luna on your computer.' },
  { id: 'docker', name: 'Docker', icon: 'docker', label: 'Run with Docker', href: '/docker', note: 'Server and web app', first: 'One command, on any system.', internal: true },
];

export default function Downloads() {
  const [picked, setPicked] = useState('windows');
  const [pulse, setPulse] = useState(0);
  const [copied, setCopied] = useState('');
  useEffect(() => { setPicked(detectPlatform() || 'windows'); }, []);

  const choice = choices.find((c) => c.id === picked);
  const command = INSTALL_COMMANDS[picked === 'windows' ? 'windows' : 'unix'];
  const Button = choice.internal ? Link : 'a';
  const copy = async () => {
    try { await navigator.clipboard.writeText(command); setCopied('Copied'); } catch { setCopied('Select it to copy'); }
    setTimeout(() => setCopied(''), 1800);
  };

  return (
    <>
      <Head>
        <title>{TITLE}</title>
        <meta name="description" content={DESCRIPTION} />
        <link rel="canonical" href={`${SITE_URL}/downloads`} />
        <meta property="og:title" content={TITLE} />
        <meta property="og:description" content={DESCRIPTION} />
        <meta property="og:url" content={`${SITE_URL}/downloads`} />
        <meta property="og:image" content={`${SITE_URL}/images/og.png`} />
        <meta name="twitter:card" content="summary_large_image" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
      </Head>

      <div className="lp-root">
        <SiteNav />
        <section className={s.hero}>
          <GiantMoon className={s.moon} pulse={pulse} />
          <div className={s.inner}>
            <div className={s.words}>
              <h1>Get Luna.</h1>
              <p className={s.lead}>Free, open source, and yours.</p>

              <div className={s.get} key={picked}>
                <Button href={choice.href} className={s.button}><PlatformIcon name={choice.icon} size={24} />{choice.label}</Button>
                <p>{choice.note}</p>
                <p>{choice.first}</p>
              </div>

              <div className={s.picker} role="group" aria-label="Your device">
                {choices.map((c) => (
                  <button key={c.id} type="button" aria-pressed={c.id === picked} onClick={() => { setPicked(c.id); setPulse((n) => n + 1); }}>
                    <PlatformIcon name={c.icon} size={22} />{c.name}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </section>

        <section className={s.more} aria-labelledby="terminal">
          <h2 id="terminal">Prefer the terminal?</h2>
          <div className={s.command}>
            <code>{command}</code>
            <button type="button" onClick={copy} aria-live="polite">{copied || 'Copy'}</button>
          </div>
          <p>
            <Link href="/install">Install guide</Link>
            <a href="https://github.com/Sehastrajit-S/Luna/releases" target="_blank" rel="noopener noreferrer">All releases</a>
          </p>
        </section>
        <SiteFooter />
      </div>
    </>
  );
}
