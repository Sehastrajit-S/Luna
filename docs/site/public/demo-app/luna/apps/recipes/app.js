'use strict'

window.lunaApps.registerSheet({
  id: "recipes",
  name: "Recipes",
  description: "Cook with step-by-step instructions and timers",
  collections: ["Creative"],
  icon: '<svg viewBox="0 0 24 24" width="30" height="30" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 4h14v16H5zM8 8h8M8 12h8M8 16h5"/></svg>',
  badge: true,
}, ({
  api, root, esc, hero, icon, active, open, refreshApp, sheet, sheetBody, composer, setThread, invalidateThread, resetInput, say,
}) => {
  // ── Recipes: cooking card on the orb, the Recipes app, voice commands ─────
  // A recipe isn't a one-off reply: once you ask for one it's saved, and the card on the orb
  // (step, timer, back/next) stays until you finish, whatever else you talk about.
  let cooking = null            // the recipe being cooked (/recipes/active)
  let recipeView = null         // in the Recipes app: null = the list, else that recipe's id
  let recipeList = []
  let pendingRecipe = ''        // a recipe being looked up
  let cookTimer = 0
  let announced = localStorage.getItem('luna-timer-said') || ''
  const fmt = sec => { sec = Math.max(0, Math.round(sec)); return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}` }
  const metaOf = r => [r.time, r.servings ? `serves ${r.servings}` : '', `${r.steps.length} steps`].filter(Boolean)
  const sourceOf = r => {
    const s = r.source || {}
    if (s.how === 'luna' || !s.url) return '<span class="rc-src is-luna">Written by Luna · no recipe page found, check amounts</span>'
    const stars = s.rating ? ` · ${icon('star', 12)}${s.rating}${s.votes ? ` (${Number(s.votes).toLocaleString()})` : ''}` : ''
    return `<a class="rc-src" href="${esc(s.url)}" target="_blank" rel="noopener">${icon('link', 13)}${esc(s.site)}${s.author ? ` · ${esc(s.author)}` : ''}${stars}</a>`
  }

  const cookCard = document.createElement('section')
  cookCard.className = 'ck-card'
  cookCard.hidden = true
  root.append(cookCard)        // an orb layer: it slides with the orb
  // Taps on the card are the card's, not the orb's (hold = mute, double tap = wake word).
  for (const type of ['pointerdown', 'pointerup']) cookCard.addEventListener(type, e => e.stopPropagation())

  async function pollCooking() {
    clearTimeout(cookTimer)
    if (root.hidden) return
    try {
      const d = await api('/recipes/active')
      if ((d.active?.updated || 0) !== (cooking?.updated || 0) || (d.active?.id || '') !== (cooking?.id || '')) {
        cooking = d.active
        drawCookCard()
        if (active()) refreshApp()
      }
    } catch { /* offline: keep what's shown */ }
    if (!root.hidden) cookTimer = setTimeout(pollCooking, cooking ? 3000 : 6000)
  }

  function applyRecipe(r) {     // after any change: list, card and open view agree
    if (!r) return
    const i = recipeList.findIndex(x => x.id === r.id)
    if (i >= 0) recipeList[i] = r; else recipeList.unshift(r)
    if (r.status === 'cooking') {
      recipeList.forEach(x => { if (x.id !== r.id && x.status === 'cooking') x.status = 'paused' })
      cooking = r
    } else if (cooking?.id === r.id) cooking = null
    drawCookCard()
    if (active()) drawRecipesView(false)
  }
  async function recipeCall(id, path, body = {}, method = 'POST') {
    const r = await api(`/recipes/${id}${path}`, { method, body: JSON.stringify(body) })
    applyRecipe(r)
    return r
  }

  const timerChip = (r, cls = 'ck-timer') => {
    const s = r.steps[r.step]
    if (r.timer) return `<button type="button" class="${cls} is-on" data-ck="timer-cancel" data-r="timer-cancel" data-ends="${r.timer.ends}">${icon('timer', 16)}<span class="ck-left">${fmt(r.timer.ends - Date.now() / 1000)}</span></button>`
    if (s?.minutes) return `<button type="button" class="${cls}" data-ck="timer" data-r="timer">${icon('timer', 16)}${s.minutes} min</button>`
    return '<span class="ck-spacer"></span>'
  }
  function drawCookCard() {
    const r = cooking
    root.classList.toggle('has-cooking', Boolean(r))
    cookCard.hidden = !r
    if (!r) { cookCard.innerHTML = ''; cookCard.dataset.key = ''; return }
    const i = r.step, n = r.steps.length
    const key = `${r.id}|${i}|${r.timer?.ends || ''}|${r.updated}`
    if (cookCard.dataset.key === key) return
    cookCard.dataset.key = key
    cookCard.innerHTML = `
      <button type="button" class="ck-open" data-ck="open" aria-label="Open the recipe">
        <span class="ck-eyebrow">${icon('recipes', 14)}COOKING · STEP ${i + 1} OF ${n}</span>
        <b class="ck-title">${esc(r.title)}</b>
        <span class="ck-step">${esc(r.steps[i].text)}</span>
      </button>
      <div class="ck-row">
        <button type="button" class="ck-btn" data-ck="back" aria-label="Previous step"${i === 0 ? ' disabled' : ''}>${icon('back', 18)}</button>
        ${timerChip(r)}
        <button type="button" class="ck-btn ck-next" data-ck="next">${i + 1 >= n ? 'Finish' : 'Next'}${icon('chevron', 16)}</button>
      </div>
      <i class="ck-progress"><s style="width:${(((i + 1) / n) * 100).toFixed(1)}%"></s></i>`
  }
  cookCard.addEventListener('click', async e => {
    const b = e.target.closest('[data-ck]')
    if (!b || !cooking) return
    const id = cooking.id
    b.disabled = true
    try {
      if (b.dataset.ck === 'open') open(id)
      else if (b.dataset.ck === 'next' || b.dataset.ck === 'back') await recipeCall(id, '/step', { action: b.dataset.ck })
      else if (b.dataset.ck === 'timer') await recipeCall(id, '/timer')
      else if (b.dataset.ck === 'timer-cancel') await recipeCall(id, '/timer', { cancel: true })
    } catch (err) { flashReply(err.message) } finally { b.disabled = false }
  })
  const flashReply = text => { const el = document.getElementById('vo-reply'); if (el) el.textContent = text }

  // Timers count down on the card and in the app; when one runs out: a chime, and Luna says so.
  let chimeCtx = null
  const unlockChime = () => {
    try { chimeCtx = chimeCtx || new (window.AudioContext || window.webkitAudioContext)(); chimeCtx.resume?.() } catch { /* no audio */ }
  }
  document.addEventListener('pointerup', unlockChime, { capture: true, passive: true })
  function chime() {
    if (!chimeCtx) return
    const t0 = chimeCtx.currentTime
    ;[880, 1175, 1568].forEach((f, k) => {
      const o = chimeCtx.createOscillator(), g = chimeCtx.createGain(), t = t0 + k * 0.28
      o.frequency.value = f
      g.gain.setValueAtTime(0.0001, t)
      g.gain.exponentialRampToValueAtTime(0.3, t + 0.02)
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.55)
      o.connect(g).connect(chimeCtx.destination)
      o.start(t); o.stop(t + 0.6)
    })
  }
  setInterval(() => {
    const now = Date.now() / 1000
    if (!root.hidden) {
      root.querySelectorAll('[data-ends]').forEach(el => {
        const left = Number(el.dataset.ends) - now
        el.classList.toggle('is-up', left <= 0)
        const span = el.querySelector('.ck-left')
        if (span) span.textContent = left > 0 ? fmt(left) : 'Time’s up'
      })
    }
    const t = cooking?.timer
    if (t && t.ends <= now && announced !== String(t.ends) && now - t.ends < 600) {
      announced = String(t.ends)
      localStorage.setItem('luna-timer-said', announced)
      chime()
      window.lunaVoice?.say?.(`Time's up for step ${t.step + 1}.`)
      flashReply(`Time’s up for step ${t.step + 1}.`)
    }
  }, 1000)

  // Voice while cooking: short commands are handled here, at once, without the model.
  const NUMS = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12,
    thirteen: 13, fourteen: 14, fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19, twenty: 20, thirty: 30,
    forty: 40, 'forty five': 45, fifty: 50, sixty: 60, first: 1, second: 2, third: 3, fourth: 4, fifth: 5, last: -1 }
  const num = w => /^\d+$/.test(w) ? Number(w) : NUMS[w]
  window.lunaOrbCommand = text => {
    const r = cooking
    if (!r) return false
    let t = String(text || '').toLowerCase().replace(/[^\w\s']/g, ' ').replace(/\s+/g, ' ').trim()
    t = t.replace(/^(?:(?:ok(?:ay)?|alright|all right|hey|luna|so|and|um+|uh+|now|then|yeah|yes|right|cool|great|perfect)\s+)+/, '')
      .replace(/(?:\s+(?:please|luna|thanks|thank you|now))+$/, '')
    if (!t || t.split(' ').length > 8) return false
    let cmd = null, arg = null, m
    if (/^(?:next(?: step| one)?|what'?s next|what is next|go on|continue|move on|done(?: with (?:this|that)(?: step)?)?|got it|ready(?: for the next(?: step)?)?|what now)$/.test(t)) cmd = 'next'
    else if (/^(?:go back|back|previous(?: step)?|last step|step back|go back a step|one step back)$/.test(t)) cmd = 'back'
    else if (/^(?:repeat(?: that| the step| it| this step)?|say (?:that|it) again|again|what was that|read (?:it|the step|that|this step)(?: again)?|what'?s the step|what step am i on|where (?:am i|was i|were we))$/.test(t)) cmd = 'repeat'
    else if ((m = t.match(/^(?:go to |jump to |skip to |back to |read )?(?:the )?(?:step (\w+(?: \w+)?)|(\w+) step)$/)) && num(m[1] || m[2])) { cmd = 'goto'; arg = num(m[1] || m[2]) }
    else if (/^(?:(?:read |list |what are )?(?:the |my )?ingredients|what do i need|what ingredients do i need)$/.test(t)) cmd = 'ingredients'
    else if ((m = t.match(/^(?:start|set)(?: the| a| an)? timer(?: for (\w+(?: \w+)?) min(?:ute)?s?)?$/)) || (m = t.match(/^set (?:a |an )?(\w+(?: \w+)?) min(?:ute)? timer$/))) {
      cmd = 'timer'
      arg = m[1] ? num(m[1]) : null
      if (m[1] && !arg) return false
    } else if (/^(?:cancel|stop)(?: the)? timer$/.test(t)) cmd = 'cancel'
    else if (/^(?:how (?:much|long) (?:time )?(?:is )?left(?: on the timer)?|time left)$/.test(t)) cmd = 'left'
    else if (/^(?:(?:i'?m|i am|we'?re|we are) )?(?:done|finished) cooking$|^(?:finish|stop|end)(?: the)? (?:cooking|recipe)$/.test(t)) cmd = 'finish'
    if (!cmd) return false
    runCookCommand(r, cmd, arg)
    return true
  }
  async function runCookCommand(r, cmd, arg) {
    const speak = text => { flashReply(text); window.lunaVoice?.say?.(text) }
    const stepLine = x => `Step ${x.step + 1} of ${x.steps.length}. ${x.steps[x.step].text}`
    try {
      if (cmd === 'repeat') return speak(stepLine(r))
      if (cmd === 'ingredients') return speak(`You need ${r.ingredients.map(i => i.text).join(', ')}.`)
      if (cmd === 'left') {
        const left = r.timer ? r.timer.ends - Date.now() / 1000 : 0
        return speak(left > 0 ? `${Math.floor(left / 60)} minutes ${Math.round(left % 60)} seconds left.` : 'No timer is running.')
      }
      if (cmd === 'back' && r.step === 0) return speak(`This is the first step. ${r.steps[0].text}`)
      if (cmd === 'next' || cmd === 'back') {
        const x = await recipeCall(r.id, '/step', { action: cmd })
        return speak(x.status === 'done' ? `That was the last step. ${x.title} is done. Enjoy.` : stepLine(x))
      }
      if (cmd === 'goto') {
        const x = await recipeCall(r.id, '/step', { action: 'goto', step: arg === -1 ? r.steps.length : arg })
        return speak(stepLine(x))
      }
      if (cmd === 'timer') {
        const x = await recipeCall(r.id, '/timer', arg ? { minutes: arg } : {})
        return speak(`Timer set for ${x.timer.minutes} minute${x.timer.minutes === 1 ? '' : 's'}.`)
      }
      if (cmd === 'cancel') { await recipeCall(r.id, '/timer', { cancel: true }); return speak('Timer cancelled.') }
      if (cmd === 'finish') { await recipeCall(r.id, '/step', { action: 'finish' }); return speak(`Nice. ${r.title} is done.`) }
    } catch (err) {
      speak(/minutes/i.test(err.message) ? 'This step has no time on it. Say, set a 10 minute timer.' : `I couldn't do that: ${err.message}`)
    }
  }

  // The Recipes app: a list of your recipes, and a cook view for each.
  async function drawRecipes(first) {
    const d = await api('/recipes')
    recipeList = d.recipes
    cooking = d.active
    drawCookCard()
    drawRecipesView(first)
    return cooking ? 3000 : 20000
  }
  function drawRecipesView(first) {
    if (!active()) return
    const r = recipeView && recipeList.find(x => x.id === recipeView)
    if (recipeView && !r && recipeList.length) recipeView = null
    composer.hidden = Boolean(r)
    sheet.classList.toggle('has-composer', !r)
    setThread(r ? cookViewHtml(r) : recipeListHtml(), first, 'none')
    // Centre the current step by scrolling the list itself: scrollIntoView would also scroll the
    // orb screen sideways while the sheet is still sliding in.
    const cur = first && r && sheetBody.querySelector('[data-current]')
    if (cur) sheetBody.scrollTop += cur.getBoundingClientRect().top - sheetBody.getBoundingClientRect().top - sheetBody.clientHeight / 2 + cur.offsetHeight / 2
  }
  function recipeListHtml() {
    const now = cooking
    const pending = pendingRecipe ? `<div class="rc-row rc-pending"><span class="rc-ic"><i class="ct-spin"></i></span>
        <span class="hud-item-text"><b class="ct-shimmer">Finding a recipe for ${esc(pendingRecipe)}…</b><span>Reading recipe sites for the best-rated version</span></span></div>` : ''
    if (!recipeList.length && !pendingRecipe) {
      return hero('recipes', 'What are we cooking?', 'Ask here or just tell Luna. She finds a real recipe from a trusted site, and it stays on screen with your step, ingredients and timers until you’re done.', [
        'Butter chicken for 4', 'Quick weeknight pasta', 'Fluffy pancakes'])
    }
    const nowCard = now ? `<article class="rc-now">
        <p class="vop-eyebrow">${icon('recipes', 13)} COOKING NOW</p><b>${esc(now.title)}</b>
        <span>Step ${now.step + 1} of ${now.steps.length}: ${esc(now.steps[now.step].text)}</span>
        <i class="ck-progress"><s style="width:${(((now.step + 1) / now.steps.length) * 100).toFixed(1)}%"></s></i>
        <button type="button" class="jx-btn" data-r="open" data-id="${esc(now.id)}">Continue${icon('chevron', 16)}</button></article>` : ''
    const rows = recipeList.map(r => {
      const state = r.status === 'cooking' ? `Step ${r.step + 1}/${r.steps.length}` : r.status === 'paused' ? `Paused at ${r.step + 1}`
        : r.cooked ? `Cooked${r.cooked > 1 ? ` ${r.cooked}×` : ''}` : 'New'
      return `<button type="button" class="rc-row" data-r="open" data-id="${esc(r.id)}">
        ${r.source?.image ? `<img class="rc-thumb" src="${esc(r.source.image)}" alt="" loading="lazy" />` : `<span class="rc-ic">${icon('recipes', 20)}</span>`}
        <span class="hud-item-text"><b>${esc(r.title)}</b><span>${esc([r.source?.site || 'Luna’s own', ...metaOf(r)].join(' · '))}</span></span>
        <i class="ct-pill ${r.status === 'cooking' ? 'rc-cooking' : r.status === 'done' ? 'rc-done' : ''}">${state}</i></button>`
    }).join('')
    return `${nowCard}${pending}${recipeList.length ? `<h3 class="jx-h">Your recipes</h3><div class="rc-list">${rows}</div>` : ''}`
  }
  function cookViewHtml(r) {
    const live = r.status === 'cooking'
    const ready = r.ingredients.filter(i => i.done).length
    const ings = r.ingredients.map((x, k) => `<li><button type="button" class="rc-ing${x.done ? ' is-done' : ''}" data-r="ing" data-i="${k}">
        <span class="rc-box">${x.done ? icon('check', 13) : ''}</span><span>${esc(x.text)}</span></button></li>`).join('')
    const steps = r.steps.map((s, k) => {
      const cur = live && k === r.step
      const done = live ? k < r.step : r.status === 'done'
      return `<li class="rc-step${cur ? ' is-current' : ''}${done ? ' is-done' : ''}"${cur ? ' data-current' : ''}>
        <button type="button" class="rc-step-main" data-r="goto" data-step="${k + 1}">
          <span class="rc-num">${done ? icon('check', 13) : k + 1}</span>
          <span class="rc-step-text">${esc(s.text)}${s.minutes ? `<em>${icon('timer', 13)}${s.minutes} min</em>` : ''}</span></button>
        ${cur ? `<div class="rc-ctl"><button type="button" class="jx-btn is-quiet" data-r="back"${k === 0 ? ' disabled' : ''}>${icon('back', 16)}Back</button>
          ${timerChip(r, 'jx-btn is-quiet rc-timer')}
          <button type="button" class="jx-btn" data-r="next">${k + 1 >= r.steps.length ? 'Finish' : 'Next'}${icon('chevron', 16)}</button></div>` : ''}
      </li>`
    }).join('')
    const alts = (r.alternatives || []).length ? `<details class="ct-workbox rc-alts" data-key="alts-${esc(r.id)}"><summary>${icon('link', 15)}Other versions<em>${r.alternatives.length}</em>${icon('chevron', 14)}</summary>
        <ul>${r.alternatives.map(a => `<li><button type="button" data-r="source" data-url="${esc(a.url)}"><b>${esc(a.site)}</b><span>${esc(a.title || '')}${a.rating ? ` · ${a.rating} ${icon('star', 12)}` : ''}</span></button></li>`).join('')}</ul></details>` : ''
    return `<header class="rc-head">
        ${r.source?.image ? `<img class="rc-hero" src="${esc(r.source.image)}" alt="" />` : ''}
        <h2>${esc(r.title)}</h2>
        <p class="hud-facts">${metaOf(r).map(m => `<span>${esc(m)}</span>`).join('')}${r.wanted_servings && r.wanted_servings !== r.servings ? `<span>cooking for ${r.wanted_servings}</span>` : ''}</p>
        ${sourceOf(r)}
        <div class="hud-actions">${live ? `<button type="button" class="jx-btn is-quiet" data-r="finish">${icon('check', 16)}Finish cooking</button>`
          : `<button type="button" class="jx-btn" data-r="cook">${icon('play', 16)}${r.status === 'paused' ? `Continue from step ${r.step + 1}` : r.status === 'done' ? 'Cook again' : 'Start cooking'}</button>`}
          <button type="button" class="jx-btn is-quiet" data-r="delete" aria-label="Delete recipe">${icon('trash', 16)}</button></div>
      </header>
      <details class="ct-workbox rc-ings" data-key="ing-${esc(r.id)}"${ready < r.ingredients.length ? ' open' : ''}><summary>${icon('tasks', 16)}Ingredients<em>${ready}/${r.ingredients.length}</em>${icon('chevron', 14)}</summary><ul>${ings}</ul></details>
      <ol class="rc-steps">${steps}</ol>
      ${alts}
      <p class="vop-foot">On the orb, say “next step”, “go back”, “repeat”, “step 4”, “ingredients” or “start the timer”.</p>`
  }
  async function startRecipe(text) {
    pendingRecipe = text
    resetInput()
    recipeView = null
    invalidateThread()
    drawRecipesView(true)
    try {
      const r = await api('/recipes', { method: 'POST', body: JSON.stringify({ request: text }) })
      pendingRecipe = ''
      recipeView = r.id
      invalidateThread()
      applyRecipe(r)
      drawRecipesView(true)
    } catch (err) {
      pendingRecipe = ''
      say(err.message, 8000)
      drawRecipesView(false)
    }
  }
  async function recipeClick(btn) {
    const r = recipeView && recipeList.find(x => x.id === recipeView)
    const act = btn.dataset.r
    if (act === 'open') { recipeView = btn.dataset.id; invalidateThread(); drawRecipesView(true); return }
    if (!r) return
    if (act === 'delete' && btn.dataset.armed !== '1') {
      btn.dataset.armed = '1'
      btn.textContent = 'Tap again to delete'
      setTimeout(() => { if (btn.isConnected) { btn.dataset.armed = ''; btn.innerHTML = icon('trash', 16) } }, 4000)
      return
    }
    btn.disabled = true
    try {
      if (act === 'ing') await recipeCall(r.id, '/ingredient', { index: Number(btn.dataset.i) })
      else if (act === 'next' || act === 'back') await recipeCall(r.id, '/step', { action: act })
      else if (act === 'goto') await recipeCall(r.id, r.status === 'cooking' ? '/step' : '/cook', r.status === 'cooking' ? { action: 'goto', step: Number(btn.dataset.step) } : { step: Number(btn.dataset.step) })
      else if (act === 'cook') await recipeCall(r.id, '/cook')
      else if (act === 'finish') await recipeCall(r.id, '/step', { action: 'finish' })
      else if (act === 'timer') await recipeCall(r.id, '/timer')
      else if (act === 'timer-cancel') await recipeCall(r.id, '/timer', { cancel: true })
      else if (act === 'source') {
        say('Reading that version…', 30000)
        const x = await api(`/recipes/${r.id}/source`, { method: 'POST', body: JSON.stringify({ url: btn.dataset.url }) })
        recipeList = recipeList.filter(y => y.id !== r.id)
        recipeView = x.id
        invalidateThread()
        applyRecipe(x)
        drawRecipesView(true)
        say(`Switched to ${x.source?.site || 'that version'}`)
      } else if (act === 'delete') {
        await api(`/recipes/${r.id}`, { method: 'DELETE' })
        recipeList = recipeList.filter(y => y.id !== r.id)
        if (cooking?.id === r.id) { cooking = null; drawCookCard() }
        back()
      }
    } catch (err) {
      say(err.message)
    } finally { btn.disabled = false }
  }

  function back() {
    if (!recipeView) return false
    recipeView = null
    invalidateThread()
    drawRecipesView(true)
    return true
  }

  return {
    placeholder: 'What do you want to cook?',
    open(view) { recipeView = view },
    draw: drawRecipes,
    back,
    submit: startRecipe,
    click(button) { if (button.dataset.r) return recipeClick(button) },
    voiceVisibility(visible) {
      if (visible) pollCooking()
      else clearTimeout(cookTimer)
    },
    async badge() {
      const { active } = await api('/recipes/active')
      return [active ? `Step ${active.step + 1}/${active.steps.length}` : '', Boolean(active)]
    },
  }
})
