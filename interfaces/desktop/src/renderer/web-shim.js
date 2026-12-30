/**
 * Browser host for the renderer. The backend serves this same UI at "/", so
 * web and desktop stay one codebase. In Electron the preload has already set
 * window.electronAPI and this file does nothing.
 *
 * In a browser it provides the few host calls the renderer uses: the API base
 * (same origin), opening links in a new tab, and the local access token that
 * settings writes require. The token is never handed out by the server; it is
 * read from a `#token=` link (printed by `luna web`) or pasted once, then kept
 * in this browser's localStorage.
 */
'use strict'

;(function () {
  if (window.electronAPI) return

  const TOKEN_KEY = 'luna_local_token'

  function readStoredToken() {
    try { return localStorage.getItem(TOKEN_KEY) || '' } catch { return '' }
  }

  function storeToken(token) {
    try {
      if (token) localStorage.setItem(TOKEN_KEY, token)
      else localStorage.removeItem(TOKEN_KEY)
    } catch { /* private mode: token lasts for this page only */ }
  }

  let token = readStoredToken()
  const match = location.hash.match(/(?:^#|&)token=([^&]+)/)
  if (match) {
    token = decodeURIComponent(match[1])
    storeToken(token)
    history.replaceState(null, '', location.pathname + location.search)
  }

  document.documentElement.classList.add('is-web')

  function askInPage() {
    return new Promise(resolve => {
      const dialog = document.createElement('dialog')
      dialog.className = 'token-dialog'
      dialog.innerHTML =
        '<form method="dialog">' +
        '<h3>Luna needs its access token</h3>' +
        '<p>This browser isn\'t signed in to Tailscale as Luna\'s owner. Paste the contents of ' +
        '<code>data/local_api_token</code> from the server, or open the link <code>luna web</code> prints.</p>' +
        '<input type="password" autocomplete="off" spellcheck="false" aria-label="Access token">' +
        '<menu><button value="cancel" type="submit">Cancel</button>' +
        '<button value="ok" type="submit">Use token</button></menu></form>'
      const input = dialog.querySelector('input')
      dialog.addEventListener('close', () => {
        const value = dialog.returnValue === 'ok' ? input.value : ''
        dialog.remove()
        resolve(value)
      })
      document.body.append(dialog)
      dialog.showModal()
      input.focus()
    })
  }

  window.electronAPI = {
    isElectron: false,
    isWeb: true,
    apiBase: location.origin,
    openUrl: url => {
      if (typeof url === 'string' && /^https?:\/\//i.test(url)) window.open(url, '_blank', 'noopener')
    },
    getLocalToken: async () => token,
    // Called after the server rejects a request (a settings save, or any API
    // call when Luna is reached remotely by someone it doesn't trust): ask for
    // the token once, in the page — never a browser popup.
    requestLocalToken: () => askInPage().then(entered => {
      token = (entered || '').trim()
      storeToken(token)
      return token
    }),
  }
})()
