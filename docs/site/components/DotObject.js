import { useEffect, useRef } from 'react';

// 3D objects made of dots. Changing `shape` rearranges the dots into the next object; they can be spun by
// dragging, they shy away from the pointer, and a change of `pulse` sends a wave through them.
const GAP = 0.074;
const TAU = Math.PI * 2;
const count = (length, least = 1) => Math.max(least, Math.round(length / GAP));

// Each part is a list of [x, y, z, bright]; y points up.
const ring = (r, y, bright = 0) => { const n = count(TAU * r, 1); return Array.from({ length: n }, (_, i) => [r * Math.cos((i / n) * TAU), y, r * Math.sin((i / n) * TAU), bright]); };
const steps = (from, to) => { const n = count(Math.abs(to - from)); return Array.from({ length: n + 1 }, (_, i) => from + ((to - from) * i) / n); };
const disk = (r, y, bright) => steps(0, r).flatMap((q) => ring(q, y, bright));
const drum = (r, from, to, bright) => steps(from, to).flatMap((y) => ring(r, y, bright));
const ball = (r, y, from = -Math.PI / 2, to = Math.PI / 2, bright = 0) => { const n = count((to - from) * r, 2); return Array.from({ length: n + 1 }, (_, i) => from + ((to - from) * i) / n).flatMap((a) => ring(r * Math.cos(a), y + r * Math.sin(a), bright)); };
const plane = (w, h, bright = 0) => steps(-w / 2, w / 2).flatMap((x) => steps(-h / 2, h / 2).map((y) => [x, y, 0, bright]));
const move = (dots, x, y, z) => dots.map((p) => [p[0] + x, p[1] + y, p[2] + z, p[3]]);
const turnY = (dots, a) => dots.map(([x, y, z, b]) => [x * Math.cos(a) + z * Math.sin(a), y, z * Math.cos(a) - x * Math.sin(a), b]);
const turnX = (dots, a) => dots.map(([x, y, z, b]) => [x, y * Math.cos(a) - z * Math.sin(a), y * Math.sin(a) + z * Math.cos(a), b]);
const turnZ = (dots, a) => dots.map(([x, y, z, b]) => [x * Math.cos(a) - y * Math.sin(a), x * Math.sin(a) + y * Math.cos(a), z, b]);
// A pipe bent along an arc in the upright plane.
const pipe = (R, r, from, to, bright = 0) => {
  const along = count(Math.abs(to - from) * R, 2), around = count(TAU * r, 5);
  return Array.from({ length: along + 1 }, (_, i) => from + ((to - from) * i) / along).flatMap((a) => Array.from({ length: around }, (_, j) => {
    const b = (j / around) * TAU, out = R + r * Math.cos(b);
    return [out * Math.cos(a), out * Math.sin(a), r * Math.sin(b), bright];
  }));
};
const box = (w, h, d, bright = 0) => [
  ...move(plane(w, h, bright), 0, 0, d / 2), ...move(plane(w, h, bright), 0, 0, -d / 2),
  ...steps(-d / 2, d / 2).slice(1, -1).flatMap((z) => plane(w, h, bright).filter(([x, y]) => Math.abs(x) > w / 2 - 0.01 || Math.abs(y) > h / 2 - 0.01).map(([x, y, , b]) => [x, y, z, b])),
];

// The cloud is a few round puffs with a flat bottom.
const puffs = [[-0.14, 0.24, 0, 0.48], [0.4, 0.1, 0, 0.38], [-0.66, -0.1, 0, 0.31], [0.8, -0.12, 0, 0.27], [-0.25, -0.12, 0.24, 0.3], [0.3, -0.12, 0.24, 0.3], [0.05, -0.12, -0.24, 0.32]];
const base = -0.36;
// The folds: where two puffs meet they share a circle; the parts of it on the outside are drawn.
const folds = () => puffs.flatMap(([ax, ay, az, ar], i) => puffs.slice(i + 1).flatMap(([bx, by, bz, br], k) => {
  const d = Math.hypot(bx - ax, by - ay, bz - az), at = (d * d + ar * ar - br * br) / (2 * d), r = Math.sqrt(ar * ar - at * at);
  if (!(r > 0)) return [];
  const n = [(bx - ax) / d, (by - ay) / d, (bz - az) / d], flat = Math.hypot(n[0], n[2]) || 1;
  const u = [n[2] / flat, 0, -n[0] / flat], v = [n[1] * u[2], n[2] * u[0] - n[0] * u[2], -n[1] * u[0]];
  const total = Math.round((TAU * r) / 0.052);
  return Array.from({ length: total }, (_, j) => {
    const c = r * Math.cos((j / total) * TAU), e = r * Math.sin((j / total) * TAU);
    return [ax + n[0] * at + u[0] * c + v[0] * e, ay + n[1] * at + u[1] * c + v[1] * e, az + n[2] * at + u[2] * c + v[2] * e, 1];
  }).filter(([x, y, z]) => y > base && puffs.every(([ox, oy, oz, or], j) => j === i || j === i + 1 + k || Math.hypot(x - ox, y - oy, z - oz) > or));
}));

