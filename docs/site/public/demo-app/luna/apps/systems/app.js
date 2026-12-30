'use strict'

window.lunaApps.registerSheet({
  id: "systems",
  name: "Systems",
  description: "Check your devices, containers, and network",
  collections: ["Development"],
  icon: '<svg viewBox="0 0 24 24" width="30" height="30" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="7" rx="2"/><rect x="4" y="13" width="16" height="7" rx="2"/><path d="M8 7.5h.01M8 16.5h.01"/></svg>',
  badge: true,
}, ({
  api, esc, icon, active, sheetBody, runAction, say,
}) => {
  // Systems
  function systemProblems(d) {
    const bad = []
    if (d.pc?.state !== 'online') bad.push('PC offline')
    const s = d.server
    if (!s) bad.push('no server data')
    else {
      if ((s.containers.counts.unhealthy || 0) + (s.containers.counts.stopped || 0)) bad.push('containers')
      if (s.diagnostics.overall === 'critical') bad.push('diagnostics')
      if (s.internet && s.internet !== 'online') bad.push('internet')
    }
    return bad
  }
  const bar = (label, v, unit = '%', max = 100) => {
    const pct = v == null ? 0 : Math.min(100, (v / max) * 100)
    const level = pct >= 90 ? 'is-bad' : pct >= 75 ? 'is-warn' : ''
    return `<div class="sy-bar ${level}"><span>${label}</span><b>${v == null ? '—' : Math.round(v) + unit}</b><i><s style="width:${pct.toFixed(0)}%"></s></i></div>`
  }
  async function drawSystems() {
    const d = await api('/systems')
    if (!active()) return 15000
    const pc = d.pc, s = d.server, l = d.luna
    const dot = ok => `<i class="sy-dot ${ok === true ? 'is-ok' : ok === false ? 'is-bad' : 'is-warn'}"></i>`
    const pcCard = `<article class="gl-card sy-card"><h3>${dot(pc.state === 'online')}RTX PC</h3>
        <p><b>${pc.state === 'online' ? 'Online' : pc.state === 'offline' ? 'Offline' : 'Unknown'}</b> · Ollama ${esc(pc.ollama)}${pc.loaded?.length ? ` · ${esc(pc.loaded.join(', '))}` : ''}</p>
        ${pc.note ? `<p class="gl-none">${esc(pc.note)}</p>` : ''}
        ${pc.state === 'online' && pc.ollama === 'asleep' ? `<button type="button" class="jx-btn" data-wake="1">${icon('refresh', 16)}Wake Ollama</button>` : ''}</article>`
    const serverCard = s ? `<article class="gl-card sy-card"><h3>${dot(s.diagnostics.overall !== 'critical')}Server</h3>
        ${bar('CPU', s.cpu)}${bar('Memory', s.mem)}${bar('Disk', s.disk)}${bar('Temp', s.temp_c, '°C', 95)}
        <p class="hud-facts"><span>Internet ${esc(s.internet || '—')}</span><span>Tailscale ${esc(s.tailscale.online ?? '—')}/${esc(s.tailscale.total ?? '—')} online</span><span>Apps ${esc(s.apps.online ?? '—')}/${esc(s.apps.total ?? '—')}</span></p></article>`
      : `<article class="gl-card sy-card"><h3>${dot(false)}Server</h3><p class="gl-none">${esc(d.server_note)}</p></article>`
    const containers = s ? `<article class="gl-card"><h3>Containers<em>${esc(s.containers.counts.running ?? 0)}/${esc(s.containers.counts.total ?? 0)}</em></h3>
        <ul class="sy-containers">${s.containers.items.map(c => `<li>${dot(c.level === 'ok' ? true : c.level === 'error' ? false : null)}<b>${esc(c.name)}</b><span>${esc(c.status || c.state)}</span></li>`).join('')}</ul></article>` : ''
    const issues = s && s.diagnostics.issues.length ? `<article class="gl-card gl-urgent"><h3>Diagnostics<em>${s.diagnostics.issues.length}</em></h3>
        <ul class="gl-list">${s.diagnostics.issues.map(i => `<li><i>${esc(i.severity)}</i>${esc(i.problem)}<span>${esc(i.resolution)}</span></li>`).join('')}</ul></article>` : ''
    const sec = s?.security?.headline ? `<article class="gl-card"><h3>${dot(s.security.overall === 'ok' || s.security.overall === 'healthy' ? true : null)}Security</h3><p>${esc(s.security.headline)}</p></article>` : ''
    const luna = `<article class="gl-card"><h3>${dot(!l.problems_24h.length)}Luna</h3>
        <p class="hud-facts"><span>Version ${esc(l.revision)}</span><span>Up ${Math.round(l.uptime_s / 3600)} h</span><span>Model ${esc(l.model)}</span>${l.missions_running ? `<span>${l.missions_running} mission running</span>` : ''}</p>
        ${l.problems_24h.length ? `<ul class="gl-list">${l.problems_24h.map(p => `<li>${esc(p.title)}<span>${p.count}× in 24 h · ${esc(p.category)}${p.ticket ? ` · ticket #${p.ticket}` : ''}</span></li>`).join('')}</ul>` : '<p class="gl-none">No problems in the last 24 h.</p>'}</article>`
    sheetBody.innerHTML = `<div class="sy-grid">${pcCard}${serverCard}${issues}${luna}${containers}${sec}</div>
      <p class="vop-foot">Checked ${new Date(d.checked * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', second: '2-digit' })}</p>`
    return 10000
  }

  return {
    draw: drawSystems,
    click(button) {
      if (!button.dataset.wake) return
      return runAction(button, async () => {
        say('Waking Ollama on the PC…', 20000)
        const result = await api('/systems/wake-ollama', { method: 'POST' })
        say(result.ok ? 'Ollama is awake' : `Couldn’t wake it (${result.ollama})`)
      })
    },
    async badge() {
      try {
        const issues = systemProblems(await api('/systems')).length
        return [issues ? `${issues} issue${issues > 1 ? 's' : ''}` : 'all good', issues > 0]
      } catch {
        return ['', false]
      }
    },
  }
})
