'use strict'

;(function () {
  const template = document.getElementById('apps-page-template')
  const sidebarPage = document.getElementById('view-apps')
  const appCatalog = window.lunaApps
  const collections = ['Work', 'Development', 'Creative']

  function makeCard(app, host) {
    const card = document.createElement('div')
    card.className = 'apps-catalog-card'
    const launch = document.createElement(app.href ? 'a' : 'button')
    launch.className = 'app-tile'
    launch.dataset.app = app.id
    if (app.href) launch.href = app.href()
    else {
      launch.type = 'button'
      launch.addEventListener('click', () => appCatalog.open(app.id, host))
    }
    const icon = document.createElement('span')
    icon.className = 'app-tile-icon'
    // Icons come from built-in modules. Imported apps are rendered separately.
    icon.innerHTML = app.icon
    const name = document.createElement('span')
    name.className = 'app-tile-name'
    name.textContent = app.name
    const description = document.createElement('span')
    description.className = 'app-tile-desc'
    description.textContent = app.description
    launch.append(icon, name, description)
    if (app.badge) {
      const badge = document.createElement('span')
      badge.className = 'jx-badge'
      badge.dataset.badge = app.id
      launch.append(badge)
    }
    card.append(launch)
    return card
  }

  function readIds(key, fallback) {
    try {
      const saved = JSON.parse(localStorage.getItem(key))
      return Array.isArray(saved) ? saved.filter(id => typeof id === 'string') : fallback
    } catch { return fallback }
  }

  function writeIds(key, ids) {
    try { localStorage.setItem(key, JSON.stringify(ids)) } catch { /* Preferences are optional. */ }
  }

  const byName = (a, b) => a.name.localeCompare(b.name)
  // The sidebar groups apps by their first collection, in this order; anything else is "Other".
  const GROUPS = [...collections, 'Other']
  const groupOf = app => (app?.collections || []).find(c => collections.includes(c)) || 'Other'

  function setupCatalog(host) {
    const home = host.querySelector('.apps-home')
    const header = host.querySelector('.apps-header')
    const section = host.querySelector('.apps-built-in')
    const list = section.querySelector('.app-grid')
    const custom = host.querySelector('.custom-apps')
    home.classList.add('sidebar-app-launcher')
    list.append(...appCatalog.entries().map(app => makeCard(app, host)))
    const byId = new Map(appCatalog.entries().map(app => [app.id, app]))
    custom.removeAttribute('aria-label')
    custom.classList.add('apps-feedback')

    const filters = document.createElement('nav')
    filters.className = 'apps-filters'
    filters.setAttribute('aria-label', 'App filters')
    const folder = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>'
    filters.innerHTML = '<button type="button" data-filter="Apps" aria-label="All apps">All apps</button>' +
      '<button type="button" data-filter="Recent"><span aria-hidden="true">◷</span> Recent</button>' +
      collections.map(name => `<button type="button" data-filter="${name}">${folder} ${name}</button>`).join('')

    const main = document.createElement('div')
    main.className = 'apps-catalog'
    header.insertAdjacentHTML('beforeend',
      '<div class="apps-header-controls"><label class="apps-search-wrap"><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/></svg>' +
      '<input class="apps-search" type="search" placeholder="Search apps" aria-label="Search apps"><kbd>Ctrl K</kbd></label></div>')
    if (/Mac/.test(navigator.platform)) header.querySelector('kbd').textContent = '⌘ K'

    section.insertAdjacentHTML('afterbegin', '<div class="apps-catalog-toolbar"><h2>All apps</h2><div class="apps-view-controls">' +
      '<div class="apps-layout-buttons" role="group" aria-label="App layout"><button type="button" data-layout="grid" aria-label="Grid view">▦</button>' +
      '<button type="button" data-layout="list" aria-label="List view">☰</button></div></div></div>')
    const empty = document.createElement('p')
    empty.className = 'apps-empty'
    empty.setAttribute('role', 'status')
    section.append(empty)
    main.append(header, filters, custom, section)
    home.append(main)

    const search = header.querySelector('.apps-search')
    const title = section.querySelector('h2')
    const filterButtons = [...filters.querySelectorAll('button')]
    const layoutButtons = [...section.querySelectorAll('[data-layout]')]
    let mode = 'Apps'
    let layout = 'list'
    try { if (localStorage.getItem('luna.apps.layout') === 'grid') layout = 'grid' } catch { /* the default */ }
    let recent = readIds('luna.apps.recent', []).slice(0, 40)

    function prepare(card) {
      if (card.dataset.appId) return
      const launch = card.querySelector('.app-tile')
      const id = card.dataset.customApp ? 'custom:' + card.dataset.customApp
        : launch.dataset.app
      card.dataset.appId = id
      launch.addEventListener('click', () => {
        recent = [id, ...recent.filter(item => item !== id)].slice(0, 40)
        writeIds('luna.apps.recent', recent)
        if (mode === 'Recent') render()
      })
    }

    function render() {
      list.querySelectorAll(':scope > .apps-group-title').forEach(h => h.remove())
      const cards = [...list.children]
      const query = search.value.trim().toLowerCase()
      const name = card => card.querySelector('.app-tile-name').textContent
      cards.forEach(prepare)
      // "All apps" without a search: grouped by category, each group A–Z. Otherwise plain A–Z.
      const grouped = mode === 'Apps' && !query
      const group = card => groupOf(byId.get(card.dataset.appId))
      cards.sort((a, b) => (grouped ? GROUPS.indexOf(group(a)) - GROUPS.indexOf(group(b)) : 0) ||
        name(a).localeCompare(name(b)))
      let visible = 0
      for (const card of cards) {
        const id = card.dataset.appId
        const matches = query.split(/\s+/).every(word => card.querySelector('.app-tile').textContent.toLowerCase().includes(word))
        const included = mode === 'Apps' ||
          (mode === 'Recent' && recent.includes(id)) || byId.get(id)?.collections.includes(mode)
        card.hidden = !matches || !included
        if (!card.hidden) visible++
      }
      // Keep focused controls in place when the current order did not change.
      cards.forEach((card, index) => {
        if (list.children[index] !== card) list.insertBefore(card, list.children[index] || null)
      })
      if (grouped) {
        let last = null
        for (const card of cards) {
          if (card.hidden) continue
          const g = group(card)
          if (g === last) continue
          last = g
          const h = document.createElement('h3')
          h.className = 'apps-group-title'
          h.textContent = g
          list.insertBefore(h, card)
        }
      }

      title.textContent = mode === 'Apps' ? 'All apps' : mode
      empty.hidden = visible > 0
      empty.textContent = query ? 'No apps match your search.' : mode === 'Recent'
        ? 'Apps you open will appear here.' : 'No apps here yet.'
      for (const control of filterButtons) control.setAttribute('aria-pressed', String(control.dataset.filter === mode))
      for (const control of layoutButtons) control.setAttribute('aria-pressed', String(control.dataset.layout === layout))
      list.dataset.layout = layout
    }

    search.addEventListener('input', render)
    for (const control of filterButtons) control.addEventListener('click', () => { mode = control.dataset.filter; render() })
    for (const control of layoutButtons) control.addEventListener('click', () => {
      layout = control.dataset.layout
      try { localStorage.setItem('luna.apps.layout', layout) } catch { /* not remembered */ }
      render()
    })
    window.lunaFocusAppsSearch = () => {
      if (host.classList.contains('is-hidden') || document.querySelector('dialog[open]')) return false
      search.focus()
      return true
    }
    window.lunaMountApps?.(custom, { catalog: list, addHost: header.querySelector('.apps-header-controls'), onChange: render })
    render()
  }

  function mount(host) {
    if (!host || !template || host.querySelector('.apps-home')) return
    host.append(template.content.cloneNode(true))
    if (host !== sidebarPage) {
      host.classList.add('voice-app-launcher')
      host.querySelector('.apps-header').remove()
      host.querySelector('.apps-built-in').remove()
      const panel = host.querySelector('.custom-apps')
      window.lunaMountApps?.(panel, { compact: true })
      const mine = document.createElement('div')
      mine.className = 'app-grid my-apps-grid'
      const heading = panel.querySelector('h2')
      heading ? heading.after(mine) : panel.prepend(mine)
      // My apps: every app, A–Z (imported apps follow in their own list).
      mine.replaceChildren(...appCatalog.entries().sort(byName).map(app => makeCard(app, host)))
      panel.classList.toggle('has-my-apps', mine.children.length > 0)
      return
    }

    setupCatalog(host)
  }

  window.lunaMountAppsPage = mount
  mount(sidebarPage)
})()
