// Reply widgets for chat and voice mode.
//
// A reply can carry one widget as a hidden HTML comment; this file draws it and keeps it live:
//   <!--luna-weather:{...}-->  weather (markdown.js renderWeather)
//   <!--luna-news:{...}-->     live headlines (markdown.js renderNews)
//   <!--luna-prices:{...}-->   store price comparison (markdown.js renderPriceCompare)
//   <!--luna-cards:[...]-->    result cards, e.g. a scanned product (markdown.js renderCards)
//   <!--luna-widget:{type, ...}-->  agenda · reminders · music · map · meeting · devices · live (below)
//
// window.lunaWidgets.fromReply(text) → { html, kind, src } and .mount(el) to start the live parts.
;(function () {
  const API = () => window.electronAPI?.apiBase || location.origin
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
  const SAFE_HTTP = /^https?:\/\/[^\s"'<>]+$/i
  // Times are shown as Luna's server wrote them (the user's own zone, e.g. "2026-12-15T10:00:00-07:00"),
  // not converted to the device's zone — a phone set to another zone would otherwise show other times.
  const wall = iso => {
    const m = String(iso || '').match(/^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/)
    return m ? { y: +m[1], mo: +m[2], d: +m[3], h: +(m[4] || 0), mi: +(m[5] || 0) } : null
  }
  const clock = iso => {
    const w = wall(iso)
    if (!w) return ''
    return `${w.h % 12 || 12}${w.mi ? ':' + String(w.mi).padStart(2, '0') : ''}${w.h < 12 ? 'am' : 'pm'}`
  }
  const dayName = iso => {
    const w = wall(iso)
    return w ? new Date(Date.UTC(w.y, w.mo - 1, w.d, 12)).toLocaleDateString([], { weekday: 'long', month: 'short', day: 'numeric', timeZone: 'UTC' }) : ''
  }
  const mmss = ms => {
    const s = Math.max(0, Math.floor(ms / 1000))
    const h = Math.floor(s / 3600), pad = n => String(n).padStart(2, '0')
    return h ? `${h}:${pad(Math.floor(s % 3600 / 60))}:${pad(s % 60)}` : `${Math.floor(s / 60)}:${pad(s % 60)}`
  }
  const json = s => { try { return JSON.parse(s) } catch { return null } }

  // ── Agenda (calendar + reminders) ──────────────────────────────────────────
  function agendaItem(i, now) {
    const start = new Date(i.start), end = new Date(i.end || i.start)
    const past = !i.all_day && end < now && i.kind !== 'reminder'
    const live = !i.all_day && start <= now && end >= now && i.kind === 'event'
    const time = i.all_day ? 'All day' : clock(i.start)
    const dur = i.kind === 'event' && !i.all_day && i.end ? `${clock(i.start)} – ${clock(i.end)}` : ''
    const src = i.source === 'google' ? '<span class="lw-src lw-src-g" title="Google Calendar (read-only)">G</span>' : ''
    const check = i.kind === 'reminder'
      ? `<button type="button" class="lw-check${i.done ? ' is-done' : ''}" data-lw="done" data-id="${Number(i.id)}" aria-label="Mark done"></button>`
      : `<span class="lw-dot${i.source === 'google' ? ' is-g' : ''}"></span>`
    const join = SAFE_HTTP.test(i.link || '') ? `<a class="lw-join" href="${esc(i.link)}" data-lw="open">Join</a>` : ''
    return `<li class="lw-ag-item${past ? ' is-past' : ''}${live ? ' is-live' : ''}${i.done ? ' is-done' : ''}${i.new ? ' is-new' : ''}${i.kind === 'reminder' ? ' is-rem' : ''}">` +
      `<span class="lw-ag-time">${esc(time)}</span>${check}` +
      `<span class="lw-ag-body"><b>${esc(i.title)}</b>` +
      `<small>${[i.kind === 'reminder' ? 'Reminder' : dur, i.location].filter(Boolean).map(esc).join(' · ')}${live ? ' · <em>now</em>' : ''}</small></span>${src}${join}</li>`
  }

  function renderAgenda(d) {
    const now = new Date(d.now || Date.now())
    const items = Array.isArray(d.items) ? d.items : []
    const multi = d.range === 'week'
    let list = ''
    if (!items.length) list = `<p class="lw-empty">Nothing on the calendar${d.label === 'Today' ? ' today' : ''}. Enjoy it.</p>`
    else if (multi) {
      const byDay = new Map()
      for (const i of items) { const k = i.start.slice(0, 10); if (!byDay.has(k)) byDay.set(k, []); byDay.get(k).push(i) }
      list = [...byDay].map(([k, xs]) => `<p class="lw-ag-day">${esc(dayName(`${k}T12:00:00`))}</p><ul class="lw-ag">${xs.map(i => agendaItem(i, now)).join('')}</ul>`).join('')
    } else list = `<ul class="lw-ag">${items.map(i => agendaItem(i, now)).join('')}</ul>`
    const g = d.google === 'reconnect'
      ? '<p class="lw-note is-warn">Google Calendar sign-in expired — reconnect Google on the Luna server to see those events.</p>'
      : d.google === 'ok' ? '<p class="lw-note">Google Calendar (read-only) + Luna</p>' : ''
    const sub = multi ? '' : dayName(d.start)
    return `<div class="lw-card lw-agenda"><div class="lw-head"><span class="lw-icon">${window.lunaIcon('calendar')}</span><b>${esc(d.label || 'Calendar')}</b><span class="lw-sub">${esc(sub)}</span></div>${list}${g}</div>`
  }

  // ── Reminders ──────────────────────────────────────────────────────────────
  function renderReminders(d) {
    const today = String(d.now || '').slice(0, 10)
    const items = Array.isArray(d.items) ? d.items : []
    const row = i => {
      const when = i.due ? (i.due.slice(0, 10) === today ? clock(i.due) : `${dayName(i.due).replace(/^(\w{3})\w*/, '$1')}, ${clock(i.due)}`) : ''
      return `<li class="lw-rem${i.overdue ? ' is-overdue' : ''}${i.new ? ' is-new' : ''}">` +
        `<button type="button" class="lw-check" data-lw="done" data-id="${Number(i.id)}" aria-label="Mark done"></button>` +
        `<span class="lw-ag-body"><b>${esc(i.title)}</b><small>${[i.overdue ? 'Overdue' : '', when, i.list].filter(Boolean).map(esc).join(' · ') || 'No due time'}</small></span>` +
        (i.priority === 'high' ? '<span class="lw-flag" title="High priority">!</span>' : '') + '</li>'
    }
    const more = d.open > items.length ? `<p class="lw-note">+${d.open - items.length} more in Tasks</p>` : ''
    return `<div class="lw-card lw-reminders"><div class="lw-head"><span class="lw-icon">${window.lunaIcon('alarm')}</span><b>Reminders</b><span class="lw-sub">${d.open || 0} open</span></div>` +
      (items.length ? `<ul class="lw-ag">${items.map(row).join('')}</ul>` : '<p class="lw-empty">All clear — no open reminders.</p>') + more + '</div>'
  }

  // ── Music (Spotify, live) ──────────────────────────────────────────────────
  function renderMusic() {
    return `<div class="lw-card lw-music" data-live="music"><div class="lw-mu-bg"></div><div class="lw-mu">` +
      `<span class="lw-mu-cover"></span><div class="lw-mu-meta"><b>Spotify</b><span>Loading…</span><small></small></div></div>` +
      `<div class="lw-mu-bar"><i></i></div><div class="lw-mu-times"><span class="lw-mu-pos">0:00</span><span class="lw-mu-dur"></span></div>` +
      `<div class="lw-mu-ctl"><button type="button" data-lw="music" data-act="prev" aria-label="Previous">${window.lunaIcon('prev')}</button>` +
      `<button type="button" data-lw="music" data-act="toggle" class="lw-mu-play" aria-label="Play or pause">${window.lunaIcon('play')}</button>` +
      `<button type="button" data-lw="music" data-act="next" aria-label="Next">${window.lunaIcon('next')}</button></div></div>`
  }
  let music = null, musicAt = 0, musicBusy = false
  async function pollMusic() {
    if (musicBusy) return
    musicBusy = true
    try {
      const res = await fetch(`${API()}/api/spotify/status`)
      const data = res.ok ? await res.json() : null
      music = data ? { connected: data.connected !== false, ...(data.current || {}), has: Boolean(data.current) } : null
      musicAt = Date.now()
    } catch { /* next tick */ } finally { musicBusy = false }
    paintMusic()
  }
  // Repainted every second: only touch the button when the icon changes, so a click isn't lost.
  function setPlayIcon(card, name) {
    const btn = card.querySelector('.lw-mu-play')
    if (btn.dataset.state === name) return
    btn.dataset.state = name
    btn.innerHTML = window.lunaIcon(name)
  }
  function paintMusic() {
    for (const card of document.querySelectorAll('.lw-music')) {
      const meta = card.querySelector('.lw-mu-meta')
      if (!music || !music.has) {
        meta.innerHTML = `<b>${music && !music.connected ? 'Spotify isn’t connected' : 'Nothing playing'}</b><span>${music && !music.connected ? 'Connect it in Settings' : 'Ask me to play something'}</span><small></small>`
        setPlayIcon(card, 'play')
        card.classList.add('is-idle')
        continue
      }
      card.classList.remove('is-idle')
      if (card.dataset.title !== music.title) {
        card.dataset.title = music.title
        meta.innerHTML = `<b>${esc(music.title)}</b><span>${esc(music.artist)}</span><small>${esc(music.album || '')}${music.device ? ` · on ${esc(music.device)}` : ''}</small>`
        const cover = SAFE_HTTP.test(music.cover || '') ? music.cover : ''
        card.querySelector('.lw-mu-cover').innerHTML = cover ? `<img src="${esc(cover)}" alt="">` : ''
        card.querySelector('.lw-mu-bg').style.backgroundImage = cover ? `url("${cover.replace(/"/g, '')}")` : ''
        card.querySelector('.lw-mu-dur').textContent = mmss(music.duration_ms || 0)
      }
      const pos = Math.min(music.duration_ms || 0, (music.progress_ms || 0) + (music.is_playing ? Date.now() - musicAt : 0))
      card.querySelector('.lw-mu-bar i').style.transform = `scaleX(${(pos / Math.max(1, music.duration_ms || 1)).toFixed(4)})`
      card.querySelector('.lw-mu-pos').textContent = mmss(pos)
      setPlayIcon(card, music.is_playing ? 'pause' : 'play')
    }
  }
  async function musicControl(act) {
    const path = act === 'toggle' ? (music?.is_playing ? 'pause' : 'play') : act
    if (music && act === 'toggle') { music.is_playing = !music.is_playing; music.progress_ms = (music.progress_ms || 0) + (Date.now() - musicAt); musicAt = Date.now(); paintMusic() }
    await fetch(`${API()}/api/spotify/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: path === 'play' ? '{}' : undefined }).catch(() => {})
    setTimeout(pollMusic, 700)
  }

  // ── Map (OpenStreetMap tiles, pins, route) ─────────────────────────────────
  const TILE = 256
  const project = (lat, lon, z) => {
    const s = TILE * 2 ** z, r = Math.sin(lat * Math.PI / 180)
    return [(lon + 180) / 360 * s, (0.5 - Math.log((1 + r) / (1 - r)) / (4 * Math.PI)) * s]
  }
  function renderMap(d) {
    const pins = (d.map?.pins || []).filter(p => Number.isFinite(p.lat) && Number.isFinite(p.lon))
    const places = pins.filter(p => !p.you)
    const list = places.length > 1 ? `<ol class="lw-places">${places.slice(0, 6).map((p, i) => {
      const dist = p.m != null ? (p.m < 320 ? `${Math.round(p.m * 3.281 / 50) * 50} ft` : `${(p.m / 1609).toFixed(1)} mi`) : ''
      const href = `https://www.google.com/maps/dir/?api=1&destination=${encodeURIComponent(`${p.lat},${p.lon}`)}`
      return `<li><a href="${esc(href)}" data-lw="open"><b>${i + 1}</b><span>${esc(p.name || 'Place')}</span><small>${esc(dist)}</small></a></li>`
    }).join('')}</ol>` : ''
    const dest = places.length === 1 ? places[0] : null
    const links = [
      dest ? `<a class="lw-btn" data-lw="open" href="${esc(`https://www.google.com/maps/dir/?api=1&destination=${encodeURIComponent(`${dest.lat},${dest.lon}`)}`)}">Directions</a>` : '',
      d.links?.uber && SAFE_HTTP.test(d.links.uber) ? `<a class="lw-btn" data-lw="open" href="${esc(d.links.uber)}">Uber</a>` : '',
      d.links?.lyft && SAFE_HTTP.test(d.links.lyft) ? `<a class="lw-btn" data-lw="open" href="${esc(d.links.lyft)}">Lyft</a>` : '',
    ].join('')
    return `<div class="lw-card lw-map" data-live="map" data-map="${esc(JSON.stringify(d.map || {}))}">` +
      `<div class="lw-map-view"><div class="lw-map-tiles"></div><svg class="lw-map-svg"></svg>` +
      `<div class="lw-map-zoom"><button type="button" data-lw="zoom" data-z="1" aria-label="Zoom in">+</button><button type="button" data-lw="zoom" data-z="-1" aria-label="Zoom out">−</button></div>` +
      `<span class="lw-attrib">© OpenStreetMap</span></div>` +
      list + (links ? `<div class="lw-row">${links}</div>` : '') + '</div>'
  }
  function drawMap(card) {
    const view = card.querySelector('.lw-map-view')
    const m = json(card.dataset.map) || {}
    const pins = (m.pins || []).filter(p => Number.isFinite(p.lat) && Number.isFinite(p.lon))
    const route = Array.isArray(m.route) ? m.route : []
    const w = view.clientWidth || 320, h = view.clientHeight || 200
    let z = Number(card.dataset.z)
    let center = card.dataset.c ? json(card.dataset.c) : null
    if (!Number.isFinite(z) || !center) {
      const pts = [...pins.map(p => [p.lat, p.lon]), ...route]
      if (pts.length > 1) {
        const lats = pts.map(p => p[0]), lons = pts.map(p => p[1])
        center = [(Math.min(...lats) + Math.max(...lats)) / 2, (Math.min(...lons) + Math.max(...lons)) / 2]
        z = 3
        for (let zz = 17; zz >= 3; zz--) {
          const [x1, y1] = project(Math.max(...lats), Math.min(...lons), zz), [x2, y2] = project(Math.min(...lats), Math.max(...lons), zz)
          if (x2 - x1 < w * 0.8 && y2 - y1 < h * 0.72) { z = zz; break }
        }
      } else {
        const c = m.center || pins[0]
        center = c ? [c.lat, c.lon] : [39.5, -98.35]
        z = c ? 15 : 4
      }
      card.dataset.z = z
      card.dataset.c = JSON.stringify(center)
    }
    const [cx, cy] = project(center[0], center[1], z)
    const x0 = cx - w / 2, y0 = cy - h / 2
    const tiles = card.querySelector('.lw-map-tiles')
    const n = 2 ** z
    let html = ''
    for (let tx = Math.floor(x0 / TILE); tx <= Math.floor((x0 + w) / TILE); tx++) {
      for (let ty = Math.floor(y0 / TILE); ty <= Math.floor((y0 + h) / TILE); ty++) {
        if (ty < 0 || ty >= n) continue
        const wx = ((tx % n) + n) % n
        html += `<img src="https://tile.openstreetmap.org/${z}/${wx}/${ty}.png" alt="" draggable="false" style="left:${Math.round(tx * TILE - x0)}px;top:${Math.round(ty * TILE - y0)}px">`
      }
    }
    tiles.innerHTML = html
    const at = (lat, lon) => { const [x, y] = project(lat, lon, z); return [x - x0, y - y0] }
    const line = route.map(p => at(p[0], p[1]).map(v => v.toFixed(1)).join(',')).join(' ')
    let k = 0
    card.querySelector('.lw-map-svg').innerHTML = (line ? `<polyline points="${line}" class="lw-route-under"/><polyline points="${line}" class="lw-route"/>` : '') +
      pins.map(p => {
        const [x, y] = at(p.lat, p.lon)
        if (p.you) return `<g transform="translate(${x.toFixed(1)},${y.toFixed(1)})"><circle r="12" class="lw-you-halo"/><circle r="6.5" class="lw-you"/></g>`
        k++
        return `<g transform="translate(${x.toFixed(1)},${y.toFixed(1)})" class="lw-pin"><circle r="11"/>${pins.filter(q => !q.you).length > 1 ? `<text y="4">${k}</text>` : '<circle r="3.5" class="lw-pin-dot"/>'}</g>`
      }).join('')
  }

  // ── Meeting (drives meeting.js's recorder) ─────────────────────────────────
  function renderMeeting(d) {
    const m = d.meeting || {}
    const minutes = d.action === 'show' && m.minutes && typeof window.renderMarkdown === 'function'
      ? `<div class="lw-minutes md">${window.renderMarkdown(m.minutes)}</div>` : ''
    const when = m.started_at ? `${dayName(m.started_at)} · ${clock(m.started_at)}${m.duration_s ? ` · ${Math.round(m.duration_s / 60)} min` : ''}` : ''
    return `<div class="lw-card lw-meeting" data-live="meeting" data-action="${esc(d.action || 'show')}" data-at="${Number(d.at) || 0}" data-id="${esc(m.id || '')}">` +
      `<div class="lw-head"><span class="lw-rec"></span><b>${esc(m.title && m.title !== 'Meeting' ? m.title : 'Meeting')}</b><span class="lw-sub lw-me-clock">${esc(when)}</span></div>` +
      `<p class="lw-me-status">${d.action === 'show' ? (m.status === 'recording' ? 'Recording…' : 'Minutes') : d.action === 'stop' ? 'Stopping…' : 'Getting the microphone…'}</p>` +
      minutes +
      `<div class="lw-row"><button type="button" class="lw-btn lw-me-btn" data-lw="meeting" hidden></button>` +
      `<button type="button" class="lw-btn is-ghost" data-lw="meeting-open">Open Meetings</button></div></div>`
  }
  let voiceWasMuted = null
  function syncMeetings() {
    const rec = window.lunaMeeting
    for (const card of document.querySelectorAll('.lw-meeting')) {
      if (!rec) continue
      const state = rec.state()
      const mine = card.dataset.action !== 'show' || state === 'recording'
      if (!mine && card.dataset.action === 'show') continue
      const status = card.querySelector('.lw-me-status'), btn = card.querySelector('.lw-me-btn')
      card.classList.toggle('is-recording', state === 'recording')
      if (state === 'recording') {
        card.querySelector('.lw-me-clock').textContent = mmss(Date.now() - rec.startedAt())
        status.textContent = 'Recording — Luna isn’t listening to you meanwhile.'
        btn.hidden = false; btn.textContent = 'Stop & write minutes'; btn.dataset.act = 'stop'
      } else if (state === 'idle' || state === 'done' || state === 'error') {
        status.textContent = rec.status() || (state === 'done' ? 'Minutes ready.' : 'Not recording.')
        btn.hidden = false; btn.textContent = state === 'done' ? 'Record another' : 'Start recording'; btn.dataset.act = 'start'
      } else {
        status.textContent = rec.status() || 'Working…'
        btn.hidden = true
      }
    }
  }
  // Recording uses the mic; voice mode stays muted meanwhile so it doesn't answer the meeting.
  window.addEventListener('luna-meeting', e => {
    const s = e.detail?.state
    const voice = window.lunaVoice
    if (s === 'recording' && voice?.setMuted && voiceWasMuted === null) { voiceWasMuted = Boolean(voice.muted?.()); voice.setMuted(true) }
    if (s !== 'recording' && s !== 'starting' && voiceWasMuted !== null) { if (!voiceWasMuted) voice?.setMuted?.(false); voiceWasMuted = null }
    syncMeetings()
  })
  function startMeetingCards(root) {
    for (const card of root.querySelectorAll('.lw-meeting')) {
      const at = Number(card.dataset.at) * 1000
      const key = `lw-meeting-${card.dataset.action}-${card.dataset.at}`
      const fresh = at && Date.now() - at < 90000 && !sessionStorage.getItem(key)
      if (fresh && card.dataset.action === 'start') { sessionStorage.setItem(key, '1'); window.lunaMeeting?.start() }
      if (fresh && card.dataset.action === 'stop') { sessionStorage.setItem(key, '1'); window.lunaMeeting?.stop() }
    }
    syncMeetings()
  }

  // ── Dispatch ───────────────────────────────────────────────────────────────
  // ── Devices ("what devices can you see?") ──
  const DEVICE_ICON = {
    pc: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    screen: '<rect x="2.5" y="5" width="19" height="11.5" rx="2"/><path d="M9 20h6"/>',
    tv: '<rect x="2.5" y="4.5" width="19" height="12.5" rx="2"/><path d="M7 20.5h10"/>',
    phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
    tablet: '<rect x="4.5" y="2.5" width="15" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
    server: '<rect x="3.5" y="4" width="17" height="7" rx="2"/><rect x="3.5" y="13" width="17" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
    speaker: '<rect x="6" y="2.5" width="12" height="19" rx="2.5"/><circle cx="12" cy="14.5" r="3"/><path d="M12 7h.01"/>',
    camera: '<rect x="2.5" y="6" width="13" height="12" rx="2.5"/><path d="m15.5 11 6-3.5v9l-6-3.5"/>',
  }
  const deviceIcon = kind => `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${DEVICE_ICON[kind] || DEVICE_ICON.pc}</svg>`
  function renderDevices(d) {
    const groups = (Array.isArray(d.groups) ? d.groups : []).filter(Boolean)
    const online = groups.find(g => g.title === 'Network')?.online
    return `<div class="lw-card lw-devices"><div class="lw-head"><span class="lw-icon">${deviceIcon('pc')}</span><b>Devices</b>${online != null ? `<span class="lw-sub">${Number(online)} online</span>` : ''}</div>` +
      groups.map(g => `<section><h4>${esc(g.title)}</h4>${g.note ? `<p class="lw-note">${esc(g.note)}</p>` : ''}<ul>${(g.items || []).map(i =>
        `<li class="${i.on ? 'is-on' : ''}"><span class="lw-dev-icon">${deviceIcon(i.kind)}</span><span class="lw-dev-text"><b>${esc(i.name)}</b><small>${esc([i.detail, g.title === 'Network' && !i.on ? 'Offline' : ''].filter(Boolean).join(' · '))}</small></span><i class="lw-dot"></i></li>`).join('')}</ul></section>`).join('') + '</div>'
  }

  // ── Live news: the channel's own stream, playing in the reply ──
  // Only a fresh answer on the screen in front starts by itself; an old one, or a second copy behind the voice page,
  // shows a play button. Off screen, it stops.
  const LIVE_FRESH_S = 90
  function renderLive(d) {
    const chips = (Array.isArray(d.channels) ? d.channels : []).map(c => `<button type="button" class="nw-live-chip${c.key === d.channel ? ' is-on' : ''}" data-lw="live" data-channel="${esc(c.key)}">${esc(c.name)}</button>`).join('')
    return `<div class="lw-card lw-live" data-channel="${esc(d.channel)}" data-at="${Number(d.at) || 0}"><div class="nw-head"><span class="nw-live"><i></i>LIVE</span><span class="nw-label">News</span><button type="button" class="lw-live-stop" data-lw="live-stop">Stop</button></div>` +
      `<div class="lw-live-view">${livePoster()}</div><p class="lw-live-title"></p><div class="lw-live-chips">${chips}</div></div>`
  }
  const livePoster = (text = 'Play live news') => `<button type="button" class="lw-live-play" data-lw="live" aria-label="${esc(text)}"><svg viewBox="0 0 24 24" width="26" height="26" fill="currentColor" aria-hidden="true"><path d="M8 5.2v13.6a1 1 0 0 0 1.5.86l11-6.8a1 1 0 0 0 0-1.72l-11-6.8A1 1 0 0 0 8 5.2z"/></svg><span>${esc(text)}</span></button>`
  // The desktop and iPhone apps' page has no web address, which YouTube refuses to play on: there it goes through Luna's server.
  const livePlayer = id => /^(file|capacitor):$/.test(location.protocol)
    ? `${API()}/api/deskspace/player?v=${encodeURIComponent(id)}`
    : `https://www.youtube-nocookie.com/embed/${encodeURIComponent(id)}?autoplay=1&playsinline=1&rel=0`
  function stopLive(card, text) {
    card.dataset.run = ''
    card.classList.remove('is-playing')
    card.querySelector('.lw-live-view').innerHTML = livePoster(text)
  }
  async function playLive(card, channel = card.dataset.channel) {
    document.querySelectorAll('.lw-live.is-playing').forEach(other => { if (other !== card) stopLive(other) })
    const run = card.dataset.run = String(Math.random())
    card.dataset.channel = channel
    card.classList.add('is-playing')
    card.querySelectorAll('.nw-live-chip').forEach(b => b.classList.toggle('is-on', b.dataset.channel === channel))
    const view = card.querySelector('.lw-live-view'), title = card.querySelector('.lw-live-title')
    view.innerHTML = '<p class="lw-live-wait">Finding the live stream…</p>'
    title.textContent = ''
    let data = null, ok = false
    try {
      const res = await fetch(`${API()}/api/deskspace/live?channel=${encodeURIComponent(channel)}`)
      data = await res.json()
      ok = res.ok && Boolean(data?.video_id)
    } catch { /* said below */ }
    if (card.dataset.run !== run) return              // stopped, or another channel was picked meanwhile
    if (!ok) { stopLive(card, 'Try again'); title.textContent = data?.error || 'Couldn’t find the live stream.'; return }
    view.innerHTML = `<iframe src="${esc(livePlayer(data.video_id))}" title="${esc(data.title)}" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>`
    title.innerHTML = `${esc(data.title)} <a href="${esc(data.url)}" data-lw="open">Open on YouTube</a>`
  }
  const inFront = card => {
    const over = ['vision-intel', 'voice-only'].map(id => document.getElementById(id)).find(el => el && !el.hidden)
    return Boolean(card.getClientRects().length) && (!over || over.contains(card))
  }

  // ── A web page to read and talk about (server/services/browser/page_reader.py) ──
  const SAFE_URL = /^https?:\/\/[^\s"'<>]+$/i
  function renderPage(d) {
    if (!SAFE_URL.test(String(d.url || ''))) return ''
    const open = `<a class="lw-btn is-ghost" href="${esc(d.url)}" data-lw="open">Open original</a>`
    const head = `<div class="lw-head"><span class="lw-sub lw-page-site">${esc(d.site)}</span>${open}</div>`
    if (d.embed) return `<div class="lw-card lw-page is-site">${head}<iframe src="${esc(d.url)}" title="${esc(d.title)}" loading="lazy" sandbox="allow-scripts allow-same-origin allow-popups allow-forms" referrerpolicy="no-referrer"></iframe></div>`
    const blocks = (Array.isArray(d.blocks) ? d.blocks : []).map(b => b.kind === 'h' ? `<h4>${esc(b.text)}</h4>` : `<p${b.kind === 'li' ? ' class="is-li"' : ''}>${esc(b.text)}</p>`).join('')
    if (/^[\w-]{10,60}$/.test(String(d.view || ''))) {
      // Live in Luna's own browser (server/services/browser/site_view.py). The text below shows once that page has closed.
      const bar = `<button type="button" class="lw-site-btn" data-lw="site-back" aria-label="Back"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg></button>` +
        `<button type="button" class="lw-site-btn" data-lw="site-keys" aria-label="Keyboard"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2.5" y="6" width="19" height="12" rx="2.5"/><path d="M6.5 10h.01M10 10h.01M14 10h.01M17.5 10h.01M8 14h8"/></svg></button>`
      return `<div class="lw-card lw-page is-site is-live" data-view="${esc(d.view)}"><div class="lw-head">${bar}<span class="lw-sub lw-page-site">${esc(d.site)}</span>${open}</div>` +
        `<div class="lw-site" tabindex="0" role="application" aria-label="${esc(d.title)}"><img alt="" draggable="false"><span class="lw-site-wait">Opening the site</span></div>` +
        `<input class="lw-site-text" type="text" placeholder="Type into the page, then Enter" autocomplete="off" autocapitalize="off" hidden>` +
        `<div class="lw-page-body" hidden><h3>${esc(d.title)}</h3>${blocks}</div></div>`
    }
    const image = SAFE_URL.test(String(d.image || '')) ? `<img class="lw-page-img" src="${esc(d.image)}" alt="" referrerpolicy="no-referrer" onerror="this.remove()">` : ''
    return `<div class="lw-card lw-page">${head}<div class="lw-page-body">${image}<h3>${esc(d.title)}</h3>${blocks}</div></div>`
  }

  // ── A live page: pictures in, taps, scrolling and typing out ──
  const PASS_KEYS = new Set(['Enter', 'Backspace', 'Delete', 'Tab', 'Escape', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'PageUp', 'PageDown', 'Home', 'End'])
  function watchSite(card) {
    if (card.dataset.on) return
    card.dataset.on = '1'
    const stage = card.querySelector('.lw-site'), img = stage.querySelector('img'), box = card.querySelector('.lw-site-text')
    const url = new URL(`${API()}/api/site-view/${card.dataset.view}`, location.href)
    const ws = new WebSocket((window.lunaAuthUrl?.(url.href) || url.href).replace(/^http/, 'ws'))
    ws.binaryType = 'blob'
    const send = act => { if (ws.readyState === 1) ws.send(JSON.stringify(act)) }
    card.lunaSend = send
    let shown = '', size = ''
    const fit = () => {
      const w = stage.clientWidth, h = stage.clientHeight
      if (w < 50 || h < 50 || size === `${w}x${h}`) return
      size = `${w}x${h}`
      send({ do: 'size', w, h })
    }
    let fitting
    const sized = new ResizeObserver(() => { clearTimeout(fitting); fitting = setTimeout(fit, 200) })
    const gone = new MutationObserver(() => { if (!card.isConnected) ws.close() })   // the panel moved on to something else
    ws.onopen = () => { fit(); sized.observe(stage); gone.observe(document.body, { childList: true, subtree: true }); if (!card.isConnected) ws.close() }
    ws.onmessage = event => {
      if (typeof event.data === 'string') {
        const said = json(event.data) || {}
        if (SAFE_URL.test(String(said.url || ''))) {
          card.querySelector('.lw-page-site').textContent = new URL(said.url).hostname.replace(/^www\./, '')
          card.querySelector('[data-lw="open"]').href = said.url
        }
        if (said.editing !== undefined && matchMedia('(pointer: coarse)').matches) box.hidden = !said.editing
        return
      }
      const next = URL.createObjectURL(event.data)
      img.onload = img.onerror = () => { if (shown) URL.revokeObjectURL(shown); shown = next }
      img.src = next
      stage.classList.add('is-on')
    }
    ws.onclose = () => {
      sized.disconnect(); gone.disconnect()
      if (shown) URL.revokeObjectURL(shown)
      if (!card.isConnected) return
      stage.hidden = box.hidden = true                     // closed on the server: what Luna read stays
      card.querySelectorAll('.lw-site-btn').forEach(b => { b.hidden = true })
      card.classList.remove('is-live')
      card.querySelector('.lw-page-body').hidden = false
    }
    const at = e => { const r = img.getBoundingClientRect(); return { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height } }
    let from = null, moved = false, dy = 0, where = null, due = 0
    const scroll = (by, place) => {
      dy += by; where = place
      due ||= setTimeout(() => { send({ do: 'scroll', dy, ...where }); dy = 0; due = 0 }, 60)
    }
    stage.addEventListener('wheel', e => { e.preventDefault(); e.stopPropagation(); scroll(e.deltaY * (e.deltaMode ? 30 : 1), at(e)) }, { passive: false })
    stage.addEventListener('pointerdown', e => { from = e.clientY; moved = false; stage.setPointerCapture(e.pointerId) })
    stage.addEventListener('pointermove', e => {
      if (from === null) return
      if (!moved && Math.abs(e.clientY - from) < 8) return
      moved = true
      scroll(from - e.clientY, at(e))
      from = e.clientY
    })
    stage.addEventListener('pointerup', e => { if (from !== null && !moved) { send({ do: 'tap', ...at(e) }); stage.focus({ preventScroll: true }) } from = null })
    stage.addEventListener('pointercancel', () => { from = null })
    stage.addEventListener('keydown', e => {
      e.stopPropagation()
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (PASS_KEYS.has(e.key)) send({ do: 'key', key: e.key })
      else if ([...e.key].length === 1) send({ do: 'type', text: e.key })
      else return
      e.preventDefault()
    })
    stage.addEventListener('paste', e => { const text = e.clipboardData?.getData('text'); if (text) { e.preventDefault(); send({ do: 'type', text }) } })
    box.addEventListener('keydown', e => {
      e.stopPropagation()
      if (e.key !== 'Enter') return
      e.preventDefault()
      if (box.value) send({ do: 'type', text: box.value })
      send({ do: 'key', key: 'Enter' })
      box.value = ''
      box.blur()
    })
  }

  const RENDER = { page: renderPage, devices: renderDevices, live: renderLive, agenda: renderAgenda, reminders: renderReminders, music: renderMusic, map: renderMap, meeting: renderMeeting }
  const MARKERS = [
    ['weather', /<!--luna-weather:([\s\S]*?)-->/, d => window.renderWeather?.(d)],
    ['news', /<!--luna-news:([\s\S]*?)-->/, (d, o) => window.renderNews?.(d, o)],
    ['prices', /<!--luna-prices:([\s\S]*?)-->/, d => window.renderPriceCompare?.(d)],
    ['widget', /<!--luna-widget:([\s\S]*?)-->/, d => RENDER[d?.type]?.(d)],
    ['cards', /<!--luna-cards:([\s\S]*?)-->/, d => window.renderCards?.(d)],
  ]
  function fromReply(text, opts = {}) {
    const s = String(text || '')
    for (const [kind, re, render] of MARKERS) {
      const m = s.match(re)
      if (!m) continue
      const data = json(m[1])
      let html = ''
      try { html = data ? render(data, opts) || '' : '' } catch (error) { console.debug('[widgets]', kind, error) }
      if (html) return { html, kind: kind === 'widget' ? data.type : kind, src: m[1], data }
    }
    return { html: '', kind: '', src: '' }
  }

  function mount(root) {
    if (!root) return
    if (root.querySelector('.lw-music')) pollMusic()
    root.querySelectorAll('.lw-page.is-live').forEach(watchSite)
    root.querySelectorAll('.lw-map').forEach(card => requestAnimationFrame(() => drawMap(card)))
    if (root.querySelector('.lw-meeting')) startMeetingCards(root)
    root.querySelectorAll('.lw-live').forEach(card => {
      if (Date.now() / 1000 - Number(card.dataset.at) < LIVE_FRESH_S && inFront(card)) playLive(card)
    })
  }
  // The widget already says everything the text does.
  const standsAlone = kind => kind === 'devices' || kind === 'live'

  // Taps inside widgets (capture: before the chat's own link handler).
  document.addEventListener('click', async event => {
    const el = event.target.closest?.('[data-lw]')
    if (!el || !el.closest('.lw-card')) return
    event.preventDefault()
    event.stopPropagation()
    const what = el.dataset.lw
    if (what === 'open') {
      const href = el.getAttribute('href')
      if (window.electronAPI?.openUrl) window.electronAPI.openUrl(href)
      else window.open(href, '_blank', 'noopener')
    } else if (what === 'site-back') el.closest('.lw-page').lunaSend?.({ do: 'back' })
    else if (what === 'site-keys') {
      const box = el.closest('.lw-page').querySelector('.lw-site-text')
      box.hidden = !box.hidden
      if (!box.hidden) box.focus()
    } else if (what === 'live') playLive(el.closest('.lw-live'), el.dataset.channel)
    else if (what === 'live-stop') stopLive(el.closest('.lw-live'))
    else if (what === 'music') musicControl(el.dataset.act)
    else if (what === 'zoom') {
      const card = el.closest('.lw-map')
      card.dataset.z = Math.max(3, Math.min(18, Number(card.dataset.z) + Number(el.dataset.z)))
      drawMap(card)
    } else if (what === 'done') {
      el.classList.add('is-done')
      el.closest('li')?.classList.add('is-done')
      const res = await fetch(`${API()}/api/calendar/tasks/${Number(el.dataset.id)}/complete`, { method: 'PATCH' }).catch(() => null)
      if (!res?.ok) { el.classList.remove('is-done'); el.closest('li')?.classList.remove('is-done') }
    } else if (what === 'meeting') {
      if (el.dataset.act === 'stop') window.lunaMeeting?.stop()
      else window.lunaMeeting?.start()
    } else if (what === 'meeting-open') {
      window.lunaCloseVoiceOnly?.()
      window.lunaOpenMeeting?.()
    }
  }, true)

  // Live: music progress every second (status every 4 s), meeting clock.
  setInterval(() => {
    document.querySelectorAll('.lw-live.is-playing').forEach(card => { if (!inFront(card)) stopLive(card) })
    if (document.hidden) return
    const visible = [...document.querySelectorAll('.lw-music')].some(c => c.offsetParent)
    if (visible) { if (Date.now() - musicAt > 4000) pollMusic(); else paintMusic() }
    if (document.querySelector('.lw-meeting.is-recording')) syncMeetings()
  }, 1000)

  window.lunaWidgets = { fromReply, mount, standsAlone, livePlayer, livePlaying: root => Boolean(root?.querySelector('.lw-live.is-playing')) }
})()
