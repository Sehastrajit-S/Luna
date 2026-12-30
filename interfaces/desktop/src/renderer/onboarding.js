/** First launch: choose a local model or configure a cloud provider. */
'use strict'

;(function () {
  const API = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
  let dialog = null
  let opening = false
  let downloading = false

  function element(tag, className, content) {
    const node = document.createElement(tag)
    if (className) node.className = className
    if (content) node.textContent = content
    return node
  }

  function button(label, action, style = '') {
    const node = element('button', ['setup-button', style].filter(Boolean).join(' '), label)
    node.type = 'button'
    node.addEventListener('click', action)
    return node
  }

  function option({ icon, title, description, local, chip }) {
    const section = element('section', local ? 'model-setup-option model-setup-option--local' : 'model-setup-option')
    const head = element('div', 'model-setup-option-head')
    const mark = element('span', 'model-setup-icon')
    mark.setAttribute('aria-hidden', 'true')
    const graphic = window.lunaIcon?.node?.(icon, 18)
    if (graphic) mark.append(graphic)
    head.append(mark, element('h2', '', title))
    if (chip) head.append(chip)
    const actions = element('div', 'model-setup-option-actions')
    section.append(head, element('p', '', description), actions)
    return { section, actions }
  }

  async function readProgress(response, onProgress) {
    if (!response.ok) {
      const data = await response.json().catch(() => ({}))
      throw new Error(data.detail || 'The download could not start. Please try again.')
    }
    if (!response.body) throw new Error('The download stopped. Please try again.')
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let pending = ''
    try {
      while (true) {
        const chunk = await reader.read()
        pending += decoder.decode(chunk.value, { stream: !chunk.done })
        const lines = pending.split('\n')
        pending = chunk.done ? '' : lines.pop()
        for (const line of lines) {
          if (!line.trim()) continue
          const item = JSON.parse(line)
          if (item.error) throw new Error(item.error)
          if (item.done) return
          onProgress(item)
        }
        if (chunk.done) break
      }
      throw new Error('The download stopped. Please try again.')
    } finally {
      await reader.cancel().catch(() => {})
      reader.releaseLock()
    }
  }

  async function open(force = false) {
    if (dialog || opening || downloading) return
    opening = true
    let state
    try {
      const response = await fetch(`${API}/api/settings/setup`)
      if (!response.ok) throw new Error('Setup status is unavailable')
      state = await response.json()
    } catch {
      if (!force) window.dispatchEvent(new CustomEvent('luna:setup-checked', { detail: { ready: false } }))
      return
    } finally {
      opening = false
    }
    if (!force) window.dispatchEvent(new CustomEvent('luna:setup-checked', { detail: state }))
    if (state.ready && !force) return
    window.lunaLeaveVoice?.()

    dialog = element('dialog', 'model-setup')
    dialog.setAttribute('aria-labelledby', 'model-setup-title')
    const header = element('header', 'setup-heading')
    const logo = element('span', 'setup-logo luna-mark')
    logo.setAttribute('aria-hidden', 'true')
    const intro = element('div')
    const title = element('h1', '', 'Welcome to Luna')
    title.id = 'model-setup-title'
    title.tabIndex = -1
    intro.append(title, element('p', '', 'Choose a model to start chatting.'))
    header.append(logo, intro)
    const options = element('div', 'model-setup-options')

    const managed = state.managed_local_models
    const chip = element('span', 'model-setup-chip', managed ? 'Built into Luna' : state.ollama_available ? 'Ollama connected' : 'Ollama unavailable')
    chip.dataset.available = String(Boolean(managed || state.ollama_available))
    const local = option({
      icon: 'devices',
      title: 'Local model',
      description: managed
        ? 'Luna sets up the model engine, chat and memory on this computer.'
        : state.ollama_available
          ? 'Runs on this computer. Downloads a chat model and a memory model together.'
          : 'Install or open Ollama, then check the connection again.',
      local: true,
      chip,
    })
    const cloud = option({
      icon: 'globe',
      title: 'Cloud provider',
      description: 'Connect a hosted model with an API key from your provider.',
    })
    options.append(local.section, cloud.section)

    const status = element('div', 'model-setup-status-box')
    status.hidden = true
    const detail = element('p', 'model-setup-status')
    detail.setAttribute('role', 'status')
    const progress = element('progress', 'model-setup-progress')
    progress.setAttribute('aria-label', 'Current model download progress')
    progress.max = 100
    status.append(detail, progress)
    const footer = element('footer', 'model-setup-footer')

    const close = () => {
      dialog?.close()
      dialog?.remove()
      dialog = null
    }

    if (managed || state.ollama_available) {
      const label = managed ? 'Set up local chat' : 'Download local model (about 2 GB)'
      local.actions.append(button(label, async () => {
        downloading = true
        const buttons = [...dialog.querySelectorAll('button')]
        buttons.forEach(control => { control.disabled = true })
        status.hidden = false
        status.dataset.error = 'false'
        progress.hidden = false
        progress.removeAttribute('value')
        detail.textContent = 'Preparing your chat and memory models…'
        try {
          const token = await window.electronAPI?.getLocalToken?.()
          const response = await fetch(`${API}/api/settings/setup/local-model`, {
            method: 'POST', headers: { 'X-Luna-Token': token || '' },
          })
          await readProgress(response, item => {
            const percent = item.total > 0
              ? Math.max(0, Math.min(100, Math.round((item.completed || 0) / item.total * 100)))
              : null
            if (percent === null) progress.removeAttribute('value')
            else progress.value = percent
            detail.textContent = `${item.model}: ${item.status}${percent === null ? '' : ` (${percent}%)`}`
          })
          close()
          window.loadSettingsView?.()
          if (!force) window.lunaNewChat?.()
        } catch (error) {
          progress.hidden = true
          status.dataset.error = 'true'
          detail.textContent = error.message
        } finally {
          downloading = false
          buttons.forEach(control => { control.disabled = false })
        }
      }, 'setup-button--primary'))
    } else {
      local.actions.append(button('Get Ollama', () => {
        const url = 'https://ollama.com/download'
        if (window.electronAPI?.openUrl) window.electronAPI.openUrl(url)
        else window.open(url, '_blank', 'noopener,noreferrer')
      }, 'setup-button--primary'))
      local.actions.append(button('Check for Ollama again', () => { close(); open(force) }))
    }
    cloud.actions.append(button('Use a cloud provider', async () => {
      close()
      await window.lunaOpenSettings?.()
      window.lunaShowSettingsPage?.('ai')
      const provider = document.getElementById('setting-llm_provider')
      provider?.closest('.settings-section')?.scrollIntoView({ block: 'center' })
      provider?.focus({ preventScroll: true })
    }))
    footer.append(button('Explore Luna first', close, 'setup-button--plain'))
    dialog.addEventListener('cancel', event => {
      if (downloading) event.preventDefault()
      else close()
    })
    dialog.append(header, options, status, footer)
    document.body.append(dialog)
    dialog.showModal()
    title.focus()
  }

  window.lunaOpenSetup = () => open(true)
  open()
})()
