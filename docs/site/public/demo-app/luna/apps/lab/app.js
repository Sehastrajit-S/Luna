'use strict'

window.lunaApps.registerSheet({
  id: "lab",
  name: "Lab",
  description: "Ask Claude Code to work on Luna and review its changes",
  collections: ["Development"],
  icon: '<svg viewBox="0 0 24 24" width="30" height="30" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 3h6m-5 0v7l-5 8a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-8V3M8 15h8"/></svg>',
  badge: true,
}, ({
  api, avatar, esc, hero, icon, link, md, setThread, runAction, say,
}) => {
  // Lab: your requests on the right with Claude Code's progress under them; problems Luna
  // found in herself come in as messages from her. Oldest first, newest at the bottom.
  function ticketHtml(t) {
    const actions = t.actions.length ? `<div class="ct-actions">${t.actions.map(a => `<button type="button" class="jx-btn ${a.status === 'Approved' ? '' : 'is-quiet'}" data-ref="${t.ref}" data-move="${esc(a.status)}" data-label="${esc(a.label)}">${esc(a.label)}</button>`).join('')}</div>` : ''
    const state = `<i class="ct-pill lab-${esc((t.status || '').toLowerCase().replace(/[^a-z]+/g, '-'))}">${esc(t.status)}</i>`
    const ref = link(`#${t.ref}`, t.url)
    const busy = ['fixing', 'deploying', 'ready for fix', 'approved'].includes((t.status || '').toLowerCase())
    const body = `<p>${busy ? `<span class="ct-shimmer">${esc(t.meaning)}</span>` : esc(t.meaning)}</p>${actions}`
    return t.request
      ? `<div class="ct-turn${t.waiting_on_you ? ' is-yours' : ''}"><div class="ct-user">${esc(t.subject)}</div>
          <div class="ct-bot">${avatar('code')}<div class="ct-msg"><p class="ct-name">Claude Code ${state}<time>${ref}</time></p>${body}</div></div></div>`
      : `<div class="ct-turn${t.waiting_on_you ? ' is-yours' : ''}"><div class="ct-bot">${avatar('luna')}<div class="ct-msg">
          <p class="ct-name">Luna ${state}<time>${ref}</time></p><p class="ct-lead">I found a problem in myself: <b>${esc(t.subject)}</b></p>${body}</div></div></div>`
  }
  async function drawLab(first) {
    const d = await api('/lab')
    const tickets = [...d.self_fix].sort((a, b) => a.ref - b.ref)
    const notes = Object.entries(d.notes || {}).map(([k, v]) => `<li><i>${esc(k)}</i>${esc(v)}</li>`).join('')
    const work = [...d.work.map(w => `<li><i>${esc(w.source)}</i>${link(w.title, w.url)}<span>${esc(w.detail)}${w.blocked ? ' · blocked' : ''}</span></li>`),
      ...d.github.map(g => `<li><i>Pull request</i>${link(g.title, g.url)}<span>${esc(g.detail)}</span></li>`)]
    const box = work.length || notes ? `<details class="ct-workbox" data-key="work"><summary>${icon('work', 16)}Your work<em>${work.length}</em>${icon('chevron', 14)}</summary>
        <ul class="gl-list">${work.join('')}</ul>${notes ? `<ul class="ct-notes">${notes}</ul>` : ''}</details>` : ''
    setThread(box + (tickets.length ? `<div class="ct-thread">${tickets.map(ticketHtml).join('')}</div>`
      : hero('lab', 'Ask Claude Code to change Luna', 'It works on a copy of Luna on the server, runs the tests and posts the change here for your OK before anything goes live.', [
        'Make the weather card show tomorrow’s high',
        'Add a "Later this week" card to the Today page',
      ])), first)
    return d.self_fix.some(t => ['fixing', 'ready for fix', 'approved', 'deploying'].includes((t.status || '').toLowerCase())) ? 5000 : 20000
  }

  return {
    placeholder: 'Ask Claude Code to change Luna…',
    draw: drawLab,
    async send(text) {
      const ticket = await api('/lab/request', { method: 'POST', body: JSON.stringify({ text }) })
      say(`Filed #${ticket.ref}: Claude Code picks it up within a minute`, 8000)
    },
    click(button) {
      const { move, label, ref } = button.dataset
      if (!move) return
      if (move === 'Approved' && button.dataset.armed !== '1') {
        button.dataset.armed = '1'
        button.textContent = 'Tap again to deploy'
        setTimeout(() => { button.dataset.armed = ''; button.textContent = label }, 4000)
        return
      }
      return runAction(button, async () => {
        await api(`/lab/${ref}/move`, { method: 'POST', body: JSON.stringify({ status: move }) })
        say(`#${ref}: ${label}`)
      })
    },
    async badge() {
      const { self_fix } = await api('/lab')
      const waiting = self_fix.filter(ticket => ticket.waiting_on_you).length
      return [waiting ? `${waiting} for you` : '', waiting > 0]
    },
  }
})
