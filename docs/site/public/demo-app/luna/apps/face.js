'use strict'

// The Clock look's shared parts (face.css): screens with tabs, round phone buttons and swiping, rows and dialogs.
window.lunaFace = (() => {
  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag)
    if (tag === 'button') node.type = 'button'
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue
      if (k === 'on') for (const [name, fn] of Object.entries(v)) node.addEventListener(name, fn)
      else if (k in node && typeof v !== 'string') node[k] = v
      else node.setAttribute(k === 'className' ? 'class' : k, v === true ? '' : v)
    }
    node.append(...children.flat(9).filter(c => c != null && c !== false))
    return node
  }
  const svg = (paths, size = 19) => {
    const box = document.createElement('template')
    box.innerHTML = `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`
    return box.content.firstChild
  }

  // screens: { id: { label, icon } }. Each one is a [data-screen] element inside .fx-content.
  function screens(app, defs, onShow) {
    const order = Object.keys(defs), tabs = app.querySelector('.fx-tabs'), nav = app.querySelector('.fx-nav'), content = app.querySelector('.fx-content')
    let current = null
    function show(id, { quiet = false } = {}) {
      const changed = current !== id
      current = id
      for (const p of content.querySelectorAll(':scope > [data-screen]')) p.hidden = p.dataset.screen !== id
      for (const b of [...tabs.children, ...nav.children]) b.setAttribute('aria-pressed', String(b.dataset.to === id))
      if (!changed) return
      content.scrollTop = 0
      app.scrollTop = 0
      if (!quiet) onShow?.(id)
      if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
        content.querySelector(`:scope > [data-screen="${id}"]`).animate([{ opacity: .5 }, { opacity: 1 }], { duration: 160, easing: 'ease-out' })
      }
    }
    for (const [id, { label, icon }] of Object.entries(defs)) {
      tabs.append(el('button', { 'data-to': id, on: { click: () => tap(id) } }, label))
      nav.append(el('button', { 'data-to': id, 'aria-label': label, title: label, on: { click: () => tap(id) } }, svg(icon)))
    }
    // Tapping the screen you're on goes back to its start.
    const tap = id => { if (current === id) onShow?.(id, true); else show(id) }
    let start = null
    content.addEventListener('pointerdown', e => {
      const fromEdge = e.clientX < 28                    // the edge opens Luna's side panel
      start = e.isPrimary && e.pointerType !== 'mouse' && !fromEdge && !e.target.closest('input, select, textarea, [data-no-swipe]') ? { id: e.pointerId, x: e.clientX, y: e.clientY } : null
    })
    content.addEventListener('pointercancel', () => { start = null })
    content.addEventListener('pointerup', e => {
      if (start?.id !== e.pointerId) return
      const dx = e.clientX - start.x, dy = e.clientY - start.y
      start = null
      if (Math.abs(dx) < 60 || Math.abs(dx) < Math.abs(dy) * 1.6) return
      const next = order[order.indexOf(current) - Math.sign(dx)]
      if (next) show(next)
    })
    return { show, get current() { return current } }
  }

  const two = n => String(n).padStart(2, '0')
  function readout(value, { unit = '', date = '', reel = null, bad = false } = {}) {
    return el('div', { className: 'fx-readout' },
      el('div', { className: `fx-digits${bad ? ' is-bad' : ''}` }, String(value), unit && el('small', {}, unit)),
      el('div', { className: 'fx-side' }, date && el('p', { className: 'fx-date' }, date),
        reel != null && el('p', { className: 'fx-reel', 'data-before': two(Math.max(0, reel - 1)), 'data-after': two(reel + 1) }, two(reel))))
  }
  const line = pct => { const i = el('i'); i.style.width = `${Math.max(0, Math.min(100, pct))}%`; return el('div', { className: 'fx-line' }, i) }

  function ring(pct) {
    const c = 2 * Math.PI * 10
    const s = svg(pct >= 100 ? '<circle cx="12" cy="12" r="10.8" fill="currentColor" stroke="none"/><path d="M7.6 12.4l3 3 5.8-6.2" stroke="var(--fx-check, #fff)" stroke-width="2"/>'
      : `<circle cx="12" cy="12" r="10" stroke-width="1.6" opacity=".32"/>${pct > 0 ? `<circle cx="12" cy="12" r="10" stroke-width="2.6" stroke-dasharray="${c * pct / 100} ${c}" transform="rotate(-90 12 12)"/>` : ''}`)
    s.style.setProperty('--fx-check', 'var(--fx-on-ink)')
    return s
  }
  // One row. check: {pct, label, toggle}; open: what tapping the text does.
  function row({ title, meta, metaBad, value, valueBad, check, open, href, on, done }) {
    const body = [el('span', { className: 'fx-row-text' }, meta && el('small', { className: metaBad ? 'is-bad' : null }, meta), el('strong', {}, title)),
      value != null && el(value.nodeType ? 'span' : 'span', { className: `fx-row-value${valueBad ? ' is-bad' : ''}` }, value)]
    return el('li', { className: `fx-row${on ? ' is-on' : ''}${done ? ' is-done' : ''}` },
      check && el('button', { className: 'fx-check', role: 'checkbox', 'aria-checked': check.pct >= 100 ? 'true' : check.pct > 0 ? 'mixed' : 'false', 'aria-label': `${title}: ${check.label || 'done'}`, on: { click: check.toggle } }, ring(check.pct)),
      href ? el('a', { className: 'fx-row-main', href, target: '_blank', rel: 'noopener' }, body)
        : open ? el('button', { className: 'fx-row-main', on: { click: open } }, body) : el('div', { className: 'fx-row-main' }, body))
  }

  // fields: [{name, label, type, value, options, ...attrs}] or [pair of them]. save(values) may throw a message to show.
  function dialog(app, { title, note, fields = [], saveText = 'Save', save, remove, removeText = 'Delete' }) {
    const input = f => {
      const { label, name, type = 'text', value, options, ...rest } = f
      const node = type === 'select' ? el('select', { name }, options.map(([v, t]) => new Option(t, v, false, v === (value ?? '')))) : el(type === 'textarea' ? 'textarea' : 'input', { name, ...(type !== 'textarea' && { type }), ...rest })
      if (type !== 'select' && type !== 'file') node.value = value ?? ''
      return el('label', {}, label, node)
    }
    const error = el('p', { className: 'fx-note is-bad', role: 'alert', hidden: true })
    const run = fn => async e => {
      e?.preventDefault()
      const form = new FormData(box.querySelector('form')), buttons = [...box.querySelectorAll('button')]
      buttons.forEach(b => { b.disabled = true })
      error.hidden = true
      try { if (await fn(Object.fromEntries(form)) !== false) box.close() }
      catch (err) { error.textContent = err.message; error.hidden = false }
      finally { buttons.forEach(b => { b.disabled = false }) }
    }
    const submit = el('button', { className: 'fx-pill is-main' }, saveText)
    submit.type = 'submit'
    const box = el('dialog', { className: 'fx-dialog', 'aria-label': title }, el('form', { on: { submit: run(save) } }, el('h2', {}, title), note && el('p', { className: 'fx-note' }, note),
      fields.map(f => Array.isArray(f) ? el('div', { className: 'fx-pair' }, f.map(input)) : input(f)), error,
      el('div', { className: 'fx-actions' }, remove && el('button', { className: 'fx-pill is-bad', on: { click: run(remove) } }, removeText), el('button', { className: 'fx-pill', on: { click: () => box.close() } }, 'Cancel'), submit)))
    box.querySelector('form').noValidate = true
    box.addEventListener('close', () => box.remove())
    box.addEventListener('click', e => { if (e.target === box) box.close() })
    app.append(box)
    box.showModal()
    return box
  }
  const ask = (app, title, note, yes, removeText = 'Delete') => dialog(app, { title, note, saveText: removeText, save: yes })
  return { el, svg, screens, readout, line, ring, row, dialog, ask, two }
})()
