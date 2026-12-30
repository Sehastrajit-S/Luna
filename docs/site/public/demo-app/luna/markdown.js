/**
 * Minimal, safe Markdown → HTML for Luna's chat bubbles.
 *
 * Everything is HTML-escaped before any markup is added, so model output can
 * never inject tags or attributes. Supports what Luna actually emits:
 * headings, bullet/numbered lists, bold/italic, inline + fenced code, links,
 * bare URLs, horizontal rules, and a numbered "References:" section.
 */
'use strict'

;(function () {
  const escapeHtml = text => text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')

  const SAFE_URL = /^https?:\/\/[^\s<>"']+$/i

  function link(url, label) {
    // Trailing punctuation usually belongs to the sentence, not the URL.
    const trail = url.match(/[.,;:!?)]+$/)
    let clean = url
    let after = ''
    if (trail && !(trail[0] === ')' && url.includes('('))) {
      clean = url.slice(0, -trail[0].length)
      after = trail[0]
    }
    if (!SAFE_URL.test(clean.replace(/&amp;/g, '&'))) return (label || url)
    return `<a class="md-link" href="${clean}" title="${clean}">${label || clean}</a>${after}`
  }

  const ICON_URL = /^https:\/\/(?:[a-z0-9-]+\.gstatic\.com\/|www\.google\.com\/s2\/favicons\?)[^\s"'<>]*$/i

  function renderInline(raw) {
    const codeSpans = []
    let text = raw.replace(/`([^`\n]+)`/g, (_m, code) => {
      codeSpans.push(`<code>${escapeHtml(code)}</code>`)
      return `\u0000${codeSpans.length - 1}\u0000`
    })
    text = escapeHtml(text)

    const links = []
    const stash = html => { links.push(html); return `\u0001${links.length - 1}\u0001` }
    // Small icons (store logos) only, and only from Google's favicon hosts:
    // arbitrary images in model output could be tracking pixels.
    text = text.replace(/!\[([^\]\n]*)\]\((https:\/\/[^\s)]+)\)/g, (_m, alt, url) => {
      const src = url.replace(/&amp;/g, '&')
      return ICON_URL.test(src)
        ? stash(`<img class="md-icon" src="${escapeHtml(src)}" alt="${alt}" width="16" height="16" loading="lazy" referrerpolicy="no-referrer">`)
        : alt
    })
    text = text.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, (_m, label, url) => stash(link(url, label)))
    // Stop bare URLs at escaped quotes/brackets so they can't swallow text.
    text = text.replace(/https?:\/\/(?:(?!&quot;|&#39;|&lt;|&gt;)[^\s<])+/g, url => stash(link(url)))

    text = text
      .replace(/\*\*(?=\S)([\s\S]*?\S)\*\*/g, '<strong>$1</strong>')
      .replace(/__(?=\S)([\s\S]*?\S)__/g, '<strong>$1</strong>')
      .replace(/(^|[^*\w])\*(?=\S)([^*\n]*?\S)\*(?!\*)/g, '$1<em>$2</em>')
      .replace(/(^|[^_\w])_(?=\S)([^_\n]*?\S)_(?![_\w])/g, '$1<em>$2</em>')

    return text
      .replace(/\u0001(\d+)\u0001/g, (_m, i) => links[Number(i)])
      .replace(/\u0000(\d+)\u0000/g, (_m, i) => codeSpans[Number(i)])
  }

  const TABLE_SEPARATOR = /^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$/

  function tableCells(row) {
    return row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(cell => cell.trim())
  }

  function renderMarkdown(source) {
    const lines = String(source || '')
      .replace(/\r\n?/g, '\n')
      // "References: [1] a [2] b" on one line → heading + one entry per line.
      .replace(/^(\s*\**references?\**:?\**)[ \t]+(?=\[\d+\])(.*)$/gim,
        (_m, head, rest) => `${head}\n${rest.split(/\s+(?=\[\d+\]\s)/).join('\n')}`)
      .split('\n')
    const out = []
    let paragraph = []
    let list = null // { type: 'ul' | 'ol', items: [] }
    let inReferences = false
    const refs = [] // raw "Title - url" lines from the References section

    const flushParagraph = () => {
      if (paragraph.length) out.push(`<p>${paragraph.map(renderInline).join('<br>')}</p>`)
      paragraph = []
    }
    const listItem = item => {
      // "- [ ] task" / "- [x] task": a checklist item (meeting action items).
      const task = item.match(/^\[([ xX])\]\s+(.*)$/)
      if (!task) return `<li>${renderInline(item)}</li>`
      const done = task[1] !== ' '
      return `<li class="md-task${done ? ' is-done' : ''}"><span class="md-check" role="img" aria-label="${done ? 'Done' : 'To do'}"></span>${renderInline(task[2])}</li>`
    }
    const flushList = () => {
      if (list) out.push(`<${list.type}>${list.items.map(listItem).join('')}</${list.type}>`)
      list = null
    }
    const flush = () => { flushParagraph(); flushList() }

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i]

      const fence = line.match(/^\s*```\s*([\w+-]*)\s*$/)
      if (fence) {
        flush()
        const code = []
        i += 1
        while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) code.push(lines[i++])
        out.push(`<pre><code>${escapeHtml(code.join('\n'))}</code></pre>`)
        continue
      }

      if (!line.trim()) { flush(); continue }

      const heading = line.match(/^\s*(#{1,6})\s+(.+?)\s*#*\s*$/)
      if (heading) {
        flush()
        const level = Math.min(heading[1].length + 2, 6) // keep headings bubble-sized
        out.push(`<h${level}>${renderInline(heading[2])}</h${level}>`)
        continue
      }

      // GitHub-style table: a | row | followed by a |---|---| separator row.
      if (/^\s*\|.*\|\s*$/.test(line) && TABLE_SEPARATOR.test(lines[i + 1] || '')) {
        flush()
        const header = tableCells(line)
        const rows = []
        i += 2
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(tableCells(lines[i++]))
        i -= 1
        const head = header.map(cell => `<th>${renderInline(cell)}</th>`).join('')
        const body = rows.map(row => `<tr>${header.map((_h, c) => `<td>${renderInline(row[c] || '')}</td>`).join('')}</tr>`).join('')
        out.push(`<div class="md-table-wrap"><table class="md-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`)
        continue
      }

      if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) { flush(); out.push('<hr>'); continue }

      const refsHeading = line.match(/^\s*\**references?:?\**\s*:?\s*$/i)
      if (refsHeading) {
        flush()
        inReferences = true
        continue
      }

      const bullet = line.match(/^\s*[-*•]\s+(.*)$/)
      const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/)
      const ref = inReferences && line.match(/^\s*\[(\d+)\]\s+(.*)$/)
      if (ref) {
        flush()
        refs.push(ref[2])
        continue
      }
      if (bullet || numbered) {
        flushParagraph()
        const type = bullet ? 'ul' : 'ol'
        if (!list || list.type !== type) { flushList(); list = { type, items: [] } }
        list.items.push((bullet || numbered)[1])
        continue
      }

      // Indented continuation of the previous list item.
      if (list && /^\s{2,}\S/.test(line)) {
        list.items[list.items.length - 1] += ' ' + line.trim()
        continue
      }

      flushList()
      paragraph.push(line.trim())
    }
    flush()
    if (refs.length) out.push(renderReferences(refs))
    return out.join('')
  }

  function hostOf(url) {
    try { return new URL(url).hostname.replace(/^www\./, '') } catch { return '' }
  }

  // Sources collapse into a pill ("6 sources · a.com, b.org…") that expands on
  // click. <details> keeps its open state natively and needs no extra JS.
  function renderReferences(entries) {
    const items = entries.map((entry, i) => {
      const urlMatch = entry.match(/https?:\/\/[^\s<>"']+/)
      const url = urlMatch ? urlMatch[0].replace(/[.,;:!?)]+$/, '') : ''
      let title = (urlMatch ? entry.slice(0, urlMatch.index) : entry).replace(/\s*[-–—|:]\s*$/, '').trim()
      const host = url ? hostOf(url) : ''
      if (!title) title = host || entry
      const safeUrl = url && SAFE_URL.test(url) ? escapeHtml(url) : ''
      const body = `<span class="md-ref-num">${i + 1}</span><span class="md-ref-text"><span class="md-ref-title">${escapeHtml(title)}</span>${host ? `<span class="md-ref-host">${escapeHtml(host)}</span>` : ''}</span>`
      return safeUrl
        ? `<li><a class="md-link md-ref" href="${safeUrl}" title="${safeUrl}">${body}</a></li>`
        : `<li><span class="md-ref">${body}</span></li>`
    })
    const hosts = [...new Set(entries.map(e => hostOf((e.match(/https?:\/\/[^\s<>"']+/) || [''])[0])).filter(Boolean))]
    const preview = hosts.slice(0, 3).map(h => `<span class="md-refs-chip">${escapeHtml(h)}</span>`).join('')
    const more = hosts.length > 3 ? `<span class="md-refs-more">+${hosts.length - 3}</span>` : ''
    const label = `${entries.length} source${entries.length === 1 ? '' : 's'}`
    return `<details class="md-refs"><summary><span class="md-refs-label">${label}</span>${preview}${more}<span class="md-refs-caret" aria-hidden="true"></span></summary><ol class="md-refs-list">${items.join('')}</ol></details>`
  }

  const SAFE_IMAGE = /^https:\/\/[^\s"'<>]+$/i
  const CURRENCY_SYMBOLS = { USD: '$', EUR: '€', GBP: '£', INR: '₹', JPY: '¥', CAD: 'CA$', AUD: 'A$' }

  function formatPrice(price, currency) {
    const code = String(currency || '').toUpperCase()
    return CURRENCY_SYMBOLS[code] ? `${CURRENCY_SYMBOLS[code]}${price}` : `${price}${code ? ' ' + code : ''}`
  }

  // Result cards (e.g. products): image, exact title, price, site — built by
  // the backend from the item pages themselves. Every field is escaped and
  // only https links/images are used.
  function renderCards(cards) {
    const items = (Array.isArray(cards) ? cards : []).filter(c => c && SAFE_URL.test(String(c.url || ''))).slice(0, 8)
    if (!items.length) return ''
    const html = items.map(c => {
      const image = c.image && SAFE_IMAGE.test(String(c.image))
        ? `<span class="md-card-img"><img src="${escapeHtml(c.image)}" alt="" loading="lazy" referrerpolicy="no-referrer"></span>`
        : '<span class="md-card-img is-empty"></span>'
      const price = c.price ? `<span class="md-card-price">${escapeHtml(formatPrice(c.price, c.currency))}</span>` : ''
      const icon = c.icon && ICON_URL.test(String(c.icon))
        ? `<img class="md-icon" src="${escapeHtml(c.icon)}" alt="" width="14" height="14" loading="lazy" referrerpolicy="no-referrer">`
        : ''
      return `<a class="md-link md-card" href="${escapeHtml(c.url)}" title="${escapeHtml(c.title || '')}">${image}` +
        `<span class="md-card-body"><span class="md-card-title">${escapeHtml(c.title || c.url)}</span>${price}` +
        `<span class="md-card-site">${icon}${escapeHtml(c.site || '')}</span></span></a>`
    }).join('')
    return `<div class="md-cards">${html}</div>`
  }

  // Store price comparison (server: shopping/compare.py price_block): the
  // product photo, then a row per store with its icon and price, cheapest
  // first. Every field is escaped; only https images, Google favicons and
  // http(s) links are used.
  function renderPriceCompare(block) {
    if (!block || !Array.isArray(block.rows)) return ''
    const esc = value => escapeHtml(String(value ?? ''))
    const image = block.image && SAFE_IMAGE.test(String(block.image))
      ? `<img class="pc-photo" src="${esc(block.image)}" alt="" loading="lazy" referrerpolicy="no-referrer">`
      : '<span class="pc-photo is-empty" aria-hidden="true"></span>'
    const best = block.rows.find(r => r.status === 'found' && r.store === block.cheapest)
    const summary = best
      ? `Cheapest at <strong>${esc(best.store)}</strong> · ${esc(best.price_text)}`
      : (block.rows.length ? 'No store showed a price here. Tap a store to check its site.' : 'None of the stores had this product.')
    const rows = block.rows.slice(0, 12).map(r => {
      const found = r.status === 'found'
      const url = SAFE_URL.test(String(r.url || '')) ? String(r.url) : ''
      const icon = r.icon && ICON_URL.test(String(r.icon))
        ? `<img class="pc-icon" src="${esc(r.icon)}" alt="" width="28" height="28" loading="lazy" referrerpolicy="no-referrer">`
        : `<span class="pc-icon is-letter" aria-hidden="true">${esc(String(r.store || '?').charAt(0))}</span>`
      const detail = found ? esc(r.title) : esc(r.why || '')
      const sizeTag = found && r.same_size === false ? ' <span class="pc-tag">Different size</span>' : ''
      const price = found
        ? `<span class="pc-price">${esc(r.price_text)}</span>`
        : (r.status === 'price_hidden' && url ? '<span class="pc-price is-link">See price ›</span>' : '<span class="pc-price is-none">—</span>')
      const cheapest = found && r.store === block.cheapest
      const inner = `${icon}<span class="pc-store"><span class="pc-name">${esc(r.store)}${cheapest ? ' <span class="pc-badge">Cheapest</span>' : ''}${sizeTag}</span>` +
        `<span class="pc-detail">${detail}</span></span>${price}`
      const cls = `pc-row${cheapest ? ' is-cheapest' : ''}${found || r.status === 'price_hidden' ? '' : ' is-missing'}`
      return url
        ? `<a class="md-link ${cls}" href="${esc(url)}" title="${esc(r.title || r.store)}">${inner}</a>`
        : `<div class="${cls}">${inner}</div>`
    }).join('')
    return `<div class="pc">` +
      `<div class="pc-head">${image}<div class="pc-head-text"><span class="pc-product">${esc(block.product)}</span>` +
      `<span class="pc-summary">${summary}</span></div></div>` +
      (rows ? `<div class="pc-rows">${rows}</div>` : '') +
      (block.note ? `<p class="pc-note">${esc(block.note)}</p>` : '') +
      `</div>`
  }

  window.renderMarkdown = renderMarkdown
  window.renderCards = renderCards

  // ── Weather widget (data from <!--luna-weather:{...}-->) ──
  const wx = name => window.lunaIcon(`wx-${name}`)
  function wxIcon(code, day = true) {
    const c = Number(code)
    if (c === 0) return wx(day ? 'sun' : 'moon')
    if (c === 1) return wx(day ? 'partly' : 'moon')
    if (c === 2) return wx(day ? 'partly' : 'cloud')
    if (c === 3) return wx('cloud')
    if (c === 45 || c === 48) return wx('fog')
    if (c >= 51 && c <= 57) return wx('drizzle')
    if ((c >= 61 && c <= 67) || (c >= 80 && c <= 82)) return wx('rain')
    if ((c >= 71 && c <= 77) || c === 85 || c === 86) return wx('snow')
    if (c >= 95) return wx('storm')
    return window.lunaIcon('thermometer')
  }
  const num = v => (Number.isFinite(Number(v)) ? Math.round(Number(v)) : null)
  function hourLabel(iso, i) {
    if (i === 0) return 'Now'
    const h = Number(String(iso).slice(11, 13))
    if (!Number.isFinite(h)) return ''
    return `${h % 12 || 12}${h < 12 ? 'am' : 'pm'}`
  }
  function dayLabel(date, i) {
    if (i === 0) return 'Today'
    const d = new Date(`${date}T12:00:00`)
    return Number.isNaN(d.getTime()) ? String(date) : d.toLocaleDateString(undefined, { weekday: 'short' })
  }
  function clock(iso) {
    const m = String(iso || '').match(/T(\d{2}):(\d{2})/)
    if (!m) return ''
    const h = Number(m[1])
    return `${h % 12 || 12}:${m[2]}${h < 12 ? 'am' : 'pm'}`
  }

  function renderWeather(wx) {
    if (!wx || !wx.now) return ''
    const now = wx.now
    const unit = escapeHtml(wx.units === 'C' ? 'C' : 'F')
    const today = wx.today || {}
    const hours = (Array.isArray(wx.hours) ? wx.hours : []).slice(0, 12)
    const days = (Array.isArray(wx.days) ? wx.days : []).slice(0, 5)
    const lows = days.map(d => num(d.lo)).filter(v => v !== null)
    const highs = days.map(d => num(d.hi)).filter(v => v !== null)
    const min = Math.min(...lows), max = Math.max(...highs), span = Math.max(1, max - min)

    const hourHtml = hours.map((h, i) => `<div class="wx-hour"><span class="wx-h-time">${escapeHtml(hourLabel(h.time, i))}</span>` +
      `<span class="wx-h-icon">${wxIcon(h.code, h.day !== false)}</span>` +
      `<span class="wx-h-temp">${num(h.temp) ?? '–'}°</span>` +
      `<span class="wx-h-pop">${num(h.pop) >= 20 ? `${num(h.pop)}%` : ''}</span></div>`).join('')

    const dayHtml = days.map((d, i) => {
      const lo = num(d.lo), hi = num(d.hi)
      const left = lo === null ? 0 : ((lo - min) / span) * 100
      const width = lo === null || hi === null ? 0 : Math.max(6, ((hi - lo) / span) * 100)
      return `<div class="wx-day"><span class="wx-d-name">${escapeHtml(dayLabel(d.date, i))}</span>` +
        `<span class="wx-d-icon">${wxIcon(d.code)}</span>` +
        `<span class="wx-d-pop">${num(d.pop) >= 20 ? `${num(d.pop)}%` : ''}</span>` +
        `<span class="wx-d-lo">${lo ?? '–'}°</span>` +
        `<span class="wx-d-bar"><span style="left:${left.toFixed(1)}%;width:${width.toFixed(1)}%"></span></span>` +
        `<span class="wx-d-hi">${hi ?? '–'}°</span></div>`
    }).join('')

    const stats = [
      today.hi != null && today.lo != null ? `<span><b>H</b> ${num(today.hi)}° <b>L</b> ${num(today.lo)}°</span>` : '',
      now.humidity != null ? `<span>${window.lunaIcon('drop')} ${num(now.humidity)}%</span>` : '',
      now.wind != null ? `<span>${window.lunaIcon('wind')} ${num(now.wind)} mph</span>` : '',
      today.sunset ? `<span>${window.lunaIcon('sunset')} ${escapeHtml(clock(today.sunset))}</span>` : '',
    ].join('')

    return `<div class="wx-card${now.day === false ? ' is-night' : ''}" role="group" aria-label="Weather">` +
      `<div class="wx-now"><div class="wx-now-main"><span class="wx-city">${escapeHtml(wx.city || '')}</span>` +
      `<span class="wx-temp">${num(now.temp) ?? '–'}°<small>${unit}</small></span>` +
      `<span class="wx-cond">${escapeHtml(now.condition || '')}${now.feels != null && num(now.feels) !== num(now.temp) ? ` · feels ${num(now.feels)}°` : ''}</span></div>` +
      `<span class="wx-now-icon">${wxIcon(now.code, now.day !== false)}</span></div>` +
      `<div class="wx-stats">${stats}</div>` +
      (hourHtml ? `<div class="wx-hours">${hourHtml}</div>` : '') +
      (dayHtml ? `<div class="wx-days">${dayHtml}</div>` : '') +
      `</div>`
  }
  window.renderWeather = renderWeather

  // ── Live news widget (data from <!--luna-news:{...}-->) ──
  // Category chips swap the headlines in place, and the newest widget on screen
  // refreshes itself from /api/news every two minutes.
  const NEWS_API = () => window.electronAPI?.apiBase || location.origin
  const SAFE_HTTP = /^https?:\/\/[^\s"'<>]+$/i
  function agoFrom(iso) {
    const t = Date.parse(iso || '')
    if (!Number.isFinite(t)) return ''
    const s = Math.max(0, (Date.now() - t) / 1000)
    if (s < 3600) return `${Math.max(1, Math.floor(s / 60))}m ago`
    if (s < 86400) return `${Math.floor(s / 3600)}h ago`
    return `${Math.floor(s / 86400)}d ago`
  }
  function newsStory(s, lead) {
    if (!s || !SAFE_HTTP.test(String(s.link || ''))) return ''
    const img = SAFE_IMAGE.test(String(s.image || '')) ? escapeHtml(s.image) : ''
    const meta = [s.source, agoFrom(s.published) || s.ago].filter(Boolean).map(escapeHtml).join(' · ')
    const pic = img ? `<span class="nw-img"><img src="${img}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.parentNode.classList.add('is-empty');this.remove()"></span>` : ''
    return `<a class="nw-story${lead ? ' is-lead' : ''}${img ? '' : ' no-img'}" href="${escapeHtml(s.link)}" title="${escapeHtml(s.title || '')}">` +
      (lead ? pic : '') +
      `<span class="nw-text"><span class="nw-title">${escapeHtml(s.title || s.link)}</span><span class="nw-meta">${meta}</span></span>` +
      (lead ? '' : pic) + '</a>'
  }
  function newsBody(data, max) {
    const stories = (Array.isArray(data.stories) ? data.stories : []).filter(s => s && SAFE_HTTP.test(String(s.link || '')))
    if (!stories.length) return '<p class="nw-empty">No headlines right now — try again in a minute.</p>'
    const lead = stories.find(s => SAFE_IMAGE.test(String(s.image || ''))) || stories[0]
    const rest = stories.filter(s => s !== lead).slice(0, max - 1)
    return newsStory(lead, true) + `<div class="nw-list">${rest.map(s => newsStory(s, false)).join('')}</div>`
  }
  function renderNews(data, { max = 6 } = {}) {
    if (!data || !Array.isArray(data.stories)) return ''
    const cats = (Array.isArray(data.categories) ? data.categories : []).slice(0, 12)
    const chips = cats.map(c => `<button type="button" class="nw-chip${c.key === data.category ? ' is-on' : ''}" data-cat="${escapeHtml(c.key)}">${escapeHtml(c.key === 'top' ? 'Top' : c.label)}</button>`).join('')
    return `<div class="nw-card" data-cat="${escapeHtml(data.category || 'top')}" data-max="${Number(max) || 6}" data-at="${Date.now()}">` +
      `<div class="nw-head"><span class="nw-live"><i></i>LIVE</span><span class="nw-label">${escapeHtml(data.label || 'News')}</span><span class="nw-updated">just now</span></div>` +
      (chips ? `<div class="nw-chips">${chips}</div>` : '') +
      `<div class="nw-body">${newsBody(data, max)}</div></div>`
  }
  window.renderNews = renderNews

  // One story, big: the voice page shows the one Luna is talking about (voice-only.js).
  function renderNewsStory(data, index) {
    const stories = data.stories, s = stories[index]
    if (!s) return ''
    const img = SAFE_IMAGE.test(String(s.image || '')) ? escapeHtml(s.image) : ''
    const button = (act, label, off) => `<button type="button" class="nw-act${act === 'all' ? ' is-main' : ''}" data-vo="${act}"${off ? ' disabled' : ''}>${label}</button>`
    return `<div class="nw-card nw-one" data-index="${index}">` +
      `<div class="nw-head"><span class="nw-live"><i></i>LIVE</span><span class="nw-label">${escapeHtml(data.label || 'News')}</span><span class="nw-count">${index + 1} of ${stories.length}</span></div>` +
      `<div class="nw-progress">${stories.map((_, i) => `<i class="${i < index ? 'is-done' : i === index ? 'is-now' : ''}"></i>`).join('')}</div>` +
      (img ? `<span class="nw-hero"><img src="${img}" alt="" referrerpolicy="no-referrer" onerror="this.parentNode.remove()"></span>` : '') +
      `<h3 class="nw-big">${escapeHtml(s.title || '')}</h3>` +
      `<p class="nw-meta">${[s.source, agoFrom(s.published) || s.ago].filter(Boolean).map(escapeHtml).join(' · ')}</p>` +
      (s.summary ? `<p class="nw-sum">${escapeHtml(s.summary)}</p>` : '') +
      `<div class="nw-acts">${button('prev', 'Back', index === 0)}${button('next', 'Next', index === stories.length - 1)}${button('read', 'Read it')}${button('all', 'Show all')}</div></div>`
  }
  window.renderNewsStory = renderNewsStory

  // A reply on the voice and camera pages: formatted like the chat, without the hidden widget data. A one-liner is centred.
  window.lunaShowReply = (element, markdown) => {
    const text = String(markdown || '').replace(/<!--[\s\S]*?-->/g, '').trim()
    element.innerHTML = text ? window.renderMarkdown(text) : ''
    element.classList.add('reply-md')
    element.classList.toggle('is-line', element.children.length === 1 && element.firstElementChild.tagName === 'P' && text.length < 160)
  }

  async function refreshNews(card, category) {
    if (!card || card.dataset.loading) return
    card.dataset.loading = '1'
    card.classList.add('is-loading')
    try {
      const res = await fetch(`${NEWS_API()}/api/news?category=${encodeURIComponent(category)}&limit=12`)
      if (!res.ok) throw new Error(`news ${res.status}`)
      const data = await res.json()
      card.dataset.cat = data.category || category
      card.querySelector('.nw-label').textContent = data.label || 'News'
      card.querySelectorAll('.nw-chip').forEach(b => b.classList.toggle('is-on', b.dataset.cat === card.dataset.cat))
      card.querySelector('.nw-body').innerHTML = newsBody(data, Number(card.dataset.max) || 6)
      card.dataset.at = String(Date.now())
      card.querySelector('.nw-updated').textContent = 'just now'
    } catch (error) {
      console.debug('[news widget] refresh failed', error)
    } finally {
      delete card.dataset.loading
      card.classList.remove('is-loading')
    }
  }
  // Taps: a chip switches category; a story opens in the browser (never inside Luna).
  if (typeof document !== 'undefined') document.addEventListener('click', event => {
    const chip = event.target.closest?.('.nw-chip')
    if (chip) {
      event.preventDefault()
      event.stopPropagation()
      const card = chip.closest('.nw-card')
      card.querySelectorAll('.nw-chip').forEach(b => b.classList.toggle('is-on', b === chip))
      refreshNews(card, chip.dataset.cat)
      return
    }
    const story = event.target.closest?.('.nw-card a.nw-story')
    if (story) {
      event.preventDefault()
      event.stopPropagation()
      if (story.closest('.vo-widget') && window.lunaVoiceStory?.(story.getAttribute('href'))) return      // shown big, and read out
      if (window.electronAPI?.openUrl) window.electronAPI.openUrl(story.href)
      else window.open(story.href, '_blank', 'noopener')
    }
  }, true)
  // Live: keep "updated" fresh, and refetch the newest visible widget every 2 minutes.
  if (typeof document !== 'undefined') setInterval(() => {
    const cards = [...document.querySelectorAll('.nw-card:not(.nw-one)')].filter(c => c.offsetParent)
    for (const card of cards) {
      const mins = Math.floor((Date.now() - Number(card.dataset.at || Date.now())) / 60000)
      card.querySelector('.nw-updated').textContent = mins < 1 ? 'just now' : `updated ${mins}m ago`
    }
    const newest = cards[cards.length - 1]
    if (newest && !document.hidden && Date.now() - Number(newest.dataset.at || 0) > 120000) refreshNews(newest, newest.dataset.cat)
  }, 20000)
  window.renderPriceCompare = renderPriceCompare
})()
