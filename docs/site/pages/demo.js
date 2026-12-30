import { useEffect, useRef, useState } from 'react';
import Head from 'next/head';
import Link from 'next/link';
import { SITE_URL } from '../components/DocsLayout';
import styles from '../styles/demo.module.css';

const TITLE = 'Try Luna in your browser: live demo';
const DESCRIPTION = 'Use the real Luna interface with sample data. Add tasks, notes and expenses, ask for the weather or news, and cook along. No install and no account.';

const ASK = 'luna-demo-ask';

export default function Demo() {
  const frame = useRef(null);
  const [src, setSrc] = useState('');

  // The app is a static page of its own. It's loaded after mount so ?view= can choose the first page.
  useEffect(() => {
    let view = new URLSearchParams(window.location.search).get('view');
    try { if (sessionStorage.getItem(ASK)) view = 'apps'; } catch { /* no question waiting */ }      // straight past the voice page
    setSrc(`/demo-app/luna/index.html${view ? `?view=${encodeURIComponent(view)}` : ''}`);
  }, []);

  // A question typed on the home page is asked as soon as the app is ready.
  const askWaiting = () => {
    let question;
    try { question = sessionStorage.getItem(ASK); sessionStorage.removeItem(ASK); } catch { return; }
    if (question) setTimeout(() => frame.current?.contentWindow.lunaAskInNewChat?.(question), 600);
  };

  const reset = () => {
    const app = frame.current?.contentWindow;
    app?.lunaDemoReset?.();
    app?.location.reload();
  };

  return (
    <>
      <Head>
        <title>{TITLE}</title>
        <meta name="description" content={DESCRIPTION} />
        <link rel="canonical" href={`${SITE_URL}/demo`} />
        <meta property="og:type" content="website" />
        <meta property="og:site_name" content="Luna" />
        <meta property="og:title" content={TITLE} />
        <meta property="og:description" content={DESCRIPTION} />
        <meta property="og:url" content={`${SITE_URL}/demo`} />
        <meta property="og:image" content={`${SITE_URL}/images/og.png`} />
        <meta name="twitter:card" content="summary_large_image" />
        <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
        <link rel="icon" href="/images/logo.svg" type="image/svg+xml" />
      </Head>
      <div className={styles.page}>
        <header className={styles.bar}>
          <Link href="/" className={styles.brand}>
            <img src="/images/logo.svg" alt="" width={26} height={26} />
            Luna demo
          </Link>
          <p className={styles.note}>Sample data, no AI model.<span> What you add is kept in this browser.</span></p>
          <button type="button" className={styles.reset} onClick={reset}>Reset</button>
          <Link href="/downloads" className={styles.get}>Get Luna</Link>
        </header>
        {src && (
          <iframe
            ref={frame}
            className={styles.app}
            src={src}
            title="Luna"
            onLoad={askWaiting}
            allow="microphone; camera; clipboard-write; autoplay; fullscreen"
          />
        )}
      </div>
    </>
  );
}
