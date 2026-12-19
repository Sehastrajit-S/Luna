/**
 * Mood page: why Luna feels the way she does, drawn on a real human brain (brain-data.js).
 *
 * Every mood comes with what was weighed for it (GET /api/memory/mood; server/services/personality/affect.py).
 * The strongest reason lights the brain where studies of that kind of signal find activity, the mood lights it
 * where studies of that feeling do, and pulses run from the first to the second.
 *
 * Luna has no brain: this is a map of her mood onto ours, and the page says so.
 */
'use strict'

;(function () {
  const view = document.getElementById('view-mood')
  if (!view) return
  const API = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
  const still = window.matchMedia?.('(prefers-reduced-motion: reduce)')

  // ── What lights what ──────────────────────────────────────────────────────
  // Which areas light, and how much, comes from the study maps in brain-data.js; these are only their names.
  const REGIONS = {
    language:     ['Language area', 'Makes sense of words (left side)'],
    voice:        ['Voice area', 'Hears the tone of a voice (right side)'],
    insula:       ['Insula', 'Senses the body; active in empathy'],
    acc:          ['Anterior cingulate', 'Notices that something is wrong'],
    sgacc:        ['Subgenual cingulate', 'Linked to low, quiet moods'],
    vmpfc:        ['Orbitofrontal cortex', 'Weighs how good something is'],
    mpfc:         ['Medial prefrontal cortex', 'Thinks about people and oneself'],
    pcc:          ['Posterior cingulate', 'Reflection and mind-wandering'],
    dlpfc:        ['Lateral prefrontal cortex', 'Focus and steady control'],
    amygdala:     ['Amygdala', 'Flags what matters emotionally'],
    hippocampus:  ['Hippocampus', 'Memory: carries what came before'],
    accumbens:    ['Nucleus accumbens', 'Reward and enjoyment'],
    hypothalamus: ['Hypothalamus', 'Body clock, alertness and bonding'],
    vta:          ['Dopamine midbrain (VTA)', 'Drive, excitement and curiosity'],
    visual:       ['Visual cortex', 'Sees'],
    fusiform:     ['Fusiform area', 'Recognises faces and things'],
    temporal:     ['Temporal lobe', 'Meaning of sounds, words and people'],
    temporalpole: ['Temporal pole', 'What people and things mean to you'],
    parietal:     ['Upper parietal lobe', 'Attention and where things are'],
    tpj:          ['Temporoparietal area', 'Imagines what others think'],
    motor:        ['Motor and touch strip', 'Moves and feels the body'],
    sma:          ['Supplementary motor area', 'Gets ready to act'],
    broca:        ['Broca’s area', 'Puts words together'],
    precuneus:    ['Precuneus', 'Thoughts about oneself and memories'],
    parahippocampal: ['Parahippocampal area', 'Places and what surrounds a memory'],
    caudate:      ['Caudate', 'Learns what is worth going for'],
    putamen:      ['Putamen', 'Habits and reward'],
    thalamus:     ['Thalamus', 'Relay of the senses; awake or asleep'],
    cerebellum:   ['Cerebellum', 'Timing and smooth movement'],
    brainstem:    ['Brainstem', 'Keeps the body awake and running'],
  }
  const MOODS = {
    happy: ['Happy', '#fbbf24'], playful: ['Playful', '#f472b6'], excited: ['Excited', '#fb923c'],
    curious: ['Curious', '#34d399'], warm: ['Warm', '#f9a8d4'], neutral: ['Calm', '#b9c2d6'],
    thoughtful: ['Thoughtful', '#818cf8'], concerned: ['Concerned', '#60a5fa'], melancholic: ['Quiet', '#94a3b8'],
  }
  const moodOf = key => MOODS[key] || [key || 'Calm', '#b9c2d6']
  const lower = key => moodOf(key)[0].toLowerCase()
  // Each kind of cause → the study map it uses.
  const MAP = { words: 'words', voice: 'voice', lately: 'held', held: 'held', time: 'time', correction: 'correction', thanks: 'thanks', work: 'work', health: 'health', soothed: 'words' }
  const areasOf = map => (window.LUNA_BRAIN?.top[map] || []).map(([r]) => r)

  const FEELINGS = { happy: 'happy', excited: 'excited', amused: 'amused', love: 'loving', curious: 'curious', sad: 'sad', afraid: 'worried', angry: 'angry', good: 'good', low: 'low', none: 'no strong feeling' }
  const percent = x => `${Math.round((x ?? 0) * 100)}%`
  const hourText = h => new Date(2000, 0, 1, h).toLocaleTimeString([], { hour: 'numeric' })
  const plural = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`

  // What Luna read in the message: [title, detail].
  function readingOf(e) {
    if (e.felt) return [`You felt ${FEELINGS[e.felt]}`, 'You told her, and she learns from it']
    if (!e.feeling) return ['She saw no strong feeling in your message', '']
    const words = (e.words || []).map(w => `“${w}”`).join(', ')
    if (e.read_by !== 'model') return [`Your words sounded ${FEELINGS[e.feeling]}`, `${words ? `From ${words}. ` : ''}Only a word check: her reader on your PC was off`]
    return e.sure ? [`You sounded ${FEELINGS[e.feeling]}`, `${percent(e.confidence)} likely, from the whole message`]
      : [`You may have sounded ${FEELINGS[e.feeling]}`, `She’s not sure: ${percent(e.confidence)} likely, so it counted for half`]
  }

  // The strongest reason, then the mood, in steps: [title, detail, areas].
  function explain(e) {
    const end = [`She felt ${lower(e.mood)}`, `${percent(e.intensity ?? 0.5)} strong`, areasOf(e.mood)]
    const i = e.inputs, words = (e.words || []).map(w => `“${w}”`).join(', ')
    const start = {
      words: i ? readingOf(e) : [e.sentiment < 0 ? 'Your words sounded heavy' : 'Your words sounded happy', words ? `She picked up on ${words}` : ''],
      voice: [`Your voice sounded ${e.voice_emotion || 'different'}`, 'A weak sign, so it counts for little'],
      lately: ['Your last few messages were heavy', 'She keeps that in mind'],
      held: ['The mood she was already in', 'It fades by half every 30 minutes'],
      correction: ['You corrected her', 'She slows down and thinks it over'],
      thanks: ['You thanked her', ''],
      work: i?.work_failed ? ['Something she tried failed', plural(i.work_failed, 'failed step') + ' in the last half hour'] : ['Her work went well', i ? plural(i.work_ok, 'thing') + ' finished in the last half hour' : ''],
      health: ['She isn’t running well', i ? plural(i.own_errors, 'model error') + ' in the last half hour' : ''],
      time: ['The time of day', `At that hour she leans ${lower(e.time_mood)}, and nothing stronger came up`],
      soothed: ['A short, easy reply', `It softened her from ${lower(e.previous)}`],
      spark: ['A change of her own', 'Her mood used to shift by chance now and then'],
    }[e.cause]
    return start ? [[...start, areasOf(MAP[e.cause])], end] : [end]
  }
  const CAUSE = { voice: 'your voice', words: 'your words', lately: 'recent messages', held: 'carried over', correction: 'a correction', thanks: 'your thanks', work: 'her work', health: 'her own health', time: 'the hour', soothed: 'an easy reply', spark: 'by chance' }

  // Everything she could weigh, about you and about herself: [name, what she knew, whether it counted].
  function inputsOf(e) {
    const i = e.inputs
    if (!i) return null
    const x = c => i.heavier?.[c] && i.heavier[c] !== 1 ? `, made it weigh ${i.heavier[c]}×` : ''
    const at = s => i.push?.[s] ? `toward ${lower(i.push[s].mood)}` : ''
    const unknown = 'not known'
    return [['About you', [
      ['Message', e.felt || e.feeling ? FEELINGS[e.felt || e.feeling] : 'no strong feeling', at('words')],
      ['Lately', i.lately == null ? unknown : i.lately ? `${percent(i.lately)} of recent feelings were heavy` : 'nothing heavy', at('lately')],
      ['Time', hourText(i.hour) + x('late'), i.heavier?.late],
      ['Sleep', i.sleep_min == null ? unknown : `${Math.floor(i.sleep_min / 60)} h ${i.sleep_min % 60} min${x('short_night')}`, i.heavier?.short_night],
      ['Workload', i.todo == null ? unknown : `${i.todo} due or planned${x('busy')}`, i.heavier?.busy],
      ['Music', i.music == null ? unknown : (i.music || 'none playing') + x('music'), i.heavier?.music],
    ]], ['About her', [
      ['Your feeling', at('words') || 'no pull', at('words')],
      ['Her work', i.work_failed ? plural(i.work_failed, 'failed step') : i.work_ok ? plural(i.work_ok, 'thing') + ' done' : 'nothing recent', at('work')],
      ['Corrections, thanks', i.corrected ? 'you corrected her' : i.thanked ? 'you thanked her' : 'none', at('correction') || at('thanks')],
      ['Her health', i.own_errors ? plural(i.own_errors, 'model error') : 'fine', at('health')],
      ['Time', `${hourText(i.hour)}, leans ${lower(e.time_mood)}`, at('time')],
      ['Last mood', i.push?.held ? `${lower(i.push.held.mood)}, fading` : 'faded', at('held')],
    ]]]
  }

  // ── Page ──────────────────────────────────────────────────────────────────
  view.innerHTML = `
    <div class="mb-stage">
      <canvas class="mb-gl" role="img" aria-label="A human brain with the areas behind Luna’s mood lit up. Drag to turn it."></canvas>
      <canvas class="mb-lines" aria-hidden="true"></canvas>
      <div class="mb-labels"></div>
      <p class="mb-note">A real human brain, averaged from MRI scans. Luna doesn’t have one: this shows where 13,459 brain studies, pooled by NeuroQuery, find activity for the same feeling in people. The lines show the order of events, not nerves.
        <span>Anatomy: FreeSurfer fsaverage, ENIGMA Toolbox, CIT168 atlas (CC BY 4.0), ICBM 152 © Louis Collins, McGill</span></p>
    </div>
    <aside class="mb-side">
      <p class="mb-eyebrow">Luna feels</p>
      <h1 class="mb-mood">…</h1>
      <p class="mb-when"></p>
      <button type="button" class="mb-now" hidden>Back to now</button>
      <h2 class="mb-why-title">What led to it</h2>
      <ol class="mb-why"></ol>
      <div class="mb-felt" hidden></div>
      <div class="mb-energy"><span>Energy</span><i><b></b></i><em></em></div>
      <details class="mb-inputs" hidden><summary>Everything she weighed</summary><div></div></details>
      <h2>Earlier</h2>
      <ul class="mb-history"></ul>
      <h2>Every mood</h2>
      <div class="mb-moods"></div>
    </aside>`
  const $ = s => view.querySelector(s)
  const el = (tag, cls = '', text = '') => Object.assign(document.createElement(tag), { className: cls, textContent: text })
  const button = (cls, text = '') => Object.assign(el('button', cls, text), { type: 'button' })
  const swatch = color => { const i = el('i'); i.style.background = color; return i }
  let data = null       // the server's answer
  let picked = null     // an earlier mood, or one from the list, instead of now
  let focus = null      // the area under the pointer
  let brain = null

  $('.mb-moods').append(...Object.entries(MOODS).map(([key, [label, color]]) => {
    const b = button('mb-chip')
    b.append(swatch(color), label)
    b.dataset.mood = key
    b.addEventListener('click', () => { picked = { mood: key, intensity: 0.8, sample: true }; draw() })
    return b
  }))
  $('.mb-now').addEventListener('click', () => { picked = null; draw() })

  function when(iso) {
    const d = new Date(iso), min = Math.round((Date.now() - d) / 60000)
    if (min < 1) return 'just now'
    if (min < 60) return `${min} min ago`
    const time = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
    return d.toDateString() === new Date().toDateString() ? time : `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })}, ${time}`
  }

  function areaButton(r) {
    const b = button('mb-area', REGIONS[r][0])
    b.title = REGIONS[r][1]
    for (const on of ['pointerenter', 'focus']) b.addEventListener(on, () => { focus = r })
    for (const off of ['pointerleave', 'blur']) b.addEventListener(off, () => { focus = null })
    return b
  }

  function draw() {
    if (!data) return
    const latest = data.events[0]
    // The mood can be newer than the last recorded reason (a temporary chat): then show it without one.
    const now = latest?.mood === data.state.current_mood ? latest : { mood: data.state.current_mood, intensity: data.state.mood_intensity }
    const shown = picked || now
    const [label, color] = moodOf(shown.mood)
    focus = null
    view.style.setProperty('--mood', color)
    $('.mb-eyebrow').textContent = shown.sample ? 'When Luna feels' : picked ? 'Luna felt' : 'Luna feels'
    $('.mb-mood').textContent = label
    $('.mb-when').textContent = shown.created_at ? when(shown.created_at) : ''
    $('.mb-now').hidden = !picked
    $('.mb-why-title').textContent = shown.sample ? 'Areas linked to it' : 'What led to it'
    const steps = shown.sample ? areasOf(shown.mood).map(r => ['', REGIONS[r][1], [r]]) : explain(shown)
    $('.mb-why').replaceChildren(...steps.map(([title, detail, areas]) => {
      const li = el('li'), row = el('div', 'mb-areas')
      row.append(...areas.map(areaButton))
      if (title) li.append(el('strong', '', title))
      if (!title) li.append(row)
      if (detail) li.append(el('p', '', detail))
      if (title) li.append(row)
      return li
    }))
    if (!shown.sample && !shown.cause) {
      $('.mb-why').prepend(el('li', 'is-plain', 'No reason is recorded for this one. Luna keeps the reason for each new message, except in temporary chats.'))
    }
    drawFelt(shown)
    drawInputs(shown)
    const energy = Math.round((shown.energy ?? data.state.energy_level) * 100)
    $('.mb-energy').hidden = Boolean(shown.sample)
    $('.mb-energy b').style.width = `${energy}%`
    $('.mb-energy em').textContent = `${energy}%`
    const past = data.events.filter(e => e !== now).slice(0, 12)
    $('.mb-history').replaceChildren(...past.map(e => {
      const li = el('li'), b = button(picked === e ? 'is-on' : '')
      b.append(swatch(moodOf(e.mood)[1]), el('strong', '', moodOf(e.mood)[0]), el('span', '', CAUSE[e.cause]), el('time', '', when(e.created_at)))
      b.addEventListener('click', () => { picked = e; draw() })
      li.append(b)
      return li
    }))
    if (!past.length) $('.mb-history').append(el('li', 'is-plain', 'Nothing yet. Each message you send adds one.'))
    view.querySelectorAll('.mb-chip').forEach(b => b.classList.toggle('is-on', b.dataset.mood === shown.mood))
    brain?.light(shown, color)
  }

  // Was her reading right? One tap on the true feeling; she learns from it at night.
  let asking = null           // the event whose feelings are laid out
  function drawFelt(e) {
    const box = $('.mb-felt')
    box.hidden = !e.id || !e.inputs
    if (box.hidden) return
    if (asking !== e.id) {
      const b = button('mb-fix', e.felt ? 'Change what you felt' : e.feeling ? 'Not how you felt?' : 'Did you feel something?')
      b.addEventListener('click', () => { asking = e.id; drawFelt(e); box.querySelector('button')?.focus() })
      return box.replaceChildren(b)
    }
    const row = el('div', 'mb-moods')
    row.append(...Object.entries(FEELINGS).filter(([k]) => k !== 'good' && k !== 'low').map(([key, label]) => {
      const b = button('mb-chip' + (key === (e.felt || (e.read_by === 'model' ? e.feeling || 'none' : '')) ? ' is-on' : ''), label[0].toUpperCase() + label.slice(1))
      b.addEventListener('click', () => tellHer(e, key))
      return b
    }))
    box.replaceChildren(el('p', '', 'How did you really feel?'), row)
  }
  async function tellHer(e, felt) {
    const box = $('.mb-felt')
    box.querySelectorAll('button').forEach(b => { b.disabled = true })
    try {
      const res = await fetch(`${API}/api/memory/mood/${e.id}/felt`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ felt }) })
      if (!res.ok) throw new Error(`Correction returned ${res.status}`)
      asking = null
      await load()
    } catch (error) {
      console.error('Could not save the correction', error)
      drawFelt(e)
      box.append(el('p', 'is-plain', 'That wasn’t saved. Try again.'))
    }
  }

  function drawInputs(e) {
    const groups = inputsOf(e), box = $('.mb-inputs')
    box.hidden = !groups
    if (!groups) return
    box.lastElementChild.replaceChildren(...groups.flatMap(([title, rows]) => {
      const list = el('dl')
      list.append(...rows.flatMap(([name, known, counted]) => {
        const dd = el('dd', counted ? 'is-on' : '', known)
        if (typeof counted === 'string' && counted && counted !== known) dd.append(el('small', '', counted))
        return [el('dt', '', name), dd]
      }))
      return [el('h3', '', title), list]
    }))
  }

  async function load() {
    try {
      let res = await fetch(`${API}/api/memory/mood`)
      if (res.ok) data = await res.json()
      else {
        // A server from before reasons were recorded still knows the mood itself.
        res = await fetch(`${API}/api/memory/personality`)
        if (!res.ok) throw new Error(`Mood returned ${res.status}`)
        data = { state: await res.json(), events: [] }
      }
      if (picked && !picked.sample) picked = data.events.find(e => e.id === picked.id) || null
      draw()
    } catch (error) {
      console.error('Could not load the mood', error)
      if (data) return
      $('.mb-mood').textContent = 'Not connected'
      $('.mb-when').textContent = 'Luna’s mood shows here once she answers.'
    }
  }

  // ── The brain (WebGL) ─────────────────────────────────────────────────────
  function loadAnatomy() {
    if (window.LUNA_BRAIN) return Promise.resolve()
    return new Promise((resolve, reject) => {
      const s = document.createElement('script')
      s.src = 'brain-data.js'
      s.onload = resolve
      s.onerror = () => reject(new Error('The brain model did not load'))
      document.head.append(s)
    })
  }

  function makeBrain() {
    const canvas = $('.mb-gl'), lines = $('.mb-lines'), labels = $('.mb-labels')
    const pen = lines.getContext('2d')
    const gl = canvas.getContext('webgl', { alpha: true, antialias: true, premultipliedAlpha: true })
    if (!gl) throw new Error('WebGL is not available')

    const B = window.LUNA_BRAIN
    const id = Object.fromEntries(B.regions.map((r, i) => [r, i]))
    const bytes = s => Uint8Array.from(atob(s), c => c.charCodeAt(0))
    const LABEL = 168                  // width of a name column, as in the stylesheet
    const CENTER = [0, -18, 8]        // millimetres; x right, y front, z up
    const points = s => Float32Array.from(new Int16Array(bytes(s).buffer), (v, i) => v / 100 - CENTER[i % 3])
    const pos = points(B.v), deep = points(B.dv)
    const region = bytes(B.r), deepRegion = bytes(B.dr)
    const tri = new Uint16Array(bytes(B.f).buffer)
    const count = pos.length / 3, deepCount = deep.length / 3
    const maps = Object.fromEntries(Object.entries(B.maps).map(([k, v]) => [k, bytes(v)]))

    const normal = new Float32Array(pos.length)
    for (let i = 0; i < tri.length; i += 3) {
      const a = tri[i] * 3, b = tri[i + 1] * 3, c = tri[i + 2] * 3
      const ux = pos[b] - pos[a], uy = pos[b + 1] - pos[a + 1], uz = pos[b + 2] - pos[a + 2]
      const vx = pos[c] - pos[a], vy = pos[c + 1] - pos[a + 1], vz = pos[c + 2] - pos[a + 2]
      const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx
      for (const p of [a, b, c]) { normal[p] += nx; normal[p + 1] += ny; normal[p + 2] += nz }
    }
    for (let i = 0; i < normal.length; i += 3) {
      const l = Math.hypot(normal[i], normal[i + 1], normal[i + 2]) || 1
      normal[i] /= l; normal[i + 1] /= l; normal[i + 2] /= l
    }

    // Points packed close together add up to a white blob, so each is dimmed by how crowded it is.
    const CELL = 4, cells = new Map(), cellOf = (p, i) => `${Math.floor(p[i * 3] / CELL)},${Math.floor(p[i * 3 + 1] / CELL)},${Math.floor(p[i * 3 + 2] / CELL)}`
    for (let i = 0; i < deepCount; i++) cells.set(cellOf(deep, i), (cells.get(cellOf(deep, i)) || 0) + 1)
    const room = i => i < count ? 1 : Math.min(1, 2.2 / Math.sqrt(cells.get(cellOf(deep, i - count)) * 2))

    // Neurons: one per surface point, plus the deep clusters: x, y, z, area, a fixed random number, dimming.
    const all = new Float32Array((count + deepCount) * 6)
    const put = (i, p, j, r) => {
      const n = Math.sin(i * 12.9898) * 43758.5453
      all.set([p[j * 3], p[j * 3 + 1], p[j * 3 + 2], r, n - Math.floor(n), room(i)], i * 6)
    }
    for (let i = 0; i < count; i++) put(i, pos, i, region[i])
    for (let i = 0; i < deepCount; i++) put(count + i, deep, i, deepRegion[i])
    // The network inside each area: neighbours joined.
    const net = [], seen = new Set()
    for (let i = 0; i < tri.length; i += 3) {
      for (const [a, b] of [[tri[i], tri[i + 1]], [tri[i + 1], tri[i + 2]], [tri[i + 2], tri[i]]]) {
        const key = Math.min(a, b) * 65536 + Math.max(a, b)
        if (region[a] && region[a] === region[b] && !seen.has(key)) { seen.add(key); net.push(a, b) }
      }
    }
    for (let i = 0; i < deepCount; i++) {
      const near = []
      for (let j = 0; j < deepCount; j++) {
        if (j === i || deepRegion[j] !== deepRegion[i]) continue
        near.push([(deep[i * 3] - deep[j * 3]) ** 2 + (deep[i * 3 + 1] - deep[j * 3 + 1]) ** 2 + (deep[i * 3 + 2] - deep[j * 3 + 2]) ** 2, j])
      }
      near.sort((a, b) => a[0] - b[0]).slice(0, 2).forEach(([, j]) => net.push(count + i, count + j))
    }

    // The middle of each area, left and right: [x, y, z, how many points].
    const mid = B.regions.map(() => [[0, 0, 0, 0], [0, 0, 0, 0]])
    for (let i = 0; i < count + deepCount; i++) {
      const m = mid[all[i * 6 + 3]][all[i * 6] < 0 ? 0 : 1]
      m[0] += all[i * 6]; m[1] += all[i * 6 + 1]; m[2] += all[i * 6 + 2]; m[3]++
    }
    for (const m of mid.flat()) if (m[3]) { m[0] /= m[3]; m[1] /= m[3]; m[2] /= m[3] }

    function program(vs, fs) {
      const p = gl.createProgram()
      for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
        const s = gl.createShader(type)
        gl.shaderSource(s, src)
        gl.compileShader(s)
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s))
        gl.attachShader(p, s)
      }
      gl.linkProgram(p)
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p))
      const at = {}
      return { p, u: n => (n in at ? at[n] : (at[n] = gl.getUniformLocation(p, n))), a: n => gl.getAttribLocation(p, n) }
    }
    const HEAD = `precision highp float;
      uniform mat3 rot; uniform vec4 fit; uniform float mixed; uniform float focus; uniform float focused; uniform float time;
      // Each point carries the old strength, the new one, and its area; an area under the pointer stands out.
      float lit(vec2 a, float area) {
        float v = mix(a.x, a.y, mixed);
        return mix(v, abs(area - focus) < 0.5 ? max(v, 0.85) : v * 0.2, focused);
      }
      uniform float size;
      vec4 place(vec3 q) { float w = 1.0 - q.z / 620.0; return vec4(q.x * fit.x + fit.w * w, q.y * fit.x * fit.y + fit.z * w, -q.z / 400.0, w); }
      `
    // The folded surface: glassy, edges brighter, lit areas filled with the mood's colour.
    const surface = program(`${HEAD}attribute vec3 p; attribute vec3 n; attribute float r; attribute vec2 a; varying float vA; varying vec3 vN;
      void main() { vA = lit(a, r); vN = rot * n; gl_Position = place(rot * p); }`,
    `precision highp float; varying float vA; varying vec3 vN; uniform vec3 color;
      void main() {
        vec3 n = normalize(vN);
        float rim = pow(1.0 - abs(n.z), 1.6), light = 0.5 + 0.5 * dot(n, normalize(vec3(-0.35, 0.65, 0.6)));
        float a = 0.05 + 0.30 * rim + 0.06 * light, on = smoothstep(0.02, 0.9, vA);
        vec3 glass = mix(vec3(0.42, 0.50, 0.68), vec3(0.80, 0.86, 1.0), light) * a;
        gl_FragColor = vec4(glass * (1.0 - 0.6 * on) + color * (0.35 + 0.75 * light) * on * 0.30, a);
      }`)
    // Neurons: faint at rest; in a lit area each fires on its own beat.
    const dots = program(`${HEAD}attribute vec3 p; attribute float r; attribute float s; attribute float d; attribute vec2 a; varying float vF; varying float vA; varying float vD;
      void main() {
        vA = lit(a, r);
        vD = d;
        vF = vA * exp(-5.0 * fract(time * (0.18 + 0.55 * floor(vA * 8.0) / 8.0) + s * 7.0));
        gl_Position = place(rot * p); gl_PointSize = size * (0.9 + 0.35 * vA + 2.3 * vF) / gl_Position.w;
      }`,
    `precision highp float; varying float vF; varying float vA; varying float vD; uniform vec3 color;
      void main() {
        float d = length(gl_PointCoord - 0.5) * 2.0;
        if (d > 1.0) discard;
        vec3 c = mix(mix(vec3(0.45, 0.54, 0.75), color, smoothstep(0.0, 0.25, vA)), vec3(1.0), vF * 0.25 * vD);
        gl_FragColor = vec4(c * pow(1.0 - d, 1.5) * (0.16 + 0.04 * vA + 0.42 * vF) * vD, 0.0);
      }`)
    const web = program(`${HEAD}attribute vec3 p; attribute float r; attribute vec2 a; varying float vA;
      void main() { vA = lit(a, r); gl_Position = place(rot * p); }`,
    'precision highp float; varying float vA; uniform vec3 color; void main() { gl_FragColor = vec4(color * vA * 0.06, 0.0); }')
    // Paths between areas, with a pulse running along them. t = along the path, strength, delay.
    const path = program(`${HEAD}attribute vec3 p; attribute vec3 t; varying float vP; varying float vA;
      void main() {
        vA = t.y; vP = pow(fract(t.x - time * 0.42 + t.z), 14.0);
        gl_Position = place(rot * p); gl_PointSize = size * (1.1 + 3.4 * vP) / gl_Position.w;
      }`,
    `precision highp float; varying float vP; varying float vA; uniform vec3 color;
      void main() {
        float d = length(gl_PointCoord - 0.5) * 2.0;
        if (d > 1.0) discard;
        gl_FragColor = vec4(mix(color, vec3(1.0), 0.1 + 0.35 * vP) * (1.0 - d) * vA * (0.07 + 0.34 * vP), 0.0);
      }`)

    const buffer = (content, target = gl.ARRAY_BUFFER) => {
      const b = gl.createBuffer()
      gl.bindBuffer(target, b)
      gl.bufferData(target, content, gl.STATIC_DRAW)
      return b
    }
    const bPos = buffer(pos), bNormal = buffer(normal), bRegion = buffer(region), bAll = buffer(all), bPath = gl.createBuffer()
    const bTri = buffer(tri, gl.ELEMENT_ARRAY_BUFFER), bNet = buffer(new Uint16Array(net), gl.ELEMENT_ARRAY_BUFFER)
    const used = new Set()
    const attr = (prog, n, b, n_, type, stride = 0, offset = 0, normal = false) => {
      const a = prog.a(n)
      if (a < 0) return
      gl.bindBuffer(gl.ARRAY_BUFFER, b)
      gl.enableVertexAttribArray(a)
      gl.vertexAttribPointer(a, n_, type, normal, stride, offset)
      used.add(a)
    }

    // Strength of every point, before and after the last change: two bytes each.
    const strength = new Uint8Array((count + deepCount) * 2), bAct = buffer(strength)
    let mixed = 1, focused = 0, focusArea = 0, color = [1, 1, 1], goalColor = [1, 1, 1], paths = 0
    function light(event, hex) {
      const mood = maps[event.mood], cause = event.sample ? null : maps[MAP[event.cause]]
      const level = 0.5 + 0.5 * Math.max(0, Math.min(1, event.intensity ?? 0.5))
      for (let i = 0; i < count + deepCount; i++) {
        const now = strength[i * 2] + (strength[i * 2 + 1] - strength[i * 2]) * mixed
        strength[i * 2] = now
        strength[i * 2 + 1] = Math.max(mood ? mood[i] * level : 0, cause ? cause[i] * 0.85 : 0)
      }
      mixed = 0
      gl.bindBuffer(gl.ARRAY_BUFFER, bAct)
      gl.bufferData(gl.ARRAY_BUFFER, strength, gl.DYNAMIC_DRAW)
      goalColor = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
      const from = cause ? B.top[MAP[event.cause]] : [], to = B.top[event.mood] || []
      const areas = {}
      for (const [r, v] of to) areas[r] = v * level
      for (const [r, v] of from) areas[r] = Math.max(areas[r] || 0, v * 0.85)
      // From what set it off to the feeling; without a cause, between the areas of the feeling.
      const links = from.length ? from.flatMap(([a]) => to.filter(([b]) => b !== a && !from.some(([f]) => f === b)).map(([b]) => [a, b, 0]))
        : to.slice(1).map(([b]) => [to[0][0], b, 0])
      const pts = []
      links.forEach(([a, b], n) => {
        for (const side of [0, 1]) {
          const p = [mid[id[a]][side], mid[id[a]][1 - side]].find(m => m[3]), q = [mid[id[b]][side], mid[id[b]][1 - side]].find(m => m[3])
          if (!p || !q || (side && !mid[id[a]][1][3] && !mid[id[b]][1][3])) continue
          // Bowed up and outward, like fibres going around the deep structures.
          const len = Math.hypot(q[0] - p[0], q[1] - p[1], q[2] - p[2])
          const c = [(p[0] + q[0]) / 2 + (side ? 1 : -1) * len * 0.12, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2 + len * 0.22]
          const total = Math.max(24, Math.round(len * 2.2))
          for (let i = 0; i <= total; i++) {
            const t = i / total, k = 1 - t
            for (let x = 0; x < 3; x++) pts.push(k * k * p[x] + 2 * k * t * c[x] + t * t * q[x])
            pts.push(t, Math.min(areas[a], areas[b]), n * 0.05)
          }
        }
      })
      gl.bindBuffer(gl.ARRAY_BUFFER, bPath)
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(pts), gl.DYNAMIC_DRAW)
      paths = pts.length / 6
      labels.replaceChildren(...Object.entries(areas).sort((a, b) => b[1] - a[1]).slice(0, 7).map(([r]) => {
        const l = el('span', 'mb-label')
        l.append(el('strong', '', REGIONS[r][0]), el('small', '', REGIONS[r][1]))
        l.area = r
        return l
      }))
    }

    // ── Turning it ──
    let yaw = 2.2, tilt = 0.12, spin = true, drag = null, raf = 0, last = 0, W = 0, H = 0, dpr = 1
    canvas.addEventListener('pointerdown', e => { drag = [e.clientX, e.clientY]; spin = false; canvas.setPointerCapture(e.pointerId) })
    canvas.addEventListener('pointermove', e => {
      if (!drag) return
      yaw += (e.clientX - drag[0]) * 0.008
      tilt = Math.max(-1.45, Math.min(1.45, tilt + (e.clientY - drag[1]) * 0.006))
      drag = [e.clientX, e.clientY]
    })
    for (const end of ['pointerup', 'pointercancel']) canvas.addEventListener(end, () => { drag = null })

    function frame(now) {
      raf = 0
      if (!isOpen()) return
      raf = requestAnimationFrame(frame)
      const dt = Math.min(0.05, Math.max(0, (now - last) / 1000))
      last = now
      const box = canvas.getBoundingClientRect(), ratio = Math.min(2, window.devicePixelRatio || 1)
      if (box.width !== W || box.height !== H || ratio !== dpr) {
        W = box.width; H = box.height; dpr = ratio
        for (const c of [canvas, lines]) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr) }
      }
      if (!W || !H) return
      if (spin && !still?.matches) yaw += dt * 0.12
      const ease = 1 - Math.exp(-dt * 3.2)
      mixed += (1 - mixed) * ease
      if (focus && id[focus]) focusArea = id[focus]
      focused += ((focus ? 1 : 0) - focused) * ease
      color = color.map((c, i) => c + (goalColor[i] - c) * ease)

      // Turn about the up axis, then tilt. Rows: screen right, screen up, toward you.
      const cy = Math.cos(yaw), sy = Math.sin(yaw), ct = Math.cos(tilt), st = Math.sin(tilt)
      const m = [[cy, -sy, 0], [st * sy, st * cy, ct], [-ct * sy, -ct * cy, st]]
      // With names beside it, the brain fits between their columns; the side bar takes the left edge.
      const barOpen = !document.body.classList.contains('rail-hidden') && window.innerWidth > 760
      const inset = barOpen ? 104 : 24, wide = W > 780, lift = 0.07, shift = (inset - 24) / W
      const free = W - inset - 24 - (wide ? 2 * LABEL : 0)
      const scale = Math.min(free / 186, H / 222) * 2 / W
      gl.viewport(0, 0, canvas.width, canvas.height)
      gl.clearColor(0, 0, 0, 0)
      gl.clear(gl.COLOR_BUFFER_BIT)
      gl.enable(gl.BLEND)
      const use = prog => {
        used.forEach(a => gl.disableVertexAttribArray(a))
        used.clear()
        gl.useProgram(prog.p)
        gl.uniformMatrix3fv(prog.u('rot'), false, [m[0][0], m[1][0], m[2][0], m[0][1], m[1][1], m[2][1], m[0][2], m[1][2], m[2][2]])
        gl.uniform4f(prog.u('fit'), scale, W / H, lift, shift)
        gl.uniform1f(prog.u('mixed'), mixed)
        gl.uniform1f(prog.u('focus'), focusArea)
        gl.uniform1f(prog.u('focused'), focused)
        gl.uniform1f(prog.u('time'), still?.matches ? 0.6 : (now / 1000) % 1000)
        gl.uniform3fv(prog.u('color'), color)
        gl.uniform1f(prog.u('size'), dpr * W * scale * 0.62)
      }
      // Far folds first, near folds over them; what's inside is added on top, so it glows through.
      gl.enable(gl.CULL_FACE)
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)
      use(surface)
      attr(surface, 'p', bPos, 3, gl.FLOAT)
      attr(surface, 'n', bNormal, 3, gl.FLOAT)
      attr(surface, 'r', bRegion, 1, gl.UNSIGNED_BYTE)
      attr(surface, 'a', bAct, 2, gl.UNSIGNED_BYTE, 0, 0, true)
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, bTri)
      for (const side of [gl.FRONT, gl.BACK]) { gl.cullFace(side); gl.drawElements(gl.TRIANGLES, tri.length, gl.UNSIGNED_SHORT, 0) }
      gl.blendFunc(gl.ONE, gl.ONE)
      use(web)
      attr(web, 'p', bAll, 3, gl.FLOAT, 24, 0)
      attr(web, 'r', bAll, 1, gl.FLOAT, 24, 12)
      attr(web, 'a', bAct, 2, gl.UNSIGNED_BYTE, 0, 0, true)
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, bNet)
      gl.drawElements(gl.LINES, net.length, gl.UNSIGNED_SHORT, 0)
      use(dots)
      attr(dots, 'p', bAll, 3, gl.FLOAT, 24, 0)
      attr(dots, 'r', bAll, 1, gl.FLOAT, 24, 12)
      attr(dots, 's', bAll, 1, gl.FLOAT, 24, 16)
      attr(dots, 'd', bAll, 1, gl.FLOAT, 24, 20)
      attr(dots, 'a', bAct, 2, gl.UNSIGNED_BYTE, 0, 0, true)
      gl.drawArrays(gl.POINTS, 0, count + deepCount)
      if (paths) {
        use(path)
        attr(path, 'p', bPath, 3, gl.FLOAT, 24, 0)
        attr(path, 't', bPath, 3, gl.FLOAT, 24, 12)
        gl.drawArrays(gl.POINTS, 0, paths)
      }
      drawLabels(m, scale, lift, shift, inset, wide, Math.min(1, ease * 2))
    }

    // Names in a column on each side, level with their area, with a line to it.
    function drawLabels(m, scale, lift, shift, inset, wide, ease) {
      pen.setTransform(dpr, 0, 0, dpr, 0, 0)
      pen.clearRect(0, 0, W, H)
      labels.hidden = !wide
      if (!wide) return
      const project = p => {
        const q = m.map(row => row[0] * p[0] + row[1] * p[1] + row[2] * p[2]), w = 1 - q[2] / 620
        return [W / 2 * (1 + q[0] * scale / w + shift), H / 2 * (1 - q[1] * scale * (W / H) / w - lift), q[2]]
      }
      const items = [...labels.children].map(l => ({ l, at: mid[id[l.area]].filter(s => s[3]).map(project).sort((a, b) => b[2] - a[2])[0] }))
      items.sort((a, b) => a.at[0] - b.at[0]).forEach((o, i) => {
        const want = i < items.length / 2 ? 'left' : 'right'
        // Stay on a side until the area has clearly crossed over.
        if (!o.l.side || (o.l.side !== want && Math.abs(o.at[0] - W / 2 * (1 + shift)) > W * 0.04)) o.l.side = want
      })
      for (const side of ['left', 'right']) {
        const all = items.filter(o => o.l.side === side), fits = Math.max(1, Math.floor((H - 200) / 66) + 1)
        // The strongest stay when there isn't room for every name (labels are in order of strength).
        const kept = [...labels.children].filter(l => all.some(o => o.l === l)).slice(0, fits)
        for (const o of all) o.l.hidden = !kept.includes(o.l)
        const column = all.filter(o => !o.l.hidden).sort((a, b) => a.at[1] - b.at[1])
        const gap = Math.min(78, (H - 200) / Math.max(1, column.length - 1))
        let y = 0
        column.forEach((o, i) => {
          y = Math.max(i ? y + gap : 64, Math.min(o.at[1], H - 136 - gap * (column.length - 1 - i)))
          o.l.y = o.l.y == null ? y : o.l.y + (y - o.l.y) * ease
          const strong = !focus || focus === o.l.area
          o.l.className = `mb-label is-${side}`
          o.l.style.cssText = `transform:translateY(${o.l.y.toFixed(1)}px);opacity:${strong ? 1 : 0.35};${side}:${side === 'left' ? inset : 24}px`
          const edge = side === 'left' ? inset + LABEL + 8 : W - 24 - LABEL - 8
          pen.strokeStyle = `rgba(214,222,240,${strong ? 0.5 : 0.14})`
          pen.beginPath()
          pen.moveTo(edge, o.l.y + 9)
          pen.lineTo(edge + (side === 'left' ? 16 : -16), o.l.y + 9)
          pen.lineTo(o.at[0], o.at[1])
          pen.stroke()
          pen.fillStyle = '#fff'
          pen.beginPath()
          pen.arc(o.at[0], o.at[1], 2.4, 0, 7)
          pen.fill()
        })
      }
    }

    canvas.addEventListener('webglcontextlost', () => { cancelAnimationFrame(raf); fail(new Error('The graphics context was lost')) })
    return {
      light,
      start() { if (!raf) { last = performance.now(); raf = requestAnimationFrame(frame) } },
      look(y, t) { yaw = y; tilt = t; spin = false },
    }
  }

  function fail(error) {
    console.error('Mood brain', error)
    view.classList.add('no-brain')
  }

  // ── Opening ───────────────────────────────────────────────────────────────
  const voice = document.getElementById('voice-only')
  const isOpen = () => !view.classList.contains('is-hidden') && !document.hidden && (!voice || voice.hidden)
  let timer = 0, anatomy = null
  async function sync() {
    clearInterval(timer)
    if (!isOpen()) return
    load()
    timer = setInterval(load, 60_000)
    try {
      anatomy ||= loadAnatomy()
      await anatomy
      if (!brain) {
        brain = makeBrain()
        draw()
      }
      brain.start()
    } catch (error) {
      anatomy = null
      fail(error)
    }
  }
  // Only when it opens or closes: the page changes its own class when the brain can't be drawn.
  let open = false
  const look = () => { if (isOpen() !== open) { open = !open; sync() } }
  const watch = new MutationObserver(look)
  watch.observe(view, { attributes: true, attributeFilter: ['class'] })
  if (voice) watch.observe(voice, { attributes: true, attributeFilter: ['hidden'] })
  document.addEventListener('visibilitychange', look)
  window.addEventListener('luna:reply-done', () => { if (isOpen()) load() })
  window.lunaMoodBrain = { look: (y, t) => brain?.look(y, t) }        // for tests
})()
