import { useEffect, useRef } from 'react';
import s from '../../styles/product-show.module.css';

// The app's own orb, drawn by the app's own script (vo-sphere.js, copied by scripts/sync-demo.mjs).
// The script draws once per page into #voice-only, so that element is kept and moved in and out of the scene.
let host = null;
let startedAt = 0;

// How loud it is at each moment of the scene: your question, a pause, then Luna's answer.
function level() {
  const t = (performance.now() - startedAt) / 1000;
  const asking = t > 0.9 && t < 2.1, answering = t > 2.9 && t < 7.2;
  if (!asking && !answering) return 0;
  return 0.22 + 0.33 * Math.abs(Math.sin(t * 7.3) * Math.sin(t * 2.9 + 1));
}

export default function LunaOrb() {
  const slot = useRef(null);
  useEffect(() => {
    startedAt = performance.now();
    const first = !host;
    if (first) {
      host = document.createElement('div');
      host.id = 'voice-only';
      host.className = s.orbHost;
      host.setAttribute('aria-hidden', 'true');
      host.innerHTML = '<div class="vo-stage"></div>';
      window.lunaVoice = { level };
    }
    slot.current.append(host);
    host.hidden = false;
    if (first) {
      const script = document.createElement('script');
      script.src = '/demo-app/luna/vo-sphere.js';
      document.body.append(script);
    }
    // `hidden` stops the drawing, not the picture: off screen, and after a moment when motion isn't wanted.
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const watcher = new IntersectionObserver(([entry]) => { host.hidden = !entry.isIntersecting; });
    if (!still) watcher.observe(slot.current);
    const timer = still ? setTimeout(() => { host.hidden = true; }, 1500) : 0;
    const thinking = [setTimeout(() => { host.dataset.phase = 'thinking'; }, 2100), setTimeout(() => { host.dataset.phase = ''; }, 2900)];
    return () => {
      watcher.disconnect();
      clearTimeout(timer);
      thinking.forEach(clearTimeout);
      host.hidden = true;
      host.dataset.phase = '';
      host.remove();
    };
  }, []);
  return <div ref={slot} className={s.orbSlot} />;
}
