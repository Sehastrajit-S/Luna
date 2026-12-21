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
      '<button type="button" data-filter="Favorites"><span aria-hidden="true">☆</span> Favorites</button>' +
      '<button type="button" data-filter="Recent"><span aria-hidden="true">◷</span> Recent</button>' +
      collections.map(name => `<button type="button" data-filter="${name}">${folder} ${name}</button>`).join('')

    const main = document.createElement('div')
    main.className = 'apps-catalog'
    header.insertAdjacentHTML('beforeend',
      '<div class="apps-header-controls"><label class="apps-search-wrap"><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/></svg>' +
      '<input class="apps-search" type="search" placeholder="Search apps" aria-label="Search apps"><kbd>Ctrl K</kbd></label></div>')
    if (/Mac/.test(navigator.platform)) header.querySelector('kbd').textContent = '⌘ K'

    const featured = document.createElement('section')
    featured.className = 'apps-favorites'
    featured.setAttribute('aria-label', 'Favorites')
    featured.innerHTML = '<h2><span aria-hidden="true">☆</span> Favorites</h2><div class="apps-featured-grid"></div>'
    const favoritesGrid = featured.querySelector('.apps-featured-grid')
    section.insertAdjacentHTML('afterbegin', '<div class="apps-catalog-toolbar"><h2>All apps</h2><div class="apps-view-controls">' +
      '<select aria-label="Sort apps"><option value="az">A–Z</option><option value="za">Z–A</option><option value="recent">Recently opened</option></select>' +
      '<div class="apps-layout-buttons" role="group" aria-label="App layout"><button type="button" data-layout="grid" aria-label="Grid view">▦</button>' +
      '<button type="button" data-layout="list" aria-label="List view">☰</button></div></div></div>')
    const empty = document.createElement('p')
    empty.className = 'apps-empty'
    empty.setAttribute('role', 'status')
    section.append(empty)
    main.append(header, filters, custom, featured, section)
    home.append(main)

    const search = header.querySelector('.apps-search')
    const sort = section.querySelector('select')
    const title = section.querySelector('h2')
    const filterButtons = [...filters.querySelectorAll('button')]
    const layoutButtons = [...section.querySelectorAll('[data-layout]')]
    let mode = 'Apps'
    let layout = 'grid'
    let favorites = readIds('luna.apps.favorites', ['deskspace', 'tasks', 'notes', 'news'])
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
        if (mode === 'Recent' || sort.value === 'recent') render()
      })
      const pin = document.createElement('button')
      pin.type = 'button'
      pin.className = 'apps-pin'
      pin.addEventListener('click', () => {
        favorites = favorites.includes(id) ? favorites.filter(item => item !== id) : [...favorites, id]
        writeIds('luna.apps.favorites', favorites)
        render()
      })
      card.append(pin)
    }

    function render() {
      const cards = [...list.children]
      const query = search.value.trim().toLowerCase()
      const rank = id => recent.includes(id) ? recent.indexOf(id) : Infinity
      const name = card => card.querySelector('.app-tile-name').textContent
      cards.forEach(prepare)
      cards.sort((a, b) =>
        ((mode === 'Recent' || sort.value === 'recent') && (rank(a.dataset.appId) - rank(b.dataset.appId))) ||
        name(a).localeCompare(name(b)) * (sort.value === 'za' ? -1 : 1))
      let visible = 0
      for (const card of cards) {
        const id = card.dataset.appId
        const favorite = favorites.includes(id)
        const pin = card.querySelector('.apps-pin')
        pin.textContent = favorite ? '★' : '☆'
        pin.setAttribute('aria-pressed', String(favorite))
        pin.setAttribute('aria-label', (favorite ? 'Remove from favorites: ' : 'Add to favorites: ') + name(card))
        pin.title = pin.getAttribute('aria-label')
        const matches = query.split(/\s+/).every(word => card.querySelector('.app-tile').textContent.toLowerCase().includes(word))
        const included = mode === 'Apps' || (mode === 'Favorites' && favorite) ||
          (mode === 'Recent' && recent.includes(id)) || byId.get(id)?.collections.includes(mode)
        card.hidden = !matches || !included
        if (!card.hidden) visible++
      }
      // Keep focused controls in place when the current order did not change.
      cards.forEach((card, index) => {
        if (list.children[index] !== card) list.insertBefore(card, list.children[index] || null)
      })

      featured.hidden = mode !== 'Apps' || Boolean(query)
      favoritesGrid.replaceChildren()
      if (!featured.hidden) {
        for (const id of favorites) {
          const card = cards.find(item => item.dataset.appId === id)
          if (!card) continue
          const launch = card.querySelector('.app-tile')
          const favorite = document.createElement('button')
          favorite.type = 'button'
          favorite.className = 'apps-featured-tile'
          favorite.dataset.appId = id
          favorite.append(launch.querySelector('.app-tile-icon').cloneNode(true), launch.querySelector('.app-tile-name').cloneNode(true))
          favorite.addEventListener('click', () => launch.click())
          favoritesGrid.append(favorite)
        }
        featured.hidden = !favoritesGrid.children.length
      }

      title.textContent = mode === 'Apps' ? 'All apps' : mode
      empty.hidden = visible > 0
      empty.textContent = query ? 'No apps match your search.' : mode === 'Recent'
        ? 'Apps you open will appear here.' : mode === 'Favorites' ? 'Star an app to add it here.' : 'No apps here yet.'
      for (const control of filterButtons) control.setAttribute('aria-pressed', String(control.dataset.filter === mode))
      for (const control of layoutButtons) control.setAttribute('aria-pressed', String(control.dataset.layout === layout))
      list.dataset.layout = layout
    }

    search.addEventListener('input', render)
    sort.addEventListener('change', render)
    for (const control of filterButtons) control.addEventListener('click', () => { mode = control.dataset.filter; render() })
    for (const control of layoutButtons) control.addEventListener('click', () => { layout = control.dataset.layout; render() })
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
      window.lunaMountApps?.(host.querySelector('.custom-apps'), { compact: true })
      return
    }

    setupCatalog(host)
  }

  window.lunaMountAppsPage = mount
  mount(sidebarPage)
})()
