/** First launch: guide model setup through buttons instead of terminal commands. */
'use strict'

;(function () {
  const API = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
  let dialog = null
  let downloading = false

  function button(label, action) {
    const el = document.createElement('button')
    el.type = 'button'
    el.textContent = label
    el.addEventListener('click', action)
    return el
  }

  async function open(force = false) {
    if (dialog || downloading) return
    let state
    try {
      const response = await fetch(`${API}/api/settings/setup`)
      if (!response.ok) throw new Error('Setup status is unavailable')
      state = await response.json()
    } catch {
      if (!force) window.dispatchEvent(new CustomEvent('luna:setup-checked', { detail: { ready: false } }))
      return
    }
    if (!force) window.dispatchEvent(new CustomEvent('luna:setup-checked', { detail: state }))
    if (state.ready && !force) return
    window.lunaLeaveVoice?.()

    dialog = document.createElement('dialog')
    dialog.className = 'model-setup'
    dialog.setAttribute('aria-labelledby', 'model-setup-title')
    const title = document.createElement('h1')
    title.id = 'model-setup-title'
    title.textContent = 'Welcome to Luna'
    const description = document.createElement('p')
    description.textContent = 'Choose how Luna answers you. Everything here is set up with buttons; no terminal or file editing is needed.'
    const detail = document.createElement('p')
    detail.className = 'model-setup-status'
    detail.setAttribute('role', 'status')
    detail.setAttribute('aria-live', 'polite')
    const actions = document.createElement('div')
    actions.className = 'model-setup-actions'
    const close = () => {
      dialog?.close()
      dialog?.remove()
      dialog = null
    }
    const local = button('Download local model (about 2 GB)', async () => {
      downloading = true
      for (const el of actions.querySelectorAll('button')) el.disabled = true
      detail.textContent = 'Downloading your chat and memory models. Keep Luna open; this may take several minutes.'
      try {
        const token = await window.electronAPI?.getLocalToken?.()
        const response = await fetch(`${API}/api/settings/setup/local-model`, {
          method: 'POST', headers: { 'X-Luna-Token': token || '' },
        })
        if (!response.ok) {
          const data = await response.json().catch(() => ({}))
          throw new Error(data.detail || 'The download could not start. Please try again.')
        }
        const reader = response.body.getReader()
        const decoder = new TextDecoder()
        let pending = '', done = false
        while (true) {
          const chunk = await reader.read()
          pending += decoder.decode(chunk.value, { stream: !chunk.done })
          const lines = pending.split('\n')
          pending = lines.pop()
          for (const line of lines) {
            if (!line.trim()) continue
            const item = JSON.parse(line)
            if (item.error) throw new Error(item.error)
            if (item.done) done = true
            else {
              const percent = item.total ? ` (${Math.round((item.completed || 0) / item.total * 100)}%)` : ''
              detail.textContent = `${item.model}: ${item.status}${percent}`
            }
          }
          if (chunk.done) break
        }
        if (!done) throw new Error('The download stopped. Please try again.')
        close()
        window.loadSettingsView?.()
      } catch (error) {
        detail.textContent = error.message
      } finally {
        downloading = false
        for (const el of actions.querySelectorAll('button')) el.disabled = false
      }
    })
    if (state.ollama_available) {
      detail.textContent = 'Ollama is running. Download a small local model to start chatting for free.'
      actions.append(local)
    } else {
      detail.textContent = 'For a local model, install and open the Ollama desktop app first. Or choose a cloud provider and enter your own API key in Settings.'
      actions.append(button('Get Ollama', () => window.electronAPI?.openUrl?.('https://ollama.com/download')))
      actions.append(button('I installed Ollama — check again', () => { close(); open(true) }))
    }
    actions.append(button('Use a cloud provider', () => {
      close()
      window.lunaOpenSettings?.()
      setTimeout(() => document.getElementById('setting-llm_provider')?.focus(), 100)
    }))
    actions.append(button('Explore Luna first', close))
    dialog.addEventListener('cancel', event => {
      if (downloading) event.preventDefault()
      else close()
    })
    dialog.append(title, description, detail, actions)
    document.body.append(dialog)
    dialog.showModal()
  }

  window.lunaOpenSetup = () => open(true)
  open()
})()