const objects = {
  microphone: () => [
    ...ball(0.4, 0.56, 0, Math.PI / 2, 1), ...drum(0.4, 0.08, 0.56, 1), ...ball(0.4, 0.08, -Math.PI / 2, 0, 1),
    ...move(pipe(0.62, 0.045, Math.PI, TAU), 0, 0.1, 0), ...drum(0.05, -0.86, -0.56), ...disk(0.42, -0.9),
  ],
  cards: () => [
    ...ball(0.27, 0, -Math.PI / 2, Math.PI / 2, 1),
    ...Array.from({ length: 6 }, (_, i) => turnY(move(plane(0.58, 0.74).map(([x, y, z]) => [x, y, z, y > 0.2 && y < 0.3 ? 1 : 0]), 0, i % 2 ? 0.16 : -0.16, 0.95), (i / 6) * TAU)).flat(),
  ],
  chip: () => turnX([
    ...box(1.24, 1.24, 0.17), ...move(plane(0.56, 0.56, 1), 0, 0, 0.16),
    ...[0, 1, 2, 3].flatMap((side) => [-0.42, -0.21, 0, 0.21, 0.42].flatMap((at) => steps(0.68, 0.94).map((out) => {
      const a = (side * Math.PI) / 2;
      return [out * Math.cos(a) - at * Math.sin(a), out * Math.sin(a) + at * Math.cos(a), out > 0.85 ? -0.1 : 0, 1];
    }))),
  ], -0.5),
  // Puffs of different sizes; only the outside of the whole is kept, and the bottom is flat.
  cloud: () => {
    return [
      ...folds(),
      ...puffs.flatMap(([cx, cy, cz, r], i) => move(ball(r, 0), cx, cy, cz)
        .filter(([x, y, z]) => y > base && puffs.every(([ox, oy, oz, or], j) => j === i || Math.hypot(x - ox, y - oy, z - oz) > or + 0.025))
        .map(([x, y, z]) => [x, y, z, 0])),
      ...steps(-1.05, 1.05).flatMap((x) => steps(-0.6, 0.6).map((z) => [x, base, z, 0])).filter(([x, y, z]) => puffs.some(([ox, oy, oz, or]) => Math.hypot(x - ox, y - oy, z - oz) < or)),
    ];
  },
  gear: () => {
    const face = [];
    for (const x of steps(-1, 1)) for (const y of steps(-1, 1)) {
      const r = Math.hypot(x, y), tooth = Math.cos(Math.atan2(y, x) * 8) > 0.05;
      if (r > 0.33 && r < (tooth ? 0.98 : 0.76)) face.push([x, y, 0, r < 0.46 ? 1 : 0]);
    }
    const hole = steps(-0.15, 0.15).flatMap((z) => ring(0.33, 0, 1).map(([x, , y]) => [x, y, z, 1]));
    const rim = [-0.07, 0, 0.07].flatMap((z) => ring(0.9, 0).filter(([x, , y]) => Math.cos(Math.atan2(y, x) * 8) > 0.05).map(([x, , y]) => [x * 1.08, y * 1.08, z, 0]));
    return [...move(face, 0, 0, 0.15), ...move(face, 0, 0, -0.15), ...hole, ...rim];
  },
  drums: () => [0.58, 0, -0.58].flatMap((y, i) => [...drum(0.68, y - 0.2, y + 0.2, i === 0 ? 1 : 0), ...disk(0.6, y + 0.2, i === 0 ? 1 : 0)]),
  padlock: () => lock(0),
  openlock: () => lock(1),
  keyboard: () => turnX([
    ...box(2, 0.86, 0.12).filter(([x, y, z]) => z < 0.05 && (z > -0.05 || Math.abs(x) > 0.9 || Math.abs(y) > 0.36)),
    ...[0.28, 0.07, -0.14].flatMap((y, row) => Array.from({ length: 9 }, (_, i) => move(plane(0.09, 0.09, 1), -0.82 + i * 0.2 + row * 0.03, y, 0.14)).flat()),
    ...move(plane(0.9, 0.07, 1), 0, -0.33, 0.14),
  ], -0.6),
  clock: () => [
    ...pipe(0.86, 0.075, 0, TAU), ...steps(0.08, 0.7).flatMap((r) => ring(r, 0).map(([x, , z]) => [x, z, -0.08, 0])),
    ...Array.from({ length: 12 }, (_, i) => steps(0.64, 0.72).map((r) => [r * Math.cos((i / 12) * TAU), r * Math.sin((i / 12) * TAU), 0.06, 1])).flat(),
    ...steps(0, 0.56).flatMap((r) => [-0.025, 0.025].map((w) => [w, r, 0.1, 1])), ...steps(0, 0.4).flatMap((r) => [-0.025, 0.025].map((w) => [-r, w, 0.1, 1])),
  ],
};
function lock(open) {
  return [
    ...move(box(1.22, 0.94, 0.42).map((p) => (p[2] > 0.2 && (Math.hypot(p[0], p[1] - 0.1) < 0.19 || (Math.abs(p[0]) < 0.08 && p[1] < 0.1 && p[1] > -0.3)) ? [p[0], p[1], p[2] + 0.08, 1] : p)), 0, -0.36, 0),
    // Open, the bow is lifted and tipped over on its left leg.
    ...move(turnZ(move([...move(pipe(0.4, 0.085, 0, Math.PI, 1), 0, 0.36, 0), ...[-0.4, 0.4].flatMap((x) => move(drum(0.085, 0.12, 0.34, 1), x, 0, 0))], 0.4, -0.12, 0), open * 0.5), -0.4, 0.12 + open * 0.08, 0),
  ];
}
export const OBJECTS = Object.keys(objects);

