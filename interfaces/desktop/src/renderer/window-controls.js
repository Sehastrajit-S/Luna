/**
 * Windows and Linux app: there is no title bar, so the top edge drags the window and the page
 * draws minimize / maximize / close. Browsers and macOS have their own.
 */
'use strict'

;(function () {
  if (!document.documentElement.classList.contains('is-web') && !/Mac/.test(navigator.platform)) {
    document.documentElement.classList.add('is-frameless')
    const drag = document.createElement('div')
    drag.className = 'window-drag'
    drag.setAttribute('aria-hidden', 'true')
    document.body.prepend(drag)

    const glyph = d => `<svg viewBox="0 0 10 10" width="10" height="10" aria-hidden="true" fill="none" stroke="currentColor"><path d="${d}"/></svg>`
    const MAXIMIZE = glyph('M.5.5h9v9h-9z'), RESTORE = glyph('M.5 2.5h7v7h-7zM2.5 2.5v-2h7v7h-2')
    const controls = document.createElement('div')
    controls.className = 'window-controls'
    const add = (name, label, html, run) => {
      const button = document.createElement('button')
      button.type = 'button'
      button.className = `window-${name}`
      button.title = label
      button.setAttribute('aria-label', label)
      button.innerHTML = html
      button.addEventListener('click', event => { event.stopPropagation(); run(); button.blur() })
      controls.append(button)
      return button
    }
    const app = window.electronAPI
    add('minimize', 'Minimize', glyph('M0 5.5h10'), () => app?.minimize?.())
    const max = add('maximize', 'Maximize', MAXIMIZE, () => app?.maximize?.())
    add('close', 'Close', glyph('M.5.5l9 9M9.5.5l-9 9'), () => window.close())     // same as the system's X
    const showMaximized = on => {
      max.innerHTML = on ? RESTORE : MAXIMIZE
      max.title = on ? 'Restore' : 'Maximize'
      max.setAttribute('aria-label', max.title)
    }
    app?.isMaximized?.().then(showMaximized).catch(() => {})
    app?.onMaximizeChange?.(showMaximized)
    document.body.append(controls)
  }
})()
