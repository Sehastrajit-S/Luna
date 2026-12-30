/**
 * Settings → This PC (Windows app only): the quick-question shortcut, away screen and
 * work setup. Handled by the main process (services/pc-service.js).
 */
'use strict'

;(function () {
  const host = window.electronAPI
  const section = document.getElementById('pc-features')
  if (!section || !host?.isElectron || !host.getPcConfig) return

  const enabled = document.getElementById('pc-enabled')
  const shortcut = document.getElementById('pc-shortcut')
  const status = document.getElementById('pc-status')
  const buttons = { work: document.getElementById('pc-work'), settings: document.getElementById('pc-settings') }

  function show(config, note = '') {
    section.hidden = !config.supported
    if (!config.supported) return
    if (!shortcut.options.length) for (const name of config.shortcuts) shortcut.append(new Option(name, name))
    enabled.checked = config.enabled
    shortcut.value = config.shortcut
    enabled.disabled = config.missing
    shortcut.disabled = config.missing || !config.enabled
    for (const button of Object.values(buttons)) button.disabled = config.missing || !config.enabled
    status.textContent = config.missing ? 'Part of Luna is missing. Your antivirus may have removed it; allow Luna there, then reinstall.' : note
    status.className = `settings-status${config.missing ? ' is-error' : note ? ' is-ok' : ''}`
  }

  async function save() {
    show(await host.savePcConfig({ enabled: enabled.checked, shortcut: shortcut.value }), 'Saved')
  }

  enabled.addEventListener('change', save)
  shortcut.addEventListener('change', save)
  for (const [name, button] of Object.entries(buttons)) button.addEventListener('click', () => host.showPcWindow(name))
  host.getPcConfig().then(config => show(config)).catch(() => {})
})()
