'use strict'

;(function () {
  const apps = new Map()
  const defaultIcon = '<svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="4"/></svg>'

  function register(app) {
    if (typeof app.id !== 'string' || !/^[a-z][a-z0-9-]*$/.test(app.id) || apps.has(app.id)) {
      throw new Error('Invalid or duplicate built-in app ID: ' + app.id)
    }
    apps.set(app.id, { collections: [], icon: defaultIcon, ...app })
  }

  function registerPage({ onOpen, view = document.createElement('div'), ...app }) {
    view.id ||= 'view-' + app.id
    view.classList.add('view', 'is-hidden')
    view.dataset.lunaAppView = app.id
    register({
      ...app,
      page: true,
      open() {
        window.lunaLeaveVoice?.()
        window.lunaShowRegisteredApp?.(view)
        onOpen?.(view)
      },
    })
    if (!view.isConnected) document.getElementById('view-apps').after(view)
    return view
  }

  function registerSheet(app, createSheet) {
    register({
      ...app,
      createSheet,
      open: host => window.lunaOpenHudApp?.(app.id, host),
    })
  }

  window.lunaApps = {
    register,
    registerPage,
    registerSheet,
    entries: () => [...apps.values()].filter(app => app.listed !== false),
    sheetEntries: () => [...apps.values()].filter(app => app.createSheet),
    openPage(id) {
      const app = apps.get(id)
      if (!app?.page) return false
      app.open()
      return true
    },
    open(id, host) {
      const app = apps.get(id)
      if (!app?.open) return false
      app.open(host)
      return true
    },
  }
})()