// Every object gets the same number of dots, in an order that sends neighbours to different places.
let built = null;
function build() {
  if (built) return built;
  const lists = OBJECTS.map((name) => objects[name]());
  const total = Math.max(...lists.map((l) => l.length));
  let seed = 7;
  const random = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  built = lists.map((list) => {
    const order = Array.from({ length: total }, (_, i) => list[i % list.length]);
    for (let i = total - 1; i > 0; i -= 1) { const j = Math.floor(random() * (i + 1)); [order[i], order[j]] = [order[j], order[i]]; }
    return order;
  });
  return built;
}

export default function DotObject({ shape, pulse, className, label }) {
  const canvas = useRef(null);
  const control = useRef({});

  useEffect(() => {
    const el = canvas.current, ctx = el.getContext('2d');
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const all = build();
    const first = all[OBJECTS.indexOf(el.dataset.shape)] || all[0];
    const dots = first.map((p, i) => ({ x: p[0], y: p[1], z: p[2], b: p[3], to: p, wait: 0, ease: 0.06 + ((i * 37) % 50) / 900, dx: 0, dy: 0, vx: 0, vy: 0 }));
    const pointer = { x: 0, y: 0, power: 0, want: 0, held: false };
    let width = 0, height = 0, frame = 0, last = 0, visible = true, spin = 0, speed = 0, tilt = 0, waveAt = -9999;

    const size = () => {
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      width = el.clientWidth;
      height = el.clientHeight;
      el.width = width * ratio;
      el.height = height * ratio;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    };
    const draw = (now) => {
      frame = 0;
      const dt = Math.min(2.5, last ? (now - last) / 16.7 : 1);
      last = now;
      ctx.clearRect(0, 0, width, height);
      const scale = Math.min(width, height) * 0.37, cx = width / 2, cy = height / 2;
      if (!pointer.held) {
        spin += speed * dt;
        speed *= 0.95 ** dt;
        if (Math.abs(speed) < 0.012) spin += (Math.round(spin / TAU) * TAU - spin) * 0.03 * dt;     // back to its front
        tilt += (0 - tilt) * 0.04 * dt;
      }
      pointer.power += (pointer.want - pointer.power) * 0.12 * dt;
      const yaw = spin + (still ? 0.5 : 0.62 * Math.sin(now / 2300)), pitch = 0.3 + tilt + (still ? 0 : 0.08 * Math.sin(now / 1700));
      const cosY = Math.cos(yaw), sinY = Math.sin(yaw), cosX = Math.cos(pitch), sinX = Math.sin(pitch);
      // The cloud's bright dots are its outline as seen right now, so they stay on the border as it turns.
      const outline = el.dataset.shape === 'cloud' && puffs.map(([x, y, z, r]) => { const d = z * cosY - x * sinY; return [x * cosY + z * sinY, y * cosX - d * sinX, r - 0.03, d * cosX + y * sinX]; });
      // Nothing of the cloud is in front of this point.
      const seen = (x, y, z) => outline.every(([ox, oy, r, oz]) => { const q = (r + 0.03) ** 2 - (x - ox) ** 2 - (y - oy) ** 2; return q <= 0 || z > oz + Math.sqrt(q) - 0.05; });
      const reach = scale * 0.42, age = now - waveAt, front = (age / 900) * scale * 1.8;
      for (const dot of dots) {
        if (dot.wait > 0 && !still) dot.wait -= dt;
        else {
          const k = still ? 1 : 1 - (1 - dot.ease) ** dt;
          dot.x += (dot.to[0] - dot.x) * k;
          dot.y += (dot.to[1] - dot.y) * k;
          dot.z += (dot.to[2] - dot.z) * k;
          dot.b += (dot.to[3] - dot.b) * k;
        }
        const x = dot.x * cosY + dot.z * sinY, zz = dot.z * cosY - dot.x * sinY;
        const y = dot.y * cosX - zz * sinX, z = zz * cosX + dot.y * sinX;
        const bright = outline && dot.wait <= 0 ? outline.every(([ox, oy, r]) => Math.hypot(x - ox, y - oy) > r) || (dot.y < base + 0.06 && z > 0.1 && dot.y > base + 0.001) || (dot.b > 0.5 && seen(x, y, z)) : dot.b > 0.5;
        const view = 3.6 / (3.6 - z);
        const sx = cx + x * view * scale, sy = cy - y * view * scale;
        const px = sx - pointer.x, py = sy - pointer.y, away = Math.hypot(px, py) || 1;
        const near = pointer.held ? 0 : Math.max(0, 1 - away / reach) * pointer.power;
        let glow = near;
        if (!still) {
          dot.vx += (px / away) * near * near * 4 * dt;
          dot.vy += (py / away) * near * near * 4 * dt;
          if (age < 1000) {
            const wx = sx - cx, wy = sy - cy, from = Math.hypot(wx, wy) || 1;
            const hit = Math.max(0, 1 - Math.abs(from - front) / (scale * 0.32)) * (1 - age / 1000);
            dot.vx += (wx / from) * hit * 2.6 * dt;
            dot.vy += (wy / from) * hit * 2.6 * dt;
            glow = Math.max(glow, hit);
          }
          dot.vx = (dot.vx - dot.dx * 0.06 * dt) * 0.86 ** dt;
          dot.vy = (dot.vy - dot.dy * 0.06 * dt) * 0.86 ** dt;
          dot.dx += dot.vx * dt;
          dot.dy += dot.vy * dt;
        }
        const depth = Math.min(1, Math.max(0, (z + 1.1) / 2.2));
        ctx.globalAlpha = Math.min(1, 0.12 + depth * depth * 0.88);
        ctx.fillStyle = glow > 0.35 ? '#fff' : bright ? '#e4dbff' : '#8f66f5';
        ctx.beginPath();
        ctx.arc(sx + dot.dx, sy + dot.dy, scale * 0.0155 * view * (0.75 + depth * 0.5 + glow * 0.6), 0, 7);
        ctx.fill();
      }
      if (!still && visible) frame = requestAnimationFrame(draw);
    };
    const start = () => { if (!frame) { last = 0; frame = requestAnimationFrame(draw); } };

    control.current = {
      become: (name) => {
        const next = all[OBJECTS.indexOf(name)];
        dots.forEach((dot, i) => { if (dot.to !== next[i]) { dot.to = next[i]; dot.wait = (i % 24) * 0.8; } });
        start();
      },
      wave: () => { waveAt = performance.now(); speed += 0.16; start(); },
    };

    const place = (event) => { const b = el.getBoundingClientRect(); return [event.clientX - b.left, event.clientY - b.top]; };
    const down = (event) => { [pointer.x, pointer.y] = place(event); pointer.held = true; speed = 0; el.setPointerCapture(event.pointerId); };
    const move3 = (event) => {
      const [x, y] = place(event);
      if (pointer.held) {
        speed = (x - pointer.x) * 0.009;
        spin += speed;
        tilt = Math.max(-0.9, Math.min(0.9, tilt + (y - pointer.y) * 0.006));
      }
      pointer.x = x;
      pointer.y = y;
      pointer.want = event.pointerType === 'mouse' ? 1 : 0;
      start();
    };
    const up = () => { pointer.held = false; };
    const leave = () => { pointer.want = 0; };
    const resized = new ResizeObserver(() => { size(); start(); });
    const watcher = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; if (visible) start(); });
    size();
    start();
    resized.observe(el);
    watcher.observe(el);
    el.addEventListener('pointerdown', down);
    el.addEventListener('pointermove', move3);
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', up);
    el.addEventListener('pointerleave', leave);
    return () => {
      cancelAnimationFrame(frame);
      resized.disconnect();
      watcher.disconnect();
      el.removeEventListener('pointerdown', down);
      el.removeEventListener('pointermove', move3);
      el.removeEventListener('pointerup', up);
      el.removeEventListener('pointercancel', up);
      el.removeEventListener('pointerleave', leave);
    };
  }, []);

  useEffect(() => { control.current.become?.(shape); }, [shape]);
  useEffect(() => { if (pulse) control.current.wave?.(); }, [pulse]);

  return <canvas ref={canvas} className={className} data-shape={shape} role="img" aria-label={label} />;
}
