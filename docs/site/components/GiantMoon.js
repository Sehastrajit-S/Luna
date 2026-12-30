import { useEffect, useRef } from 'react';

// Luna's logo as a field of dots. They shy away from the pointer and light up around it;
// a click, or a change of `pulse`, sends a wave through them.
const MOON = [
  '', '', '', '',
  '       ###', '      ###', '     ###', '    ####         o', '   #####', '   #####', '   #####', '  ######', '  ######', '  #######',
  '   #######', '   ########        #', '   ##########    ##', '    ###############', '     #############', '      ###########', '       #########', '           #',
];
const GRID = 24;
const CENTER = [10.8, 12.6];       // the middle of the moon itself, in dots

export default function GiantMoon({ className, pulse }) {
  const canvas = useRef(null);
  const wave = useRef(() => {});

  useEffect(() => {
    const el = canvas.current, area = el.parentElement, ctx = el.getContext('2d');
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let dots = [], waves = [], step = 30, width = 0, height = 0, frame = 0, last = 0, visible = true;
    let middle = { x: 0, y: 0 };
    const pointer = { x: 0, y: 0, power: 0, want: 0 };
    const born = performance.now();

    const layout = () => {
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      width = el.clientWidth;
      height = el.clientHeight;
      el.width = width * ratio;
      el.height = height * ratio;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      const wide = width > 900;
      const size = wide ? Math.min(height * 1.12, width * 0.62) : Math.min(width * 1.12, 520);
      step = size / GRID;
      middle = wide ? { x: width * 0.73, y: height * 0.53 } : { x: width / 2, y: 62 + size * 0.42 };
      const left = middle.x - CENTER[0] * step, top = middle.y - CENTER[1] * step;
      dots = [];
      for (let row = Math.floor(-top / step); top + row * step < height + step; row += 1) {
        for (let col = Math.floor(-left / step); left + col * step < width + step; col += 1) {
          const mark = (row >= 0 && col >= 0 && MOON[row]?.[col]) || ' ';
          const x = left + col * step, y = top + row * step;
          dots.push({ x, y, dx: 0, dy: 0, vx: 0, vy: 0, mark, far: Math.hypot(x - middle.x, y - middle.y) });
        }
      }
    };

    const draw = (now) => {
      frame = 0;
      const dt = Math.min(2.5, last ? (now - last) / 16.7 : 1);
      last = now;
      ctx.clearRect(0, 0, width, height);
      pointer.power += (pointer.want - pointer.power) * 0.12 * dt;
      waves = waves.filter((w) => now - w.at < 1900);
      const reach = step * 4.6, age = now - born;
      for (const dot of dots) {
        const px = dot.x - pointer.x, py = dot.y - pointer.y, away = Math.hypot(px, py) || 1;
        const near = Math.max(0, 1 - away / reach) * pointer.power;
        let glow = near;
        if (!still) {
          dot.vx += (px / away) * near * near * step * 0.16 * dt;
          dot.vy += (py / away) * near * near * step * 0.16 * dt;
          for (const w of waves) {
            const wx = dot.x - w.x, wy = dot.y - w.y, from = Math.hypot(wx, wy) || 1;
            const hit = Math.max(0, 1 - Math.abs(from - (now - w.at) * 0.85) / (step * 2.4)) * (1 - (now - w.at) / 1900);
            dot.vx += (wx / from) * hit * step * 0.09 * dt;
            dot.vy += (wy / from) * hit * step * 0.09 * dt;
            glow = Math.max(glow, hit);
          }
          dot.vx = (dot.vx - dot.dx * 0.07 * dt) * 0.86 ** dt;
          dot.vy = (dot.vy - dot.dy * 0.07 * dt) * 0.86 ** dt;
          dot.dx += dot.vx * dt;
          dot.dy += dot.vy * dt;
        }
        // The moon grows from its middle when the page opens.
        const grown = still ? 1 : Math.min(1, Math.max(0, (age - dot.far * 1.1) / 420));
        const breath = still ? 0.5 : 0.5 + 0.5 * Math.sin(now / 1100 - dot.far / (step * 3));
        const lit = dot.mark === '#', star = dot.mark === 'o';
        let r = step * 0.4;
        if (lit) r *= 0.96 + breath * 0.08 + glow * 0.16;
        else if (star) r *= 1.5 + breath * 0.25 + glow * 0.5;
        else r *= 0.42 + glow * 0.6;
        ctx.globalAlpha = lit ? 0.82 + breath * 0.18 : star ? 1 : 0.13 + glow * 0.75;
        ctx.fillStyle = star ? '#fff' : lit ? (glow > 0.3 ? '#efe8ff' : '#c4b5fd') : '#8b5cf6';
        ctx.beginPath();
        ctx.arc(dot.x + dot.dx, dot.y + dot.dy, Math.max(0, r * grown), 0, 7);
        ctx.fill();
      }
      if (!still && visible) frame = requestAnimationFrame(draw);
    };
    const start = () => { if (!frame) { last = 0; frame = requestAnimationFrame(draw); } };

    const place = (event) => {
      const box = el.getBoundingClientRect();
      pointer.x = event.clientX - box.left;
      pointer.y = event.clientY - box.top;
    };
    const move = (event) => { place(event); pointer.want = 1; if (still) start(); };
    const leave = () => { pointer.want = 0; };
    const press = (event) => { place(event); wave.current(pointer.x, pointer.y); };
    const lift = (event) => { if (event.pointerType !== 'mouse') leave(); };
    wave.current = (x = middle.x, y = middle.y) => { waves.push({ x, y, at: performance.now() }); };

    const resized = new ResizeObserver(() => { layout(); start(); });
    const watcher = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; if (visible) start(); });
    layout();
    start();
    resized.observe(el);
    watcher.observe(el);
    area.addEventListener('pointermove', move);
    area.addEventListener('pointerdown', press);
    area.addEventListener('pointerleave', leave);
    window.addEventListener('pointerup', lift);
    window.addEventListener('pointercancel', lift);
    return () => {
      cancelAnimationFrame(frame);
      resized.disconnect();
      watcher.disconnect();
      area.removeEventListener('pointermove', move);
      area.removeEventListener('pointerdown', press);
      area.removeEventListener('pointerleave', leave);
      window.removeEventListener('pointerup', lift);
      window.removeEventListener('pointercancel', lift);
    };
  }, []);

  useEffect(() => { if (pulse) wave.current(); }, [pulse]);

  return <canvas ref={canvas} className={className} role="img" aria-label="Luna’s logo, a moon made of dots" />;
}
