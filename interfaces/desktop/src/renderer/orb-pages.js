/**
 * The page beside the orb (voice-only screen). Today's overview is on Home (app.js).
 *
 *   swipe left  → RIGHT page: apps, each opens full screen:
 *                 Missions (goals Luna works on in the background) and Lab (ask Claude Code
 *                 to change Luna, approve its fixes) are chat threads with a frosted input bar;
 *                 Systems (PC, server, network) is a status board.
 *
 * The two pages sit side by side on one track (--vop-x): a swipe moves the orb and the
 * pages together, following the finger, and settles with an ease-out. Voice keeps running
 * on every page. Back (phone) or Esc closes an open app, then returns to the orb, then
 * leaves voice mode as before. Arrow keys switch pages. Data: /api/hud/* (server/routers/hud.py).
 */
'use strict'

;(function () {
  const API = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
  const root = document.getElementById('voice-only')
  if (!root) return

  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
  const md = s => (window.renderMarkdown ? window.renderMarkdown(String(s || '')) : `<p>${esc(s)}</p>`)
  const link = (text, url) => url ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(text)}</a>` : esc(text)
  const ago = ts => {
    const s = Math.max(0, Date.now() / 1000 - ts)
    return s < 60 ? 'just now' : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} d ago`
  }
  async function api(path, options = {}) {
    const res = await fetch(`${API}/api/hud${path}`, {
      ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    })
    const body = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(body?.detail?.message || body?.detail || `HTTP ${res.status}`)
    return body
  }

  // ── Icons (stroke SVG, currentColor) ──────────────────────────────────────
  const PATHS = {
    missions: '<path d="M12 3l2.4 5.2 5.6.6-4.2 3.8 1.2 5.6L12 15.4 7 18.2l1.2-5.6L4 8.8l5.6-.6z"/>',
    lab: '<path d="M9.5 3.5h5M10.5 3.5v5.2L5.2 18a1.8 1.8 0 0 0 1.6 2.6h10.4a1.8 1.8 0 0 0 1.6-2.6l-5.3-9.3V3.5"/><path d="M7.6 14.5h8.8"/>',
    systems: '<rect x="3.5" y="4" width="17" height="6" rx="1.6"/><rect x="3.5" y="14" width="17" height="6" rx="1.6"/><path d="M7 7h.01M7 17h.01M11 7h6M11 17h6"/>',
    back: '<path d="M15 5l-7 7 7 7"/>',
    send: '<path d="M12 19V5.5M6 11.5l6-6 6 6"/>',
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    x: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    minus: '<path d="M6.5 12h11"/>',
    checkCircle: '<circle cx="12" cy="12" r="9"/><path d="M8 12.3l2.8 2.8L16.2 9.5"/>',
    bell: '<path d="M6.5 16v-5a5.5 5.5 0 0 1 11 0v5l1.5 2H5z"/><path d="M10 20.5a2.2 2.2 0 0 0 4 0"/>',
    tasks: '<rect x="4" y="4" width="16" height="16" rx="4.5"/><path d="M8.5 12.2l2.4 2.4 4.6-4.8"/>',
    mail: '<rect x="3.5" y="5.5" width="17" height="13" rx="3"/><path d="M5 8l7 5 7-5"/>',
    work: '<rect x="3.5" y="7.5" width="17" height="12" rx="3"/><path d="M9 7.5V6a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v1.5M3.5 13h17"/>',
    box: '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/>',
    calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="3.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
    music: '<path d="M9 18V6l11-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="17.5" cy="16" r="2.5"/>',
    play: '<path d="M8 5.8v12.4a.8.8 0 0 0 1.2.7l10-6.2a.8.8 0 0 0 0-1.4l-10-6.2A.8.8 0 0 0 8 5.8z" fill="currentColor" stroke="none"/>',
    pause: '<rect x="6.5" y="5" width="4" height="14" rx="1.2" fill="currentColor" stroke="none"/><rect x="13.5" y="5" width="4" height="14" rx="1.2" fill="currentColor" stroke="none"/>',
    next: '<path d="M5.5 6.4v11.2a.8.8 0 0 0 1.2.7l8.6-5.6a.8.8 0 0 0 0-1.4L6.7 5.7a.8.8 0 0 0-1.2.7z" fill="currentColor" stroke="none"/><rect x="16.5" y="5.5" width="2.6" height="13" rx="1" fill="currentColor" stroke="none"/>',
    code: '<path d="M8.5 8l-4 4 4 4M15.5 8l4 4-4 4M13.5 5.5l-3 13"/>',
    stop: '<rect x="7" y="7" width="10" height="10" rx="2.2" fill="currentColor" stroke="none"/>',
    tool: '<path d="M14.5 6.5a4 4 0 0 0 5 5L13 18a2.1 2.1 0 0 1-3-3z"/><path d="M14.5 6.5L11 3 8 6l3.5 3.5"/>',
    refresh: '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3M19.5 4.5v4h-4"/>',
    chevron: '<path d="M9 6l6 6-6 6"/>',
    recipes: '<path d="M4.5 10.5h15v5.5a4 4 0 0 1-4 4h-7a4 4 0 0 1-4-4z"/><path d="M2.5 10.5h19M9 7c0-1.2 1-1.6 1-2.8M13.5 7c0-1.2 1-1.6 1-2.8"/>',
    timer: '<circle cx="12" cy="13.5" r="7.5"/><path d="M12 13.5V10M9.5 3h5M18.5 6.5l1.5-1.5"/>',
    trash: '<path d="M4.5 7h15M9.5 7V4.8h5V7M6.5 7l.9 12.2A1.5 1.5 0 0 0 8.9 20.6h6.2a1.5 1.5 0 0 0 1.5-1.4L17.5 7"/>',
    link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7L11.5 6.8"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.5-1.5"/>',
    star: '<path d="M12 4l2.3 4.9 5.2.6-3.9 3.6 1 5.2L12 15.8 7.4 18.3l1-5.2-3.9-3.6 5.2-.6z" fill="currentColor" stroke="none"/>',
    library: '<rect x="3.5" y="4" width="4.2" height="16" rx="1.2"/><rect x="9.7" y="4" width="4.2" height="16" rx="1.2"/><path d="M15.8 5.6l3.4-.9 3 14.6-3.4.9z"/>',
    file: '<path d="M7 3.5h6.5L18.5 8.5V19a1.5 1.5 0 0 1-1.5 1.5H7A1.5 1.5 0 0 1 5.5 19V5A1.5 1.5 0 0 1 7 3.5z"/><path d="M13.5 3.5v5h5M8.5 13h7M8.5 16.5h5"/>',
    note: '<rect x="4.5" y="3.5" width="15" height="17" rx="3"/><path d="M8.5 8.5h7M8.5 12h7M8.5 15.5h4"/>',
    you: '<circle cx="12" cy="8.5" r="3.5"/><path d="M5 19.5c1.2-3.3 3.9-5 7-5s5.8 1.7 7 5"/>',
    globe: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.4 2.4 3.5 5.3 3.5 8.5s-1.1 6.1-3.5 8.5c-2.4-2.4-3.5-5.3-3.5-8.5s1.1-6.1 3.5-8.5z"/>',
    pen: '<path d="M4.5 19.5l1-4L15.8 5.2a2 2 0 0 1 2.9 2.9L8.5 18.5z"/><path d="M14 7l3 3"/>',
    plus: '<path d="M12 5.5v13M5.5 12h13"/>',
    upload: '<path d="M12 15.5V4.5M7.5 9L12 4.5 16.5 9M5 15.5V18a1.5 1.5 0 0 0 1.5 1.5h11A1.5 1.5 0 0 0 19 18v-2.5"/>',
    search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>',
    shelf: '<path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
  }
  const icon = (name, size = 20) => `<svg class="ic ic-${name}" viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${PATHS[name]}</svg>`

  const APPS = [
    { id: 'missions', name: 'Missions', desc: 'Give Luna a goal; she works on it in the background' },
    { id: 'recipes', name: 'Recipes', desc: 'Cook step by step from real recipes: ingredients, timers, your saved dishes' },
    { id: 'library', name: 'Library', desc: 'Your notes, documents and saved pages; Luna searches them when you ask' },
    { id: 'lab', name: 'Lab', desc: 'Ask Claude Code to change Luna, approve its fixes' },
    { id: 'systems', name: 'Systems', desc: 'PC, server, containers and network' },
  ]

  // ── Markup ────────────────────────────────────────────────────────────────
  const right = document.createElement('section')
  right.className = 'vop vop-right'
  right.setAttribute('aria-label', 'Apps')
  right.innerHTML = `<div class="vop-scroll">
      <p class="vop-eyebrow">LUNA</p><h2 class="vop-title">Apps</h2>
      <div class="jx-tiles">${APPS.map(a => `
        <button class="jx-tile" type="button" data-app="${a.id}">
          <span class="jx-tile-icon">${icon(a.id, 28)}</span>
          <span class="jx-tile-text"><b>${a.name}</b><span>${a.desc}</span></span>
          <span class="jx-badge" data-badge="${a.id}"></span>
        </button>`).join('')}
      </div>
      <p class="vop-foot">Swipe right to go back to Luna.</p>
    </div>`

  const dots = document.createElement('div')
  dots.className = 'vop-dots'
  dots.setAttribute('aria-hidden', 'true')
  dots.innerHTML = '<span data-p="orb"></span><span data-p="right"></span>'

  const sheet = document.createElement('section')
  sheet.className = 'jx-sheet'
  sheet.hidden = true
  sheet.setAttribute('role', 'dialog')
  sheet.innerHTML = `<header class="jx-head"><button class="jx-back" type="button" aria-label="Back">${icon('back', 22)}</button>
      <h2 class="jx-title"></h2><span class="jx-live" aria-live="polite"></span></header>
      <div class="jx-body"></div>
      <form class="jx-composer" autocomplete="off" hidden>
        <textarea rows="1" aria-label="Message"></textarea>
        <button class="jx-send" type="submit" aria-label="Send" disabled>${icon('send', 20)}</button>
      </form>`
  root.append(right, dots, sheet)
  const sheetBody = sheet.querySelector('.jx-body')
  const composer = sheet.querySelector('.jx-composer')
  const input = composer.querySelector('textarea')
  const sendBtn = composer.querySelector('.jx-send')
  const live = sheet.querySelector('.jx-live')

  // ── Paging: one track, two pages side by side ───────────────────────────
  let page = 'orb'
  const ORDER = ['orb', 'right']
  const POS = { orb: 0, right: -1 }       // track offset in page widths
  let trackX = 0, anim = 0
  const width = () => root.clientWidth || window.innerWidth
  function setX(v) {
    trackX = v
    root.style.setProperty('--vop-x', `${v.toFixed(1)}px`)
  }
  function measure() {
    root.scrollLeft = root.scrollTop = 0          // the track moves the pages; the screen itself never scrolls
    root.style.setProperty('--vop-w', `${width()}px`)
    cancelAnimationFrame(anim)
    setX(POS[page] * width())
  }
  // Ease out to the page; a fast flick finishes sooner, like the finger threw it.
  function settle(velocity = 0) {
    cancelAnimationFrame(anim)
    const from = trackX, to = POS[page] * width()
    const dist = Math.abs(to - from)
    if (dist < 0.5) { setX(to); root.classList.remove('vop-moving'); return }
    const speed = Math.abs(velocity)                  // px per ms
    const dur = speed > 0.3 ? Math.max(220, Math.min(420, (dist / speed) * 2.2)) : 420
    const start = performance.now()
    root.classList.add('vop-moving')
    const step = now => {
      const t = Math.min(1, (now - start) / dur)
      setX(from + (to - from) * (1 - Math.pow(1 - t, 4)))
      if (t < 1) anim = requestAnimationFrame(step)
      else root.classList.remove('vop-moving')
    }
    anim = requestAnimationFrame(step)
  }
  function go(next, { instant = false, velocity = 0 } = {}) {
    if (!ORDER.includes(next)) return
    const changed = next !== page
    page = next
    root.dataset.page = page
    if (instant) { cancelAnimationFrame(anim); setX(POS[page] * width()) } else settle(velocity)
    if (!changed) return
    if (page === 'right') refreshBadges()
  }
  root.dataset.page = 'orb'
  measure()
  window.addEventListener('resize', () => { if (!root.hidden) measure() })
  root.addEventListener('scroll', () => { if (root.scrollLeft || root.scrollTop) root.scrollLeft = root.scrollTop = 0 })

  // Follow the finger (one page at most, with a rubber band at the ends), then settle on
  // the page the swipe was heading to. Only clearly horizontal swipes count; vertical ones scroll.
  let touch = null
  root.addEventListener('touchstart', e => {
    if (!sheet.hidden || e.touches.length !== 1 || root.dataset.phase === 'scanning') return
    const t = e.touches[0]
    touch = { x: t.clientX, y: t.clientY, at: Date.now(), dir: null, base: POS[page] * width(), from: page, samples: [] }
  }, { passive: true })
  root.addEventListener('touchmove', e => {
    if (!touch) return
    const t = e.touches[0]
    const dx = t.clientX - touch.x, dy = t.clientY - touch.y
    if (!touch.dir) {
      if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return
      touch.dir = Math.abs(dx) > Math.abs(dy) * 1.3 ? 'h' : 'v'
      if (touch.dir === 'h') {
        cancelAnimationFrame(anim)
        touch.base = trackX - dx                       // pick the track up where it is
        root.classList.add('vop-moving')
        if (touch.from === 'orb' && dx < 0) refreshBadges()   // the page coming in should already show its content
      }
    }
    if (touch.dir !== 'h') return
    const w = width()
    const lo = -w, hi = 0
    let x = touch.base + dx
    if (x > hi) x = hi + (x - hi) * 0.22
    if (x < lo) x = lo + (x - lo) * 0.22
    setX(x)
    touch.samples.push([Date.now(), t.clientX])
    if (touch.samples.length > 6) touch.samples.shift()
  }, { passive: true })
  root.addEventListener('touchend', e => {
    if (!touch) return
    const t = e.changedTouches[0]
    const dx = t.clientX - touch.x, dy = t.clientY - touch.y
    const tr = touch
    touch = null
    // Some phones deliver a quick swipe as just start + end, with no moves: judge it from the end point.
    const horizontal = tr.dir ? tr.dir === 'h' : Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy) * 1.3
    if (!horizontal) { root.classList.remove('vop-moving'); return }
    const s = tr.samples
    const v = s.length > 1 ? (s[s.length - 1][1] - s[0][1]) / Math.max(1, s[s.length - 1][0] - s[0][0])
      : dx / Math.max(1, Date.now() - tr.at)
    const w = width()
    const fromIdx = ORDER.indexOf(tr.from)
    let idx
    if (!tr.dir) idx = fromIdx + (dx > 0 ? -1 : 1)
    else {
      // Where the track is heading (position + a bit of momentum) picks the page, one step at most.
      const aim = (trackX + v * 220) / w
      idx = ORDER.indexOf(ORDER.reduce((a, b) => Math.abs(POS[a] - aim) < Math.abs(POS[b] - aim) ? a : b))
      idx = Math.max(fromIdx - 1, Math.min(fromIdx + 1, idx))
    }
    go(ORDER[Math.max(0, Math.min(ORDER.length - 1, idx))], { velocity: v })
  })
  root.addEventListener('touchcancel', () => { if (touch) { touch = null; settle() } })
  dots.addEventListener('click', e => { const p = e.target.dataset?.p; if (p) go(p) })
  document.addEventListener('keydown', e => {
    if (root.hidden || e.target.closest?.('input, textarea')) return
    if (e.key === 'Escape' && !sheet.hidden) { e.preventDefault(); e.stopImmediatePropagation(); if (!appBack()) closeApp(); return }
    if (!sheet.hidden) return
    if (e.key === 'ArrowLeft') go(ORDER[Math.max(0, ORDER.indexOf(page) - 1)])
    if (e.key === 'ArrowRight') go(ORDER[Math.min(ORDER.length - 1, ORDER.indexOf(page) + 1)])
  }, true)

  // Back: close the app, then go back to the orb, then leave voice mode.
  const closeVoice = window.lunaCloseVoiceOnly
  window.lunaCloseVoiceOnly = () => {
    if (root.hidden) return false
    if (!sheet.hidden && app) { if (!appBack()) closeApp(); return true }
    if (page !== 'orb') { go('orb'); return true }
    return closeVoice ? closeVoice() : false
  }

  // ── Right page: app tiles with live badges ────────────────────────────────
  async function refreshBadges() {
    const set = (id, text, hot) => {
      const b = right.querySelector(`[data-badge="${id}"]`)
      b.textContent = text || ''
      b.classList.toggle('is-hot', Boolean(hot))
    }
    api('/missions').then(d => {
      const active = d.missions.filter(m => ['running', 'waiting', 'queued'].includes(m.status))
      const waiting = d.missions.some(m => m.status === 'waiting')
      set('missions', waiting ? 'needs OK' : active.length ? `${active.length} running` : '', waiting)
    }).catch(() => {})
    api('/lab').then(d => {
      const n = d.self_fix.filter(t => t.waiting_on_you).length
      set('lab', n ? `${n} for you` : '', n > 0)
    }).catch(() => {})
    api('/recipes/active').then(d => {
      const r = d.active
      set('recipes', r ? `Step ${r.step + 1}/${r.steps.length}` : '', Boolean(r))
    }).catch(() => {})
    api('/systems').then(d => {
      const bad = systemProblems(d)
      set('systems', bad.length ? `${bad.length} issue${bad.length > 1 ? 's' : ''}` : 'all good', bad.length > 0)
    }).catch(() => set('systems', '', false))
  }
  right.addEventListener('click', e => {
    const tile = e.target.closest('.jx-tile')
    if (tile) openApp(tile.dataset.app)
  })

  // ── App sheets ────────────────────────────────────────────────────────────
  const PLACEHOLDER = { missions: 'Give Luna a mission…', lab: 'Ask Claude Code to change Luna…', recipes: 'What do you want to cook?',
    library: 'Search, or paste a link' }
  // The Library is also a page of its own (Knowledge base in the side bar): the same sheet, moved there
  // while that page is open and the voice screen isn't.
  const knowledgeView = document.getElementById('view-knowledge')
  let onPage = false
  const showing = () => !root.hidden || onPage
  function syncKnowledgePage() {
    const want = Boolean(knowledgeView) && root.hidden && !knowledgeView.classList.contains('is-hidden')
    if (want === onPage) return
    onPage = want
    if (want) {
      knowledgeView.append(sheet)
      openApp('library')
      sheet.querySelector('.jx-title').textContent = 'Knowledge base'
    } else {
      closeApp()
      clearTimeout(closing)
      sheet.hidden = true
      sheet.classList.remove('is-closing')
      root.append(sheet)
    }
  }
  let app = null, appTimer = 0, closing = 0, lastHtml = ''
  function openApp(id, view = null) {
    clearTimeout(closing)
    app = id
    recipeView = id === 'recipes' ? view : null
    if (id === 'library') libReset(view)
    else { galaxy.el.remove(); sheet.classList.remove('lb-reading', 'lb-panel-open') }
    plusBtn.hidden = id !== 'library'
    libMenu.hidden = true
    lastHtml = ''
    sheet.hidden = false
    sheet.classList.remove('is-closing')
    sheet.dataset.app = id
    sheet.querySelector('.jx-title').textContent = APPS.find(a => a.id === id).name
    const chat = id in PLACEHOLDER
    sheet.classList.toggle('has-composer', chat)
    composer.hidden = !chat
    input.placeholder = PLACEHOLDER[id] || ''
    input.value = ''
    fitInput()
    live.textContent = ''
    sheetBody.innerHTML = '<p class="vop-empty">Loading…</p>'
    root.classList.add('jx-open')
    refreshApp(true)
  }
  function closeApp() {
    clearTimeout(appTimer)
    app = null
    modePill.hidden = true
    libMenu.hidden = true
    input.blur()
    sheet.classList.add('is-closing')
    closing = setTimeout(() => { sheet.hidden = true; sheet.classList.remove('is-closing') }, 240)
    root.classList.remove('jx-open')
    refreshBadges()
  }
  sheet.querySelector('.jx-back').addEventListener('click', () => { if (!appBack() && !onPage) closeApp() })
  // Back inside an app (a recipe → the recipe list) before closing it.
  function appBack() {
    if (app === 'library') return libBack()
    if (app !== 'recipes' || !recipeView) return false
    recipeView = null
    lastHtml = ''
    drawRecipesView(true)
    return true
  }

  async function refreshApp(first = false) {
    clearTimeout(appTimer)
    if (!app || !showing()) return
    const id = app
    let next = 15000
    try {
      if (id === 'missions') next = await drawMissions(first)
      else if (id === 'lab') next = await drawLab(first)
      else if (id === 'recipes') next = await drawRecipes(first)
      else if (id === 'library') next = await drawLibrary(first)
      else next = await drawSystems()
      if (live.dataset.sticky !== '1') live.textContent = ''
    } catch (err) {
      live.textContent = 'offline'
      if (first) sheetBody.innerHTML = `<p class="vop-empty">Couldn’t load: ${esc(err.message)}</p>`
    }
    if (app === id) appTimer = setTimeout(refreshApp, next)
  }
  const say = (text, ms = 5000) => {
    live.textContent = text
    live.dataset.sticky = '1'
    setTimeout(() => { if (live.textContent === text) { live.textContent = ''; live.dataset.sticky = '' } }, ms)
  }

  // Redraw the thread only when it changed, keeping open step lists and the scroll position
  // (pinned to the newest message if you were already at the bottom).
  function setThread(html, first, pin = 'bottom') {
    if (html === lastHtml) return
    lastHtml = html
    const open = [...sheetBody.querySelectorAll('details[open][data-key]')].map(d => d.dataset.key)
    const shut = [...sheetBody.querySelectorAll('details:not([open])[data-key]')].map(d => d.dataset.key)
    const atBottom = sheetBody.scrollHeight - sheetBody.scrollTop - sheetBody.clientHeight < 140
    const top = sheetBody.scrollTop
    sheetBody.innerHTML = html
    open.forEach(k => sheetBody.querySelector(`details[data-key="${CSS.escape(k)}"]`)?.setAttribute('open', ''))
    shut.forEach(k => sheetBody.querySelector(`details[data-key="${CSS.escape(k)}"]`)?.removeAttribute('open'))
    if (pin === 'bottom') sheetBody.scrollTop = first || atBottom ? sheetBody.scrollHeight : top
    else if (first) sheetBody.scrollTop = 0
    else sheetBody.scrollTop = top
  }
  const hero = (ic, title, text, suggestions) => `<div class="ct-hero">
      <div class="ct-hero-icon">${icon(ic, 30)}</div><h3>${title}</h3><p>${text}</p>
      <div class="ct-suggest">${suggestions.map(s => `<button type="button" data-suggest="${esc(s)}">${esc(s)}</button>`).join('')}</div></div>`
  const avatar = who => who === 'code' ? `<span class="ct-ava is-code">${icon('code', 16)}</span>` : '<span class="ct-ava is-luna"></span>'

  // Composer: grows with the text; Enter sends on a keyboard, makes a new line on touch.
  const coarse = window.matchMedia?.('(pointer: coarse)').matches
  function fitInput() {
    input.style.height = 'auto'
    input.style.height = `${Math.min(input.scrollHeight, 160)}px`
    sendBtn.disabled = !input.value.trim()
  }
  input.addEventListener('input', fitInput)
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey && !coarse && !e.isComposing) { e.preventDefault(); composer.requestSubmit() }
  })
  // iPad/iPhone: the keyboard covers the page instead of shrinking it; lift the bar above it.
  const fitKeyboard = () => {
    const vv = window.visualViewport
    const covered = vv.scale > 1.01 ? 0 : sheet.getBoundingClientRect().bottom - vv.offsetTop - vv.height
    sheet.style.setProperty('--kb', `${Math.max(0, Math.round(covered))}px`)
  }
  for (const type of ['resize', 'scroll']) window.visualViewport?.addEventListener(type, fitKeyboard)
  composer.addEventListener('submit', async e => {
    e.preventDefault()
    const text = input.value.trim()
    if (!text || !app) { input.focus(); return }
    if (app === 'recipes') { startRecipe(text); return }
    if (app === 'library') { libSubmit(text); return }
    sendBtn.disabled = true
    try {
      if (app === 'missions') await api('/missions', { method: 'POST', body: JSON.stringify({ goal: text }) })
      if (app === 'lab') {
        const t = await api('/lab/request', { method: 'POST', body: JSON.stringify({ text }) })
        say(`Filed #${t.ref}: Claude Code picks it up within a minute`, 8000)
      }
      input.value = ''
      fitInput()
      if (coarse) input.blur()
      await refreshApp()
      sheetBody.scrollTop = sheetBody.scrollHeight
    } catch (err) {
      say(err.message)
      sendBtn.disabled = false
    }
  })

  sheetBody.addEventListener('click', async e => {
    const btn = e.target.closest('button')
    if (!btn) return
    if (btn.dataset.suggest) { input.value = btn.dataset.suggest; fitInput(); input.focus(); return }
    if (btn.dataset.r) { recipeClick(btn); return }
    if (btn.dataset.l) { libClick(btn); return }
    btn.disabled = true
    try {
      if (btn.dataset.confirm) {
        await fetch(`${API}/api/chat/confirm/${encodeURIComponent(btn.dataset.confirm)}`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ approved: btn.dataset.ok === '1' }),
        })
      } else if (btn.dataset.cancel) {
        await api(`/missions/${btn.dataset.cancel}/cancel`, { method: 'POST' })
      } else if (btn.dataset.move) {
        const label = btn.dataset.label
        // Deploying is the one thing here that changes Luna: ask for a second tap.
        if (btn.dataset.move === 'Approved' && btn.dataset.armed !== '1') {
          btn.dataset.armed = '1'
          btn.textContent = 'Tap again to deploy'
          setTimeout(() => { btn.dataset.armed = ''; btn.textContent = label }, 4000)
          return
        }
        await api(`/lab/${btn.dataset.ref}/move`, { method: 'POST', body: JSON.stringify({ status: btn.dataset.move }) })
        say(`#${btn.dataset.ref}: ${label}`)
      } else if (btn.dataset.wake) {
        say('Waking Ollama on the PC…', 20000)
        const r = await api('/systems/wake-ollama', { method: 'POST' })
        say(r.ok ? 'Ollama is awake' : `Couldn’t wake it (${r.ollama})`)
      } else return
      refreshApp()
    } catch (err) {
      say(err.message)
    } finally { btn.disabled = false }
  })

  // Missions: your goal on the right, Luna's work and answer on the left.
  const STATUS = { queued: 'Waiting in line', running: 'Working', waiting: 'Needs your OK', done: 'Done', failed: 'Failed', cancelled: 'Stopped' }
  const STEP_ICON = { ok: 'check', error: 'x', declined: 'minus' }
  function missionHtml(m) {
    const active = ['queued', 'running', 'waiting'].includes(m.status)
    const steps = m.steps.map(s => `<li class="st-${esc(s.state)}">${STEP_ICON[s.state] ? icon(STEP_ICON[s.state], 14) : '<i class="ct-spin"></i>'}
        <span>${esc(s.label)}${s.summary ? `<em>${esc(s.summary)}</em>` : ''}</span></li>`).join('')
    const now = m.steps.length ? m.steps[m.steps.length - 1] : null
    const working = active && !m.confirm
      ? `<p class="ct-working"><span class="ct-shimmer">${m.status === 'queued' ? 'Waiting for the mission before it…' : now && now.state === 'running' ? `${esc(now.label)}…` : 'Thinking…'}</span></p>` : ''
    return `<div class="ct-turn">
      <div class="ct-user">${esc(m.goal)}</div>
      <div class="ct-bot">${avatar('luna')}<div class="ct-msg">
        <p class="ct-name">Luna <i class="ct-pill ms-${esc(m.status)}">${STATUS[m.status] || esc(m.status)}</i><time>${ago(m.created)}</time></p>
        ${steps ? `<details class="ct-steps" data-key="m-${esc(m.id)}"${active ? ' open' : ''}><summary>${icon('tool', 15)}Used ${m.steps.length} tool${m.steps.length > 1 ? 's' : ''}${icon('chevron', 14)}</summary><ol>${steps}</ol></details>` : ''}
        ${m.confirm ? `<div class="ct-confirm"><p>${esc(m.confirm.message)}</p><div>
          <button type="button" class="jx-btn" data-confirm="${esc(m.confirm.id)}" data-ok="1">${icon('check', 16)}Approve</button>
          <button type="button" class="jx-btn is-quiet" data-confirm="${esc(m.confirm.id)}" data-ok="0">${icon('x', 16)}Decline</button></div></div>` : ''}
        ${working}
        ${m.result && !active ? `<div class="ct-answer md">${md(m.result)}</div>` : m.result ? `<div class="ct-answer ct-draft">${esc(m.result.slice(-400))}</div>` : ''}
        ${m.error ? `<p class="ct-error">${esc(m.error)}</p>` : ''}
        ${active ? `<button type="button" class="ct-chip" data-cancel="${esc(m.id)}">${icon('stop', 14)}Stop</button>` : ''}
      </div></div></div>`
  }
  async function drawMissions(first) {
    const { missions } = await api('/missions')
    const ordered = [...missions].sort((a, b) => (a.created || 0) - (b.created || 0))
    setThread(ordered.length ? `<div class="ct-thread">${ordered.map(missionHtml).join('')}</div>`
      : hero('missions', 'What should Luna work on?', 'She uses her tools on her own, asks before anything risky, and tells you when it’s done.', [
        'Research standing desks under $400 and email me the top 3',
        'Go through my unread mail and tell me what needs a reply',
        'Find a free 2-hour block this week for deep work',
      ]), first)
    return missions.some(m => ['queued', 'running', 'waiting'].includes(m.status)) ? 2000 : 15000
  }

  // Lab: your requests on the right with Claude Code's progress under them; problems Luna
  // found in herself come in as messages from her. Oldest first, newest at the bottom.
  function ticketHtml(t) {
    const actions = t.actions.length ? `<div class="ct-actions">${t.actions.map(a => `<button type="button" class="jx-btn ${a.status === 'Approved' ? '' : 'is-quiet'}" data-ref="${t.ref}" data-move="${esc(a.status)}" data-label="${esc(a.label)}">${esc(a.label)}</button>`).join('')}</div>` : ''
    const state = `<i class="ct-pill lab-${esc((t.status || '').toLowerCase().replace(/[^a-z]+/g, '-'))}">${esc(t.status)}</i>`
    const ref = link(`#${t.ref}`, t.url)
    const busy = ['fixing', 'deploying', 'ready for fix', 'approved'].includes((t.status || '').toLowerCase())
    const body = `<p>${busy ? `<span class="ct-shimmer">${esc(t.meaning)}</span>` : esc(t.meaning)}</p>${actions}`
    return t.request
      ? `<div class="ct-turn${t.waiting_on_you ? ' is-yours' : ''}"><div class="ct-user">${esc(t.subject)}</div>
          <div class="ct-bot">${avatar('code')}<div class="ct-msg"><p class="ct-name">Claude Code ${state}<time>${ref}</time></p>${body}</div></div></div>`
      : `<div class="ct-turn${t.waiting_on_you ? ' is-yours' : ''}"><div class="ct-bot">${avatar('luna')}<div class="ct-msg">
          <p class="ct-name">Luna ${state}<time>${ref}</time></p><p class="ct-lead">I found a problem in myself: <b>${esc(t.subject)}</b></p>${body}</div></div></div>`
  }
  async function drawLab(first) {
    const d = await api('/lab')
    const tickets = [...d.self_fix].sort((a, b) => a.ref - b.ref)
    const notes = Object.entries(d.notes || {}).map(([k, v]) => `<li><i>${esc(k)}</i>${esc(v)}</li>`).join('')
    const work = [...d.work.map(w => `<li><i>${esc(w.source)}</i>${link(w.title, w.url)}<span>${esc(w.detail)}${w.blocked ? ' · blocked' : ''}</span></li>`),
      ...d.github.map(g => `<li><i>Pull request</i>${link(g.title, g.url)}<span>${esc(g.detail)}</span></li>`)]
    const box = work.length || notes ? `<details class="ct-workbox" data-key="work"><summary>${icon('work', 16)}Your work<em>${work.length}</em>${icon('chevron', 14)}</summary>
        <ul class="gl-list">${work.join('')}</ul>${notes ? `<ul class="ct-notes">${notes}</ul>` : ''}</details>` : ''
    setThread(box + (tickets.length ? `<div class="ct-thread">${tickets.map(ticketHtml).join('')}</div>`
      : hero('lab', 'Ask Claude Code to change Luna', 'It works on a copy of Luna on the server, runs the tests and posts the change here for your OK before anything goes live.', [
        'Make the weather card show tomorrow’s high',
        'Add a "Later this week" card to the Today page',
      ])), first)
    return d.self_fix.some(t => ['fixing', 'ready for fix', 'approved', 'deploying'].includes((t.status || '').toLowerCase())) ? 5000 : 20000
  }

  // Systems
  function systemProblems(d) {
    const bad = []
    if (d.pc?.state !== 'online') bad.push('PC offline')
    const s = d.server
    if (!s) bad.push('no server data')
    else {
      if ((s.containers.counts.unhealthy || 0) + (s.containers.counts.stopped || 0)) bad.push('containers')
      if (s.diagnostics.overall === 'critical') bad.push('diagnostics')
      if (s.internet && s.internet !== 'online') bad.push('internet')
    }
    return bad
  }
  const bar = (label, v, unit = '%', max = 100) => {
    const pct = v == null ? 0 : Math.min(100, (v / max) * 100)
    const level = pct >= 90 ? 'is-bad' : pct >= 75 ? 'is-warn' : ''
    return `<div class="sy-bar ${level}"><span>${label}</span><b>${v == null ? '—' : Math.round(v) + unit}</b><i><s style="width:${pct.toFixed(0)}%"></s></i></div>`
  }
  async function drawSystems() {
    const d = await api('/systems')
    const pc = d.pc, s = d.server, l = d.luna
    const dot = ok => `<i class="sy-dot ${ok === true ? 'is-ok' : ok === false ? 'is-bad' : 'is-warn'}"></i>`
    const pcCard = `<article class="gl-card sy-card"><h3>${dot(pc.state === 'online')}RTX PC</h3>
        <p><b>${pc.state === 'online' ? 'Online' : pc.state === 'offline' ? 'Offline' : 'Unknown'}</b> · Ollama ${esc(pc.ollama)}${pc.loaded?.length ? ` · ${esc(pc.loaded.join(', '))}` : ''}</p>
        ${pc.note ? `<p class="gl-none">${esc(pc.note)}</p>` : ''}
        ${pc.state === 'online' && pc.ollama === 'asleep' ? `<button type="button" class="jx-btn" data-wake="1">${icon('refresh', 16)}Wake Ollama</button>` : ''}</article>`
    const serverCard = s ? `<article class="gl-card sy-card"><h3>${dot(s.diagnostics.overall !== 'critical')}Server</h3>
        ${bar('CPU', s.cpu)}${bar('Memory', s.mem)}${bar('Disk', s.disk)}${bar('Temp', s.temp_c, '°C', 95)}
        <p class="sy-facts"><span>Internet ${esc(s.internet || '—')}</span><span>Tailscale ${esc(s.tailscale.online ?? '—')}/${esc(s.tailscale.total ?? '—')} online</span><span>Apps ${esc(s.apps.online ?? '—')}/${esc(s.apps.total ?? '—')}</span></p></article>`
      : `<article class="gl-card sy-card"><h3>${dot(false)}Server</h3><p class="gl-none">${esc(d.server_note)}</p></article>`
    const containers = s ? `<article class="gl-card"><h3>Containers<em>${esc(s.containers.counts.running ?? 0)}/${esc(s.containers.counts.total ?? 0)}</em></h3>
        <ul class="sy-containers">${s.containers.items.map(c => `<li>${dot(c.level === 'ok' ? true : c.level === 'error' ? false : null)}<b>${esc(c.name)}</b><span>${esc(c.status || c.state)}</span></li>`).join('')}</ul></article>` : ''
    const issues = s && s.diagnostics.issues.length ? `<article class="gl-card gl-urgent"><h3>Diagnostics<em>${s.diagnostics.issues.length}</em></h3>
        <ul class="gl-list">${s.diagnostics.issues.map(i => `<li><i>${esc(i.severity)}</i>${esc(i.problem)}<span>${esc(i.resolution)}</span></li>`).join('')}</ul></article>` : ''
    const sec = s?.security?.headline ? `<article class="gl-card"><h3>${dot(s.security.overall === 'ok' || s.security.overall === 'healthy' ? true : null)}Security</h3><p>${esc(s.security.headline)}</p></article>` : ''
    const luna = `<article class="gl-card"><h3>${dot(!l.problems_24h.length)}Luna</h3>
        <p class="sy-facts"><span>Version ${esc(l.revision)}</span><span>Up ${Math.round(l.uptime_s / 3600)} h</span><span>Model ${esc(l.model)}</span>${l.missions_running ? `<span>${l.missions_running} mission running</span>` : ''}</p>
        ${l.problems_24h.length ? `<ul class="gl-list">${l.problems_24h.map(p => `<li>${esc(p.title)}<span>${p.count}× in 24 h · ${esc(p.category)}${p.ticket ? ` · ticket #${p.ticket}` : ''}</span></li>`).join('')}</ul>` : '<p class="gl-none">No problems in the last 24 h.</p>'}</article>`
    sheetBody.innerHTML = `<div class="sy-grid">${pcCard}${serverCard}${issues}${luna}${containers}${sec}</div>
      <p class="vop-foot">Checked ${new Date(d.checked * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', second: '2-digit' })}</p>`
    return 10000
  }

  // ── Recipes: cooking card on the orb, the Recipes app, voice commands ─────
  // A recipe isn't a one-off reply: once you ask for one it's saved, and the card on the orb
  // (step, timer, back/next) stays until you finish, whatever else you talk about.
  let cooking = null            // the recipe being cooked (/recipes/active)
  let recipeView = null         // in the Recipes app: null = the list, else that recipe's id
  let recipeList = []
  let pendingRecipe = ''        // a recipe being looked up
  let cookTimer = 0
  let announced = localStorage.getItem('luna-timer-said') || ''
  const fmt = sec => { sec = Math.max(0, Math.round(sec)); return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}` }
  const metaOf = r => [r.time, r.servings ? `serves ${r.servings}` : '', `${r.steps.length} steps`].filter(Boolean)
  const sourceOf = r => {
    const s = r.source || {}
    if (s.how === 'luna' || !s.url) return '<span class="rc-src is-luna">Written by Luna · no recipe page found, check amounts</span>'
    const stars = s.rating ? ` · ${icon('star', 12)}${s.rating}${s.votes ? ` (${Number(s.votes).toLocaleString()})` : ''}` : ''
    return `<a class="rc-src" href="${esc(s.url)}" target="_blank" rel="noopener">${icon('link', 13)}${esc(s.site)}${s.author ? ` · ${esc(s.author)}` : ''}${stars}</a>`
  }

  const cookCard = document.createElement('section')
  cookCard.className = 'ck-card'
  cookCard.hidden = true
  root.append(cookCard)        // an orb layer: it slides with the orb
  // Taps on the card are the card's, not the orb's (hold = mute, double tap = wake word).
  for (const type of ['pointerdown', 'pointerup']) cookCard.addEventListener(type, e => e.stopPropagation())

  async function pollCooking() {
    clearTimeout(cookTimer)
    if (root.hidden) return
    try {
      const d = await api('/recipes/active')
      if ((d.active?.updated || 0) !== (cooking?.updated || 0) || (d.active?.id || '') !== (cooking?.id || '')) {
        cooking = d.active
        drawCookCard()
        if (app === 'recipes') refreshApp()
      }
    } catch { /* offline: keep what's shown */ }
    cookTimer = setTimeout(pollCooking, cooking ? 3000 : 6000)
  }

  function applyRecipe(r) {     // after any change: list, card and open view agree
    if (!r) return
    const i = recipeList.findIndex(x => x.id === r.id)
    if (i >= 0) recipeList[i] = r; else recipeList.unshift(r)
    if (r.status === 'cooking') {
      recipeList.forEach(x => { if (x.id !== r.id && x.status === 'cooking') x.status = 'paused' })
      cooking = r
    } else if (cooking?.id === r.id) cooking = null
    drawCookCard()
    if (app === 'recipes') drawRecipesView(false)
  }
  async function recipeCall(id, path, body = {}, method = 'POST') {
    const r = await api(`/recipes/${id}${path}`, { method, body: JSON.stringify(body) })
    applyRecipe(r)
    return r
  }

  const timerChip = (r, cls = 'ck-timer') => {
    const s = r.steps[r.step]
    if (r.timer) return `<button type="button" class="${cls} is-on" data-ck="timer-cancel" data-r="timer-cancel" data-ends="${r.timer.ends}">${icon('timer', 16)}<span class="ck-left">${fmt(r.timer.ends - Date.now() / 1000)}</span></button>`
    if (s?.minutes) return `<button type="button" class="${cls}" data-ck="timer" data-r="timer">${icon('timer', 16)}${s.minutes} min</button>`
    return '<span class="ck-spacer"></span>'
  }
  function drawCookCard() {
    const r = cooking
    root.classList.toggle('has-cooking', Boolean(r))
    cookCard.hidden = !r
    if (!r) { cookCard.innerHTML = ''; cookCard.dataset.key = ''; return }
    const i = r.step, n = r.steps.length
    const key = `${r.id}|${i}|${r.timer?.ends || ''}|${r.updated}`
    if (cookCard.dataset.key === key) return
    cookCard.dataset.key = key
    cookCard.innerHTML = `
      <button type="button" class="ck-open" data-ck="open" aria-label="Open the recipe">
        <span class="ck-eyebrow">${icon('recipes', 14)}COOKING · STEP ${i + 1} OF ${n}</span>
        <b class="ck-title">${esc(r.title)}</b>
        <span class="ck-step">${esc(r.steps[i].text)}</span>
      </button>
      <div class="ck-row">
        <button type="button" class="ck-btn" data-ck="back" aria-label="Previous step"${i === 0 ? ' disabled' : ''}>${icon('back', 18)}</button>
        ${timerChip(r)}
        <button type="button" class="ck-btn ck-next" data-ck="next">${i + 1 >= n ? 'Finish' : 'Next'}${icon('chevron', 16)}</button>
      </div>
      <i class="ck-progress"><s style="width:${(((i + 1) / n) * 100).toFixed(1)}%"></s></i>`
  }
  cookCard.addEventListener('click', async e => {
    const b = e.target.closest('[data-ck]')
    if (!b || !cooking) return
    const id = cooking.id
    b.disabled = true
    try {
      if (b.dataset.ck === 'open') openApp('recipes', id)
      else if (b.dataset.ck === 'next' || b.dataset.ck === 'back') await recipeCall(id, '/step', { action: b.dataset.ck })
      else if (b.dataset.ck === 'timer') await recipeCall(id, '/timer')
      else if (b.dataset.ck === 'timer-cancel') await recipeCall(id, '/timer', { cancel: true })
    } catch (err) { flashReply(err.message) } finally { b.disabled = false }
  })
  const flashReply = text => { const el = document.getElementById('vo-reply'); if (el) el.textContent = text }

  // Timers count down on the card and in the app; when one runs out: a chime, and Luna says so.
  let chimeCtx = null
  const unlockChime = () => {
    try { chimeCtx = chimeCtx || new (window.AudioContext || window.webkitAudioContext)(); chimeCtx.resume?.() } catch { /* no audio */ }
  }
  document.addEventListener('pointerup', unlockChime, { capture: true, passive: true })
  function chime() {
    if (!chimeCtx) return
    const t0 = chimeCtx.currentTime
    ;[880, 1175, 1568].forEach((f, k) => {
      const o = chimeCtx.createOscillator(), g = chimeCtx.createGain(), t = t0 + k * 0.28
      o.frequency.value = f
      g.gain.setValueAtTime(0.0001, t)
      g.gain.exponentialRampToValueAtTime(0.3, t + 0.02)
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.55)
      o.connect(g).connect(chimeCtx.destination)
      o.start(t); o.stop(t + 0.6)
    })
  }
  setInterval(() => {
    const now = Date.now() / 1000
    if (!root.hidden) {
      root.querySelectorAll('[data-ends]').forEach(el => {
        const left = Number(el.dataset.ends) - now
        el.classList.toggle('is-up', left <= 0)
        const span = el.querySelector('.ck-left')
        if (span) span.textContent = left > 0 ? fmt(left) : 'Time’s up'
      })
    }
    const t = cooking?.timer
    if (t && t.ends <= now && announced !== String(t.ends) && now - t.ends < 600) {
      announced = String(t.ends)
      localStorage.setItem('luna-timer-said', announced)
      chime()
      window.lunaVoice?.say?.(`Time's up for step ${t.step + 1}.`)
      flashReply(`Time’s up for step ${t.step + 1}.`)
    }
  }, 1000)

  // Voice while cooking: short commands are handled here, at once, without the model.
  const NUMS = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12,
    thirteen: 13, fourteen: 14, fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19, twenty: 20, thirty: 30,
    forty: 40, 'forty five': 45, fifty: 50, sixty: 60, first: 1, second: 2, third: 3, fourth: 4, fifth: 5, last: -1 }
  const num = w => /^\d+$/.test(w) ? Number(w) : NUMS[w]
  window.lunaOrbCommand = text => {
    const r = cooking
    if (!r) return false
    let t = String(text || '').toLowerCase().replace(/[^\w\s']/g, ' ').replace(/\s+/g, ' ').trim()
    t = t.replace(/^(?:(?:ok(?:ay)?|alright|all right|hey|luna|so|and|um+|uh+|now|then|yeah|yes|right|cool|great|perfect)\s+)+/, '')
      .replace(/(?:\s+(?:please|luna|thanks|thank you|now))+$/, '')
    if (!t || t.split(' ').length > 8) return false
    let cmd = null, arg = null, m
    if (/^(?:next(?: step| one)?|what'?s next|what is next|go on|continue|move on|done(?: with (?:this|that)(?: step)?)?|got it|ready(?: for the next(?: step)?)?|what now)$/.test(t)) cmd = 'next'
    else if (/^(?:go back|back|previous(?: step)?|last step|step back|go back a step|one step back)$/.test(t)) cmd = 'back'
    else if (/^(?:repeat(?: that| the step| it| this step)?|say (?:that|it) again|again|what was that|read (?:it|the step|that|this step)(?: again)?|what'?s the step|what step am i on|where (?:am i|was i|were we))$/.test(t)) cmd = 'repeat'
    else if ((m = t.match(/^(?:go to |jump to |skip to |back to |read )?(?:the )?(?:step (\w+(?: \w+)?)|(\w+) step)$/)) && num(m[1] || m[2])) { cmd = 'goto'; arg = num(m[1] || m[2]) }
    else if (/^(?:(?:read |list |what are )?(?:the |my )?ingredients|what do i need|what ingredients do i need)$/.test(t)) cmd = 'ingredients'
    else if ((m = t.match(/^(?:start|set)(?: the| a| an)? timer(?: for (\w+(?: \w+)?) min(?:ute)?s?)?$/)) || (m = t.match(/^set (?:a |an )?(\w+(?: \w+)?) min(?:ute)? timer$/))) {
      cmd = 'timer'
      arg = m[1] ? num(m[1]) : null
      if (m[1] && !arg) return false
    } else if (/^(?:cancel|stop)(?: the)? timer$/.test(t)) cmd = 'cancel'
    else if (/^(?:how (?:much|long) (?:time )?(?:is )?left(?: on the timer)?|time left)$/.test(t)) cmd = 'left'
    else if (/^(?:(?:i'?m|i am|we'?re|we are) )?(?:done|finished) cooking$|^(?:finish|stop|end)(?: the)? (?:cooking|recipe)$/.test(t)) cmd = 'finish'
    if (!cmd) return false
    runCookCommand(r, cmd, arg)
    return true
  }
  async function runCookCommand(r, cmd, arg) {
    const speak = text => { flashReply(text); window.lunaVoice?.say?.(text) }
    const stepLine = x => `Step ${x.step + 1} of ${x.steps.length}. ${x.steps[x.step].text}`
    try {
      if (cmd === 'repeat') return speak(stepLine(r))
      if (cmd === 'ingredients') return speak(`You need ${r.ingredients.map(i => i.text).join(', ')}.`)
      if (cmd === 'left') {
        const left = r.timer ? r.timer.ends - Date.now() / 1000 : 0
        return speak(left > 0 ? `${Math.floor(left / 60)} minutes ${Math.round(left % 60)} seconds left.` : 'No timer is running.')
      }
      if (cmd === 'back' && r.step === 0) return speak(`This is the first step. ${r.steps[0].text}`)
      if (cmd === 'next' || cmd === 'back') {
        const x = await recipeCall(r.id, '/step', { action: cmd })
        return speak(x.status === 'done' ? `That was the last step. ${x.title} is done. Enjoy.` : stepLine(x))
      }
      if (cmd === 'goto') {
        const x = await recipeCall(r.id, '/step', { action: 'goto', step: arg === -1 ? r.steps.length : arg })
        return speak(stepLine(x))
      }
      if (cmd === 'timer') {
        const x = await recipeCall(r.id, '/timer', arg ? { minutes: arg } : {})
        return speak(`Timer set for ${x.timer.minutes} minute${x.timer.minutes === 1 ? '' : 's'}.`)
      }
      if (cmd === 'cancel') { await recipeCall(r.id, '/timer', { cancel: true }); return speak('Timer cancelled.') }
      if (cmd === 'finish') { await recipeCall(r.id, '/step', { action: 'finish' }); return speak(`Nice. ${r.title} is done.`) }
    } catch (err) {
      speak(/minutes/i.test(err.message) ? 'This step has no time on it. Say, set a 10 minute timer.' : `I couldn't do that: ${err.message}`)
    }
  }

  // The Recipes app: a list of your recipes, and a cook view for each.
  async function drawRecipes(first) {
    const d = await api('/recipes')
    recipeList = d.recipes
    cooking = d.active
    drawCookCard()
    drawRecipesView(first)
    return cooking ? 3000 : 20000
  }
  function drawRecipesView(first) {
    const r = recipeView && recipeList.find(x => x.id === recipeView)
    if (recipeView && !r && recipeList.length) recipeView = null
    composer.hidden = Boolean(r)
    sheet.classList.toggle('has-composer', !r)
    setThread(r ? cookViewHtml(r) : recipeListHtml(), first, 'none')
    // Centre the current step by scrolling the list itself: scrollIntoView would also scroll the
    // orb screen sideways while the sheet is still sliding in.
    const cur = first && r && sheetBody.querySelector('[data-current]')
    if (cur) sheetBody.scrollTop += cur.getBoundingClientRect().top - sheetBody.getBoundingClientRect().top - sheetBody.clientHeight / 2 + cur.offsetHeight / 2
  }
  function recipeListHtml() {
    const now = cooking
    const pending = pendingRecipe ? `<div class="rc-row rc-pending"><span class="rc-ic"><i class="ct-spin"></i></span>
        <span class="rc-text"><b class="ct-shimmer">Finding a recipe for ${esc(pendingRecipe)}…</b><span>Reading recipe sites for the best-rated version</span></span></div>` : ''
    if (!recipeList.length && !pendingRecipe) {
      return hero('recipes', 'What are we cooking?', 'Ask here or just tell Luna. She finds a real recipe from a trusted site, and it stays on screen with your step, ingredients and timers until you’re done.', [
        'Butter chicken for 4', 'Quick weeknight pasta', 'Fluffy pancakes'])
    }
    const nowCard = now ? `<article class="rc-now">
        <p class="vop-eyebrow">${icon('recipes', 13)} COOKING NOW</p><b>${esc(now.title)}</b>
        <span>Step ${now.step + 1} of ${now.steps.length}: ${esc(now.steps[now.step].text)}</span>
        <i class="ck-progress"><s style="width:${(((now.step + 1) / now.steps.length) * 100).toFixed(1)}%"></s></i>
        <button type="button" class="jx-btn" data-r="open" data-id="${esc(now.id)}">Continue${icon('chevron', 16)}</button></article>` : ''
    const rows = recipeList.map(r => {
      const state = r.status === 'cooking' ? `Step ${r.step + 1}/${r.steps.length}` : r.status === 'paused' ? `Paused at ${r.step + 1}`
        : r.cooked ? `Cooked${r.cooked > 1 ? ` ${r.cooked}×` : ''}` : 'New'
      return `<button type="button" class="rc-row" data-r="open" data-id="${esc(r.id)}">
        ${r.source?.image ? `<img class="rc-thumb" src="${esc(r.source.image)}" alt="" loading="lazy" />` : `<span class="rc-ic">${icon('recipes', 20)}</span>`}
        <span class="rc-text"><b>${esc(r.title)}</b><span>${esc([r.source?.site || 'Luna’s own', ...metaOf(r)].join(' · '))}</span></span>
        <i class="ct-pill ${r.status === 'cooking' ? 'ms-running' : r.status === 'done' ? 'ms-done' : ''}">${state}</i></button>`
    }).join('')
    return `${nowCard}${pending}${recipeList.length ? `<h3 class="jx-h">Your recipes</h3><div class="rc-list">${rows}</div>` : ''}`
  }
  function cookViewHtml(r) {
    const live = r.status === 'cooking'
    const ready = r.ingredients.filter(i => i.done).length
    const ings = r.ingredients.map((x, k) => `<li><button type="button" class="rc-ing${x.done ? ' is-done' : ''}" data-r="ing" data-i="${k}">
        <span class="rc-box">${x.done ? icon('check', 13) : ''}</span><span>${esc(x.text)}</span></button></li>`).join('')
    const steps = r.steps.map((s, k) => {
      const cur = live && k === r.step
      const done = live ? k < r.step : r.status === 'done'
      return `<li class="rc-step${cur ? ' is-current' : ''}${done ? ' is-done' : ''}"${cur ? ' data-current' : ''}>
        <button type="button" class="rc-step-main" data-r="goto" data-step="${k + 1}">
          <span class="rc-num">${done ? icon('check', 13) : k + 1}</span>
          <span class="rc-step-text">${esc(s.text)}${s.minutes ? `<em>${icon('timer', 13)}${s.minutes} min</em>` : ''}</span></button>
        ${cur ? `<div class="rc-ctl"><button type="button" class="jx-btn is-quiet" data-r="back"${k === 0 ? ' disabled' : ''}>${icon('back', 16)}Back</button>
          ${timerChip(r, 'jx-btn is-quiet rc-timer')}
          <button type="button" class="jx-btn" data-r="next">${k + 1 >= r.steps.length ? 'Finish' : 'Next'}${icon('chevron', 16)}</button></div>` : ''}
      </li>`
    }).join('')
    const alts = (r.alternatives || []).length ? `<details class="ct-workbox rc-alts" data-key="alts-${esc(r.id)}"><summary>${icon('link', 15)}Other versions<em>${r.alternatives.length}</em>${icon('chevron', 14)}</summary>
        <ul>${r.alternatives.map(a => `<li><button type="button" data-r="source" data-url="${esc(a.url)}"><b>${esc(a.site)}</b><span>${esc(a.title || '')}${a.rating ? ` · ${a.rating} ${icon('star', 12)}` : ''}</span></button></li>`).join('')}</ul></details>` : ''
    return `<header class="rc-head">
        ${r.source?.image ? `<img class="rc-hero" src="${esc(r.source.image)}" alt="" />` : ''}
        <h2>${esc(r.title)}</h2>
        <p class="sy-facts">${metaOf(r).map(m => `<span>${esc(m)}</span>`).join('')}${r.wanted_servings && r.wanted_servings !== r.servings ? `<span>cooking for ${r.wanted_servings}</span>` : ''}</p>
        ${sourceOf(r)}
        <div class="rc-actions">${live ? `<button type="button" class="jx-btn is-quiet" data-r="finish">${icon('check', 16)}Finish cooking</button>`
          : `<button type="button" class="jx-btn" data-r="cook">${icon('play', 16)}${r.status === 'paused' ? `Continue from step ${r.step + 1}` : r.status === 'done' ? 'Cook again' : 'Start cooking'}</button>`}
          <button type="button" class="jx-btn is-quiet" data-r="delete" aria-label="Delete recipe">${icon('trash', 16)}</button></div>
      </header>
      <details class="ct-workbox rc-ings" data-key="ing-${esc(r.id)}"${ready < r.ingredients.length ? ' open' : ''}><summary>${icon('tasks', 16)}Ingredients<em>${ready}/${r.ingredients.length}</em>${icon('chevron', 14)}</summary><ul>${ings}</ul></details>
      <ol class="rc-steps">${steps}</ol>
      ${alts}
      <p class="vop-foot">On the orb, say “next step”, “go back”, “repeat”, “step 4”, “ingredients” or “start the timer”.</p>`
  }
  async function startRecipe(text) {
    pendingRecipe = text
    input.value = ''
    fitInput()
    if (coarse) input.blur()
    recipeView = null
    lastHtml = ''
    drawRecipesView(true)
    try {
      const r = await api('/recipes', { method: 'POST', body: JSON.stringify({ request: text }) })
      pendingRecipe = ''
      recipeView = r.id
      lastHtml = ''
      applyRecipe(r)
      drawRecipesView(true)
    } catch (err) {
      pendingRecipe = ''
      say(err.message, 8000)
      drawRecipesView(false)
    }
  }
  async function recipeClick(btn) {
    const r = recipeView && recipeList.find(x => x.id === recipeView)
    const act = btn.dataset.r
    if (act === 'open') { recipeView = btn.dataset.id; lastHtml = ''; drawRecipesView(true); return }
    if (!r) return
    if (act === 'delete' && btn.dataset.armed !== '1') {
      btn.dataset.armed = '1'
      btn.textContent = 'Tap again to delete'
      setTimeout(() => { if (btn.isConnected) { btn.dataset.armed = ''; btn.innerHTML = icon('trash', 16) } }, 4000)
      return
    }
    btn.disabled = true
    try {
      if (act === 'ing') await recipeCall(r.id, '/ingredient', { index: Number(btn.dataset.i) })
      else if (act === 'next' || act === 'back') await recipeCall(r.id, '/step', { action: act })
      else if (act === 'goto') await recipeCall(r.id, r.status === 'cooking' ? '/step' : '/cook', r.status === 'cooking' ? { action: 'goto', step: Number(btn.dataset.step) } : { step: Number(btn.dataset.step) })
      else if (act === 'cook') await recipeCall(r.id, '/cook')
      else if (act === 'finish') await recipeCall(r.id, '/step', { action: 'finish' })
      else if (act === 'timer') await recipeCall(r.id, '/timer')
      else if (act === 'timer-cancel') await recipeCall(r.id, '/timer', { cancel: true })
      else if (act === 'source') {
        say('Reading that version…', 30000)
        const x = await api(`/recipes/${r.id}/source`, { method: 'POST', body: JSON.stringify({ url: btn.dataset.url }) })
        recipeList = recipeList.filter(y => y.id !== r.id)
        recipeView = x.id
        lastHtml = ''
        applyRecipe(x)
        drawRecipesView(true)
        say(`Switched to ${x.source?.site || 'that version'}`)
      } else if (act === 'delete') {
        await api(`/recipes/${r.id}`, { method: 'DELETE' })
        recipeList = recipeList.filter(y => y.id !== r.id)
        if (cooking?.id === r.id) { cooking = null; drawCookCard() }
        appBack()
      }
    } catch (err) {
      say(err.message)
    } finally { btn.disabled = false }
  }

  // ── Library: the knowledge base, drawn as a constellation ─────────────────
  // A dense core sphere stands for every passage Luna can search; around it, each document is a node on
  // the web, linked to the documents most like it, gathered round a soft blue hub for its shelf.
  async function kb(path, options = {}) {
    const form = options.body instanceof FormData
    const res = await fetch(`${API}/api/knowledge${path}`, {
      ...options, headers: form ? {} : { 'Content-Type': 'application/json', ...(options.headers || {}) },
    })
    const body = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(body?.detail?.message || body?.detail || `HTTP ${res.status}`)
    return body
  }
  let lib = null, libGraph = null, libDocs = [], libShelf = '', libView = null, libDoc = null
  let libRefHits = [], libRef = ''          // reference results; a collection the search is limited to
  let libEditing = false                    // the open memory is being corrected
  let libQuery = '', libHits = [], libMark = '', libMode = 'search', libBusy = '', libMoving = false
  const KIND_ICON = { journal: 'calendar', note: 'note', web: 'globe', text: 'pen' }
  const kindIcon = k => KIND_ICON[k] || 'file'
  const KIND_NAME = { pdf: 'PDF', docx: 'Word', pptx: 'Slides', spreadsheet: 'Spreadsheet', csv: 'CSV', image: 'Image', web: 'Web page', note: 'Note', text: 'Text', journal: 'Journal entry' }
  const LIB_PLACEHOLDER = { search: 'Search, or paste a link', link: 'Paste a link to save…',
    text: 'Paste or write the text to keep…', shelf: 'Name the new shelf…' }

  const modePill = document.createElement('button')
  modePill.type = 'button'
  modePill.className = 'jx-mode'
  modePill.hidden = true
  composer.prepend(modePill)
  modePill.addEventListener('click', () => { setLibMode('search'); input.focus() })
  function setLibMode(mode) {
    libMode = mode
    modePill.hidden = mode === 'search'
    modePill.innerHTML = `${esc({ link: 'Link', text: 'Text', shelf: 'New shelf' }[mode] || '')}${icon('x', 12)}`
    input.placeholder = mode === 'search' && libRef ? `Search ${libRefName()}…` : LIB_PLACEHOLDER[mode]
  }
  const plusBtn = document.createElement('button')
  plusBtn.type = 'button'
  plusBtn.className = 'lb-plus'
  plusBtn.hidden = true
  plusBtn.setAttribute('aria-label', 'Add to the library')
  plusBtn.innerHTML = icon('plus', 20)
  composer.prepend(plusBtn)
  const libMenu = document.createElement('div')
  libMenu.className = 'lb-menu'
  libMenu.hidden = true
  libMenu.innerHTML = [['upload', 'upload', 'Upload files'], ['link', 'link', 'Save a link'], ['pen', 'text', 'Write text'],
    ['shelf', 'newshelf', 'New shelf'], ['library', 'all', 'All documents'], ['you', 'profile', 'What Luna knows about you']]
    .map(([ic, act, label]) => `<button type="button" data-l="${act}">${icon(ic, 18)}<span>${label}</span></button>`).join('')
  plusBtn.addEventListener('click', () => { libMenu.hidden = !libMenu.hidden })
  libMenu.addEventListener('click', e => { const b = e.target.closest('button'); if (b) { libMenu.hidden = true; libClick(b) } })
  const fileInput = document.createElement('input')
  fileInput.type = 'file'
  fileInput.multiple = true
  fileInput.hidden = true
  fileInput.accept = '.pdf,.docx,.pptx,.xlsx,.xlsm,.csv,.tsv,.txt,.md,.html,.htm,.json,.rtf,.png,.jpg,.jpeg,.webp'
  sheet.append(fileInput, libMenu)

  const saveShelf = () => (libShelf && libShelf !== 'notes' && libShelf !== 'journal' && libShelf !== '*' ? libShelf : null)
  function libReset(view) {
    libView = view
    libDoc = null
    libQuery = ''
    libHits = []
    libRefHits = []
    libShelf = ''
    libRef = ''
    libMoving = false
    setLibMode('search')
    galaxy.highlight([])
  }
  function libBack() {
    if (!libMenu.hidden) { libMenu.hidden = true; return true }
    if (libView) { libView = null; libDoc = null; libMoving = false; lastHtml = ''; drawLibraryView(true); return true }
    if (libQuery) { libQuery = ''; libHits = []; libRefHits = []; galaxy.highlight([]); lastHtml = ''; drawLibraryView(true); return true }
    if (libShelf || libRef) { libShelf = ''; libRef = ''; setLibMode('search'); lastHtml = ''; refreshApp(); return true }
    if (libMode !== 'search') { setLibMode('search'); return true }
    return false
  }

  async function drawLibrary(first) {
    const [over, docs] = await Promise.all([kb(''), kb(`/documents${libShelf && libShelf !== '*' ? `?shelf=${encodeURIComponent(libShelf)}` : ''}`)])
    lib = over
    libDocs = docs.documents
    const g = libGraph?.stats
    if (first || !g || g.documents !== over.stats.documents || g.waiting !== over.stats.waiting || g.passages !== over.stats.passages) {
      libGraph = await kb('/graph')
      galaxy.load(libGraph)
    }
    if (libView && libDoc?.id !== libView) {
      const fact = libView.startsWith('fact:') && (libGraph?.facts || []).find(f => `fact:${f.id}` === libView)
      libDoc = libView === 'profile' ? { id: 'profile', profile: true, health: await kb('/memory/health').catch(() => null) }
        : fact ? { ...fact, id: libView, fact: true }
        : libView.startsWith('ref:')
        ? { ...(await kb(`/reference/article?path=${encodeURIComponent(libView.slice(4))}`)), id: libView, ref: true }
        : await kb(`/documents/${encodeURIComponent(libView)}`)
    }
    drawLibraryView(first)
    return over.stats.waiting || libBusy ? 5000 : 30000
  }
  function drawLibraryView(first) {
    if (!lib) return
    const doc = libView && libDoc
    composer.hidden = Boolean(doc)
    sheet.classList.toggle('has-composer', !doc)
    sheet.classList.toggle('lb-reading', Boolean(doc))
    sheet.classList.toggle('can-back', Boolean(libView || libQuery || libShelf || libRef))
    sheet.classList.toggle('lb-panel-open', !doc && Boolean(libQuery || libShelf || libBusy || !lib.stats.documents))
    if (galaxy.el.parentNode !== sheet) sheet.prepend(galaxy.el)
    setThread((doc ? libDocHtml(doc) : libHomeHtml()) || '<span hidden></span>', first, 'none')
    if (!doc) galaxy.start()
    const hit = first && doc && sheetBody.querySelector('.is-hit')
    if (hit) sheetBody.scrollTop += hit.getBoundingClientRect().top - sheetBody.getBoundingClientRect().top - 230
  }
  const shelfName = id => lib?.shelves.find(s => s.id === id)?.name || id
  const docMeta = d => [KIND_NAME[d.kind] || d.kind, d.pages ? `${d.pages} ${d.kind === 'pptx' ? 'slides' : 'pages'}` : '',
    `${d.chunks} passage${d.chunks === 1 ? '' : 's'}`, ago(d.updated)].filter(Boolean)

  // The sky fills the screen; this panel above the bar appears only for search results, a shelf
  // (tap its hub, or + → All documents), or something being saved.
  function libHomeHtml() {
    const s = lib.stats
    const busy = libBusy ? `<div class="lb-row is-busy"><span class="lb-ic"><i class="ct-spin"></i></span>
        <span class="rc-text"><b class="ct-shimmer">${esc(libBusy)}</b><span>${libQuery ? 'Your library and the reference collections' : 'Cutting it into passages Luna can search'}</span></span></div>` : ''
    const head = (title, n) => `<div class="lb-res-head"><h3 class="jx-h">${title}${n != null ? `<i>${n}</i>` : ''}</h3>
        <button type="button" class="lb-clear" data-l="clear" aria-label="Close">${icon('x', 14)}</button></div>`
    const row = d => `<button type="button" class="lb-row" data-l="open" data-id="${esc(d.id)}">
          <span class="lb-ic">${icon(kindIcon(d.kind), 19)}</span>
          <span class="rc-text"><b>${esc(d.title)}</b><span>${esc([libShelf === '*' ? shelfName(d.shelf_id) : '', ...docMeta(d)].filter(Boolean).join(' · '))}</span></span>
          ${d.embedded < d.chunks ? '<i class="lb-dot" title="Word search only for now"></i>' : ''}</button>`
    let body = ''
    if (libQuery) {
      const SKIP = new Set('the and for are was what when where which with how should could would does did this that from have your about there their into'.split(' '))
      const words = (libQuery.toLowerCase().match(/[\p{L}\p{N}]{3,}/gu) || []).filter(w => !SKIP.has(w))
      const mark = t => words.reduce((h, w) => h.replace(new RegExp(`(${w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\w*)`, 'gi'), '<mark>$1</mark>'), esc(t))
      const clip = t => { t = t.replace(/\s+/g, ' '); return t.length > 240 ? `${t.slice(0, 240)}…` : t }
      const refRows = libRefHits.map(h => `<button type="button" class="lb-hit is-ref" data-l="ref" data-path="${esc(h.path)}" data-mark="${esc(h.text.slice(0, 120))}">
            <span class="lb-hit-top">${icon('globe', 14)}<b>${esc(h.title)}</b><em>${esc(h.collection)}${h.label ? ` · ${esc(h.label)}` : ''}</em></span>
            <span class="lb-hit-text">${mark(clip(h.text))}</span></button>`).join('')
      const refs = refRows ? `<h3 class="jx-h lb-sub">Reference${libRef ? ` · ${esc(libRefName())}` : ''}</h3>${refRows}` : ''
      const youHits = libRef ? [] : libFactHits(libQuery)
      const youRows = youHits.length ? `<h3 class="jx-h lb-sub">About you</h3>${youHits.map(f => `<button type="button" class="lb-hit is-you" data-l="fact" data-id="${f.id}">
            <span class="lb-hit-top">${icon('you', 14)}<b>${esc(FACT_KIND[f.category] || f.category)}</b><em>What Luna remembers</em></span>
            <span class="lb-hit-text">${mark(clip(youify(f.content)))}</span></button>`).join('')}` : ''
      body = `${head(`“${esc(libQuery)}”`)}${youRows}${libRef ? '' : libHits.length ? '<h3 class="jx-h lb-sub">Your library</h3>' : ''}
        ${libRef ? '' : libHits.length ? libHits.map(h => `<button type="button" class="lb-hit" data-l="open" data-id="${esc(h.doc_id)}" data-mark="${esc(h.text.slice(0, 120))}">
            <span class="lb-hit-top">${icon(kindIcon(h.kind), 14)}<b>${esc(h.title)}</b><em>${esc(h.shelf)}${h.label && h.label !== 'overview' ? ` · ${esc(h.label)}` : ''}</em></span>
            <span class="lb-hit-text">${mark(clip(h.text))}</span></button>`).join('')
        : refRows || youRows ? '' : '<p class="vop-empty">Nothing in your library or the references matches that.</p>'}${refs}
        ${libHits.length || refRows ? `<p class="lb-foot">${(libHits[0] || libRefHits[0]).semantic ? 'Ranked by meaning and words' : 'Ranked by words: meaning search comes back when Luna’s PC is on'}</p>` : ''}`
    } else if (libRef) {
      const c = (libGraph?.collections || []).find(x => x.book === libRef)
      body = `${head(esc(c?.title || 'Reference'))}<p class="lb-about">${esc(c?.description || '')}</p>
        <p class="lb-about is-dim">${c ? `${c.articles.toLocaleString()} articles, offline on Luna’s server. ` : ''}Type below to search it; Luna also looks here herself when you ask about ${esc(c?.topic === 'general' ? 'anything factual' : c?.topic || 'this')}.</p>`
    } else if (libShelf) {
      const name = libShelf === '*' ? 'All documents' : esc(shelfName(libShelf))
      body = `${head(name, libDocs.length)}${libDocs.length ? `<div class="lb-list">${libDocs.map(row).join('')}</div>`
        : `<p class="vop-empty">${libShelf === 'notes' ? 'Notes you write in the Notes app appear here by themselves.' : libShelf === 'journal' ? 'Luna writes a page here each night about the day that ended, and a roll-up each Monday.' : 'Nothing here yet. Tap + to add something.'}</p>`}`
    }
    return body || busy ? `<div class="lb-panel">${busy}${body}</div>` : ''
  }

  function libDocHtml(d) {
    if (d.ref) return libRefHtml(d)
    if (d.fact) return libFactHtml(d)
    if (d.profile) return libProfileHtml()
    const fresh = d.embedded >= d.chunks
    const key = libMark.replace(/\s+/g, ' ').trim().slice(0, 60)
    let hitDone = false
    const paras = d.text.split(/\n{2,}/).map(p => {
      const m = p.match(/^\[([^\]\n]{1,80})\]\n?([\s\S]*)$/)
      const label = m ? `<h4>${esc(m[1])}</h4>` : ''
      const body = (m ? m[2] : p).trim()
      const flat = body.replace(/\s+/g, ' ')
      const hit = !hitDone && key && (flat.includes(key) || key.includes(flat.slice(0, 60)))
      if (hit) hitDone = true
      return `${label}${body ? `<p${hit ? ' class="is-hit"' : ''}>${esc(body).replace(/\n/g, '<br>')}</p>` : ''}`
    }).join('')
    const source = d.source_type === 'url' ? `<a class="lb-src" href="${esc(d.source)}" target="_blank" rel="noopener">${icon('globe', 15)}${esc(d.source.replace(/^https?:\/\/(www\.)?/, '').slice(0, 60))}</a>`
      : d.has_file ? `<a class="lb-src" href="${API}/api/knowledge/documents/${esc(d.id)}/file" target="_blank" rel="noopener">${icon('file', 15)}Open ${esc(d.source || 'the file')}</a>`
        : d.source_type === 'note' ? `<span class="lb-src is-plain">${icon('note', 15)}From the Notes app; edit it there</span>` : ''
    const move = libMoving ? `<div class="lb-chips is-move">${lib.shelves.filter(s => s.id !== d.shelf_id && s.id !== 'notes' && s.id !== 'journal').map(s =>
      `<button type="button" class="lb-chip" data-l="moveto" data-id="${esc(s.id)}">${esc(s.name)}</button>`).join('')}</div>` : ''
    return `<article class="lb-doc">
      <p class="lb-eyebrow">${icon(kindIcon(d.kind), 13)}${esc(shelfName(d.shelf_id))}</p>
      <h2>${esc(d.title)}</h2>
      <div class="lb-meta">${docMeta(d).map(x => `<span>${esc(x)}</span>`).join('')}${d.used ? `<span>Luna used it ${d.used}×</span>` : ''}
        <span class="${fresh ? 'is-ok' : 'is-wait'}">${fresh ? 'Searchable by meaning' : 'Word search only for now'}</span></div>
      ${source}
      ${d.source_type === 'note' ? '' : `<div class="rc-actions">
        <button type="button" class="jx-btn is-quiet" data-l="move">${icon('shelf', 16)}Move</button>
        <button type="button" class="jx-btn is-quiet" data-l="delete" aria-label="Delete">${icon('trash', 16)}</button></div>${move}`}
      <div class="lb-text">${paras}${d.truncated ? '<p class="lb-foot">Showing the start; Luna searches all of it.</p>' : ''}</div></article>`
  }

  const libRefName = () => (libGraph?.collections || []).find(x => x.book === libRef)?.title || 'Reference'
  function libParas(text) {
    const key = libMark.replace(/\s+/g, ' ').trim().slice(0, 60)
    let hitDone = false
    return text.split(/\n{2,}/).map(p => {
      const m = p.match(/^\[([^\]\n]{1,80})\]\n?([\s\S]*)$/)
      const label = m ? `<h4>${esc(m[1])}</h4>` : ''
      const body = (m ? m[2] : p).trim()
      const flat = body.replace(/\s+/g, ' ')
      const hit = !hitDone && key && (flat.includes(key) || key.includes(flat.slice(0, 60)))
      if (hit) hitDone = true
      return `${label}${body ? `<p${hit ? ' class="is-hit"' : ''}>${esc(body).replace(/\n/g, '<br>')}</p>` : ''}`
    }).join('')
  }
  const FACT_KIND = { personal: 'About you', preference: 'A preference', relationship: 'Someone in your life', health: 'Health',
    goal: 'A goal', behavior: 'A habit', event: 'Something that happened', context: 'Context', moment: 'A moment' }
  // Memories are stored as "User is …"; in your own app they read "You are …".
  function youify(text) {
    const verb = { is: 'are', has: 'have', was: 'were', does: 'do', "isn't": "aren't", "doesn't": "don't" }
    return text
      .replace(/^(?:the )?user's\b/i, 'Your')
      .replace(/^(?:the )?user\s+(often|usually|frequently|sometimes|always|never|also|really)?\s*([a-z']+)\b/i, (_, adv, v) => {
        const w = v.toLowerCase(), base = verb[w] || (/(ss|us)$/.test(w) ? w : w.replace(/ies$/, 'y').replace(/(sh|ch|x|o)es$/, '$1').replace(/s$/, ''))
        return `You ${adv ? `${adv} ` : ''}${base}`
      })
      .replace(/\bthe user's\b/gi, 'your').replace(/\bthe user\b/gi, 'you')
  }
  // How far Luna trusts it (memory_manager/trust.py on the server).
  const FACT_LEVEL = { told: 'You told Luna', confirmed: 'You confirmed it', inferred: 'Inferred by Luna', pattern: 'A pattern Luna noticed' }
  const FACT_WAITING = {
    unconfirmed: "Luna isn't using this yet: she inferred it but you never said it. She'll ask you once, or use it if it comes up again in another conversation. Unconfirmed memories are dropped after 30 days.",
    candidate: "Luna isn't using this yet: one mention isn't a preference. It becomes one if it comes up again on another day, or if you confirm it here. Otherwise it's dropped after 30 days.",
  }
  function libFactHtml(d) {
    const unsure = d.review && !d.waiting
    const chips = [d.waiting ? 'Not confirmed yet' : unsure ? "Luna isn't sure" : FACT_LEVEL[d.level] || d.source,
      unsure ? FACT_LEVEL[d.level] : '', d.learned ? `Learned ${ago(d.learned)}` : '',
      d.importance >= 0.75 ? 'Important' : '', d.private ? 'Private: kept out of answers' : '']
    const title = libEditing
      ? `<textarea class="lb-edit" rows="3" aria-label="Correct this memory">${esc(youify(d.content))}</textarea>
         <div class="lb-actions"><button type="button" class="lb-chip" data-l="save-edit">${icon('checkCircle', 15)}Save</button><button type="button" class="lb-chip" data-l="cancel-edit">Cancel</button></div>`
      : `<h2>${esc(youify(d.content))}</h2>`
    return `<article class="lb-doc lb-fact">
      <p class="lb-eyebrow">${icon('you', 13)}${esc(FACT_KIND[d.category] || d.category)}</p>
      ${title}
      <div class="lb-meta">${chips.filter(Boolean).map((c, i) => `<span${i === 0 && (d.waiting || unsure) ? ' class="is-warn"' : ''}>${esc(c)}</span>`).join('')}</div>
      <p class="lb-about">${d.waiting ? FACT_WAITING[d.waiting] || FACT_WAITING.unconfirmed
        : unsure ? esc(d.review)
        : "Luna uses this when it's relevant to what you're talking about. If it's wrong or out of date, correct it or forget it here."}</p>
      ${libEditing ? '' : `<div class="lb-actions">${d.waiting || unsure || d.level === 'inferred' || d.level === 'pattern' ? `<button type="button" class="lb-chip" data-l="confirm">${icon('checkCircle', 15)}${d.waiting || unsure ? "Yes, that's right" : 'Confirm'}</button>` : ''}<button type="button" class="lb-chip" data-l="edit">${icon('pen', 15)}Correct it</button><button type="button" class="lb-chip" data-l="private">${d.private ? 'Use it in answers' : 'Make private'}</button><button type="button" class="lb-chip is-danger" data-l="forget">${icon('trash', 15)}Forget this</button></div>
      ${d.conversation ? `<div class="lb-actions"><button type="button" class="lb-chip is-quiet" data-l="forget-conv" data-id="${d.conversation}">Forget everything Luna learned from that conversation</button></div>` : ''}`}</article>`
  }
  // Your profile: what Luna knows, slot by slot (name, where you live, people, food, …), and what she doesn't yet.
  function libProfileHtml() {
    const facts = new Map((libGraph?.facts || []).map(f => [f.id, f]))
    const waiting = (libGraph?.facts || []).filter(f => f.waiting)
    // Filled slots first; the empty ones together in one small card at the end.
    const all = (libGraph?.profile || []).map(s => ({ ...s, items: s.facts.map(id => facts.get(id)).filter(Boolean) }))
    const empty = all.filter(s => !s.items.length)
    const slots = all.filter(s => s.items.length).map(s => `<section class="lb-slot"><h3>${esc(s.label)}</h3>
        <ul>${s.items.map(f => `<li><button type="button" data-l="fact" data-id="${f.id}">${esc(youify(f.content))}<em>${esc(FACT_LEVEL[f.level] || '')}</em></button></li>`).join('')}</ul></section>`).join('')
      + (empty.length ? `<section class="lb-slot is-empty"><h3>Not known yet</h3><p>${empty.map(s => esc(s.label)).join(' · ')}</p></section>` : '')
    const known = (libGraph?.profile || []).filter(s => s.facts.length).length
    const unsure = (libGraph?.facts || []).filter(f => f.review && !f.waiting)
    const h = libDoc?.health || {}, a = h.audit, t = h.selftest?.last
    const health = [
      a ? `Checked ${ago(Date.parse(a.at) / 1000)}: ${a.retired.length} cleared, ${a.merged.length} merged, ${a.flagged.length} flagged` : 'Not checked yet: Luna reviews her memory each night',
      t ? `Recall test ${ago(Date.parse(t.at) / 1000)}: ${t.passed}/${t.total} remembered` : 'No recall test yet: Luna tests herself once a day',
    ]
    return `<article class="lb-doc lb-profile">
      <p class="lb-eyebrow">${icon('you', 13)}Your profile</p>
      <h2>What Luna knows about you</h2>
      <div class="lb-meta"><span>${known} of ${(libGraph?.profile || []).length} filled</span>${waiting.length ? `<span class="is-warn">${waiting.length} to confirm</span>` : ''}</div>
      <p class="lb-about">Luna fills this in from what you tell her. Empty ones fill in when they come up; she won't quiz you. Tap a memory to confirm or forget it.</p>
      <p class="lb-health">${health.map(esc).join('<br>')}</p>
      <div class="lb-actions"><button type="button" class="lb-chip" data-l="selftest">${icon('checkCircle', 15)}Test my memory now</button><button type="button" class="lb-chip" data-l="export">Export everything</button></div>
      ${unsure.length ? `<section class="lb-slot is-waiting"><h3>Luna isn't sure</h3><ul>${unsure.map(f => `<li><button type="button" data-l="fact" data-id="${f.id}">${esc(youify(f.content))}<em>${esc(f.review)}</em></button></li>`).join('')}</ul></section>` : ''}
      ${waiting.length ? `<section class="lb-slot is-waiting"><h3>Waiting for you to confirm</h3><ul>${waiting.map(f => `<li><button type="button" data-l="fact" data-id="${f.id}">${esc(youify(f.content))}<em>Not confirmed yet</em></button></li>`).join('')}</ul></section>` : ''}
      <div class="lb-slots">${slots}</div></article>`
  }
  // Things Luna remembers about you that match the search words (plain word match: there are only a few hundred).
  function libFactHits(text) {
    const stop = new Set('the and for are was what when where how why who which with does did this that from have your about into can should would could you there their then than will just me my'.split(' '))
    const terms = text.toLowerCase().match(/[a-z0-9]{3,}/g)?.filter(t => !stop.has(t)) || []
    if (!terms.length) return []
    return (libGraph?.facts || []).map(f => {
      const words = f.content.toLowerCase().match(/[a-z0-9]{3,}/g) || []
      return { f, n: terms.filter(t => words.some(w => w.startsWith(t.slice(0, Math.max(4, t.length - 2))))).length }
    }).filter(x => x.n >= Math.min(2, terms.length)).sort((a, b) => b.n - a.n).slice(0, 5).map(x => x.f)
  }
  function libRefHtml(d) {
    return `<article class="lb-doc">
      <p class="lb-eyebrow">${icon('globe', 13)}${esc(d.collection || 'Reference')}</p>
      <h2>${esc(d.title)}</h2>
      <div class="lb-meta"><span>Reference collection</span><span class="is-ok">Offline on Luna’s server</span></div>
      <div class="lb-text">${libParas(d.text)}</div></article>`
  }
  async function libSearch(text) {
    libQuery = text
    libBusy = ''
    lastHtml = ''
    libHits = []
    libRefHits = []
    libBusy = 'Searching…'
    drawLibraryView(false)
    const own = libRef ? Promise.resolve({ hits: [] })
      : kb('/search', { method: 'POST', body: JSON.stringify({ query: text, shelf: libShelf && libShelf !== '*' ? libShelf : null, k: 8 }) })
    const refs = libShelf && libShelf !== '*' ? Promise.resolve({ hits: [] })
      : kb('/reference/search', { method: 'POST', body: JSON.stringify({ query: text, collection: libRef || null, k: 6 }) }).catch(() => ({ hits: [] }))
    const [r, rr] = await Promise.all([own, refs])
    libBusy = ''
    libHits = r.hits
    libRefHits = rr.hits
    galaxy.highlight([...new Set(libHits.map(h => h.doc_id)), ...libFactHits(text).map(f => `fact:${f.id}`)])
    lastHtml = ''
    drawLibraryView(true)
  }
  async function libSave(fn, busyText) {
    libBusy = busyText
    lastHtml = ''
    drawLibraryView(false)
    try {
      const d = await fn()
      const docs = d.documents || [d]
      say(d.errors?.length ? `${d.errors[0].file}: ${d.errors[0].message}`
        : docs[0]?.duplicate ? `Already in your library: ${docs[0].title}` : `Saved ${docs.length > 1 ? `${docs.length} documents` : docs[0].title}`, 6000)
      libBusy = ''
      await refreshApp()
      if (docs.length && !docs[0].duplicate) galaxy.highlight(docs.map(x => x.id))
    } catch (err) {
      libBusy = ''
      drawLibraryView(false)
      say(err.message, 9000)
    }
  }
  async function libSubmit(text) {
    const mode = libMode
    input.value = ''
    fitInput()
    if (coarse) input.blur()
    setLibMode('search')
    try {
      if (mode === 'shelf') {
        const s = await kb('/shelves', { method: 'POST', body: JSON.stringify({ name: text }) })
        libShelf = s.id
        lastHtml = ''
        await refreshApp()
        say(`Shelf “${s.name}” is ready`)
      } else if (mode === 'text') {
        libSave(() => kb('/documents/text', { method: 'POST', body: JSON.stringify({ text, shelf: saveShelf() }) }), 'Saving your text…')
      } else if (mode === 'link' || /^(https?:\/\/|www\.)\S+$/i.test(text)) {
        libSave(() => kb('/documents/url', { method: 'POST', body: JSON.stringify({ url: text, shelf: saveShelf() }) }), 'Reading the page…')
      } else await libSearch(text)
    } catch (err) { say(err.message, 8000) }
  }
  fileInput.addEventListener('change', () => {
    const files = [...fileInput.files]
    fileInput.value = ''
    if (!files.length) return
    const form = new FormData()
    files.forEach(f => form.append('files', f))
    if (saveShelf()) form.append('shelf', saveShelf())
    libSave(() => kb('/documents/file', { method: 'POST', body: form }), `Reading ${files.length > 1 ? `${files.length} files` : files[0].name}…`)
  })
  async function libClick(btn) {
    const act = btn.dataset.l
    if (act === 'shelf') { libShelf = btn.dataset.id; libQuery = ''; libHits = []; galaxy.focusShelf(libShelf); lastHtml = ''; refreshApp(); return }
    if (act === 'open') { libOpen(btn.dataset.id, btn.dataset.mark || ''); return }
    if (act === 'ref') { libOpen(`ref:${btn.dataset.path}`, btn.dataset.mark || ''); return }
    if (act === 'fact') { libOpen(`fact:${btn.dataset.id}`); return }
    if (act === 'profile') { libOpen('profile'); return }
    const factId = () => encodeURIComponent(libView.slice(5))
    const reload = (msg, back = true) => { say(msg); libGraph = null; libEditing = false; if (back) libBack(); else { libDoc = null; lastHtml = '' } refreshApp(true) }
    if (act === 'edit') { libEditing = true; lastHtml = ''; drawLibraryView(); sheetBody.querySelector('.lb-edit')?.focus(); return }
    if (act === 'cancel-edit') { libEditing = false; lastHtml = ''; drawLibraryView(); return }
    if (act === 'save-edit') {
      const text = sheetBody.querySelector('.lb-edit')?.value.trim()
      if (!text) { say("A memory can't be empty; forget it instead"); return }
      btn.disabled = true
      try { await kb(`/facts/${factId()}`, { method: 'PATCH', body: JSON.stringify({ content: text }) }); reload('Corrected', false) }
      catch (err) { say(err.message); btn.disabled = false }
      return
    }
    if (act === 'private') {
      btn.disabled = true
      try { await kb(`/facts/${factId()}`, { method: 'PATCH', body: JSON.stringify({ private: !libDoc?.private }) }); reload(libDoc?.private ? 'Luna will use it again' : 'Kept out of answers', false) }
      catch (err) { say(err.message); btn.disabled = false }
      return
    }
    if (act === 'forget-conv' && btn.dataset.armed !== '1') {
      btn.dataset.armed = '1'; btn.textContent = 'Tap again: forget all of it'
      setTimeout(() => { if (btn.isConnected) { btn.dataset.armed = ''; btn.textContent = 'Forget everything Luna learned from that conversation' } }, 4000)
      return
    }
    if (act === 'forget-conv') {
      btn.disabled = true
      try { const r = await kb(`/conversations/${encodeURIComponent(btn.dataset.id)}/forget`, { method: 'POST' }); reload(`Forgot ${r.forgotten.length} memor${r.forgotten.length === 1 ? 'y' : 'ies'} from that conversation`) }
      catch (err) { say(err.message); btn.disabled = false }
      return
    }
    if (act === 'selftest') {
      btn.disabled = true
      try { await kb('/memory/selftest', { method: 'POST' }); say('Testing… results here in a minute or two') }
      catch (err) { say(err.message); btn.disabled = false }
      return
    }
    if (act === 'export') {
      try {
        const data = await kb('/memory/export')
        const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 1)], { type: 'application/json' }))
        const a = Object.assign(document.createElement('a'), { href: url, download: `luna-memory-${new Date().toISOString().slice(0, 10)}.json` })
        document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 5000)
        say(`Exported ${data.memories.length} memories`)
      } catch (err) { say(err.message) }
      return
    }
    if (act === 'confirm') {
      btn.disabled = true
      try {
        await kb(`/facts/${encodeURIComponent(libView.slice(5))}/confirm`, { method: 'POST' })
        say('Confirmed')
        libGraph = null
        libBack()
        refreshApp()
      } catch (err) { say(err.message); btn.disabled = false }
      return
    }
    if (act === 'forget' && btn.dataset.armed !== '1') {
      btn.dataset.armed = '1'
      btn.textContent = 'Tap again to forget'
      setTimeout(() => { if (btn.isConnected) { btn.dataset.armed = ''; btn.innerHTML = `${icon('trash', 15)}Forget this` } }, 4000)
      return
    }
    if (act === 'forget') {
      btn.disabled = true
      try {
        await kb(`/facts/${encodeURIComponent(libView.slice(5))}`, { method: 'DELETE' })
        say('Forgotten')
        libGraph = null
        libBack()
        refreshApp()
      } catch (err) { say(err.message); btn.disabled = false }
      return
    }
    if (act === 'clear') { libBack(); return }
    if (act === 'all') { libShelf = '*'; libQuery = ''; libHits = []; lastHtml = ''; refreshApp(); return }
    if (act === 'upload') { fileInput.click(); return }
    if (act === 'link' || act === 'text' || act === 'newshelf') { setLibMode(act === 'newshelf' ? 'shelf' : act); input.focus(); return }
    if (act === 'move') { libMoving = !libMoving; lastHtml = ''; drawLibraryView(false); return }
    if (act === 'delete' && btn.dataset.armed !== '1') {
      btn.dataset.armed = '1'
      btn.textContent = 'Tap again to delete'
      setTimeout(() => { if (btn.isConnected) { btn.dataset.armed = ''; btn.innerHTML = icon('trash', 16) } }, 4000)
      return
    }
    btn.disabled = true
    try {
      if (act === 'moveto') {
        const d = await kb(`/documents/${encodeURIComponent(libView)}`, { method: 'PATCH', body: JSON.stringify({ shelf: btn.dataset.id }) })
        libDoc = { ...libDoc, ...d }
        libMoving = false
        say(`Moved to ${shelfName(d.shelf_id)}`)
        libGraph = null
        refreshApp()
      } else if (act === 'delete') {
        await kb(`/documents/${encodeURIComponent(libView)}`, { method: 'DELETE' })
        say('Deleted')
        libBack()
        refreshApp()
      }
    } catch (err) { say(err.message) } finally { btn.disabled = false }
  }
  function libOpen(id, mark = '') {
    libEditing = false
    libView = id
    libMark = mark
    libDoc = null
    libMoving = false
    lastHtml = ''
    sheetBody.innerHTML = '<p class="vop-empty">Opening…</p>'
    refreshApp(true)
  }

  // The constellation. Plain canvas, perspective-projected points; a few hundred points and lines,
  // batched into a handful of strokes per frame so it stays smooth on an old phone.
  const galaxy = (() => {
    const el = document.createElement('div')
    el.className = 'lb-sky'
    el.innerHTML = '<canvas></canvas><p class="lb-sky-hint">Core: you, then your passages · outer: articles</p>'
    const cv = el.querySelector('canvas')
    const ctx = cv.getContext('2d')
    let W = 0, H = 0, dpr = 1, raf = 0, born = 0
    let core = [], coreLinks = [], dust = [], dustLinks = [], nodes = [], links = [], hubs = [], refs = [], coreDot = 1.2
    let you = [], youLinks = []
    let rotY = 0.7, rotX = -0.32, velY = 0.0018, drag = null, aim = null, lift = 0
    let lit = new Set()
    let seed = 7
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647
    const hash = s => { let h = 2166136261; for (const c of String(s)) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return (h >>> 0) / 4294967296 }
    const fib = (i, n) => { const y = 1 - ((i + 0.5) / n) * 2, r = Math.sqrt(1 - y * y), t = i * 2.399963; return [Math.cos(t) * r, y, Math.sin(t) * r] }
    const scale = (p, k) => [p[0] * k, p[1] * k, p[2] * k]
    function nearest(pts, k, maxD) {
      const out = [], seen = new Set()
      pts.forEach((a, i) => {
        pts.map((b, j) => [j, Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2])])
          .filter(([j, d]) => j !== i && d < maxD).sort((x, y) => x[1] - y[1]).slice(0, k)
          .forEach(([j]) => { const key = i < j ? `${i}-${j}` : `${j}-${i}`; if (!seen.has(key)) { seen.add(key); out.push([i, j]) } })
      })
      return out
    }
    function load(g) {
      seed = 7
      // The core: one point per passage of your library (sampled past 330), so it grows as the library does.
      const pts = g.points || [], n = pts.length
      const cr = n ? 0.1 + 0.2 * Math.min(1, Math.sqrt(n / 160)) : 0
      core = pts.map((pt, i) => ({ ...pt, p: n === 1 ? [0, 0, 0] : scale(fib(i, n), cr * (0.95 + rnd() * 0.08)) }))
      const gap = n > 1 ? cr * 3.6 / Math.sqrt(n) : 0
      coreLinks = n > 4 ? nearest(core.map(c => c.p), 3, gap * 1.7) : core.slice(1).map((_, i) => [i, i + 1])
      coreDot = n < 40 ? 2.2 : n < 120 ? 1.6 : 1.2
      // Innermost: you. One warm point per thing Luna remembers about you, grouped by kind (category bands).
      const facts = g.facts || [], fr = facts.length ? Math.min(0.13, 0.05 + 0.012 * Math.sqrt(facts.length)) : 0
      you = facts.map((f, i) => ({ ...f, p: facts.length === 1 ? [0, 0, 0] : scale(fib(i, facts.length), fr) }))
      youLinks = you.length > 3 ? nearest(you.map(f => f.p), 2, fr * 1.2).filter(([a, b]) => you[a].category === you[b].category)
        : you.slice(1).map((_, i) => [i, i + 1])
      const shelves = g.shelves.filter(s => s.documents) .concat(g.nodes.length ? [] : g.shelves)
      hubs = shelves.map((s, i) => ({ id: s.id, name: s.name, p: scale(fib(i, Math.max(shelves.length, 4)), 0.82) }))
      const hubOf = Object.fromEntries(hubs.map(h => [h.id, h]))
      nodes = g.nodes.map(d => {
        const h = hubOf[d.shelf_id], a = hash(d.id) * Math.PI * 2, b = 0.25 + hash(`${d.id}b`) * 0.6
        const off = [Math.cos(a) * b, (hash(`${d.id}c`) - 0.5) * 0.95, Math.sin(a) * b]
        const p = h ? [h.p[0] + off[0], h.p[1] + off[1], h.p[2] + off[2]] : off
        const len = Math.hypot(...p) || 1
        return { ...d, hub: h, p: scale(p, (0.58 + hash(`${d.id}r`) * 0.4) / len) }
      })
      const at = Object.fromEntries(nodes.map((d, i) => [d.id, i]))
      links = g.edges.filter(e => e.a in at && e.b in at).map(e => [at[e.a], at[e.b], e.w])
      // Reference collections: big outer hubs, offset from the shelves, sized by how many articles they hold.
      const cols = g.collections || []
      refs = cols.map((c, i) => {
        const f = fib(i, Math.max(cols.length, 6)), a = 1.1
        return { ...c, p: scale([f[0] * Math.cos(a) - f[2] * Math.sin(a), f[1] * 0.8, f[0] * Math.sin(a) + f[2] * Math.cos(a)], 1.22),
                 size: 10 + Math.log10(Math.max(10, c.articles)) * 3 }
      })
      const big = n => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}K` : String(n)
      refs.forEach(r => { r.count = big(r.articles) })
      // The outer web: real reference articles (recently opened ones first), each around its collection's hub.
      const refAt = Object.fromEntries(refs.map((r, i) => [r.book, i]))
      dust = (g.articles || []).filter(a => a.hub in refAt).map(a => {
        const ri = refAt[a.hub], r = refs[ri], ang = hash(a.path) * Math.PI * 2, d = 0.13 + hash(`${a.path}d`) * 0.24
        return { ...a, ri, label: a.title.length > 20 ? `${a.title.slice(0, 19)}…` : a.title,
                 p: [r.p[0] + Math.cos(ang) * d, r.p[1] + (hash(`${a.path}y`) - 0.5) * d * 1.4, r.p[2] + Math.sin(ang) * d] }
      })
      dustLinks = nearest(dust.map(d => d.p), 1, 0.3).filter(([a, b]) => dust[a].ri === dust[b].ri)
      born = performance.now()
    }
    // Rotate (Y then X) and project; z grows towards the viewer.
    let cy = 0, sy = 0, cx = 0, sx = 0, R = 1, ox = 0, oy = 0
    function project(p, out) {
      const x1 = p[0] * cy - p[2] * sy, z1 = p[0] * sy + p[2] * cy
      const y2 = p[1] * cx - z1 * sx, z2 = p[1] * sx + z1 * cx
      const k = 3.2 / (3.2 - z2)
      out[0] = ox + x1 * k * R; out[1] = oy + y2 * k * R; out[2] = z2; out[3] = k
      return out
    }
    function size() {
      const w = el.clientWidth, h = el.clientHeight
      dpr = Math.min(2, window.devicePixelRatio || 1)
      if (w !== W || h !== H) { W = w; H = h; cv.width = w * dpr; cv.height = h * dpr }
    }
    function strokeBatch(pairs, P, color, alphaOf) {
      const buckets = [[], [], []]
      for (const [a, b, w] of pairs) {
        const z = (P[a][2] + P[b][2]) / 2
        buckets[z < -0.25 ? 0 : z < 0.25 ? 1 : 2].push([a, b, w])
      }
      buckets.forEach((list, i) => {
        if (!list.length) return
        ctx.strokeStyle = `rgba(${color},${alphaOf(i)})`
        ctx.beginPath()
        for (const [a, b] of list) { ctx.moveTo(P[a][0], P[a][1]); ctx.lineTo(P[b][0], P[b][1]) }
        ctx.stroke()
      })
    }
    const depthA = z => 0.25 + 0.75 * Math.max(0, Math.min(1, (z + 1.1) / 2.2))
    function frame(t) {
      raf = 0
      if (!el.isConnected || !showing() || app !== 'library' || libView || document.hidden) return
      size()
      if (!W || !H) { raf = requestAnimationFrame(frame); return }
      if (aim) {
        let dy = ((aim.y - rotY + Math.PI) % (Math.PI * 2) + Math.PI * 2) % (Math.PI * 2) - Math.PI
        rotY += dy * 0.08
        rotX += (aim.x - rotX) * 0.08
        if (Math.abs(dy) < 0.002 && Math.abs(aim.x - rotX) < 0.002) aim = null
      } else if (!drag) {
        rotY += velY
        velY += (0.0018 - velY) * 0.02                     // drag momentum fades back to the idle drift
      }
      const fade = Math.min(1, (t - born) / 900)
      cy = Math.cos(rotY); sy = Math.sin(rotY); cx = Math.cos(rotX); sx = Math.sin(rotX)
      // With a panel open the sphere glides up and shrinks a little, so it stays in view above it.
      lift += ((sheet.classList.contains('lb-panel-open') ? 1 : 0) - lift) * 0.08
      R = Math.min(W * 0.46, H * 0.34) * (1 - 0.3 * lift); ox = W / 2; oy = H * (0.49 - 0.22 * lift)
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, W, H)
      ctx.globalAlpha = fade
      ctx.lineWidth = 0.6
      // Shelf hubs: soft navy glows behind everything.
      const HP = hubs.map(h => project(h.p, []))
      HP.forEach((q, i) => {
        const r = 30 * q[3]
        const g = ctx.createRadialGradient(q[0], q[1], 0, q[0], q[1], r)
        g.addColorStop(0, `rgba(70,105,190,${0.42 * depthA(q[2])})`); g.addColorStop(1, 'rgba(40,60,120,0)')
        ctx.fillStyle = g
        ctx.beginPath(); ctx.arc(q[0], q[1], r, 0, Math.PI * 2); ctx.fill()
      })
      const RP = refs.map(c => project(c.p, []))
      ctx.strokeStyle = 'rgba(190,170,255,0.10)'
      ctx.beginPath()
      RP.forEach(q => { ctx.moveTo(q[0], q[1]); ctx.lineTo(ox, oy) })
      ctx.stroke()
      RP.forEach((q, i) => {
        const r = refs[i].size * q[3] * 2.2, a = depthA(q[2])
        const g = ctx.createRadialGradient(q[0], q[1], 0, q[0], q[1], r)
        g.addColorStop(0, `rgba(150,120,255,${0.38 * a})`); g.addColorStop(1, 'rgba(90,60,180,0)')
        ctx.fillStyle = g
        ctx.beginPath(); ctx.arc(q[0], q[1], r, 0, Math.PI * 2); ctx.fill()
        ctx.strokeStyle = `rgba(220,210,255,${0.45 * a})`; ctx.lineWidth = 0.8
        ctx.beginPath(); ctx.arc(q[0], q[1], refs[i].size * q[3] * 0.55, 0, Math.PI * 2); ctx.stroke()
        ctx.fillStyle = `rgba(245,240,255,${0.9 * a})`
        ctx.beginPath(); ctx.arc(q[0], q[1], 1.8 * q[3], 0, Math.PI * 2); ctx.fill()
      })
      ctx.lineWidth = 0.6
      const DP = dust.map(d => project(d.p, []))
      ctx.strokeStyle = 'rgba(200,190,255,0.07)'
      ctx.beginPath()
      dust.forEach((d, i) => { ctx.moveTo(DP[i][0], DP[i][1]); ctx.lineTo(RP[d.ri][0], RP[d.ri][1]) })
      ctx.stroke()
      strokeBatch(dustLinks, DP, '255,255,255', i => [0.05, 0.09, 0.14][i])
      const CP = core.map(c => project(c.p, []))
      strokeBatch(coreLinks, CP, '255,255,255', i => [0.1, 0.22, 0.42][i])
      const NP = nodes.map(d => project(d.p, []))
      // Spokes: each document to its shelf hub, then document-to-document similarity.
      ctx.strokeStyle = 'rgba(150,175,235,0.13)'
      ctx.beginPath()
      nodes.forEach((d, i) => { const h = d.hub && HP[hubs.indexOf(d.hub)]; if (h) { ctx.moveTo(NP[i][0], NP[i][1]); ctx.lineTo(h[0], h[1]) } })
      ctx.stroke()
      ctx.lineWidth = 0.8
      strokeBatch(links, NP, '255,255,255', i => [0.16, 0.3, 0.52][i])
      if (lit.size) {
        ctx.strokeStyle = 'rgba(190,210,255,0.8)'
        ctx.beginPath()
        for (const [a, b] of links) if (lit.has(nodes[a].id) || lit.has(nodes[b].id)) { ctx.moveTo(NP[a][0], NP[a][1]); ctx.lineTo(NP[b][0], NP[b][1]) }
        ctx.stroke()
      }
      ctx.fillStyle = '#fff'
      CP.forEach((q, i) => {
        const on = lit.has(core[i].doc_id), s = on ? coreDot + 1 : coreDot
        ctx.globalAlpha = fade * (on ? 1 : 0.2 + 0.8 * depthA(q[2]))
        ctx.fillRect(q[0] - s / 2, q[1] - s / 2, s, s)
      })
      const YP = you.map(f => project(f.p, []))
      strokeBatch(youLinks, YP, '255,200,140', i => [0.18, 0.32, 0.5][i])
      if (you.length) {
        const g = ctx.createRadialGradient(ox, oy, 0, ox, oy, 70 * (R / 300))
        g.addColorStop(0, 'rgba(255,180,110,0.16)'); g.addColorStop(1, 'rgba(255,160,90,0)')
        ctx.globalAlpha = fade; ctx.fillStyle = g
        ctx.beginPath(); ctx.arc(ox, oy, 70 * (R / 300), 0, Math.PI * 2); ctx.fill()
      }
      YP.forEach((q, i) => {
        const on = lit.has(`fact:${you[i].id}`), s = on ? 4 : 2.4, waiting = !!you[i].waiting && !on
        ctx.globalAlpha = fade * (on ? 1 : (waiting ? 0.6 : 1) * (0.35 + 0.65 * depthA(q[2])))
        ctx.fillStyle = ctx.strokeStyle = on ? '#fff' : '#ffc98a'
        ctx.beginPath(); ctx.arc(q[0], q[1], (waiting ? 2.6 : s) / 2 * q[3], 0, Math.PI * 2)
        if (waiting) { ctx.lineWidth = 0.9; ctx.stroke() } else ctx.fill()
      })
      ctx.fillStyle = '#fff'
      dust.forEach((d, i) => {
        const q = DP[i], a = depthA(q[2]), s = d.recent ? 2.4 : 1.6
        ctx.globalAlpha = fade * a * (d.recent ? 0.95 : 0.7)
        ctx.fillStyle = d.recent ? '#d9d0ff' : '#fff'
        ctx.fillRect(q[0] - s / 2, q[1] - s / 2, s, s)
      })
      ctx.fillStyle = '#fff'
      // Labels never overlap: each claims a box; a later one that would collide is left out.
      const taken = []
      const claim = (x, y, w) => {
        const box = [x - 2, y - 10, x + w + 2, y + 3]
        if (taken.some(b => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) return false
        taken.push(box)
        return true
      }
      ctx.font = '700 9.5px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
      if (you.length) {
        const name = `YOU · ${you.filter(f => !f.waiting).length}`, x = ox + Math.max(14, 0.13 * R) + 8
        if (claim(x, oy + 3, ctx.measureText(name).width)) {
          ctx.globalAlpha = fade * 0.85; ctx.fillStyle = '#ffc98a'; ctx.fillText(name, x, oy + 3); ctx.fillStyle = '#fff'
        }
      }
      RP.forEach((q, i) => {
        if (q[2] < -0.6) return
        const name = `${refs[i].title.toUpperCase()} ${refs[i].count}`
        const x = q[0] + refs[i].size * q[3] * 0.55 + 6
        if (!claim(x, q[1] + 3, ctx.measureText(name).width)) return
        ctx.globalAlpha = fade * depthA(q[2]) * 0.85
        ctx.fillStyle = '#cbbcff'
        ctx.fillText(name, x, q[1] + 3)
      })
      ctx.font = '600 9.5px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
      HP.forEach((q, i) => {
        if (q[2] < -0.45) return
        const name = hubs[i].name.toUpperCase()
        if (!claim(q[0] + 10, q[1] + 3, ctx.measureText(name).width)) return
        ctx.globalAlpha = fade * depthA(q[2]) * 0.75
        ctx.fillStyle = '#9fb6ff'
        ctx.fillText(name, q[0] + 10, q[1] + 3)
      })
      const pulse = 0.5 + 0.5 * Math.sin(t / 260)
      ctx.font = '9px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
      const order = nodes.map((_, i) => i).sort((x, y) => (lit.has(nodes[y].id) - lit.has(nodes[x].id)) || NP[y][2] - NP[x][2])
      order.forEach(i => {
        const d = nodes[i], q = NP[i], a = depthA(q[2]), on = lit.has(d.id)
        const r = (1.6 + Math.min(2.2, Math.sqrt(d.passages || 1) * 0.35)) * q[3]
        if (on) {
          ctx.globalAlpha = fade * (0.35 + 0.35 * pulse)
          ctx.strokeStyle = '#cfdcff'; ctx.lineWidth = 1
          ctx.beginPath(); ctx.arc(q[0], q[1], r + 5 + pulse * 3, 0, Math.PI * 2); ctx.stroke()
        }
        ctx.globalAlpha = fade * (on ? 1 : a)
        ctx.fillStyle = on ? '#fff' : d.embedded ? '#f2f4f8' : '#8d93a3'
        ctx.beginPath(); ctx.arc(q[0], q[1], r, 0, Math.PI * 2); ctx.fill()
        const label = d.title.length > 22 ? `${d.title.slice(0, 21)}…` : d.title
        if ((on || q[2] > -0.15 || nodes.length <= 12) && claim(q[0] + r + 4, q[1] + 3, ctx.measureText(label).width)) {
          ctx.globalAlpha = fade * (on ? 0.95 : a * 0.55)
          ctx.fillText(label, q[0] + r + 4, q[1] + 3)
        }
        ctx.fillStyle = '#fff'
      })
      // Article titles on the outer web: last, and only where there's room (recently opened ones first).
      ctx.font = '8px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
      dust.forEach((d, i) => {
        const q = DP[i]
        if (q[2] < -0.3 || !claim(q[0] + 4, q[1] - 3, ctx.measureText(d.label).width)) return
        ctx.globalAlpha = fade * depthA(q[2]) * (d.recent ? 0.6 : 0.3)
        ctx.fillStyle = d.recent ? '#d9d0ff' : '#fff'
        ctx.fillText(d.label, q[0] + 4, q[1] - 3)
      })
      ctx.fillStyle = '#fff'
      ctx.globalAlpha = 1
      raf = requestAnimationFrame(frame)
    }
    function start() { if (!raf) raf = requestAnimationFrame(frame) }
    function turnTo(p) {
      const y = Math.atan2(p[0], p[2])
      const z1 = p[0] * Math.sin(y) + p[2] * Math.cos(y)
      aim = { y, x: Math.max(-1.1, Math.min(1.1, Math.atan2(p[1], z1))) }
    }
    function highlight(ids) {
      lit = new Set(ids)
      const first = nodes.find(d => lit.has(d.id)) || you.find(f => lit.has(`fact:${f.id}`))
      if (first) turnTo(first.p)
    }
    function focusShelf(id) { const h = hubs.find(x => x.id === id); if (h) turnTo(h.p) }
    // Drag to turn (with momentum); a tap opens the nearest document, or a hub's shelf.
    cv.addEventListener('pointerdown', e => {
      e.stopPropagation()
      cv.setPointerCapture?.(e.pointerId)
      aim = null
      drag = { x: e.clientX, y: e.clientY, ry: rotY, rx: rotX, moved: false, lastX: e.clientX, lastT: performance.now() }
    })
    cv.addEventListener('pointermove', e => {
      if (!drag) return
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y
      if (Math.abs(dx) + Math.abs(dy) > 6) drag.moved = true
      rotY = drag.ry + dx * 0.008
      rotX = Math.max(-1.2, Math.min(1.2, drag.rx + dy * 0.006))
      const now = performance.now()
      velY = ((e.clientX - drag.lastX) * 0.008) / Math.max(1, (now - drag.lastT) / 16.7)
      drag.lastX = e.clientX; drag.lastT = now
    })
    const release = e => {
      if (!drag) return
      const tap = !drag.moved
      drag = null
      velY = Math.max(-0.06, Math.min(0.06, velY))
      if (!tap) return
      const b = cv.getBoundingClientRect(), x = e.clientX - b.left, y = e.clientY - b.top
      let best = null, bestD = 26
      nodes.forEach(d => { const q = project(d.p, []); const dd = Math.hypot(q[0] - x, q[1] - y) - q[2] * 4; if (dd < bestD) { best = d; bestD = dd } })
      if (best) { libOpen(best.id); return }
      const near = (list, r) => {
        let hit = null, hitD = r
        list.forEach(item => { const q = project(item.p, []); const dd = Math.hypot(q[0] - x, q[1] - y); if (q[2] > -0.5 && dd < hitD) { hit = item; hitD = dd } })
        return hit
      }
      const fact = near(you, 11)
      if (fact) { libOpen(`fact:${fact.id}`); return }
      const art = near(dust, 14)
      if (art) { libOpen(`ref:${art.path}`); return }
      const pas = near(core, 10)
      if (pas) { libOpen(pas.doc_id, pas.mark); return }
      const col = refs.find(c => { const q = project(c.p, []); return Math.hypot(q[0] - x, q[1] - y) < 34 })
      if (col) {
        libRef = col.book; libShelf = ''; libQuery = ''; libHits = []; libRefHits = []
        setLibMode('search'); input.placeholder = `Search ${col.title}…`
        turnTo(col.p); lastHtml = ''; drawLibraryView(true)
        return
      }
      const hub = hubs.find(h => { const q = project(h.p, []); return Math.hypot(q[0] - x, q[1] - y) < 30 })
      if (hub) { libShelf = hub.id; libQuery = ''; libHits = []; turnTo(hub.p); lastHtml = ''; refreshApp() }
    }
    cv.addEventListener('pointerup', release)
    cv.addEventListener('pointercancel', () => { drag = null })
    el.addEventListener('touchstart', e => e.stopPropagation(), { passive: true })
    document.addEventListener('visibilitychange', () => { if (!document.hidden && el.isConnected) start() })
    return { el, load, start, highlight, focusShelf }
  })()

  // Leaving voice mode resets to the orb; coming back re-measures the track.
  new MutationObserver(() => {
    if (root.hidden) {
      clearTimeout(appTimer); clearTimeout(cookTimer)
      if (!sheet.hidden) { closeApp(); clearTimeout(closing); sheet.hidden = true; sheet.classList.remove('is-closing') }
      go('orb', { instant: true })
    } else { requestAnimationFrame(measure); pollCooking() }
  }).observe(root, { attributes: true, attributeFilter: ['hidden'] })
  if (!root.hidden) pollCooking()
  if (knowledgeView) {
    const watch = new MutationObserver(syncKnowledgePage)
    watch.observe(root, { attributes: true, attributeFilter: ['hidden'] })
    watch.observe(knowledgeView, { attributes: true, attributeFilter: ['class'] })
  }
})()
