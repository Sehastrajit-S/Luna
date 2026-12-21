import Head from 'next/head';
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { useRouter } from 'next/router';
import PlatformIcon from '../components/PlatformIcon';
import { detectPlatform, INSTALL_COMMANDS } from '../components/DownloadButton';

const RELEASES = 'https://github.com/Sehastrajit-S/Luna/releases/latest';
const PLATFORMS = [
  { id: 'windows', label: 'Windows', icon: 'windows', detail: 'Windows 10 / 11 · 64-bit' },
  { id: 'mac', label: 'macOS', icon: 'apple', detail: 'Apple silicon and Intel' },
  { id: 'linux', label: 'Linux', icon: 'linux', detail: 'AppImage · x64 and ARM64' },
  { id: 'android', label: 'Android', icon: 'android', detail: 'Phones and tablets · APK' },
  { id: 'ios', label: 'iPhone / iPad', icon: 'apple', detail: 'Use Luna in Safari' },
];

function findAsset(assets, platform, arch) {
  const patterns = {
    windows: /^Luna-Setup(?:-[\d.]+)?\.exe$/i,
    mac: new RegExp(`^Luna-(?:[\\d.]+-)?macos-${arch}\\.dmg$`, 'i'),
    linux: new RegExp(`^Luna-(?:[\\d.]+-)?linux-${arch === 'x64' ? '(x64|x86_64)' : 'arm64'}\\.AppImage$`, 'i'),
    android: /^Luna-(?:[\d.]+-)?android\.apk$/i,
  };
  return assets.find(asset => patterns[platform]?.test(asset.name)
    && asset.browser_download_url?.startsWith('https://github.com/Sehastrajit-S/Luna/releases/download/'));
}

