'use strict'

;(function () {
  const apps = new Map()
  const defaultIcon = '<svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="4"/></svg>'

  // App icons in the sehas-server apps-page style: the outline icon traced onto a dot grid
  // (bright dots on the shape, dim dots on its edges, faint dots elsewhere, one focal dot).
  // Done once per app, synchronously; any failure keeps the original icon.
  const DOT_N = 18, DOT_SPAN = 13, DOT_SS = 6
  const dotCache = new Map()
  function svgPaths(markup) {
    const doc = new DOMParser().parseFromString(markup, 'image/svg+xml')
    const root = doc.documentElement
    if (!root || root.nodeName !== 'svg') return null
    const inherit = (el, name, dflt) => { for (let n = el; n && n.getAttribute; n = n.parentNode) { const v = n.getAttribute(name); if (v != null) return v } return dflt }
    const num = (el, a) => parseFloat(el.getAttribute(a) || 0)
    const out = []
    for (const el of root.querySelectorAll('path, circle, ellipse, rect, line, polyline, polygon')) {
      const p = new Path2D()
      const t = el.nodeName
      if (t === 'path') p.addPath(new Path2D(el.getAttribute('d') || ''))
      else if (t === 'circle') p.arc(num(el, 'cx'), num(el, 'cy'), num(el, 'r'), 0, Math.PI * 2)
      else if (t === 'ellipse') p.ellipse(num(el, 'cx'), num(el, 'cy'), num(el, 'rx'), num(el, 'ry'), 0, 0, Math.PI * 2)
      else if (t === 'rect') { const r = num(el, 'rx') || num(el, 'ry'); p.roundRect ? p.roundRect(num(el, 'x'), num(el, 'y'), num(el, 'width'), num(el, 'height'), r) : p.rect(num(el, 'x'), num(el, 'y'), num(el, 'width'), num(el, 'height')) }
      else if (t === 'line') { p.moveTo(num(el, 'x1'), num(el, 'y1')); p.lineTo(num(el, 'x2'), num(el, 'y2')) }
      else {
        const pts = (el.getAttribute('points') || '').trim().split(/[\s,]+/).map(Number)
        for (let i = 0; i + 1 < pts.length; i += 2) i ? p.lineTo(pts[i], pts[i + 1]) : p.moveTo(pts[i], pts[i + 1])
        if (t === 'polygon') p.closePath()
      }
      out.push({ p, fill: inherit(el, 'fill', '#000'), stroke: inherit(el, 'stroke', 'none'),
        width: parseFloat(inherit(el, 'stroke-width', '1')) || 1, rule: inherit(el, 'fill-rule', 'nonzero'),
        cap: inherit(el, 'stroke-linecap', 'butt'), join: inherit(el, 'stroke-linejoin', 'miter') })
    }
    const vb = (root.getAttribute('viewBox') || '0 0 24 24').split(/[\s,]+/).map(Number)
    return out.length ? { out, vb } : null
  }
  function dotIcon(markup) {
    if (typeof markup !== 'string' || !markup.startsWith('<svg')) return markup
    if (dotCache.has(markup)) return dotCache.get(markup)
    let result = markup
    try {
      const parsed = svgPaths(markup)
      const W = DOT_N * DOT_SS
      const ctx = parsed && Object.assign(document.createElement('canvas'), { width: W, height: W }).getContext('2d', { willReadFrequently: true })
      if (ctx) {
        const [vx, vy, vw, vh] = parsed.vb, size = DOT_SPAN * DOT_SS, k = size / Math.max(vw, vh)
        ctx.translate((W - size) / 2, (W - size) / 2 + DOT_SS * 0.5)
        ctx.scale(k, k)
        ctx.translate(-vx, -vy)
        ctx.fillStyle = ctx.strokeStyle = '#000'
        for (const e of parsed.out) {
          if (e.fill !== 'none') ctx.fill(e.p, e.rule === 'evenodd' ? 'evenodd' : 'nonzero')
          if (e.stroke !== 'none') { ctx.lineWidth = Math.max(e.width, 2); ctx.lineCap = e.cap; ctx.lineJoin = e.join; ctx.stroke(e.p) }
        }
        const px = ctx.getImageData(0, 0, W, W).data
        const g = 10, r = 3.7, focal = new Set([`2,${DOT_N - 4}`, `2,${DOT_N - 3}`, `3,${DOT_N - 4}`, `3,${DOT_N - 3}`])
        let dots = ''
        for (let y = 0; y < DOT_N; y++) for (let x = 0; x < DOT_N; x++) {
          if (focal.has(`${y},${x}`)) continue
          let a = 0
          for (let j = 0; j < DOT_SS; j++) for (let i = 0; i < DOT_SS; i++) a += px[((y * DOT_SS + j) * W + x * DOT_SS + i) * 4 + 3]
          a /= DOT_SS * DOT_SS * 255
          const o = a >= 0.5 ? 1 : a >= 0.18 ? 0.55 : 0.13
          dots += `<circle cx="${x * g + g / 2}" cy="${y * g + g / 2}" r="${r}" fill="currentColor" fill-opacity="${o}"/>`
        }
        const f = (DOT_N - 3) * g
        dots += `<circle cx="${f}" cy="${3 * g}" r="${g / 2 + r + 0.8}" fill="#f4f3ef"/>`
        result = `<svg class="dot-icon" viewBox="0 0 ${DOT_N * g} ${DOT_N * g}" width="100%" height="100%" aria-hidden="true">${dots}</svg>`
      }
    } catch (_) {
      result = markup
    }
    dotCache.set(markup, result)
    return result
  }

  function register(app) {
    if (typeof app.id !== 'string' || !/^[a-z][a-z0-9-]*$/.test(app.id) || apps.has(app.id)) {
      throw new Error('Invalid or duplicate built-in app ID: ' + app.id)
    }
    const entry = { collections: [], icon: defaultIcon, ...app }
    entry.icon = dotIcon(entry.icon)
    apps.set(app.id, entry)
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
