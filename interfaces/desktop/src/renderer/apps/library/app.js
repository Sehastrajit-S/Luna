'use strict'

window.lunaApps.registerSheet({ id: 'library', name: 'Library', listed: false }, ({
  API, ago, esc, icon, active, showing, sheet, sheetBody, composer, input, setThread, invalidateThread, resetInput, refreshApp, say,
}) => {
  // ── Library: the knowledge base, drawn as a constellation ─────────────────
  // A dense core sphere stands for every passage Luna can search; around it, each document is a node on
  // the web, linked to the documents most like it, gathered round a soft blue hub for its shelf.
  async function kb(path, options = {}) {
    const form = options.body instanceof FormData
    const res = await fetch(`${API}/api/knowledge${path}`, {
      ...options, headers: form ? {} : { 'Content-Type': 'application/json', ...(options.headers || {}) },
    })
    const body = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(body?.detail?.message || body?.detail || `HTTP ${res.status}`)
    return body
  }
  let lib = null, libGraph = null, libDocs = [], libShelf = '', libView = null, libDoc = null
  let libRefHits = [], libRef = ''          // reference results; a collection the search is limited to
  let libEditing = false                    // the open memory is being corrected
  let libQuery = '', libHits = [], libMark = '', libMode = 'search', libBusy = '', libMoving = false
  // Sky (the constellation) or Timeline (the same knowledge laid out in time, a branch per shelf and kind of memory).
  let libTime = localStorage.getItem('luna_kb_view') === 'timeline'
  const viewSwitch = document.createElement('div')
  viewSwitch.className = 'lb-switch'
  viewSwitch.setAttribute('role', 'group')
  viewSwitch.setAttribute('aria-label', 'Knowledge base view')
  viewSwitch.innerHTML = `<button type="button" data-v="sky"><svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="2.4"/><circle cx="5.5" cy="6" r="1.8"/><circle cx="18.5" cy="7" r="1.8"/><circle cx="6.5" cy="18.5" r="1.8"/><circle cx="17.5" cy="18" r="1.8"/><path d="M7 7.4l3 2.7M16.8 8.1l-2.6 2.2M7.8 17l2.5-3M16 16.6l-2.2-2.7"/></svg><span>Sky</span></button><button type="button" data-v="timeline"><svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12h18"/><path d="M5 12c2.5 0 2.5-6 5-6h10"/><path d="M8 12c2.5 0 2.5 6 5 6h7"/><circle cx="15" cy="6" r="1.3" fill="currentColor"/><circle cx="18" cy="12" r="1.3" fill="currentColor"/><circle cx="16.5" cy="18" r="1.3" fill="currentColor"/></svg><span>Timeline</span></button>`
  const syncSwitch = () => viewSwitch.querySelectorAll('button').forEach(b => {
    const on = (b.dataset.v === 'timeline') === libTime
    b.classList.toggle('is-on', on)
    b.setAttribute('aria-pressed', String(on))
  })
  viewSwitch.addEventListener('click', e => {
    const b = e.target.closest('button')
    if (!b || (b.dataset.v === 'timeline') === libTime) return
    libTime = b.dataset.v === 'timeline'
    localStorage.setItem('luna_kb_view', libTime ? 'timeline' : 'sky')
    syncSwitch()
    drawLibraryView(false)
  })
  syncSwitch()
  const KIND_ICON = { journal: 'calendar', note: 'note', web: 'globe', text: 'pen' }
  const kindIcon = k => KIND_ICON[k] || 'file'
  const KIND_NAME = { pdf: 'PDF', docx: 'Word', pptx: 'Slides', spreadsheet: 'Spreadsheet', csv: 'CSV', image: 'Image', web: 'Web page', note: 'Note', text: 'Text', journal: 'Journal entry' }
  const LIB_PLACEHOLDER = { search: 'Search, or paste a link', link: 'Paste a link to save…',
    text: 'Paste or write the text to keep…', shelf: 'Name the new shelf…' }

  const modePill = document.createElement('button')
  modePill.type = 'button'
  modePill.className = 'jx-mode'
  modePill.hidden = true
  composer.prepend(modePill)
  modePill.addEventListener('click', () => { setLibMode('search'); input.focus() })
  function setLibMode(mode) {
    libMode = mode
    modePill.hidden = mode === 'search'
    modePill.innerHTML = `${esc({ link: 'Link', text: 'Text', shelf: 'New shelf' }[mode] || '')}${icon('x', 12)}`
    input.placeholder = mode === 'search' && libRef ? `Search ${libRefName()}…` : LIB_PLACEHOLDER[mode]
  }
  const plusBtn = document.createElement('button')
  plusBtn.type = 'button'
  plusBtn.className = 'lb-plus'
  plusBtn.hidden = true
  plusBtn.setAttribute('aria-label', 'Add to the library')
  plusBtn.innerHTML = icon('plus', 20)
  composer.prepend(plusBtn)
  const libMenu = document.createElement('div')
  libMenu.className = 'lb-menu'
  libMenu.hidden = true
  libMenu.innerHTML = [['upload', 'upload', 'Upload files'], ['link', 'link', 'Save a link'], ['pen', 'text', 'Write text'],
    ['shelf', 'newshelf', 'New shelf'], ['library', 'all', 'All documents'], ['you', 'profile', 'What Luna knows about you']]
    .map(([ic, act, label]) => `<button type="button" data-l="${act}">${icon(ic, 18)}<span>${label}</span></button>`).join('')
  plusBtn.addEventListener('click', () => { libMenu.hidden = !libMenu.hidden })
  libMenu.addEventListener('click', e => { const b = e.target.closest('button'); if (b) { libMenu.hidden = true; libClick(b) } })
  const fileInput = document.createElement('input')
  fileInput.type = 'file'
  fileInput.multiple = true
  fileInput.hidden = true
  fileInput.accept = '.pdf,.docx,.pptx,.xlsx,.xlsm,.csv,.tsv,.txt,.md,.html,.htm,.json,.rtf,.png,.jpg,.jpeg,.webp'
  sheet.append(fileInput, libMenu)

  const saveShelf = () => (libShelf && libShelf !== 'notes' && libShelf !== 'journal' && libShelf !== '*' ? libShelf : null)
  function libReset(view) {
    libView = view
    libDoc = null
    libQuery = ''
    libHits = []
    libRefHits = []
    libShelf = ''
    libRef = ''
    libMoving = false
    setLibMode('search')
    galaxy.highlight([])
    timeline.highlight([])
  }
  function libBack() {
    if (!libMenu.hidden) { libMenu.hidden = true; return true }
    if (libView) { libView = null; libDoc = null; libMoving = false; invalidateThread(); drawLibraryView(true); return true }
    if (libQuery) { libQuery = ''; libHits = []; libRefHits = []; galaxy.highlight([]); timeline.highlight([]); invalidateThread(); drawLibraryView(true); return true }
    if (libShelf || libRef) { libShelf = ''; libRef = ''; setLibMode('search'); invalidateThread(); refreshApp(); return true }
    if (libMode !== 'search') { setLibMode('search'); return true }
    return false
  }

  async function drawLibrary(first) {
    const [over, docs] = await Promise.all([kb(''), kb(`/documents${libShelf && libShelf !== '*' ? `?shelf=${encodeURIComponent(libShelf)}` : ''}`)])
    lib = over
    libDocs = docs.documents
    const g = libGraph?.stats
    if (first || !g || g.documents !== over.stats.documents || g.waiting !== over.stats.waiting || g.passages !== over.stats.passages) {
      libGraph = await kb('/graph')
      galaxy.load(libGraph)
      timeline.load(libGraph)
    }
    if (libView && libDoc?.id !== libView) {
      const fact = libView.startsWith('fact:') && (libGraph?.facts || []).find(f => `fact:${f.id}` === libView)
      libDoc = libView === 'profile' ? { id: 'profile', profile: true, health: await kb('/memory/health').catch(() => null) }
        : fact ? { ...fact, id: libView, fact: true }
        : libView.startsWith('ref:')
        ? { ...(await kb(`/reference/article?path=${encodeURIComponent(libView.slice(4))}`)), id: libView, ref: true }
        : await kb(`/documents/${encodeURIComponent(libView)}`)
    }
    drawLibraryView(first)
    return over.stats.waiting || libBusy ? 5000 : 30000
  }
  function drawLibraryView(first) {
    if (!active() || !lib) return
    const doc = libView && libDoc
    composer.hidden = Boolean(doc)
    sheet.classList.toggle('has-composer', !doc)
    sheet.classList.toggle('lb-reading', Boolean(doc))
    sheet.classList.toggle('can-back', Boolean(libView || libQuery || libShelf || libRef))
    sheet.classList.toggle('lb-panel-open', !doc && Boolean(libQuery || libShelf || libBusy || !lib.stats.documents))
    const view = libTime ? timeline : galaxy
    ;(libTime ? galaxy : timeline).el.remove()
    if (view.el.parentNode !== sheet) sheet.prepend(view.el)
    sheet.classList.toggle('lb-timeline', libTime)
    const head = sheet.querySelector('.jx-head')
    if (head && viewSwitch.parentNode !== head) head.append(viewSwitch)
    viewSwitch.hidden = Boolean(doc)
    setThread((doc ? libDocHtml(doc) : libHomeHtml()) || '<span hidden></span>', first, 'none')
    if (!doc) view.start()
    const hit = first && doc && sheetBody.querySelector('.is-hit')
    if (hit) sheetBody.scrollTop += hit.getBoundingClientRect().top - sheetBody.getBoundingClientRect().top - 230
  }
  const shelfName = id => lib?.shelves.find(s => s.id === id)?.name || id
  const docMeta = d => [KIND_NAME[d.kind] || d.kind, d.pages ? `${d.pages} ${d.kind === 'pptx' ? 'slides' : 'pages'}` : '',
    `${d.chunks} passage${d.chunks === 1 ? '' : 's'}`, ago(d.updated)].filter(Boolean)

  // The sky fills the screen; this panel above the bar appears only for search results, a shelf
  // (tap its hub, or + → All documents), or something being saved.
  function libHomeHtml() {
    const s = lib.stats
    const busy = libBusy ? `<div class="lb-row is-busy"><span class="lb-ic"><i class="ct-spin"></i></span>
        <span class="hud-item-text"><b class="ct-shimmer">${esc(libBusy)}</b><span>${libQuery ? 'Your library and the reference collections' : 'Cutting it into passages Luna can search'}</span></span></div>` : ''
    const head = (title, n) => `<div class="lb-res-head"><h3 class="jx-h">${title}${n != null ? `<i>${n}</i>` : ''}</h3>
        <button type="button" class="lb-clear" data-l="clear" aria-label="Close">${icon('x', 14)}</button></div>`
    const row = d => `<button type="button" class="lb-row" data-l="open" data-id="${esc(d.id)}">
          <span class="lb-ic">${icon(kindIcon(d.kind), 19)}</span>
          <span class="hud-item-text"><b>${esc(d.title)}</b><span>${esc([libShelf === '*' ? shelfName(d.shelf_id) : '', ...docMeta(d)].filter(Boolean).join(' · '))}</span></span>
          ${d.embedded < d.chunks ? '<i class="lb-dot" title="Word search only for now"></i>' : ''}</button>`
    let body = ''
    if (libQuery) {
      const SKIP = new Set('the and for are was what when where which with how should could would does did this that from have your about there their into'.split(' '))
      const words = (libQuery.toLowerCase().match(/[\p{L}\p{N}]{3,}/gu) || []).filter(w => !SKIP.has(w))
      const mark = t => words.reduce((h, w) => h.replace(new RegExp(`(${w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\w*)`, 'gi'), '<mark>$1</mark>'), esc(t))
      const clip = t => { t = t.replace(/\s+/g, ' '); return t.length > 240 ? `${t.slice(0, 240)}…` : t }
      const refRows = libRefHits.map(h => `<button type="button" class="lb-hit is-ref" data-l="ref" data-path="${esc(h.path)}" data-mark="${esc(h.text.slice(0, 120))}">
            <span class="lb-hit-top">${icon('globe', 14)}<b>${esc(h.title)}</b><em>${esc(h.collection)}${h.label ? ` · ${esc(h.label)}` : ''}</em></span>
            <span class="lb-hit-text">${mark(clip(h.text))}</span></button>`).join('')
      const refs = refRows ? `<h3 class="jx-h lb-sub">Reference${libRef ? ` · ${esc(libRefName())}` : ''}</h3>${refRows}` : ''
      const youHits = libRef ? [] : libFactHits(libQuery)
      const youRows = youHits.length ? `<h3 class="jx-h lb-sub">About you</h3>${youHits.map(f => `<button type="button" class="lb-hit is-you" data-l="fact" data-id="${f.id}">
            <span class="lb-hit-top">${icon('you', 14)}<b>${esc(FACT_KIND[f.category] || f.category)}</b><em>What Luna remembers</em></span>
            <span class="lb-hit-text">${mark(clip(youify(f.content)))}</span></button>`).join('')}` : ''
      body = `${head(`“${esc(libQuery)}”`)}${youRows}${libRef ? '' : libHits.length ? '<h3 class="jx-h lb-sub">Your library</h3>' : ''}
        ${libRef ? '' : libHits.length ? libHits.map(h => `<button type="button" class="lb-hit" data-l="open" data-id="${esc(h.doc_id)}" data-mark="${esc(h.text.slice(0, 120))}">
            <span class="lb-hit-top">${icon(kindIcon(h.kind), 14)}<b>${esc(h.title)}</b><em>${esc(h.shelf)}${h.label && h.label !== 'overview' ? ` · ${esc(h.label)}` : ''}</em></span>
            <span class="lb-hit-text">${mark(clip(h.text))}</span></button>`).join('')
        : refRows || youRows ? '' : '<p class="vop-empty">Nothing in your library or the references matches that.</p>'}${refs}
        ${libHits.length || refRows ? `<p class="lb-foot">${(libHits[0] || libRefHits[0]).semantic ? 'Ranked by meaning and words' : 'Ranked by words: meaning search comes back when Luna’s PC is on'}</p>` : ''}`
    } else if (libRef) {
      const c = (libGraph?.collections || []).find(x => x.book === libRef)
      body = `${head(esc(c?.title || 'Reference'))}<p class="lb-about">${esc(c?.description || '')}</p>
        <p class="lb-about is-dim">${c ? `${c.articles.toLocaleString()} articles, offline on Luna’s server. ` : ''}Type below to search it; Luna also looks here herself when you ask about ${esc(c?.topic === 'general' ? 'anything factual' : c?.topic || 'this')}.</p>`
    } else if (libShelf) {
      const name = libShelf === '*' ? 'All documents' : esc(shelfName(libShelf))
      body = `${head(name, libDocs.length)}${libDocs.length ? `<div class="lb-list">${libDocs.map(row).join('')}</div>`
        : `<p class="vop-empty">${libShelf === 'notes' ? 'Notes you write in the Notes app appear here by themselves.' : libShelf === 'journal' ? 'Luna writes a page here each night about the day that ended, and a roll-up each Monday.' : 'Nothing here yet. Tap + to add something.'}</p>`}`
    }
    return body || busy ? `<div class="lb-panel">${busy}${body}</div>` : ''
  }

  function libDocHtml(d) {
    if (d.ref) return libRefHtml(d)
    if (d.fact) return libFactHtml(d)
    if (d.profile) return libProfileHtml()
    const fresh = d.embedded >= d.chunks
    const key = libMark.replace(/\s+/g, ' ').trim().slice(0, 60)
    let hitDone = false
    const paras = d.text.split(/\n{2,}/).map(p => {
      const m = p.match(/^\[([^\]\n]{1,80})\]\n?([\s\S]*)$/)
      const label = m ? `<h4>${esc(m[1])}</h4>` : ''
      const body = (m ? m[2] : p).trim()
      const flat = body.replace(/\s+/g, ' ')
      const hit = !hitDone && key && (flat.includes(key) || key.includes(flat.slice(0, 60)))
      if (hit) hitDone = true
      return `${label}${body ? `<p${hit ? ' class="is-hit"' : ''}>${esc(body).replace(/\n/g, '<br>')}</p>` : ''}`
    }).join('')
    const source = d.source_type === 'url' ? `<a class="lb-src" href="${esc(d.source)}" target="_blank" rel="noopener">${icon('globe', 15)}${esc(d.source.replace(/^https?:\/\/(www\.)?/, '').slice(0, 60))}</a>`
      : d.has_file ? `<a class="lb-src" href="${API}/api/knowledge/documents/${esc(d.id)}/file" target="_blank" rel="noopener">${icon('file', 15)}Open ${esc(d.source || 'the file')}</a>`
        : d.source_type === 'note' ? `<span class="lb-src is-plain">${icon('note', 15)}From the Notes app; edit it there</span>` : ''
    const move = libMoving ? `<div class="lb-chips is-move">${lib.shelves.filter(s => s.id !== d.shelf_id && s.id !== 'notes' && s.id !== 'journal').map(s =>
      `<button type="button" class="lb-chip" data-l="moveto" data-id="${esc(s.id)}">${esc(s.name)}</button>`).join('')}</div>` : ''
    return `<article class="lb-doc">
      <p class="lb-eyebrow">${icon(kindIcon(d.kind), 13)}${esc(shelfName(d.shelf_id))}</p>
      <h2>${esc(d.title)}</h2>
      <div class="lb-meta">${docMeta(d).map(x => `<span>${esc(x)}</span>`).join('')}${d.used ? `<span>Luna used it ${d.used}×</span>` : ''}
        <span class="${fresh ? 'is-ok' : 'is-wait'}">${fresh ? 'Searchable by meaning' : 'Word search only for now'}</span></div>
      ${source}
      ${d.source_type === 'note' ? '' : `<div class="hud-actions">
        <button type="button" class="jx-btn is-quiet" data-l="move">${icon('shelf', 16)}Move</button>
        <button type="button" class="jx-btn is-quiet" data-l="delete" aria-label="Delete">${icon('trash', 16)}</button></div>${move}`}
      <div class="lb-text">${paras}${d.truncated ? '<p class="lb-foot">Showing the start; Luna searches all of it.</p>' : ''}</div></article>`
  }

  const libRefName = () => (libGraph?.collections || []).find(x => x.book === libRef)?.title || 'Reference'
  function libParas(text) {
    const key = libMark.replace(/\s+/g, ' ').trim().slice(0, 60)
    let hitDone = false
    return text.split(/\n{2,}/).map(p => {
      const m = p.match(/^\[([^\]\n]{1,80})\]\n?([\s\S]*)$/)
      const label = m ? `<h4>${esc(m[1])}</h4>` : ''
      const body = (m ? m[2] : p).trim()
      const flat = body.replace(/\s+/g, ' ')
      const hit = !hitDone && key && (flat.includes(key) || key.includes(flat.slice(0, 60)))
      if (hit) hitDone = true
      return `${label}${body ? `<p${hit ? ' class="is-hit"' : ''}>${esc(body).replace(/\n/g, '<br>')}</p>` : ''}`
    }).join('')
  }
  const FACT_KIND = { personal: 'About you', preference: 'A preference', relationship: 'Someone in your life', health: 'Health',
    goal: 'A goal', behavior: 'A habit', event: 'Something that happened', context: 'Context', moment: 'A moment' }
  // Memories are stored as "User is …"; in your own app they read "You are …".
  function youify(text) {
    const verb = { is: 'are', has: 'have', was: 'were', does: 'do', "isn't": "aren't", "doesn't": "don't" }
    return text
      .replace(/^(?:the )?user's\b/i, 'Your')
      .replace(/^(?:the )?user\s+(often|usually|frequently|sometimes|always|never|also|really)?\s*([a-z']+)\b/i, (_, adv, v) => {
        const w = v.toLowerCase(), base = verb[w] || (/(ss|us)$/.test(w) ? w : w.replace(/ies$/, 'y').replace(/(sh|ch|x|o)es$/, '$1').replace(/s$/, ''))
        return `You ${adv ? `${adv} ` : ''}${base}`
      })
      .replace(/\bthe user's\b/gi, 'your').replace(/\bthe user\b/gi, 'you')
  }
  // How far Luna trusts it (memory_manager/trust.py on the server).
  const FACT_LEVEL = { told: 'You told Luna', confirmed: 'You confirmed it', inferred: 'Inferred by Luna', pattern: 'A pattern Luna noticed' }
  const FACT_WAITING = {
    unconfirmed: "Luna isn't using this yet: she inferred it but you never said it. She'll ask you once, or use it if it comes up again in another conversation. Unconfirmed memories are dropped after 30 days.",
    candidate: "Luna isn't using this yet: one mention isn't a preference. It becomes one if it comes up again on another day, or if you confirm it here. Otherwise it's dropped after 30 days.",
  }
  function libFactHtml(d) {
    const unsure = d.review && !d.waiting
    const chips = [d.waiting ? 'Not confirmed yet' : unsure ? "Luna isn't sure" : FACT_LEVEL[d.level] || d.source,
      unsure ? FACT_LEVEL[d.level] : '', d.learned ? `Learned ${ago(d.learned)}` : '',
      d.importance >= 0.75 ? 'Important' : '', d.private ? 'Private: kept out of answers' : '']
    const title = libEditing
      ? `<textarea class="lb-edit" rows="3" aria-label="Correct this memory">${esc(youify(d.content))}</textarea>
         <div class="lb-actions"><button type="button" class="lb-chip" data-l="save-edit">${icon('checkCircle', 15)}Save</button><button type="button" class="lb-chip" data-l="cancel-edit">Cancel</button></div>`
      : `<h2>${esc(youify(d.content))}</h2>`
    return `<article class="lb-doc lb-fact">
      <p class="lb-eyebrow">${icon('you', 13)}${esc(FACT_KIND[d.category] || d.category)}</p>
      ${title}
      <div class="lb-meta">${chips.filter(Boolean).map((c, i) => `<span${i === 0 && (d.waiting || unsure) ? ' class="is-warn"' : ''}>${esc(c)}</span>`).join('')}</div>
      <p class="lb-about">${d.waiting ? FACT_WAITING[d.waiting] || FACT_WAITING.unconfirmed
        : unsure ? esc(d.review)
        : "Luna uses this when it's relevant to what you're talking about. If it's wrong or out of date, correct it or forget it here."}</p>
      ${libEditing ? '' : `<div class="lb-actions">${d.waiting || unsure || d.level === 'inferred' || d.level === 'pattern' ? `<button type="button" class="lb-chip" data-l="confirm">${icon('checkCircle', 15)}${d.waiting || unsure ? "Yes, that's right" : 'Confirm'}</button>` : ''}<button type="button" class="lb-chip" data-l="edit">${icon('pen', 15)}Correct it</button><button type="button" class="lb-chip" data-l="private">${d.private ? 'Use it in answers' : 'Make private'}</button><button type="button" class="lb-chip is-danger" data-l="forget">${icon('trash', 15)}Forget this</button></div>
      ${d.conversation ? `<div class="lb-actions"><button type="button" class="lb-chip is-quiet" data-l="forget-conv" data-id="${d.conversation}">Forget everything Luna learned from that conversation</button></div>` : ''}`}</article>`
  }
  // Your profile: what Luna knows, slot by slot (name, where you live, people, food, …), and what she doesn't yet.
  function libProfileHtml() {
    const facts = new Map((libGraph?.facts || []).map(f => [f.id, f]))
    const waiting = (libGraph?.facts || []).filter(f => f.waiting)
    // Filled slots first; the empty ones together in one small card at the end.
    const all = (libGraph?.profile || []).map(s => ({ ...s, items: s.facts.map(id => facts.get(id)).filter(Boolean) }))
    const empty = all.filter(s => !s.items.length)
    const slots = all.filter(s => s.items.length).map(s => `<section class="lb-slot"><h3>${esc(s.label)}</h3>
        <ul>${s.items.map(f => `<li><button type="button" data-l="fact" data-id="${f.id}">${esc(youify(f.content))}<em>${esc(FACT_LEVEL[f.level] || '')}</em></button></li>`).join('')}</ul></section>`).join('')
      + (empty.length ? `<section class="lb-slot is-empty"><h3>Not known yet</h3><p>${empty.map(s => esc(s.label)).join(' · ')}</p></section>` : '')
    const known = (libGraph?.profile || []).filter(s => s.facts.length).length
    const unsure = (libGraph?.facts || []).filter(f => f.review && !f.waiting)
    const h = libDoc?.health || {}, a = h.audit, t = h.selftest?.last
    const health = [
      a ? `Checked ${ago(Date.parse(a.at) / 1000)}: ${a.retired.length} cleared, ${a.merged.length} merged, ${a.flagged.length} flagged` : 'Not checked yet: Luna reviews her memory each night',
      t ? `Recall test ${ago(Date.parse(t.at) / 1000)}: ${t.passed}/${t.total} remembered` : 'No recall test yet: Luna tests herself once a day',
    ]
    return `<article class="lb-doc lb-profile">
      <p class="lb-eyebrow">${icon('you', 13)}Your profile</p>
      <h2>What Luna knows about you</h2>
      <div class="lb-meta"><span>${known} of ${(libGraph?.profile || []).length} filled</span>${waiting.length ? `<span class="is-warn">${waiting.length} to confirm</span>` : ''}</div>
      <p class="lb-about">Luna fills this in from what you tell her. Empty ones fill in when they come up; she won't quiz you. Tap a memory to confirm or forget it.</p>
      <p class="lb-health">${health.map(esc).join('<br>')}</p>
      <div class="lb-actions"><button type="button" class="lb-chip" data-l="selftest">${icon('checkCircle', 15)}Test my memory now</button><button type="button" class="lb-chip" data-l="export">Export everything</button></div>
      ${unsure.length ? `<section class="lb-slot is-waiting"><h3>Luna isn't sure</h3><ul>${unsure.map(f => `<li><button type="button" data-l="fact" data-id="${f.id}">${esc(youify(f.content))}<em>${esc(f.review)}</em></button></li>`).join('')}</ul></section>` : ''}
      ${waiting.length ? `<section class="lb-slot is-waiting"><h3>Waiting for you to confirm</h3><ul>${waiting.map(f => `<li><button type="button" data-l="fact" data-id="${f.id}">${esc(youify(f.content))}<em>Not confirmed yet</em></button></li>`).join('')}</ul></section>` : ''}
      <div class="lb-slots">${slots}</div></article>`
  }
  // Things Luna remembers about you that match the search words (plain word match: there are only a few hundred).
  function libFactHits(text) {
    const stop = new Set('the and for are was what when where how why who which with does did this that from have your about into can should would could you there their then than will just me my'.split(' '))
    const terms = text.toLowerCase().match(/[a-z0-9]{3,}/g)?.filter(t => !stop.has(t)) || []
    if (!terms.length) return []
    return (libGraph?.facts || []).map(f => {
      const words = f.content.toLowerCase().match(/[a-z0-9]{3,}/g) || []
      return { f, n: terms.filter(t => words.some(w => w.startsWith(t.slice(0, Math.max(4, t.length - 2))))).length }
    }).filter(x => x.n >= Math.min(2, terms.length)).sort((a, b) => b.n - a.n).slice(0, 5).map(x => x.f)
  }
  function libRefHtml(d) {
    return `<article class="lb-doc">
      <p class="lb-eyebrow">${icon('globe', 13)}${esc(d.collection || 'Reference')}</p>
      <h2>${esc(d.title)}</h2>
      <div class="lb-meta"><span>Reference collection</span><span class="is-ok">Offline on Luna’s server</span></div>
      <div class="lb-text">${libParas(d.text)}</div></article>`
  }
  async function libSearch(text) {
    libQuery = text
    libBusy = ''
    invalidateThread()
    libHits = []
    libRefHits = []
    libBusy = 'Searching…'
    drawLibraryView(false)
    const own = libRef ? Promise.resolve({ hits: [] })
      : kb('/search', { method: 'POST', body: JSON.stringify({ query: text, shelf: libShelf && libShelf !== '*' ? libShelf : null, k: 8 }) })
    const refs = libShelf && libShelf !== '*' ? Promise.resolve({ hits: [] })
      : kb('/reference/search', { method: 'POST', body: JSON.stringify({ query: text, collection: libRef || null, k: 6 }) }).catch(() => ({ hits: [] }))
    const [r, rr] = await Promise.all([own, refs])
    libBusy = ''
    libHits = r.hits
    libRefHits = rr.hits
    const found = [...new Set(libHits.map(h => h.doc_id)), ...libFactHits(text).map(f => `fact:${f.id}`)]
    galaxy.highlight(found)
    timeline.highlight(found)
    invalidateThread()
    drawLibraryView(true)
  }
  async function libSave(fn, busyText) {
    libBusy = busyText
    invalidateThread()
    drawLibraryView(false)
    try {
      const d = await fn()
      const docs = d.documents || [d]
      say(d.errors?.length ? `${d.errors[0].file}: ${d.errors[0].message}`
        : docs[0]?.duplicate ? `Already in your library: ${docs[0].title}` : `Saved ${docs.length > 1 ? `${docs.length} documents` : docs[0].title}`, 6000)
      libBusy = ''
      await refreshApp()
      if (docs.length && !docs[0].duplicate) { galaxy.highlight(docs.map(x => x.id)); timeline.highlight(docs.map(x => x.id)) }
    } catch (err) {
      libBusy = ''
      drawLibraryView(false)
      say(err.message, 9000)
    }
  }
  async function libSubmit(text) {
    const mode = libMode
    resetInput()
    setLibMode('search')
    try {
      if (mode === 'shelf') {
        const s = await kb('/shelves', { method: 'POST', body: JSON.stringify({ name: text }) })
        libShelf = s.id
        invalidateThread()
        await refreshApp()
        say(`Shelf “${s.name}” is ready`)
      } else if (mode === 'text') {
        libSave(() => kb('/documents/text', { method: 'POST', body: JSON.stringify({ text, shelf: saveShelf() }) }), 'Saving your text…')
      } else if (mode === 'link' || /^(https?:\/\/|www\.)\S+$/i.test(text)) {
        libSave(() => kb('/documents/url', { method: 'POST', body: JSON.stringify({ url: text, shelf: saveShelf() }) }), 'Reading the page…')
      } else await libSearch(text)
    } catch (err) { say(err.message, 8000) }
  }
  fileInput.addEventListener('change', () => {
    const files = [...fileInput.files]
    fileInput.value = ''
    if (!files.length) return
    const form = new FormData()
    files.forEach(f => form.append('files', f))
    if (saveShelf()) form.append('shelf', saveShelf())
    libSave(() => kb('/documents/file', { method: 'POST', body: form }), `Reading ${files.length > 1 ? `${files.length} files` : files[0].name}…`)
  })
  async function libClick(btn) {
    const act = btn.dataset.l
    if (act === 'shelf') { libShelf = btn.dataset.id; libQuery = ''; libHits = []; galaxy.focusShelf(libShelf); invalidateThread(); refreshApp(); return }
    if (act === 'open') { libOpen(btn.dataset.id, btn.dataset.mark || ''); return }
    if (act === 'ref') { libOpen(`ref:${btn.dataset.path}`, btn.dataset.mark || ''); return }
    if (act === 'fact') { libOpen(`fact:${btn.dataset.id}`); return }
    if (act === 'profile') { libOpen('profile'); return }
    const factId = () => encodeURIComponent(libView.slice(5))
    const reload = (msg, back = true) => { say(msg); libGraph = null; libEditing = false; if (back) libBack(); else { libDoc = null; invalidateThread() } refreshApp(true) }
    if (act === 'edit') { libEditing = true; invalidateThread(); drawLibraryView(); sheetBody.querySelector('.lb-edit')?.focus(); return }
    if (act === 'cancel-edit') { libEditing = false; invalidateThread(); drawLibraryView(); return }
    if (act === 'save-edit') {
      const text = sheetBody.querySelector('.lb-edit')?.value.trim()
      if (!text) { say("A memory can't be empty; forget it instead"); return }
      btn.disabled = true
      try { await kb(`/facts/${factId()}`, { method: 'PATCH', body: JSON.stringify({ content: text }) }); reload('Corrected', false) }
      catch (err) { say(err.message); btn.disabled = false }
      return
    }
    if (act === 'private') {
      btn.disabled = true
      try { await kb(`/facts/${factId()}`, { method: 'PATCH', body: JSON.stringify({ private: !libDoc?.private }) }); reload(libDoc?.private ? 'Luna will use it again' : 'Kept out of answers', false) }
      catch (err) { say(err.message); btn.disabled = false }
      return
    }
    if (act === 'forget-conv' && btn.dataset.armed !== '1') {
      btn.dataset.armed = '1'; btn.textContent = 'Tap again: forget all of it'
      setTimeout(() => { if (btn.isConnected) { btn.dataset.armed = ''; btn.textContent = 'Forget everything Luna learned from that conversation' } }, 4000)
      return
    }
    if (act === 'forget-conv') {
      btn.disabled = true
      try { const r = await kb(`/conversations/${encodeURIComponent(btn.dataset.id)}/forget`, { method: 'POST' }); reload(`Forgot ${r.forgotten.length} memor${r.forgotten.length === 1 ? 'y' : 'ies'} from that conversation`) }
      catch (err) { say(err.message); btn.disabled = false }
      return
    }
    if (act === 'selftest') {
      btn.disabled = true
      try { await kb('/memory/selftest', { method: 'POST' }); say('Testing… results here in a minute or two') }
      catch (err) { say(err.message); btn.disabled = false }
      return
    }
    if (act === 'export') {
      try {
        const data = await kb('/memory/export')
        const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 1)], { type: 'application/json' }))
        const a = Object.assign(document.createElement('a'), { href: url, download: `luna-memory-${new Date().toISOString().slice(0, 10)}.json` })
        document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 5000)
        say(`Exported ${data.memories.length} memories`)
      } catch (err) { say(err.message) }
      return
    }
    if (act === 'confirm') {
      btn.disabled = true
      try {
        await kb(`/facts/${encodeURIComponent(libView.slice(5))}/confirm`, { method: 'POST' })
        say('Confirmed')
        libGraph = null
        libBack()
        refreshApp()
      } catch (err) { say(err.message); btn.disabled = false }
      return
    }
    if (act === 'forget' && btn.dataset.armed !== '1') {
      btn.dataset.armed = '1'
      btn.textContent = 'Tap again to forget'
      setTimeout(() => { if (btn.isConnected) { btn.dataset.armed = ''; btn.innerHTML = `${icon('trash', 15)}Forget this` } }, 4000)
      return
    }
    if (act === 'forget') {
      btn.disabled = true
      try {
        await kb(`/facts/${encodeURIComponent(libView.slice(5))}`, { method: 'DELETE' })
        say('Forgotten')
        libGraph = null
        libBack()
        refreshApp()
      } catch (err) { say(err.message); btn.disabled = false }
      return
    }
    if (act === 'clear') { libBack(); return }
    if (act === 'all') { libShelf = '*'; libQuery = ''; libHits = []; invalidateThread(); refreshApp(); return }
    if (act === 'upload') { fileInput.click(); return }
    if (act === 'link' || act === 'text' || act === 'newshelf') { setLibMode(act === 'newshelf' ? 'shelf' : act); input.focus(); return }
    if (act === 'move') { libMoving = !libMoving; invalidateThread(); drawLibraryView(false); return }
    if (act === 'delete' && btn.dataset.armed !== '1') {
      btn.dataset.armed = '1'
      btn.textContent = 'Tap again to delete'
      setTimeout(() => { if (btn.isConnected) { btn.dataset.armed = ''; btn.innerHTML = icon('trash', 16) } }, 4000)
      return
    }
    btn.disabled = true
    try {
      if (act === 'moveto') {
        const d = await kb(`/documents/${encodeURIComponent(libView)}`, { method: 'PATCH', body: JSON.stringify({ shelf: btn.dataset.id }) })
        libDoc = { ...libDoc, ...d }
        libMoving = false
        say(`Moved to ${shelfName(d.shelf_id)}`)
        libGraph = null
        refreshApp()
      } else if (act === 'delete') {
        await kb(`/documents/${encodeURIComponent(libView)}`, { method: 'DELETE' })
        say('Deleted')
        libBack()
        refreshApp()
      }
    } catch (err) { say(err.message) } finally { btn.disabled = false }
  }
  function libOpen(id, mark = '') {
    libEditing = false
    libView = id
    libMark = mark
    libDoc = null
    libMoving = false
    invalidateThread()
    sheetBody.innerHTML = '<p class="vop-empty">Opening…</p>'
    refreshApp(true)
  }

  // The constellation. Plain canvas, perspective-projected points; a few hundred points and lines,
  // batched into a handful of strokes per frame so it stays smooth on an old phone.
  const galaxy = (() => {
    const el = document.createElement('div')
    el.className = 'lb-sky'
    el.innerHTML = '<canvas></canvas><p class="lb-sky-hint">Core: you, then your passages · outer: articles</p>'
    const cv = el.querySelector('canvas')
    const ctx = cv.getContext('2d')
    let W = 0, H = 0, dpr = 1, raf = 0, born = 0
    let core = [], coreLinks = [], dust = [], dustLinks = [], nodes = [], links = [], hubs = [], refs = [], coreDot = 1.2
    let you = [], youLinks = []
    let rotY = 0.7, rotX = -0.32, velY = 0.0018, drag = null, aim = null, lift = 0
    let lit = new Set()
    let seed = 7
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647
    const hash = s => { let h = 2166136261; for (const c of String(s)) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return (h >>> 0) / 4294967296 }
    const fib = (i, n) => { const y = 1 - ((i + 0.5) / n) * 2, r = Math.sqrt(1 - y * y), t = i * 2.399963; return [Math.cos(t) * r, y, Math.sin(t) * r] }
    const scale = (p, k) => [p[0] * k, p[1] * k, p[2] * k]
    function nearest(pts, k, maxD) {
      const out = [], seen = new Set()
      pts.forEach((a, i) => {
        pts.map((b, j) => [j, Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2])])
          .filter(([j, d]) => j !== i && d < maxD).sort((x, y) => x[1] - y[1]).slice(0, k)
          .forEach(([j]) => { const key = i < j ? `${i}-${j}` : `${j}-${i}`; if (!seen.has(key)) { seen.add(key); out.push([i, j]) } })
      })
      return out
    }
    function load(g) {
      seed = 7
      // The core: one point per passage of your library (sampled past 330), so it grows as the library does.
      const pts = g.points || [], n = pts.length
      const cr = n ? 0.1 + 0.2 * Math.min(1, Math.sqrt(n / 160)) : 0
      core = pts.map((pt, i) => ({ ...pt, p: n === 1 ? [0, 0, 0] : scale(fib(i, n), cr * (0.95 + rnd() * 0.08)) }))
      const gap = n > 1 ? cr * 3.6 / Math.sqrt(n) : 0
      coreLinks = n > 4 ? nearest(core.map(c => c.p), 3, gap * 1.7) : core.slice(1).map((_, i) => [i, i + 1])
      coreDot = n < 40 ? 2.2 : n < 120 ? 1.6 : 1.2
      // Innermost: you. One warm point per thing Luna remembers about you, grouped by kind (category bands).
      const facts = g.facts || [], fr = facts.length ? Math.min(0.13, 0.05 + 0.012 * Math.sqrt(facts.length)) : 0
      you = facts.map((f, i) => ({ ...f, p: facts.length === 1 ? [0, 0, 0] : scale(fib(i, facts.length), fr) }))
      youLinks = you.length > 3 ? nearest(you.map(f => f.p), 2, fr * 1.2).filter(([a, b]) => you[a].category === you[b].category)
        : you.slice(1).map((_, i) => [i, i + 1])
      const shelves = g.shelves.filter(s => s.documents) .concat(g.nodes.length ? [] : g.shelves)
      hubs = shelves.map((s, i) => ({ id: s.id, name: s.name, p: scale(fib(i, Math.max(shelves.length, 4)), 0.82) }))
      const hubOf = Object.fromEntries(hubs.map(h => [h.id, h]))
      nodes = g.nodes.map(d => {
        const h = hubOf[d.shelf_id], a = hash(d.id) * Math.PI * 2, b = 0.25 + hash(`${d.id}b`) * 0.6
        const off = [Math.cos(a) * b, (hash(`${d.id}c`) - 0.5) * 0.95, Math.sin(a) * b]
        const p = h ? [h.p[0] + off[0], h.p[1] + off[1], h.p[2] + off[2]] : off
        const len = Math.hypot(...p) || 1
        return { ...d, hub: h, p: scale(p, (0.58 + hash(`${d.id}r`) * 0.4) / len) }
      })
      const at = Object.fromEntries(nodes.map((d, i) => [d.id, i]))
      links = g.edges.filter(e => e.a in at && e.b in at).map(e => [at[e.a], at[e.b], e.w])
      // Reference collections: big outer hubs, offset from the shelves, sized by how many articles they hold.
      const cols = g.collections || []
      refs = cols.map((c, i) => {
        const f = fib(i, Math.max(cols.length, 6)), a = 1.1
        return { ...c, p: scale([f[0] * Math.cos(a) - f[2] * Math.sin(a), f[1] * 0.8, f[0] * Math.sin(a) + f[2] * Math.cos(a)], 1.22),
                 size: 10 + Math.log10(Math.max(10, c.articles)) * 3 }
      })
      const big = n => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}K` : String(n)
      refs.forEach(r => { r.count = big(r.articles) })
      // The outer web: real reference articles (recently opened ones first), each around its collection's hub.
      const refAt = Object.fromEntries(refs.map((r, i) => [r.book, i]))
      dust = (g.articles || []).filter(a => a.hub in refAt).map(a => {
        const ri = refAt[a.hub], r = refs[ri], ang = hash(a.path) * Math.PI * 2, d = 0.13 + hash(`${a.path}d`) * 0.24
        return { ...a, ri, label: a.title.length > 20 ? `${a.title.slice(0, 19)}…` : a.title,
                 p: [r.p[0] + Math.cos(ang) * d, r.p[1] + (hash(`${a.path}y`) - 0.5) * d * 1.4, r.p[2] + Math.sin(ang) * d] }
      })
      dustLinks = nearest(dust.map(d => d.p), 1, 0.3).filter(([a, b]) => dust[a].ri === dust[b].ri)
      born = performance.now()
    }
    // Rotate (Y then X) and project; z grows towards the viewer.
    let cy = 0, sy = 0, cx = 0, sx = 0, R = 1, ox = 0, oy = 0
    function project(p, out) {
      const x1 = p[0] * cy - p[2] * sy, z1 = p[0] * sy + p[2] * cy
      const y2 = p[1] * cx - z1 * sx, z2 = p[1] * sx + z1 * cx
      const k = 3.2 / (3.2 - z2)
      out[0] = ox + x1 * k * R; out[1] = oy + y2 * k * R; out[2] = z2; out[3] = k
      return out
    }
    function size() {
      const w = el.clientWidth, h = el.clientHeight
      dpr = Math.min(2, window.devicePixelRatio || 1)
      if (w !== W || h !== H) { W = w; H = h; cv.width = w * dpr; cv.height = h * dpr }
    }
    function strokeBatch(pairs, P, color, alphaOf) {
      const buckets = [[], [], []]
      for (const [a, b, w] of pairs) {
        const z = (P[a][2] + P[b][2]) / 2
        buckets[z < -0.25 ? 0 : z < 0.25 ? 1 : 2].push([a, b, w])
      }
      buckets.forEach((list, i) => {
        if (!list.length) return
        ctx.strokeStyle = `rgba(${color},${alphaOf(i)})`
        ctx.beginPath()
        for (const [a, b] of list) { ctx.moveTo(P[a][0], P[a][1]); ctx.lineTo(P[b][0], P[b][1]) }
        ctx.stroke()
      })
    }
    const depthA = z => 0.25 + 0.75 * Math.max(0, Math.min(1, (z + 1.1) / 2.2))
    function frame(t) {
      raf = 0
      if (!el.isConnected || !showing() || !active() || libView || document.hidden) return
      size()
      if (!W || !H) { raf = requestAnimationFrame(frame); return }
      if (aim) {
        let dy = ((aim.y - rotY + Math.PI) % (Math.PI * 2) + Math.PI * 2) % (Math.PI * 2) - Math.PI
        rotY += dy * 0.08
        rotX += (aim.x - rotX) * 0.08
        if (Math.abs(dy) < 0.002 && Math.abs(aim.x - rotX) < 0.002) aim = null
      } else if (!drag) {
        rotY += velY
        velY += (0.0018 - velY) * 0.02                     // drag momentum fades back to the idle drift
      }
      const fade = Math.min(1, (t - born) / 900)
      cy = Math.cos(rotY); sy = Math.sin(rotY); cx = Math.cos(rotX); sx = Math.sin(rotX)
      // With a panel open the sphere glides up and shrinks a little, so it stays in view above it.
      lift += ((sheet.classList.contains('lb-panel-open') ? 1 : 0) - lift) * 0.08
      R = Math.min(W * 0.46, H * 0.34) * (1 - 0.3 * lift); ox = W / 2; oy = H * (0.49 - 0.22 * lift)
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, W, H)
      ctx.globalAlpha = fade
      ctx.lineWidth = 0.6
      // Shelf hubs: soft navy glows behind everything.
      const HP = hubs.map(h => project(h.p, []))
      HP.forEach((q, i) => {
        const r = 30 * q[3]
        const g = ctx.createRadialGradient(q[0], q[1], 0, q[0], q[1], r)
        g.addColorStop(0, `rgba(70,105,190,${0.42 * depthA(q[2])})`); g.addColorStop(1, 'rgba(40,60,120,0)')
        ctx.fillStyle = g
        ctx.beginPath(); ctx.arc(q[0], q[1], r, 0, Math.PI * 2); ctx.fill()
      })
      const RP = refs.map(c => project(c.p, []))
      ctx.strokeStyle = 'rgba(190,170,255,0.10)'
      ctx.beginPath()
      RP.forEach(q => { ctx.moveTo(q[0], q[1]); ctx.lineTo(ox, oy) })
      ctx.stroke()
      RP.forEach((q, i) => {
        const r = refs[i].size * q[3] * 2.2, a = depthA(q[2])
        const g = ctx.createRadialGradient(q[0], q[1], 0, q[0], q[1], r)
        g.addColorStop(0, `rgba(150,120,255,${0.38 * a})`); g.addColorStop(1, 'rgba(90,60,180,0)')
        ctx.fillStyle = g
        ctx.beginPath(); ctx.arc(q[0], q[1], r, 0, Math.PI * 2); ctx.fill()
        ctx.strokeStyle = `rgba(220,210,255,${0.45 * a})`; ctx.lineWidth = 0.8
        ctx.beginPath(); ctx.arc(q[0], q[1], refs[i].size * q[3] * 0.55, 0, Math.PI * 2); ctx.stroke()
        ctx.fillStyle = `rgba(245,240,255,${0.9 * a})`
        ctx.beginPath(); ctx.arc(q[0], q[1], 1.8 * q[3], 0, Math.PI * 2); ctx.fill()
      })
      ctx.lineWidth = 0.6
      const DP = dust.map(d => project(d.p, []))
      ctx.strokeStyle = 'rgba(200,190,255,0.07)'
      ctx.beginPath()
      dust.forEach((d, i) => { ctx.moveTo(DP[i][0], DP[i][1]); ctx.lineTo(RP[d.ri][0], RP[d.ri][1]) })
      ctx.stroke()
      strokeBatch(dustLinks, DP, '255,255,255', i => [0.05, 0.09, 0.14][i])
      const CP = core.map(c => project(c.p, []))
      strokeBatch(coreLinks, CP, '255,255,255', i => [0.1, 0.22, 0.42][i])
      const NP = nodes.map(d => project(d.p, []))
      // Spokes: each document to its shelf hub, then document-to-document similarity.
      ctx.strokeStyle = 'rgba(150,175,235,0.13)'
      ctx.beginPath()
      nodes.forEach((d, i) => { const h = d.hub && HP[hubs.indexOf(d.hub)]; if (h) { ctx.moveTo(NP[i][0], NP[i][1]); ctx.lineTo(h[0], h[1]) } })
      ctx.stroke()
      ctx.lineWidth = 0.8
      strokeBatch(links, NP, '255,255,255', i => [0.16, 0.3, 0.52][i])
      if (lit.size) {
        ctx.strokeStyle = 'rgba(190,210,255,0.8)'
        ctx.beginPath()
        for (const [a, b] of links) if (lit.has(nodes[a].id) || lit.has(nodes[b].id)) { ctx.moveTo(NP[a][0], NP[a][1]); ctx.lineTo(NP[b][0], NP[b][1]) }
        ctx.stroke()
      }
      ctx.fillStyle = '#fff'
      CP.forEach((q, i) => {
        const on = lit.has(core[i].doc_id), s = on ? coreDot + 1 : coreDot
        ctx.globalAlpha = fade * (on ? 1 : 0.2 + 0.8 * depthA(q[2]))
        ctx.fillRect(q[0] - s / 2, q[1] - s / 2, s, s)
      })
      const YP = you.map(f => project(f.p, []))
      strokeBatch(youLinks, YP, '255,200,140', i => [0.18, 0.32, 0.5][i])
      if (you.length) {
        const g = ctx.createRadialGradient(ox, oy, 0, ox, oy, 70 * (R / 300))
        g.addColorStop(0, 'rgba(255,180,110,0.16)'); g.addColorStop(1, 'rgba(255,160,90,0)')
        ctx.globalAlpha = fade; ctx.fillStyle = g
        ctx.beginPath(); ctx.arc(ox, oy, 70 * (R / 300), 0, Math.PI * 2); ctx.fill()
      }
      YP.forEach((q, i) => {
        const on = lit.has(`fact:${you[i].id}`), s = on ? 4 : 2.4, waiting = !!you[i].waiting && !on
        ctx.globalAlpha = fade * (on ? 1 : (waiting ? 0.6 : 1) * (0.35 + 0.65 * depthA(q[2])))
        ctx.fillStyle = ctx.strokeStyle = on ? '#fff' : '#ffc98a'
        ctx.beginPath(); ctx.arc(q[0], q[1], (waiting ? 2.6 : s) / 2 * q[3], 0, Math.PI * 2)
        if (waiting) { ctx.lineWidth = 0.9; ctx.stroke() } else ctx.fill()
      })
      ctx.fillStyle = '#fff'
      dust.forEach((d, i) => {
        const q = DP[i], a = depthA(q[2]), s = d.recent ? 2.4 : 1.6
        ctx.globalAlpha = fade * a * (d.recent ? 0.95 : 0.7)
        ctx.fillStyle = d.recent ? '#d9d0ff' : '#fff'
        ctx.fillRect(q[0] - s / 2, q[1] - s / 2, s, s)
      })
      ctx.fillStyle = '#fff'
      // Labels never overlap: each claims a box; a later one that would collide is left out.
      const taken = []
      const claim = (x, y, w) => {
        const box = [x - 2, y - 10, x + w + 2, y + 3]
        if (taken.some(b => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) return false
        taken.push(box)
        return true
      }
      ctx.font = '700 9.5px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
      if (you.length) {
        const name = `YOU · ${you.filter(f => !f.waiting).length}`, x = ox + Math.max(14, 0.13 * R) + 8
        if (claim(x, oy + 3, ctx.measureText(name).width)) {
          ctx.globalAlpha = fade * 0.85; ctx.fillStyle = '#ffc98a'; ctx.fillText(name, x, oy + 3); ctx.fillStyle = '#fff'
        }
      }
      RP.forEach((q, i) => {
        if (q[2] < -0.6) return
        const name = `${refs[i].title.toUpperCase()} ${refs[i].count}`
        const x = q[0] + refs[i].size * q[3] * 0.55 + 6
        if (!claim(x, q[1] + 3, ctx.measureText(name).width)) return
        ctx.globalAlpha = fade * depthA(q[2]) * 0.85
        ctx.fillStyle = '#cbbcff'
        ctx.fillText(name, x, q[1] + 3)
      })
      ctx.font = '600 9.5px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
      HP.forEach((q, i) => {
        if (q[2] < -0.45) return
        const name = hubs[i].name.toUpperCase()
        if (!claim(q[0] + 10, q[1] + 3, ctx.measureText(name).width)) return
        ctx.globalAlpha = fade * depthA(q[2]) * 0.75
        ctx.fillStyle = '#9fb6ff'
        ctx.fillText(name, q[0] + 10, q[1] + 3)
      })
      const pulse = 0.5 + 0.5 * Math.sin(t / 260)
      ctx.font = '9px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
      const order = nodes.map((_, i) => i).sort((x, y) => (lit.has(nodes[y].id) - lit.has(nodes[x].id)) || NP[y][2] - NP[x][2])
      order.forEach(i => {
        const d = nodes[i], q = NP[i], a = depthA(q[2]), on = lit.has(d.id)
        const r = (1.6 + Math.min(2.2, Math.sqrt(d.passages || 1) * 0.35)) * q[3]
        if (on) {
          ctx.globalAlpha = fade * (0.35 + 0.35 * pulse)
          ctx.strokeStyle = '#cfdcff'; ctx.lineWidth = 1
          ctx.beginPath(); ctx.arc(q[0], q[1], r + 5 + pulse * 3, 0, Math.PI * 2); ctx.stroke()
        }
        ctx.globalAlpha = fade * (on ? 1 : a)
        ctx.fillStyle = on ? '#fff' : d.embedded ? '#f2f4f8' : '#8d93a3'
        ctx.beginPath(); ctx.arc(q[0], q[1], r, 0, Math.PI * 2); ctx.fill()
        const label = d.title.length > 22 ? `${d.title.slice(0, 21)}…` : d.title
        if ((on || q[2] > -0.15 || nodes.length <= 12) && claim(q[0] + r + 4, q[1] + 3, ctx.measureText(label).width)) {
          ctx.globalAlpha = fade * (on ? 0.95 : a * 0.55)
          ctx.fillText(label, q[0] + r + 4, q[1] + 3)
        }
        ctx.fillStyle = '#fff'
      })
      // Article titles on the outer web: last, and only where there's room (recently opened ones first).
      ctx.font = '8px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
      dust.forEach((d, i) => {
        const q = DP[i]
        if (q[2] < -0.3 || !claim(q[0] + 4, q[1] - 3, ctx.measureText(d.label).width)) return
        ctx.globalAlpha = fade * depthA(q[2]) * (d.recent ? 0.6 : 0.3)
        ctx.fillStyle = d.recent ? '#d9d0ff' : '#fff'
        ctx.fillText(d.label, q[0] + 4, q[1] - 3)
      })
      ctx.fillStyle = '#fff'
      ctx.globalAlpha = 1
      raf = requestAnimationFrame(frame)
    }
    function start() { if (!raf) raf = requestAnimationFrame(frame) }
    function turnTo(p) {
      const y = Math.atan2(p[0], p[2])
      const z1 = p[0] * Math.sin(y) + p[2] * Math.cos(y)
      aim = { y, x: Math.max(-1.1, Math.min(1.1, Math.atan2(p[1], z1))) }
    }
    function highlight(ids) {
      lit = new Set(ids)
      const first = nodes.find(d => lit.has(d.id)) || you.find(f => lit.has(`fact:${f.id}`))
      if (first) turnTo(first.p)
    }
    function focusShelf(id) { const h = hubs.find(x => x.id === id); if (h) turnTo(h.p) }
    // Drag to turn (with momentum); a tap opens the nearest document, or a hub's shelf.
    cv.addEventListener('pointerdown', e => {
      e.stopPropagation()
      cv.setPointerCapture?.(e.pointerId)
      aim = null
      drag = { x: e.clientX, y: e.clientY, ry: rotY, rx: rotX, moved: false, lastX: e.clientX, lastT: performance.now() }
    })
    cv.addEventListener('pointermove', e => {
      if (!drag) return
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y
      if (Math.abs(dx) + Math.abs(dy) > 6) drag.moved = true
      rotY = drag.ry + dx * 0.008
      rotX = Math.max(-1.2, Math.min(1.2, drag.rx + dy * 0.006))
      const now = performance.now()
      velY = ((e.clientX - drag.lastX) * 0.008) / Math.max(1, (now - drag.lastT) / 16.7)
      drag.lastX = e.clientX; drag.lastT = now
    })
    const release = e => {
      if (!drag) return
      const tap = !drag.moved
      drag = null
      velY = Math.max(-0.06, Math.min(0.06, velY))
      if (!tap) return
      const b = cv.getBoundingClientRect(), x = e.clientX - b.left, y = e.clientY - b.top
      let best = null, bestD = 26
      nodes.forEach(d => { const q = project(d.p, []); const dd = Math.hypot(q[0] - x, q[1] - y) - q[2] * 4; if (dd < bestD) { best = d; bestD = dd } })
      if (best) { libOpen(best.id); return }
      const near = (list, r) => {
        let hit = null, hitD = r
        list.forEach(item => { const q = project(item.p, []); const dd = Math.hypot(q[0] - x, q[1] - y); if (q[2] > -0.5 && dd < hitD) { hit = item; hitD = dd } })
        return hit
      }
      const fact = near(you, 11)
      if (fact) { libOpen(`fact:${fact.id}`); return }
      const art = near(dust, 14)
      if (art) { libOpen(`ref:${art.path}`); return }
      const pas = near(core, 10)
      if (pas) { libOpen(pas.doc_id, pas.mark); return }
      const col = refs.find(c => { const q = project(c.p, []); return Math.hypot(q[0] - x, q[1] - y) < 34 })
      if (col) {
        libRef = col.book; libShelf = ''; libQuery = ''; libHits = []; libRefHits = []
        setLibMode('search'); input.placeholder = `Search ${col.title}…`
        turnTo(col.p); invalidateThread(); drawLibraryView(true)
        return
      }
      const hub = hubs.find(h => { const q = project(h.p, []); return Math.hypot(q[0] - x, q[1] - y) < 30 })
      if (hub) { libShelf = hub.id; libQuery = ''; libHits = []; turnTo(hub.p); invalidateThread(); refreshApp() }
    }
    cv.addEventListener('pointerup', release)
    cv.addEventListener('pointercancel', () => { drag = null })
    el.addEventListener('touchstart', e => e.stopPropagation(), { passive: true })
    document.addEventListener('visibilitychange', () => { if (!document.hidden && el.isConnected) start() })
    return { el, load, start, highlight, focusShelf }
  })()

  // The timeline: the same knowledge laid out in time. One trunk; a branch forks off it for each shelf
  // (documents, above) and each kind of memory (below), at the moment its first item arrived. Faint
  // threads join similar documents, and memories learned in the same conversation, across branches.
  // Drag or scroll to move through time, pinch or Ctrl+scroll to zoom, double-click to see it all.
  const timeline = (() => {
    const el = document.createElement('div')
    el.className = 'lb-sky lb-time'
    el.innerHTML = '<canvas></canvas>'
    const cv = el.querySelector('canvas')
    const ctx = cv.getContext('2d')
    const DAY = 86400
    const MONO = 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
    let W = 0, H = 0, dpr = 1, raf = 0, born = 0, dirty = true
    let branches = [], items = [], links = [], t0 = 0, t1 = 1, view = null
    let lit = new Set(), hover = null, drag = null
    const pointers = new Map()

    function load(g) {
      const now = Date.now() / 1000
      const shelfNames = Object.fromEntries((g.shelves || []).map(s => [s.id, s.name]))
      const docs = (g.nodes || []).filter(d => d.created || d.updated).map(d => ({
        id: d.id, title: d.title, t: d.created || d.updated, lane: `s:${d.shelf_id}`, fact: false,
        weight: d.passages || 1, dim: !d.embedded }))
      const facts = (g.facts || []).filter(f => f.learned || f.updated).map(f => ({
        id: `fact:${f.id}`, title: youify(f.content), t: f.learned || f.updated, lane: `f:${f.category}`, fact: true,
        waiting: Boolean(f.waiting), conv: f.conversation }))
      const by = new Map()
      for (const it of [...docs, ...facts]) { if (!by.has(it.lane)) by.set(it.lane, []); by.get(it.lane).push(it) }
      const make = ([key, list]) => {
        list.sort((a, b) => a.t - b.t)
        const fact = key.startsWith('f:'), id = key.slice(2)
        return { key, fact, items: list, start: list[0].t, name: fact ? FACT_KIND[id] || id : shelfNames[id] || id }
      }
      const up = [...by].filter(([k]) => k.startsWith('s:')).map(make).sort((a, b) => a.start - b.start)
      const down = [...by].filter(([k]) => k.startsWith('f:')).map(make).sort((a, b) => a.start - b.start)
      up.forEach((b, i) => { b.side = -1; b.rank = i + 1 })
      down.forEach((b, i) => { b.side = 1; b.rank = i + 1 })
      branches = [...up, ...down]
      items = branches.flatMap(b => b.items.map(it => Object.assign(it, { branch: b })))
      const at = Object.fromEntries(items.map(it => [it.id, it]))
      links = (g.edges || []).map(e => [at[e.a], at[e.b], false]).filter(([a, b]) => a && b)
      const conv = new Map()
      facts.forEach(f => { if (f.conv) { if (!conv.has(f.conv)) conv.set(f.conv, []); conv.get(f.conv).push(f) } })
      conv.forEach(list => { list.sort((a, b) => a.t - b.t); for (let i = 1; i < list.length; i++) links.push([list[i - 1], list[i], true]) })
      t0 = items.length ? Math.min(...items.map(i => i.t)) : now - 30 * DAY
      t1 = now
      if (!view) fit()
      born = performance.now()
      dirty = true
    }
    // Opens on where most of it is (a lone early item doesn't squash the rest against the right);
    // double-click shows everything. Room is left past "now" for the newest titles.
    function fit(all = false) {
      const ts = items.map(i => i.t).sort((a, b) => a - b)
      const from = all || ts.length < 8 ? t0 : ts[Math.floor(ts.length * 0.1)]
      const span = Math.max(t1 - from, DAY)
      view = { a: from - span * 0.1, b: t1 + span * 0.28 }
      dirty = true
    }
    const X = t => (t - view.a) / (view.b - view.a) * W
    const T = x => view.a + x / W * (view.b - view.a)
    let top = 0, bottom = 0, trunkY = 0, gap = 0
    function layout() {
      const sheetOpen = sheet.classList.contains('lb-panel-open')
      top = 104
      bottom = H - (sheetOpen ? Math.min(H * 0.56, 520) + 40 : 150)
      if (bottom - top < 120) bottom = top + 120
      const up = branches.filter(b => b.side < 0).length, down = branches.length - up
      trunkY = top + (bottom - top) * (up + 0.5) / (up + down + 1)
      gap = Math.max(14, Math.min(54, (trunkY - top) / (up + 0.5), (bottom - trunkY) / (down + 0.5)))
    }
    const laneY = b => trunkY + b.side * b.rank * gap
    function place() {
      for (const b of branches) {
        let lastX = -1e9, k = 0
        const y = laneY(b)
        for (const it of b.items) {
          const x = X(it.t)
          k = x - lastX < 7 ? Math.min(k + 1, 6) : 0
          if (!k) lastX = x
          it.x = x
          it.y = y + (k ? (k % 2 ? -1 : 1) * Math.ceil(k / 2) * 4.5 : 0)
        }
      }
    }
    function size() {
      const w = el.clientWidth, h = el.clientHeight
      dpr = Math.min(2, window.devicePixelRatio || 1)
      if (w !== W || h !== H) { W = w; H = h; cv.width = w * dpr; cv.height = h * dpr; dirty = true }
    }
    // Calendar ticks: days, weeks or months, as many as fit.
    function ticks() {
      const pxPerDay = W / ((view.b - view.a) / DAY), out = []
      const steps = [1, 2, 7, 14, 30, 91, 182, 365]
      const step = steps.find(s => s * pxPerDay >= 86) || 730
      const d = new Date(view.a * 1000)
      d.setHours(0, 0, 0, 0)
      if (step >= 30) {
        const months = step >= 365 ? 12 : Math.round(step / 30)
        d.setDate(1)
        d.setMonth(Math.floor(d.getMonth() / months) * months)
        while (d.getTime() / 1000 < view.b) {
          const t = d.getTime() / 1000
          out.push([t, d.getMonth() === 0 || months >= 12 ? String(d.getFullYear()) : d.toLocaleDateString(undefined, { month: 'short' })])
          d.setMonth(d.getMonth() + months)
        }
      } else {
        if (step === 7 || step === 14) d.setDate(d.getDate() - d.getDay())
        while (d.getTime() / 1000 < view.b) {
          out.push([d.getTime() / 1000, d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })])
          d.setDate(d.getDate() + step)
        }
      }
      return out
    }
    function frame(now) {
      raf = 0
      if (!el.isConnected || !showing() || !active() || libView || document.hidden) return
      size()
      if (!W || !H || !view) { raf = requestAnimationFrame(frame); return }
      const grow = Math.min(1, (now - born) / 1100)
      if (dirty || grow < 1 || lit.size || drag) draw(now, grow)
      raf = requestAnimationFrame(frame)
    }
    function draw(now, grow) {
      dirty = false
      layout()
      place()
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, W, H)
      const ease = 1 - Math.pow(1 - grow, 3)
      // Time grid and its labels along the bottom.
      ctx.font = `600 9.5px ${MONO}`
      ctx.textAlign = 'center'
      ticks().forEach(([t, label]) => {
        const x = X(t)
        ctx.globalAlpha = 0.05
        ctx.fillStyle = '#fff'
        ctx.fillRect(Math.round(x), top - 20, 1, bottom - top + 34)
        ctx.globalAlpha = 0.42
        ctx.fillStyle = '#c9d2e6'
        ctx.fillText(label.toUpperCase(), x, bottom + 32)
      })
      ctx.textAlign = 'left'
      ctx.save()
      ctx.beginPath()
      ctx.rect(0, 0, W * ease, H)
      ctx.clip()
      // The trunk, from the first thing Luna learned to now.
      const nowX = X(t1)
      ctx.globalAlpha = 0.55
      ctx.strokeStyle = '#e8ecf6'
      ctx.lineWidth = 1.6
      ctx.beginPath(); ctx.moveTo(X(t0) - 60, trunkY); ctx.lineTo(nowX, trunkY); ctx.stroke()
      // Branches: fork off the trunk, then run alongside it to now.
      for (const b of branches) {
        const y = laneY(b), sx = X(b.start), fx = sx - Math.min(46, gap * 1.6)
        ctx.globalAlpha = 0.45
        ctx.strokeStyle = b.fact ? '#ffc98a' : '#9fb6ff'
        ctx.lineWidth = 1.1
        ctx.beginPath()
        ctx.moveTo(fx, trunkY)
        ctx.bezierCurveTo((fx + sx) / 2, trunkY, (fx + sx) / 2, y, sx, y)
        ctx.lineTo(nowX, y)
        ctx.stroke()
      }
      // Threads across branches: similar documents (cool), one conversation's memories (warm).
      ctx.lineWidth = 0.8
      for (const [a, b, warm] of links) {
        const on = lit.has(a.id) || lit.has(b.id) || hover === a || hover === b
        if (a.branch === b.branch && !on) continue
        if (Math.max(a.x, b.x) < -40 || Math.min(a.x, b.x) > W + 40) continue
        ctx.globalAlpha = on ? 0.75 : warm ? 0.16 : 0.09
        ctx.strokeStyle = warm ? '#ffc98a' : '#dfe6ff'
        const my = (a.y + b.y) / 2
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.bezierCurveTo(a.x, my, b.x, my, b.x, b.y); ctx.stroke()
      }
      // The items.
      const pulse = 0.5 + 0.5 * Math.sin(now / 260)
      for (const it of items) {
        if (it.x < -10 || it.x > W + 10) continue
        const on = lit.has(it.id) || hover === it
        const r = it.fact ? 2.6 : 2.2 + Math.min(2.4, Math.sqrt(it.weight) * 0.35)
        if (lit.has(it.id)) {
          ctx.globalAlpha = 0.35 + 0.35 * pulse
          ctx.strokeStyle = '#cfdcff'; ctx.lineWidth = 1
          ctx.beginPath(); ctx.arc(it.x, it.y, r + 5 + pulse * 3, 0, Math.PI * 2); ctx.stroke()
        }
        ctx.globalAlpha = on ? 1 : it.waiting ? 0.7 : 0.92
        ctx.fillStyle = ctx.strokeStyle = on ? '#fff' : it.fact ? '#ffc98a' : it.dim ? '#8d93a3' : '#f2f4f8'
        ctx.beginPath(); ctx.arc(it.x, it.y, on ? r + 1 : r, 0, Math.PI * 2)
        if (it.waiting && !on) { ctx.lineWidth = 1; ctx.stroke() } else ctx.fill()
      }
      // Now.
      ctx.globalAlpha = 0.5
      ctx.strokeStyle = '#fff'
      ctx.setLineDash([2, 4]); ctx.lineWidth = 1
      ctx.beginPath(); ctx.moveTo(nowX, top - 24); ctx.lineTo(nowX, bottom + 14); ctx.stroke()
      ctx.setLineDash([])
      ctx.fillStyle = '#fff'
      ctx.beginPath(); ctx.arc(nowX, trunkY, 3.2, 0, Math.PI * 2); ctx.fill()
      ctx.restore()
      // Labels never overlap: each claims a box; one that would collide is left out.
      const taken = []
      const claim = (x, y, w) => {
        const box = [x - 3, y - 10, x + w + 3, y + 3]
        if (taken.some(q => box[0] < q[2] && box[2] > q[0] && box[1] < q[3] && box[3] > q[1])) return false
        taken.push(box)
        return true
      }
      ctx.globalAlpha = 1
      ctx.font = `700 9.5px ${MONO}`
      ctx.fillStyle = '#e8ecf6'
      ctx.globalAlpha = 0.7 * ease
      const trunkLabel = `ALL KNOWLEDGE · ${items.length}`
      const tx = Math.max(10, X(t0) - 56)
      if (claim(tx, trunkY - 8, ctx.measureText(trunkLabel).width)) ctx.fillText(trunkLabel, tx, trunkY - 8)
      if (nowX > 0 && nowX < W - 30 && claim(nowX - 12, top - 30, 24)) { ctx.globalAlpha = 0.6 * ease; ctx.fillText('NOW', nowX - 11, top - 30) }
      ctx.font = `600 9.5px ${MONO}`
      for (const b of branches) {
        const name = `${b.name.toUpperCase()} · ${b.items.length}`
        const x = Math.max(10, Math.min(X(b.start) + 6, nowX - ctx.measureText(name).width - 8)), y = laneY(b) - 8
        if (!claim(x, y, ctx.measureText(name).width)) continue
        ctx.globalAlpha = 0.8 * ease
        ctx.fillStyle = b.fact ? '#ffc98a' : '#9fb6ff'
        ctx.fillText(name, x, y)
      }
      // Item titles where there's room: highlighted ones first, then the newest.
      ctx.font = `9px ${MONO}`
      const order = items.filter(it => it.x > 0 && it.x < W).sort((a, b) => (lit.has(b.id) - lit.has(a.id)) || b.t - a.t)
      for (const it of order) {
        if (it === hover) continue
        const label = it.title.length > 26 ? `${it.title.slice(0, 25)}…` : it.title
        const w = ctx.measureText(label).width
        if (!claim(it.x + 6, it.y + 13, w)) continue
        ctx.globalAlpha = (lit.has(it.id) ? 0.95 : 0.5) * ease
        ctx.fillStyle = it.fact ? '#ffe2c2' : '#f2f4f8'
        ctx.fillText(label, it.x + 6, it.y + 13)
      }
      // Hover: the whole title and when it arrived, in a small pill.
      if (hover) {
        const when = new Date(hover.t * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
        const title = hover.title.length > 70 ? `${hover.title.slice(0, 69)}…` : hover.title
        ctx.font = `600 12px system-ui, sans-serif`
        const w1 = ctx.measureText(title).width
        ctx.font = `600 9.5px ${MONO}`
        const sub = `${hover.branch.name.toUpperCase()} · ${when.toUpperCase()}`
        const w = Math.max(w1, ctx.measureText(sub).width) + 22
        const x = Math.max(8, Math.min(W - w - 8, hover.x - w / 2)), y = hover.y + (hover.y > trunkY ? 14 : -58)
        ctx.globalAlpha = 0.94
        ctx.fillStyle = '#10131b'
        ctx.strokeStyle = 'rgba(255,255,255,.14)'
        ctx.beginPath(); ctx.roundRect(x, y, w, 44, 12); ctx.fill(); ctx.stroke()
        ctx.globalAlpha = 1
        ctx.fillStyle = hover.fact ? '#ffc98a' : '#9fb6ff'
        ctx.fillText(sub, x + 11, y + 17)
        ctx.font = `600 12px system-ui, sans-serif`
        ctx.fillStyle = '#f2f4f8'
        ctx.fillText(title, x + 11, y + 34)
      }
      ctx.globalAlpha = 1
    }
    function start() { dirty = true; if (!raf) raf = requestAnimationFrame(frame) }
    function zoom(factor, x) {
      const t = T(x), span = (view.b - view.a) * factor
      const max = Math.max(t1 - t0, DAY) * 3 + 60 * DAY
      const s = Math.max(DAY / 6, Math.min(max, span))
      const k = x / W
      view = { a: t - s * k, b: t - s * k + s }
      dirty = true
    }
    function pan(dx) {
      const dt = dx / W * (view.b - view.a)
      view = { a: view.a - dt, b: view.b - dt }
      dirty = true
    }
    function nearest(x, y, r) {
      let best = null, bestD = r
      for (const it of items) { const d = Math.hypot(it.x - x, it.y - y); if (d < bestD) { best = it; bestD = d } }
      return best
    }
    function highlight(ids) {
      lit = new Set(ids)
      dirty = true
      const first = items.find(it => lit.has(it.id))
      if (first && view && W && (X(first.t) < W * 0.1 || X(first.t) > W * 0.9)) {
        const s = view.b - view.a
        view = { a: first.t - s / 2, b: first.t + s / 2 }
      }
    }
    const local = e => { const b = cv.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top] }
    cv.addEventListener('pointerdown', e => {
      e.stopPropagation()
      cv.setPointerCapture?.(e.pointerId)
      pointers.set(e.pointerId, local(e))
      const [x, y] = local(e)
      drag = { x, y, lastX: x, moved: false, pinch: pointers.size === 2 ? null : undefined }
    })
    cv.addEventListener('pointermove', e => {
      const [x, y] = local(e)
      if (pointers.has(e.pointerId)) pointers.set(e.pointerId, [x, y])
      if (drag && pointers.size === 2) {
        const [p, q] = [...pointers.values()], d = Math.abs(p[0] - q[0]) || 1, mid = (p[0] + q[0]) / 2
        if (drag.pinch) zoom(drag.pinch / d, mid)
        drag.pinch = d
        drag.moved = true
        return
      }
      if (drag) {
        if (Math.abs(x - drag.x) + Math.abs(y - drag.y) > 6) drag.moved = true
        if (drag.moved) { pan(x - drag.lastX); hover = null }
        drag.lastX = x
        return
      }
      const h = e.pointerType === 'mouse' ? nearest(x, y, 12) : null
      if (h !== hover) { hover = h; cv.style.cursor = h ? 'pointer' : ''; dirty = true }
    })
    const release = e => {
      pointers.delete(e.pointerId)
      if (!drag) return
      const tap = !drag.moved
      if (pointers.size) return
      drag = null
      if (!tap) return
      const [x, y] = local(e)
      const it = nearest(x, y, e.pointerType === 'mouse' ? 12 : 20)
      if (it) libOpen(it.id)
    }
    cv.addEventListener('pointerup', release)
    cv.addEventListener('pointercancel', e => { pointers.delete(e.pointerId); drag = null })
    cv.addEventListener('pointerleave', () => { if (hover) { hover = null; dirty = true } })
    cv.addEventListener('dblclick', () => fit(true))
    cv.addEventListener('wheel', e => {
      e.preventDefault()
      const [x] = local(e)
      if (e.ctrlKey || e.metaKey || Math.abs(e.deltaY) > Math.abs(e.deltaX) && !e.shiftKey) zoom(Math.exp(e.deltaY * 0.0022), x)
      else pan(-(e.deltaX || e.deltaY))
    }, { passive: false })
    el.addEventListener('touchstart', e => e.stopPropagation(), { passive: true })
    window.addEventListener('resize', () => { dirty = true })
    document.addEventListener('visibilitychange', () => { if (!document.hidden && el.isConnected) start() })
    return { el, load, start, highlight }
  })()

  return {
    placeholder: LIB_PLACEHOLDER.search,
    open(view) {
      libReset(view)
      plusBtn.hidden = false
      libMenu.hidden = true
    },
    close() {
      modePill.hidden = true
      plusBtn.hidden = true
      libMenu.hidden = true
      galaxy.el.remove()
      timeline.el.remove()
      viewSwitch.remove()
      sheet.classList.remove('lb-reading', 'lb-panel-open', 'can-back', 'lb-timeline')
    },
    draw: drawLibrary,
    back: libBack,
    submit: libSubmit,
    click(button) { if (button.dataset.l) return libClick(button) },
  }
})
