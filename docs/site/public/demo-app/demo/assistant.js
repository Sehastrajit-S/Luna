// Luna's side of the conversation in the demo. There's no language model here: a set of rules reads what you ask,
// does it for real on the demo's data (tasks, calendar, notes, budget, memory, library), and looks things up on
// free public services. What it can't do, it says.
'use strict'

window.lunaDemoAssistant = (() => {
  const DAYS = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday']
  const MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december']
  const REPO = 'https://github.com/Sehastrajit-S/Luna'
  const marker = (name, data) => `<!--luna-${name}:${JSON.stringify(data).replace(/--/g, '-\\u002d')}-->`
  const suggest = (...items) => `\n\n${marker('suggest', items.map(i => (Array.isArray(i) ? { label: i[0], message: i[1] } : { label: i, message: i })))}`
  const cap = s => s.charAt(0).toUpperCase() + s.slice(1)
  const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`
  const money = n => `$${Number(n).toLocaleString('en-US', { minimumFractionDigits: n % 1 ? 2 : 0, maximumFractionDigits: 2 })}`
  const clock = d => d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  const sameDay = (a, b) => a.toDateString() === b.toDateString()
  const dayName = d => {
    const t = new Date(), m = new Date(Date.now() + 86400000)
    return sameDay(d, t) ? 'today' : sameDay(d, m) ? 'tomorrow' : d.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' })
  }
  const clean = s => s.replace(/\s+/g, ' ').replace(/^[\s,.:;-]+|[\s,.:;!?-]+$/g, '').trim()

  // "tomorrow at 5pm", "in 20 minutes", "next Friday", "on March 3" → the time, and the text without it.
  function readWhen(text) {
    let rest = ` ${text} `, date = null, timed = false
    const take = (re, fn) => { const m = rest.match(re); if (!m) return false; if (fn(m) === false) return false; rest = rest.replace(m[0], ' '); return true }
    const base = () => (date ??= new Date())
    take(/\s(?:in|for)\s+(\d+|an?|half an)\s*(min(?:ute)?s?|h(?:ou)?rs?|days?|weeks?)\b/i, m => {
      const n = /^half/i.test(m[1]) ? 0.5 : /^an?$/i.test(m[1]) ? 1 : +m[1], u = m[2][0].toLowerCase()
      date = new Date(Date.now() + n * { m: 60e3, h: 3600e3, d: 864e5, w: 6048e5 }[u])
      timed = u === 'm' || u === 'h'
    })
    take(/\s(?:by\s+|for\s+)?(?:today|tonight|this evening)\b/i, m => { base(); if (/night|evening/i.test(m[0])) { date.setHours(20, 0, 0, 0); timed = true } })
    take(/\s(?:by\s+|for\s+)?(?:the\s+)?day after tomorrow\b/i, () => { base().setDate(date.getDate() + 2) }) || take(/\s(?:by\s+|for\s+)?tomorrow\b/i, () => { base().setDate(date.getDate() + 1) })
    if (!date) take(/\s(?:(?:on|by|this|next|for)\s+)*(sun|mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?)(?:day)?\b/i, m => {
      const want = DAYS.findIndex(d => d.startsWith(m[1].toLowerCase().slice(0, 3)))
      if (/^(sun|sat|mon|wed)$/i.test(m[1]) && !/on|by|this|next/i.test(m[0])) return false
      base().setDate(date.getDate() + ((want - date.getDay() + 7) % 7 || 7))
    })
    if (!date) take(new RegExp(`\\s(?:on\\s+|by\\s+)?(?:(${MONTHS.map(m => m.slice(0, 3)).join('|')})[a-z]*\\s+(\\d{1,2})|(\\d{1,2})\\s+(${MONTHS.map(m => m.slice(0, 3)).join('|')})[a-z]*)(?:st|nd|rd|th)?\\b`, 'i'), m => {
      const month = MONTHS.findIndex(x => x.startsWith((m[1] || m[4]).toLowerCase())), day = +(m[2] || m[3])
      if (day < 1 || day > 31) return false
      const now = new Date()
      date = new Date(now.getFullYear(), month, day)
      if (date < new Date(now.getFullYear(), now.getMonth(), now.getDate())) date.setFullYear(now.getFullYear() + 1)
    })
    if (!date) take(/\s(?:on|by)\s+the\s+(\d{1,2})(?:st|nd|rd|th)\b/i, m => {
      if (+m[1] < 1 || +m[1] > 31) return false
      const now = new Date()
      date = new Date(now.getFullYear(), now.getMonth() + (+m[1] < now.getDate() ? 1 : 0), +m[1])
    })
    const at = (h, m = 0) => { base().setHours(h, m, 0, 0); timed = true }
    take(/\s(?:at|from|@|by)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?(?=[\s,.!?])/i, m => {
      let h = +m[1]
      if (h > 23) return false
      const p = (m[3] || '').toLowerCase()[0]
      if (p === 'p' && h < 12) h += 12
      else if (p === 'a' && h === 12) h = 0
      else if (!p && h >= 1 && h <= 7) h += 12
      at(h, +(m[2] || 0))
    }) || take(/\s(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b/i, m => { at((+m[1] % 12) + (m[3].toLowerCase() === 'pm' ? 12 : 0), +(m[2] || 0)) })
      || take(/\s(?:at\s+)?(noon|midday|midnight)\b/i, m => at(/night/i.test(m[1]) ? 23 : 12, /night/i.test(m[1]) ? 59 : 0))
      || take(/\s(?:in\s+the\s+)?(morning|afternoon|evening)\b/i, m => at({ m: 9, a: 14, e: 19 }[m[1][0].toLowerCase()]))
    if (date && timed && date < new Date() && !/today|tonight/i.test(text)) date.setDate(date.getDate() + 1)
    if (date && !timed) date.setHours(23, 59, 0, 0)
    return { date, timed, rest: clean(rest) }
  }
  const whenText = (d, timed) => (d ? `${dayName(d)}${timed ? ` at ${clock(d)}` : ''}` : '')

  // Sums: digits and operators only, worked out by a small parser.
  function calculate(source) {
    const s = source.toLowerCase().replace(/(\d),(?=\d{3}\b)/g, '$1').replace(/(\d+(?:\.\d+)?)\s*%\s*of\s*/g, '($1/100)*').replace(/\bplus\b/g, '+').replace(/\bminus\b/g, '-')
      .replace(/\b(?:times|multiplied by)\b|×/g, '*').replace(/\bdivided by\b|÷/g, '/').replace(/\bsquared\b/g, '^2').replace(/(\d)\s*x\s*(?=\d)/g, '$1*').replace(/\s+/g, '')
    if (!/^[\d.+\-*/^()%]+$/.test(s) || !/\d[+\-*/^%]/.test(s) || s.length > 80) return null
    let i = 0
    const atom = () => {
      if (s[i] === '-') { i++; return -atom() }
      if (s[i] === '(') { i++; const v = sum(); if (s[i++] !== ')') throw 0; return v }
      const m = s.slice(i).match(/^\d*\.?\d+/)
      if (!m) throw 0
      i += m[0].length
      if (s[i] === '%' && !/[\d(]/.test(s[i + 1] || '')) { i++; return +m[0] / 100 }
      return +m[0]
    }
    const power = () => { const v = atom(); if (s[i] !== '^') return v; i++; return v ** power() }
    const product = () => { let v = power(); while ('*/%'.includes(s[i] || ' ')) { const op = s[i++], w = power(); v = op === '*' ? v * w : op === '/' ? v / w : v % w } return v }
    const sum = () => { let v = product(); while ('+-'.includes(s[i] || ' ')) { const op = s[i++], w = product(); v = op === '+' ? v + w : v - w } return v }
    try { const v = sum(); return i === s.length && Number.isFinite(v) ? +v.toPrecision(12) : null } catch { return null }
  }
  const UNITS = { km: ['m', 1000], m: ['m', 1], cm: ['m', 0.01], mm: ['m', 0.001], mile: ['m', 1609.344], yard: ['m', 0.9144], foot: ['m', 0.3048], inch: ['m', 0.0254],
    kg: ['g', 1000], g: ['g', 1], lb: ['g', 453.59237], oz: ['g', 28.349523], l: ['l', 1], ml: ['l', 0.001], cup: ['l', 0.2365882], gallon: ['l', 3.785412] }
  const unitName = u => {
    u = u.toLowerCase().replace(/\.$/, '')
    const known = { kilometers: 'km', kilometres: 'km', kilometer: 'km', kilometre: 'km', meters: 'm', metres: 'm', meter: 'm', metre: 'm', centimeters: 'cm', centimetres: 'cm', miles: 'mile', mi: 'mile', yards: 'yard', feet: 'foot', ft: 'foot', inches: 'inch',
      kilograms: 'kg', kilos: 'kg', kilo: 'kg', grams: 'g', gram: 'g', pounds: 'lb', pound: 'lb', lbs: 'lb', ounces: 'oz', ounce: 'oz', liters: 'l', litres: 'l', liter: 'l', litre: 'l', cups: 'cup', gallons: 'gallon',
      celsius: 'c', '°c': 'c', fahrenheit: 'f', '°f': 'f' }
    return known[u] || u
  }
  function convert(text) {
    const m = text.match(/(-?\d+(?:\.\d+)?)\s*(°?[a-z]+)\s+(?:to|in|into|as)\s+(°?[a-z]+)\s*\??$/i)
    if (!m) return null
    const n = +m[1], a = unitName(m[2]), b = unitName(m[3])
    if (a === 'c' && b === 'f') return `${n} °C is **${+(n * 9 / 5 + 32).toFixed(1)} °F**.`
    if (a === 'f' && b === 'c') return `${n} °F is **${+((n - 32) * 5 / 9).toFixed(1)} °C**.`
    if (!UNITS[a] || !UNITS[b] || UNITS[a][0] !== UNITS[b][0]) return null
    return `${n} ${m[2]} is **${+(n * UNITS[a][1] / UNITS[b][1]).toPrecision(5)} ${m[3]}**.`
  }

  const CATEGORY_WORDS = [[/grocer|supermarket|weekly shop/, 'Groceries'], [/lunch|dinner|breakfast|brunch|coffee|restaurant|pizza|cafe|café|snack|takeaway|drinks?/, 'Dining'],
    [/taxi|uber|lyft|bus|train|fuel|gas\b|petrol|parking|flight/, 'Transport'], [/rent|mortgage/, 'Housing'], [/electric|internet|phone|water|bill/, 'Bills'],
    [/clothes|shoes|headphones|shirt|book|gift/, 'Shopping'], [/pharmacy|doctor|dentist|gym|medicine/, 'Health'], [/cinema|movie|film|concert|game|ticket/, 'Entertainment']]

  const HELP = `Here’s what works in this demo. Everything you add shows up in the apps.

- **Tasks and calendar**: “Remind me to call Sam tomorrow at 5pm”, “Lunch with Maya on Friday at noon”, “What’s my day like?”
- **Notes and memory**: “Take a note: …”, “Remember that I like green tea”, “What do you know about me?”
- **Money**: “I spent $12 on coffee”, “How’s my budget?”
- **Looking things up**: weather, news, Wikipedia, maps, sums and conversions
- **Your own apps**: “Make me a water counter app”
- **Trips**: “Create an itinerary for Lisbon”
- **Cooking**: “How do I make pancakes?”
- **Files**: attach a text file, CSV or code and ask about it
- **Mail**: “Read my mail”, “Email Maya that the draft looks good” (she asks before sending)`

  async function answer(message, ctx) {
    const { D, files, skill, step, confirm } = ctx
    const db = D.db
    const text = message.trim()
    const t = text.toLowerCase().replace(/[’]/g, "'").replace(/^(?:(?:hey|hi|ok|okay)[\s,]+)?luna[\s,:]+/, '').replace(/^(?:please|can you|could you|would you|can u|i want you to|i need you to)\s+(?:please\s+)?/, '').trim()
    const plain = clean(text.replace(/[’]/g, "'").replace(/^(?:(?:hey|hi|ok|okay)[\s,]+)?luna[\s,:]+/i, '').replace(/^(?:please|can you|could you|would you|can u|i want you to|i need you to)\s+(?:please\s+)?/i, ''))
    const name = db.settings.user_name || 'there'
    let m

    // ── A story from the News app ──
    if ((m = text.match(/News story: “([\s\S]+?)”\n?([^\n]*)\n?([\s\S]*)$/))) {
      const lines = m[3].trim().split('\n'), link = /^https?:/.test(lines.at(-1)) ? lines.pop() : ''
      const site = link ? new URL(link).hostname.replace(/^www\./, '') : ''
      return `**${m[1]}**\n\n${lines.join('\n').trim() || 'The feed only has the headline for this one.'}${link ? `\n\n[Read it at ${site}](${link})` : ''}\n\nThat’s what the feed says. On your own Luna, the model reads the whole article and answers your question from it.`
    }

    // ── Attached files ──
    if (files.length) return aboutFiles(files, t, step)

    // ── A skill picked from the + menu ──
    if (skill === 'store-prices') return prices(plain, step)
    if (skill === 'news-search') return newsAbout(plain, D, step)
    if (skill === 'paper-search') return papers(plain, step)
    if (skill) {
      const found = await wiki(plain, D, step)
      return `${found || `I couldn’t find anything on “${plain}”.`}\n\nThe demo looks this up on Wikipedia. On your own Luna, this skill searches the web and reads the pages it finds.`
    }

    // ── Small talk ──
    if (/^(?:hi|hello|hey|yo|good (?:morning|afternoon|evening)|sup|hiya)\b[\s!.a-z]{0,12}$/.test(t)) {
      const open = db.tasks.filter(x => !x.completed && x.due_date && sameDay(new Date(x.due_date), new Date())).length
      return `Hi ${name}. ${open ? `You have ${plural(open, 'task')} due today.` : 'Nothing is due today.'} What can I do for you?${suggest(['My day', 'What’s my day like?'], ['Weather', 'What’s the weather?'], ['What can you do?', 'What can you do?'])}`
    }
    if (/^(?:thanks|thank you|thx|cheers|nice one|great job)\b/.test(t)) { D.feel('happy', 'thanks', 0.7); return 'You’re welcome.' }
    if (/^(?:that'?s wrong|no,? that'?s not|you'?re wrong|wrong)\b/.test(t)) { D.feel('thoughtful', 'correction', 0.6); return 'Sorry about that. Tell me what it should be and I’ll fix it.' }
    if (/^(?:help|what can (?:you|u|i) (?:do|ask|try)|what do you do|how does this work|show me what you can do)\b/.test(t)) return HELP + suggest(['My day', 'What’s my day like?'], ['Add a reminder', 'Remind me to call Sam tomorrow at 5pm'], ['Budget', 'How’s my budget?'], ['Pancakes', 'How do I make pancakes?'])
    if (/^(?:who|what) are you\b|^are you (?:real|an? (?:ai|bot|human)|chatgpt|claude)|\bis this (?:a demo|real)\b|what model/.test(t)) {
      return `I’m Luna, an open-source assistant you run yourself. This is a **demo in your browser**: the screens and the data work for real, but there’s no language model behind me here, so I follow rules and only know a set of things.\n\nInstalled on your computer, I run on a local model or the cloud model you choose. [Get Luna](https://www.luna-ai-engine.com/downloads) or [read the code](${REPO}).`
    }
    if (/\b(?:i(?:'m| am| feel)|feeling)\s+(?:so |really |very |a bit |kind of )?(?:sad|down|tired|stressed|anxious|overwhelmed|exhausted|lonely|upset)\b/.test(t)) {
      D.feel('concerned', 'words', 0.65, { feeling: 'low', words: [t.match(/sad|down|tired|stressed|anxious|overwhelmed|exhausted|lonely|upset/)[0]] })
      return 'I’m sorry, that sounds heavy. Want me to look at today and see what can move to another day?' + suggest(['Yes, show my day', 'What’s my day like?'])
    }
    if (/\b(?:i(?:'m| am| feel)|feeling)\s+(?:so |really |very )?(?:happy|great|excited|good|amazing)\b/.test(t)) {
      D.feel('happy', 'words', 0.8, { feeling: 'happy', words: [t.match(/happy|great|excited|good|amazing/)[0]] })
      return 'That’s lovely to hear. What happened?'
    }
    if (/\bhow are you\b|\bhow do you feel\b/.test(t)) return `I’m feeling ${db.moods[0].mood}. You can see why on the Mood page, from the bottom of the side bar.`
    if (/\btell me a joke\b|^joke\b/.test(t)) return 'I told my calendar a joke. It said it would get back to me on a later date.'

    // ── Look and settings ──
    if ((m = t.match(/\b(dark|light)\s+(?:mode|theme)\b|\bmake it (dark|light)\b/))) {
      const theme = m[1] || m[2]
      await step('update_settings', { title: `Theme: ${theme}` }, () => D.putSettings({ ui_theme: theme }))
      return `Done. Luna is in ${theme} mode now.`
    }
    if (/\b(?:start|record|begin)\b.*\bmeeting\b|\bmeeting mode\b/.test(t) && !/\bat \d|\btomorrow|\bon \w+day/.test(t)) {
      return `Starting the recording. Tap Stop when you’re done and I’ll write it up.\n\n${marker('widget', { type: 'meeting', action: 'start', at: Date.now() / 1000 })}`
    }

    // ── Time, sums, conversions ──
    if (/^(?:what(?:'s| is) the time|what time is it)(?: now)?\??$/.test(t)) return `It’s **${clock(new Date())}**.`
    if (/^what(?:'s| is)? (?:the date|today'?s date|day is it)|^what day is (?:it|today)/.test(t)) return `It’s **${new Date().toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })}**.`
    const unit = convert(t)
    if (unit) return unit
    const sum = calculate(t.replace(/^(?:what(?:'s| is)|calculate|compute|work out|how much is|solve)\s+/, '').replace(/[?=]+\s*$/, ''))
    if (sum !== null) return `That’s **${sum.toLocaleString('en-US', { maximumFractionDigits: 8 })}**.`

    // ── Mail ──
    if ((m = plain.match(/^(?:(?:send|write)\s+(?:an?\s+)?)?(?:e-?mail|message|mail)\s+(?:to\s+)?([\p{L}][\p{L}.'-]*(?:@[\w.-]+)?)[\s,:]+(?:and\s+(?:say|tell (?:her|him|them))\s+|(?:that|saying|about|to say)\s+)?([\s\S]+)$/iu)) && !/^(?:me|my|the)$/i.test(m[1])) {
      const to = cap(m[1]), body = `${cap(clean(m[2]))}.`
      await step('google_workspace', { request: `Draft to ${to}` }, () => 'Draft ready')
      const yes = await confirm('google_workspace', `Send this email to ${to}? “${body}”`)
      if (!yes) return 'Okay, I didn’t send it.'
      await step('google_workspace', { request: `Send to ${to}` }, () => { db.sent.push({ to, body, at: Date.now() }); D.save(); return 'Sent' })
      return `Sent to ${to}: “${body}”\n\nThis is the demo’s pretend mailbox, so no real email went out.`
    }
    if (/\b(?:e-?mails?|inbox|mail|gmail)\b/.test(t)) {
      const mail = await step('google_workspace', { request: 'Unread mail' }, () => db.mail)
      if (!mail.length) return 'Your inbox is clear.'
      return `You have ${plural(mail.length, 'unread email')}.\n\n${mail.map(x => `- **${x.title}**: ${x.body}`).join('\n')}\n\nMaya’s is the one that needs an answer.${suggest(['Reply to Maya', 'Email Maya that the draft looks good'], ['Add a reminder', 'Remind me to check the launch copy tomorrow at 10am'])}`
    }

    // ── Money ──
    if ((m = t.match(/\b(?:spent|paid|bought)\b[^\d$€£]*[$€£]?\s*(\d+(?:[.,]\d{1,2})?)\s*(?:dollars|bucks|usd|euros?)?\s*(?:on|for|at)?\s*(.*)$/)) || (m = t.match(/^(?:add|log)\s+(?:an?\s+)?(?:expense|purchase)(?:\s+of)?\s*[$€£]?\s*(\d+(?:[.,]\d{1,2})?)\s*(?:dollars)?\s*(?:on|for|at)?\s*(.*)$/))) {
      const amount = +m[1].replace(',', '.'), when = readWhen(m[2]), what = when.rest.replace(/\b(?:yesterday|today)\b/g, '').trim() || (t.match(/bought (?:an?|the|some)?\s*([a-z ]+?)\s+for/) || [])[1] || 'Expense'
      const category = CATEGORY_WORDS.find(([re]) => re.test(what))?.[1] || 'Other'
      const day = new Date(Date.now() - (/\byesterday\b/.test(t) ? 864e5 : 0))
      await step('add_expense', { title: `${money(amount)} · ${what}` }, () => D.addTransaction({ amount, kind: 'expense', description: cap(what), date: D.day(day), category_id: db.budget.categories.find(c => c.name === category)?.id ?? null }))
      const c = D.budgetSummary(D.day(day).slice(0, 7)).categories.find(x => x.name === category)
      const left = c?.limit ? c.limit - c.spent : null
      return `Added **${money(amount)}** for ${what}, under ${category}.${left === null ? '' : left >= 0 ? ` You have ${money(left)} left there this month.` : ` That’s ${money(-left)} over the limit for this month.`}`
    }
    if (/\bbudget\b|\bspen(?:d|t|ding)\b|\bhow much (?:money|have i)\b/.test(t)) {
      const b = await step('budget_summary', { query: 'This month' }, () => D.budgetSummary(D.day(new Date()).slice(0, 7)))
      const top = [...b.categories].sort((x, y) => y.spent - x.spent).filter(c => c.spent).slice(0, 5)
      const over = b.categories.filter(c => c.limit && c.spent > c.limit)
      return `You’ve spent **${money(b.spent)}** of ${money(b.budget)} this month, so ${b.left >= 0 ? `${money(b.left)} is left` : `you’re ${money(-b.left)} over`}.\n\n| Category | Spent | Limit |\n|---|---|---|\n${top.map(c => `| ${c.name} | ${money(c.spent)} | ${c.limit ? money(c.limit) : 'None'} |`).join('\n')}\n\n${over.length ? `${over.map(c => c.name).join(' and ')} went over the limit.` : 'No category is over its limit.'}`
    }

    // ── Notes ──
    if ((m = plain.match(/^(?:(?:take|make|add|write|create|save)\s+(?:a\s+)?(?:quick\s+)?note|note(?:\s+down)?|jot down)(?:\s+(?:that|about|saying))?\s*[:,-]?\s*([\s\S]+)$/i))) {
      const body = cap(m[1].trim())
      await step('create_note', { title: body.slice(0, 60) }, () => D.addNote({ title: body.length > 48 ? '' : body, body: body.length > 48 ? body : '' }))
      return `Saved to your notes: “${body}”.`
    }
    if (/\b(?:my|show|list|read|find|search)\b.*\bnotes?\b/.test(t)) {
      const about = (t.match(/\bnotes?\s+(?:about|on|for|with)\s+(.+?)\??$/) || [])[1]
      const found = await step('search_notes', { query: about || 'All notes' }, () => D.findNotes(about || ''))
      if (!found.length) return `I didn’t find a note about ${about}.`
      return about ? `**${found[0].title || 'Untitled'}**\n\n${found[0].body}` : `Your latest notes:\n\n${found.slice(0, 6).map(n => `- **${n.title || n.body.split('\n')[0]}**${n.pinned ? ' (pinned)' : ''}`).join('\n')}`
    }

    // ── Memory ──
    if ((m = plain.match(/^(?:remember|don'?t forget)\s+(?!to\b)(?:that\s+)?(.+)$/i)) || (m = plain.match(/^(my (?:name|birthday|favou?rite [\w ]+|dog|cat|wife|husband|partner|sister|brother) (?:is|are|'s) .+)$/i))) {
      const said = clean(m[1])
      await step('remember', { title: said }, () => D.addFact(said))
      return 'Got it, I’ll remember that. You can see or correct it in the Library.'
    }
    if (/\bwhat (?:do|did) (?:you|u) (?:know|remember) about me\b|\bwhat have you learned about me\b/.test(t)) {
      const facts = await step('search_memory', { query: 'You' }, () => db.facts.filter(f => !f.waiting && !f.private))
      return `Here’s what I know about you:\n\n${facts.slice(0, 12).map(f => `- ${D.you(f.content)}`).join('\n')}\n\nOpen the **Library** to correct or forget any of it.`
    }
    if ((m = plain.match(/^forget (?:that |about )?(.+)$/i))) {
      const word = m[1].toLowerCase().match(/[a-z]{4,}/g) || []
      const f = db.facts.find(x => word.some(w => x.content.toLowerCase().includes(w)))
      if (!f) return `I don’t have a memory about ${m[1]}.`
      if (!(await confirm('forget_memory', `Forget this? “${D.you(f.content)}”`))) return 'Okay, I kept it.'
      await step('forget_memory', { title: D.you(f.content) }, () => { db.facts = db.facts.filter(x => x !== f); D.save(); return 'Forgotten' })
      return 'Forgotten.'
    }

    // ── Cooking, music, maps, prices ──
    if ((m = t.match(/\b(?:recipe for|how (?:do|can) (?:i|you) (?:make|cook|bake)|(?:let'?s|want to|help me) (?:cook|make|bake)|^cook|^bake)\s+(?:some |a |an |the )?([a-z ]+)/))) {
      const r = await step('find_recipe', { query: m[1] }, () => D.addRecipe(m[1])).catch(() => null)
      if (!r) return `The demo’s cookbook has ${Object.values(db.cookbook).map(x => x.title.toLowerCase()).join(', ')}. On your own Luna, I find a well-rated recipe on the web.`
      return `**${r.title}** · ${r.time} · serves ${r.servings}\n\n**You need**\n${r.ingredients.map(i => `- ${i.text}`).join('\n')}\n\n**Steps**\n${r.steps.map((s, i) => `${i + 1}. ${s.text}`).join('\n')}\n\nIt’s saved in **Recipes**, where you can cook it step by step with timers.`
    }
    if (/^(?:play|pause|resume|skip|next song|stop the music)\b|\bplay (?:some )?(?:music|songs?|jazz|a song)\b|\bwhat(?:'s| is) playing\b/.test(t)) {
      const act = /^pause|^stop/.test(t) ? 'pause' : /^skip|^next/.test(t) ? 'next' : /what/.test(t) ? '' : 'play'
      const now = await step(act === 'pause' ? 'spotify_pause' : 'spotify_play', { query: plain }, () => D.music(act))
      return `${act === 'pause' ? 'Paused.' : `Here’s **${now.title}** by ${now.artist}. These are made-up songs, so the demo is silent.`}\n\n${marker('widget', { type: 'music' })}`
    }
    if ((m = t.match(/^(?:show (?:me )?(?:a )?map of|map of|where(?:'s| is)|directions to|navigate to|take me to)\s+(.+?)\??$/)) && !/\b(?:my|the (?:file|note))\b/.test(m[1])) {
      const p = await step('find_place', { query: m[1] }, () => D.live.place(m[1])).catch(() => null)
      if (p) return `**${p.name}**${p.region ? `, ${p.region}` : ''}${p.population ? `, has about ${p.population.toLocaleString('en-US')} people` : ''}.\n\n${marker('widget', { type: 'map', map: { center: { lat: p.lat, lon: p.lon }, pins: [{ lat: p.lat, lon: p.lon, name: p.name }] } })}`
    }
    if ((m = t.match(/\b(?:compare (?:the )?prices?(?: (?:for|of))?|price of|cheapest|how much (?:is|are|does)|where (?:can|do) i buy)\s+(.+?)(?: cost)?\??$/))) return prices(m[1], step)

    if ((m = t.match(/^(write|draft|translate|brainstorm|compose|rewrite)\b/))) return cannotWrite(m[1])
    if ((m = plain.match(/\b(?:papers?|studies|research papers?)\s+(?:on|about)\s+(.+)$/i))) return papers(m[1], step)

    if (/^(?:book|reserve|order|buy)\b.*\b(?:hotels?|rooms?|flights?|tables?|tickets?|taxi|uber|pizza|food)\b/.test(t)) return 'I can’t book or buy things in the demo. I can put it on your calendar: tell me what and when, such as “Dinner on Friday at 7pm”.'

    if (/^(?:make|create|build|write|design)\b.*\b(?:app|timer|counter|tracker|checklist|log|splitter)\b/.test(t)) {
      try {
        const app = await step('create_app', { title: plain }, () => D.makeApp(plain))
        return `**${app.name}** is ready. ${app.description}\n\nOpen **Apps** to use it. It stays there with your other apps.`
      } catch (error) { return error.message }
    }

    // ── Trips (the four buttons on an empty chat) ──
    if (!/^(?:book|add|schedule|put)\b/.test(t) && (m = plain.match(/\b(itinerary|plan \d+ days|hotels?|places? to stay|(?:places?|where) to eat|restaurants?|food|travel tips|tips|things to do|what to (?:do|see)|trip)\b.*?\b(?:for|in|to|around)\s+(.+)$/i))) return trip(m[1].toLowerCase(), m[2], plain, D, step)
    if (/^(?:create an itinerary for|suggest hotels in|recommend places to eat in|give me travel tips for)$/.test(t)) return 'Which city? For example, “Create an itinerary for Lisbon”.'

    // ── Weather and news ──
    if (/\b(?:weather|forecast|temperature|rain|umbrella|snow|sunny)\b/.test(t)) {
      const city = clean((plain.match(/\b(?:in|for|at)\s+([\p{L}][\p{L}\s.'-]+?)(?=\s+(?:today|tomorrow|tonight|this|next|right|now)\b|[?!.,]|$)/iu) || [])[1] || '').replace(/^the\s+/i, '') || db.settings.weather_city || 'San Francisco'
      try {
        const wx = await step('get_weather', { query: city }, () => D.live.weather(city))
        const d = /\btomorrow\b/.test(t) ? wx.days[1] : wx.days[0], word = /\btomorrow\b/.test(t) ? 'Tomorrow' : 'Today'
        return `${word === 'Today' ? `It’s ${Math.round(wx.now.temp)}° and ${wx.now.condition.toLowerCase()} in ${wx.city}. ` : ''}${word} goes from ${Math.round(d.lo)}° to ${Math.round(d.hi)}°, ${d.pop >= 40 ? `with a ${Math.round(d.pop)}% chance of rain, so take an umbrella` : 'and rain is unlikely'}.\n\n${marker('weather', wx)}`
      } catch (error) { return error.place ? `I couldn’t find a place called ${city}.` : 'I couldn’t reach the weather service. Check your connection and try again.' }
    }
    if (/\b(?:news|headlines?|top stories)\b/.test(t)) {
      const about = clean((plain.match(/\b(?:news|headlines?)\s+(?:about|on|for|from)\s+(.+)$/i) || [])[1] || '')
      if (about && !/^(?:today|now)$/i.test(about)) return newsAbout(about, D, step)
      const key = /\btech|software|computer/.test(t) ? 'tech' : /\bscience|space/.test(t) ? 'science' : 'top'
      try {
        const data = await step('get_news', { query: key === 'top' ? 'Top stories' : key }, () => D.live.news(key))
        return `Here’s what’s in the news.\n\n${marker('news', data)}${marker('speak', `Here are the top stories. ${data.stories.slice(0, 3).map(s => s.title.replace(/[.]*$/, '.')).join(' ')}`)}`
      } catch { return 'I couldn’t reach the news feeds. Check your connection and try again.' }
    }

    // ── Tasks ──
    if ((m = t.match(/^(?:complete|finish|check off|tick off|mark)\s+(?:the\s+|my\s+)?(.+?)(?:\s+(?:as\s+)?(?:done|complete[d]?|finished))?$/)) || (m = t.match(/^(?:i(?:'ve| have)?\s+)?(?:done|finished|did)\s+(?:with\s+)?(?:the\s+)?(.+)$/))) {
      const words = m[1].match(/[a-z]{3,}/g) || []
      const score = x => words.filter(w => x.title.toLowerCase().includes(w)).length
      const x = db.tasks.filter(k => !k.completed).sort((a, b) => score(b) - score(a))[0]
      if (x && score(x) > words.length / 2) {
        await step('complete_task', { title: x.title }, () => D.completeTask(x.id))
        return `Done: **${x.title}** is checked off.`
      }
    }
    if ((m = plain.match(/^(?:remind me(?:\s+to)?|(?:add|create|make|set|new)\s+(?:an?\s+|me\s+)?(?:new\s+)?(?:task|to-?do|reminder)(?:\s+(?:to|for|called))?|don'?t (?:let me )?forget to|remember to|i (?:need|have) to)\s*[:,-]?\s+(.+)$/i)) || (m = plain.match(/^add\s+(.+?)\s+to\s+(?:my\s+)?(?:tasks?|to-?dos?|list|to-?do list)$/i))) {
      const w = readWhen(m[1]), title = cap(clean(w.rest.replace(/^to\s+/i, '')) || 'Reminder')
      await step('create_task', { title }, () => D.addTask({ title, due_date: w.date?.toISOString() || null, priority: /\burgent|important|asap\b/i.test(title) ? 'high' : 'medium' }))
      return `Added **${title}**${w.date ? `, due ${whenText(w.date, w.timed)}` : ' to your tasks'}.\n\n${marker('widget', D.remindersCard())}`
    }
    if (/\b(?:tasks?|to-?dos?|reminders?)\b/.test(t) && !/\bhow\b/.test(t)) {
      const open = await step('list_tasks', { query: 'Open tasks' }, () => D.openTasks())
      return `You have ${plural(open.length, 'open task')}.\n\n${marker('widget', D.remindersCard())}`
    }

    // ── Calendar ──
    if (/^(?:(?:add|create|schedule|book|put|plan|set up)\b)/.test(t) || (/\b(?:lunch|dinner|meeting|call|coffee|appointment|party|gym|dentist)\b/.test(t) && !/^(?:what|when|do|is|how|who|where)\b/.test(t))) {
      const w = readWhen(plain)
      if (w.date) {
        const title = cap(clean(w.rest.replace(/^(?:add|create|schedule|book|put|plan|set up)\s+(?:an?\s+|the\s+|my\s+)?(?:(?:calendar\s+)?event(?:\s+(?:called|for))?\s+)?/i, '').replace(/\s+(?:to|in|on)\s+(?:my\s+|the\s+)?calendar$/i, '')) || 'Event')
        if (!w.timed) w.date.setHours(9, 0, 0, 0)
        const clash = D.eventsOn(w.date).find(e => new Date(e.start) < new Date(+w.date + 36e5) && new Date(e.end) > w.date)
        await step('create_event', { title }, () => D.addEvent({ title, start: w.date, minutes: 60 }))
        return `**${title}** is on your calendar for ${whenText(w.date, true)}.${clash ? ` It overlaps with ${clash.title}, by the way.` : ''}\n\n${marker('widget', D.agendaCard(w.date))}`
      }
    }
    if (/\b(?:my day|agenda|calendar|schedule|brief(?:ing)?|appointments?|events?|am i (?:free|busy)|(?:do|what do|have) i (?:have|got)\b.*\b(?:today|tonight|tomorrow|week|\w+day)\b|what(?:'s| is) (?:on|happening|next|up)(?: (?:today|tomorrow|this week|for me).*)?$|plans?(?: for)? (?:today|tomorrow|the week|this week))/.test(t)) {
      const week = /\bweek\b/.test(t), day = readWhen(t.replace(/\bweek\b/, '')).date || new Date()
      const items = await step('read_calendar', { query: week ? 'Next 7 days' : dayName(day) }, () => D.agendaCard(day, week))
      if (/\bbrief|my day\b/.test(t) && sameDay(day, new Date())) {
        const mail = await step('google_workspace', { request: 'Unread mail' }, () => db.mail)
        const next = items.items.find(i => i.kind === 'event' && new Date(i.start) > new Date())
        const due = items.items.filter(i => i.kind === 'reminder' && !i.done)
        return `${next ? `Next up is **${next.title}** at ${clock(new Date(next.start))}.` : 'There are no more events today.'} ${due.length ? `${plural(due.length, 'task')} due: ${due.map(i => i.title).join(', ')}.` : 'Nothing else is due.'} You have ${plural(mail.length, 'unread email')}.\n\n${marker('widget', items)}`
      }
      return `${items.items.length ? `You have ${plural(items.items.length, 'thing')} ${week ? 'in the next seven days' : dayName(day)}.` : `Nothing is planned ${week ? 'for the next seven days' : `for ${dayName(day)}`}.`}\n\n${marker('widget', items)}`
    }

    // ── Working on code ──
    if (/\b(?:bug|pull request|\bpr\b|repo(?:sitory)?|jira|ticket|slack|deploy|run (?:the )?tests?|fix the code|refactor)\b/.test(t)) {
      return 'That needs a real computer, so the demo can’t do it. On your own Luna, I can read GitHub issues and pull requests, look through your code, run its tests and make changes, and I ask you before anything risky.\n\nTo see how a longer job looks, open **Missions** in Apps and give me a goal.'
    }
    if ((m = t.match(/\b(?:plan|summari[sz]e|suggest|itinerary)\b/))) return cannotWrite(m[0] === 'itinerary' ? 'plan' : m[0])

    // ── From your own things, then Wikipedia ──
    const own = D.searchLibrary(plain, null, 3)
    const words = D.words(plain)
    const factHit = db.facts.find(f => !f.waiting && !f.private && /\b(?:my|i|me)\b/.test(t) && words.length && words.filter(w => f.content.toLowerCase().includes(w)).length >= Math.min(2, words.length))
    if (factHit) { await step('search_memory', { query: plain }, () => 'Found'); return `${D.you(factHit.content)}.` }
    if (own[0]?.score >= Math.max(2, words.length * 0.6)) {
      await step('search_library', { query: plain }, () => `${own.length} passages`)
      D.usedDocument(own[0].doc_id)
      return `From **${own[0].title}** in your Library:\n\n${own[0].text}`
    }
    if (/\b(?:my|mine)\b/.test(t)) return 'I don’t have that saved. Tell me “Remember that …” and I’ll know it next time.'
    if (/^(?:who|what|where|when|why|how|which|tell me|explain|define|look up|search|is|are|was|did|does)\b/.test(t) || words.length <= 4) {
      const found = await wiki(plain, D, step)
      if (found) return found
    }
    return `I don’t have an answer for that in the demo. There’s no language model here, only a set of things I know how to do.${suggest(['What can you do?', 'What can you do?'], ['My day', 'What’s my day like?'], ['Weather', 'What’s the weather?'])}`
  }

  const cannotWrite = verb => `To ${verb} something new I need a language model, and this demo runs without one. On your own Luna, a local or cloud model does the writing.\n\nThese work here:${suggest(['What can you do?', 'What can you do?'], ['My day', 'What’s my day like?'], ['News', 'What’s in the news?'])}`

  async function wiki(question, D, step) {
    const topic = clean(question.replace(/^(?:who|what|where|when)(?:'s|\s+(?:is|are|was|were|did|does|do))?\s+|^(?:tell me (?:more )?about|explain|define|look up|search(?: for| up)?|why (?:is|are|do|does)|how (?:(?:tall|big|old|far|high|long|deep|large|heavy|fast)\s+)?(?:does|do|is|are|was))\s+/i, '').replace(/^(?:an?|the)\s+/i, ''))
    if (!topic) return ''
    try {
      const p = await step('web_search', { query: topic }, () => D.live.wikipedia(topic))
      if (!p) return ''
      return `${p.text}\n\nSource: [${p.title}, Wikipedia](${p.url})`
    } catch { return 'I couldn’t reach Wikipedia. Check your connection and try again.' }
  }
  async function trip(kind, where, asked, D, step) {
    const days = Math.min(5, Math.max(1, +(asked.match(/(\d+)[- ]days?/i) || [])[1] || 3))
    const city = clean(where.replace(/\b(?:for\s+)?(?:a\s+)?\d+[- ]days?\b.*$|\b(?:next|this|in)\s+(?:week|month|summer|winter|spring|autumn|weekend)\b.*$/gi, '')) || clean(where)
    let page
    try { page = await step('web_search', { query: `Wikivoyage: ${city}` }, () => D.live.travel(city)) } catch { return 'I couldn’t reach Wikivoyage. Check your connection and try again.' }
    if (!page) return `I couldn’t find a travel guide for ${city}. Try the name of a city.`
    const source = `\n\nSource: [${page.title}, Wikivoyage](${page.url})`
    const line = x => `- **${x.name}**${x.text ? `: ${x.text}` : ''}`
    const list = (id, title) => { const p = page.places(id).slice(0, 6), more = p.length < 3 ? page.says(id).slice(0, 3) : []; return p.length || more.length ? `${title}\n\n${[...p.map(line), ...more.map(x => `- ${x}`)].join('\n')}${source}` : `The guide for ${page.title} doesn’t list any. [Open it on Wikivoyage](${page.url}).` }
    if (/hotel|stay/.test(kind)) return list('Sleep', `Places to stay in ${page.title}:`)
    if (/eat|restaurant|food/.test(kind)) return list('Eat', `Places to eat in ${page.title}:`)
    if (/tips/.test(kind)) {
      const tips = [['Getting around', 'Get_around'], ['Staying safe', 'Stay_safe'], ['Good to know', 'Respect'], ['Eating', 'Eat'], ['Shopping', 'Buy']].map(([label, id]) => [label, page.says(id)[0]]).filter(x => x[1])
      return tips.length ? `Tips for ${page.title}:\n\n${tips.map(([l, x]) => `- **${l}**: ${x}`).join('\n')}${source}` : `The guide for ${page.title} has no tips. [Open it on Wikivoyage](${page.url}).`
    }
    const see = page.places('See'), go = page.places('Do'), eat = page.places('Eat'), sights = [...see, ...go]
    if (sights.length < 2) return `The guide for ${page.title} doesn’t list enough places for a plan. [Open it on Wikivoyage](${page.url}).`
    const plan = []
    for (let d = 0; d < days && sights.length; d++) {
      const parts = [['Morning', sights.shift()], ['Afternoon', sights.shift()], ['Evening', eat.shift()]].filter(x => x[1])
      plan.push(`**Day ${d + 1}**\n${parts.map(([l, x]) => `- ${l}: **${x.name}**${x.text ? `. ${x.text}` : ''}`).join('\n')}`)
    }
    return `${plural(plan.length, 'day')} in ${page.title}, from the places its guide lists:\n\n${plan.join('\n\n')}\n\nThe demo doesn’t check distances or opening hours.${source}`
  }
  async function newsAbout(topic, D, step) {
    try {
      const data = await step('web_search', { query: `News: ${topic}` }, () => D.live.newsAbout(topic))
      return data.stories.length ? `Recent stories about ${topic}, from Hacker News:\n\n${marker('news', data)}` : `I didn’t find recent stories about ${topic}.`
    } catch { return 'I couldn’t reach the news feed. Check your connection and try again.' }
  }
  async function papers(topic, step) {
    try {
      const found = await step('web_search', { query: `Papers: ${topic}` }, async () => {
        const r = await fetch(`https://api.crossref.org/works?rows=5&select=title,URL,author,issued,container-title&query=${encodeURIComponent(topic)}`)
        if (!r.ok) throw new Error('crossref')
        return (await r.json()).message.items.filter(x => x.title?.[0])
      })
      return found.length ? `Papers on ${topic}:\n\n${found.map(x => `- [${x.title[0].replace(/<[^>]+>|[[\]]/g, '')}](${x.URL})${x.author?.[0]?.family ? `, ${x.author[0].family}${x.author.length > 1 ? ' and others' : ''}` : ''}${x.issued?.['date-parts']?.[0]?.[0] ? `, ${x.issued['date-parts'][0][0]}` : ''}`).join('\n')}\n\nSource: Crossref.` : `I didn’t find papers on ${topic}.`
    } catch { return 'I couldn’t reach the paper index. Check your connection and try again.' }
  }
  async function prices(product, step) {
    product = clean(product) || 'your product'
    await step('compare_prices', { query: product }, () => 'Store links ready')
    const q = encodeURIComponent(product)
    const stores = [['Walmart', `https://www.walmart.com/search?q=${q}`], ['Costco', `https://www.costco.com/s?keyword=${q}`], ['Target', `https://www.target.com/s?searchTerm=${q}`],
      ['Sam’s Club', `https://www.samsclub.com/s/${q}`], ['Safeway', `https://www.safeway.com/shop/search-results.html?q=${q}`]]
    return marker('prices', { product: cap(product), cheapest: null, rows: stores.map(([store, url]) => ({ store, status: 'price_hidden', url, why: 'Tap to see today’s price in the store', icon: `https://www.google.com/s2/favicons?domain=${new URL(url).hostname}&sz=64` })),
      note: 'The demo doesn’t fetch store prices. On your own Luna, this card shows the price at each store, cheapest first.' })
  }

  async function aboutFiles(files, t, step) {
    const parts = []
    for (const f of files) {
      await step('read_file', { path: f.filename }, () => f.summary_line)
      if (!f.text) { parts.push(`**${f.filename}** is ${/^image\//.test(f.mime) ? 'an image' : 'a file I can’t open here'}. The demo reads text, CSV and code. On your own Luna, I also read PDFs, Office files and pictures.`); continue }
      const lines = f.text.split(/\r?\n/).filter(l => l.trim())
      if (/\.(csv|tsv)$/i.test(f.filename)) {
        const sep = /\.tsv$/i.test(f.filename) ? '\t' : ','
        const rows = lines.map(l => l.split(sep).map(c => c.trim().replace(/^"|"$/g, '')))
        const numbers = rows[0].map((h, i) => [h, rows.slice(1).map(r => parseFloat(r[i])).filter(Number.isFinite)]).filter(([, v]) => v.length && v.length >= (rows.length - 1) * 0.8)
        const stats = numbers.slice(0, 5).map(([h, v]) => `- **${h}**: total ${+v.reduce((a, b) => a + b, 0).toFixed(2)}, average ${+(v.reduce((a, b) => a + b, 0) / v.length).toFixed(2)}, from ${v.reduce((a, b) => Math.min(a, b))} to ${v.reduce((a, b) => Math.max(a, b))}`)
        const cell = c => String(c ?? '').replace(/\|/g, '/')
        parts.push(`**${f.filename}** has ${plural(rows.length - 1, 'row')} and ${plural(rows[0].length, 'column')}.\n\n| ${rows[0].slice(0, 6).map(cell).join(' | ')} |\n|${'---|'.repeat(Math.min(6, rows[0].length))}\n${rows.slice(1, 6).map(r => `| ${rows[0].slice(0, 6).map((_, i) => cell(r[i])).join(' | ')} |`).join('\n')}${stats.length ? `\n\n${stats.join('\n')}` : ''}`)
        continue
      }
      const ask = (t.match(/[a-z]{4,}/g) || []).filter(w => !/^(?:what|this|that|file|about|does|summari[sz]e|tell|read|please|with|from|have)$/.test(w))
      const sentences = f.text.replace(/\s+/g, ' ').match(/[^.!?]{20,300}[.!?]/g) || lines.slice(0, 8)
      const hits = sentences.filter(s => ask.some(w => s.toLowerCase().includes(w))).slice(0, 3)
      // The sentences whose words come up most often, in their own order.
      const count = {}
      for (const w of f.text.toLowerCase().match(/[a-z]{5,}/g) || []) count[w] = (count[w] || 0) + 1
      const weigh = s => { const w = s.toLowerCase().match(/[a-z]{5,}/g) || []; return w.reduce((a, x) => a + count[x], 0) / (w.length + 3) }
      const best = [...sentences].sort((a, b) => weigh(b) - weigh(a)).slice(0, 4)
      const words = (f.text.match(/\S+/g) || []).length
      parts.push(hits.length ? `From **${f.filename}**:\n\n${hits.map(s => `- ${s.trim()}`).join('\n')}` : `**${f.filename}** has ${plural(words, 'word')}. The sentences that carry the most:\n\n${sentences.filter(s => best.includes(s)).map(s => `- ${s.trim()}`).join('\n')}`)
    }
    return parts.join('\n\n')
  }

  return { answer, readWhen, calculate, clean, cap }
})()
