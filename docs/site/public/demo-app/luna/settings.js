/**
 * Settings view rendered from the backend's schema (/api/settings), so the
 * desktop app and the web UI share one source of truth. Secrets come back
 * masked and are only sent when you type a new value. Saving needs the local
 * access token (read by the desktop app's main process) or, over Tailscale, the
 * owner's trusted login.
 *
 * Layout: a sidebar of categories (the schema's sections), some with nested
 * pages, e.g. one per AI provider or integration, each with its brand logo
 * (settings-icons.js). Every field stays in one form, so a save covers changes
 * made on any page.
 */
'use strict'

;(function () {
  const API = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
  const form = document.getElementById('settings-form')
  const container = document.getElementById('settings-sections')
  const status = document.getElementById('settings-status')
  const saveBtn = document.getElementById('settings-save')
  const resetBtn = document.getElementById('settings-reset')
  if (!form || !container) return

  let fields = []
  let original = {}

  const providerLabels = {
    ollama: 'Ollama', 'openai-compatible': 'OpenAI or compatible API',
    'nvidia-nim': 'NVIDIA NIM', anthropic: 'Anthropic', google: 'Google Gemini',
    groq: 'Groq', cohere: 'Cohere', mistral: 'Mistral',
  }
  const nav = document.getElementById('settings-nav')
  const PAGE_KEY = 'luna_settings_page'
  let currentPage = sessionStorage.getItem(PAGE_KEY) || 'general'

  // Line icons in the side rail's style (side-rail.js).
  const LINE = {
    general: '<circle cx="12" cy="8.5" r="3.5"/><path d="M5 20c.8-3.6 3.6-5.5 7-5.5s6.2 1.9 7 5.5"/>',
    appearance: '<path d="M12 3.5a8.5 8.5 0 1 0 0 17c1.2 0 1.8-.8 1.8-1.7 0-1.3-1-1.6-1-2.8 0-1 .8-1.7 1.8-1.7h2.2a3.7 3.7 0 0 0 3.7-3.7C20.5 6.6 16.7 3.5 12 3.5z"/><circle cx="7.8" cy="11" r="1"/><circle cx="10.5" cy="7.3" r="1"/><circle cx="15" cy="7.6" r="1"/>',
    ai: '<rect x="6" y="6" width="12" height="12" rx="2.5"/><path d="M9.5 9.5h5v5h-5zM9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3"/>',
    voice: '<rect x="9" y="3.5" width="6" height="11" rx="3"/><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v2.5"/>',
    coding: '<path d="M8.5 7.5L4 12l4.5 4.5M15.5 7.5L20 12l-4.5 4.5M13.5 5l-3 14"/>',
    plugins: '<path d="M9.5 4.5a2 2 0 1 1 4 0V6H17a1 1 0 0 1 1 1v3.5h-1.5a2 2 0 1 0 0 4H18V18a1 1 0 0 1-1 1h-3.5v-1.5a2 2 0 1 0-4 0V19H6a1 1 0 0 1-1-1v-3.5h1.5a2 2 0 1 0 0-4H5V7a1 1 0 0 1 1-1h3.5z"/>',
    updates: '<path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v4.5h-4.5"/>',
    pc: '<rect x="3.5" y="4.5" width="17" height="11.5" rx="2"/><path d="M9 20h6M12 16v4"/>',
    search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>',
    monitoring: '<path d="M3.5 12h3.5l2.5-6 4 12 2.5-6h4.5"/>',
    other: '<circle cx="12" cy="12" r="3"/><path d="M12 3v2.4M12 18.6V21M4.9 4.9l1.7 1.7M17.4 17.4l1.7 1.7M3 12h2.4M18.6 12H21M4.9 19.1l1.7-1.7M17.4 6.6l1.7-1.7"/>',
  }
  const prefix = (...starts) => key => starts.some(start => key.startsWith(start))
  // Sections of the schema, in sidebar order. `match` picks a child page's fields out of its
  // parent's section; fields no child claims stay on the parent page.
  const PAGES = [
    { id: 'general', section: 'General', icon: 'general' },
    { id: 'appearance', section: 'Appearance', icon: 'appearance' },
    { id: 'ai', section: 'AI model', icon: 'ai', children: [
      { id: 'ai-ollama', label: 'Ollama', brand: 'ollama', provider: 'ollama', localSetup: true,
        match: key => key.startsWith('ollama_') || key === 'vision_model' || key === 'llm_context_window' },
      { id: 'ai-openai', label: 'OpenAI', brand: 'openai', provider: 'openai-compatible', match: prefix('openai_') },
      { id: 'ai-anthropic', label: 'Anthropic', brand: 'anthropic', provider: 'anthropic', match: prefix('anthropic_') },
      { id: 'ai-google', label: 'Google Gemini', brand: 'gemini', provider: 'google', match: prefix('google_') },
      { id: 'ai-groq', label: 'Groq', brand: 'groq', provider: 'groq', match: prefix('groq_') },
      { id: 'ai-mistral', label: 'Mistral', brand: 'mistral', provider: 'mistral', match: prefix('mistral_') },
      { id: 'ai-cohere', label: 'Cohere', brand: 'cohere', provider: 'cohere', match: prefix('cohere_') },
      { id: 'ai-nvidia', label: 'NVIDIA NIM', brand: 'nvidia', provider: 'nvidia-nim', match: prefix('nvidia_nim_') },
    ] },
    { id: 'voice', section: 'Voice', icon: 'voice', children: [
      { id: 'voice-elevenlabs', label: 'ElevenLabs', brand: 'elevenlabs', match: prefix('elevenlabs_') },
    ] },
    { id: 'coding', section: 'Coding', icon: 'coding' },
    // Plugin settings (GitHub repo, Spotify and Google app keys) live on the Plugins page
    // (plugins/page.js); what's left of the section is web search.
    { id: 'search', section: 'Integrations', label: 'Web search', icon: 'search', skip: key => PLUGIN_FIELD.test(key) },
    { id: 'monitoring', section: 'Monitoring', icon: 'monitoring' },
  ]
  const PLUGIN_FIELD = /^(github_|spotify_|google_workspace_)/
  // Not in the schema, because they belong to this device: each is listed while its section is shown
  // (pc-features.js, server-connection.js, phone-app.js).
  const DEVICE_PAGES = [
    { id: 'pc', label: 'This PC', icon: 'pc', section: document.getElementById('pc-features') },
    { id: 'server', label: 'Server', brand: 'tailscale', section: document.getElementById('server-connection') },
    { id: 'phone-server', label: 'Server', brand: 'tailscale', section: document.getElementById('phone-server-settings') },
    { id: 'updates', label: 'Updates', icon: 'updates', section: document.getElementById('app-updates') },
  ].filter(page => page.section)
  const devicePages = () => DEVICE_PAGES.filter(page => !page.section.hidden)

  function iconMarkup(page, size = 18) {
    const brand = page.brand && window.lunaBrandIcons?.[page.brand]
    if (brand) {
      const fill = brand.color ? ` fill="${brand.color}"` : ''
      const rule = brand.evenodd ? ' fill-rule="evenodd" clip-rule="evenodd"' : ''
      return `<svg class="settings-icon is-brand" viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true"${fill}${rule}>${brand.svg}</svg>`
    }
    return `<svg class="settings-icon" viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${LINE[page.icon] || LINE.other}</svg>`
  }

  function setStatus(text, tone = '') {
    status.textContent = text
    status.className = `settings-status${tone ? ' is-' + tone : ''}`
  }

  function control(field) {
    if (field.type === 'toggle') {
      const wrap = document.createElement('label')
      wrap.className = 'settings-switch'
      const box = document.createElement('input')
      box.type = 'checkbox'
      box.role = 'switch'
      box.checked = field.value === true || String(field.value).toLowerCase() === 'true'
      box.id = `setting-${field.key}`
      box.dataset.key = field.key
      box.className = 'settings-input'
      box.addEventListener('change', refreshDirty)
      const track = document.createElement('span')
      track.className = 'settings-switch-track'
      track.setAttribute('aria-hidden', 'true')
      wrap.append(box, track)
      return wrap
    }
    let el
    if (field.type === 'select') {
      el = document.createElement('select')
      const choices = field.options || []
      if (field.key === 'llm_provider') {
        const local = document.createElement('optgroup')
        local.label = 'Local'
        const hosted = document.createElement('optgroup')
        hosted.label = 'Cloud and hosted endpoints'
        for (const value of choices) {
          const group = value === 'ollama' ? local : hosted
          group.append(new Option(Object.hasOwn(providerLabels, value) ? providerLabels[value] : value, value))
        }
        el.append(local, hosted)
      } else {
        for (const value of choices) el.append(new Option(field.option_labels?.[value] ?? value, value))
      }
      el.value = String(field.value ?? '')
    } else {
      el = document.createElement('input')
      el.type = field.type === 'number' ? 'number' : field.type === 'secret' ? 'password' : 'text'
      if (field.type === 'number') {
        if (field.min != null) el.min = field.min
        if (field.max != null) el.max = field.max
        if (field.step != null) el.step = field.step
      }
      if (field.type === 'secret') {
        el.placeholder = field.is_set ? `${field.masked} · leave blank to keep` : 'Not set'
        el.autocomplete = 'new-password'
      } else {
        el.value = String(field.value ?? '')
      }
    }
    el.id = `setting-${field.key}`
    el.dataset.key = field.key
    el.className = 'settings-input'
    el.addEventListener('input', refreshDirty)
    el.addEventListener('change', refreshDirty)
    return el
  }

  function fieldRow(field) {
    const row = document.createElement('div')
    row.className = 'settings-row'
    row.dataset.key = field.key
    const text = document.createElement('div')
    text.className = 'settings-text'
    const label = document.createElement('label')
    label.htmlFor = `setting-${field.key}`
    label.textContent = field.label
    text.append(label)
    if (field.help || field.restart) {
      const help = document.createElement('p')
      help.className = 'settings-help'
      help.textContent = [field.help, field.restart ? 'Takes effect after restarting Luna.' : ''].filter(Boolean).join(' ')
      text.append(help)
    }
    if (field.type === 'secret') {
      const badge = document.createElement('span')
      badge.className = `settings-badge${field.is_set ? ' is-set' : ''}`
      badge.textContent = field.is_set ? 'Set' : 'Not set'
      label.append(badge)
    }
    if (field.open_link && field.link) {
      // Opens where you are: the tailnet address when Luna is used over Tailscale.
      const open = document.createElement('a')
      open.className = 'settings-open-link'
      open.href = field.link
      open.target = '_blank'
      open.rel = 'noopener noreferrer'
      open.textContent = `Open ${field.link.replace(/^https?:\/\//, '').replace(/\/$/, '')} ↗`
      if (window.electronAPI?.isElectron && window.electronAPI.openUrl) {
        open.addEventListener('click', event => { event.preventDefault(); window.electronAPI.openUrl(field.link) })
      }
      text.append(open)
    }
    if (field.show_when) row.dataset.showWhen = JSON.stringify(field.show_when)
    row.append(text, control(field))
    return row
  }

  function pageSection(page, title) {
    const section = document.createElement('section')
    section.className = 'settings-section settings-page-pane'
    section.dataset.page = page.id
    const heading = document.createElement('h2')
    heading.className = 'settings-page-title'
    heading.innerHTML = iconMarkup(page, 22)
    heading.append(title)
    section.append(heading)
    return section
  }

  function setupButton() {
    const setup = document.createElement('button')
    setup.type = 'button'
    setup.className = 'settings-model-setup'
    setup.textContent = 'Set up a local model'
    setup.addEventListener('click', () => window.lunaOpenSetup?.())
    return setup
  }

  // The pages this schema has: the known ones in order, then any new sections as plain pages.
  function pageTree() {
    const sections = new Map()
    for (const field of fields) {
      if (field.key === 'github_token') continue  // set through the GitHub plugin's connection
      if (!sections.has(field.section)) sections.set(field.section, [])
      sections.get(field.section).push(field)
    }
    const tree = []
    for (const page of PAGES) {
      const items = (sections.get(page.section) || []).filter(field => !page.skip?.(field.key))
      sections.delete(page.section)
      if (!items.length) continue
      const children = (page.children || []).map(child => ({ ...child, fields: items.filter(f => child.match(f.key)) }))
      const claimed = new Set(children.flatMap(child => child.fields.map(f => f.key)))
      tree.push({ ...page, label: page.label || page.section, fields: items.filter(f => !claimed.has(f.key)),
                  children: children.filter(child => child.fields.length) })
    }
    for (const [name, items] of sections) {
      tree.push({ id: `section-${name.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`, section: name, label: name, icon: 'other', fields: items, children: [] })
    }
    return tree
  }

  let tree = []

  function render() {
    tree = pageTree()
    const provider = fields.find(f => f.key === 'llm_provider')?.value
    const panes = []
    for (const page of tree) {
      const section = pageSection(page, page.label)
      for (const field of page.fields) section.append(fieldRow(field))
      if (page.id === 'ai') section.append(setupButton())
      if (page.children.length && !page.fields.length) {
        // Nothing of its own (Integrations): tiles that open each child page.
        const tiles = document.createElement('div')
        tiles.className = 'settings-tiles'
        for (const child of page.children) {
          const tile = document.createElement('button')
          tile.type = 'button'
          tile.className = 'settings-tile'
          tile.dataset.page = child.id
          tile.innerHTML = iconMarkup(child, 26)
          const text = document.createElement('span')
          text.className = 'settings-tile-text'
          const name = document.createElement('span')
          name.className = 'settings-tile-name'
          name.textContent = child.label
          text.append(name)
          tile.append(text)
          tile.addEventListener('click', () => showPage(child.id))
          tiles.append(tile)
        }
        section.append(tiles)
      }
      panes.push(section)
      for (const child of page.children) {
        const pane = pageSection(child, child.label)
        if (child.provider) {
          const note = document.createElement('p')
          note.className = 'settings-help settings-page-note'
          note.textContent = child.provider === provider
            ? 'Luna is using this provider now.'
            : `Used when the AI provider (AI model page) is ${child.label}.`
          pane.append(note)
        }
        for (const field of child.fields) pane.append(fieldRow(field))
        if (child.localSetup) pane.append(setupButton())
        panes.push(pane)
      }
    }
    container.replaceChildren(...panes)
    original = currentValues()
    renderNav()
    showPage(currentPage)
    refreshDirty()
  }

  function navButton(page, depth, provider) {
    const btn = document.createElement('button')
    btn.type = 'button'
    btn.className = `settings-nav-item${depth ? ' is-child' : ''}`
    btn.dataset.page = page.id
    btn.innerHTML = iconMarkup(page, depth ? 16 : 18)
    const label = document.createElement('span')
    label.className = 'settings-nav-label'
    label.textContent = page.label
    btn.append(label)
    if (page.provider && page.provider === provider) {
      const tag = document.createElement('span')
      tag.className = 'settings-nav-tag'
      tag.textContent = 'In use'
      btn.append(tag)
    }
    const dot = document.createElement('i')
    dot.className = 'settings-nav-dirty'
    dot.setAttribute('aria-hidden', 'true')
    btn.append(dot)
    btn.addEventListener('click', () => showPage(page.id))
    return btn
  }

  function renderNav() {
    if (!nav) return
    const provider = fields.find(f => f.key === 'llm_provider')?.value
    const items = []
    for (const page of tree) {
      const group = document.createElement('div')
      group.className = 'settings-nav-group'
      group.dataset.group = page.id
      group.append(navButton(page, 0, provider))
      if (page.children.length) {
        const children = document.createElement('div')
        children.className = 'settings-nav-children'
        for (const child of page.children) children.append(navButton(child, 1, provider))
        group.append(children)
      }
      items.push(group)
    }
    for (const page of devicePages()) {
      const group = document.createElement('div')
      group.className = 'settings-nav-group'
      group.dataset.group = page.id
      group.append(navButton(page, 0, provider))
      items.push(group)
    }
    // Plugins have their own page now; a link to it closes the list.
    const plugins = document.createElement('button')
    plugins.type = 'button'
    plugins.className = 'settings-nav-item settings-nav-link'
    plugins.innerHTML = iconMarkup({ icon: 'plugins' }, 18)
    const label = document.createElement('span')
    label.className = 'settings-nav-label'
    label.textContent = 'Plugins'
    const arrow = document.createElement('span')
    arrow.className = 'settings-nav-arrow'
    arrow.textContent = '→'
    plugins.append(label, arrow)
    plugins.addEventListener('click', () => window.lunaOpenPlugins?.())
    items.push(plugins)
    nav.replaceChildren(...items)
  }

  function allPageIds() {
    const ids = tree.flatMap(page => [page.id, ...page.children.map(child => child.id)])
    return [...ids, ...devicePages().map(page => page.id)]
  }

  function showPage(id) {
    if (!allPageIds().includes(id)) id = tree[0]?.id || 'general'
    currentPage = id
    try { sessionStorage.setItem(PAGE_KEY, id) } catch { /* private mode */ }
    container.querySelectorAll('.settings-page-pane').forEach(pane => { pane.hidden = pane.dataset.page !== id })
    container.hidden = DEVICE_PAGES.some(page => page.id === id)
    for (const page of DEVICE_PAGES) page.section.classList.toggle('is-off-page', id !== page.id)
    const parent = tree.find(page => page.id === id || page.children.some(child => child.id === id))
    nav?.querySelectorAll('.settings-nav-item').forEach(btn => {
      const active = btn.dataset.page === id
      btn.classList.toggle('is-active', active)
      if (active) btn.setAttribute('aria-current', 'page')
      else btn.removeAttribute('aria-current')
    })
    nav?.querySelectorAll('.settings-nav-group').forEach(group => {
      group.classList.toggle('is-open', group.dataset.group === (parent?.id ?? id))
    })
    document.querySelector('#view-settings .settings-page')?.scrollTo({ top: 0 })
  }

  // They appear once this device's app has read its own config.
  for (const { section } of DEVICE_PAGES) {
    new MutationObserver(() => { if (tree.length) { renderNav(); showPage(currentPage) } })
      .observe(section, { attributes: true, attributeFilter: ['hidden'] })
  }

  function currentValues() {
    const values = {}
    container.querySelectorAll('.settings-input[data-key]').forEach(el => {
      values[el.dataset.key] = el.type === 'checkbox' ? String(el.checked) : el.value
    })
    return values
  }

  function changes() {
    const now = currentValues()
    const out = {}
    for (const field of fields) {
      if (!Object.hasOwn(now, field.key)) continue
      const value = now[field.key]
      if (field.type === 'secret') {
        if (value.trim()) out[field.key] = value.trim()
      } else if (value !== original[field.key]) {
        out[field.key] = value
      }
    }
    return out
  }

  function refreshDirty() {
    const now = currentValues()
    // Rows that only apply to some choices (e.g. the Tailscale address when Luna is used over Tailscale).
    container.querySelectorAll('.settings-row[data-show-when]').forEach(row => {
      const rule = JSON.parse(row.dataset.showWhen)
      row.hidden = !Object.entries(rule).every(([key, value]) => now[key] === value)
    })
    const dirty = changes()
    container.querySelectorAll('.settings-row').forEach(row => row.classList.toggle('is-dirty', row.dataset.key in dirty))
    const dirtyPages = new Set([...container.querySelectorAll('.settings-row.is-dirty')]
      .map(row => row.closest('.settings-page-pane')?.dataset.page))
    nav?.querySelectorAll('.settings-nav-item').forEach(btn => btn.classList.toggle('is-dirty', dirtyPages.has(btn.dataset.page)))
    const count = Object.keys(dirty).length
    saveBtn.disabled = count === 0
    resetBtn.disabled = count === 0
    if (count) setStatus(`${count} unsaved change${count === 1 ? '' : 's'}`)
    else if (!status.classList.contains('is-ok')) setStatus('')
  }

  async function load() {
    setStatus('')
    try {
      const response = await fetch(`${API}/api/settings`)
      if (!response.ok) throw new Error(`Settings returned ${response.status}`)
      fields = (await response.json()).fields || []
      render()
      // Let other parts of the UI (e.g. the personality panel) react to saved settings.
      window.dispatchEvent(new CustomEvent('luna:settings', {
        detail: Object.fromEntries(fields.map(field => [field.key, field.value])),
      }))
    } catch (error) {
      container.replaceChildren(Object.assign(document.createElement('p'), {
        className: 'settings-loading', textContent: 'Couldn’t load settings. Check that Luna’s server is running.',
      }))
      console.error('Could not load settings', error)
    }
  }

  form.addEventListener('submit', async event => {
    event.preventDefault()
    const payload = changes()
    if (!Object.keys(payload).length) return
    saveBtn.disabled = true
    setStatus('Saving…')
    try {
      const put = token => fetch(`${API}/api/settings`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', 'X-Luna-Token': token },
        body: JSON.stringify(payload),
      })
      let response = await put((await window.electronAPI?.getLocalToken?.()) || '')
      // In a browser the token comes from the user (see web-shim.js); ask once and retry.
      if (response.status === 403 && window.electronAPI?.requestLocalToken) {
        const token = await window.electronAPI.requestLocalToken()
        if (token) response = await put(token)
      }
      const data = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(data.detail || `Save failed (${response.status})`)
      await load()
      const restart = data.restart_required?.length ? ' Restart Luna for the Whisper model change.' : ''
      setStatus(`Saved.${restart}`, 'ok')
      setTimeout(() => { if (status.classList.contains('is-ok')) setStatus('') }, 5000)
    } catch (error) {
      setStatus(error.message, 'error')
      saveBtn.disabled = false
    }
  })

  resetBtn.addEventListener('click', () => { render(); setStatus('') })

  window.loadSettingsView = load
  window.lunaShowSettingsPage = id => { currentPage = id; if (tree.length) showPage(id) }
})()
