/**
 * Deskspace (Apps → Deskspace): a voice-first desk. Luna's sphere listens in the middle; what you ask for opens
 * as a glass widget on the page, not a separate page:
 *
 *   "pull up the latest news" / "tech news"        → News: today's headlines (GET /api/news), by topic
 *   "put the live news on" / "watch Sky News live" → Live: the channel's YouTube live stream, embedded
 *   "what music is playing" / "what's this song"   → Music: what Spotify is playing, with controls
 *   "pause" / "next song" / "previous" / "resume"  → controls the music (and shows it)
 *   "show my day" / "what did I do today"          → My day: what you did, half hour by half hour
 *   "where am I" / "coffee near me" / "directions to the airport by bike" / "uber to …" / "when should I leave"
 *                                                  → Map: an OpenStreetMap card with you, the places and the route
 *                                                    (server/services/location/geo.py answers; "show the map" opens it)
 *   "close the news" / "close everything"          → closes widgets
 *
 * As a dashboard on another screen (Luna opens it there: "put the dashboard on the left monitor"):
 *   #deskspace?show=news,music,day&ambient=1 → those widgets, kept fresh, no microphone (one listener is enough).
 *
 * Anything else goes to Luna as a normal question; the answer shows under the sphere and is spoken.
 * While the live video or music plays, only what starts or ends with "Luna" is acted on: otherwise Luna would
 * answer the newsreader. The same commands can be typed in the bar at the bottom.
 */
'use strict'

