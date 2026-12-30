'use strict'

window.lunaApps.registerSheet({
  id: "missions",
  name: "Missions",
  description: "Give Luna a goal to work on in the background",
  collections: ["Work"],
  icon: '<svg viewBox="0 0 24 24" width="30" height="30" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r="1"/></svg>',
  badge: true,
}, ({
  API, api, ago, avatar, esc, hero, icon, md, setThread, runAction,
}) => {
  // Missions: your goal on the right, Luna's work and answer on the left.
  const STATUS = { queued: 'Waiting in line', running: 'Working', waiting: 'Needs your OK', done: 'Done', failed: 'Failed', cancelled: 'Stopped' }
  const STEP_ICON = { ok: 'check', error: 'x', declined: 'minus' }
  function missionHtml(m) {
    const active = ['queued', 'running', 'waiting'].includes(m.status)
    const steps = m.steps.map(s => `<li class="st-${esc(s.state)}">${STEP_ICON[s.state] ? icon(STEP_ICON[s.state], 14) : '<i class="ct-spin"></i>'}
        <span>${esc(s.label)}${s.summary ? `<em>${esc(s.summary)}</em>` : ''}</span></li>`).join('')
    const now = m.steps.length ? m.steps[m.steps.length - 1] : null
    const working = active && !m.confirm
      ? `<p class="ct-working"><span class="ct-shimmer">${m.status === 'queued' ? 'Waiting for the mission before it…' : now && now.state === 'running' ? `${esc(now.label)}…` : 'Thinking…'}</span></p>` : ''
    return `<div class="ct-turn">
      <div class="ct-user">${esc(m.goal)}</div>
      <div class="ct-bot">${avatar('luna')}<div class="ct-msg">
        <p class="ct-name">Luna <i class="ct-pill ms-${esc(m.status)}">${STATUS[m.status] || esc(m.status)}</i><time>${ago(m.created)}</time></p>
        ${steps ? `<details class="ct-steps" data-key="m-${esc(m.id)}"${active ? ' open' : ''}><summary>${icon('tool', 15)}Used ${m.steps.length} tool${m.steps.length > 1 ? 's' : ''}${icon('chevron', 14)}</summary><ol>${steps}</ol></details>` : ''}
        ${m.confirm ? `<div class="ct-confirm"><p>${esc(m.confirm.message)}</p><div>
          <button type="button" class="jx-btn" data-confirm="${esc(m.confirm.id)}" data-ok="1">${icon('check', 16)}Approve</button>
          <button type="button" class="jx-btn is-quiet" data-confirm="${esc(m.confirm.id)}" data-ok="0">${icon('x', 16)}Decline</button></div></div>` : ''}
        ${working}
        ${m.result && !active ? `<div class="ct-answer md">${md(m.result)}</div>` : m.result ? `<div class="ct-answer ct-draft">${esc(m.result.slice(-400))}</div>` : ''}
        ${m.error ? `<p class="ct-error">${esc(m.error)}</p>` : ''}
        ${active ? `<button type="button" class="ct-chip" data-cancel="${esc(m.id)}">${icon('stop', 14)}Stop</button>` : ''}
      </div></div></div>`
  }
  async function drawMissions(first) {
    const { missions } = await api('/missions')
    const ordered = [...missions].sort((a, b) => (a.created || 0) - (b.created || 0))
    setThread(ordered.length ? `<div class="ct-thread">${ordered.map(missionHtml).join('')}</div>`
      : hero('missions', 'What should Luna work on?', 'She uses her tools on her own, asks before anything risky, and tells you when it’s done.', [
        'Research standing desks under $400 and email me the top 3',
        'Go through my unread mail and tell me what needs a reply',
        'Find a free 2-hour block this week for deep work',
      ]), first)
    return missions.some(m => ['queued', 'running', 'waiting'].includes(m.status)) ? 2000 : 15000
  }

  return {
    placeholder: 'Give Luna a mission…',
    draw: drawMissions,
    async send(text) {
      await api('/missions', { method: 'POST', body: JSON.stringify({ goal: text }) })
    },
    click(button) {
      if (button.dataset.confirm) return runAction(button, () => fetch(
        `${API}/api/chat/confirm/${encodeURIComponent(button.dataset.confirm)}`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ approved: button.dataset.ok === '1' }),
        }
      ))
      if (button.dataset.cancel) return runAction(button, () => api(
        `/missions/${button.dataset.cancel}/cancel`, { method: 'POST' }
      ))
    },
    async badge() {
      const { missions } = await api('/missions')
      const running = missions.filter(m => ['running', 'waiting', 'queued'].includes(m.status))
      const waiting = missions.some(m => m.status === 'waiting')
      return [waiting ? 'needs OK' : running.length ? `${running.length} running` : '', waiting]
    },
  }
})
