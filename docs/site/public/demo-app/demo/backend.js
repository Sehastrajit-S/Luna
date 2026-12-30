// Luna's server, simulated in the page, so the real UI can run on a static site.
// fetch() and XMLHttpRequest calls to /api/* are answered here from data kept in this browser (localStorage).
// Nothing typed into the demo is sent to Luna's makers. Weather, news, Wikipedia and product lookups call public services.
'use strict'

;(() => {
  const KEY = 'luna-demo-state', VERSION = 1
  const DAY = 864e5
  const nativeFetch = window.fetch.bind(window)
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))
  const pad = n => String(n).padStart(2, '0')
  const dayOf = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
  const localIso = d => `${dayOf(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}:00`
  const round = n => Math.round(n * 100) / 100
  const nowS = () => Date.now() / 1000

  let db
  try { db = JSON.parse(localStorage.getItem(KEY)) } catch { /* start fresh */ }
  if (db?.version !== VERSION) {
    db = window.lunaDemoSeed()
    // A different visit's page and theme don't belong to a fresh demo.
    try { localStorage.setItem('luna_theme', db.settings.ui_theme) } catch { /* private mode */ }
  }
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(db)) } catch (error) { console.warn('The demo could not save', error) } }
  const newId = () => db.nextId++
  // A mission or download that was running when the page closed can't go on.
  for (const m of db.missions) if (['queued', 'running', 'waiting'].includes(m.status)) { m.status = 'cancelled'; m.confirm = null }
  save()
  window.lunaDemoReset = () => {
    for (const store of [localStorage, sessionStorage]) for (const k of Object.keys(store)) if (/^luna/i.test(k)) store.removeItem(k)
  }

  class Fail extends Error { constructor(status, kind, message) { super(message); this.status = status; this.kind = kind } }
  const missing = what => new Fail(404, 'not_found', `That ${what} doesn’t exist any more.`)
  const notHere = message => new Fail(503, 'not_configured', message)
  const find = (list, id, what) => list.find(x => String(x.id) === String(id)) || (() => { throw missing(what) })()
  const drop = (list, id) => { const i = list.findIndex(x => String(x.id) === String(id)); if (i >= 0) list.splice(i, 1); save(); return i >= 0 }

  // ── Tasks and calendar ──
  function addTask({ title, description = '', due_date = null, priority = 'medium', list_name = null }) {
    if (!title?.trim()) throw new Fail(422, 'bad_request', 'Give the task a title.')
    const t = { id: newId(), title: title.trim(), description: description || '', due_date, priority, list_name: list_name?.replace(/^#/, '').trim() || null, completed: false, completed_at: null, created_at: new Date().toISOString() }
    db.tasks.push(t); save()
    return t
  }
  function completeTask(id, done = true) {
    const t = find(db.tasks, id, 'task')
    t.completed = done; t.completed_at = done ? new Date().toISOString() : null; save()
    return t
  }
  const byDue = (a, b) => (a.due_date || '9').localeCompare(b.due_date || '9')
  const openTasks = () => db.tasks.filter(t => !t.completed).sort(byDue)
  function addEvent({ title, start, minutes = 60, location = '' }) {
    const e = { id: newId(), title, start: localIso(start), end: localIso(new Date(+start + minutes * 6e4)), location, source: 'luna' }
    db.events.push(e); save()
    return e
  }
  const eventsOn = d => db.events.filter(e => e.start.slice(0, 10) === dayOf(d)).sort((a, b) => a.start.localeCompare(b.start))
  function agendaCard(day, week = false) {
    const start = new Date(day); start.setHours(0, 0, 0, 0)
    const end = new Date(start); end.setDate(end.getDate() + (week ? 7 : 1))
    const inside = iso => new Date(iso) >= start && new Date(iso) < end
    const items = [
      ...db.events.filter(e => inside(e.start)).map(e => ({ ...e, kind: 'event' })),
      ...db.tasks.filter(t => t.due_date && !t.completed && inside(t.due_date)).map(t => ({ id: t.id, title: t.title, start: localIso(new Date(t.due_date)), kind: 'reminder', done: t.completed })),
    ].sort((a, b) => a.start.localeCompare(b.start))
    const days = Math.round((start - new Date(new Date().setHours(0, 0, 0, 0))) / DAY)
    const label = week ? 'Next 7 days' : days === 0 ? 'Today' : days === 1 ? 'Tomorrow' : start.toLocaleDateString([], { weekday: 'long' })
    return { type: 'agenda', range: week ? 'week' : 'day', label, start: localIso(start), now: localIso(new Date()), items, google: 'off' }
  }
  function remindersCard() {
    const open = openTasks()
    return { type: 'reminders', now: localIso(new Date()), open: open.length, items: open.slice(0, 6).map(t => ({ id: t.id, title: t.title, due: t.due_date ? localIso(new Date(t.due_date)) : null, overdue: Boolean(t.due_date && new Date(t.due_date) < new Date()), list: t.list_name, priority: t.priority })) }
  }

  // ── Notes ──
  const noteView = n => { const lines = n.body.split('\n').map(l => l.replace(/^[-*#\s]+/, '').trim()).filter(Boolean); return { id: n.id, title: n.title, heading: n.title || lines[0] || '', preview: (n.title ? lines : lines.slice(1)).join(' ').slice(0, 120), pinned: n.pinned, updated_at: n.updated_at, created_at: n.created_at } }
  const findNotes = q => db.notes.filter(n => !q || q.toLowerCase().split(/\s+/).every(w => `${n.title} ${n.body}`.toLowerCase().includes(w))).sort((a, b) => b.pinned - a.pinned || b.updated_at.localeCompare(a.updated_at))
  function addNote({ title = '', body = '' }) {
    const at = new Date().toISOString(), n = { id: newId(), title, body, pinned: false, created_at: at, updated_at: at }
    db.notes.push(n); save()
    return n
  }

  // ── Budget ──
  function budgetSummary(month) {
    if (!/^\d{4}-\d{2}$/.test(month || '')) month = dayOf(new Date()).slice(0, 7)
    const [y, m] = month.split('-').map(Number)
    const inMonth = k => db.budget.transactions.filter(t => t.date.startsWith(k))
    const total = (list, kind) => round(list.filter(t => t.kind === kind).reduce((a, t) => a + t.amount, 0))
    const list = inMonth(month).sort((a, b) => b.date.localeCompare(a.date) || b.id - a.id)
    const days = new Date(y, m, 0).getDate(), current = dayOf(new Date()).slice(0, 7)
    const elapsed = month === current ? new Date().getDate() : month < current ? days : 0
    const spentIn = id => round(list.filter(t => t.kind === 'expense' && (t.category_id ?? null) === id).reduce((a, t) => a + t.amount, 0))
    const categories = db.budget.categories.map(c => ({ ...c, spent: spentIn(c.id) }))
    const loose = spentIn(null)
    if (loose) categories.push({ id: null, name: 'Uncategorized', icon: 'box', limit: 0, spent: loose })
    const spent = total(list, 'expense'), income = total(list, 'income'), budget = round(db.budget.categories.reduce((a, c) => a + (c.limit || 0), 0))
    const fixed = categories.filter(c => /^(housing|bills)$/i.test(c.name)).reduce((a, c) => a + c.spent, 0)
    const trend = Array.from({ length: 6 }, (_, i) => { const d = new Date(y, m - 6 + i, 1), k = dayOf(d).slice(0, 7), l = inMonth(k); return { month: k, spent: total(l, 'expense'), income: total(l, 'income') } })
    return { month, currency: db.budget.currency, budget, spent, income, left: round(budget - spent), saved: round(income - spent), daily_average: elapsed ? round(spent / elapsed) : 0,
      projected: elapsed ? round(fixed + (spent - fixed) / elapsed * days) : 0, days_in_month: days, days_elapsed: elapsed, categories, trend, transactions: list }
  }
  function checkTransaction(b) {
    const amount = Number(b.amount)
    if (!(amount > 0)) throw new Fail(400, 'bad_request', 'Enter an amount above zero.')
    return { amount: round(amount), kind: b.kind === 'income' ? 'income' : 'expense', description: String(b.description || '').slice(0, 200), date: b.date || dayOf(new Date()), category_id: b.kind === 'income' ? null : b.category_id ?? null }
  }
  function addTransaction(b) { const t = { id: newId(), ...checkTransaction(b), source: b.source || 'manual' }; db.budget.transactions.push(t); save(); return t }

  // ── Memory and library ──
  const STOP = new Set('the and for are was what when where how why who which with does did this that from have your about into can should would could you there their then than will just been not but its our out get got has had she her him his they them tell know find show give'.split(' '))
  const words = text => [...new Set((String(text).toLowerCase().match(/[\p{L}\p{N}]{3,}/gu) || []).filter(w => !STOP.has(w)))]
  const you = text => {
    const verb = { is: 'are', has: 'have', was: 'were', does: 'do' }
    return text.replace(/^user's\b/i, 'Your').replace(/^user\s+(usually|often|always|never|also)?\s*([a-z]+)/i, (_, adv, v) => `You ${adv ? `${adv} ` : ''}${verb[v] || v.replace(/([^s])s$/, '$1')}`)
  }
  const SLOTS = [['name', 'Name', true], ['birthday', 'Birthday', true], ['home', 'Where you live', true], ['work', 'Work', true], ['school', 'School', true], ['people', 'People in your life'], ['pets', 'Pets'], ['health', 'Health'], ['food', 'Food'], ['music', 'Music'], ['sleep', 'Sleep'], ['routines', 'Routines'], ['projects', 'Projects and goals'], ['interests', 'Interests']]
  const SLOT_RULES = [['name', /\bname is\b/], ['birthday', /\bbirthday\b/], ['home', /\blives? (?:in|at|near)\b/], ['work', /\bworks? (?:at|for|as)\b|\bjob\b/], ['health', /allerg|vegan|vegetarian|gluten|asthma|diabet/], ['pets', /\b(?:dog|cat|pet|puppy|kitten)\b/],
    ['people', /\b(?:mother|mom|father|dad|sister|brother|wife|husband|partner|friend|son|daughter|boss)\b/], ['sleep', /\bsleep|\bbed\b|wakes?/], ['food', /\b(?:food|eat|tea|coffee|cook|spicy|pizza|dinner|lunch|chocolate)/], ['music', /music|song|jazz|band|listen/], ['routines', /\busually|every\b/], ['projects', /project|preparing|building|launch|learning/]]
  function addFact(said) {
    let s = said.trim()
    const third = v => ({ am: 'is', have: 'has', do: 'does', go: 'goes', "don't": "doesn't", was: 'was', can: 'can', will: 'will', "can't": "can't" }[v] || (/s$/.test(v) ? v : `${v}s`))
    s = s.replace(/^i'm\b/i, 'i am').replace(/^i've\b/i, 'i have').replace(/^i\s+(usually|often|always|never|also|really)?\s*([a-z']+)/i, (_, adv, v) => `User ${adv ? `${adv} ` : ''}${third(v.toLowerCase())}`).replace(/^my\b/i, "User's").replace(/\bmy\b/gi, 'their').replace(/\bme\b/gi, 'them')
    const low = s.toLowerCase(), slot = (SLOT_RULES.find(([, re]) => re.test(low)) || ['interests'])[0]
    const single = SLOTS.find(x => x[0] === slot)[2]
    if (single) db.facts = db.facts.filter(f => f.slot !== slot)      // a new home replaces the old one
    const f = { id: newId(), category: { health: 'health', people: 'relationship', routines: 'behavior', projects: 'goal', name: 'personal', birthday: 'personal', home: 'personal', work: 'personal', school: 'personal' }[slot] || 'preference', content: s.charAt(0).toUpperCase() + s.slice(1), slot,
      source: 'You told Luna', importance: 0.6, private: false, level: 'told', waiting: null, review: null, conversation: db.activeConversation, learned: nowS(), updated: nowS() }
    db.facts.push(f)
    if (slot === 'name') { const n = s.match(/name is\s+(.+)$/i); if (n) db.settings.user_name = n[1] }
    save()
    return f
  }

  const passages = d => d.text.split(/\n{2,}/).map(p => p.trim()).filter(Boolean)
  // Notes are in the library too, on their own shelf, as in Luna.
  const allDocs = () => [...db.documents, ...db.notes.filter(n => n.body.trim()).map(n => ({ id: `note-${n.id}`, shelf_id: 'notes', title: n.title || noteView(n).heading, source_type: 'note', source: '', mime: 'text/plain', kind: 'note', text: n.body, created: Date.parse(n.created_at) / 1000, updated: Date.parse(n.updated_at) / 1000, used: 0, last_used: null, has_file: false }))]
  const docView = d => { const n = passages(d).length, { text, ...rest } = d; return { ...rest, chars: text.length, chunks: n, embedded: n, pages: null } }
  const libStats = docs => ({ documents: docs.length, passages: docs.reduce((a, d) => a + passages(d).length, 0), waiting: 0, chars: docs.reduce((a, d) => a + d.text.length, 0) })
  const shelfViews = docs => db.shelves.map(s => { const mine = docs.filter(d => d.shelf_id === s.id); return { ...s, documents: mine.length, passages: mine.reduce((a, d) => a + passages(d).length, 0), updated: Math.max(0, ...mine.map(d => d.updated)) } })
  function searchLibrary(query, shelf, k = 8) {
    const want = words(query)
    if (!want.length) return []
    const hits = []
    for (const d of allDocs()) {
      if (shelf && d.shelf_id !== shelf) continue
      const title = d.title.toLowerCase()
      for (const text of passages(d)) {
        const low = text.toLowerCase()
        const inText = want.filter(w => low.includes(w)).length, score = inText + want.filter(w => title.includes(w) && !low.includes(w)).length * 0.6
        if (inText || score > 0.5) hits.push({ doc_id: d.id, title: d.title, kind: d.kind, shelf: db.shelves.find(s => s.id === d.shelf_id)?.name || '', shelf_id: d.shelf_id, label: '', text, score, semantic: false })
      }
    }
    return hits.sort((a, b) => b.score - a.score).slice(0, k)
  }
  function graph() {
    const docs = allDocs(), sets = docs.map(d => new Set(words(`${d.title} ${d.text}`))), edges = []
    for (let i = 0; i < docs.length; i++) for (let j = i + 1; j < docs.length; j++) {
      const both = [...sets[i]].filter(w => sets[j].has(w)).length
      if (both >= 3 || (both && docs[i].shelf_id === docs[j].shelf_id)) edges.push({ a: docs[i].id, b: docs[j].id, w: Math.min(1, both / 8) })
    }
    return { nodes: docs.map(d => { const v = docView(d); return { id: d.id, title: d.title, shelf_id: d.shelf_id, kind: d.kind, passages: v.chunks, used: d.used, embedded: v.embedded, created: d.created, updated: d.updated } }), edges, shelves: shelfViews(docs), stats: libStats(docs),
      collections: [], articles: [], facts: db.facts, profile: SLOTS.map(([key, label, single]) => ({ key, label, single: Boolean(single), facts: db.facts.filter(f => f.slot === key && !f.waiting).map(f => f.id) })) }
  }
  function addDocument({ text, title, shelf, source_type = 'text', source = '', kind = 'txt' }) {
    text = String(text || '').trim()
    if (!text) throw new Fail(422, 'empty', 'There’s no text in that.')
    const same = db.documents.find(d => d.text === text)
    if (same) return { ...docView(same), duplicate: true }
    const d = { id: `d${newId()}`, shelf_id: db.shelves.some(s => s.id === shelf) ? shelf : 'general', title: title || text.split('\n')[0].replace(/^#+\s*/, '').slice(0, 70), source_type, source, mime: 'text/plain', kind, text: text.slice(0, 200000), created: nowS(), updated: nowS(), used: 0, last_used: null, has_file: false }
    db.documents.push(d); save()
    return docView(d)
  }
  const usedDocument = id => { const d = db.documents.find(x => x.id === id); if (d) { d.used++; d.last_used = nowS(); save() } }

  // ── Mood, music, recipes ──
  function feel(mood, cause, intensity, extra = {}) {
    const last = db.moods[0]
    db.moods.unshift({ ...structuredClone(last), id: newId(), mood, intensity, cause, feeling: null, sure: true, confidence: 0.8, words: [], felt: null, previous: last.mood, created_at: new Date().toISOString(), ...extra,
      inputs: { ...last.inputs, hour: new Date().getHours(), todo: openTasks().filter(t => t.due_date && new Date(t.due_date) < new Date(Date.now() + DAY)).length, corrected: cause === 'correction', thanked: cause === 'thanks', push: { [cause]: { mood } } } })
    db.moods.length = Math.min(db.moods.length, 30); save()
  }
  const track = () => {
    const t = window.lunaDemoTracks, m = db.music
    if (m.playing) { m.progress += Date.now() - m.at; while (m.progress > t[m.index][2]) { m.progress -= t[m.index][2]; m.index = (m.index + 1) % t.length } }
    m.at = Date.now()
    const [title, artist, duration_ms] = t[m.index]
    return { title, artist, album: 'Demo songs', duration_ms, progress_ms: m.progress, is_playing: m.playing, device: 'this demo', cover: '' }
  }
  function music(act) {
    track()
    const m = db.music, n = window.lunaDemoTracks.length
    if (act === 'play') m.playing = true
    if (act === 'pause') m.playing = false
    if (act === 'next' || act === 'prev') { m.index = (m.index + (act === 'next' ? 1 : n - 1)) % n; m.progress = 0; m.playing = true }
    save()
    return track()
  }
  function addRecipe(request) {
    const want = words(request), plural = w => w.replace(/s$/, '')
    const hit = Object.entries(db.cookbook).map(([key, r]) => { const has = words(`${key} ${r.title}`).map(plural); return [want.filter(w => has.includes(plural(w))).length, r] }).sort((a, b) => b[0] - a[0])[0]
    if (!hit[0]) throw new Fail(404, 'not_found', `The demo’s cookbook has ${Object.values(db.cookbook).map(r => r.title.toLowerCase()).join(', ')}. Your own Luna finds recipes on the web.`)
    const old = db.recipes.find(r => r.title === hit[1].title)
    if (old) return old
    const servings = request.match(/\bfor (\d+)\b/)
    const r = { ...structuredClone(hit[1]), id: `r${newId()}`, wanted_servings: servings ? +servings[1] : null, updated: nowS() }
    db.recipes.unshift(r); save()
    return r
  }
  function recipeStep(r, { action, step }) {
    if (action === 'next' && r.step + 1 >= r.steps.length) action = 'finish'
    if (action === 'finish') { r.status = 'done'; r.step = 0; r.timer = null; r.cooked++; r.ingredients.forEach(i => { i.done = false }) }
    else r.step = Math.max(0, Math.min(r.steps.length - 1, action === 'goto' ? step - 1 : r.step + (action === 'next' ? 1 : -1)))
  }

  // ── Settings ──
  const MODELS = ['qwen2.5:3b', 'qwen2.5:7b', 'qwen2.5vl:7b', 'llama3.1:8b', 'nomic-embed-text']
  const settingsView = () => ({ fields: window.LUNA_DEMO_SETTINGS.map(({ models, ...f }) => ({ ...f, ...(models ? { options: MODELS } : {}),
    ...(f.type === 'secret' ? { value: '', masked: db.secrets[f.key] ? '••••' : '', is_set: Boolean(db.secrets[f.key]) } : { value: db.settings[f.key] ?? (f.type === 'toggle' ? false : '') }), ...(f.open_link ? { link: db.settings[f.key] || '' } : {}) })) })
  function putSettings(changes) {
    const restart = []
    for (const [key, raw] of Object.entries(changes)) {
      const f = window.LUNA_DEMO_SETTINGS.find(x => x.key === key)
      if (!f) throw new Fail(422, '', `“${key}” can’t be changed here.`)
      if (f.type === 'secret') { if (String(raw || '').trim()) db.secrets[key] = true; continue }      // only that one was entered, never what
      if (f.type === 'number' && !(Number(raw) >= (f.min ?? -Infinity) && Number(raw) <= (f.max ?? Infinity))) throw new Fail(422, '', `${f.label} must be between ${f.min} and ${f.max}.`)
      if (/_url$/.test(key) && raw && !/^https?:\/\//.test(raw)) throw new Fail(422, '', `${f.label} must start with http:// or https://.`)
      db.settings[key] = f.type === 'toggle' ? raw === true || raw === 'true' : f.type === 'number' ? Number(raw) : raw
      if (f.restart) restart.push(key)
    }
    save()
    window.dispatchEvent(new CustomEvent('luna:settings', { detail: { ...db.settings } }))
    return { updated: Object.keys(changes), restart_required: restart }
  }
  const pluginView = p => { const s = db.plugins[p.id] ||= {}; return { credential_help: p.oauth_start ? 'In the demo, signing in is pretend: no account is opened.' : 'The demo can’t use a real account, so don’t paste a real key. Type “demo” to see it connected.', credential_fields: [], oauth_start: null, oauth_complete: null, card: false, ...p, installed: Boolean(s.installed), connected: Boolean(s.installed && s.connected), account: s.account || '', permission: s.permission || 'read_only' } }

  // ── Public services ──
  const cache = new Map()
  async function getJson(url, minutes = 10) {
    const kept = cache.get(url)
    if (kept && Date.now() - kept.at < minutes * 6e4) return kept.data
    const r = await nativeFetch(url, { signal: AbortSignal.timeout(12000) })
    if (!r.ok) throw new Error(`${new URL(url).hostname} answered ${r.status}`)
    const data = await r.json()
    cache.set(url, { at: Date.now(), data })
    return data
  }
  const CONDITIONS = { 0: 'Clear', 1: 'Mostly clear', 2: 'Partly cloudy', 3: 'Cloudy', 45: 'Fog', 48: 'Fog', 51: 'Light drizzle', 53: 'Drizzle', 55: 'Drizzle', 56: 'Freezing drizzle', 57: 'Freezing drizzle', 61: 'Light rain', 63: 'Rain', 65: 'Heavy rain', 66: 'Freezing rain', 67: 'Freezing rain', 71: 'Light snow', 73: 'Snow', 75: 'Heavy snow', 77: 'Snow', 80: 'Showers', 81: 'Showers', 82: 'Heavy showers', 85: 'Snow showers', 86: 'Snow showers', 95: 'Thunderstorms', 96: 'Thunderstorms', 99: 'Thunderstorms' }
  async function place(name) {
    const p = (await getJson(`https://geocoding-api.open-meteo.com/v1/search?count=1&name=${encodeURIComponent(name.split(',')[0].trim())}`, 600)).results?.[0]
    if (!p) throw Object.assign(new Error('No such place'), { place: true })
    return { name: p.name, region: [p.admin1 !== p.name ? p.admin1 : '', p.country].filter(Boolean).join(', '), lat: p.latitude, lon: p.longitude, population: p.population, country: p.country_code }
  }
  async function weather(city) {
    const p = await place(city), f = !['US', 'LR', 'MM'].includes(p.country) ? 'celsius' : 'fahrenheit'
    const w = await getJson(`https://api.open-meteo.com/v1/forecast?latitude=${p.lat}&longitude=${p.lon}&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,is_day&hourly=temperature_2m,weather_code,precipitation_probability,is_day&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunset&temperature_unit=${f}&wind_speed_unit=mph&timezone=auto&forecast_days=6`)
    const c = w.current, from = Math.max(0, w.hourly.time.findIndex(t => t.slice(0, 13) >= c.time.slice(0, 13)))
    const days = w.daily.time.map((date, i) => ({ date, code: w.daily.weather_code[i], hi: w.daily.temperature_2m_max[i], lo: w.daily.temperature_2m_min[i], pop: w.daily.precipitation_probability_max[i] }))
    return { city: p.name, units: f === 'celsius' ? 'C' : 'F', now: { temp: c.temperature_2m, feels: c.apparent_temperature, humidity: c.relative_humidity_2m, wind: c.wind_speed_10m, code: c.weather_code, day: Boolean(c.is_day), condition: CONDITIONS[c.weather_code] || 'Unsettled' },
      today: { hi: days[0].hi, lo: days[0].lo, sunset: w.daily.sunset[0] }, days, hours: w.hourly.time.slice(from, from + 12).map((time, i) => ({ time, temp: w.hourly.temperature_2m[from + i], code: w.hourly.weather_code[from + i], pop: w.hourly.precipitation_probability[from + i], day: Boolean(w.hourly.is_day[from + i]) })) }
  }
  const NEWS = [['top', 'Top stories'], ['tech', 'Technology'], ['science', 'Science'], ['read', 'Most read'], ['history', 'On this day']]
  const categories = NEWS.map(([key, label]) => ({ key, label }))
  const strip = html => { const d = new DOMParser().parseFromString(html || '', 'text/html'); return d.body.textContent.replace(/\s+/g, ' ').trim() }
  const pageStory = (p, title, source, summary = p.extract || '') => ({ title: title || p.titles?.normalized || p.title, link: p.content_urls?.desktop?.page || '', source, image: p.thumbnail?.source || '', summary, ago: '' })
  async function featured() {
    const day = back => { const d = new Date(Date.now() - back * DAY); return `https://en.wikipedia.org/api/rest_v1/feed/featured/${d.getUTCFullYear()}/${pad(d.getUTCMonth() + 1)}/${pad(d.getUTCDate())}` }
    const today = await getJson(day(0), 30).catch(() => null)
    return today?.news?.length && today.mostread ? today : { ...(await getJson(day(1), 30)), ...(today?.news?.length ? { news: today.news } : {}) }
  }
  async function hackerNews(query, front = false) {
    const url = front ? 'https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=24' : `https://hn.algolia.com/api/v1/search?tags=story&hitsPerPage=20&numericFilters=${encodeURIComponent(`created_at_i>${Math.floor(Date.now() / 36e5) * 3600 - 45 * 86400},points>4`)}&query=${encodeURIComponent(query)}`
    return (await getJson(url)).hits.filter(h => h.title).map(h => { const link = h.url || `https://news.ycombinator.com/item?id=${h.objectID}`; return { title: h.title, link, source: new URL(link).hostname.replace(/^www\./, ''), published: h.created_at, ago: agoText(h.created_at), image: '', summary: `${h.points} points and ${h.num_comments || 0} comments on Hacker News.` } })
  }
  const agoText = iso => { const h = (Date.now() - Date.parse(iso)) / 36e5; return h < 1 ? `${Math.max(1, Math.round(h * 60))}m ago` : h < 24 ? `${Math.round(h)}h ago` : `${Math.round(h / 24)}d ago` }
  async function news(category) {
    if (!NEWS.some(([k]) => k === category)) category = 'top'
    let stories
    if (category === 'tech') stories = await hackerNews('', true)
    else if (category === 'science') stories = await hackerNews('science')
    else {
      const f = await featured()
      stories = category === 'read' ? (f.mostread?.articles || []).slice(0, 24).map(p => pageStory(p, '', `Wikipedia · ${p.views.toLocaleString('en-US')} views`))
        : category === 'history' ? (f.onthisday || []).slice(0, 20).map(e => pageStory(e.pages[0], `${e.year}: ${e.text}`, 'Wikipedia'))
          : (f.news || []).map(n => { const p = n.links.find(l => l.thumbnail) || n.links[0]; return pageStory(p, strip(n.story).replace(/\s*\((?:pictured|.*? pictured)\)/i, ''), 'Wikipedia') })
    }
    return { category, label: NEWS.find(([k]) => k === category)[1], categories, stories: stories.filter(s => s.link), at: Math.floor(nowS()) }
  }
  const newsAbout = async topic => ({ category: 'topic', label: topic, categories: [], stories: await hackerNews(topic) })
  async function wikipedia(topic) {
    const q = `https://en.wikipedia.org/w/api.php?action=query&format=json&origin=*&generator=search&gsrlimit=1&gsrsearch=${encodeURIComponent(topic)}&prop=extracts|info&inprop=url&exintro=1&explaintext=1&exsentences=4&redirects=1`
    const p = Object.values((await getJson(q, 60)).query?.pages || {})[0]
    return p?.extract ? { title: p.title, url: p.fullurl, text: p.extract.trim() } : null
  }

  // A city's page on Wikivoyage: what it lists under See, Do, Eat, Sleep and so on.
  async function travelPage(name) {
    const page = (await getJson(`https://en.wikivoyage.org/w/api.php?action=parse&format=json&formatversion=2&origin=*&redirects=1&prop=text&page=${encodeURIComponent(name)}`, 600)).parse
    if (!page) return null
    const doc = new DOMParser().parseFromString(page.text, 'text/html')
    const districts = [...new Set([...doc.querySelectorAll('a[href^="/wiki/"]')].map(a => decodeURIComponent(a.getAttribute('href').slice(6)).split('#')[0].replace(/_/g, ' ')).filter(t => t.startsWith(`${page.title}/`)))]
    doc.querySelectorAll('style, sup, .noprint, .listing-metadata, .mw-editsection, figure, table').forEach(x => x.remove())
    const plain = x => x.textContent.replace(/\s+/g, ' ').replace(/\s+([.,;])/g, '$1').trim()
    const section = id => {
      const out = [], h = doc.getElementById(id)
      let events = false      // festivals have their dates; they aren't places to go any day
      for (let x = (h?.closest('.mw-heading2') || h)?.nextElementSibling; x && !x.matches('.mw-heading2, h2'); x = x.nextElementSibling) {
        if (x.matches('.mw-heading3, h3')) events = /event|festival/i.test(x.textContent)
        else if (!events) out.push(x)
      }
      return out
    }
    const short = text => { const m = text.match(/^.{25,190}?[.!?](?=\s|$)/); return m ? m[0] : text.length > 170 ? `${text.slice(0, 169).replace(/\s\S*$/, '')}…` : text }
    const places = id => section(id).flatMap(x => [...x.querySelectorAll('.vcard')]).map(c => ({ name: plain(c.querySelector('.listing-name') || c), text: short(c.querySelector('.listing-content') ? plain(c.querySelector('.listing-content')) : '') })).filter(x => x.name.length > 2 && x.name.length < 70 && x.text.length > 20)
    const says = id => section(id).flatMap(x => (x.matches('p') ? [x] : [...x.querySelectorAll('p')])).map(plain).map(short).filter(t => t.length > 55)
    return { title: page.title, url: `https://en.wikivoyage.org/wiki/${encodeURIComponent(page.title.replace(/ /g, '_'))}`, districts, places, says }
  }
  async function travel(city) {
    const main = await travelPage(city)
    if (!main) return null
    // Big cities list their places on a page for each district.
    const pages = main.districts.length ? [main, ...(await Promise.all(main.districts.slice(0, 5).map(d => travelPage(d).catch(() => null)))).filter(Boolean)] : [main]
    const places = id => {
      const lists = pages.map(p => p.places(id)), out = [], seen = new Set()
      for (let i = 0; i < 6; i++) for (const l of lists) if (l[i] && !seen.has(l[i].name)) { seen.add(l[i].name); out.push(l[i]) }
      return out
    }
    return { title: main.title, url: main.url, says: main.says, places }
  }

  // ── Files ──
  const TEXT = /\.(txt|md|markdown|csv|tsv|json|jsonl|xml|ya?ml|toml|html?|css|m?jsx?|tsx?|py|java|go|rs|rb|php|c|cpp|h|cs|sh|sql|log|ini)$/i
  const blobs = new Map()          // files picked in this visit; their text is also kept
  async function addFile(file, conversation) {
    const text = TEXT.test(file.name) || /^text\//.test(file.type) ? (await file.text()).slice(0, 200000) : ''
    const lines = text.split('\n').filter(l => l.trim()).length
    const f = { id: newId(), filename: file.name, mime: file.type || (text ? 'text/plain' : ''), size_bytes: file.size, status: 'ready', error: null, text, created_at: new Date().toISOString(), conversation_id: conversation, conversation_title: '',
      summary_line: text ? (/\.[ct]sv$/i.test(file.name) ? `${lines - 1} rows` : `${lines} lines`) : /^image\//.test(file.type) ? 'Image' : 'File' }
    blobs.set(String(f.id), file)
    db.uploads.unshift(f)
    while (db.uploads.reduce((a, x) => a + x.text.length, 0) > 1.5e6) db.uploads.pop()      // localStorage is small
    save()
    return f
  }
  const fileView = ({ text, ...f }) => ({ ...f, conversation_title: db.conversations.find(c => c.id === f.conversation_id)?.title || '' })
  function rawFile(id) {
    const f = find(db.uploads, id, 'file')
    if (blobs.has(String(id))) return blobs.get(String(id))
    if (!f.text) throw new Fail(404, 'not_found', 'The demo keeps pictures and documents only until you reload the page.')
    return new Blob([f.text], { type: 'text/plain' })
  }

  const makeApp = description => { const draft = draftApp(description); saveApp(draft); return draft.metadata }
  const D = { makeApp, get db() { return db }, save, day: dayOf, words, you, feel, music, addTask, completeTask, openTasks, addEvent, eventsOn, agendaCard, remindersCard, addNote, findNotes, budgetSummary, addTransaction, addFact, searchLibrary, usedDocument, addRecipe, putSettings,
    live: { travel, place, weather, news, newsAbout, wikipedia } }

  // ── Running a request, with tool steps and questions ──
  const waiting = new Map()
  const confirmations = {
    ask(id) { return new Promise(resolve => waiting.set(id, resolve)) },
    answer(id, yes) { const f = waiting.get(id); waiting.delete(id); f?.(yes); return Boolean(f) },
  }
  function runner(on, signal) {
    let calls = 0
    return {
      async step(tool, args, work) {
        const call_id = `c${++calls}`
        on.call?.({ call_id, tool, args })
        const started = Date.now()
        try {
          const result = await work()
          await sleep(Math.max(0, 420 - (Date.now() - started)))
          on.result?.({ call_id, ok: true, summary: typeof result === 'string' ? result : '' })
          return result
        } catch (error) { on.result?.({ call_id, ok: false, summary: error.message }); throw error }
      },
      async confirm(tool, message) {
        const confirm_id = `q${newId()}`
        on.ask?.({ confirm_id, tool, message })
        const approved = await Promise.race([confirmations.ask(confirm_id), new Promise(resolve => signal?.addEventListener('abort', () => resolve(false)))])
        on.answered?.({ confirm_id, approved })
        return approved
      },
    }
  }

  const sse = work => {
    const encoder = new TextEncoder(), stop = new AbortController()
    return new Response(new ReadableStream({
      async start(controller) {
        const send = event => { if (!stop.signal.aborted) controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`)) }
        try { await work(send, stop.signal) } catch (error) { console.error('[demo]', error); send({ type: 'error', message: error.message }) }
        if (!stop.signal.aborted) controller.close()
      },
      cancel() { stop.abort() },
    }), { headers: { 'Content-Type': 'text/event-stream' } })
  }
  async function converse(send, signal, message, options = {}) {
    let used = false
    const run = runner({
      call: e => { used = true; send({ type: 'tool_call', ...e }) }, result: e => send({ type: 'tool_result', ...e }),
      ask: e => send({ type: 'confirmation_required', ...e }), answered: e => send({ type: 'confirmation_resolved', ...e }),
    }, signal)
    await sleep(350)
    const reply = await window.lunaDemoAssistant.answer(message, { D, files: options.files || [], skill: options.skill, ...run })
    if (used) send({ type: 'agent_done' })
    // Words first, as a model writes them; the finished reply (with its cards) replaces them.
    const words = reply.replace(/<!--[\s\S]*?-->/g, '').trim().match(/\S+\s*/g) || []
    const size = Math.max(1, Math.ceil(words.length / 45))
    for (let i = 0; i < words.length && !signal.aborted; i += size) { send({ type: 'message_delta', content: words.slice(i, i + size).join('') }); await sleep(26) }
    send({ type: 'message_part', content: reply })
    return reply
  }
  function chatStream(body) {
    return sse(async (send, signal) => {
      const at = () => new Date().toISOString()
      let chat = db.conversations.find(c => c.id === body.conversation_id)
      if (!chat) { chat = { id: newId(), title: '', pinned: false, updated: Date.now(), temporary: Boolean(body.temporary), messages: [] }; db.conversations.unshift(chat) }
      const files = (body.attachment_ids || []).map(id => db.uploads.find(f => f.id === id)).filter(Boolean)
      files.forEach(f => { f.conversation_id = chat.id })
      chat.messages.push({ role: 'user', content: body.message, created_at: at(), attachments: files.map(fileView) })
      const first = window.lunaDemoAssistant.clean(body.message.split('\n')[0]) || files[0]?.filename || 'New chat'
      chat.title ||= first.length > 42 ? `${first.slice(0, 41).trim()}…` : first.charAt(0).toUpperCase() + first.slice(1)
      if (!chat.temporary) db.activeConversation = chat.id
      db.activity[dayOf(new Date())] = (db.activity[dayOf(new Date())] || 0) + 1
      save()
      send({ type: 'meta', conversation_id: chat.id })
      const reply = await converse(send, signal, body.message, { files, skill: body.skill })
      chat.messages.push({ role: 'assistant', content: reply, created_at: at(), attachments: [] })
      chat.updated = Date.now(); save()
      send({ type: 'done', conversation_id: chat.id })
    })
  }

  // ── Missions ──
  const LABELS = { web_search: 'Searching the web', create_task: 'Adding a task', create_event: 'Adding to your calendar', google_workspace: 'Using Google', read_calendar: 'Reading your calendar' }
  const label = tool => LABELS[tool] || tool.replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase())
  const missionStops = new Map()
  async function runMission(m) {
    const stop = new AbortController()
    missionStops.set(m.id, stop)
    const live = () => !stop.signal.aborted
    const run = runner({
      call: e => m.steps.push({ call: e.call_id, label: label(e.tool) + (e.args?.query || e.args?.title || e.args?.request ? `: ${e.args.query || e.args.title || e.args.request}` : ''), state: 'running', summary: '' }),
      result: e => { const s = m.steps.find(x => x.call === e.call_id); if (s) { s.state = e.ok ? 'ok' : 'error'; s.summary = e.summary || '' } save() },
      ask: e => { m.status = 'waiting'; m.confirm = { id: e.confirm_id, message: e.message }; save() },
      answered: () => { if (live()) m.status = 'running'; m.confirm = null; save() },
    }, stop.signal)
    m.status = 'running'; save()
    const pause = async (tool, args, work) => { if (!live()) throw new Error('Stopped'); const r = await run.step(tool, args, async () => { await sleep(1100); return work ? work() : '' }); if (!live()) throw new Error('Stopped'); return r }
    try {
      const t = m.goal.toLowerCase()
      if (/\bfree\b.*\b(?:block|hour|time|slot)|deep work/.test(t)) {
        const hours = +(t.match(/(\d)[- ]?hour/) || [])[1] || 2
        await pause('read_calendar', { query: 'Next 7 days' }, () => `${db.events.length} events`)
        let slot = null
        for (let d = 1; d < 8 && !slot; d++) for (let h = 9; h <= 17 - hours && !slot; h++) {
          const from = new Date(); from.setDate(from.getDate() + d); from.setHours(h, 0, 0, 0)
          const to = new Date(+from + hours * 36e5)
          if (![0, 6].includes(from.getDay()) && !eventsOn(from).some(e => new Date(e.start) < to && new Date(e.end) > from)) slot = { from, to }
        }
        const when = `${slot.from.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' })}, ${slot.from.toLocaleTimeString([], { hour: 'numeric' })} to ${slot.to.toLocaleTimeString([], { hour: 'numeric' })}`
        await pause('compare_times', {}, () => when)
        const yes = await run.confirm('create_event', `Add “Deep work” to your calendar? ${when}.`)
        if (yes) await pause('create_event', { title: 'Deep work' }, () => { addEvent({ title: 'Deep work', start: slot.from, minutes: hours * 60 }); return 'Added' })
        m.result = yes ? `“Deep work” is on your calendar: **${when}**.` : `The first free block is **${when}**. I left your calendar as it was.`
      } else if (/\b(?:mail|email|inbox)\b/.test(t) && !/\bemail me\b/.test(t)) {
        await pause('google_workspace', { request: 'Unread mail' }, () => `${db.mail.length} emails`)
        await pause('sort_by_urgency', {}, () => '1 needs a reply')
        const yes = await run.confirm('google_workspace', 'Send this reply to Maya Torres? “Thanks, I’ll check the last paragraph today.”')
        if (yes) await pause('google_workspace', { request: 'Reply to Maya' }, () => { db.sent.push({ to: 'Maya Torres', body: 'Thanks, I’ll check the last paragraph today.', at: Date.now() }); return 'Sent' })
        m.result = `**Needs a reply**\n- Maya Torres, about the launch copy${yes ? ' (replied)' : ' (not sent)'}\n\n**Can wait**\n- City Library: your card expires next week\n\n**Nothing to do**\n- Corner Café confirmed your table\n\nThe mailbox in this demo is pretend.`
      } else {
        const topic = window.lunaDemoAssistant.clean(m.goal.replace(/^(?:please\s+)?(?:research|find|look up|look into|investigate|learn about|compare|find out(?: about)?)\s+/i, '').replace(/\s+and\s+(?:e-?mail|send|tell|write|save)\b.*$/i, ''))
        const page = await pause('web_search', { query: topic }, () => wikipedia(topic).catch(() => null))
        const stories = await pause('web_search', { query: `Recent: ${topic}` }, () => hackerNews(topic).catch(() => []))
        if (!page && !stories.length) throw new Error('I couldn’t find anything on that. Try a shorter goal, such as “Research solar panels”.')
        const report = [`# ${topic.charAt(0).toUpperCase()}${topic.slice(1)}`, page ? `${page.text}\n\nSource: [${page.title}, Wikipedia](${page.url})` : '', stories.length ? `**Recent stories**\n${stories.slice(0, 5).map(s => `- [${s.title}](${s.link}), ${s.source}`).join('\n')}` : ''].filter(Boolean).join('\n\n')
        const yes = await run.confirm('workspace_write', 'Save the findings to your Library?')
        if (yes) await pause('save_document', { title: topic }, () => { addDocument({ text: report, title: topic.charAt(0).toUpperCase() + topic.slice(1), shelf: 'work', kind: 'md' }); return 'Saved' })
        m.result = `${report.replace(/^# .*\n+/, '')}\n\n${yes ? 'Saved to the Work shelf in your Library. ' : ''}In the demo, a mission looks at Wikipedia and Hacker News. Your own Luna plans the steps with a model and uses all her tools.`
      }
      m.status = 'done'
      feel('happy', 'work', 0.6)
    } catch (error) { m.confirm = null; m.steps.forEach(s => { if (s.state === 'running') s.state = 'error' }); if (live()) { m.status = 'failed'; m.error = error.message } else m.status = 'cancelled' }
    missionStops.delete(m.id); save()
  }

  // ── Meetings: what the browser heard, and minutes picked out of it ──
  function minutesOf(transcript) {
    const said = transcript.replace(/\s+/g, ' ').split(/(?<=[.!?])\s+|\s+(?=(?:and then|okay|so|next)\s)/i).map(s => s.trim()).filter(s => s.length > 3)
    const pick = re => said.filter(s => re.test(s)).slice(0, 8)
    const line = s => `- ${s.charAt(0).toUpperCase()}${s.slice(1)}`
    const todo = pick(/\b(?:i'll|i will|we'll|we will|need to|needs to|have to|should|must|todo|action|by (?:monday|tuesday|wednesday|thursday|friday|tomorrow))\b/i), decided = pick(/\b(?:decided|agreed|let's go with|we(?:'re| are) going with|approved|final)\b/i), asked = pick(/\?$|^(?:what|when|who|how|why|should we|can we)\b/i)
    const part = (title, list) => `## ${title}\n${list.length ? list.map(line).join('\n') : '- None heard'}`
    return `# Meeting minutes\n\n## Summary\n${said.slice(0, 3).join(' ')}\n\n${part('Decisions', decided)}\n\n${part('Action items', todo)}\n\n${part('Open questions', asked)}`
  }
  function meetingView(m) {
    if (m.status !== 'processing') return m
    const p = Math.min(1, (Date.now() - m.finished) / 5000)
    if (p < 1) return { ...m, stage: p < 0.5 ? 'transcribing' : 'writing_minutes', progress: p }
    const text = m.heard.trim()
    if (!text) {
      m.status = 'error'
      m.error = window.lunaDemoSpeech.supported ? 'No speech was heard.' : 'This browser can’t turn speech into text. Try Chrome, Edge or Safari.'
    } else {
      m.status = 'done'; m.progress = 1; m.minutes = minutesOf(text); m.transcript = text; m.folder = `meetings/${m.id}`
      db.created.unshift({ path: `${m.folder}/minutes.md`, name: 'minutes.md', folder: m.folder, modified_at: new Date().toISOString(), text: m.minutes })
      if (!db.shelves.some(s => s.id === 'meetings')) db.shelves.push({ id: 'meetings', name: 'Meetings', kind: 'shelf', description: 'Minutes of your meetings', builtin: false })
      addDocument({ text: `${m.minutes}\n\n${text}`, title: `Meeting, ${new Date().toLocaleDateString([], { month: 'long', day: 'numeric' })}`, shelf: 'meetings', kind: 'md' })
    }
    save()
    return m
  }

  // ── Mini apps ──
  const appPage = (title, note, body, script) => `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>${title}</title><style>body{margin:0 auto;max-width:520px;padding:28px 20px;font:16px/1.5 system-ui,sans-serif;color:#26242b;background:#faf9f7}h1{font-size:24px;margin:0 0 4px}p{margin:0 0 20px;color:#6b6772}button{font:inherit;padding:10px 16px;border:0;border-radius:10px;background:#6d5bd0;color:#fff;cursor:pointer}button.q{background:#e8e5ef;color:#26242b}input{font:inherit;padding:9px 12px;border:1px solid #cfcad8;border-radius:10px;min-width:0;flex:1}.big{font-size:64px;font-variant-numeric:tabular-nums;margin:12px 0 20px}.row{display:flex;gap:10px;flex-wrap:wrap}li{padding:8px 0;cursor:pointer}li.d{text-decoration:line-through;color:#9b96a3}</style><h1>${title}</h1><p>${note}</p>${body}<script>${script}<\/script></html>`
  function draftApp(description) {
    const t = description.toLowerCase(), minutes = +(t.match(/(\d+)[- ]?min/) || [])[1] || 25
    const make = (name, note, body, script) => ({ metadata: { id: `${name.toLowerCase().replace(/[^a-z]+/g, '-')}-${newId()}`, name, description: note, version: '1.0.0' }, html: appPage(name, note, body, script) })
    const start = '<div class="row">'
    if (/timer|pomodoro|countdown|focus|study|stopwatch/.test(t)) return make('Focus Timer', `Counts down ${minutes} minutes.`, `<div class="big" id="t"></div>${start}<button id="g">Start</button><button class="q" id="r">Reset</button></div>`,
      `let s=${minutes * 60},i=0;const q=x=>document.getElementById(x),d=()=>q('t').textContent=s?String(Math.floor(s/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0'):'Done';q('g').onclick=()=>{if(i){clearInterval(i);i=0;q('g').textContent='Start'}else if(s){i=setInterval(()=>{s--;d();if(!s){clearInterval(i);i=0;q('g').textContent='Start'}},1000);q('g').textContent='Pause'}};q('r').onclick=()=>{clearInterval(i);i=0;s=${minutes * 60};q('g').textContent='Start';d()};d()`)
    if (/\blog\b|journal|diary|workout|plant|reading|mood|track/.test(t)) return make(/workout/.test(t) ? 'Workout Log' : /plant/.test(t) ? 'Plant Log' : /reading/.test(t) ? 'Reading Log' : /mood/.test(t) ? 'Mood Log' : 'Daily Log', 'Add an entry and it keeps the date.', '<form class="row"><input aria-label="New entry" placeholder="What happened?" required><button>Add</button></form><ul></ul>',
      "document.querySelector('form').onsubmit=e=>{e.preventDefault();const i=document.querySelector('input'),l=document.createElement('li');l.textContent=new Date().toLocaleDateString([],{month:'short',day:'numeric'})+': '+i.value;document.querySelector('ul').prepend(l);i.value='';i.focus()}")
    if (/count|tally|water|habit|score/.test(t)) return make(/water/.test(t) ? 'Water Counter' : 'Counter', 'Tap to count.', `<div class="big" id="n">0</div>${start}<button id="a">Add one</button><button class="q" id="b">Take one back</button><button class="q" id="r">Reset</button></div>`,
      "let n=0;const q=x=>document.getElementById(x),d=()=>q('n').textContent=n;q('a').onclick=()=>{n++;d()};q('b').onclick=()=>{n=Math.max(0,n-1);d()};q('r').onclick=()=>{n=0;d()}")
    if (/list|to-?do|shopping|checklist|packing/.test(t)) return make(/shop/.test(t) ? 'Shopping List' : /pack/.test(t) ? 'Packing List' : 'Checklist', 'Tap an item to cross it off.', '<form class="row"><input aria-label="New item" placeholder="Add an item" required><button>Add</button></form><ul></ul>',
      "document.querySelector('form').onsubmit=e=>{e.preventDefault();const i=document.querySelector('input'),l=document.createElement('li');l.textContent=i.value;l.onclick=()=>l.classList.toggle('d');document.querySelector('ul').append(l);i.value='';i.focus()}")
    if (/dice|random|pick|coin|decid/.test(t)) return make('Decider', 'Can’t choose? Roll or flip.', `<div class="big" id="o">?</div>${start}<button id="d">Roll a die</button><button class="q" id="c">Flip a coin</button></div>`,
      "const o=document.getElementById('o'),r=n=>Math.floor(Math.random()*n);document.getElementById('d').onclick=()=>o.textContent=r(6)+1;document.getElementById('c').onclick=()=>o.textContent=r(2)?'Heads':'Tails'")
    if (/tip|split|bill/.test(t)) return make('Bill Splitter', 'Splits a bill, tip included.', '<div class="row"><input id="a" type="number" min="0" placeholder="Bill" aria-label="Bill"><input id="p" type="number" min="1" value="2" aria-label="People"><input id="t" type="number" min="0" value="15" aria-label="Tip in percent"></div><div class="big" id="o">0.00</div><p>each, for the bill, the number of people and the tip in percent above</p>',
      "const q=x=>document.getElementById(x),d=()=>q('o').textContent=((+q('a').value||0)*(1+(+q('t').value||0)/100)/Math.max(1,+q('p').value||1)).toFixed(2);['a','p','t'].forEach(x=>q(x).oninput=d)")
    throw notHere('The demo can build a timer, a counter, a checklist, a daily log, a decider or a bill splitter. Your own Luna writes any small app you describe.')
  }

  const barcodes = async blob => {
    if (!('BarcodeDetector' in window)) throw notHere('This browser can’t read barcodes from a photo. Type the number instead.')
    const found = await new BarcodeDetector().detect(await createImageBitmap(blob)).catch(() => [])
    if (!found.length) throw new Fail(422, 'no_barcode', 'No barcode found. Hold it flat and closer.')
    return found[0]
  }

  // ── Routes ──
  const routes = []
  const on = (method, path, handler) => routes.push([method, new RegExp(`^${path.replace(/:(\w+)/g, '(?<$1>[^/]+)')}/?$`), handler])
  const empty = () => new Response(null, { status: 204 })
  const ok = { status: 'ok' }

  on('GET', '/api/settings/setup', () => ({ ready: true, provider: db.settings.llm_provider, ollama_available: true, managed_local_models: false, download_model: 'qwen2.5:3b' }))
  on('GET', '/api/settings', settingsView)
  on('PUT', '/api/settings', ({ body }) => putSettings(body))

  on('GET', '/api/chat/context', () => ({ active_conversation_id: db.activeConversation }))
  on('POST', '/api/chat/context', ({ body }) => { db.activeConversation = body.active_conversation_id ?? null; save(); return { active_conversation_id: db.activeConversation } })
  on('GET', '/api/chat/conversations', ({ query }) => db.conversations.filter(c => !c.temporary && c.messages.length).sort((a, b) => b.pinned - a.pinned || b.updated - a.updated).slice(0, +query.get('limit') || 20).map(({ id, title, pinned }) => ({ id, title, pinned })))
  on('GET', '/api/chat/conversations/:id', ({ p }) => { const { id, title, pinned, messages } = find(db.conversations, p.id, 'chat'); return { id, title, pinned, messages } })
  on('PATCH', '/api/chat/conversations/:id', ({ p, body }) => { const c = find(db.conversations, p.id, 'chat'); if (body.title !== undefined) c.title = String(body.title).slice(0, 120); if (body.pinned !== undefined) c.pinned = Boolean(body.pinned); save(); return { id: c.id, title: c.title, pinned: c.pinned } })
  on('DELETE', '/api/chat/conversations/:id', ({ p }) => { drop(db.conversations, p.id); if (String(db.activeConversation) === p.id) { db.activeConversation = null; save() } return ok })
  on('GET', '/api/chat/activity', ({ query }) => { const k = `${query.get('year')}-${pad(query.get('month'))}`; return { days: Object.entries(db.activity).filter(([d]) => d.startsWith(k)).map(([d, messages]) => ({ day: +d.slice(8), messages, level: messages > 10 ? 4 : messages > 6 ? 3 : messages > 3 ? 2 : 1 })) } })
  on('POST', '/api/chat/stream', ({ body }) => chatStream(body))
  on('POST', '/api/chat/confirm/:id', ({ p, body }) => { if (!confirmations.answer(p.id, Boolean(body.approved))) throw new Fail(404, 'not_found', 'That question isn’t open any more.'); return ok })

  on('GET', '/api/hud/glance', async () => {
    const wx = await weather(db.settings.weather_city || 'San Francisco').catch(() => null)
    const f = wx && (wx.units === 'C' ? wx.now.temp * 9 / 5 + 32 : wx.now.temp)
    return { weather: wx && { temp_f: Math.round(f), condition: wx.now.condition, city: wx.city }, mail: { count: db.plugins.gmail?.connected ? db.mail.length : 0, items: db.plugins.gmail?.connected ? db.mail.map(({ title, detail }) => ({ title, detail })) : [] }, sources: { gmail: { status: db.plugins.gmail?.connected ? 'ok' : 'off' } } }
  })
  on('GET', '/api/calendar/month', ({ query }) => { const k = `${query.get('year')}-${pad(query.get('month'))}`; return { items: db.events.filter(e => e.start.startsWith(k)), google: 'ok' } })
  on('GET', '/api/calendar/tasks', ({ query }) => query.get('completed') === 'true' ? db.tasks.filter(t => t.completed) : openTasks())
  on('PATCH', '/api/calendar/tasks/:id/complete', ({ p }) => completeTask(p.id))
  on('GET', '/api/tasks/google', () => { throw new Fail(400, 'not_configured', 'Google Tasks isn’t connected in the demo.') })
  const given = new Set()
  on('GET', '/api/system/proactive', () => ({ messages: openTasks().filter(t => { const left = t.due_date ? new Date(t.due_date) - Date.now() : NaN, key = `${t.id}${t.due_date}`; return left <= 0 && left > -6e4 * 5 && !given.has(key) && given.add(key) }).map(t => `Reminder: ${t.title}`) }))

  on('GET', '/api/tasks', () => ({ tasks: [...openTasks(), ...db.tasks.filter(t => t.completed).sort((a, b) => b.completed_at.localeCompare(a.completed_at))], lists: [...new Set(db.tasks.map(t => t.list_name).filter(Boolean))].sort(), completed_total: db.tasks.filter(t => t.completed).length }))
  on('POST', '/api/tasks', ({ body }) => addTask(body))
  on('DELETE', '/api/tasks/completed', () => { const n = db.tasks.length; db.tasks = db.tasks.filter(t => !t.completed); save(); return { removed: n - db.tasks.length } })
  on('PATCH', '/api/tasks/:id', ({ p, body }) => { const { completed, ...rest } = body, t = find(db.tasks, p.id, 'task'); Object.assign(t, rest); if ('list_name' in rest) t.list_name = rest.list_name?.replace(/^#/, '').trim() || null; if (completed !== undefined) completeTask(p.id, completed); save(); return t })
  on('DELETE', '/api/tasks/:id', ({ p }) => { drop(db.tasks, p.id); return empty() })
  on('GET', '/api/projects', () => ({ projects: db.projects }))
  on('POST', '/api/projects', ({ body }) => { const x = { id: `p${newId()}`, title: body.title, deadline: body.deadline || null, archived: false, rev: 0, icon: 'layers', milestones: [] }; db.projects.push(x); save(); return x })
  on('POST', '/api/projects/import', () => { throw notHere('Importing a backup works on your own Luna.') })
  on('PUT', '/api/projects/:id', ({ p, body }) => { const i = db.projects.findIndex(x => x.id === p.id); if (i < 0) throw missing('project'); db.projects[i] = { ...body, id: p.id, rev: (body.rev || 0) + 1 }; save(); return db.projects[i] })
  on('DELETE', '/api/projects/:id', ({ p }) => { drop(db.projects, p.id); return empty() })
  const file = name => getJson(new URL(`../data/${name}`, location.href).href, 600)
  const marks = () => ({ done: db.roadmaps.done, leetcode: { username: db.roadmaps.username, syncedAt: null, error: null } })
  on('GET', '/api/roadmaps', async () => ({ maps: await file('roadmaps.json'), state: marks() }))
  on('GET', '/api/roadmaps/state', marks)
  on('PUT', '/api/roadmaps/leetcode', ({ body }) => { db.roadmaps.username = String(body.username || '').slice(0, 40); save(); return marks() })
  on('POST', '/api/roadmaps/leetcode/sync', marks)
  on('POST', '/api/roadmaps/leetcode/import', ({ body }) => { const d = db.roadmaps.done.neetcode, n = d.length; d.push(...body.solved.filter(s => !d.includes(s))); save(); return { added: d.length - n, ...marks() } })
  on('PUT', '/api/roadmaps/:map/:item', ({ p, body }) => { const d = (db.roadmaps.done[p.map] || []).filter(x => x !== p.item); if (body.done) d.push(p.item); db.roadmaps.done[p.map] = d; save(); return marks() })

  on('GET', '/api/notes', ({ query }) => ({ notes: findNotes(query.get('q') || '').map(noteView) }))
  on('POST', '/api/notes', ({ body }) => addNote(body))
  on('GET', '/api/notes/:id', ({ p }) => find(db.notes, p.id, 'note'))
  on('PATCH', '/api/notes/:id', ({ p, body }) => { const n = find(db.notes, p.id, 'note'); for (const k of ['title', 'body', 'pinned']) if (body[k] != null) n[k] = body[k]; if (body.title != null || body.body != null) n.updated_at = new Date().toISOString(); save(); return { ...n, ...noteView(n) } })
  on('DELETE', '/api/notes/:id', ({ p }) => { drop(db.notes, p.id); return empty() })

  on('GET', '/api/budget/summary', ({ query }) => budgetSummary(query.get('month')))
  on('POST', '/api/budget/transactions', ({ body }) => addTransaction(body))
  on('PATCH', '/api/budget/transactions/:id', ({ p, body }) => { const t = find(db.budget.transactions, p.id, 'entry'); Object.assign(t, checkTransaction({ ...t, ...body })); save(); return t })
  on('DELETE', '/api/budget/transactions/:id', ({ p }) => { drop(db.budget.transactions, p.id); return empty() })
  const checkCategory = (body, self) => { if (db.budget.categories.some(c => c !== self && c.name.toLowerCase() === body.name.trim().toLowerCase())) throw new Fail(409, 'conflict', 'You already have a category with that name.') }
  on('POST', '/api/budget/categories', ({ body }) => { checkCategory(body); const c = { id: newId(), name: body.name.trim(), icon: body.icon || 'box', limit: Number(body.limit) || 0 }; db.budget.categories.push(c); save(); return c })
  on('PATCH', '/api/budget/categories/:id', ({ p, body }) => { const c = find(db.budget.categories, p.id, 'category'); if (body.name) checkCategory(body, c); Object.assign(c, body); save(); return c })
  on('DELETE', '/api/budget/categories/:id', ({ p }) => { drop(db.budget.categories, p.id); db.budget.transactions.forEach(t => { if (String(t.category_id) === p.id) t.category_id = null }); save(); return empty() })
  on('POST', '/api/budget/receipt', () => { throw notHere('Reading receipts needs the text reader on your own Luna. Add the expense by hand here.') })
  on('GET', '/api/budget/export.csv', ({ query }) => {
    const cell = v => { v = String(v ?? ''); if (/^[=+\-@]/.test(v)) v = `'${v}`; return /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v }
    const name = id => db.budget.categories.find(c => c.id === id)?.name || ''
    return new Response(['Date,Type,Description,Category,Amount', ...budgetSummary(query.get('month')).transactions.map(t => [t.date, t.kind, t.description, name(t.category_id), t.amount.toFixed(2)].map(cell).join(','))].join('\r\n'), { headers: { 'Content-Type': 'text/csv' } })
  })

  on('GET', '/api/news', async ({ query }) => { try { return await news(query.get('category') || 'top') } catch (error) { console.warn('[demo] news', error); throw new Fail(502, 'upstream', 'The news feeds didn’t answer. Try again in a minute.') } })

  on('POST', '/api/meetings', () => { const m = { id: `m${newId()}`, title: 'Meeting', status: 'recording', started: Date.now(), heard: '', progress: 0 }; db.meetings[m.id] = m; window.lunaDemoSpeech.taken(); save(); return m })
  const meeting = id => db.meetings[id] || (() => { throw missing('meeting') })()
  on('PUT', '/api/meetings/:id/audio', ({ p }) => { const m = meeting(p.id); m.duration_s = Math.round((Date.now() - m.started) / 1000); return ok })
  on('POST', '/api/meetings/:id/finish', ({ p }) => { const m = meeting(p.id); if (!m.heard) m.heard = window.lunaDemoSpeech.taken(); m.status = 'processing'; m.finished = Date.now(); m.duration_s = Math.round((m.finished - m.started) / 1000); save(); return meetingView(m) })
  on('GET', '/api/meetings', () => ({ meetings: Object.values(db.meetings).map(meetingView) }))
  on('GET', '/api/meetings/:id', ({ p }) => meetingView(meeting(p.id)))

  on('GET', '/api/hud/missions', () => ({ missions: db.missions }))
  on('POST', '/api/hud/missions', ({ body }) => { const m = { id: `mi${newId()}`, goal: String(body.goal || '').trim(), status: 'queued', created: nowS(), steps: [], confirm: null, result: '', error: '' }; if (!m.goal) throw new Fail(422, 'bad_request', 'Say what the mission is.'); db.missions.push(m); save(); setTimeout(() => runMission(m), 600); return m })
  on('POST', '/api/hud/missions/:id/cancel', ({ p }) => { const m = find(db.missions, p.id, 'mission'); m.status = 'cancelled'; missionStops.get(m.id)?.abort(); m.confirm = null; save(); return m })
  on('GET', '/api/hud/lab', () => {
    for (const t of db.lab) if (t.moves && Date.now() > t.moves.at) { Object.assign(t, t.moves.to); t.moves = t.moves.then ? { at: Date.now() + 9000, to: t.moves.then } : null; save() }
    return { self_fix: db.lab, notes: {}, work: db.projects.flatMap(x => x.milestones.flatMap(m => m.tasks.filter(t => t.progress > 0 && t.progress < 100).map(t => ({ source: x.title, title: t.title, url: '', detail: `${t.progress}% done`, blocked: false })))).slice(0, 5), github: [] }
  })
  const REVIEW = { status: 'Ready for review', meaning: 'In the demo no code is written, so this is only how it looks. On your own Luna you’d read the change here and approve it.', waiting_on_you: true, actions: [{ status: 'Approved', label: 'Approve and deploy' }, { status: 'Declined', label: 'Decline' }] }
  on('POST', '/api/hud/lab/request', ({ body }) => { const t = { ref: newId(), subject: body.text, request: true, url: '', status: 'Ready for fix', meaning: 'Waiting for Claude Code to pick it up.', waiting_on_you: false, actions: [], moves: { at: Date.now() + 5000, to: { status: 'Fixing', meaning: 'Working on a copy of Luna and running the tests.' }, then: REVIEW } }; db.lab.push(t); save(); return t })
  on('POST', '/api/hud/lab/:ref/move', ({ p, body }) => { const t = db.lab.find(x => String(x.ref) === p.ref); if (!t) throw missing('request'); Object.assign(t, { waiting_on_you: false, actions: [], moves: null }, body.status === 'Approved' ? { status: 'Deploying', meaning: 'Putting it live.', moves: { at: Date.now() + 6000, to: { status: 'Done', meaning: 'Done.' } } } : { status: body.status, meaning: 'You turned this one down.' }); save(); return t })
  const opened = Date.now()
  on('GET', '/api/hud/systems', () => {
    const wave = (base, size, speed) => base + size * Math.sin(Date.now() / speed)
    const items = ['luna', 'searxng', 'langfuse', 'chroma', 'speech'].map(name => ({ name, level: 'ok', state: 'running', status: 'Sample container' }))
    return { checked: nowS(), pc: { state: 'online', ollama: db.awake ? 'awake' : 'asleep', loaded: db.awake ? [db.settings.ollama_model] : [], note: 'These are sample readings, not your computer.' }, server_note: '',
      server: { cpu: wave(22, 9, 7000), mem: wave(48, 3, 19000), disk: 61, temp_c: wave(52, 4, 13000), internet: navigator.onLine ? 'online' : 'offline', tailscale: { online: 3, total: 4 }, apps: { online: 5, total: 5 }, containers: { counts: { running: 5, total: 5, unhealthy: 0, stopped: 0 }, items }, diagnostics: { overall: 'ok', issues: [] }, security: { overall: 'ok', headline: 'No open problems in this sample' } },
      luna: { revision: 'demo', uptime_s: (Date.now() - opened) / 1000 + 36000, model: 'None (rules only)', missions_running: db.missions.filter(m => m.status === 'running').length, problems_24h: [] } }
  })
  on('POST', '/api/hud/systems/wake-ollama', async () => { await sleep(1500); db.awake = true; save(); return { ok: true, ollama: 'awake' } })

  const activeRecipe = () => db.recipes.find(r => r.status === 'cooking') || null
  on('GET', '/api/hud/recipes', () => ({ recipes: db.recipes, active: activeRecipe() }))
  on('GET', '/api/hud/recipes/active', () => ({ active: activeRecipe() }))
  on('POST', '/api/hud/recipes', async ({ body }) => { await sleep(900); return addRecipe(body.request || '') })
  const recipeRoute = (path, change) => on('POST', `/api/hud/recipes/:id/${path}`, ({ p, body }) => { const r = find(db.recipes, p.id, 'recipe'); change(r, body); r.updated = nowS(); save(); return r })
  recipeRoute('cook', (r, body) => { db.recipes.forEach(x => { if (x.status === 'cooking') { x.status = 'paused'; x.timer = null } }); r.status = 'cooking'; if (body.step) r.step = Math.min(r.steps.length, body.step) - 1 })
  recipeRoute('step', recipeStep)
  recipeRoute('ingredient', (r, body) => { const i = r.ingredients[body.index]; if (i) i.done = !i.done })
  recipeRoute('timer', (r, body) => { if (body.cancel) { r.timer = null; return } const minutes = body.minutes || r.steps[r.step].minutes; if (!minutes) throw new Fail(422, 'bad_request', 'How many minutes?'); r.timer = { ends: nowS() + minutes * 60, minutes, step: r.step } })
  on('DELETE', '/api/hud/recipes/:id', ({ p }) => { drop(db.recipes, p.id); return empty() })

  on('GET', '/api/knowledge', () => { const docs = allDocs(); return { shelves: shelfViews(docs), stats: libStats(docs), recent: docs.sort((a, b) => b.updated - a.updated).slice(0, 12).map(docView) } })
  on('GET', '/api/knowledge/graph', graph)
  on('GET', '/api/knowledge/documents', ({ query }) => ({ documents: allDocs().filter(d => !query.get('shelf') || d.shelf_id === query.get('shelf')).sort((a, b) => b.updated - a.updated).map(docView) }))
  on('POST', '/api/knowledge/documents/text', async ({ body }) => { await sleep(500); return addDocument(body) })
  on('POST', '/api/knowledge/documents/url', async ({ body }) => {
    const m = body.url.match(/^(?:https?:\/\/)?([a-z]+)\.(?:m\.)?wikipedia\.org\/wiki\/([^#?]+)/i)
    if (!m) throw notHere('A web page can’t read other sites, so the demo only saves Wikipedia links. Your own Luna reads any page.')
    const page = Object.values((await getJson(`https://${m[1]}.wikipedia.org/w/api.php?action=query&format=json&origin=*&prop=extracts&explaintext=1&exsectionformat=plain&redirects=1&titles=${m[2]}`)).query.pages)[0]
    if (!page.extract) throw new Fail(404, 'not_found', 'That page has no text.')
    return addDocument({ text: page.extract.replace(/\n+/g, '\n\n').slice(0, 30000), title: page.title, shelf: body.shelf, source_type: 'url', source: body.url, kind: 'web' })
  })
  on('POST', '/api/knowledge/documents/file', async ({ body }) => {
    const documents = [], errors = []
    for (const f of body.getAll('files')) {
      if (TEXT.test(f.name)) documents.push(addDocument({ text: await f.text(), title: f.name.replace(/\.\w+$/, ''), shelf: body.get('shelf'), source: f.name, source_type: 'file', kind: (f.name.match(/\.(\w+)$/) || [])[1]?.toLowerCase() || 'txt' }))
      else errors.push({ file: f.name, message: 'the demo saves text files. Your own Luna also reads PDFs, Office files and pictures.' })
    }
    if (!documents.length) throw new Fail(415, 'unsupported', `${errors[0].file}: ${errors[0].message}`)
    return { documents, errors }
  })
  on('GET', '/api/knowledge/documents/:id', ({ p }) => { const d = allDocs().find(x => x.id === p.id); if (!d) throw missing('document'); return { ...docView(d), text: d.text } })
  on('PATCH', '/api/knowledge/documents/:id', ({ p, body }) => { const d = find(db.documents, p.id, 'document'); if (body.shelf) d.shelf_id = body.shelf; if (body.title) d.title = body.title; save(); return docView(d) })
  on('DELETE', '/api/knowledge/documents/:id', ({ p }) => { drop(db.documents, p.id); return ok })
  on('POST', '/api/knowledge/shelves', ({ body }) => { const name = String(body.name || '').trim().slice(0, 40); if (db.shelves.some(s => s.name.toLowerCase() === name.toLowerCase())) throw new Fail(409, 'conflict', 'You already have a shelf with that name.'); const s = { id: `s${newId()}`, name, kind: 'shelf', description: '', builtin: false }; db.shelves.push(s); save(); return s })
  on('POST', '/api/knowledge/search', ({ body }) => { const hits = searchLibrary(body.query, body.shelf, body.k || 8); return { hits, semantic: false, stats: libStats(allDocs()) } })
  on('POST', '/api/knowledge/reference/search', () => ({ hits: [] }))
  on('PATCH', '/api/knowledge/facts/:id', ({ p, body }) => {
    const f = find(db.facts, p.id, 'memory')
    if (body.content != null) f.content = body.content.trim().replace(/^your\b/i, "User's").replace(/^you\s+(usually |often |always |never |also )?([a-z']+)/i, (_, adv = '', v) => `User ${adv}${{ are: 'is', have: 'has', do: 'does', were: 'was' }[v] || (/s$/.test(v) ? v : `${v}s`)}`)
    if (body.private != null) f.private = body.private
    Object.assign(f, { updated: nowS() }, body.content != null ? { level: 'told', source: 'You told Luna', waiting: null } : {}); save()
    return f
  })
  on('POST', '/api/knowledge/facts/:id/confirm', ({ p }) => { const f = find(db.facts, p.id, 'memory'); Object.assign(f, { level: 'confirmed', waiting: null, review: null, updated: nowS() }); save(); return f })
  on('DELETE', '/api/knowledge/facts/:id', ({ p }) => { drop(db.facts, p.id); return ok })
  on('POST', '/api/knowledge/conversations/:id/forget', ({ p }) => { const gone = db.facts.filter(f => String(f.conversation) === p.id); db.facts = db.facts.filter(f => !gone.includes(f)); save(); return { forgotten: gone.map(f => f.id) } })
  on('GET', '/api/knowledge/memory/health', () => ({ audit: null, selftest: { last: db.selftest || null } }))
  on('POST', '/api/knowledge/memory/selftest', () => { const n = db.facts.filter(f => !f.waiting).length; db.selftest = { at: new Date().toISOString(), passed: n, total: n }; save(); return ok })
  on('GET', '/api/knowledge/memory/export', () => ({ exported: new Date().toISOString(), memories: db.facts }))

  const moodState = () => ({ current_mood: db.moods[0].mood, mood_intensity: db.moods[0].intensity, energy_level: db.moods[0].energy })
  on('GET', '/api/memory/personality', moodState)
  on('GET', '/api/memory/mood', () => ({ state: moodState(), time_mood: 'warm', events: db.moods }))
  on('POST', '/api/memory/mood/:id/felt', ({ p, body }) => { const e = find(db.moods, p.id, 'mood'); e.felt = body.felt; save(); return e })

  const plugin = id => window.lunaDemoPlugins.find(x => x.id === id) || (() => { throw missing('plugin') })()
  const changePlugin = (id, change) => { const x = plugin(id); db.plugins[id] = { ...db.plugins[id], ...change }; save(); return pluginView(x) }
  on('GET', '/api/plugins', () => window.lunaDemoPlugins.map(pluginView))
  on('PUT', '/api/plugins/:id/installation', ({ p }) => changePlugin(p.id, { installed: true }))
  on('DELETE', '/api/plugins/:id/installation', ({ p }) => changePlugin(p.id, { installed: false, connected: false, account: '' }))
  on('PUT', '/api/plugins/:id/connection', ({ p, body }) => { if (String(body.credential || '').trim().toLowerCase() !== 'demo') throw new Fail(400, '', 'The demo doesn’t take real keys, and nothing you typed was kept. Type “demo” to see it connected.'); return changePlugin(p.id, { connected: true, account: 'demo account' }) })
  on('DELETE', '/api/plugins/:id/connection', ({ p }) => changePlugin(p.id, { connected: false, account: '' }))
  on('PUT', '/api/plugins/:id/permission', ({ p, body }) => changePlugin(p.id, { permission: body.permission }))
  on('GET', '/api/skills/installed', async () => ({ skills: (await file('skills.json')).filter(s => !(db.removedSkills || []).includes(s.id)) }))
  on('GET', '/api/skills/pickable', async () => ({ skills: [{ id: 'store-prices', name: 'Compare store prices', description: 'Walmart, Costco, Target, Sam’s Club and Safeway', placeholder: 'Which product? e.g. Tide Pods 81 count', ready: true, icons: [] },
    ...(await file('skills.json')).filter(s => s.pickable).map(s => ({ id: s.id, name: s.name, description: s.description, placeholder: `${s.name}: what should I look up?`, ready: true }))] }))
  on('DELETE', '/api/skills/:id', () => { throw new Fail(400, '', 'Built-in skills can’t be removed.') })

  const appView = ({ html, ...a }) => a
  const saveApp = ({ metadata, html }) => { const a = { ...metadata, html }; db.apps = [...db.apps.filter(x => x.id !== a.id), a]; save(); return appView(a) }
  on('GET', '/api/apps', () => db.apps.map(appView))
  on('POST', '/api/apps/draft', async ({ body }) => { await sleep(1400); return draftApp(body.description || '') })
  on('POST', '/api/apps', ({ body }) => saveApp(body))
  on('POST', '/api/apps/import', () => { throw notHere('Importing an app ZIP works on your own Luna.') })
  on('GET', '/api/apps/template/starter', () => { throw notHere('The starter download works on your own Luna.') })
  on('GET', '/api/apps/:id/content', ({ p }) => ({ html: find(db.apps, p.id, 'app').html }))
  on('DELETE', '/api/apps/:id', ({ p }) => { drop(db.apps, p.id); return empty() })

  const matching = (list, q, name) => list.filter(x => !q || name(x).toLowerCase().includes(q.toLowerCase()))
  on('GET', '/api/library/uploads', ({ query }) => ({ items: matching(db.uploads, query.get('q'), x => x.filename).map(fileView), truncated: false }))
  on('GET', '/api/library/created', ({ query }) => ({ items: matching(db.created, query.get('q'), x => x.path).map(({ text, ...x }) => ({ ...x, size_bytes: new Blob([text]).size })), truncated: false }))
  on('GET', '/api/library/created/raw', ({ query }) => { const x = db.created.find(c => c.path === query.get('path')); if (!x) throw missing('file'); return new Response(x.text, { headers: { 'Content-Type': 'text/plain; charset=utf-8' } }) })
  on('POST', '/api/files', async ({ body }) => fileView(await addFile(body.get('file'), Number(body.get('conversation_id')) || null)))
  on('GET', '/api/files/:id/raw', ({ p }) => { const blob = rawFile(p.id); return new Response(blob, { headers: { 'Content-Type': blob.type || 'application/octet-stream' } }) })
  on('DELETE', '/api/files/:id', ({ p }) => { drop(db.uploads, p.id); blobs.delete(p.id); return ok })

  on('POST', '/api/voice/transcribe', async () => {
    const text = await window.lunaDemoSpeech.heard()
    if (text === null) return new Response(JSON.stringify({ error: 'This browser can’t turn speech into text here. Try Chrome, Edge or Safari, or type instead.' }), { status: 503 })
    return { text }
  })
  on('POST', '/api/voice/speak', ({ body }) => new Response(window.lunaDemoSpeech.speechFor(String(body.text || '')), { headers: { 'Content-Type': 'audio/wav' } }))
  on('POST', '/api/engine/client-event', () => ok)

  on('GET', '/api/spotify/status', () => (db.plugins.spotify?.connected ? { connected: true, current: track() } : { connected: false, current: null }))
  on('POST', '/api/spotify/:act', ({ p }) => music(p.act))
  on('GET', '/api/deskspace/live', () => ({ error: 'Live channels play on your own Luna.' }))

  const DEVICES = [{ id: 'self', name: 'This demo', os: 'linux', is_self: true, controllable: true, luna: true, host: 'demo' }, { id: 'studio', name: 'Studio PC', os: 'windows', controllable: true, luna: true, host: 'studio' }, { id: 'phone', name: 'Alex’s phone', os: 'iOS', controllable: false, luna: false, host: 'phone', reason: 'Phones can’t run Luna tasks' }]
  on('GET', '/api/remote/devices', () => ({ devices: DEVICES, tailscale: '' }))
  on('POST', '/api/remote/devices/:id/task', ({ p, body }) => sse(async (send, signal) => {
    if (p.id === 'self') { await converse(send, signal, body.message); return send({ type: 'done' }) }
    await sleep(700)
    const yes = await runner({ ask: e => send({ type: 'confirmation_required', ...e }), answered: e => send({ type: 'confirmation_resolved', ...e }) }, signal).confirm('desktop_agent', `Let Studio PC do this? “${body.message}”`)
    await sleep(700)
    send({ type: 'message_part', content: yes ? 'Studio PC is a made-up computer, so nothing was opened. With Luna on two of your own computers, this one would do the task now and tell you how it went.' : 'Okay, I left it alone.' })
    send({ type: 'done' })
  }))
  on('POST', '/api/remote/devices/:id/confirm/:q', ({ p, body }) => { confirmations.answer(p.q, Boolean(body.approved)); return ok })

  on('POST', '/api/shopping/barcode/decode', async ({ body }) => { const c = await barcodes([...body.values()].find(v => v instanceof Blob)); return { code: c.rawValue, format: c.format } })
  on('GET', '/api/shopping/barcode/:code', async ({ p }) => {
    let r
    try { r = await getJson(`https://world.openfoodfacts.org/api/v2/product/${encodeURIComponent(p.code)}.json?fields=product_name,brands,quantity,image_front_url`, 60) } catch (error) { if (!/404/.test(error.message)) throw new Fail(502, 'upstream', 'The product database didn’t answer. Type the product name instead.') }
    const x = r?.product
    if (!x?.product_name) throw new Fail(404, 'not_found', 'This barcode isn’t in Open Food Facts. Type the product name to compare prices.')
    return { code: p.code, title: x.product_name, name: [x.brands?.split(',')[0], x.product_name, x.quantity].filter(Boolean).join(' '), brand: x.brands?.split(',')[0] || '', size: x.quantity || '', image: x.image_front_url || '', source: 'Open Food Facts' }
  })

  // Camera page: objects and the body are found in the page (vision.mjs); faces and room memory need Luna's server.
  const presence = { present: false, since: null, last_left: null, recent: [] }
  const presenceView = () => ({ ...presence, here_seconds: presence.present ? (Date.now() - Date.parse(presence.since)) / 1000 : 0, recent: presence.recent.map(s => ({ ...s, seconds: ((s.end ? Date.parse(s.end) : Date.now()) - Date.parse(s.start)) / 1000 })) })
  const seen = { objects: [], metrics: {} }
  const body = { state: null, since: null }
  on('POST', '/api/vision/detect', async ({ body }) => {
    const r = await (await import('/demo-app/demo/vision.mjs')).detect(body.get('frame'))
    const old = seen.metrics.detect, n = (old?.count || 0) + 1
    seen.metrics.detect = { last_ms: r.elapsed_ms, avg_ms: ((old?.avg_ms || 0) * (n - 1) + r.elapsed_ms) / n, count: n, last_at: new Date().toISOString() }
    for (const o of r.objects) { const at = seen.objects.find(x => x.label === o.label); if (at) { at.seen++; at.last_seen = new Date().toISOString() } else seen.objects.push({ label: o.label, where: 'in view', seen: 1, last_seen: new Date().toISOString() }) }
    return r
  })
  on('POST', '/api/vision/faces', () => { const e = notHere('Recognising people runs on your own Luna.'); e.code = 'not_configured'; throw e })
  on('GET', '/api/vision/people', () => ({ people: [] }))
  on('POST', '/api/vision/verify', () => ({ checked: null }))
  on('POST', '/api/vision/camera', () => ok)
  on('GET', '/api/vision/body', () => ({ ...body, minutes: {} }))
  on('POST', '/api/vision/body', ({ body: b }) => { const state = b.landmarks ? 'present' : 'away', events = body.state && state !== body.state ? [{ kind: 'state', from: body.state, to: state }] : []; if (state !== body.state) Object.assign(body, { state, since: new Date().toISOString() }); return { ...body, events } })
  on('GET', '/api/vision/scene', () => ({ objects: [], events: [] }))
  on('POST', '/api/vision/awareness', () => ({ nudges: [] }))
  on('POST', '/api/vision/away', () => ({ activity: null }))
  on('GET', '/api/vision/presence', presenceView)
  on('POST', '/api/vision/presence', ({ body: b }) => { const at = new Date().toISOString(); if (b.event === 'arrive' && !presence.present) { Object.assign(presence, { present: true, since: at }); presence.recent.push({ start: at, end: null }) } else if (b.event === 'leave' && presence.present) { Object.assign(presence, { present: false, last_left: at }); presence.recent.at(-1).end = at } return presenceView() })
  on('GET', '/api/vision/pc', () => ({ call: false }))
  on('GET', '/api/vision/heatmap', () => { const grid = Array.from({ length: 9 }, () => Array(16).fill(0)); return { width: 16, height: 9, samples: 0, time: grid, motion: grid, dwell: grid, presence: grid } })
  on('GET', '/api/vision/day', () => ({ slots: [], totals: [], tracked_minutes: 0 }))
  on('GET', '/api/vision/stats', () => ({ owner: '', metrics: seen.metrics, files: {}, models: [{ name: 'EfficientDet Lite0', role: 'Finds objects', where: 'This browser', metric: 'detect' }, { name: 'MediaPipe Pose', role: 'Follows your body', where: 'This browser', metric: 'pose' }],
    memory: { body: { minutes: {} }, body_now: body, body_events: [], people: [], face_views: [], tracks: [], presence: presenceView(), awareness_last: {}, media: null, room: { objects: seen.objects, events: [], on_probation: 0 } } }))
  on('GET', '/api/vision/scene3d', () => ({ error: 'The 3D room is built on your own Luna’s graphics card.' }))
  on('POST', '/api/vision/scene3d/reset', () => ok)

  // ── fetch, XMLHttpRequest and links ──
  const isApi = url => { try { const u = new URL(url, location.href); return u.origin === location.origin && u.pathname.startsWith('/api/') && !u.pathname.startsWith('/api/vision/assets') ? u : null } catch { return null } }
  async function respond(url, method, rawBody) {
    let body = rawBody
    if (typeof rawBody === 'string') { try { body = JSON.parse(rawBody) } catch { body = {} } }
    try {
      for (const [verb, path, handler] of routes) {
        const m = verb === method && url.pathname.match(path)
        if (!m) continue
        const p = Object.fromEntries(Object.entries(m.groups || {}).map(([k, v]) => [k, decodeURIComponent(v)]))
        const result = await handler({ p, query: url.searchParams, body: body ?? {} })
        return result instanceof Response ? result : new Response(JSON.stringify(result), { headers: { 'Content-Type': 'application/json' } })
      }
      console.warn('[demo] no route', method, url.pathname)
      throw new Fail(404, 'not_in_demo', 'This part works on your own Luna, not in the demo.')
    } catch (error) {
      if (!(error instanceof Fail)) console.error('[demo]', method, url.pathname, error)
      const status = error.status || 500, message = error instanceof Fail ? error.message : 'Something went wrong in the demo. Try again.'
      // Settings, plugins and apps read a plain string; the rest read {kind, message}.
      const detail = /^\/api\/(?:settings|plugins|skills|apps|files)/.test(url.pathname) ? message : { kind: error.kind || 'error', message }
      return new Response(JSON.stringify({ detail, error: message, code: error.code || error.kind }), { status, headers: { 'Content-Type': 'application/json' } })
    }
  }
  window.fetch = async (input, init = {}) => {
    const request = input instanceof Request ? input : null, url = isApi(request ? request.url : input)
    if (!url) return nativeFetch(input, init)
    if (init.signal?.aborted) throw new DOMException('Aborted', 'AbortError')
    const answer = respond(url, (init.method || request?.method || 'GET').toUpperCase(), init.body ?? (request ? await request.text() : undefined))
    if (!init.signal) return answer
    return Promise.race([answer, new Promise((_, reject) => init.signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true }))])
  }

  const xhr = XMLHttpRequest.prototype, { open, send, setRequestHeader, abort } = xhr
  xhr.open = function (method, url, ...rest) { this.demo = isApi(url) && { url: isApi(url), method: method.toUpperCase() }; return this.demo ? undefined : open.call(this, method, url, ...rest) }
  xhr.setRequestHeader = function (...args) { return this.demo ? undefined : setRequestHeader.apply(this, args) }
  xhr.abort = function () { if (!this.demo) return abort.call(this); this.demo.over = true; this.onabort?.() }
  xhr.send = function (body) {
    if (!this.demo) return send.call(this, body)
    const call = this.demo
    respond(call.url, call.method, body).then(async response => {
      const text = await response.text()
      await sleep(250)
      if (call.over) return
      Object.defineProperties(this, { status: { value: response.status }, responseText: { value: text }, readyState: { value: 4 } })
      this.onload?.()
    })
  }

  // Files open from a real address in Luna; here they're blobs in the page.
  const realOpen = window.open.bind(window)
  window.open = (url, ...rest) => {
    const api = url && isApi(url)
    if (!api) return realOpen(url, ...rest)
    const tab = realOpen('', '_blank')
    respond(api, 'GET').then(async r => { if (!r.ok) return tab?.close(); const link = URL.createObjectURL(await r.blob()); if (tab) tab.location = link }).catch(() => tab?.close())
    return tab
  }
  document.addEventListener('click', event => {
    const link = event.target.closest?.('a[href]'), url = link && isApi(link.href)
    if (!url) return
    event.preventDefault()
    const id = { '/api/spotify/oauth/start': 'spotify', '/api/integrations/workspace/google/oauth/start': 'gmail' }[url.pathname]
    if (id) { changePlugin(id, { connected: true, account: 'demo account' }); setTimeout(() => window.dispatchEvent(new Event('focus')), 300) } else window.open(url.href)
  }, true)

  // Another tab changed the demo: use its data rather than overwrite it.
  window.addEventListener('storage', event => { if (event.key === KEY && event.newValue) { try { db = JSON.parse(event.newValue) } catch { /* keep ours */ } } })
})()