;(function () {
  // ── What was said → what to do (pure; tested in tests/renderer/deskspace.test.js) ──
  const WAKE_LEAD = /^\W*(?:hey\s+|ok(?:ay)?\s+)?(?:luna|lunar)\b[\s,.!?]*/i
  const WAKE_TAIL = /[\s,]+(?:luna|lunar)\W*$/i
  const CHANNELS = [
    ['abc', /\babc\b/i], ['sky', /\bsky\b/i], ['aljazeera', /\bal[\s-]?jazeera\b/i], ['nbc', /\bnbc\b/i],
    ['dw', /\b(?:dw|deutsche welle)\b/i], ['thanthi', /\b(?:thanthi|tamil)\b/i],
  ]
  const TOPICS = [
    ['tech', /\b(?:tech|technology)\b/i], ['business', /\b(?:business|markets?|finance)\b/i],
    ['sports', /\bsports?\b/i], ['world', /\b(?:world|international|global)\b/i], ['science', /\bscience\b/i],
    ['health', /\bhealth\b/i], ['entertainment', /\b(?:entertainment|celebrity|movies?)\b/i],
    ['us', /\b(?:u\.?s\.?|america|american|national)\b(?!\s*dollar)/i],
  ]
  const CLOSE = /\b(?:close|hide|dismiss|remove|get rid of|turn off|stop showing)\b/i
  const LIVE = /\blive\b|\bwatch\b.*\bnews\b|\bnews (?:channel|on tv)\b|\bput (?:the |some )?news on\b/i
  const NEWS = /\b(?:news|headlines?)\b/i
  const MUSIC_ASK = /\bwhat(?:'?s| is)? (?:this |the )?(?:song|music|track)\b|\bwhat(?:'?s| is) (?:playing|on)\b|\bnow playing\b|\b(?:which|what) song\b|\bsong is this\b|\bmusic (?:player|widget|controls)\b|\bshow (?:me )?(?:the )?(?:music|player|song)\b/i
  const PAUSE = /^(?:pause|stop)(?: (?:the )?(?:music|song|it))?$/i
  const RESUME = /^(?:resume|unpause|play|continue)(?: (?:the )?(?:music|song|it))?$/i
  const NEXT = /^(?:next|skip)(?: (?:song|track|one|this))?$|^(?:play )?(?:the )?next (?:song|track)$/i
  const MAP_OPEN = /^(?:show|open|pull up|bring up)?\s*(?:me\s+)?(?:the\s+|a\s+)?map$/i
  const GEO = /\bwhere am i\b|\bnear me\b|\bnearby\b|\bnearest\b|\bclosest\b|\bdirections\b|\bnavigate\b|\btake me to\b|\bhow (?:long|far)\b|\b(?:uber|lyft|taxi|cab)\b|\bwhen should i leave\b|\bon the map\b|\bthis is home\b|\bget to\b|\broute to\b|\breach\b|\bhow (?:to|do i|can i) (?:get|go)\b|\bway to\b/i
  const DAY = /\bmy day\b|\bwhat (?:did|have) i (?:do|done|been doing)\b.*\btoday\b|\btoday'?s timeline\b/i
  const PREV = /^(?:previous|prev|back|go back)(?: (?:song|track|one))?$|^(?:play )?(?:the )?(?:previous|last) (?:song|track)$/i

  function clean(text) {
    return String(text || '').replace(/[.!?]+$/, '').replace(/\s+/g, ' ').trim()
  }

  function addressed(text) {
    return WAKE_LEAD.test(text) || WAKE_TAIL.test(text)
  }

  function stripWake(text) {
    return String(text || '').replace(WAKE_LEAD, '').replace(WAKE_TAIL, '').trim()
  }

  /** {kind: 'news'|'live'|'music'|'control'|'close'|'chat', …} for what was said. */
  function parse(raw) {
    const text = clean(stripWake(raw))
    const lower = text.toLowerCase().replace(/^(?:can you |could you |please |hey )+/, '').replace(/ please$/, '')
    const pick = list => (list.find(([, re]) => re.test(text)) || [null])[0]
    // About the screens themselves ("news on the left monitor", "turn off the screens"): Luna's server does those.
    if (/\b(?:screens?|monitors?|displays?|tv|television)\b|\bfull[\s-]?screen\b/i.test(text)) return { kind: 'chat', text }
    if (CLOSE.test(text)) {
      const what = /\b(?:everything|all|widgets)\b/i.test(text) ? 'all'
        : /\b(?:live|video|tv|stream|youtube)\b/i.test(text) ? 'live'
          : NEWS.test(text) ? 'news' : /\b(?:music|player|song|spotify)\b/i.test(text) ? 'music'
            : /\bmap\b/i.test(text) ? 'map'
            : DAY.test(text) || /\bday\b/i.test(text) ? 'day' : null
      if (what) return { kind: 'close', what }
    }
    if (PAUSE.test(lower)) return { kind: 'control', action: 'pause' }
    if (RESUME.test(lower)) return { kind: 'control', action: 'resume' }
    if (NEXT.test(lower)) return { kind: 'control', action: 'next' }
    if (PREV.test(lower)) return { kind: 'control', action: 'prev' }
    if (MUSIC_ASK.test(text)) return { kind: 'music' }
    if (DAY.test(text)) return { kind: 'day' }
    const channel = pick(CHANNELS)
    if ((NEWS.test(text) || channel) && LIVE.test(text)) return { kind: 'live', channel: channel || 'abc' }
    if (NEWS.test(text) && /\b(?:pull up|show|get|open|latest|today'?s|top|what'?s|any|read|bring up|give me|headlines)\b/i.test(text))
      return { kind: 'news', topic: pick(TOPICS) || 'top' }
    if (/^(?:the )?(?:latest )?(?:\w+ )?news$/i.test(lower)) return { kind: 'news', topic: pick(TOPICS) || 'top' }
    if (MAP_OPEN.test(lower)) return { kind: 'map' }
    if (GEO.test(text)) return { kind: 'geo', text }       // the server decides; not travel after all → Luna
    return { kind: 'chat', text }
  }

  const intents = { parse, addressed, stripWake }
  if (typeof module !== 'undefined' && module.exports) { module.exports = intents; return }
  window.LunaDeskspace = intents

  // ── The page ──
  const API = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
  const $ = id => document.getElementById(id)
  const root = $('deskspace')
  if (!root) return
  const sphere = $('ds-sphere')
  const statusEl = $('ds-status')
  const heardEl = $('ds-heard')
  const replyEl = $('ds-reply')
  const board = $('ds-board')
  const form = $('ds-form')
  const input = $('ds-input')

  const LABELS = { listening: 'Listening', thinking: 'Thinking…', speaking: 'Speaking' }
  const RULE = '\n\n[Deskspace: answer in one or two short spoken sentences, no lists. Any question or request is for you: '
    + 'answer it. Only if the words are clearly not meant for you (filler like "yeah okay", half a sentence, the TV or '
    + 'someone else talking), reply with exactly [SILENT:]. When in doubt, answer.]'
  let open = false, phase = '', raf = 0, reply = '', speaking = null
  let music = null, musicTimer = 0, musicAt = 0
  let liveKey = null

  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
  const plain = md => String(md).replace(/\[SILENT:?\]/gi, '').replace(/<!--[\s\S]*?-->/g, '').replace(/\s*\(vision-\d+\.jpe?g[^)]*\)/g, '').replace(/[*_#`>]+/g, '').replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').trim()

  function setPhase(next) {
    phase = next
    root.dataset.phase = next
    statusEl.textContent = [LABELS[next], mediaOn() && 'say “Luna …” while media plays'].filter(Boolean).join(' · ')
  }

  const mediaOn = () => Boolean(liveKey) || Boolean(music?.is_playing)

  // The orb is a moon, so it moves like one: the shadow inside the glass slides, and the crescent waxes and wanes.
  //   listening  the crescent drifts a little and swells as you talk
  //   thinking   its phase sweeps: it thins to a sliver and fills back out, the light sliding across the glass
  //   speaking   it follows Luna's voice
  // Everything eases toward its target, so changes between states glide instead of jumping. ~30 fps.
  const moon = sphere.querySelector('.ds-moon')
  const glint = sphere.querySelector('.ds-glint')
  const cuts = [...sphere.querySelectorAll('.ds-cut')]
  const BASE_ANGLE = Math.atan2(-14, -12)          // where the shadow sits in the logo (up and to the left)
  const BASE_DIST = Math.hypot(12, 14)              // how far it's offset: the crescent's thickness
  let level = 0, angle = BASE_ANGLE, dist = BASE_DIST, scale = 1, lastFrame = 0
  function animate(t) {
    raf = requestAnimationFrame(animate)
    if (t - lastFrame < 33 || document.hidden) return
    lastFrame = t
    const s = t / 1000
    const raw = window.lunaVoice?.active() ? window.lunaVoice.level() : 0
    level += (raw - level) * 0.3
    let wantAngle = BASE_ANGLE, wantDist = BASE_DIST
    if (phase === 'thinking') {
      const wave = (1 - Math.cos(s * 2.2)) / 2                              // 0 → 1 → 0, eased
      wantDist = BASE_DIST - 14 * wave                                       // a sliver, then full again
      wantAngle = BASE_ANGLE + 0.55 * Math.sin(s * 1.1)                     // the light slides across
    } else if (phase === 'speaking') {
      wantDist = BASE_DIST + level * 16
      wantAngle = BASE_ANGLE + 0.12 * Math.sin(s * 1.7)
    } else {                                                                 // listening / idle
      wantDist = BASE_DIST + 1.5 * Math.sin(s * 0.9) + level * 12
      wantAngle = BASE_ANGLE + 0.18 * Math.sin(s * 0.45)
    }
    angle += (wantAngle - angle) * 0.12
    dist += (wantDist - dist) * 0.12
    scale += ((1 + level * 0.14) - scale) * 0.3
    const cx = (100 + Math.cos(angle) * dist).toFixed(2), cy = (100 + Math.sin(angle) * dist).toFixed(2)
    for (const c of cuts) { c.setAttribute('cx', cx); c.setAttribute('cy', cy) }
    moon.style.transform = `scale(${scale.toFixed(3)})`
    glint.style.opacity = (0.5 + level * 0.5 + (phase === 'thinking' ? 0.25 : 0)).toFixed(2)
  }

  async function say(text) {
    replyEl.textContent = text
    if (!window.lunaVoice?.active()) return
    try {
      const response = await fetch(`${API}/api/voice/speak`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }),
      })
      if (!response.ok || !open) return
      const url = URL.createObjectURL(await response.blob())
      speaking?.pause()
      speaking = new Audio(url)
      speaking.onended = speaking.onerror = () => { URL.revokeObjectURL(url); speaking = null }
      await speaking.play()
    } catch {
      speaking = null      // the text is on screen
    }
  }

  // ── Widgets ──
  function widget(kind, title) {
    let el = board.querySelector(`[data-widget="${kind}"]`)
    if (!el) {
      el = document.createElement('section')
      el.className = `ds-widget ds-${kind}`
      el.dataset.widget = kind
      el.innerHTML = `<header><h2></h2><button type="button" class="ds-x" aria-label="Close">×</button></header><div class="ds-body"></div>`
      el.querySelector('.ds-x').addEventListener('click', () => closeWidget(kind))
      board.append(el)
      requestAnimationFrame(() => el.classList.add('is-in'))
    }
    el.querySelector('h2').textContent = title
    root.classList.toggle('has-widgets', true)
    return el.querySelector('.ds-body')
  }

  function closeWidget(kind) {
    const kinds = kind === 'all' ? ['news', 'live', 'music', 'day', 'map'] : [kind]
    for (const k of kinds) {
      board.querySelector(`[data-widget="${k}"]`)?.remove()
      if (k === 'live') liveKey = null
      if (k === 'music') { clearInterval(musicTimer); musicTimer = 0 }
      if (k === 'day') { clearInterval(dayTimer); dayTimer = 0 }
      if (k === 'map') miniMap = null
    }
    root.classList.toggle('has-widgets', Boolean(board.children.length))
    setPhase(phase)
  }

  function openLink(url) {
    if (!/^https?:\/\//.test(url)) return
    if (window.electronAPI?.openUrl) window.electronAPI.openUrl(url)
    else window.open(url, '_blank', 'noopener')
  }

  // News
  const TOPIC_NAMES = { top: 'Top stories', world: 'World', us: 'U.S.', business: 'Business', tech: 'Tech', science: 'Science', health: 'Health', sports: 'Sports', entertainment: 'Entertainment' }
  async function showNews(topic = 'top') {
    const body = widget('news', `News · ${TOPIC_NAMES[topic] || 'Top stories'}`)
    body.innerHTML = '<p class="ds-dim">Loading the latest…</p>'
    let data
    try {
      const res = await fetch(`${API}/api/news?category=${encodeURIComponent(topic)}&limit=20`)
      if (!res.ok) throw new Error(res.status)
      data = await res.json()
    } catch {
      body.innerHTML = '<p class="ds-dim">Couldn’t load the news.</p>'
      return null
    }
    const chips = (data.categories || []).map(c => `<button type="button" class="ds-chip${c.key === data.category ? ' is-on' : ''}" data-topic="${esc(c.key)}">${esc(c.key === 'top' ? 'Top' : c.label)}</button>`).join('')
    body.innerHTML = `<div class="ds-chips">${chips}</div><ol class="ds-news-list">${(data.stories || []).map(s => `
      <li><button type="button" class="ds-story" data-url="${esc(s.link)}">
        ${s.image ? `<img src="${esc(s.image)}" alt="" loading="lazy">` : '<span class="ds-noimg"></span>'}
        <span><b>${esc(s.title)}</b><small>${esc(s.source)} · ${esc(s.ago || '')}</small></span>
      </button></li>`).join('')}</ol>`
    body.querySelectorAll('[data-topic]').forEach(b => b.addEventListener('click', () => showNews(b.dataset.topic)))
    body.querySelectorAll('[data-url]').forEach(b => b.addEventListener('click', () => openLink(b.dataset.url)))
    return data
  }

  // Live news
  let channels = null
  async function showLive(key = 'abc') {
    const body = widget('live', 'Live news')
    body.innerHTML = '<p class="ds-dim">Finding the live stream…</p>'
    channels = channels || await fetch(`${API}/api/deskspace/channels`).then(r => r.json()).catch(() => [])
    const res = await fetch(`${API}/api/deskspace/live?channel=${encodeURIComponent(key)}`).catch(() => null)
    const data = res ? await res.json().catch(() => null) : null
    const chips = channels.map(c => `<button type="button" class="ds-chip${c.key === key ? ' is-on' : ''}" data-channel="${esc(c.key)}">${esc(c.name)}</button>`).join('')
    if (!res?.ok || !data?.video_id) {
      liveKey = null
      body.innerHTML = `<p class="ds-dim">${esc(data?.error || 'Couldn’t find the live stream.')}</p><div class="ds-chips">${chips}</div>`
    } else {
      liveKey = key
      const src = window.lunaWidgets.livePlayer(data.video_id)
      body.innerHTML = `<div class="ds-video"><iframe src="${src}" title="${esc(data.title)}" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe></div>
        <p class="ds-live-title"><span class="ds-live-dot"></span>${esc(data.name)} · ${esc(data.title)} <button type="button" class="ds-link" data-url="${esc(data.url)}">Open on YouTube</button></p>
        <div class="ds-chips">${chips}</div>`
      body.querySelector('[data-url]').addEventListener('click', () => openLink(data.url))
    }
    body.querySelectorAll('[data-channel]').forEach(b => b.addEventListener('click', () => showLive(b.dataset.channel)))
    setPhase(phase)
    return data
  }

  // Music
  const fmt = ms => { const s = Math.max(0, Math.round(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}` }
  async function pollMusic() {
    try {
      const res = await fetch(`${API}/api/spotify/status`)
      const data = res.ok ? await res.json() : null
      music = data?.current || null
      musicAt = Date.now()
      renderMusic(data?.connected !== false)
    } catch { /* next poll */ }
    return music
  }

  function renderMusic(connected = true) {
    const el = board.querySelector('[data-widget="music"] .ds-body')
    if (!el) return
    if (!music) {
      el.innerHTML = `<p class="ds-dim">${connected ? 'Nothing is playing on Spotify.' : 'Spotify isn’t connected (Settings).'}</p>`
      setPhase(phase)
      return
    }
    if (!el.querySelector('.ds-track') || el.dataset.title !== music.title) {
      el.dataset.title = music.title
      el.innerHTML = `<div class="ds-track">
          ${music.cover ? `<img class="ds-cover" src="${esc(music.cover)}" alt="">` : '<span class="ds-cover"></span>'}
          <div class="ds-meta"><b>${esc(music.title)}</b><span>${esc(music.artist)}</span><small>${esc(music.album || '')}</small></div>
        </div>
        <div class="ds-progress"><i></i></div><div class="ds-times"><span class="ds-pos"></span><span>${fmt(music.duration_ms)}</span></div>
        <div class="ds-controls">
          <button type="button" data-act="prev" aria-label="Previous">${window.lunaIcon('prev')}</button>
          <button type="button" data-act="toggle" class="ds-play" aria-label="Play or pause"></button>
          <button type="button" data-act="next" aria-label="Next">${window.lunaIcon('next')}</button>
        </div>`
      el.querySelectorAll('[data-act]').forEach(b => b.addEventListener('click', () =>
        control(b.dataset.act === 'toggle' ? (music?.is_playing ? 'pause' : 'resume') : b.dataset.act)))
    }
    tickMusic()
    setPhase(phase)
  }

  function tickMusic() {
    const el = board.querySelector('[data-widget="music"] .ds-body')
    if (!el || !music) return
    const pos = Math.min(music.duration_ms, music.progress_ms + (music.is_playing ? Date.now() - musicAt : 0))
    el.querySelector('.ds-progress i')?.style.setProperty('transform', `scaleX(${(pos / Math.max(1, music.duration_ms)).toFixed(4)})`)
    const p = el.querySelector('.ds-pos')
    if (p) p.textContent = fmt(pos)
    const play = el.querySelector('.ds-play')
    const state = music.is_playing ? 'pause' : 'play'
    if (play && play.dataset.state !== state) { play.dataset.state = state; play.innerHTML = window.lunaIcon(state) }
  }

  async function showMusic() {
    widget('music', 'Now playing')
    clearInterval(musicTimer)
    musicTimer = setInterval(() => { if (document.hidden) return; if (Date.now() - musicAt > 3000) pollMusic(); else tickMusic() }, 1000)
    return pollMusic()
  }

  async function control(action) {
    const path = { pause: 'pause', resume: 'play', next: 'next', prev: 'prev' }[action]
    await fetch(`${API}/api/spotify/${path}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: path === 'play' ? '{}' : undefined,
    }).catch(() => {})
    await new Promise(r => setTimeout(r, 600))
    if (!board.querySelector('[data-widget="music"]')) await showMusic()
    else await pollMusic()
  }

  // My day (GET /api/vision/day): totals, then the latest half hours
  const DAY_KIND = [[/^(Bath|Shower|Bathroom|Brushing teeth)$/, 'trip'], [/^(Asleep|In bed)$/, 'sleep'],
    [/^On a call$/, 'call'], [/^On the PC/, 'pc'], [/^Out of the room$/, 'away']]
  const mins = m => (m >= 60 ? `${Math.floor(m / 60)}h${m % 60 ? ` ${m % 60}m` : ''}` : `${m}m`)
  const clock = iso => new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  const chip = x => `<span class="ds-chip ds-day-${(DAY_KIND.find(([re]) => re.test(x.what)) || [0, 'body'])[1]}">${esc(x.what)} <b>${mins(x.minutes)}</b></span>`
  let dayTimer = 0
  async function showDay() {
    const body = widget('day', 'My day')
    if (!body.innerHTML) body.innerHTML = '<p class="ds-dim">Loading…</p>'
    const day = await fetch(`${API}/api/vision/day?tz=${encodeURIComponent(TZ)}`).then(r => r.ok ? r.json() : null).catch(() => null)
    if (!day) { body.innerHTML = '<p class="ds-dim">Couldn’t load your day.</p>'; return null }
    const rows = day.slots.filter(s => s.doing.length || s.music.length || s.activities.length).reverse()
    body.innerHTML = `<div class="ds-chips">${day.totals.slice(0, 6).map(chip).join('')}</div>
      <ol class="ds-day-list">${rows.map(s => `<li><span class="ds-day-time">${clock(s.start)}–${clock(s.end)}</span>
        <span>${s.doing.length ? s.doing.map(chip).join(' ') : '<span class="ds-dim">not tracked</span>'}
        ${s.music.length ? `<small>${window.lunaIcon('music')} ${esc(s.music.join(' · '))}</small>` : ''}</span></li>`).join('') || '<li class="ds-dim">Nothing tracked today yet.</li>'}</ol>`
    if (!dayTimer) dayTimer = setInterval(() => { if (!document.hidden) showDay() }, 120000)
    return day
  }

  const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  // ── Map: a small OpenStreetMap viewer (no library): OSM tiles, softened to match the glass; pins, route ──
  const TILE = 256
  const TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'      // OSM's own tiles: free for light use, credited
  const project = (lat, lon, z) => {
    const s = Math.sin(lat * Math.PI / 180), n = TILE * 2 ** z
    return [(lon + 180) / 360 * n, (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * n]
  }
  const unproject = (x, y, z) => {
    const n = TILE * 2 ** z
    return [Math.atan(Math.sinh(Math.PI * (1 - 2 * y / n))) * 180 / Math.PI, x / n * 360 - 180]
  }

  class MiniMap {
    constructor(el) {
      this.el = el
      this.tiles = document.createElement('div')
      this.tiles.className = 'ds-map-tiles'
      this.svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
      this.svg.classList.add('ds-map-svg')
      el.append(this.tiles, this.svg)
      this.lat = 39.5; this.lon = -98.35; this.z = 4      // the US until there's a location
      this.pins = []; this.route = null; this.cache = new Map()
      let drag = null
      el.addEventListener('pointerdown', e => { drag = { x: e.clientX, y: e.clientY }; el.setPointerCapture(e.pointerId) })
      el.addEventListener('pointermove', e => {
        if (!drag) return
        const [cx, cy] = project(this.lat, this.lon, this.z)
        ;[this.lat, this.lon] = unproject(cx - (e.clientX - drag.x), cy - (e.clientY - drag.y), this.z)
        drag = { x: e.clientX, y: e.clientY }
        this.draw()
      })
      el.addEventListener('pointerup', () => { drag = null })
      el.addEventListener('wheel', e => { e.preventDefault(); this.zoom(e.deltaY < 0 ? 1 : -1) }, { passive: false })
    }
    zoom(by) { this.z = Math.max(3, Math.min(18, this.z + by)); this.draw() }
    show({ center, pins = [], route = null }) {
      this.pins = pins; this.route = route
      const pts = [...pins.map(p => [p.lat, p.lon]), ...(route || [])]
      if (pts.length > 1) this.fit(pts)
      else if (center) { this.lat = center.lat; this.lon = center.lon; this.z = 15 }
      this.draw()
    }
    fit(pts) {
      const w = this.el.clientWidth || 400, h = this.el.clientHeight || 300
      const lats = pts.map(p => p[0]), lons = pts.map(p => p[1])
      const mid = [(Math.min(...lats) + Math.max(...lats)) / 2, (Math.min(...lons) + Math.max(...lons)) / 2]
      for (let z = 17; z >= 3; z--) {
        const [x1, y1] = project(Math.max(...lats), Math.min(...lons), z), [x2, y2] = project(Math.min(...lats), Math.max(...lons), z)
        if (x2 - x1 < w * 0.8 && y2 - y1 < h * 0.75) { this.z = z; break }
      }
      ;[this.lat, this.lon] = mid
    }
    draw() {
      const w = this.el.clientWidth, h = this.el.clientHeight
      if (!w || !h) return requestAnimationFrame(() => this.draw())
      const z = this.z, [cx, cy] = project(this.lat, this.lon, z)
      const ox = cx - w / 2, oy = cy - h / 2, max = 2 ** z
      const want = new Set()
      for (let tx = Math.floor(ox / TILE); tx <= Math.floor((ox + w) / TILE); tx++) {
        for (let ty = Math.max(0, Math.floor(oy / TILE)); ty <= Math.min(max - 1, Math.floor((oy + h) / TILE)); ty++) {
          const wx = ((tx % max) + max) % max, key = `${z}/${wx}/${ty}`
          want.add(key)
          let img = this.cache.get(key)
          if (!img) {
            img = new Image()
            img.alt = ''
            img.draggable = false
            img.src = TILES.replace('{z}', z).replace('{x}', wx).replace('{y}', ty)
            this.cache.set(key, img)
          }
          img.style.transform = `translate(${Math.round(tx * TILE - ox)}px, ${Math.round(ty * TILE - oy)}px)`
          if (img.parentNode !== this.tiles) this.tiles.append(img)
        }
      }
      for (const [key, img] of this.cache) if (!want.has(key)) { img.remove(); if (!key.startsWith(`${z}/`)) this.cache.delete(key) }
      const at = (lat, lon) => { const [x, y] = project(lat, lon, z); return [x - ox, y - oy] }
      this.svg.setAttribute('viewBox', `0 0 ${w} ${h}`)
      const line = this.route?.length ? this.route.map(p => at(p[0], p[1]).map(v => v.toFixed(1)).join(',')).join(' ') : ''
      let n = 0
      this.svg.innerHTML = (line ? `<polyline points="${line}" class="ds-route-under"/><polyline points="${line}" class="ds-route"/>` : '')
        + this.pins.map(p => {
          const [x, y] = at(p.lat, p.lon)
          if (p.you) return `<g transform="translate(${x},${y})"><circle r="11" class="ds-you-halo"/><circle r="6" class="ds-you"/></g>`
          n++
          return `<g transform="translate(${x},${y})" class="ds-pin"><title>${esc(p.name || '')}</title><circle r="11"/><text y="4">${n}</text></g>`
        }).join('')
    }
  }

  let miniMap = null
  function mapWidget(title = 'Map') {
    const body = widget('map', title)
    if (!miniMap || !body.querySelector('.ds-map')) {
      body.innerHTML = `<div class="ds-map"><div class="ds-map-zoom"><button type="button" data-z="1" aria-label="Zoom in">+</button><button type="button" data-z="-1" aria-label="Zoom out">−</button></div></div>
        <p class="ds-map-say"></p><ol class="ds-places"></ol><div class="ds-rides"></div>
        <p class="ds-attrib">© OpenStreetMap contributors</p>`
      miniMap = new MiniMap(body.querySelector('.ds-map'))
      body.querySelectorAll('[data-z]').forEach(b => b.addEventListener('click', e => { e.stopPropagation(); miniMap.zoom(+b.dataset.z) }))
      body.querySelector('.ds-map-zoom').addEventListener('pointerdown', e => e.stopPropagation())
    }
    return body
  }

  function showOnMap(answer, title) {
    const body = mapWidget(title)
    body.querySelector('.ds-map-say').textContent = answer.say || ''
    const places = (answer.map?.pins || []).filter(p => !p.you)
    const list = body.querySelector('.ds-places')
    list.innerHTML = places.length > 1 ? places.map((p, i) => `<li><button type="button" data-go="${esc(p.name)}"><b>${i + 1}</b> ${esc(p.name)}${p.m != null ? ` <small>${p.m < 320 ? Math.round(p.m * 3.281 / 50) * 50 + ' ft' : (p.m / 1609).toFixed(1) + ' mi'}</small>` : ''}</button></li>`).join('') : ''
    list.querySelectorAll('[data-go]').forEach(b => b.addEventListener('click', () => geoAsk(`directions to ${b.dataset.go}`)))
    const rides = body.querySelector('.ds-rides')
    rides.innerHTML = answer.links ? `<button type="button" class="ds-chip" data-url="${esc(answer.links.uber)}">Open Uber</button><button type="button" class="ds-chip" data-url="${esc(answer.links.lyft)}">Open Lyft</button>` : ''
    rides.querySelectorAll('[data-url]').forEach(b => b.addEventListener('click', () => openLink(b.dataset.url)))
    if (answer.map) miniMap.show(answer.map)
  }

  async function geoAsk(text) {
    const res = await fetch(`${API}/api/geo/ask`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text, tz: TZ }),
    }).catch(() => null)
    if (res?.status === 400) return null                    // not a travel question after all
    const answer = res ? await res.json().catch(() => null) : null
    if (!res?.ok || !answer) return { say: answer?.error || 'The map service isn’t answering right now.' }
    showOnMap(answer, 'Map')
    return answer
  }

  async function openMap() {
    const loc = await fetch(`${API}/api/location?tz=${encodeURIComponent(TZ)}`).then(r => r.json()).catch(() => null)
    const here = loc?.here || loc?.home
    showOnMap({ say: loc?.here ? `You're near ${loc.place || 'here'}.` : loc?.home ? 'Home (your phone hasn’t sent a location lately).' : 'Your phone hasn’t sent its location yet.',
                map: here ? { center: here, pins: [{ ...here, name: 'You', you: true }] } : null }, 'Map')
    return loc
  }

  // ── Doing what was asked ──
  async function act(intent) {
    if (intent.kind === 'news') {
      const data = await showNews(intent.topic)
      const first = data?.stories?.[0]
      return say(first ? `Here's the latest${intent.topic !== 'top' ? ` in ${TOPIC_NAMES[intent.topic]}` : ''}. Top story: ${first.title}.` : "I couldn't load the news.")
    }
    if (intent.kind === 'live') {
      const data = await showLive(intent.channel)
      return say(data?.video_id ? `${data.name}, live.` : (data?.error || "I couldn't find a live stream."))
    }
    if (intent.kind === 'music') {
      const now = await showMusic()
      return say(now ? `${now.is_playing ? 'Playing' : 'Paused on'} ${now.title} by ${now.artist.split(',')[0]}.` : 'Nothing is playing right now.')
    }
    if (intent.kind === 'control') {
      await control(intent.action)
      const words = { pause: 'Paused.', resume: 'Resuming.', next: music ? `Next up: ${music.title}.` : 'Skipped.', prev: music ? `Back to ${music.title}.` : 'Going back.' }
      return say(words[intent.action])
    }
    if (intent.kind === 'map') {
      const loc = await openMap()
      return say(loc?.here ? `Here's the map. You're near ${loc.place || 'here'}.` : "Here's the map.")
    }
    if (intent.kind === 'geo') {
      const answer = await geoAsk(intent.text)
      if (answer) return say(answer.say)
      return 'not-geo'
    }
    if (intent.kind === 'day') {
      const day = await showDay()
      const top = day?.totals?.[0]
      return say(top ? `So far today: mostly ${top.what.toLowerCase()}, ${mins(top.minutes)}.` : 'Nothing tracked today yet.')
    }
    if (intent.kind === 'close') {
      closeWidget(intent.what)
      return say(intent.what === 'all' ? 'Cleared.' : 'Closed.')
    }
    return null
  }

  // Voice: widget commands are handled here; everything else goes to Luna as a question.
  async function beforeSend(text) {
    if (mediaOn() && !addressed(text)) return null        // the TV or the music talking, not you
    const intent = parse(text)
    heardEl.textContent = stripWake(text)
    if (intent.kind !== 'chat') {
      reply = ''
      replyEl.textContent = ''
      if (await act(intent) !== 'not-geo') return null
    }
    return { text: `${stripWake(text)}${RULE}` }
  }

  async function typed(text) {
    text = text.trim()
    if (!text) return
    heardEl.textContent = text
    replyEl.textContent = ''
    const intent = parse(text)
    if (intent.kind !== 'chat' && await act(intent) !== 'not-geo') return
    intent.text = intent.text || text
    if (!window.lunaChat?.send) { replyEl.textContent = 'Chat isn’t available here.'; return }
    reply = ''
    setPhase('thinking')
    try {
      await window.lunaChat.send(`${intent.text}${RULE}`, {
        onPart: part => { reply += (reply ? '\n\n' : '') + part; replyEl.textContent = plain(reply) },
      })
    } catch {
      replyEl.textContent = 'Couldn’t reach Luna.'
    }
    setPhase(window.lunaVoice?.active() ? window.lunaVoice.phase() || 'listening' : '')
  }

  form.addEventListener('submit', event => {
    event.preventDefault()
    const text = input.value
    input.value = ''
    typed(text)
  })

  // ── Open / close: its own page at #deskspace (bookmarkable; the browser's Back button leaves it) ──
  const HASH = '#deskspace'
  const atDeskspace = () => location.hash === HASH || location.hash.startsWith(`${HASH}?`)
  const hashOptions = () => new URLSearchParams(location.hash.split('?')[1] || '')
  let ambient = false, newsTimer = 0
  async function openDeskspace() {
    if (open) return
    open = true
    if (!atDeskspace()) history.pushState({ deskspace: true }, '', HASH)
    const opts = hashOptions()
    ambient = opts.get('ambient') === '1'
    root.classList.toggle('is-ambient', ambient)
    const show = (opts.get('show') || '').split(',').filter(Boolean)
    if (show.length) setTimeout(() => {
      for (const w of show) {
        if (w === 'news') showNews()
        else if (w === 'live') showLive(opts.get('channel') || 'abc')
        else if (w === 'music') showMusic()
        else if (w === 'day') showDay()
      }
      if (show.includes('news')) newsTimer = setInterval(() => { if (!document.hidden && board.querySelector('[data-widget="news"]')) showNews() }, 600000)
    }, 0)
    root.hidden = false
    document.body.classList.add('deskspace-open')
    heardEl.textContent = ''
    replyEl.textContent = 'Try “pull up the latest news”, “put the live news on”, or “what music is playing?”'
    cancelAnimationFrame(raf)
    raf = requestAnimationFrame(animate)
    pollMusic()       // so "say Luna while music plays" is right from the start
    if (ambient) {    // a dashboard on another screen: no microphone, the main Luna window does the listening
      replyEl.textContent = ''
      statusEl.textContent = ''
      return
    }
    if (!window.lunaVoice) { statusEl.textContent = 'Voice isn’t available here — type below.'; return }
    setPhase('thinking')
    statusEl.textContent = 'Starting the microphone…'
    const started = await window.lunaVoice.start({
      onPhase: setPhase,
      onHeard: text => {
        if (mediaOn() && !addressed(text)) return
        speaking?.pause()
        speaking = null
        heardEl.textContent = stripWake(text)
        reply = ''
      },
      onReplyPart: part => {
        const shown = plain(part)
        if (!shown) return
        reply += (reply ? '\n\n' : '') + shown
        replyEl.textContent = reply
      },
      beforeSend,
      onSpeechError: () => { statusEl.textContent = 'Luna can’t speak right now, so answers show as text.' },
      onExit: () => closeDeskspace(true),
    })
    if (!started && open) statusEl.textContent = 'Couldn’t start the microphone — type below, or allow microphone access.'
  }

  function closeDeskspace(fromEngine = false, { home = true } = {}) {
    if (!open) return
    open = false
    clearInterval(newsTimer)
    if (atDeskspace()) history.replaceState(null, '', location.pathname + location.search)
    if (home) window.lunaShowHome?.()
    if (!fromEngine && window.lunaVoice?.active()) window.lunaVoice.stop()
    speaking?.pause()
    speaking = null
    cancelAnimationFrame(raf)
    closeWidget('all')
    root.hidden = true
    document.body.classList.remove('deskspace-open')
  }

  $('ds-close').addEventListener('click', () => closeDeskspace())
  window.addEventListener('popstate', () => {
    if (atDeskspace()) openDeskspace()
    else if (open) closeDeskspace(false, { home: false })
  })
  window.lunaApps.register({
    id: "deskspace",
    name: "Deskspace",
    description: "News, live TV, and music in widgets",
    collections: ["Creative"],
    icon: '<svg viewBox="0 0 24 24" width="30" height="30" aria-hidden="true"><circle cx="12" cy="9.5" r="4.5" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M4 19.5h16M7 16.5h10" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><circle cx="10.6" cy="8.2" r="1.1" fill="currentColor"/></svg>',
    open: () => openDeskspace(),
  })
  if (atDeskspace()) setTimeout(openDeskspace, 0)      // opened straight from its address
})()
