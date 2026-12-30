'use strict'

;(function () {
  const api = window.electronAPI?.apiBase || location.origin
  const panels = []
  let refreshSequence = 0

  function element(tag, text, className) {
    const node = document.createElement(tag)
    if (text) node.textContent = text
    if (className) node.className = className
    return node
  }

  function button(text, action) {
    const control = element('button', text)
    control.type = 'button'
    control.addEventListener('click', action)
    return control
  }

  async function request(path = '', options) {
    const response = await fetch(`${api}/api/apps${path}`, options)
    if (!response.ok) {
      const result = await response.json().catch(() => ({}))
      throw new Error(typeof result.detail === 'string' ? result.detail : 'Could not reach the Luna app registry.')
    }
    return response
  }

  // Saved apps and unsaved previews use exactly the same sandbox.
  function previewFrame({ name, html }) {
    const frame = element('iframe')
    frame.title = name
    frame.setAttribute('sandbox', 'allow-scripts')
    frame.referrerPolicy = 'no-referrer'
    const policy = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"
    frame.srcdoc = `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${policy}">${html}`
    return frame
  }

  const dialog = element('dialog', '', 'custom-app-dialog')
  const heading = element('h2')
  heading.id = 'custom-app-title'
  dialog.setAttribute('aria-labelledby', heading.id)
  const status = element('p')
  status.setAttribute('role', 'status')
  const surface = element('div', '', 'custom-app-surface')
  const bar = element('header')
  bar.append(heading, button('Close', () => dialog.close()))
  dialog.append(bar, status, surface)
  document.body.append(dialog)
  let runSequence = 0
  dialog.addEventListener('close', () => {
    ++runSequence
    surface.replaceChildren()
  })

  async function openApp(app) {
    const run = ++runSequence
    heading.textContent = app.name
    status.textContent = 'Opening app…'
    dialog.showModal()
    try {
      const { html } = await (await request(`/${app.id}/content`)).json()
      if (run !== runSequence || !dialog.open) return
      surface.replaceChildren(previewFrame({ name: app.name, html }))
      status.textContent = ''
    } catch (error) {
      if (run === runSequence) status.textContent = error.message
    }
  }

  async function refresh() {
    const sequence = ++refreshSequence
    try {
      const apps = await (await request()).json()
      if (sequence !== refreshSequence) return
      const signature = JSON.stringify(apps)
      for (const panel of panels) {
        const { list, status, empty, compact, onChange } = panel
        status.textContent = ''
        empty.hidden = !compact || apps.length > 0
        if (panel.signature === signature) continue
        panel.signature = signature
        list.querySelectorAll('.custom-app-card').forEach(card => card.remove())
        for (const app of apps) {
          const card = element('div', '', 'custom-app-card')
          card.dataset.customApp = app.id
          const launch = button('', () => openApp(app))
          launch.className = 'app-tile'
          const mark = element('span', Array.from(app.name.trim())[0]?.toUpperCase() || 'A', 'app-tile-icon custom-app-icon')
          mark.setAttribute('aria-hidden', 'true')
          mark.dataset.color = String(Array.from(app.id).reduce((sum, char) => sum + char.codePointAt(0), 0) % 4)
          launch.append(mark, element('span', app.name, 'app-tile-name'), element('span', app.description, 'app-tile-desc'))
          if (compact) launch.setAttribute('aria-label', app.name)
          const remove = button('Remove', () => {
            remove.hidden = true
            confirmation.hidden = false
            cancel.focus()
          })
          const confirmation = element('div', '', 'custom-app-actions')
          confirmation.hidden = true
          const cancel = button('Cancel', () => {
            confirmation.hidden = true
            remove.hidden = false
            remove.focus()
          })
          const confirm = button('Remove from server', async () => {
            confirm.disabled = true
            try {
              await request(`/${app.id}`, { method: 'DELETE' })
              await refresh()
            } catch (error) {
              status.textContent = error.message
            } finally {
              confirm.disabled = false
            }
          })
          remove.setAttribute('aria-label', `Remove ${app.name}`)
          confirmation.append(cancel, confirm)
          card.append(launch, remove, confirmation)
          list.append(card)
        }
        onChange?.()
      }
    } catch (error) {
      if (sequence === refreshSequence) {
        for (const { status } of panels) status.textContent = error.message
      }
    }
  }

  function mount(panel, { compact = false, onChange, catalog, addHost } = {}) {
    if (!panel) return
    const list = catalog || element('div', '', 'app-grid')
    const empty = element('p', 'Create or import an app to add it here.', 'apps-empty')
    empty.hidden = true
    const status = element('p')
    status.setAttribute('role', 'status')
    const picker = element('input')
    picker.type = 'file'
    picker.accept = '.zip,application/zip'
    picker.hidden = true
    const importButton = button('Import app ZIP', () => picker.click())
    picker.addEventListener('change', async () => {
      const file = picker.files[0]
      if (!file) return
      importButton.disabled = true
      status.textContent = 'Importing…'
      try {
        const app = await (await request('/import', {
          method: 'POST', headers: { 'Content-Type': 'application/zip' }, body: file,
        })).json()
        await refresh()
        status.textContent = `${app.name} is available on this Luna server.`
      } catch (error) {
        status.textContent = error.message
      } finally {
        picker.value = ''
        importButton.disabled = false
      }
    })
    const download = button('Download app template', async () => {
      try {
        const response = await request('/template/starter')
        const url = URL.createObjectURL(await response.blob())
        const link = element('a')
        link.href = url
        link.download = 'luna-app-template.zip'
        link.click()
        setTimeout(() => URL.revokeObjectURL(url), 1000)
      } catch (error) { status.textContent = error.message }
    })
    const actions = element('div', '', 'custom-app-actions')
    actions.append(button('Create App', openBuilder), importButton, download)
    const add = element('details', '', 'apps-add')
    add.append(element('summary', '+ Add app'), actions)
    for (const control of actions.querySelectorAll('button')) {
      control.addEventListener('click', () => { add.open = false })
    }
    if (compact) panel.append(element('h2', 'My apps'))
    // The voice screen's right page (compact) only lists apps; adding happens in the sidebar Apps page.
    if (!compact) (addHost || panel).append(add)
    panel.append(picker, status, empty)
    if (!catalog) panel.append(list)
    panels.push({ list, status, empty, compact, onChange })
  }

  const openBuilder = window.lunaMountAppBuilder({ request, previewFrame, refresh })
  window.lunaMountApps = mount
  window.lunaRefreshApps = refresh
  window.addEventListener('focus', () => {
    if (panels.some(({ list }) => list.getClientRects().length)) refresh()
  })
})()
