/**
 * Visual intelligence → Stats: a full page (not an overlay on the camera) that
 * shows how the app works, live, while the camera keeps running underneath:
 *
 *   - a small live preview of the camera,
 *   - a flow diagram of every step from camera and microphone to memory and
 *     Luna's voice, with live rates and timings on the arrows,
 *   - the models, what each does and where it runs,
 *   - the exact context that goes with a question,
 *   - every memory: people, things in the room and their events, presence,
 *     body time and sleep, live tracks, what the awareness rules last said.
 *
 * Data: GET /api/vision/stats every 2 s plus live numbers from vision.js
 * (window.lunaVisionLive / lunaVisionContext).
 */
'use strict'

;(function () {
  const API = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
  const $ = id => document.getElementById(id)
  const page = $('vi-stats')
  if (!page) return
  const body = $('vi-stats-body')
  const preview = $('vi-stats-preview')
  let timer = null, previewRaf = 0, lastPreview = 0, contextAt = 0, context = []

  // ── Thermal map: where you spend time / where you move, over a still of the camera view ──
  // Kept as one persistent element (the rest of the page is re-rendered every 2 s).
  const thermal = document.createElement('div')
  thermal.className = 'vs-thermal'
  thermal.innerHTML = `<div class="vs-thermal-tabs" role="tablist">
      <button type="button" class="is-on" data-layer="presence" role="tab">Time spent</button>
      <button type="button" data-layer="motion" role="tab">Movement</button>
      <label class="vs-thermal-toggle"><input type="checkbox" data-show="memory" checked> Room memory</label>
      <label class="vs-thermal-toggle vs-thermal-toggle-2"><input type="checkbox" data-show="live" checked> Live labels + trails</label></div>
    <div class="vs-thermal-stage">
      <canvas width="640" height="360" aria-label="Thermal map over the camera view"></canvas>
      <canvas class="vs-thermal-live" width="1280" height="720" aria-label="Tracked objects and their paths"></canvas>
    </div>
    <div class="vs-thermal-scale"><span>less</span><i></i><span>more</span><span class="vs-thermal-count"></span></div>
    <div class="vs-thermal-verify"></div>`
  const thermalCanvas = thermal.querySelector('canvas')
  const liveCanvas = thermal.querySelector('.vs-thermal-live')
  const liveToggle = thermal.querySelector('[data-show="live"]')
  const memoryToggle = thermal.querySelector('[data-show="memory"]')
  const verifyInfo = thermal.querySelector('.vs-thermal-verify')

  // ── Live layer: a point per tracked object (and per body) with its label and a trail of the last 20 s ──
  const TRAIL_MS = 20000
  const trails = new Map()        // id → { label, points: [{x, y, t}], occluded, held, kind }
  let liveRaf = 0, lastLive = 0, serverTracks = [], remembered = [], removedEvents = 0

  // Normalized video coords → map pixels (the still is the video cropped to 16:9 with object-fit: cover).
  function toMap(x, y, video, W, H) {
    const vw = video.videoWidth, vh = video.videoHeight
    const scale = Math.max(W / vw, H / vh)
    return [(W - vw * scale) / 2 + x * vw * scale, (H - vh * scale) / 2 + y * vh * scale]
  }

  // Between server fetches, add the live body point to the grid so the map moves in real time.
  function bumpHeat(p, prev) {
    if (!heat || !(p.x >= 0 && p.x < 1 && p.y >= 0 && p.y < 1)) return
    const r = Math.floor(p.y * heat.height), c = Math.floor(p.x * heat.width)
    heat.presence[r][c] += 0.5
    if (prev) {
      const d = Math.hypot(prev.x - p.x, prev.y - p.y)
      if (d > 0.01) heat.motion[r][c] += Math.min(d * 20, 1)
    }
  }

  function sampleLive(now) {
    const live = window.lunaVisionLive?.()
    if (!live?.video?.videoWidth) return null
    const seen = new Set()
    const add = (id, kind, label, x, y, extra = {}) => {
      seen.add(id)
      let tr = trails.get(id)
      if (!tr) trails.set(id, tr = { points: [] })
      Object.assign(tr, { kind, label, occluded: false, held: false, ...extra, lastSeen: now })
      const last = tr.points[tr.points.length - 1]
      if (!last || Math.hypot(last.x - x, last.y - y) > 0.002 || now - last.t > 1000) tr.points.push({ x, y, t: now })
    }
    // Labels pause while Luna thinks or speaks; the server still knows where its tracks were.
    const objs = live.objects?.length ? live.objects : serverTracks
    for (const o of objs) {
      if (!o.box) continue
      add(`o${o.id}`, 'object', o.label, (o.box[0] + o.box[2]) / 2, (o.box[1] + o.box[3]) / 2,
        { occluded: o.occluded, held: o.tracker === 'in hand' })
    }
    ;(live.bodyPoints || []).forEach((p, i) => {
      const name = i === 0 ? live.faces?.find(f => f.name)?.name : null     // one body is tracked; faces aren't paired to it
      const who = `${name || (i === 0 ? 'you' : 'person')}${i === 0 && live.bodyState ? ` · ${live.bodyState}` : ''}`
      const prev = trails.get(`b${i}`)?.points.at(-1)
      add(`b${i}`, 'body', who, p.x, p.y)
      bumpHeat(p, prev)
    })
    for (const [id, tr] of trails) {
      tr.points = tr.points.filter(p => now - p.t < TRAIL_MS)
      tr.gone = !seen.has(id)
      if (!tr.points.length) trails.delete(id)
    }
    return live.video
  }

  // Room memory: where each remembered thing was last seen — a hollow diamond, fading with age.
  // Things the camera is tracking right now are drawn by the live layer instead.
  // Verified there = green (filled) · not checked yet = amber · looks like something else = orange · missed a check = red cross
  // (things verified gone are removed from memory, so they aren't drawn)
  const MEMORY_COLORS = { here: '#7dffa8', unverified: '#ffd28a', other: '#ffa04d', missing: '#ff6b6b' }

  function drawMemory(ctx, video, W, H) {
    const live = new Set([...trails.values()].filter(t => t.kind === 'object' && !t.gone).map(t => t.label.toLowerCase()))
    ctx.font = '500 17px Inter, system-ui, sans-serif'
    const placed = []
    for (const o of remembered) {
      if (!o.box || o.view || live.has(o.label.toLowerCase())) continue   // off screen / place unknown since the camera moved
      const [x, y] = toMap((o.box[0] + o.box[2]) / 2, (o.box[1] + o.box[3]) / 2, video, W, H)
      const age = o.minutes_ago ?? 0
      const alpha = o.status === 'here' ? 1 : age < 5 ? 0.95 : age < 60 ? 0.75 : age < 24 * 60 ? 0.55 : 0.35
      const color = MEMORY_COLORS[o.status] || MEMORY_COLORS.unverified
      ctx.globalAlpha = alpha
      ctx.strokeStyle = color; ctx.fillStyle = color; ctx.lineWidth = 2.5
      ctx.beginPath(); ctx.moveTo(x, y - 9); ctx.lineTo(x + 9, y); ctx.lineTo(x, y + 9); ctx.lineTo(x - 9, y); ctx.closePath()
      if (o.status === 'here') ctx.fill(); else ctx.stroke()
      if (o.status === 'missing') { ctx.beginPath(); ctx.moveTo(x - 6, y - 6); ctx.lineTo(x + 6, y + 6); ctx.moveTo(x + 6, y - 6); ctx.lineTo(x - 6, y + 6); ctx.stroke() }
      // Skip a label that would sit on top of another; the diamond still shows.
      if (!placed.some(([px, py]) => Math.abs(px - x) < 90 && Math.abs(py - y) < 22)) {
        placed.push([x, y])
        const mark = o.status === 'other' ? '? ' : ''   // the diamond already shows here (filled) and missing (crossed)
        const text = `${mark}${o.label}${o.status === 'other' && o.seen_as ? ` (looks like ${o.seen_as})` : ''} · ${age < 1 ? 'now' : age < 60 ? `${Math.round(age)}m` : age < 1440 ? `${Math.round(age / 60)}h` : `${Math.round(age / 1440)}d`}`
        const tw = ctx.measureText(text).width
        const lx = Math.min(Math.max(x + 12, 4), W - tw - 10), ly = Math.max(y + 6, 22)
        ctx.fillStyle = 'rgba(0,0,0,.55)'; ctx.fillRect(lx - 4, ly - 17, tw + 8, 23)
        ctx.fillStyle = color; ctx.fillText(text, lx, ly)
      }
    }
    ctx.globalAlpha = 1
    const last = window.lunaVisionLive?.().lastVerified
    if (last?.box && Date.now() - last.at < 6000) {
      const [x, y] = toMap((last.box[0] + last.box[2]) / 2, (last.box[1] + last.box[3]) / 2, video, W, H)
      const r = 16 + ((Date.now() - last.at) / 6000) * 30
      ctx.globalAlpha = 1 - (Date.now() - last.at) / 6000
      ctx.strokeStyle = last.verdict === 'yes' ? MEMORY_COLORS.here : last.verdict === 'no' ? MEMORY_COLORS.missing : '#fff'
      ctx.lineWidth = 3
      ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.stroke()
      ctx.globalAlpha = 1
    }
    const removed = removedEvents
    const counts = remembered.reduce((c, o) => { const k = o.view ? `view_${o.view}` : o.status || 'unverified'; c[k] = (c[k] || 0) + 1; return c }, {})
    const off = (counts.view_out ? ` · out of view ${counts.view_out}` : '') + (counts.view_unplaced ? ` · to re-find after the camera moved ${counts.view_unplaced}` : '')
    verifyInfo.textContent = remembered.length
      ? `checked there ${counts.here || 0} · missed a check ${counts.missing || 0} · looks different ${counts.other || 0} · not checked yet ${counts.unverified || 0} · removed ${removed}${off}`
        + (last ? ` · last: ${last.label} → ${last.verdict}${last.is_actually ? ` (${last.is_actually})` : ''}` : '')
      : ''
  }

  function drawLive(now) {
    if (page.hidden) return
    liveRaf = requestAnimationFrame(drawLive)
    if (now - lastLive < 100) return          // 10 fps is plenty for a map
    lastLive = now
    const ctx = liveCanvas.getContext('2d')
    const W = liveCanvas.width, H = liveCanvas.height
    ctx.clearRect(0, 0, W, H)
    const video = sampleLive(now)
    drawThermal()
    if (!video) return
    if (memoryToggle.checked) drawMemory(ctx, video, W, H)
    if (!liveToggle.checked) return
    ctx.lineCap = 'round'; ctx.lineJoin = 'round'
    ctx.font = '600 22px Inter, system-ui, sans-serif'
    for (const tr of trails.values()) {
      const body = tr.kind === 'body'
      const color = body ? '120, 220, 255' : '255, 255, 255'
      const pts = tr.points.map(p => toMap(p.x, p.y, video, W, H))
      // trail: older segments fade out
      for (let i = 1; i < pts.length; i++) {
        const age = (now - tr.points[i].t) / TRAIL_MS
        ctx.strokeStyle = `rgba(${color}, ${(1 - age) * 0.85})`
        ctx.lineWidth = body ? 5 : 3
        ctx.beginPath(); ctx.moveTo(...pts[i - 1]); ctx.lineTo(...pts[i]); ctx.stroke()
      }
      const [x, y] = pts[pts.length - 1]
      const faded = tr.gone || tr.occluded
      ctx.globalAlpha = tr.gone ? 0.35 : 1
      ctx.beginPath(); ctx.arc(x, y, body ? 11 : 8, 0, Math.PI * 2)
      if (faded) { ctx.setLineDash([4, 4]); ctx.lineWidth = 3; ctx.strokeStyle = `rgb(${color})`; ctx.stroke(); ctx.setLineDash([]) }
      else { ctx.fillStyle = `rgb(${color})`; ctx.fill(); ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(0,0,0,.6)'; ctx.stroke() }
      const text = tr.label + (tr.held ? ' · in hand' : tr.gone ? ' · gone' : tr.occluded ? ' · hidden' : '')
      const tw = ctx.measureText(text).width
      const lx = Math.min(Math.max(x + 14, 4), W - tw - 16), ly = Math.max(y - 14, 30)
      ctx.fillStyle = 'rgba(0,0,0,.65)'
      ctx.fillRect(lx - 6, ly - 24, tw + 12, 32)
      ctx.fillStyle = `rgb(${color})`
      ctx.fillText(text, lx, ly)
      ctx.globalAlpha = 1
    }
  }
  let layer = 'presence', heat = null, heatAt = 0, still = null
  thermal.querySelectorAll('[data-layer]').forEach(btn => btn.addEventListener('click', () => {
    layer = btn.dataset.layer
    thermal.querySelectorAll('[data-layer]').forEach(b => b.classList.toggle('is-on', b === btn))
    drawThermal()
  }))

  // magma-like palette: dark → purple → red → orange → pale yellow
  const STOPS = [[0, [0, 0, 4]], [0.25, [59, 15, 112]], [0.5, [140, 41, 129]], [0.7, [222, 73, 104]], [0.85, [254, 159, 109]], [1, [252, 253, 191]]]
  function heatColor(v) {
    for (let i = 1; i < STOPS.length; i++) {
      if (v <= STOPS[i][0]) {
        const [p0, c0] = STOPS[i - 1], [p1, c1] = STOPS[i]
        const f = (v - p0) / (p1 - p0)
        return c0.map((c, k) => Math.round(c + (c1[k] - c) * f))
      }
    }
    return STOPS[STOPS.length - 1][1]
  }

  function grabStill() {
    const video = window.lunaVisionLive?.().video
    if (!video?.videoWidth) return
    const c = document.createElement('canvas')
    c.width = 640; c.height = 360
    const ctx = c.getContext('2d')
    const scale = Math.max(640 / video.videoWidth, 360 / video.videoHeight)
    ctx.filter = 'grayscale(1) brightness(.55)'
    ctx.drawImage(video, (640 - video.videoWidth * scale) / 2, (360 - video.videoHeight * scale) / 2, video.videoWidth * scale, video.videoHeight * scale)
    still = c
  }

  function drawThermal() {
    const ctx = thermalCanvas.getContext('2d')
    ctx.clearRect(0, 0, 640, 360)
    const video = window.lunaVisionLive?.().video
    if (video?.videoWidth) {
      const scale = Math.max(640 / video.videoWidth, 360 / video.videoHeight)
      ctx.filter = 'grayscale(1) brightness(.55)'
      ctx.drawImage(video, (640 - video.videoWidth * scale) / 2, (360 - video.videoHeight * scale) / 2, video.videoWidth * scale, video.videoHeight * scale)
      ctx.filter = 'none'
    } else if (still) ctx.drawImage(still, 0, 0)
    if (!heat) return
    const grid = heat[layer], w = heat.width, h = heat.height
    let max = 0
    for (const row of grid) for (const v of row) max = Math.max(max, v)
    thermal.querySelector('.vs-thermal-count').textContent = max ? `· ${heat.samples} samples` : '· no data yet'
    if (!max) return
    const small = document.createElement('canvas')
    small.width = w; small.height = h
    const sctx = small.getContext('2d')
    const img = sctx.createImageData(w, h)
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      const v = grid[y][x] > 0 ? Math.log1p(grid[y][x]) / Math.log1p(max) : 0   // log: a little time still shows
      const [r, g, b] = heatColor(v)
      const i = (y * w + x) * 4
      img.data[i] = r; img.data[i + 1] = g; img.data[i + 2] = b; img.data[i + 3] = v > 0 ? Math.round(80 + v * 150) : 0
    }
    sctx.putImageData(img, 0, 0)
    ctx.imageSmoothingEnabled = true
    ctx.imageSmoothingQuality = 'high'
    ctx.filter = 'blur(10px)'
    ctx.drawImage(small, 0, 0, 640, 360)
    ctx.filter = 'none'
  }

  async function refreshThermal() {
    if (Date.now() - heatAt < 1500) return      // the server grid is tiny; poll it often
    heatAt = Date.now()
    try {
      heat = await fetch(`${API}/api/vision/heatmap`).then(r => r.json())
      grabStill()
      drawThermal()
    } catch {
      // next time
    }
  }

  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
  const ago = iso => {
    if (!iso) return '—'
    const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
    return s < 60 ? `${Math.round(s)}s ago` : s < 3600 ? `${Math.round(s / 60)}m ago` : `${(s / 3600).toFixed(1)}h ago`
  }
  const clock = iso => (iso ? new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '—')
  const mins = m => (m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}m`)
  const ms = m => (m?.last_ms != null ? `${m.last_ms < 1000 ? Math.round(m.last_ms) + ' ms' : (m.last_ms / 1000).toFixed(1) + ' s'}` : '—')
  const fresh = m => m?.last_at && Date.now() - new Date(m.last_at).getTime() < 8000

  // ── Flow diagram ──
  const W = 170, H = 54
  const NODES = {
    cam: [20, 40, 'Camera', 'webcam frames'], mic: [20, 330, 'Microphone', 'your voice'],
    pose: [230, 0, 'Pose', 'MediaPipe · browser'], trk: [230, 80, 'Object trackers', 'NCC · browser'],
    faces: [230, 160, 'Faces', 'YuNet + SFace · server CPU'], vlm: [230, 240, 'Object labels', 'qwen2.5vl · PC GPU'],
    stt: [230, 330, 'Speech to text', 'Whisper · server'],
    body: [470, 0, 'Body state', 'posture · stillness · sleep'], tracks: [470, 120, 'Object tracks', 'vote · confirm · hold'],
    presence: [470, 220, 'Presence', 'arrive / leave'], ctx: [470, 330, 'Context', 'notes with each question'],
    timeline: [710, 0, 'Timeline + sleep', 'memory'], room: [710, 90, 'Room memory', 'things · places · events'],
    people: [710, 180, 'People', 'memory'], rules: [710, 270, 'Awareness rules', 'speak up unprompted'],
    chat: [950, 200, 'Chat model', 'PC GPU'], tts: [950, 300, 'Voice', 'text to speech'], hud: [950, 40, 'HUD', 'boxes · skeleton · faces'],
  }
  const EDGES = [
    ['cam', 'pose', 'pose'], ['cam', 'trk', 'trackers'], ['cam', 'faces', 'faces'], ['cam', 'vlm', 'detect'],
    ['pose', 'body', 'body'], ['trk', 'body', 'body'], ['vlm', 'tracks', 'detect'], ['tracks', 'trk', 'detect'],
    ['faces', 'people', 'faces'], ['faces', 'presence', 'faces'], ['body', 'timeline', 'body'], ['tracks', 'room', 'detect'],
    ['body', 'room', 'body'], ['presence', 'rules', 'awareness'], ['timeline', 'rules', 'awareness'], ['people', 'rules', 'awareness'],
    ['room', 'rules', 'awareness'], ['rules', 'tts', 'awareness'], ['mic', 'stt', 'stt'], ['stt', 'ctx', 'stt'],
    ['room', 'ctx', null], ['people', 'ctx', null], ['timeline', 'ctx', null], ['ctx', 'chat', 'chat'], ['chat', 'tts', 'chat'],
    ['pose', 'hud', 'pose'], ['trk', 'hud', 'trackers'], ['people', 'hud', 'faces'],
  ]

  function edgePath(a, b) {
    const [ax, ay] = NODES[a], [bx, by] = NODES[b]
    let x1, y1, x2, y2
    if (bx > ax) { x1 = ax + W; y1 = ay + H / 2; x2 = bx; y2 = by + H / 2 }
    else if (bx < ax) { x1 = ax; y1 = ay + H / 2; x2 = bx + W; y2 = by + H / 2 }
    else { x1 = ax + W / 2; y1 = ay + (by > ay ? H : 0); x2 = bx + W / 2; y2 = by + (by > ay ? 0 : H) }
    const dx = Math.max(40, Math.abs(x2 - x1) / 2)
    return bx === ax ? `M${x1},${y1} L${x2},${y2}` : `M${x1},${y1} C${x1 + (bx > ax ? dx : -dx)},${y1} ${x2 - (bx > ax ? dx : -dx)},${y2} ${x2},${y2}`
  }

  function flow(metrics, live) {
    const liveKey = k => k === 'pose' ? live.poseFps > 0 : k === 'trackers' ? live.trackers > 0 : fresh(metrics[k])
    const label = {
      detect: `every 4 s · ${ms(metrics.detect)}`, faces: `${ms(metrics.faces)}`, body: `2/s · ${ms(metrics.body)}`,
      awareness: 'every 4 s', pose: `${live.poseFps} fps`, trackers: `${live.trackers} tracked`,
    }
    const labelled = new Set()
    const edges = EDGES.map(([a, b, k]) => {
      const on = k && liveKey(k)
      let text = ''
      if (k && label[k] && !labelled.has(`${a}${k}`) && ['cam', 'pose', 'body', 'rules'].includes(a)) {
        labelled.add(`${a}${k}`)
        const [ax, ay] = NODES[a], [bx, by] = NODES[b]
        text = `<text class="vs-edge-label" x="${(ax + W + bx) / 2}" y="${(ay + by + H) / 2 - 4}">${esc(label[k])}</text>`
      }
      return `<path class="vs-edge${on ? ' is-live' : ''}" d="${edgePath(a, b)}"/>${text}`
    }).join('')
    const active = {
      pose: live.poseFps > 0, trk: live.trackers > 0, faces: fresh(metrics.faces), vlm: fresh(metrics.detect), body: fresh(metrics.body),
      tracks: fresh(metrics.detect), presence: fresh(metrics.faces), rules: fresh(metrics.awareness), cam: live.open, hud: live.open,
    }
    const nodes = Object.entries(NODES).map(([id, [x, y, title, sub]]) =>
      `<g class="vs-node${active[id] ? ' is-live' : ''}" transform="translate(${x},${y})">
        <rect width="${W}" height="${H}" rx="8"/><text x="12" y="22" class="vs-node-title">${esc(title)}</text>
        <text x="12" y="40" class="vs-node-sub">${esc(sub)}</text></g>`).join('')
    return `<svg class="vs-flow" viewBox="0 -10 1140 410" role="img" aria-label="How data flows through Visual intelligence">
      <defs><marker id="vs-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>${edges}${nodes}</svg>`
  }

  // ── Sections ──
  function section(title, inner, note = '') {
    return `<section class="vs-card"><h2>${esc(title)}${note ? ` <small>${esc(note)}</small>` : ''}</h2>${inner}</section>`
  }

  function table(head, rows) {
    if (!rows.length) return '<p class="vs-empty">Nothing yet.</p>'
    return `<table><thead><tr>${head.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead>
      <tbody>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table>`
  }

  // ── My day: half-hour slots, what you were doing (server/services/activity/day_log.py) ──
  let day = null, dayAt = 0
  const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  const DAY_KIND = [[/^(Bath|Shower|Bathroom|Brushing teeth)$/, 'trip'], [/^(Asleep|In bed)$/, 'sleep'],
    [/^On a call$/, 'call'], [/^On the PC/, 'pc'], [/^Out of the room$/, 'away']]
  const dayKind = what => (DAY_KIND.find(([re]) => re.test(what)) || [null, 'body'])[1]

  async function refreshDay() {
    if (Date.now() - dayAt < 30000) return
    dayAt = Date.now()
    try {
      const res = await fetch(`${API}/api/vision/day?tz=${encodeURIComponent(TZ)}`)
      if (res.ok) day = await res.json()
    } catch {
      // next time
    }
  }

  function dayTable(d) {
    if (!d) return '<p class="vs-empty">Loading…</p>'
    const rows = d.slots.filter(s => s.doing.length || s.music.length || s.activities.length).slice().reverse()
    if (!rows.length) return '<p class="vs-empty">Nothing tracked today yet.</p>'
    const totals = d.totals.slice(0, 6).map(t => `<span class="vs-day-chip vs-day-${dayKind(t.what)}">${esc(t.what)} <b>${mins(t.minutes)}</b></span>`).join('')
    return `<p class="vs-day-totals">${totals}</p>` + table(['Time', 'What you did', 'Also'], rows.map(s => [
      `<span class="vs-mono">${clock(s.start)}–${clock(s.end)}</span>`,
      s.doing.length ? s.doing.map(x => `<span class="vs-day-chip vs-day-${dayKind(x.what)}">${esc(x.what)} <b>${mins(x.minutes)}</b></span>`).join(' ')
        : '<span class="vs-dim">not tracked</span>',
      [...s.music.map(t => `${window.lunaIcon('music')} ${esc(t)}`), ...s.activities.map(a => esc(a))].join('<br>') || '<span class="vs-dim">—</span>',
    ]))
  }

  function render(stats, live) {
    const m = stats.memory, metrics = stats.metrics || {}
    const liveTiming = id => id === 'pose' ? `${live.poseFps} fps · ${live.bodies} bod${live.bodies === 1 ? 'y' : 'ies'}`
      : id === 'trackers' ? `${live.trackers} objects` : metrics[id] ? `${ms(metrics[id])} last · ${Math.round(metrics[id].avg_ms)} ms avg · ${metrics[id].count}×` : '—'
    const models = table(['Model', 'Does', 'Runs on', 'Live'], stats.models.map(x => [
      `<b>${esc(x.name)}</b>`, esc(x.role), esc(x.where), `<span class="vs-mono">${esc(liveTiming(x.metric))}</span>`]))

    const ctx = context.map(([k, v]) => `<div class="vs-ctx"><span>${esc(k)}</span><pre>${esc(v)}</pre></div>`).join('')

    const minutes = m.body?.minutes || {}
    const total = Math.max(1, Object.values(minutes).reduce((a, b) => a + b, 0))
    const bars = ['sitting', 'standing', 'present', 'lying', 'in_bed', 'sleeping', 'away'].filter(k => minutes[k])
      .map(k => `<div class="vs-bar"><span>${k}</span><i style="width:${(minutes[k] / total * 100).toFixed(1)}%" class="vs-${k}"></i><b>${mins(minutes[k])}</b></div>`).join('')
    const sleep = m.body?.last_sleep ? `Last sleep: ${clock(m.body.last_sleep.start)}–${clock(m.body.last_sleep.end)} (${mins(m.body.last_sleep.minutes)})` : 'No sleep recorded by the camera yet.'
    const bodyNow = `<p class="vs-big">${esc(m.body_now?.state || '—')}${m.body_now?.seat ? ` · on the ${esc(m.body_now.seat)}` : ''} <small>since ${clock(m.body_now?.since)}</small></p>`

    const people = (m.people || []).length ? `<div class="vs-people">${m.people.map(p => `
      <figure><img src="${API}/api/vision/people/${encodeURIComponent(p.id)}/photo" alt="" loading="lazy">
      <figcaption><b>${esc(p.label)}${p.owner || p.name === stats.owner ? ' · you' : ''}</b><small>seen ${p.seen}× · ${ago(p.last_seen)}${
        (() => { const v = (m.face_views || []).find(x => x.name === p.name); return v ? ` · ${v.views}/${v.max_views} views, variety ${Math.round(v.variety * 100)}%` : '' })()
      }</small></figcaption></figure>`).join('')}</div>`
      : '<p class="vs-empty">No faces yet.</p>'

    const room = table(['Thing', 'Where', 'Last seen', 'Seen'], (m.room?.objects || []).slice(0, 40).map(o =>
      [esc(o.label), esc(o.where), esc(ago(o.last_seen)), String(o.seen)]))
    const verbs = { touch: 'touched', sit: 'sat on', pick_up: 'picked up', stand_up: 'got up from' }
    const events = table(['When', 'What'], (m.room?.events || []).slice(0, 25).map(e => [clock(e.at),
      e.kind === 'moved' ? `<b>${esc(e.label)}</b> moved: ${esc(e.from)} → ${esc(e.to)}` :
      e.kind === 'relabeled' ? `corrected: ${esc(e.from_label)} → <b>${esc(e.label)}</b>` : `${verbs[e.kind] || esc(e.kind)} <b>${esc(e.label)}</b>${e.where ? ` (${esc(e.where)})` : ''}`]))
    const tracks = table(['Object', 'Name votes', 'Seen', 'Tracker', 'State'], live.objects.map(o => {
      const server = (m.tracks || []).find(t => t.id === o.id)
      return [esc(o.label), `${Math.round((o.confidence ?? server?.confidence ?? 0) * 100)}%`, String(server?.hits ?? '—'),
        o.tracker == null ? '—' : `<span class="vs-mono">${o.tracker}</span>`, o.occluded ? '<i class="vs-dim">remembered</i>' : 'in view']
    }))
    const presence = m.presence || {}
    const sessions = table(['From', 'To', 'Length'], (presence.recent || []).slice().reverse().map(s =>
      [clock(s.start), s.end ? clock(s.end) : '<b>now</b>', mins(Math.round(s.seconds / 60))]))
    const myDay = dayTable(day)
    const bodyEvents = table(['When', 'Event'], (m.body_events || []).map(e => [clock(e.at),
      e.kind === 'state' ? `${esc(e.from)} → <b>${esc(e.to)}</b>${e.slept_minutes ? ` (slept ${mins(e.slept_minutes)})` : ''}` : `${esc(e.kind)} ${esc(e.label || e.minutes || '')}`]))
    const said = table(['Rule', 'Last fired'], Object.entries(m.awareness_last || {}).map(([k, v]) => [esc(k), esc(ago(v))]))
    const media = m.media ? `<p>${window.lunaIcon(m.media.is_playing ? 'play' : 'pause')} <b>${esc(m.media.title)}</b> · ${esc(m.media.artist)}</p>` : '<p class="vs-empty">Nothing playing.</p>'
    const files = table(['File (server data folder)', 'Size'], Object.entries(stats.files || {}).map(([k, v]) => [esc(k), v == null ? '—' : `${(v / 1024).toFixed(1)} KB`]))
    const faces = live.faces.length ? live.faces.map(f => `${esc(f.label)} <small class="vs-dim">${Math.round(f.similarity * 100)}% match${f.anchored ? ' · head-tracked' : ''}</small>`).join('<br>') : '<span class="vs-empty">No faces in view.</span>'

    body.innerHTML = `
      ${section('My day', myDay, day ? `${day.tracked_minutes ? mins(day.tracked_minutes) + ' tracked today' : 'nothing tracked yet'} · half-hour slots, newest first` : 'loading…')}
      ${section('How the data flows', flow(metrics, live), 'live: glowing steps ran in the last few seconds')}
      <div class="vs-grid">
        ${section('Models', models)}
        ${section('Right now', `${bodyNow}<p>${faces}</p><p class="vs-dim">Phase: ${esc(live.phase || '—')} · labels ${live.labelsOn ? 'on' : 'off'} · body ${live.poseOn ? 'on' : 'off'}${live.leavingSaidAt ? ` · said heading out ${ago(new Date(live.leavingSaidAt).toISOString())}` : ''}</p>${media}`)}
      </div>
      ${section('What Luna gets with each question', ctx, 'exactly what is added to your words')}
      <div class="vs-grid">
        ${section('Time (last 24 h)', `${bars || '<p class="vs-empty">No time tracked yet.</p>'}<p>${esc(sleep)}</p>`)}
        ${section('Presence', sessions)}
      </div>
      ${section('3D room', '<div id="vs-room3d-slot"></div>', 'the camera view rebuilt in depth, with what Luna remembers placed in it')}
      ${section('Thermal map', '<div id="vs-thermal-slot"></div>', 'where you spend time and move, over the camera view (fades over a few days)')}
      ${section('People', people, 'faces grouped on the server; name them in the camera view')}
      <div class="vs-grid">
        ${section('Tracked now', tracks, 'detected every 4 s, tracked in between')}
        ${section('Room memory', room, `${(m.room?.objects || []).length} things · ${m.room?.on_probation || 0} on probation`)}
      </div>
      <div class="vs-grid">
        ${section('Room events', events)}
        ${section('Body events', bodyEvents)}
      </div>
      <div class="vs-grid">
        ${section('Awareness: last said', said, 'cooldowns stop repeats')}
        ${section('Stored', files)}
      </div>`
  }

  async function refresh() {
    if (page.hidden) return
    const live = window.lunaVisionLive?.() || { objects: [], faces: [], poseFps: 0, trackers: 0, bodies: 0 }
    try {
      if (Date.now() - contextAt > 8000 && window.lunaVisionContext) {
        contextAt = Date.now()
        context = await window.lunaVisionContext()
      }
      const [stats] = await Promise.all([fetch(`${API}/api/vision/stats`).then(r => r.json()), refreshDay()])
      serverTracks = stats.memory?.tracks || []
      remembered = stats.memory?.room?.objects || []
      removedEvents = (stats.memory?.room?.events || []).filter(e => e.kind === 'missing').length
      render(stats, live)
      $('vs-thermal-slot')?.replaceWith(thermal)
      if (window.lunaRoom3D) { $('vs-room3d-slot')?.replaceWith(window.lunaRoom3D.element); window.lunaRoom3D.start() }
      refreshThermal()
    } catch (error) {
      body.innerHTML = `<p class="vs-empty">Couldn’t load stats: ${esc(error.message)}</p>`
    }
    timer = setTimeout(refresh, 2000)
  }

  function paintPreview(now) {
    if (page.hidden) return
    previewRaf = requestAnimationFrame(paintPreview)
    if (now - lastPreview < 100) return
    lastPreview = now
    const video = window.lunaVisionLive?.().video
    if (!video?.videoWidth) return
    const ctx = preview.getContext('2d')
    const scale = Math.max(preview.width / video.videoWidth, preview.height / video.videoHeight)
    const w = video.videoWidth * scale, h = video.videoHeight * scale
    ctx.drawImage(video, (preview.width - w) / 2, (preview.height - h) / 2, w, h)
  }

  function openStats() {
    page.hidden = false
    sessionStorage.setItem('luna.vision.stats', '1')
    heatAt = 0
    contextAt = 0
    body.innerHTML = '<p class="vs-empty">Loading…</p>'
    clearTimeout(timer)
    refresh()
    cancelAnimationFrame(previewRaf)
    previewRaf = requestAnimationFrame(paintPreview)
    cancelAnimationFrame(liveRaf)
    trails.clear()
    liveRaf = requestAnimationFrame(drawLive)
  }

  function closeStats() {
    page.hidden = true
    window.lunaRoom3D?.stop()
    sessionStorage.removeItem('luna.vision.stats')
    clearTimeout(timer)
    cancelAnimationFrame(previewRaf)
    cancelAnimationFrame(liveRaf)
  }

  $('vi-stats-btn')?.addEventListener('click', openStats)
  // Reopen after a refresh, once the camera view is back.
  if (sessionStorage.getItem('luna.vision.stats')) {
    const wait = setInterval(() => { if (window.lunaVisionLive?.().open) { clearInterval(wait); openStats() } }, 300)
    setTimeout(() => clearInterval(wait), 15000)
  }
  $('vi-stats-back')?.addEventListener('click', closeStats)
  $('vi-close')?.addEventListener('click', closeStats)
  window.addEventListener('keydown', e => { if (e.key === 'Escape' && !page.hidden) { e.stopPropagation(); closeStats() } }, true)
})()