export default function Downloads() {
  const router = useRouter();
  const [platform, setPlatform] = useState('windows');
  const [arch, setArch] = useState('arm64');
  const [method, setMethod] = useState('installer');
  const [release, setRelease] = useState(null);
  const [loading, setLoading] = useState(true);
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (!router.isReady) return;
    const requested = router.query.platform;
    const detected = PLATFORMS.some(item => item.id === requested) ? requested : detectPlatform();
    if (detected) { setPlatform(detected); setArch(detected === 'mac' ? 'arm64' : 'x64'); }
  }, [router.isReady, router.query.platform]);

  useEffect(() => {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10000);
    setLoading(true);
    fetch('https://api.github.com/repos/Sehastrajit-S/Luna/releases/latest', { signal: controller.signal })
      .then(response => { if (!response.ok) throw new Error('Release unavailable'); return response.json(); })
      .then(data => { if (!Array.isArray(data.assets)) throw new Error('No release assets'); setRelease(data); })
      .catch(() => setRelease(null))
      .finally(() => { clearTimeout(timeout); setLoading(false); });
    return () => { clearTimeout(timeout); controller.abort(); };
  }, [retry]);

  const selected = PLATFORMS.find(item => item.id === platform);
  const desktop = ['windows', 'mac', 'linux'].includes(platform);
  const asset = findAsset(release?.assets || [], platform, arch);
  const command = platform === 'windows' ? INSTALL_COMMANDS.windows : INSTALL_COMMANDS.unix;

  function choosePlatform(id) {
    setPlatform(id);
    setArch(id === 'mac' ? 'arm64' : 'x64');
    setCopied(false);
    setCopyError(false);
  }

  async function copy() {
    try { await navigator.clipboard.writeText(command); setCopied(true); setCopyError(false); }
    catch { setCopyError(true); }
  }

  return (
    <div className="dl-page">
      <Head>
        <title>Download Luna — your AI, your device</title>
        <meta name="description" content="Choose your platform, then download Luna or install with one terminal command. Setup runs automatically." />
        <link rel="canonical" href="https://www.luna-ai-engine.com/downloads" />
      </Head>
      <nav className="site-nav" aria-label="Main navigation">
        <div className="site-nav-inner">
          <Link href="/" className="site-nav-brand" aria-label="Luna home"><img src="/images/icon-512.png" alt="" width={26} height={26} /><span className="site-nav-logo">Luna</span></Link>
          <div className="site-nav-links">
            <a href="https://github.com/Sehastrajit-S/Luna" className="site-nav-link">GitHub</a>
            <Link href="/getting-started" className="site-nav-link">Docs</Link>
            <Link href="/downloads" className="site-nav-cta" aria-current="page">Downloads</Link>
          </div>
        </div>
      </nav>
      <main className="dl-main">
        <header className="dl-heading">
          <span className="dl-eyebrow">FREE & OPEN SOURCE</span>
          <h1>A little more Luna.<br /><span>On your device.</span></h1>
          <p>Pick your platform. Choose how to install. We’ll handle the setup.</p>
        </header>
        <section className="dl-picker" aria-label="Install Luna">
          <fieldset className="dl-platforms">
            <legend><span>01</span> Choose your platform</legend>
            <div className="dl-platform-grid">
              {PLATFORMS.map(item => (
                <button key={item.id} type="button" aria-pressed={platform === item.id} onClick={() => choosePlatform(item.id)}>
                  <PlatformIcon name={item.icon} size={25} /><span>{item.label}</span>
                </button>
              ))}
            </div>
          </fieldset>
          <section className="dl-install" aria-labelledby="dl-method-heading">
            <div className="dl-install-head">
              <h2 id="dl-method-heading"><span>02</span> {desktop ? 'Choose how to install' : `Get Luna on ${selected.label}`}</h2>
              {(platform === 'mac' || platform === 'linux') && (
                <label className="dl-architecture">{platform === 'mac' ? 'Mac chip' : 'Architecture'}
                  <select value={arch} onChange={event => { setArch(event.target.value); setCopied(false); }}>
                    {platform === 'mac' ? <><option value="arm64">Apple silicon</option><option value="x64">Intel</option></> : <><option value="x64">x64</option><option value="arm64">ARM64</option></>}
                  </select>
                </label>
              )}
            </div>
            {desktop && <div className="dl-methods" role="group" aria-label="Installation method">
              <button type="button" aria-pressed={method === 'installer'} onClick={() => { setMethod('installer'); setCopied(false); }}>Download installer</button>
              <button type="button" aria-pressed={method === 'terminal'} onClick={() => { setMethod('terminal'); setCopied(false); }}>Terminal command</button>
            </div>}
            {platform === 'ios' ? (
              <div className="dl-content"><h3>Your Luna, on the go.</h3><p>Open your Luna server in Safari. Tap Share, then Add to Home Screen.</p><Link href="/setup#remote" className="dl-primary">Connect your iPhone or iPad</Link><small>A Luna server on another computer is required.</small></div>
            ) : desktop && method === 'terminal' ? (
              <div className="dl-content" key={`${platform}-terminal`}>
                <h3>One command. Ready to go.</h3>
                <p>Paste this into {platform === 'windows' ? 'PowerShell' : 'Terminal'}. It installs Luna and opens it for you.</p>
                <div className="dl-command"><code>{command}</code><button type="button" onClick={copy}>{copied ? 'Copied!' : 'Copy command'}</button></div>
                <span className="dl-copy-status" role="status">{copyError ? 'Select the command above and copy it manually.' : copied ? 'Command copied to clipboard.' : ''}</span>
                {platform !== 'windows' && <small>With Docker running, this starts the Luna server instead. <Link href="/docker">Docker details</Link></small>}
              </div>
            ) : (
              <div className="dl-content" key={`${platform}-${arch}-installer`}>
                <div className="dl-app-mark"><img src="/images/icon-512.png" alt="" width={46} height={46} /><div><h3>Luna for {selected.label}</h3><p>{selected.detail}</p></div></div>
                {loading ? <button type="button" className="dl-primary" disabled>Finding latest release…</button>
                  : asset ? <a className="dl-primary" href={asset.browser_download_url}>Download for {selected.label}<span aria-hidden="true">↓</span></a>
                  : <div className="dl-unavailable"><p>{release ? 'This build is not in the latest release yet.' : 'We couldn’t load the latest release.'}</p><a href={RELEASES} className="dl-primary">View releases on GitHub</a><button type="button" className="dl-retry" onClick={() => setRetry(value => value + 1)}>Check again</button></div>}
                {asset && <small>{release.tag_name} · {asset.name} · {Math.round(asset.size / 1024 / 1024)} MB</small>}
                <p className="dl-next">{platform === 'android' ? 'Install the APK, then connect to your Luna server.' : 'Open Luna after installation. Python, libraries, and model setup are handled in the app.'}</p>
              </div>
            )}
            <noscript><a href={RELEASES}>Download the latest release on GitHub</a></noscript>
          </section>
        </section>
        <div className="dl-help"><span>Need a hand? <Link href="/setup">Setup guide</Link></span><span>Running a server? <Link href="/docker">Docker</Link></span><a href={RELEASES}>All releases</a></div>
        <footer className="dl-footer">Your machine. Your models. Your Luna.</footer>
      </main>
    </div>
  );
}
