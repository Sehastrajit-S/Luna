import { useEffect, useRef } from 'react';
import s from '../../styles/home.module.css';

// A field of dots with a slow wave through it; the dots near the pointer light up and swell.
export default function DotField() {
  const canvas = useRef(null);
  useEffect(() => {
    const el = canvas.current, ctx = el.getContext('2d'), still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const gap = 44;
    let width = 0, height = 0, frame = 0, visible = true;
    const pointer = { x: -999, y: -999, power: 0, want: 0 };
    const draw = (time) => {
      ctx.clearRect(0, 0, width, height);
      pointer.power += (pointer.want - pointer.power) * 0.08;
      for (let y = gap / 2; y < height; y += gap) {
        for (let x = gap / 2; x < width; x += gap) {
          const wave = 0.5 + 0.5 * Math.sin(Math.hypot(x - width / 2, y - height * 0.45) / 95 - time / 850);
          const near = Math.max(0, 1 - Math.hypot(x - pointer.x, y - pointer.y) / 190) * pointer.power;
          ctx.globalAlpha = Math.min(1, 0.14 + wave * 0.4 + near);
          ctx.fillStyle = near > 0.25 ? '#e9ddff' : '#8b5cf6';
          ctx.beginPath();
          ctx.arc(x, y, 1 + wave * 0.9 + near * 3.2, 0, 7);
          ctx.fill();
        }
      }
      if (!still && visible) frame = requestAnimationFrame(draw);
    };
    const start = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(draw); };
    const size = () => {
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      width = el.clientWidth;
      height = el.clientHeight;
      el.width = width * ratio;
      el.height = height * ratio;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      start();
    };
    const move = (event) => {
      const box = el.getBoundingClientRect();
      pointer.x = event.clientX - box.left;
      pointer.y = event.clientY - box.top;
      pointer.want = pointer.y < height ? 1 : 0;
    };
    const watcher = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; if (visible) start(); });
    size();
    watcher.observe(el);
    window.addEventListener('resize', size);
    window.addEventListener('pointermove', move, { passive: true });
    return () => { cancelAnimationFrame(frame); watcher.disconnect(); window.removeEventListener('resize', size); window.removeEventListener('pointermove', move); };
  }, []);
  return <canvas ref={canvas} className={s.dots} aria-hidden="true" />;
}
