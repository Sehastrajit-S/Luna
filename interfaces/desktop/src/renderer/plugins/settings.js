'use strict'

// Built-in plugin catalog and per-plugin account and permission controls.
// `only` / `exclude`: plugin ids, so each integration's settings page shows its own plugin.
window.lunaMountPluginSettings = function (panel, { only = null, exclude = [] } = {}) {
  const api = window.electronAPI?.apiBase || location.origin
  const status = element('p', '', 'settings-help')
  status.setAttribute('role', 'status')
  const cards = element('div', '', 'plugin-catalog')
  if (!only) panel.append(element('h3', 'More plugins'))
  panel.append(cards, status)
  const shown = plugin => (only ? only.includes(plugin.id) : true) && !exclude.includes(plugin.id)
  let busy = false

  function element(tag, text, className) {
    const node = document.createElement(tag)
    if (text) node.textContent = text
    if (className) node.className = className
    return node
  }

  function button(text, action) {
    const node = element('button', text, 'settings-model-setup')
    node.type = 'button'
    node.addEventListener('click', action)
    return node
  }

  async function request(path = '', options) {
    const url = `${api}/api/plugins${path}`
    const response = await fetch(url, options)
    const result = await response.json().catch(() => ({}))
    if (!response.ok) {
      throw new Error(typeof result.detail === 'string' ? result.detail : 'Luna could not update the plugin.')
    }
    return result
  }

  async function update(plugin, path, method, payload, message) {
    if (busy) return null
    busy = true
    const controls = [...cards.querySelectorAll('button, input, select')]
    controls.forEach(control => { control.disabled = true })
    status.textContent = 'Updating plugin…'
    try {
      const options = token => ({
        method,
        headers: { 'Content-Type': 'application/json', 'X-Luna-Token': token },
        body: payload ? JSON.stringify(payload) : undefined,
      })
      // Try first: a server reached over Tailscale trusts its owner's devices without the token.
      // Ask for it only if the server says it's needed.
      const token = (await window.electronAPI?.getLocalToken?.()) || ''
      let response = await fetch(`${api}/api/plugins/${plugin.id}/${path}`, options(token))
      if (response.status === 403 && window.electronAPI?.requestLocalToken) {
        const entered = await window.electronAPI.requestLocalToken()
        if (entered) response = await fetch(`${api}/api/plugins/${plugin.id}/${path}`, options(entered))
      }
      const updated = await response.json().catch(() => ({}))
      if (!response.ok) {
        throw new Error(typeof updated.detail === 'string' ? updated.detail : 'Luna could not update the plugin.')
      }
      status.textContent = message
      return updated
    } catch (error) {
      status.textContent = error.message
      return null
    } finally {
      busy = false
      controls.forEach(control => { control.disabled = false })
    }
  }

  function renderPlugin(plugin) {
    const card = element('article', '', 'plugin-card')
    const title = element('h4', plugin.name)
    const description = element('p', plugin.description, 'settings-help')
    card.append(title, description)

    async function apply(path, method, payload, message) {
      const next = await update(plugin, path, method, payload, message)
      if (next) {
        window.dispatchEvent(new CustomEvent('luna:plugin', { detail: next }))
        const replacement = renderPlugin(next)
        card.replaceWith(replacement)
        replacement.querySelector('input, button')?.focus()
      }
      return next
    }

    if (!plugin.installed) {
      card.append(button('Install', () => apply('installation', 'PUT', null, `${plugin.name} installed.`)))
      return card
    }

    const connection = plugin.connected
      ? plugin.account ? `Connected as ${plugin.account}` : plugin.oauth_start ? 'Connected' : 'Connected with your existing token'
      : 'Installed. Connect an account to use this plugin.'
    card.append(element('p', connection, 'plugin-connection'))
    if (!plugin.connected && plugin.oauth_start) {
      const url = new URL(plugin.oauth_start, api)
      const signIn = element('a', `Sign in to ${plugin.name}`, 'settings-model-setup')
      signIn.href = url.href
      signIn.target = '_blank'
      signIn.rel = 'noopener noreferrer'
      async function refreshConnection() {
        try {
          const plugins = await request()
          const next = plugins.find(item => item.id === plugin.id)
          if (next) window.dispatchEvent(new CustomEvent('luna:plugin', { detail: next }))
          if (next && card.isConnected && !busy) {
            const replacement = renderPlugin(next)
            card.replaceWith(replacement)
            replacement.querySelector('input, select, button')?.focus()
            status.textContent = next.connected ? `${plugin.name} connected.` : `Finish signing in to ${plugin.name}, then check the connection again.`
          }
        } catch (error) {
          status.textContent = error.message
        }
      }
      signIn.addEventListener('click', event => {
        window.addEventListener('focus', refreshConnection, { once: true, signal: AbortSignal.timeout(900000) })
        if (window.electronAPI?.isElectron && window.electronAPI.openUrl) {
          event.preventDefault()
          window.electronAPI.openUrl(url.href)
        }
      })
      card.append(element('p', plugin.credential_help, 'settings-help'), signIn, button('Check connection', refreshConnection))
      // From a phone or another computer the sign-in ends on an unreachable 127.0.0.1 page:
      // pasting that page's address here lets Luna finish the sign-in on the server.
      if (plugin.oauth_complete) {
        const label = element('label', 'Ended on a page that can\u2019t be reached? Paste its address:')
        const pasted = element('input', '', 'settings-input')
        pasted.type = 'url'
        pasted.id = `plugin-${plugin.id}-pasted-address`
        pasted.placeholder = 'http://127.0.0.1:8899/…/callback?state=…&code=…'
        pasted.autocomplete = 'off'
        label.htmlFor = pasted.id
        const finish = button('Finish sign-in', async () => {
          const address = pasted.value.trim()
          if (!/[?&]code=/.test(address)) { status.textContent = 'Paste the whole address from the page you ended on; it contains “code=”.'; return }
          finish.disabled = true
          status.textContent = `Finishing ${plugin.name} sign-in…`
          try {
            const response = await fetch(new URL(plugin.oauth_complete, api).href, {
              method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url: address }),
            })
            const result = await response.json().catch(() => ({}))
            if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Luna could not finish the sign-in.')
            pasted.value = ''
            await refreshConnection()
          } catch (error) {
            status.textContent = error.message
          } finally {
            finish.disabled = false
          }
        })
        card.append(label, pasted, finish)
      }
    } else if (!plugin.connected) {
      // Most plugins take one credential; some ask for a few things, which are sent together as JSON.
      const several = plugin.credential_fields?.length > 0
      const fields = several ? plugin.credential_fields : [{ id: 'credential', label: plugin.credential_label, type: 'password' }]
      const inputs = fields.map(field => {
        const label = element('label', field.label)
        const input = element('input', '', 'settings-input')
        input.type = field.type
        input.autocomplete = field.type === 'password' ? 'new-password' : 'off'
        input.autocapitalize = 'off'
        input.spellcheck = false
        input.placeholder = field.placeholder || ''
        input.id = `plugin-${plugin.id}-${field.id}`
        label.htmlFor = input.id
        input.addEventListener('keydown', event => { if (event.key === 'Enter') { event.preventDefault(); connect() } })
        card.append(label, input)
        return input
      })
      const help = element('p', plugin.credential_help, 'settings-help')
      const link = element('a', 'Create a token')
      link.href = plugin.credential_url
      link.target = '_blank'
      link.rel = 'noopener noreferrer'
      if (window.electronAPI?.openUrl) {
        link.addEventListener('click', event => {
          event.preventDefault()
          window.electronAPI.openUrl(plugin.credential_url)
        })
      }
      help.append(' ', link)
      function connect() {
        const values = inputs.map(input => input.value.trim())
        const credential = several ? JSON.stringify(Object.fromEntries(fields.map((field, i) => [field.id, values[i]]))) : inputs[0].value
        return apply('connection', 'PUT', { credential }, `${plugin.name} connected.`)
      }
      card.append(help, button('Connect', connect))
    }

    const label = element('label', 'Permissions')
    const permission = element('select', '', 'settings-input')
    permission.id = `plugin-${plugin.id}-permission`
    label.htmlFor = permission.id
    permission.append(new Option('Allow reads', 'read_only'), new Option('Allow reads and writes', 'read_write'))
    permission.value = plugin.permission
    permission.addEventListener('change', async () => {
      const applied = await apply('permission', 'PUT', { permission: permission.value }, 'Permissions saved.')
      if (!applied) permission.value = plugin.permission
    })
    card.append(label, permission)
    if (plugin.connected) {
      const action = plugin.oauth_start ? 'Disable access' : 'Disconnect'
      const message = plugin.oauth_start ? `${plugin.name} access disabled.` : `${plugin.name} disconnected.`
      card.append(button(action, () => apply('connection', 'DELETE', null, message)))
    }
    card.append(button('Uninstall', () => apply('installation', 'DELETE', null, `${plugin.name} uninstalled.`)))
    return card
  }

  request().then(plugins => {
    const list = plugins.filter(shown)
    if (!list.length && !only) { panel.replaceChildren(); return }
    cards.replaceChildren(...list.map(renderPlugin))
  }).catch(error => {
    status.textContent = error.message
  })
}
