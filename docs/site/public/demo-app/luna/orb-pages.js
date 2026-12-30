/**
 * The page beside the orb (voice-only screen). Today's overview is on Home (app.js).
 *
 *   swipe left → My apps. The sidebar's Missions, Lab, Recipes and Systems
 *                views and the Knowledge base use the app sheets below.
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

  const right = document.createElement('section')
  right.className = 'vop vop-right'
  right.setAttribute('aria-label', 'My apps')
  right.inert = true
  window.lunaMountAppsPage?.(right)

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
    right.inert = page !== 'right'
    if (instant) { cancelAnimationFrame(anim); setX(POS[page] * width()) } else settle(velocity)
    if (!changed) return
    if (page === 'right') {
      window.lunaRefreshApps?.()
    }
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
    if (sheet.parentElement === sidebarApps && app && e.key === 'Escape' && !document.querySelector('dialog[open]')) {
      e.preventDefault()
      if (!appBack()) closeApp()
      return
    }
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
  function refreshBadges() {
    for (const [id, controller] of sheetApps) {
      if (!controller.badge) continue
      const set = (text, hot) => {
        document.querySelectorAll(`[data-badge="${id}"]`).forEach(badge => {
          badge.textContent = text || ''
          badge.classList.toggle('is-hot', Boolean(hot))
        })
      }
      controller.badge().then(([text, hot]) => set(text, hot)).catch(() => {})
    }
  }
  window.lunaRefreshAppBadges = refreshBadges

  // ── App sheets ────────────────────────────────────────────────────────────
  // The Library is also a page of its own (Knowledge base in the side bar): the same sheet, moved there
  // while that page is open and the voice screen isn't.
  const knowledgeView = document.getElementById('view-knowledge')
  const sidebarApps = document.getElementById('view-apps')
  let onPage = false
  const showing = () => !root.hidden || sheet.parentElement !== root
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
    const controller = sheetApps.get(id)
    if (!controller) return
    clearTimeout(closing)
    sheetApps.get(app)?.close?.()
    app = id
    lastHtml = ''
    sheet.hidden = false
    sheet.classList.remove('is-closing')
    sheet.dataset.app = id
    sheet.querySelector('.jx-title').textContent = controller.name
    sheet.classList.toggle('has-composer', Boolean(controller.placeholder))
    composer.hidden = !controller.placeholder
    input.placeholder = controller.placeholder || ''
    input.value = ''
    fitInput()
    live.textContent = ''
    sheetBody.innerHTML = '<p class="vop-empty">Loading…</p>'
    if (sheet.parentElement === root) root.classList.add('jx-open')
    controller.open?.(view)
    refreshApp(true)
  }
  window.lunaOpenHudApp = (id, host) => {
    if (!sheetApps.has(id)) return
    if (host === sidebarApps) sidebarApps.append(sheet)
    openApp(id)
  }

  function hideSheet() {
    clearTimeout(closing)
    sheet.hidden = true
    sheet.classList.remove('is-closing')
    if (sheet.parentElement === sidebarApps) root.append(sheet)
  }

  function closeApp() {
    clearTimeout(appTimer)
    sheetApps.get(app)?.close?.()
    app = null
    input.blur()
    sheet.classList.add('is-closing')
    closing = setTimeout(hideSheet, 240)
    root.classList.remove('jx-open')
    refreshBadges()
  }
  sheet.querySelector('.jx-back').addEventListener('click', () => { if (!appBack() && !onPage) closeApp() })
  function appBack() {
    return sheetApps.get(app)?.back?.() || false
  }

  async function refreshApp(first = false) {
    clearTimeout(appTimer)
    const id = app
    const controller = sheetApps.get(id)
    if (!controller || !showing()) return
    let next = 15000
    try {
      next = await controller.draw(first)
      if (app === id && live.dataset.sticky !== '1') live.textContent = ''
    } catch (err) {
      if (app !== id) return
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
  function resetInput() {
    input.value = ''
    fitInput()
    if (coarse) input.blur()
  }

  const sheetApps = new Map(window.lunaApps.sheetEntries().map(({ id, name, createSheet }) => {
    const active = () => app === id
    return [id, {
      name,
      ...createSheet({
        API, api, root, sheet, sheetBody, composer, input, esc, md, icon, ago, link, hero, avatar,
        active, showing, resetInput,
        open: view => openApp(id, view),
        refreshApp(first) { if (active()) return refreshApp(first) },
        invalidateThread() { if (active()) lastHtml = '' },
        setThread(...args) { if (active()) setThread(...args) },
        say(...args) { if (active()) say(...args) },
        async runAction(button, action) {
          button.disabled = true
          try {
            await action()
            if (active()) refreshApp()
          } catch (err) {
            if (active()) say(err.message)
          } finally { button.disabled = false }
        },
      }),
    }]
  }))

  composer.addEventListener('submit', async e => {
    e.preventDefault()
    const text = input.value.trim()
    const id = app
    const controller = sheetApps.get(id)
    if (!text || !controller) { input.focus(); return }
    if (controller.submit) { controller.submit(text); return }
    if (!controller.send) return
    sendBtn.disabled = true
    try {
      await controller.send(text)
      if (app !== id) return
      resetInput()
      await refreshApp()
      if (app === id) sheetBody.scrollTop = sheetBody.scrollHeight
    } catch (err) {
      if (app !== id) return
      say(err.message)
      sendBtn.disabled = false
    }
  })

  sheetBody.addEventListener('click', e => {
    const button = e.target.closest('button')
    if (!button) return
    if (button.dataset.suggest) { input.value = button.dataset.suggest; fitInput(); input.focus(); return }
    sheetApps.get(app)?.click?.(button)
  })

  function notifyVoiceVisibility() {
    for (const controller of sheetApps.values()) controller.voiceVisibility?.(!root.hidden)
  }

  // Leaving voice mode resets to the orb; coming back re-measures the track.
  new MutationObserver(() => {
    if (root.hidden) {
      clearTimeout(appTimer)
      if (!sheet.hidden) { closeApp(); clearTimeout(closing); sheet.hidden = true; sheet.classList.remove('is-closing') }
      go('orb', { instant: true })
    } else requestAnimationFrame(measure)
    notifyVoiceVisibility()
  }).observe(root, { attributes: true, attributeFilter: ['hidden'] })
  if (!root.hidden) notifyVoiceVisibility()
  if (knowledgeView) {
    const watch = new MutationObserver(syncKnowledgePage)
    watch.observe(root, { attributes: true, attributeFilter: ['hidden'] })
    watch.observe(knowledgeView, { attributes: true, attributeFilter: ['class'] })
  }
  if (sidebarApps) {
    const watch = new MutationObserver(() => {
      if (sheet.parentElement !== sidebarApps || (root.hidden && !sidebarApps.classList.contains('is-hidden'))) return
      closeApp()
      hideSheet()
    })
    watch.observe(sidebarApps, { attributes: true, attributeFilter: ['class'] })
    watch.observe(root, { attributes: true, attributeFilter: ['hidden'] })
  }
})()
