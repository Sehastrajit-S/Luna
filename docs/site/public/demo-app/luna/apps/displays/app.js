'use strict'

/**
 * Displays: connect a Luna display and choose what it shows. The iPhone app does the talking over Bluetooth
 * (interfaces/mobile, DisplaysPlugin), so the app is listed there. Any Luna plugin that offers a card
 * (`Plugin.card` on the server) can be added as a page.
 */
;(function () {
  const native = window.lunaDisplays
  if (!native) return

  const root = window.lunaApps.registerPage({
    id: 'displays',
    name: 'Displays',
    description: 'Connect a display and choose what it shows',
    collections: ['Work'],
    icon: '<svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3.5" y="5" width="17" height="12" rx="2.5"/><path d="M9 20h6"/></svg>',
    onOpen: () => load(),
  })

  const DEFAULT = { pages: ['tasks', 'home', 'work', 'luna', 'away'], home: ['focus', 'job', 'event', 'tasks'], accent: 0xC4B5FD, bright: 100, clock: 'dots', hours: 'auto', date: true, weather: true }
  const PAGES = { tasks: ['Tasks', 'Tick them off on the display'], home: ['Home', 'Clock and what matters now'], work: ['Work', 'Your setup and a focus timer'], luna: ['Luna', 'Her latest answer'], away: ['Away', 'Leaving and good night'] }
  const HOME = { focus: ['Focus timer', 'While it’s running'], job: ['Running job', 'From your plugins'], event: ['Next event', 'From your calendar'], tasks: ['Open tasks', 'How many are left'] }
  const COLORS = { Lilac: 0xC4B5FD, Blue: 0x93C5FD, Green: 0x68E389, Yellow: 0xFDE047, Orange: 0xFB923C, Pink: 0xF9A8D4, White: 0xF4F3EF }
  const ALERTS = { alertMeetings: 'Meetings', alertJobs: 'Finished and failed jobs', alertServer: 'Server problems', alertMorning: 'Morning summary', alertEvening: 'Evening summary' }
  const MAX_CARDS = 3

  let state = { enabled: false }, layout = structuredClone(DEFAULT), looking = 'home', saving = 0, message = ''
  let timer = null, drawn = ''

  function el(tag, props = {}, ...children) {
    const { class: className, on, ...rest } = props
    const node = document.createElement(tag)
    if (className) node.className = className
    for (const [name, handler] of Object.entries(on || {})) node.addEventListener(name, handler)
    for (const [name, value] of Object.entries(rest)) {
      if (value === false || value == null) continue
      node.setAttribute(name, value === true ? '' : value)
    }
    node.append(...children.filter(child => child != null && child !== false))
    return node
  }

  // ── Talking to the phone ──────────────────────────────────────────────────
  const visible = () => !root.classList.contains('is-hidden') && !document.hidden

  function take(next) {
    state = next
    if (next.layout && !saving) layout = { ...DEFAULT, ...next.layout }
    draw()
  }

  async function load() {
    clearTimeout(timer)
    try { take(await native('get')) } catch { message = 'The display part of the app didn’t answer. Close Luna and open it again.'; draw() }
    if (visible()) timer = setTimeout(load, 2000)
  }
  document.addEventListener('visibilitychange', () => { if (visible()) load() })

  async function call(method, options) {
    message = ''
    saving++
    let next = null
    try { next = await native(method, options) } catch (error) { message = error?.message || 'That didn’t work.' }
    saving--
    if (next && !saving) take(next); else draw(true)
  }

  function change(patch) {
    layout = { ...layout, ...patch }
    draw(true)
    call('set', { layout })
  }
  const act = (action, value = '') => call('act', { action, value })
  const option = (key, value) => { state.options[key] = value; call('set', { [key]: value }) }

  // ── Preview: the same drawing as the display's own (firmware/src/ui.cpp) ──
  const GLYPH = [[14, 17, 17, 17, 17, 17, 14], [4, 12, 4, 4, 4, 4, 14], [14, 17, 1, 6, 8, 16, 31], [14, 17, 1, 6, 1, 17, 14], [2, 6, 10, 18, 31, 2, 2], [31, 16, 30, 1, 1, 17, 14], [6, 8, 16, 30, 17, 17, 14], [31, 1, 2, 4, 8, 8, 8], [14, 17, 17, 14, 17, 17, 14], [14, 17, 17, 15, 1, 2, 12]]
  const canvas = el('canvas', { width: 640, height: 480, role: 'img' })
  const hex = n => '#' + n.toString(16).padStart(6, '0')
  const cardOf = id => (state.cards || []).find(card => 'card:' + card.id === id)
  const pageName = id => PAGES[id]?.[0] || cardOf(id)?.name || id.slice(5)

  function paint() {
    const g = canvas.getContext('2d'), accent = hex(layout.accent), ink = '#f4f3ef', muted = '#9a9995', dark = '#1a1a1a'
    g.setTransform(2, 0, 0, 2, 0, 0)
    g.fillStyle = '#000'; g.fillRect(0, 0, 320, 240)
    const text = (s, x, y, size, color, align = 'left', max) => {
      g.font = `500 ${size}px Montserrat, -apple-system, system-ui, sans-serif`; g.fillStyle = color; g.textAlign = align; g.textBaseline = 'middle'
      let shown = String(s)
      if (max) while (shown.length > 1 && g.measureText(shown).width > max) shown = shown.replace(/…$/, '').slice(0, -1) + '…'
      g.fillText(shown, x, y)
      return g.measureText(shown).width
    }
    const block = (x, y, w, h, color, r = 14) => { g.fillStyle = color; g.beginPath(); g.roundRect(x, y, w, h, r); g.fill() }
    const bar = (x, y, w, h, color, r) => { g.save(); g.beginPath(); g.roundRect(x, y - 45, 300, 48, r); g.clip(); g.fillStyle = color; g.fillRect(x, y, w, h); g.restore() }
    const digits = (s, top) => {
      if (layout.clock === 'plain') { text(s, 160, top + 38, 48, ink, 'center'); return }
      const lit = {}
      let x = s.length === 4 ? 3 : 0
      for (const c of s) {
        if (c === ':') { lit[`2,${x}`] = lit[`4,${x}`] = accent; x += 2; continue }
        GLYPH[c].forEach((row, r) => { for (let k = 0; k < 5; k++) if (row >> (4 - k) & 1) lit[`${r},${x + k}`] = ink })
        x += 6
      }
      for (let r = 0; r < 7; r++) for (let k = 0; k < 27; k++) block(12 + k * 11, top + r * 11, 9, 9, lit[`${r},${k}`] || '#161616', 3)
    }
    const now = new Date(), today = state.today || {}

    if (looking === 'home') {
      const h24 = layout.hours === '24' || (layout.hours === 'auto' && !/[ap]m/i.test(now.toLocaleTimeString()))
      const h = now.getHours()
      if (layout.date) text(now.toLocaleDateString('en', { weekday: 'short', month: 'short', day: 'numeric' }), 12, 23, 16, muted)
      if (layout.weather) text(today.temp || '', 308, 23, 16, accent, 'right')
      digits(`${h24 ? h : h % 12 || 12}:${String(now.getMinutes()).padStart(2, '0')}`, 50)
      if (!h24) text(h < 12 ? 'AM' : 'PM', 308, 138, 12, muted, 'right')
      const count = state.tasks?.length || 0
      const has = { focus: state.focus, job: state.job, event: today.next, tasks: count }
      const first = layout.home.find(key => has[key])
      const [title, sub, percent] = {
        focus: () => [state.focus.kind === 'work' ? 'Focus' : 'Break', `${Math.ceil(state.focus.left / 60)} min left`, 100 - state.focus.left * 100 / state.focus.of],
        job: () => [state.job, state.jobPercent >= 0 ? `${state.jobPercent}% done` : 'Running', state.jobPercent],
        event: () => [today.next, 'Next on your calendar', -1],
        tasks: () => [`${count}${count === 5 ? '+' : ''} open task${count === 1 ? '' : 's'}`, 'Tap to see them', -1],
      }[first]?.() || ['You’re all clear', 'Nothing needs you right now', -1]
      block(10, 152, 300, 60, dark)
      block(28, 174, 16, 16, accent, 8)
      text(title, 62, 171, 16, ink, 'left', 236); text(sub, 62, 193, 12, muted, 'left', 236)
      if (percent >= 0) bar(10, 209, 300 * percent / 100, 3, accent, 12)
    } else if (looking === 'work') {
      block(10, 14, 300, 126, accent); text('▶', 160, 46, 26, '#000', 'center'); text('Start work', 160, 82, 20, '#000', 'center')
      text(`Opens your setup, ${state.options?.focusMinutes || 25} min focus`, 160, 110, 14, '#000', 'center')
      block(10, 150, 300, 56, dark); text('Timer only', 160, 179, 16, ink, 'center')
    } else if (looking === 'luna') {
      g.fillStyle = accent; g.beginPath(); g.arc(160, 86, 32, 0, 7); g.fill()
      g.fillStyle = '#000'; g.beginPath(); g.arc(172, 78, 28, 0, 7); g.fill()
      text('Ask Luna', 160, 150, 20, ink, 'center'); text('From your iPhone or PC', 160, 176, 14, muted, 'center')
    } else if (looking === 'away') {
      block(10, 14, 147, 134, dark); block(163, 14, 147, 134, dark)
      g.fillStyle = accent; g.beginPath(); g.moveTo(103, 42); g.lineTo(62, 62); g.lineTo(82, 66); g.lineTo(86, 86); g.fill()
      g.beginPath(); g.arc(236, 64, 20, 0, 7); g.fill(); g.fillStyle = dark; g.beginPath(); g.arc(244, 59, 18, 0, 7); g.fill()
      text('I’m leaving', 83, 122, 16, ink, 'center'); text('Good night', 236, 122, 16, ink, 'center')
      text('Shows the away clock on your PC', 160, 176, 12, muted, 'center')
    } else {
      const card = cardOf(looking)
      const rows = looking === 'tasks' ? (state.tasks || []).map(s => ({ s, ring: true, p: -1 })) : card?.rows || []
      text(looking === 'tasks' ? 'Tasks' : card?.title || pageName(looking), 12, 24, 20, ink, 'left', 280)
      rows.slice(0, 4).forEach((row, i) => {
        const y = 46 + i * 54
        block(10, y, 300, 48, dark, 12)
        const w = row.v ? text(row.v, 296, y + 24, 14, accent, 'right') : 0
        if (row.ring) { g.strokeStyle = accent; g.lineWidth = 2; g.beginPath(); g.arc(34, y + 24, 9, 0, 7); g.stroke() }
        text(row.s, row.ring ? 58 : 24, y + 24, 16, ink, 'left', (row.ring ? 238 : 272) - (w ? w + 10 : 0))
        if (row.p >= 0) bar(10, y + 45, 300 * row.p / 100, 3, accent, 12)
      })
      if (!rows.length) text(looking === 'tasks' ? 'All done' : 'Nothing here right now', 160, 130, 16, muted, 'center')
    }
    g.fillStyle = '#000'; g.fillRect(0, 222, 320, 18)
    const wide = layout.pages.length * 12 + 4
    let x = 160 - wide / 2
    for (const id of layout.pages) { const on = id === looking; block(x, 228, on ? 16 : 6, 6, on ? accent : '#4a4a4a', 3); x += on ? 22 : 12 }
    canvas.style.filter = `brightness(${.45 + layout.bright * .0055})`
    canvas.setAttribute('aria-label', `Preview of the ${pageName(looking)} page`)
  }

  function turn(by) {
    const at = layout.pages.indexOf(looking) + by
    if (at >= 0 && at < layout.pages.length) { looking = layout.pages[at]; draw(true) }
  }
  let from = null
  canvas.addEventListener('pointerdown', event => { from = event.clientX })
  canvas.addEventListener('pointerup', event => {
    const by = event.clientX - from, box = canvas.getBoundingClientRect()
    turn(Math.abs(by) > 24 ? (by < 0 ? 1 : -1) : event.clientX > box.left + box.width / 2 ? 1 : -1)
  })

  // ── Page ──────────────────────────────────────────────────────────────────
  const page = el('div', { class: 'dp-page' })
  const header = el('div', { class: 'dashboard-header' }, el('p', { class: 'eyebrow' }, 'APPS'), el('h1', {}, 'Displays'), el('p', { class: 'sub' }, 'Choose what your Luna display shows.'))
  const controls = el('div', { class: 'dp-controls' })
  const side = el('div', { class: 'dp-side' })
  page.append(header, el('div', { class: 'dp-columns' }, side, controls))
  root.append(page)

  const panel = (title, note, ...children) => el('section', { class: 'dp-panel' }, el('h2', {}, title), note && el('p', { class: 'dp-note' }, note), ...children)
  const button = (text, action, kind = '') => el('button', { type: 'button', class: `dp-btn ${kind}`, on: { click: action } }, text)
  const toggle = (label, on, action, disabled) => {
    const input = el('input', { type: 'checkbox', role: 'switch', class: 'settings-input', 'aria-label': label, disabled, on: { change: () => action(input.checked) } })
    input.checked = on
    return el('label', { class: 'settings-switch' }, input, el('span', { class: 'settings-switch-track', 'aria-hidden': 'true' }))
  }
  const row = (title, note, ...end) => el('div', { class: 'dp-row' }, el('div', { class: 'dp-row-text' }, el('span', {}, title), note && el('small', {}, note)), ...end)

  /** Rows that can be switched on and off, with arrows to reorder the ones that are on. */
  function sortable(on, off, describe, save, { locked = '', full = false, pick } = {}) {
    const arrow = (sign, label, i, by) => el('button', { type: 'button', class: 'dp-arrow', 'aria-label': label, disabled: i + by < 0 || i + by >= on.length,
      on: { click: () => { const next = [...on]; [next[i], next[i + by]] = [next[i + by], next[i]]; save(next) } } }, sign)
    return el('div', { class: 'dp-list' },
      ...on.map((id, i) => {
        const [name, note] = describe(id)
        const line = row(name, note, arrow('↑', `Move ${name} up`, i, -1), arrow('↓', `Move ${name} down`, i, 1), toggle(name, true, () => save(on.filter(x => x !== id)), id === locked))
        if (pick) { line.querySelector('.dp-row-text').addEventListener('click', () => pick(id)); line.classList.toggle('is-looking', id === looking) }
        return line
      }),
      ...off.map(id => { const [name, note] = describe(id); const line = row(name, note, toggle(name, false, () => save([...on, id]), full && id.startsWith('card:'))); line.classList.add('is-off'); return line }))
  }

  const choice = (label, options, value, save) => {
    const select = el('select', { class: 'settings-input', 'aria-label': label, on: { change: () => save(select.value) } }, ...Object.entries(options).map(([id, name]) => new Option(name, id)))
    select.value = value
    return select
  }
  const clock = minutes => `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`

  function quick() {
    const f = state.focus, a = state.away, note = state.note || a?.say
    return el('div', { class: 'dp-quick' },
      ...(f ? [button('+5 min', () => act('work', 'more')), button(f.kind === 'work' ? 'Stop focus' : 'Stop break', () => act('work', 'stop'))]
        : [button('Start work', () => act('work', 'start'), 'is-main'), button('Timer only', () => act('work', 'timer'))]),
      ...(a?.mode ? [button(a.mode === 'sleep' ? 'Good morning' : 'I’m back', () => act('away', 'back'), 'is-main')]
        : [button('I’m leaving', () => act('away', 'out')), button('Good night', () => act('away', 'sleep'))]),
      note && el('p', { class: 'dp-note' }, note),
      a && !a.pc && el('p', { class: 'dp-note' }, 'Your PC isn’t connected to Luna, so its away clock won’t show.'))
  }

  function draw(force = false) {
    if (state.enabled && !layout.pages.includes(looking)) looking = 'home'
    paint()
    // Redrawing would close an open menu or lose a drag, so only do it when something changed.
    const { today, lastSent, ...rest } = state
    const now = JSON.stringify([rest, layout, looking, message])
    if (!force && (now === drawn || controls.contains(document.activeElement) && /SELECT|INPUT/.test(document.activeElement.tagName) && document.activeElement.type !== 'checkbox')) return
    drawn = now
    const warn = message || state.error

    if (!state.enabled) {
      controls.replaceChildren()
      side.replaceChildren(el('div', { class: 'dp-screen' }, canvas), el('section', { class: 'dp-panel' }, el('h2', {}, 'Connect a display'),
        el('p', { class: 'dp-note' }, 'Plug the display in and keep it near this iPhone. iOS asks to use Bluetooth, then for the code shown on the display.'),
        button('Connect', () => call('start'), 'is-main'), warn && el('p', { class: 'dp-warn', role: 'alert' }, warn)),
        el('section', { class: 'dp-panel' }, el('h2', {}, 'Make your own'), ...code()))
      return
    }

    const alert = state.alert
    side.replaceChildren(...[
      el('div', { class: 'dp-screen' }, canvas),
      el('p', { class: 'dp-status' }, el('i', { class: state.connected ? 'is-on' : '' }), state.connected ? 'Connected' : state.link),
      warn && el('p', { class: 'dp-warn', role: 'alert' }, warn),
      alert && el('section', { class: 'dp-panel' }, el('h2', {}, alert.title), el('p', { class: 'dp-alert' }, alert.text),
        el('div', { class: 'dp-quick' }, button(alert.no, () => act('alert', 'no')), alert.yes && button(alert.yes, () => act('alert', 'yes'), 'is-main'))),
      quick(),
    ].filter(Boolean))

    const cards = state.cards || []
    const all = [...Object.keys(PAGES), ...cards.map(card => 'card:' + card.id)]
    const describe = id => {
      if (PAGES[id]) return PAGES[id]
      const card = cardOf(id)
      return [pageName(id), !card ? 'This plugin isn’t available' : card.error || (card.connected ? card.title || 'From your plugins' : 'Connect it in Plugins first')]
    }
    const options = state.options
    controls.replaceChildren(
      panel('Pages', 'In the order you swipe through them. Tap a name to preview it.',
        sortable(layout.pages, all.filter(id => !layout.pages.includes(id)), describe, pages => change({ pages }),
          { locked: 'home', full: layout.pages.filter(id => id.startsWith('card:')).length >= MAX_CARDS, pick: id => { looking = id; draw(true) } }),
        button('Add from Plugins', () => window.lunaOpenPlugins?.(), 'is-link')),
      panel('Home shows first', 'The first of these with something to say appears under the clock.',
        sortable(layout.home, Object.keys(HOME).filter(id => !layout.home.includes(id)), id => HOME[id], home => { looking = 'home'; change({ home }) })),
      panel('Look', '',
        el('div', { class: 'dp-colors', role: 'group', 'aria-label': 'Color' }, ...Object.entries(COLORS).map(([name, value]) =>
          el('button', { type: 'button', style: `--c:${hex(value)}`, 'aria-label': name, 'aria-pressed': String(value === layout.accent), on: { click: () => change({ accent: value }) } }))),
        row('Brightness', '', (() => {
          const slider = el('input', { type: 'range', min: 10, max: 100, step: 5, 'aria-label': 'Brightness', on: { input: () => { layout.bright = +slider.value; paint() }, change: () => { slider.blur(); change({ bright: +slider.value }) } } })
          slider.value = layout.bright
          return slider
        })()),
        row('Clock', '', choice('Clock', { dots: 'Dots', plain: 'Plain' }, layout.clock, value => { looking = 'home'; change({ clock: value }) })),
        row('Hours', '', choice('Hours', { auto: 'Same as iPhone', 12: '12-hour', 24: '24-hour' }, layout.hours, hours => { looking = 'home'; change({ hours }) })),
        row('Date', '', toggle('Date', layout.date, date => change({ date }))),
        row('Temperature', '', toggle('Temperature', layout.weather, weather => change({ weather })))),
      panel('Alerts', 'They wait while you’re away or asleep. During focus and calls, only meetings come through.',
        ...Object.entries(ALERTS).map(([key, name]) => row(name, '',
          key === 'alertMeetings' && options[key] && state.calendar !== 'allowed' ? button('Allow calendar', () => act('calendar'), 'is-link') : null,
          /Morning|Evening/.test(key) && options[key] ? (() => {
            const at = key === 'alertMorning' ? 'morningAt' : 'eveningAt'
            const time = el('input', { type: 'time', class: 'settings-input', 'aria-label': `${name} time`, on: { change: () => { const [h, m] = time.value.split(':').map(Number); if (Number.isFinite(h)) { time.blur(); option(at, h * 60 + m) } } } })
            time.value = clock(options[at])
            return time
          })() : null,
          toggle(name, options[key], value => option(key, value)))),
        row('Focus length', '', choice('Focus length', Object.fromEntries([15, 20, 25, 30, 45, 50, 60, 90].concat(options.focusMinutes).sort((a, b) => a - b).map(m => [m, `${m} min`])), options.focusMinutes, value => option('focusMinutes', +value)))),
      panel('Set up another display', '', ...code()),
      el('div', { class: 'dp-end' }, button('Reset layout', () => { looking = 'home'; change(structuredClone(DEFAULT)) }), forget()))
  }

  // The display's code is part of Luna: anyone with the board can put it on theirs from a computer.
  const CODE = 'https://github.com/Sehastrajit-S/Luna/tree/main/interfaces/luna-display'
  function code() {
    const copy = button('Copy link', async () => {
      try { await navigator.clipboard.writeText(CODE); copy.textContent = 'Copied' } catch { copy.textContent = 'Couldn’t copy' }
      setTimeout(() => { copy.textContent = 'Copy link' }, 2000)
    })
    return [el('p', { class: 'dp-note' }, 'It runs on a 2.8 inch ESP32 touch screen, sold as the “Cheap Yellow Display” (ESP32-2432S028). On a computer, open the link, follow the steps to put Luna’s code on the board, then connect it here.'),
      el('div', { class: 'dp-quick' }, button('Get the code', () => window.electronAPI.openUrl(CODE)), copy)]
  }

  let armed = false
  function forget() {
    return button(armed ? 'Tap again to forget it' : 'Forget this display', () => {
      if (armed) { armed = false; act('forget'); return }
      armed = true
      draw(true)
      setTimeout(() => { if (armed) { armed = false; draw(true) } }, 4000)
    }, 'is-danger')
  }
})()
