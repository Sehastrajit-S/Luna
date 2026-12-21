import Link from 'next/link';

export const INSTALL_COMMANDS = {
  unix: 'curl -fsSL https://www.luna-ai-engine.com/install.sh | sh',
  windows: 'irm https://www.luna-ai-engine.com/install.ps1 | iex',
};

export function detectPlatform() {
  if (typeof navigator === 'undefined') return null;
  const ua = navigator.userAgent || '';
  const platform = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || '';
  if (/android/i.test(ua)) return 'android';
  if (/iphone|ipad|ipod/i.test(ua) || (/Mac/i.test(platform) && navigator.maxTouchPoints > 1)) return 'ios';
  if (/win/i.test(platform) || /windows/i.test(ua)) return 'windows';
  if (/mac/i.test(platform) || /mac os x/i.test(ua)) return 'mac';
  if (/linux|x11/i.test(platform) || /linux/i.test(ua)) return 'linux';
  return null;
}

/** All download entry points lead to the same platform and method picker. */
export default function DownloadButton({ className = 'lp-btn lp-btn-primary' }) {
  return <Link href="/downloads" className={className}>Download Luna free</Link>;
}
