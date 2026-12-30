/**
 * Settings → Updates. New versions are the repo's GitHub releases. The desktop app downloads and installs them itself
 * (services/updater-service.js); the iPhone app can only say there is one, because iOS installs apps from outside.
 */
'use strict'

;(function () {
  const host = window.electronAPI
  const section = document.getElementById('app-updates')
  const desktop = Boolean(host?.getUpdateInfo)
  if (!section || !(desktop || host?.isPhoneApp)) return

  const RELEASES = 'https://github.com/Sehastrajit-S/Luna/releases/latest'
  const version = document.getElementById('update-version')
  const status = document.getElementById('update-status')
  const button = document.getElementById('update-go')
  const autoRow = document.getElementById('update-auto-row')
  const auto = document.getElementById('update-auto')
  let state = { state: 'idle' }

  const TEXT = {
    idle: () => '',
    checking: () => 'Checking…',
    none: () => 'You have the newest version.',
    available: s => `Luna ${s.version} is available.`,
    downloading: s => `Downloading… ${Math.round(s.percent || 0)}%`,
    ready: () => 'Ready. Luna restarts to finish.',
    error: () => 'Couldn’t check for updates. Try again later.',
  }
  const LABEL = { available: desktop ? 'Download' : 'See what’s new', ready: 'Restart and update' }

  function show(next) {
    state = next
    status.textContent = (TEXT[next.state] || TEXT.idle)(next)
    status.className = `settings-status${next.state === 'error' ? ' is-error' : ''}`
    button.textContent = LABEL[next.state] || 'Check for updates'
    button.disabled = next.state === 'checking' || next.state === 'downloading'
  }

  /** 0.10.0 is newer than 0.9.2. */
  function newer(a, b) {
    const [x, y] = [a, b].map(v => v.replace(/^v/, '').split('.').map(n => parseInt(n, 10) || 0))
    for (let i = 0; i < 3; i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0)
    return false
  }

  async function check() {
    show({ state: 'checking' })
    if (desktop) {
      const result = await host.checkForUpdates()
      if (!result.ok) show({ state: 'error' })
      else if (state.state === 'checking') show({ state: 'none' })
      return
    }
    try {
      const response = await fetch('https://api.github.com/repos/Sehastrajit-S/Luna/releases/latest')
      if (!response.ok) throw new Error(String(response.status))
      const latest = (await response.json()).tag_name.replace(/^v/, '')
      show(newer(latest, host.appVersion) ? { state: 'available', version: latest } : { state: 'none' })
    } catch { show({ state: 'error' }) }
  }

  async function go() {
    if (state.state === 'ready') return host.installUpdate()
    if (state.state !== 'available') return check()
    if (!desktop) return host.openUrl(RELEASES)
    show({ state: 'downloading', percent: 0 })
    const result = await host.downloadUpdate()
    if (!result.ok) show({ state: 'error' })
  }

  button.addEventListener('click', go)
  autoRow.hidden = !desktop
  if (desktop) {
    auto.addEventListener('change', () => host.setAutomaticUpdates(auto.checked))
    host.onUpdateStatus(show)
    host.getUpdateInfo().then(info => {
      version.textContent = `Version ${info.version}`
      auto.checked = info.automatic
      if (info.supported) show(info.last)
      else { button.disabled = auto.disabled = true; status.textContent = 'Running from source: update with Git.' }
      section.hidden = false
    }).catch(() => {})
  } else {
    version.textContent = `Version ${host.appVersion}`
    section.hidden = false
  }
})()
