/**
 * The side bar: one slim bar for every page, the voice screen and every screen size.
 *
 * Chat swaps the bar's contents for New chat, a search box and the previous chats; its back
 * arrow returns to the menu.
 * Wide screens: it stands beside the page and hides to a single button; the choice is remembered.
 * Narrow screens (phones, small windows): the page gets the full width and the menu button at
 * the top slides the same bar over it. On the voice screen it is as on wide screens.
 * Ctrl+\ (⌘+\ on Mac) toggles it either way.
 */
'use strict'

;(function () {
  const voice = document.getElementById('voice-only')
  const vision = document.getElementById('vision-intel')

  const KEY = 'luna_side_rail_hidden'
  const narrow = window.matchMedia('(max-width: 760px)')
  const body = document.body
  const voiceOpen = () => Boolean(voice && !voice.hidden)

  const svg = (paths, size = 21) => `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${paths}</svg>`
  // `views`: the pages that light the item up.
  // A refresh reopens the page you were on (this tab only); a fresh start still lands on voice.
  const PAGE_KEY = 'luna.page'
  const savedPage = (() => { try { return sessionStorage.getItem(PAGE_KEY) } catch { return null } })()
  let restoring = !!savedPage && !['voice', 'vision'].includes(savedPage) && !new URLSearchParams(location.search).get('view')
  setTimeout(() => { restoring = false }, 10000)
  const ITEMS = [
    { id: 'home', name: 'Home', icon: '<path d="M4 11l8-7 8 7v8a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19z"/><path d="M9.5 20.5v-6h5v6"/>', open: () => window.lunaShowHome?.(), views: ['dashboard'] },
    { id: 'voice', name: 'Luna', title: 'Luna: talk hands-free', icon: '<path d="M18.5 15.5A8 8 0 1 1 11 4a6.5 6.5 0 0 0 7.5 11.5z"/>' },
    { id: 'chat', name: 'Chat', icon: '<path d="M6.5 4.5h11a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3H11L6.5 20v-3.5a3 3 0 0 1-3-3v-6a3 3 0 0 1 3-3z"/>', open: () => window.lunaShowChat?.(), views: ['chat'] },
    { id: 'vision', name: 'Vision', title: 'Visual Intelligence', icon: '<path d="M4 8V5h3M17 5h3v3M20 16v3h-3M7 19H4v-3"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r="1"/>', open: () => window.lunaOpenVision?.() },
    { id: 'explore', name: 'Explore', icon: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>', open: () => window.lunaOpenExplore?.() },
    { id: 'knowledge', name: 'KBase', title: 'Knowledge base', icon: '<circle cx="12" cy="12" r="2.6"/><circle cx="5.5" cy="6" r="2"/><circle cx="18.5" cy="7" r="2"/><circle cx="6.5" cy="18.5" r="2"/><circle cx="17.5" cy="18" r="2"/><path d="M7 7.4l3 2.7M16.8 8.1l-2.6 2.2M7.8 17l2.5-3M16 16.6l-2.2-2.7"/>', open: () => window.lunaOpenKnowledge?.(), views: ['knowledge'] },
    { id: 'apps', name: 'Apps', icon: '<rect x="4" y="4" width="6.5" height="6.5" rx="1.6"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.6"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.6"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.6"/>', open: () => window.lunaOpenApps?.(), views: ['apps', 'clock', 'budget', 'tasks', 'notes', 'remote', 'news', 'meeting'] },
    { id: 'plugins', name: 'Plugins', title: 'Plugins and skills', icon: '<path d="M9.5 4.5a2 2 0 1 1 4 0V6H17a1 1 0 0 1 1 1v3.5h-1.5a2 2 0 1 0 0 4H18V18a1 1 0 0 1-1 1h-3.5v-1.5a2 2 0 1 0-4 0V19H6a1 1 0 0 1-1-1v-3.5h1.5a2 2 0 1 0 0-4H5V7a1 1 0 0 1 1-1h3.5z"/>', open: () => window.lunaOpenPlugins?.(), views: ['plugins'] },
    { id: 'settings', name: 'Settings', icon: '<circle cx="12" cy="12" r="3"/><path d="M12 3v2.4M12 18.6V21M4.9 4.9l1.7 1.7M17.4 17.4l1.7 1.7M3 12h2.4M18.6 12H21M4.9 19.1l1.7-1.7M17.4 6.6l1.7-1.7"/>', open: () => window.lunaOpenSettings?.(), views: ['settings'] },
  ]

  const rail = document.createElement('nav')
  rail.className = 'vo-rail'
  rail.setAttribute('aria-label', 'Luna pages')
  rail.innerHTML = `<button class="vo-rail-toggle" type="button">${svg('<rect x="3.5" y="4.5" width="17" height="15" rx="3"/><path d="M9.5 4.5v15"/>', 19)}</button>` +
    ITEMS.map(i => `<button class="vo-rail-item" type="button" data-rail="${i.id}"${i.title ? ` title="${i.title}" aria-label="${i.title}"` : ''}>${svg(i.icon)}<span>${i.name}</span></button>`).join('') +
    '<button class="vo-rail-item vo-rail-mood" type="button" data-rail="mood" title="Luna’s mood, and what moves it"><i></i><span>Calm</span></button>'

  // Narrow screens: the button that slides the bar over the page, and the shade behind it.
  const menuBtn = document.createElement('button')
  menuBtn.type = 'button'
  menuBtn.className = 'rail-menu-btn'
  menuBtn.title = 'Menu'
  menuBtn.setAttribute('aria-label', 'Open menu')
  menuBtn.innerHTML = svg('<path d="M4 7h16M4 12h16M4 17h16"/>', 22)
  document.querySelector('.topbar')?.prepend(menuBtn)
  const shade = document.createElement('div')
  shade.className = 'rail-shade'
  body.append(shade)
  let drawer = false

  // What the bar shows on the chat page, in place of its menu.
  const chats = document.createElement('div')
  chats.className = 'vo-chats'
  chats.setAttribute('role', 'group')
  chats.setAttribute('aria-label', 'Chats')
  chats.hidden = true
  chats.innerHTML = `<button class="vo-chats-back" type="button" aria-label="Back to menu" title="Back to menu">${svg('<path d="M15 5l-7 7 7 7"/>', 18)}<span>Chats</span></button>
    <button class="vo-chats-new" type="button">${svg('<path d="M12 5v14M5 12h14"/>', 17)}<span>New chat</span></button>
    <label class="vo-chats-search">${svg('<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>', 16)}<input type="search" placeholder="Search chats" aria-label="Search chats" autocomplete="off"></label>
    <p class="vo-chats-label">Previous chats</p>
    <ul class="recent-list" id="recent-list"><li class="recent-empty">Loading conversations…</li></ul><p class="vo-chats-none" hidden>No chats match.</p>`
  rail.append(chats)
  body.append(rail)

  const recentList = document.getElementById('recent-list')       // filled by app.js
  let chatsOpen = false

  window.addEventListener('luna:mood', ({ detail }) => {          // from personality.js
    const button = rail.querySelector('.vo-rail-mood')
    if ('hidden' in detail) { button.hidden = detail.hidden; return }
    button.querySelector('span').textContent = detail.label
    button.querySelector('i').style.background = detail.color
  })

  // Search filters the previous chats by title.
  const search = chats.querySelector('input')
  function filterChats() {
    const words = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean)
    const rows = [...recentList.querySelectorAll('.recent-row')]
    rows.forEach(r => { r.hidden = !words.every(w => r.textContent.toLowerCase().includes(w)) })
    chats.querySelector('.vo-chats-none').hidden = !rows.length || rows.some(r => !r.hidden)
  }
  search.addEventListener('input', filterChats)
  new MutationObserver(filterChats).observe(recentList, { childList: true })
  chats.querySelector('.vo-chats-back').addEventListener('click', () => {
    chatsOpen = false
    sync()
    rail.querySelector('[data-rail="chat"]').focus({ preventScroll: true })
  })
  chats.querySelector('.vo-chats-new').addEventListener('click', () => { window.lunaNewChat?.(); setDrawer(false) })
  recentList.addEventListener('click', event => { if (event.target.closest('.recent-item')) setDrawer(false) })

  // ── Where we are ──────────────────────────────────────────────────────────
  const toggleBtn = rail.querySelector('.vo-rail-toggle')
  let hidden = narrow.matches           // the voice screen on a phone starts with it hidden
  try { const saved = localStorage.getItem(KEY); if (saved) hidden = saved === '1' } catch { /* default */ }

  function sync() {
    const inVoice = voiceOpen()
    const over = narrow.matches && !inVoice            // the bar slides over the page
    const open = over ? drawer : !hidden
    rail.hidden = over && !drawer
    rail.classList.toggle('is-voice', inVoice)
    rail.classList.toggle('is-collapsed', !open)
    body.classList.toggle('rail-hidden', !open)
    body.classList.toggle('rail-drawer', over && drawer)
    menuBtn.setAttribute('aria-expanded', String(over && drawer))
    toggleBtn.title = open ? 'Hide bar' : 'Show bar'
    toggleBtn.setAttribute('aria-label', toggleBtn.title)
    toggleBtn.setAttribute('aria-expanded', String(open))
    const activeView = document.querySelector('.view:not(.is-hidden)')
    const view = activeView?.hasAttribute('data-luna-app-view') ? 'apps' : activeView?.id.replace('view-', '')
    const current = vision && !vision.hidden ? 'vision'
      : inVoice ? (voice.dataset.page === 'right' ? 'apps' : 'voice')
      : view === 'mood' ? 'mood' : ITEMS.find(i => i.views?.includes(view))?.id
    // Inside an app (Notes, Tasks…) remember that app, not just "Apps".
    const appView = !inVoice && !(vision && !vision.hidden) && activeView?.dataset.lunaAppView
    const pageKey = appView ? 'app:' + appView : current
    if (!restoring && pageKey) { try { sessionStorage.setItem(PAGE_KEY, pageKey) } catch { /* not remembered */ } }
    const showChats = current === 'chat' && chatsOpen && open
    chats.hidden = !showChats
    rail.classList.toggle('is-chats', showChats)
    body.classList.toggle('chats-open', showChats)
    rail.querySelectorAll('[data-rail]').forEach(b => {
      b.classList.toggle('is-current', b.dataset.rail === current)
      if (b.dataset.rail === current) b.setAttribute('aria-current', 'page')
      else b.removeAttribute('aria-current')
    })
  }
  const watch = new MutationObserver(sync)
  if (voice) watch.observe(voice, { attributes: true, attributeFilter: ['hidden', 'data-page'] })
  if (vision) watch.observe(vision, { attributes: true, attributeFilter: ['hidden'] })
  document.querySelectorAll('.view').forEach(v => watch.observe(v, { attributes: true, attributeFilter: ['class'] }))

  // ── Hide / show ───────────────────────────────────────────────────────────
  function setDrawer(on) {
    if (drawer === on) return
    drawer = on
    sync()
    if (narrow.matches && !voiceOpen()) (on ? toggleBtn : menuBtn).focus({ preventScroll: true })
  }
  function toggle() {
    if (narrow.matches && !voiceOpen()) return setDrawer(!drawer)
    hidden = !hidden
    sync()
    try { localStorage.setItem(KEY, hidden ? '1' : '0') } catch { /* not remembered */ }
  }
  menuBtn.addEventListener('click', toggle)

  // Touch: swipe in from the left edge to show the bar, swipe left to put it away.
  const EDGE = 28, FAR = 45
  const showing = () => !rail.hidden && !rail.classList.contains('is-collapsed')
  let from = null
  window.addEventListener('touchstart', event => {
    const t = event.touches[0]
    from = narrow.matches && event.touches.length === 1 && (showing() || t.clientX <= EDGE) ? { x: t.clientX, y: t.clientY, was: showing() } : null
    // The edge belongs to the bar, so the page under it doesn't scroll or turn as well.
    if (from && !from.was) event.stopPropagation()
  }, { capture: true, passive: true })
  window.addEventListener('touchmove', event => {
    if (!from) return
    const x = event.touches[0].clientX - from.x, y = Math.abs(event.touches[0].clientY - from.y)
    if (!from.was) event.stopPropagation()
    if (Math.abs(x) < FAR || Math.abs(x) < y * 1.5) return
    if (x > 0 !== from.was) toggle()
    from = null
  }, { capture: true, passive: true })
  for (const end of ['touchend', 'touchcancel']) window.addEventListener(end, () => { from = null }, true)
  shade.addEventListener('click', () => setDrawer(false))
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && drawer && !document.querySelector('.chat-menu')) setDrawer(false)
    if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key === '\\') {
      event.preventDefault()
      toggle()
    }
  })

  function leaveVoice() {
    if (voiceOpen()) window.lunaLeaveVoice?.()
  }

  rail.addEventListener('click', event => {
    if (event.target.closest('.vo-rail-toggle')) return toggle()
    const id = event.target.closest('[data-rail]')?.dataset.rail
    if (!id) return
    // On a narrow screen the bar makes way for the page; for Chat it stays, showing the chats.
    drawer = id === 'chat' && narrow.matches
    if (id === 'voice') { if (!voiceOpen()) window.lunaOpenVoiceOnly?.(); sync(); return }
    if (id === 'chat') chatsOpen = true
    leaveVoice()
    if (id === 'mood') window.lunaOpenMood?.()
    else ITEMS.find(i => i.id === id).open()
    sync()
  })
  window.lunaRestorePage = () => {
    if (!restoring) return false
    restoring = false
    const item = ITEMS.find(i => i.id === savedPage)
    if (savedPage.startsWith('app:')) { const ok = !!window.lunaApps?.openPage(savedPage.slice(4)); sync(); return ok }
    if (savedPage === 'mood') window.lunaOpenMood?.()
    else if (item?.open) { if (savedPage === 'chat') chatsOpen = true; item.open() }
    else return false
    sync()
    return true
  }
  narrow.addEventListener('change', () => { drawer = false; sync() })
  sync()
})()
