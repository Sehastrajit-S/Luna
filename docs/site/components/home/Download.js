import { useEffect, useState } from 'react';
import Link from 'next/link';
import DownloadButton, { DOWNLOADS, INSTALL_COMMANDS, detectPlatform } from '../DownloadButton';
import PlatformIcon from '../PlatformIcon';
import s from '../../styles/home.module.css';

const platforms = [
  { name: 'Windows', icon: 'windows', file: 'Installer (.exe)', href: DOWNLOADS.windows.href },
  { name: 'macOS', icon: 'apple', file: 'Apple silicon and Intel · .dmg', href: DOWNLOADS.mac.href },
  { name: 'Linux', icon: 'linux', file: 'x86_64 · AppImage', href: DOWNLOADS.linux.href },
  { name: 'Android', icon: 'android', file: 'App (.apk)', href: DOWNLOADS.android.href },
  { name: 'iPhone and iPad', icon: 'apple', file: 'Safari · Add to Home Screen', href: '/setup#remote' },
  { name: 'Docker', icon: 'docker', file: 'Server and web UI, any OS', href: '/docker' },
];

export default function Download() {
  const [shell, setShell] = useState('unix');
  const [copied, setCopied] = useState('');
  useEffect(() => { if (detectPlatform() === 'windows') setShell('windows'); }, []);
  const copy = async () => {
    try { await navigator.clipboard.writeText(INSTALL_COMMANDS[shell]); setCopied('Copied'); } catch { setCopied('Select it to copy'); }
    setTimeout(() => setCopied(''), 1800);
  };
  return (
    <section className={s.light} id="download" aria-labelledby="download-h">
      <div className={`${s.inner} ${s.download}`}>
        <div>
          <h2 id="download-h" className={s.h2}>Get Luna for every device.</h2>
          <p className={s.sub}>Free. Install it like any other app, and Luna sets up the rest on first launch.</p>
          <DownloadButton fallbackHref="#all-platforms" />
          <div className={s.terminal}>
            <div>
              <span role="group" aria-label="Terminal">
                <button type="button" aria-pressed={shell === 'unix'} onClick={() => setShell('unix')}>macOS and Linux</button>
                <button type="button" aria-pressed={shell === 'windows'} onClick={() => setShell('windows')}>PowerShell</button>
              </span>
              <button type="button" className={s.copy} onClick={copy} aria-live="polite">{copied || 'Copy'}</button>
            </div>
            <code>{INSTALL_COMMANDS[shell]}</code>
          </div>
          <p className={s.note}>With Docker running, the macOS and Linux command starts the Luna server instead. See <Link href="/docker">Docker</Link>.</p>
        </div>
        <div>
          <div className={s.platforms} id="all-platforms">
            {platforms.map((p) => {
              const inside = <><PlatformIcon name={p.icon} size={24} /><b>{p.name}</b><span>{p.file}</span></>;
              return p.href.startsWith('http') ? <a key={p.href} href={p.href}>{inside}</a> : <Link key={p.href} href={p.href}>{inside}</Link>;
            })}
          </div>
          <p className={s.note}>
            Android: get automatic updates with{' '}
            <a href="https://apps.obtainium.imranr.dev/redirect?r=obtainium://add/https://github.com/Sehastrajit-S/Luna" target="_blank" rel="noopener noreferrer">Obtainium</a>.
            {' '}New to self-hosting? Follow the <Link href="/setup">setup guide</Link>.
          </p>
        </div>
      </div>
    </section>
  );
}
