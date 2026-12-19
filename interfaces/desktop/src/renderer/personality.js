/**
 * Luna's current mood for the side bar's mood button (from /api/memory/personality).
 *
 * Shown or hidden by Settings → Appearance → Luna's mood (show_personality_panel).
 * Refreshes after every reply (the `luna:reply-done` event from app.js) and once a minute.
 */
'use strict'

;(function () {
  const API = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
  const MOODS = {
    happy: ['Happy', '#fbbf24'], playful: ['Playful', '#f472b6'], thoughtful: ['Thoughtful', '#818cf8'],
    excited: ['Excited', '#fb923c'], concerned: ['Concerned', '#60a5fa'], warm: ['Warm', '#f9a8d4'],
    neutral: ['Calm', '#a1a1aa'], curious: ['Curious', '#34d399'], melancholic: ['Quiet', '#94a3b8'],
  }
  let timer = null

  const show = detail => window.dispatchEvent(new CustomEvent('luna:mood', { detail }))
  const isOn = value => value === true || String(value).toLowerCase() === 'true'

  async function refresh() {
    if (!timer) return
    try {
      const response = await fetch(`${API}/api/memory/personality`)
      if (!response.ok) throw new Error(`personality ${response.status}`)
      const mood = (await response.json()).current_mood
      const [label, color] = MOODS[mood] || [mood || 'Calm', '#a1a1aa']
      show({ label, color })
    } catch { /* keep the last mood; it updates when the server answers */ }
  }

  function setEnabled(on) {
    clearInterval(timer)
    timer = on ? setInterval(refresh, 60_000) : null
    show({ hidden: !on })
    refresh()
  }

  async function init() {
    try {
      const response = await fetch(`${API}/api/settings`)
      const fields = response.ok ? (await response.json()).fields || [] : []
      const field = fields.find(f => f.key === 'show_personality_panel')
      setEnabled(field ? isOn(field.value) : true)
    } catch {
      setEnabled(true)   // server still starting: show it and let refresh() catch up
    }
  }

  window.addEventListener('luna:settings', event => {
    if (event.detail && 'show_personality_panel' in event.detail) setEnabled(isOn(event.detail.show_personality_panel))
  })
  window.addEventListener('luna:reply-done', refresh)
  init()
})()
