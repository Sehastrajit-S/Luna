// The room in 3D, for the camera Stats page: what Luna's eyes and memory understand.
// The server lifts the latest camera frame into coloured points using a depth model, and places each thing the
// room memory knows in this view as a labelled box at its depth (GET /api/vision/scene3d).
// Plain WebGL (no libraries): drag to orbit, scroll to zoom, double-click to reset.
;(function () {
  const API = window.electronAPI?.apiBase || location.origin
  const root = document.createElement('div')
  root.className = 'vs-room3d'
  root.innerHTML = `
    <div class="vs-r3-bar">
      <span class="vs-r3-status">Not built yet</span>
      <label><input type="checkbox" data-show="boxes" checked> Objects</label>
      <label><input type="checkbox" data-show="spin" checked> Turn slowly</label>
      <button type="button" data-act="rebuild">Map this view now</button>
      <button type="button" data-act="reset" title="After moving the camera to a new spot">Start map over</button>
    </div>
    <div class="vs-r3-stage"><canvas width="1280" height="720" aria-label="3D view of the room"></canvas><div class="vs-r3-labels"></div>
      <div class="vs-r3-hint">drag to turn · scroll to zoom · double-click to reset</div></div>
    <div class="vs-r3-else"></div>`
  const canvas = root.querySelector('canvas')
  const labelsEl = root.querySelector('.vs-r3-labels')
  const statusEl = root.querySelector('.vs-r3-status')
  const elseEl = root.querySelector('.vs-r3-else')
  const boxesToggle = root.querySelector('[data-show="boxes"]')
  const spinToggle = root.querySelector('[data-show="spin"]')
  const gl = canvas.getContext('webgl', { antialias: true, alpha: false })

  // ── Shaders ──
  const VS = `attribute vec3 aPos; attribute vec3 aCol; uniform mat4 uMVP; uniform float uSize; varying vec3 vCol;
    void main() { gl_Position = uMVP * vec4(aPos, 1.0); gl_PointSize = max(1.5, uSize / gl_Position.w); vCol = aCol; }`
  const FS = `precision mediump float; varying vec3 vCol; void main() { gl_FragColor = vec4(vCol, 1.0); }`
  function compile(type, src) {
    const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s)
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s))
    return s
  }
  let prog = null, loc = {}
  if (gl) {
    prog = gl.createProgram()
    gl.attachShader(prog, compile(gl.VERTEX_SHADER, VS)); gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(prog)
    loc = { pos: gl.getAttribLocation(prog, 'aPos'), col: gl.getAttribLocation(prog, 'aCol'),
            mvp: gl.getUniformLocation(prog, 'uMVP'), size: gl.getUniformLocation(prog, 'uSize') }
  }

  // ── Tiny matrix helpers (column-major) ──
  const perspective = (fov, aspect, near, far) => {
    const f = 1 / Math.tan(fov / 2), nf = 1 / (near - far)
    return [f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0]
  }
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
  const norm = a => { const l = Math.hypot(...a) || 1; return [a[0] / l, a[1] / l, a[2] / l] }
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
  const lookAt = (eye, target, up) => {
    const z = norm(sub(eye, target)), x = norm(cross(up, z)), y = cross(z, x)
    return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, eye), -dot(y, eye), -dot(z, eye), 1]
  }
  const mul = (a, b) => {
    const o = new Array(16).fill(0)
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) o[c * 4 + r] += a[k * 4 + r] * b[c * 4 + k]
    return o
  }
  const project = (m, p) => {
    const x = m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12], y = m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13]
    const w = m[3] * p[0] + m[7] * p[1] + m[11] * p[2] + m[15]
    return w > 0 ? [(x / w + 1) / 2, (1 - y / w) / 2] : null
  }

  // ── Scene ──
  let scene = null, sceneKey = '', pointBuf = null, colorBuf = null, lineBuf = null, lineColBuf = null, pointCount = 0, lineCount = 0
  let camBuf = null, camColBuf = null, camCount = 0, pollTimer = 0
  let target = [0, 0, -2], home = 2.2, yaw = 0, pitch = -0.08, dist = 2.2, dragging = null, raf = 0, running = false, labelEls = []
  const STATUS_COLOR = { here: [0.26, 0.83, 0.55], unverified: [0.96, 0.72, 0.31] }

  function upload(data) {
    scene = data
    const pts = new Float32Array(data.points)
    const cols = new Float32Array(data.colors.length)
    for (let i = 0; i < cols.length; i++) cols[i] = data.colors[i] / 255
    pointCount = pts.length / 3
    // One view: look at it from about where the camera stands. Several: an overview from above, around the camera.
    let sx = 0, sy = 0, sz = 0, far = 0
    for (let i = 0; i < pts.length; i += 3) { sx += pts[i]; sy += pts[i + 1]; sz += pts[i + 2]; far = Math.max(far, Math.hypot(pts[i], pts[i + 2])) }
    const multi = (data.views || []).length > 1
    const first = !sceneKey
    if (multi) { target = [0, sy / pointCount, 0]; if (first || home < far) { home = dist = far * 1.5; pitch = -0.55 } }
    else { target = [sx / pointCount, sy / pointCount, sz / pointCount]; if (first) { home = dist = Math.hypot(...target) * 1.05; pitch = -0.08; yaw = 0 } }
    pointBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, pointBuf); gl.bufferData(gl.ARRAY_BUFFER, pts, gl.STATIC_DRAW)
    colorBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, colorBuf); gl.bufferData(gl.ARRAY_BUFFER, cols, gl.STATIC_DRAW)
    // A wireframe box per placed thing
    const lines = [], lcols = []
    for (const o of data.objects) {
      const [cx, cy, cz] = o.center, [w, h, d] = o.size
      const c = [[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1], [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]]
        .map(([a, b, e]) => [cx + a * w / 2, cy + b * h / 2, cz + e * d / 2])
      const edges = [[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7]]
      const col = STATUS_COLOR[o.status] || [0.75, 0.75, 0.8]
      for (const [a, b] of edges) { lines.push(...c[a], ...c[b]); lcols.push(...col, ...col) }
    }
    lineCount = lines.length / 3
    // Where the camera looked: a small pyramid per view, the current one bright.
    const cl = [], cc = []
    for (const v of data.views || []) {
      const col = v.current ? [1, 1, 1] : [0.42, 0.45, 0.6]
      const c = v.corners
      for (const k of [0, 1, 2, 3]) { cl.push(0, 0, 0, ...c[k], ...c[k], ...c[(k + 1) % 4]); cc.push(...col, ...col, ...col, ...col) }
    }
    camCount = cl.length / 3
    camBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, camBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(cl), gl.STATIC_DRAW)
    camColBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, camColBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(cc), gl.STATIC_DRAW)
    lineBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, lineBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(lines), gl.STATIC_DRAW)
    lineColBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, lineColBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(lcols), gl.STATIC_DRAW)
    labelsEl.replaceChildren(...(labelEls = data.objects.map(o => {
      const e = document.createElement('div')
      e.className = 'vs-r3-label'
      e.textContent = o.label
      e.title = `${o.label}: seen ${o.seen}×, ${o.status}${o.where ? ', ' + o.where : ''}`
      return e
    })))
    showStatus(data)
  }

  function showStatus(data) {
    const at = data.at ? new Date(data.at) : null
    statusEl.textContent = `${data.source} · ${data.objects.length} things placed · ${(pointCount / 1000).toFixed(0)}k points${at ? ' · last new view ' + at.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : ''}`
    elseEl.textContent = data.status === 'lost' ? ` ${data.detail}` : (data.detail || 'Turn the camera to map more of the room: each new direction is added.')
    if (data.status === 'lost') elseEl.prepend(window.lunaIcon.node('warn'))
    elseEl.classList.toggle('vs-r3-warn', data.status === 'lost')
  }

  function draw(now) {
    if (!running) return
    raf = requestAnimationFrame(draw)
    if (!scene || !root.isConnected) return
    const rect = canvas.getBoundingClientRect()
    const dpr = Math.min(devicePixelRatio || 1, 2)
    const W = Math.max(1, Math.round(rect.width * dpr)), H = Math.max(1, Math.round(rect.height * dpr))
    if (canvas.width !== W || canvas.height !== H) { canvas.width = W; canvas.height = H }
    const multi = (scene.views || []).length > 1
    if (spinToggle.checked && !dragging) {
      if (multi) yaw += 0.0025                                          // a slow orbit round the mapped room
      else yaw = 0.5 * Math.sin(now / 4000)                             // one view: a gentle look around, never behind
    }
    const eye = [target[0] + dist * Math.sin(yaw) * Math.cos(pitch), target[1] + dist * Math.sin(-pitch),
                 target[2] + dist * Math.cos(yaw) * Math.cos(pitch)]
    const mvp = mul(perspective(1.05, W / H, 0.05, 50), lookAt(eye, target, [0, 1, 0]))
    gl.viewport(0, 0, W, H)
    gl.clearColor(0.035, 0.035, 0.05, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
    gl.enable(gl.DEPTH_TEST)
    gl.useProgram(prog)
    gl.uniformMatrix4fv(loc.mvp, false, new Float32Array(mvp))
    gl.uniform1f(loc.size, 7.0 * dpr)
    const bind = (buf, at) => { gl.bindBuffer(gl.ARRAY_BUFFER, buf); gl.enableVertexAttribArray(at); gl.vertexAttribPointer(at, 3, gl.FLOAT, false, 0, 0) }
    bind(pointBuf, loc.pos); bind(colorBuf, loc.col)
    gl.drawArrays(gl.POINTS, 0, pointCount)
    const showBoxes = boxesToggle.checked
    if (showBoxes && lineCount) { bind(lineBuf, loc.pos); bind(lineColBuf, loc.col); gl.drawArrays(gl.LINES, 0, lineCount) }
    if (camCount) { bind(camBuf, loc.pos); bind(camColBuf, loc.col); gl.drawArrays(gl.LINES, 0, camCount) }
    scene.objects.forEach((o, i) => {
      const e = labelEls[i]
      const p = showBoxes && project(mvp, [o.center[0], o.center[1] + o.size[1] / 2, o.center[2]])
      if (!p || p[0] < 0 || p[0] > 1 || p[1] < 0 || p[1] > 1) { e.hidden = true; return }
      e.hidden = false
      e.style.transform = `translate(${p[0] * rect.width}px, ${p[1] * rect.height}px) translate(-50%, -110%)`
    })
  }

  async function load(fresh = false, quiet = false) {
    if (!gl) { statusEl.textContent = 'WebGL is off in this browser: the 3D view needs it.'; return }
    if (!quiet) statusEl.textContent = fresh ? 'Mapping this view (depth model, a few seconds)…' : 'Building the 3D room…'
    try {
      const r = await fetch(`${API}/api/vision/scene3d${fresh ? '?fresh=true' : ''}`)
      const data = await r.json()
      if (data.error) { if (!quiet || !scene) statusEl.textContent = data.error; return }
      const key = JSON.stringify((data.views || []).map(v => [v.id, v.at, v.current])) + data.objects.length
      if (key !== sceneKey || !scene) { upload(data); sceneKey = key } else showStatus(data)
    } catch (e) {
      if (!quiet) statusEl.textContent = `Couldn’t build the 3D room: ${e.message}`
    }
  }

  canvas.addEventListener('pointerdown', e => { dragging = { x: e.clientX, y: e.clientY, yaw, pitch }; canvas.setPointerCapture(e.pointerId) })
  canvas.addEventListener('pointermove', e => {
    if (!dragging) return
    yaw = dragging.yaw - (e.clientX - dragging.x) * 0.006
    pitch = Math.max(-1.2, Math.min(1.2, dragging.pitch + (e.clientY - dragging.y) * 0.006))
  })
  canvas.addEventListener('pointerup', () => { dragging = null })
  canvas.addEventListener('wheel', e => { e.preventDefault(); dist = Math.max(0.3, Math.min(home * 4, dist * Math.exp(e.deltaY * 0.001))) }, { passive: false })
  canvas.addEventListener('dblclick', () => { yaw = 0; pitch = -0.08; dist = home })
  root.querySelector('[data-act="rebuild"]').addEventListener('click', () => load(true))
  root.querySelector('[data-act="reset"]').addEventListener('click', async () => {
    try { await fetch(`${API}/api/vision/scene3d/reset`, { method: 'POST' }) } catch { /* shown on the next load */ }
    scene = null; sceneKey = ''; labelsEl.replaceChildren()
    statusEl.textContent = 'Map cleared: it starts again from the camera in a few seconds…'
    setTimeout(() => load(), 6000)
  })

  window.lunaRoom3D = {
    element: root,
    start() {
      if (running) return
      running = true
      if (!scene) load()
      raf = requestAnimationFrame(draw)
      clearInterval(pollTimer)
      pollTimer = setInterval(() => load(false, true), 15000)      // new views appear as the camera turns
    },
    stop() { running = false; cancelAnimationFrame(raf); clearInterval(pollTimer) },
  }
})()
