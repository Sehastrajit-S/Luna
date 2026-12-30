'use strict'

/**
 * The Plugins page (side rail → Plugins): what Luna can connect to and what she knows how to do.
 *
 *   Plugins  cards for the plugin catalog (/api/plugins) with each one's logo and status. A card
 *            opens a panel with its account and permission controls (plugins/settings.js) and the
 *            plugin's own settings from Luna's .env (e.g. GitHub's default repo), saved through
 *            /api/settings like the Settings page.
 *   Skills   the installed skills (/api/skills/installed); ones you installed can be removed.
 *
 * Logos come from settings-icons.js. Everything is shown in the page: no browser popups.
 */
;(function () {
  const root = document.getElementById('plugins-page')
  if (!root) return
  const api = window.electronAPI?.apiBase || location.origin

  // Plugin id → logo, and the .env settings that belong to it (github_token is the connection itself).
  const PLUGIN_META = {
    github: { brand: 'github', category: 'Developer tools', fields: key => key.startsWith('github_') && key !== 'github_token' },
    spotify: { brand: 'spotify', category: 'Music', fields: key => key.startsWith('spotify_') },
    clearml: { category: 'Developer tools', fields: () => false },
    gmail: { brand: 'gmail', category: 'Productivity', fields: key => key.startsWith('google_workspace_') },
  }
  // Skills don't declare a category yet; a `category` in a manifest wins over this.
  const SKILL_CATEGORY = {
    research: 'Research', 'paper-search': 'Research', 'news-search': 'News',
    'docs-search': 'Developer tools', 'coding-agent': 'Developer tools', 'dataset-builder': 'Developer tools',
    'job-search': 'Careers', 'job-application-assistant': 'Careers', 'resume-checker': 'Careers',
    'document-drafter': 'Productivity', 'file-builder': 'Productivity', 'workspace-suite': 'Productivity',
    'desktop-agent': 'Productivity', 'product-search': 'Shopping', 'local-search': 'Travel & local',
  }
  const OTHER = 'Other'
  const pluginCategory = plugin => plugin.category || PLUGIN_META[plugin.id]?.category || OTHER
  const skillCategory = skill => skill.category || SKILL_CATEGORY[skill.id] || OTHER
  const svg = (paths, size = 20) => `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${paths}</svg>`
  const LINE = {
    search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>',
    close: '<path d="M6 6l12 12M18 6L6 18"/>',
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    sparkle: '<path d="M12 3.5l1.9 5.1 5.1 1.9-5.1 1.9L12 17.5l-1.9-5.1L5 10.5l5.1-1.9z"/><path d="M18.5 16.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"/>',
    book: '<path d="M5 4.5h9.5a3 3 0 0 1 3 3V20H8a3 3 0 0 1-3-3z"/><path d="M5 17a3 3 0 0 1 3-3h9.5"/>',
    code: '<path d="M8.5 7.5L4 12l4.5 4.5M15.5 7.5L20 12l-4.5 4.5M13.5 5l-3 14"/>',
    briefcase: '<rect x="3.5" y="7.5" width="17" height="12" rx="2.5"/><path d="M9 7.5V6a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v1.5M3.5 12.5h17"/>',
    doc: '<path d="M7 3.5h7l4 4V19a1.5 1.5 0 0 1-1.5 1.5h-9.5A1.5 1.5 0 0 1 5.5 19V5A1.5 1.5 0 0 1 7 3.5z"/><path d="M14 3.5v4h4M8.5 12h7M8.5 15.5h7"/>',
    news: '<rect x="3.5" y="5" width="13" height="14.5" rx="2"/><path d="M16.5 9h3v8.5a2 2 0 0 1-2 2M7 9h6M7 12.5h6M7 16h4"/>',
    cart: '<path d="M3.5 4.5h2.2l2 10.5h10l2-7.5H7"/><circle cx="9.5" cy="19" r="1.3"/><circle cx="16.5" cy="19" r="1.3"/>',
    pin: '<path d="M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0 1 13 0c0 5.4-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.3"/>',
    monitor: '<rect x="3.5" y="4.5" width="17" height="11.5" rx="2"/><path d="M9 20h6M12 16v4"/>',
    table: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M3.5 9.5h17M3.5 14.5h17M9.5 9.5v10"/>',
    folder: '<path d="M3.5 7a2 2 0 0 1 2-2h4l2 2.5h7a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    checklist: '<path d="M4 7l1.8 1.8L9 5.5M4 14l1.8 1.8L9 12.5M12.5 7.5h7.5M12.5 14.5h7.5"/>',
  }
  // Skill id → icon; anything else gets the sparkle.
  const SKILL_ICON = {
    research: 'book', 'paper-search': 'book', 'docs-search': 'code', 'coding-agent': 'code',
    'job-search': 'briefcase', 'job-application-assistant': 'briefcase', 'resume-checker': 'checklist',
    'document-drafter': 'doc', 'file-builder': 'folder', 'dataset-builder': 'table', 'news-search': 'news',
    'product-search': 'cart', 'local-search': 'pin', 'desktop-agent': 'monitor', 'workspace-suite': 'doc',
  }

  let tab = 'plugins'
  let category = ''          // '' = all
  let plugins = []
  let skills = []
  let fields = []
  let loaded = false

  function el(tag, className, text) {
    const node = document.createElement(tag)
    if (className) node.className = className
    if (text != null) node.textContent = text
    return node
  }

  function logo(plugin, size = 26) {
    const brand = window.lunaBrandIcons?.[PLUGIN_META[plugin.id]?.brand]
    const tile = el('span', 'pl-logo')
    if (brand) {
      const fill = brand.color ? ` fill="${brand.color}"` : ''
      const rule = brand.evenodd ? ' fill-rule="evenodd" clip-rule="evenodd"' : ''
      tile.innerHTML = `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true"${fill}${rule}>${brand.svg}</svg>`
    } else {
      tile.classList.add('is-letter')
      tile.textContent = (plugin.name || '?').charAt(0).toUpperCase()
    }
    return tile
  }

  function status(plugin) {
    if (!plugin.installed) return { text: 'Not installed', tone: 'off' }
    if (!plugin.connected) return { text: 'Not connected', tone: 'warn' }
    return { text: plugin.account ? `Connected as ${plugin.account}` : 'Connected', tone: 'ok' }
  }

  function statusPill(plugin) {
    const { text, tone } = status(plugin)
    const pill = el('span', 'pl-status')
    pill.dataset.tone = tone
    if (tone === 'ok') pill.innerHTML = svg(LINE.check, 13)
    pill.append(text)
    return pill
  }

  // ── Page frame ───────────────────────────────────────────────────────────
  const header = el('div', 'dashboard-header')
  header.append(el('p', 'eyebrow', 'PLUGINS'), el('h1', '', 'Plugins'),
    el('p', 'sub', 'Connect Luna to the apps you use, and see the skills she can use.'))
  const toolbar = el('div', 'pl-toolbar')
  const tabs = el('div', 'pl-tabs')
  tabs.setAttribute('role', 'tablist')
  const tabButtons = ['plugins', 'skills'].map(id => {
    const btn = el('button', 'pl-tab', id === 'plugins' ? 'Plugins' : 'Skills')
    btn.type = 'button'
    btn.setAttribute('role', 'tab')
    btn.dataset.tab = id
    btn.addEventListener('click', () => { tab = id; category = ''; draw() })
    return btn
  })
  tabs.append(...tabButtons)
  const searchWrap = el('label', 'pl-search')
  searchWrap.innerHTML = svg(LINE.search, 16)
  const search = el('input')
  search.type = 'search'
  search.placeholder = 'Search'
  search.setAttribute('aria-label', 'Search plugins and skills')
  search.autocomplete = 'off'
  search.addEventListener('input', () => draw())
  searchWrap.append(search)
  // List or grid, like the Apps page.
  let layout = 'list'
  try { if (localStorage.getItem('luna.plugins.layout') === 'grid') layout = 'grid' } catch { /* the default */ }
  const layouts = el('div', 'apps-layout-buttons')
  layouts.setAttribute('role', 'group')
  layouts.setAttribute('aria-label', 'Plugin layout')
  const layoutButtons = [['grid', '▦', 'Grid view'], ['list', '☰', 'List view']].map(([id, sign, label]) => {
    const btn = el('button', '', sign)
    btn.type = 'button'
    btn.dataset.layout = id
    btn.setAttribute('aria-label', label)
    btn.addEventListener('click', () => {
      layout = id
      try { localStorage.setItem('luna.plugins.layout', id) } catch { /* not remembered */ }
      draw()
    })
    return btn
  })
  layouts.append(...layoutButtons)
  const tools = el('div', 'pl-tools')
  tools.append(searchWrap, layouts)
  toolbar.append(tabs, tools)
  const chips = el('div', 'pl-chips')
  chips.setAttribute('role', 'group')
  chips.setAttribute('aria-label', 'Categories')
  const body = el('div', 'pl-body')
  const pageStatus = el('p', 'settings-help pl-page-status')
  pageStatus.setAttribute('role', 'status')
  root.append(header, toolbar, chips, pageStatus, body)

  function matches(...texts) {
    const words = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean)
    const hay = texts.join(' ').toLowerCase()
    return words.every(word => hay.includes(word))
  }

  function section(title, cards) {
    if (!cards.length) return null
    const wrap = el('section', 'pl-section')
    wrap.append(el('h2', 'pl-section-title', title))
    const grid = el('div', 'pl-grid')
    grid.append(...cards)
    wrap.append(grid)
    return wrap
  }

  function pluginCard(plugin) {
    const card = el('button', 'pl-card')
    card.type = 'button'
    card.dataset.plugin = plugin.id
    const text = el('span', 'pl-card-text')
    text.append(el('span', 'pl-card-name', plugin.name), el('span', 'pl-card-desc', plugin.description))
    card.append(logo(plugin), text, statusPill(plugin))
    card.addEventListener('click', () => openPlugin(plugin.id))
    return card
  }

  function skillCard(skill) {
    const card = el('article', 'pl-card is-skill')
    const icon = el('span', 'pl-logo is-line')
    icon.innerHTML = svg(LINE[SKILL_ICON[skill.id]] || LINE.sparkle, 22)
    const text = el('span', 'pl-card-text')
    text.append(el('span', 'pl-card-name', skill.name), el('span', 'pl-card-desc', skill.description))
    const meta = el('span', 'pl-card-meta')
    if (skill.trigger) meta.append(el('code', 'pl-trigger', skill.trigger))
    // Skills you added yourself can be removed; Luna's own can't.
    if (skill.origin && skill.origin !== 'builtin') {
      // Two clicks to remove, in the page (no confirm() popup).
      const remove = el('button', 'pl-link-btn', 'Remove')
      remove.type = 'button'
      remove.addEventListener('click', async () => {
        if (remove.dataset.armed !== '1') {
          remove.dataset.armed = '1'
          remove.textContent = `Remove ${skill.name}?`
          setTimeout(() => { remove.dataset.armed = ''; remove.textContent = 'Remove' }, 4000)
          return
        }
        remove.disabled = true
        const response = await fetch(`${api}/api/skills/${encodeURIComponent(skill.id)}`, { method: 'DELETE' }).catch(() => null)
        if (response?.ok) {
          skills = skills.filter(item => item.id !== skill.id)
          pageStatus.textContent = `${skill.name} removed.`
          draw()
        } else {
          pageStatus.textContent = `Couldn’t remove ${skill.name}.`
          remove.disabled = false
        }
      })
      meta.append(remove)
    }
    card.append(icon, text, meta)
    return card
  }

  function draw() {
    tabButtons.forEach(btn => {
      const active = btn.dataset.tab === tab
      btn.classList.toggle('is-active', active)
      btn.setAttribute('aria-selected', String(active))
    })
    layoutButtons.forEach(btn => btn.setAttribute('aria-pressed', String(btn.dataset.layout === layout)))
    body.dataset.layout = layout
    if (!loaded) { body.replaceChildren(el('p', 'settings-loading', 'Loading…')); return }
    const items = tab === 'plugins'
      ? plugins.filter(p => matches(p.name, p.description)).map(p => ({ item: p, cat: pluginCategory(p) }))
      : skills.filter(k => matches(k.name, k.description, k.trigger || '')).map(k => ({ item: k, cat: skillCategory(k) }))
    const all = tab === 'plugins' ? plugins.map(pluginCategory) : skills.map(skillCategory)
    const order = (a, b) => (a === OTHER) - (b === OTHER) || a.localeCompare(b)
    const categories = [...new Set(all)].sort(order)
    if (category && !categories.includes(category)) category = ''
    drawChips(categories)
    const card = tab === 'plugins' ? pluginCard : skillCard
    let parts = [...new Set(items.map(entry => entry.cat))].sort(order)
      .filter(cat => !category || cat === category)
      .map(cat => section(cat, items.filter(entry => entry.cat === cat).map(entry => card(entry.item))))
    parts = parts.filter(Boolean)
    body.replaceChildren(...(parts.length ? parts : [el('p', 'settings-loading', search.value ? 'Nothing matches.' : 'Nothing here yet.')]))
  }

  function drawChips(categories) {
    const make = (label, value) => {
      const chip = el('button', 'pl-chip', label)
      chip.type = 'button'
      chip.classList.toggle('is-active', category === value)
      chip.setAttribute('aria-pressed', String(category === value))
      chip.addEventListener('click', () => { category = value; draw() })
      return chip
    }
    chips.hidden = categories.length < 2
    chips.replaceChildren(make('All', ''), ...categories.map(cat => make(cat, cat)))
  }

  async function getJson(path) {
    const response = await fetch(`${api}${path}`)
    if (!response.ok) throw new Error(`${path} returned ${response.status}`)
    return response.json()
  }

  async function load() {
    draw()
    const [p, s, f] = await Promise.allSettled([getJson('/api/plugins'), getJson('/api/skills/installed'), getJson('/api/settings')])
    plugins = p.status === 'fulfilled' ? p.value : []
    skills = s.status === 'fulfilled' ? (s.value.skills || []).sort((a, b) => a.name.localeCompare(b.name)) : []
    fields = f.status === 'fulfilled' ? (f.value.fields || []) : []
    pageStatus.textContent = p.status === 'rejected' ? 'Couldn’t load plugins. Check that Luna’s server is running.' : ''
    loaded = true
    draw()
  }

  // A plugin card changed on the detail panel (connected, installed, …): keep the grid in step.
  window.addEventListener('luna:plugin', ({ detail }) => {
    if (!detail?.id) return
    plugins = plugins.map(p => (p.id === detail.id ? detail : p))
    draw()
    if (sheet.open && sheet.dataset.plugin === detail.id) paintSheetHead(detail)
  })

  // ── Detail panel ─────────────────────────────────────────────────────────
  const sheet = el('dialog', 'pl-sheet')
  sheet.setAttribute('aria-labelledby', 'pl-sheet-title')
  document.body.append(sheet)
  sheet.addEventListener('click', event => { if (event.target === sheet) sheet.close() })  // click outside
  const sheetHead = el('div', 'pl-sheet-head')

  function paintSheetHead(plugin) {
    const title = el('div', 'pl-sheet-title')
    const name = el('h2', '', plugin.name)
    name.id = 'pl-sheet-title'
    title.append(name, statusPill(plugin))
    const close = el('button', 'pl-icon-btn')
    close.type = 'button'
    close.setAttribute('aria-label', 'Close')
    close.innerHTML = svg(LINE.close, 18)
    close.addEventListener('click', () => sheet.close())
    sheetHead.replaceChildren(logo(plugin, 34), title, close)
  }

  function settingRow(field) {
    const row = el('div', 'settings-row')
    const text = el('div', 'settings-text')
    const label = el('label', '', field.label)
    label.htmlFor = `pl-setting-${field.key}`
    text.append(label)
    if (field.help) text.append(el('p', 'settings-help', field.help))
    if (field.type === 'secret') {
      label.append(el('span', `settings-badge${field.is_set ? ' is-set' : ''}`, field.is_set ? 'Set' : 'Not set'))
    }
    const input = el('input', 'settings-input')
    input.id = `pl-setting-${field.key}`
    input.dataset.key = field.key
    if (field.type === 'secret') {
      input.type = 'password'
      input.autocomplete = 'new-password'
      input.placeholder = field.is_set ? `${field.masked} · leave blank to keep` : 'Not set'
    } else {
      input.type = 'text'
      input.value = String(field.value ?? '')
      input.dataset.original = input.value
    }
    row.append(text, input)
    return row
  }

  async function saveSettings(form, statusLine, button) {
    const payload = {}
    form.querySelectorAll('.settings-input[data-key]').forEach(input => {
      const value = input.value.trim()
      if (input.type === 'password' ? value : value !== input.dataset.original) payload[input.dataset.key] = value
    })
    if (!Object.keys(payload).length) { statusLine.textContent = 'Nothing to save.'; return }
    button.disabled = true
    statusLine.textContent = 'Saving…'
    const put = token => fetch(`${api}/api/settings`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-Luna-Token': token }, body: JSON.stringify(payload),
    })
    try {
      let response = await put((await window.electronAPI?.getLocalToken?.()) || '')
      if (response.status === 403 && window.electronAPI?.requestLocalToken) {
        const token = await window.electronAPI.requestLocalToken()
        if (token) response = await put(token)
      }
      const data = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Save failed (${response.status})`)
      fields = (await getJson('/api/settings')).fields || fields
      statusLine.textContent = 'Saved.'
      const plugin = plugins.find(p => p.id === sheet.dataset.plugin)
      if (plugin) renderSheetSettings(plugin, form.parentElement)
    } catch (error) {
      statusLine.textContent = error.message
    } finally {
      button.disabled = false
    }
  }

  function renderSheetSettings(plugin, holder) {
    const own = fields.filter(field => PLUGIN_META[plugin.id]?.fields(field.key))
    if (!own.length) { holder.replaceChildren(); return }
    const form = el('form', 'pl-sheet-settings')
    form.autocomplete = 'off'
    form.append(el('h3', 'pl-sheet-subtitle', 'Settings'), ...own.map(settingRow))
    const actions = el('div', 'pl-sheet-actions')
    const statusLine = el('span', 'settings-status')
    statusLine.setAttribute('role', 'status')
    const save = el('button', 'settings-save', 'Save')
    save.type = 'submit'
    actions.append(statusLine, save)
    form.append(actions)
    form.addEventListener('submit', event => { event.preventDefault(); saveSettings(form, statusLine, save) })
    holder.replaceChildren(form)
  }

  function openPlugin(id) {
    const plugin = plugins.find(p => p.id === id)
    if (!plugin) return
    sheet.dataset.plugin = id
    paintSheetHead(plugin)
    const description = el('p', 'pl-sheet-desc', plugin.description)
    const account = el('div', 'settings-plugin-mount is-single')
    window.lunaMountPluginSettings?.(account, { only: [id] })
    const settingsHolder = el('div')
    renderSheetSettings(plugin, settingsHolder)
    sheet.replaceChildren(sheetHead, description, account, settingsHolder)
    sheet.showModal()
  }

  window.loadPluginsPage = load
})()
