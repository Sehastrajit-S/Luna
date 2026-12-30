// Voice mode sphere: a glassy orb whose edge and core distort with noise as Luna
// hears you or speaks. WebGL fragment shader on a canvas behind the voice overlay.
// Loudness comes from window.lunaVoice.level() (Luna's voice while she speaks,
// otherwise the mic). Falls back to the CSS orb when WebGL isn't available.
;(function () {
  const root = document.getElementById('voice-only')
  if (!root) return

  const canvas = document.createElement('canvas')
  canvas.className = 'vo-canvas'
  canvas.setAttribute('aria-hidden', 'true')
  root.prepend(canvas)

  const gl = canvas.getContext('webgl', { antialias: false, alpha: false, premultipliedAlpha: false })
  if (!gl) { canvas.remove(); return }
  root.classList.add('has-sphere')

  const VERT = `attribute vec2 a; void main() { gl_Position = vec4(a, 0.0, 1.0); }`

  const FRAG = `
precision highp float;
uniform vec2  uRes;      // canvas size, px
uniform vec2  uCenter;   // sphere centre, px (y up)
uniform float uRadius;   // sphere radius, px
uniform float uTime;
uniform float uLevel;    // 0..1 smoothed loudness
uniform float uThink;    // 0..1 while thinking
uniform float uPhase;    // wobble phase, integrated on the CPU so speed changes stay smooth
uniform sampler2D uRing; // per-angle noise from the CPU: r = edge wobble, g = dust clumps
uniform float uMute;     // 0..1: muted greys the orb out
uniform float uWake;     // 0..1: wake word on turns the orb violet/magenta
uniform float uDark;     // 0..1: dark theme (theme.js): charcoal background, dim rings

// ── noise ───────────────────────────────────────────────────────────────
vec3 mod289(vec3 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec4 mod289(vec4 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec4 permute(vec4 x) { return mod289(((x * 34.0) + 1.0) * x); }
vec4 taylorInvSqrt(vec4 r) { return 1.79284291400159 - 0.85373472095314 * r; }
float snoise(vec3 v) {
  const vec2 C = vec2(1.0 / 6.0, 1.0 / 3.0);
  const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
  vec3 i = floor(v + dot(v, C.yyy));
  vec3 x0 = v - i + dot(i, C.xxx);
  vec3 g = step(x0.yzx, x0.xyz);
  vec3 l = 1.0 - g;
  vec3 i1 = min(g.xyz, l.zxy);
  vec3 i2 = max(g.xyz, l.zxy);
  vec3 x1 = x0 - i1 + C.xxx;
  vec3 x2 = x0 - i2 + C.yyy;
  vec3 x3 = x0 - D.yyy;
  i = mod289(i);
  vec4 p = permute(permute(permute(
            i.z + vec4(0.0, i1.z, i2.z, 1.0))
          + i.y + vec4(0.0, i1.y, i2.y, 1.0))
          + i.x + vec4(0.0, i1.x, i2.x, 1.0));
  float n_ = 0.142857142857;
  vec3 ns = n_ * D.wyz - D.xzx;
  vec4 j = p - 49.0 * floor(p * ns.z * ns.z);
  vec4 x_ = floor(j * ns.z);
  vec4 y_ = floor(j - 7.0 * x_);
  vec4 x = x_ * ns.x + ns.yyyy;
  vec4 y = y_ * ns.x + ns.yyyy;
  vec4 h = 1.0 - abs(x) - abs(y);
  vec4 b0 = vec4(x.xy, y.xy);
  vec4 b1 = vec4(x.zw, y.zw);
  vec4 s0 = floor(b0) * 2.0 + 1.0;
  vec4 s1 = floor(b1) * 2.0 + 1.0;
  vec4 sh = -step(h, vec4(0.0));
  vec4 a0 = b0.xzyw + s0.xzyw * sh.xxyy;
  vec4 a1 = b1.xzyw + s1.xzyw * sh.zzww;
  vec3 p0 = vec3(a0.xy, h.x);
  vec3 p1 = vec3(a0.zw, h.y);
  vec3 p2 = vec3(a1.xy, h.z);
  vec3 p3 = vec3(a1.zw, h.w);
  vec4 norm = taylorInvSqrt(vec4(dot(p0, p0), dot(p1, p1), dot(p2, p2), dot(p3, p3)));
  p0 *= norm.x; p1 *= norm.y; p2 *= norm.z; p3 *= norm.w;
  vec4 m = max(0.6 - vec4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.0);
  m = m * m;
  return 42.0 * dot(m * m, vec4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3)));
}
float fbm(vec3 p) {
  float f = 0.0, a = 0.5;
  for (int i = 0; i < 4; i++) { f += a * snoise(p); p = p * 2.03 + 11.7; a *= 0.5; }
  return f;
}
float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
mat2 rot(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }

void main() {
  vec2 frag = gl_FragCoord.xy;
  vec2 p = (frag - uCenter) / uRadius;       // sphere radius = 1
  float d = length(p);
  float a = atan(p.y, p.x);
  float px = 1.0 / uRadius;                  // one pixel, in sphere units
  float t = uTime;
  float L = uLevel;

  // ── background: flat light grey, faint vignette ──
  vec3 bg = mix(vec3(0.894, 0.902, 0.914), vec3(0.169, 0.169, 0.165), uDark);
  bg -= mix(0.035, 0.03, uDark) * smoothstep(0.4, 1.6, length((frag - 0.5 * uRes) / uRes.y));
  vec3 col = bg;

  // ── outline wobble: seamless around the circle ──
  // smooth, low-frequency wobble (big soft lobes). Noise only near the sphere;
  // uPhase is integrated on the CPU so it speeds up smoothly while you talk.
  vec4 ringN = texture2D(uRing, vec2(a / 6.2831853 + 0.5, 0.5));
  float wob = ringN.r * 2.0 - 1.0;
  float rr = 1.0 + (0.018 + 0.085 * L) * wob;

  // ── faint concentric rings ──
  for (int i = 0; i < 5; i++) {
    float r = 1.32 + float(i) * 0.33 + 0.02 * sin(t * 0.4 + float(i));
    float line = 1.0 - smoothstep(0.0, 1.3 * px, abs(d - r));
    col = mix(col, mix(vec3(0.80, 0.82, 0.85), vec3(0.25, 0.25, 0.245), uDark), line * 0.55);
  }

  // ── rotating cyan arcs ──
  for (int i = 0; i < 2; i++) {
    float fi = float(i);
    float r = (i == 0) ? 1.92 : 2.95;
    float speed = (i == 0) ? 0.35 : -0.22;
    float ang = a + t * speed * (1.0 + 2.0 * L) + fi * 1.7 + uThink * t * 1.5;
    float seg = fract(ang / 6.2831853 * 3.0);          // three arcs per ring
    float on = smoothstep(0.0, 0.05, seg) * (1.0 - smoothstep(0.18 + 0.12 * L, 0.26 + 0.14 * L, seg));
    float fade = smoothstep(0.0, 0.25, seg);           // brighter toward the leading end
    float line = 1.0 - smoothstep(0.0, 1.6 * px, abs(d - r));
    vec3 arcCol = mix(vec3(0.14, 0.78, 0.92), vec3(0.86, 0.30, 0.86), uWake);
    col = mix(col, arcCol, line * on * (0.35 + 0.65 * fade) * (0.55 + 0.45 * L));
  }

  // ── particle dust hugging the outline, in clumps ──
  float band = d - rr;
  if (band > -0.02 && band < 0.55) {
    float h = hash(floor(frag));
    float clump = smoothstep(0.35, 0.85, ringN.g + 0.25 * L);
    float falloff = exp(-max(band, 0.0) * (14.0 - 6.0 * L));
    float sparkle = step(1.0 - 0.22 * clump * falloff, h);
    float twinkle = 0.5 + 0.5 * sin(t * 2.5 + h * 60.0);
    vec3 dustCol = mix(vec3(0.42, 0.60, 0.90), vec3(0.70, 0.45, 0.92), uWake);
    col = mix(col, dustCol, sparkle * twinkle * 0.7);
  }

  // ── the orb ──
  float inside = 1.0 - smoothstep(rr - 1.2 * px, rr + 0.8 * px, d);
  if (inside > 0.001) {
    vec2 q = p / rr;
    float qd = length(q);

    // swirling core: domain-warped noise, rotating
    // big, soft colour masses (blurred, like light through frosted glass)
    float w = snoise(vec3(q * 0.7, t * 0.18));
    vec2 q2 = rot(t * 0.22 + 0.9 * w + 0.6 * uThink * t) * q;
    float f = 0.75 * snoise(vec3(q2 * 0.9 + 0.4 * w, t * 0.15 + uPhase * 0.12))
            + 0.25 * snoise(vec3(q2 * 1.9, t * 0.3 + 7.0));
    float g = dot(q2, vec2(0.9, 0.3)) * 1.35 + f * 0.75;

    // palette per mode: blue/cyan (hears everything) -> violet/magenta (wake word)
    vec3 black = mix(vec3(0.02, 0.02, 0.06), vec3(0.06, 0.01, 0.07), uWake);
    vec3 deep  = mix(vec3(0.04, 0.10, 0.82), vec3(0.28, 0.04, 0.70), uWake);
    vec3 blue  = mix(vec3(0.10, 0.30, 0.95), vec3(0.52, 0.16, 0.96), uWake);
    vec3 cyan  = mix(vec3(0.17, 0.88, 0.95), vec3(0.96, 0.24, 0.84), uWake);
    vec3 core = mix(black, deep, smoothstep(-0.95, -0.25, g));
    core = mix(core, blue, smoothstep(-0.25, 0.15, g));
    core = mix(core, cyan, smoothstep(0.05, 0.6, g));

    // fine streaks running through the colour
    float streak = sin((q2.x * 0.45 + q2.y) * 140.0 + f * 10.0);
    core *= 1.0 - 0.08 * smoothstep(0.3, 1.0, streak) * smoothstep(0.85, 0.3, qd);

    // frosted glass shell: core sits inside a thick white rim
    float shell = smoothstep(0.52 - 0.08 * L, 0.98, qd + 0.06 * snoise(vec3(q * 1.6, t * 0.3)));
    vec3 frost = vec3(0.95, 0.96, 0.99) - vec3(0.12, 0.10, 0.0) * smoothstep(0.55, 1.0, snoise(vec3(q * 2.2, t * 0.35)));
    vec3 orb = mix(core, frost, shell);

    // soft highlight, top-left
    orb += 0.10 * exp(-12.0 * length(q - vec2(-0.35, 0.42)));

    // thin bluish outline
    float edge = 1.0 - smoothstep(0.0, 2.2 * px, abs(d - rr + 1.0 * px));
    orb = mix(orb, mix(vec3(0.38, 0.42, 0.72), vec3(0.55, 0.36, 0.72), uWake), edge * 0.6);

    col = mix(col, orb, inside);
  }

  // soft halo just outside
  col = mix(col, mix(vec3(0.80, 0.88, 0.98), vec3(0.92, 0.84, 0.97), uWake), mix(0.25, 0.1, uDark) * exp(-max(d - rr, 0.0) * 14.0) * step(rr, d));

  // muted: drained of colour
  float grey = dot(col, vec3(0.299, 0.587, 0.114));
  col = mix(col, vec3(grey) * 0.94 + 0.04, uMute);
  gl_FragColor = vec4(col, 1.0);
}`

  function compile(type, src) {
    const s = gl.createShader(type)
    gl.shaderSource(s, src)
    gl.compileShader(s)
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s))
    return s
  }

  // Everything kept on the graphics card: made at the start, and again when the system took it back (an iPad does,
  // while another app is in front).
  let prog, ringTex, uRes, uCenter, uRadius, uTime, uLevel, uThink, uPhase, uMute, uWake, uDark
  const RING = 256
  const ringData = new Uint8Array(RING * 4)
  function build() {
    prog = gl.createProgram()
    gl.attachShader(prog, compile(gl.VERTEX_SHADER, VERT))
    gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FRAG))
    gl.linkProgram(prog)
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog))
    gl.useProgram(prog)

    const buf = gl.createBuffer()
    gl.bindBuffer(gl.ARRAY_BUFFER, buf)
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW)
    const loc = gl.getAttribLocation(prog, 'a')
    gl.enableVertexAttribArray(loc)
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0)
    ringTex = gl.createTexture()
    gl.bindTexture(gl.TEXTURE_2D, ringTex)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, RING, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, ringData)
    const U = name => gl.getUniformLocation(prog, name)
    uRes = U('uRes'), uCenter = U('uCenter'), uRadius = U('uRadius')
    uTime = U('uTime'), uLevel = U('uLevel'), uThink = U('uThink'), uPhase = U('uPhase')
    gl.uniform1i(U('uRing'), 0)
    uMute = U('uMute'), uWake = U('uWake'), uDark = U('uDark')
  }

  try {
    build()
  } catch (err) {
    console.warn('[vo-sphere] shader failed, keeping the CSS orb', err)
    root.classList.remove('has-sphere')
    canvas.remove()
    return
  }

  // ── CPU simplex noise (3D) for the per-angle values ──
  const grad3 = [[1,1,0],[-1,1,0],[1,-1,0],[-1,-1,0],[1,0,1],[-1,0,1],[1,0,-1],[-1,0,-1],[0,1,1],[0,-1,1],[0,1,-1],[0,-1,-1]]
  const perm = new Uint8Array(512)
  { const p = new Uint8Array(256); for (let i = 0; i < 256; i++) p[i] = i
    let seed = 1337; for (let i = 255; i > 0; i--) { seed = (seed * 16807) % 2147483647; const j = seed % (i + 1); [p[i], p[j]] = [p[j], p[i]] }
    for (let i = 0; i < 512; i++) perm[i] = p[i & 255] }
  function noise3(x, y, z) {
    const F3 = 1 / 3, G3 = 1 / 6
    const s = (x + y + z) * F3
    const i = Math.floor(x + s), j = Math.floor(y + s), k = Math.floor(z + s)
    const t = (i + j + k) * G3
    const x0 = x - (i - t), y0 = y - (j - t), z0 = z - (k - t)
    let i1, j1, k1, i2, j2, k2
    if (x0 >= y0) {
      if (y0 >= z0) { i1 = 1; j1 = 0; k1 = 0; i2 = 1; j2 = 1; k2 = 0 }
      else if (x0 >= z0) { i1 = 1; j1 = 0; k1 = 0; i2 = 1; j2 = 0; k2 = 1 }
      else { i1 = 0; j1 = 0; k1 = 1; i2 = 1; j2 = 0; k2 = 1 }
    } else {
      if (y0 < z0) { i1 = 0; j1 = 0; k1 = 1; i2 = 0; j2 = 1; k2 = 1 }
      else if (x0 < z0) { i1 = 0; j1 = 1; k1 = 0; i2 = 0; j2 = 1; k2 = 1 }
      else { i1 = 0; j1 = 1; k1 = 0; i2 = 1; j2 = 1; k2 = 0 }
    }
    const x1 = x0 - i1 + G3, y1 = y0 - j1 + G3, z1 = z0 - k1 + G3
    const x2 = x0 - i2 + 2 * G3, y2 = y0 - j2 + 2 * G3, z2 = z0 - k2 + 2 * G3
    const x3 = x0 - 1 + 3 * G3, y3 = y0 - 1 + 3 * G3, z3 = z0 - 1 + 3 * G3
    const ii = i & 255, jj = j & 255, kk = k & 255
    const corner = (gi, cx, cy, cz) => {
      let tt = 0.6 - cx * cx - cy * cy - cz * cz
      if (tt < 0) return 0
      const g = grad3[gi % 12]; tt *= tt
      return tt * tt * (g[0] * cx + g[1] * cy + g[2] * cz)
    }
    return 32 * (corner(perm[ii + perm[jj + perm[kk]]], x0, y0, z0)
      + corner(perm[ii + i1 + perm[jj + j1 + perm[kk + k1]]], x1, y1, z1)
      + corner(perm[ii + i2 + perm[jj + j2 + perm[kk + k2]]], x2, y2, z2)
      + corner(perm[ii + 1 + perm[jj + 1 + perm[kk + 1]]], x3, y3, z3))
  }

  const byte = v => Math.max(0, Math.min(255, Math.round((v * 0.5 + 0.5) * 255)))

  function updateRing(ph, t) {
    for (let i = 0; i < RING; i++) {
      const a = ((i + 0.5) / RING - 0.5) * Math.PI * 2        // same mapping as the shader
      const cx = Math.cos(a), cy = Math.sin(a)
      const wob = 0.7 * noise3(cx * 0.85, cy * 0.85, ph) + 0.3 * noise3(cx * 1.7, cy * 1.7, ph * 1.3 + 4)
      const clump = noise3(cx * 2.6, cy * 2.6, t * 0.35)
      ringData[i * 4] = byte(wob)
      ringData[i * 4 + 1] = byte(clump)
    }
    gl.bindTexture(gl.TEXTURE_2D, ringTex)
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, RING, 1, gl.RGBA, gl.UNSIGNED_BYTE, ringData)
  }

  let mute = 0, wake = 0

  const stage = root.querySelector('.vo-stage')
  // Where the orb is drawn: the voice screen, or a small box on another page (window.lunaOrbIn: Visual intelligence).
  let host = root
  const away = () => Boolean(host.closest('[hidden]'))
  // Render resolution adapts to the device: start modest, then step down until it
  // holds ~60 fps (or back up when there's headroom). The soft look hides it.
  const START_PIXELS = 520_000
  const MIN_SCALE = 0.75
  let maxScale = 1
  let scale = 1
  let raf = 0
  let level = 0
  let think = 0
  let phase = 0
  let last = 0
  let frames = 0, slowFrames = 0, windowStart = 0, goodWindows = 0
  const t0 = performance.now()

  function pickStartScale() {
    const w = host.clientWidth, h = host.clientHeight
    maxScale = Math.min(window.devicePixelRatio || 1, 2)
    scale = Math.min(maxScale, Math.sqrt(START_PIXELS / Math.max(1, w * h)))
  }

  function resize() {
    canvas.width = Math.max(1, Math.round(host.clientWidth * scale))
    canvas.height = Math.max(1, Math.round(host.clientHeight * scale))
    gl.viewport(0, 0, canvas.width, canvas.height)
  }

  function adapt(now, dt) {
    frames++
    if (dt > 22) slowFrames++                    // missed a 60 Hz frame
    if (!windowStart) windowStart = now
    if (now - windowStart < 1000) return
    const slowShare = slowFrames / Math.max(1, frames)
    if (slowShare > 0.15 && scale > MIN_SCALE) {
      scale = Math.max(MIN_SCALE, scale * 0.82); goodWindows = 0; resize()
      console.debug('[vo-sphere] lower resolution', scale.toFixed(2), `${frames} fps`)
    } else if (slowShare < 0.02 && scale < maxScale && ++goodWindows >= 4) {
      scale = Math.min(maxScale, scale * 1.08); goodWindows = 0; resize()
    }
    frames = slowFrames = 0
    windowStart = now
  }

  canvas.addEventListener('webglcontextlost', event => { event.preventDefault() })       // it will be given back
  canvas.addEventListener('webglcontextrestored', () => {
    try { build(); canvas.width = 0 } catch (err) { console.warn('[vo-sphere] could not be drawn again', err) }
  })

  function frame(now) {
    raf = 0
    if (gl.isContextLost()) { raf = requestAnimationFrame(frame); last = 0; return }
    if (away()) { last = 0; return }
    if (canvas.width !== Math.round(host.clientWidth * scale) || canvas.height !== Math.round(host.clientHeight * scale)) resize()

    const dt = last ? Math.min(100, now - last) : 16.7
    last = now
    adapt(now, dt)
    const k = dt / 16.7                                                // frame-rate independent easing

    const target = window.lunaVoice?.level?.() || 0
    const ease = target > level ? 0.30 : 0.07                         // quick attack, slow release
    level += (target - level) * (1 - Math.pow(1 - ease, k))
    think += ((host.dataset.phase === 'thinking' ? 1 : 0) - think) * (1 - Math.pow(0.95, k))
    // integrate the wobble speed so it never jumps when the level changes
    phase += (dt / 1000) * (0.5 + 1.6 * Math.min(1, level * 1.6))

    // centre the orb on the stage box
    const rb = host.getBoundingClientRect()
    const sb = (host === root && stage || host).getBoundingClientRect()
    const cx = (sb.left + sb.width / 2 - rb.left) * scale
    const cy = (rb.bottom - (sb.top + sb.height / 2)) * scale
    const radius = Math.min(sb.width, sb.height) * (host === root ? 0.30 : 0.36) * scale * (1 + 0.05 * level)

    gl.uniform2f(uRes, canvas.width, canvas.height)
    gl.uniform2f(uCenter, cx, cy)
    gl.uniform1f(uRadius, radius)
    gl.uniform1f(uTime, (performance.now() - t0) / 1000)
    gl.uniform1f(uLevel, Math.min(1, level * 1.6))
    gl.uniform1f(uThink, think)
    gl.uniform1f(uPhase, phase)
    mute += ((host.dataset.muted === '1' ? 1 : 0) - mute) * (1 - Math.pow(0.9, k))
    gl.uniform1f(uMute, mute)
    wake += ((host.dataset.wake === '1' ? 1 : 0) - wake) * (1 - Math.pow(0.9, k))
    gl.uniform1f(uWake, wake)
    gl.uniform1f(uDark, document.documentElement.dataset.theme === 'dark' ? 1 : 0)
    updateRing(phase, (now - t0) / 1000)
    gl.drawArrays(gl.TRIANGLES, 0, 3)
    raf = requestAnimationFrame(frame)
  }

  function start() { if (!raf && !away()) { pickStartScale(); resize(); raf = requestAnimationFrame(frame) } }
  new MutationObserver(start).observe(root, { attributes: true, attributeFilter: ['hidden'] })
  // box: an element whose data-phase / data-wake / data-muted the orb shows; nothing puts it back on the voice screen.
  window.lunaOrbIn = box => {
    host = box || root
    host.prepend(canvas)
    last = 0
    pickStartScale()
    resize()
    start()
  }
  window.addEventListener('resize', () => { pickStartScale(); resize() })
  start()
})()
