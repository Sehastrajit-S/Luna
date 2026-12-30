/**
 * Host for the iPhone app (interfaces/mobile), which carries this same UI inside it. Does nothing elsewhere.
 * The app has no server of its own, so it asks for one the first time and remembers it on the phone.
 */
'use strict'

;(function () {
  if (window.electronAPI || !window.Capacitor?.isNativePlatform?.()) return

  const URL_KEY = 'luna.server', TOKEN_KEY = 'luna_local_token'
  const read = key => { try { return localStorage.getItem(key) || '' } catch { return '' } }
  const write = (key, value) => { if (value) localStorage.setItem(key, value); else localStorage.removeItem(key) }
  const server = read(URL_KEY)

  document.documentElement.classList.add('is-web', 'is-phone-app')
  // Without this iOS zooms in whenever a text box is tapped.
  document.querySelector('meta[name="viewport"]')?.setAttribute('content', 'width=device-width, initial-scale=1, maximum-scale=1, viewport-fit=cover')

  window.electronAPI = {
    isElectron: false,
    isWeb: true,
    isPhoneApp: true,
    appVersion: window.lunaAppVersion || '0',
    apiBase: server || 'https://luna.invalid',
    apiToken: read(TOKEN_KEY),
    openUrl: url => { if (typeof url === 'string' && /^https?:\/\//i.test(url)) window.open(url, '_blank') },
    getLocalToken: async () => read(TOKEN_KEY),
    requestLocalToken: async () => { openSetup('Luna needs its access token to let this phone in.', true); return '' },
  }

  /** Accepts "my-server", "my-server:8899" or a full address, and returns the first one where Luna answers. */
  async function find(input, token) {
    const text = input.trim().replace(/\/+$/, '')
    if (!text) throw new Error('Enter your server’s address.')
    const hasScheme = /^https?:\/\//i.test(text), hasPort = /:\d+$/.test(text)
    const tries = hasScheme ? [text] : [`https://${text}`, ...(hasPort ? [] : [`https://${text}:8899`]), `http://${text}${hasPort ? '' : ':8899'}`]
    for (const base of tries) {
      try {
        const origin = new URL(base).origin
        const response = await fetch(`${origin}/api/remote/hello`, { headers: token ? { 'X-Luna-Token': token } : {}, signal: AbortSignal.timeout(6000) })
        const hello = await response.json()
        if (hello.luna) return { origin, name: hello.name || new URL(origin).hostname, authorized: hello.authorized }
      } catch { /* try the next form of the address */ }
    }
    throw new Error('Luna didn’t answer there. Check the address, and that Tailscale is on if you use it.')
  }

  function openSetup(message = '', needToken = false) {
    if (document.getElementById('phone-setup')) return
    const page = document.createElement('div')
    page.id = 'phone-setup'
    page.className = 'phone-setup'
    page.setAttribute('role', 'dialog')
    page.setAttribute('aria-modal', 'true')
    page.setAttribute('aria-labelledby', 'phone-setup-title')
    page.innerHTML = `<form class="phone-setup-card" autocomplete="off">
      <span class="luna-mark" aria-hidden="true"></span>
      <h1 id="phone-setup-title">Connect to Luna</h1>
      <p>Enter the address of the computer that runs your Luna server.</p>
      <label for="phone-server">Server address</label>
      <input id="phone-server" type="url" inputmode="url" autocapitalize="off" autocorrect="off" spellcheck="false" placeholder="my-server.example.ts.net:8899" />
      <div class="phone-token" hidden><label for="phone-token">Access token</label>
        <input id="phone-token" type="password" autocapitalize="off" autocorrect="off" spellcheck="false" />
        <p>It is in data/local_api_token on the server.</p></div>
      <p class="phone-setup-status" role="status"></p>
      <button type="submit" class="phone-setup-go">Connect</button>
      <button type="button" class="phone-setup-cancel">Cancel</button>
    </form>`
    const $ = selector => page.querySelector(selector)
    const address = $('#phone-server'), token = $('#phone-token'), status = $('.phone-setup-status'), go = $('.phone-setup-go')
    address.value = server
    status.textContent = message
    $('.phone-token').hidden = !needToken
    $('.phone-setup-cancel').hidden = !server
    $('.phone-setup-cancel').addEventListener('click', () => page.remove())
    $('form').addEventListener('submit', async event => {
      event.preventDefault()
      go.disabled = true
      status.textContent = 'Looking for Luna…'
      try {
        const found = await find(address.value, token.value.trim())
        if (!found.authorized) {
          $('.phone-token').hidden = false
          throw new Error(token.value ? 'That token isn’t right.' : `Found ${found.name}. It needs an access token.`)
        }
        if (found.origin !== server || token.value) write(TOKEN_KEY, token.value.trim())
        write(URL_KEY, found.origin)
        location.reload()
      } catch (error) {
        status.textContent = error.message
        go.disabled = false
      }
    })
    document.body.append(page)
  }

  // Settings → Server. settings.js lists it in the sidebar.
  function addSettings() {
    const panes = document.querySelector('#view-settings .settings-panes')
    if (!panes) return
    const section = document.createElement('section')
    section.className = 'settings-section server-connection'
    section.id = 'phone-server-settings'
    section.innerHTML = `<h2>Server</h2><div class="settings-row"><div class="settings-text"><span>Luna server</span>
      <p class="settings-help"></p></div><button type="button" class="settings-reset">Change</button></div>`
    section.querySelector('.settings-help').textContent = server
    section.querySelector('button').addEventListener('click', () => openSetup())
    panes.prepend(section)
  }

  const native = (method, options = {}) => window.Capacitor.nativePromise('Displays', method, options)
  window.lunaDisplays = native   // apps/displays

  addSettings()
  if (server) native('configure', { server, token: read(TOKEN_KEY) }).catch(() => {})
  else {
    // The phone may already know its server, from the Displays app or the build.
    native('state').then(async known => {
      const found = known.server ? await find(known.server, '') : null
      if (!found?.authorized) return openSetup()
      write(URL_KEY, found.origin)
      location.reload()
    }).catch(() => openSetup())
  }
})()
