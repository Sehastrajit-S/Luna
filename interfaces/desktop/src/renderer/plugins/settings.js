'use strict'

// Built-in plugin catalog and per-plugin account and permission controls.
window.lunaMountPluginSettings = function (panel) {
  const api = window.electronAPI?.apiBase || location.origin
  const status = element('p', '', 'settings-help')
  status.setAttribute('role', 'status')
  const cards = element('div', '', 'plugin-catalog')
  panel.append(element('h3', 'Plugin catalog'), cards, status)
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
      let token = (await window.electronAPI?.getLocalToken?.()) || ''
      if (!token && window.electronAPI?.requestLocalToken) token = await window.electronAPI.requestLocalToken()
      const updated = await request(`/${plugin.id}/${path}`, options(token || ''))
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
    } else if (!plugin.connected) {
      const label = element('label', plugin.credential_label)
      const token = element('input', '', 'settings-input')
      token.type = 'password'
      token.autocomplete = 'new-password'
      token.id = `plugin-${plugin.id}-credential`
      label.htmlFor = token.id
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
      const connect = () => apply('connection', 'PUT', { credential: token.value }, `${plugin.name} connected.`)
      token.addEventListener('keydown', event => {
        if (event.key === 'Enter') {
          event.preventDefault()
          connect()
        }
      })
      card.append(label, token, help, button('Connect', connect))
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

  request().then(plugins => cards.replaceChildren(...plugins.map(renderPlugin))).catch(error => {
    status.textContent = error.message
  })
}
