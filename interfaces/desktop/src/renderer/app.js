/** The chat, the pages and Home. The side bar that opens them is side-rail.js. */
'use strict'

// ── Explore search overlay ──────────────────────────────────────────────────
const searchInput = document.querySelector('.search-box input')
const exploreOverlay = document.getElementById('explore-overlay')
const exploreInput = document.getElementById('explore-input')

function openExplore(query = '') {
  exploreOverlay?.classList.remove('is-hidden')
  document.body.classList.add('explore-open')
  if (exploreInput) {
    exploreInput.value = query
    requestAnimationFrame(() => exploreInput.focus())
  }
}

function closeExplore() {
  exploreOverlay?.classList.add('is-hidden')
  document.body.classList.remove('explore-open')
}

document.querySelector('.explore-backdrop')?.addEventListener('click', closeExplore)
document.querySelector('.explore-close')?.addEventListener('click', closeExplore)
document.querySelectorAll('[data-explore-query]').forEach(button => {
  button.addEventListener('click', () => {
    openExplore(button.dataset.exploreQuery)
    exploreInput?.select()
  })
})
exploreInput?.addEventListener('keydown', e => {
  if (e.key === 'Escape') closeExplore()
  if (e.key === 'Enter' && exploreInput.value.trim()) closeExplore()
})

window.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    openExplore(searchInput?.value ?? '')
  }
  if (e.key === 'Escape' && !exploreOverlay?.classList.contains('is-hidden')) closeExplore()
})

function openSettingsView() {
  window.lunaLeaveVoice?.()
  showView(viewSettings)
  window.loadSettingsView?.()
}
// The side bar's pages (side-rail.js).
window.lunaOpenExplore = () => openExplore()
window.lunaOpenKnowledge = () => showView(viewKnowledge)
window.lunaOpenApps = () => showView(viewApps)
window.lunaOpenSettings = openSettingsView
window.lunaNewChat = () => startNewChat()
// "Settings…" from the app menu or tray.
window.electronAPI?.onShowSettings?.(openSettingsView)

// App cards open their page (or sheet) right inside Luna.
const openApp = {
  budget: () => window.lunaOpenBudget?.(),
  tasks: () => window.lunaOpenTasks?.(),
  notes: () => window.lunaOpenNotes?.(),
  remote: () => window.lunaOpenRemote?.(),
  voice: () => window.lunaOpenVoiceOnly?.(),
  deskspace: () => window.lunaOpenDeskspace?.(),
  scanner: () => window.lunaOpenScanner?.(),
  vision: () => window.lunaOpenVision?.(),
  news: () => window.lunaOpenNews?.(),
  library: () => window.lunaOpenLibrary?.(),
}
document.querySelectorAll('[data-open-app]').forEach(card => {
  const open = () => openApp[card.dataset.openApp]?.()
  card.addEventListener('click', open)
  card.addEventListener('keydown', event => {
    if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); open() }
  })
})

// ── New chat ────────────────────────────────────────────────────────────────
const conversation = document.getElementById('conversation')
const emptyConversation = document.getElementById('empty-conversation')
const API_BASE = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
let activeConversationId = null

// ── Home ────────────────────────────────────────────────────────────────────
function myDayEl(tag, className, text) {
  const el = document.createElement(tag)
  if (className) el.className = className
  if (text != null) el.textContent = text
  return el
}

document.getElementById('my-day-all')?.addEventListener('click', () => window.lunaOpenTasks())

// The backend keeps one "active conversation" shared by every Luna surface
// (desktop, CLI, voice). A message sent without an id is appended to it, and
// it's what reopens on launch — so switching chats here must update it too.
let contextSync = Promise.resolve()
function syncActiveConversation(id) {
  contextSync = fetch(`${API_BASE}/api/chat/context`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ active_conversation_id: id }),
  }).catch(error => console.error('Could not update active conversation', error))
  return contextSync
}

// Starter suggestions ("Create itinerary", …) belong to an empty chat only:
// shown with the empty state, gone once the conversation has messages.
const quickActions = document.querySelector('.quick-actions')

function setEmptyState(isEmpty) {
  emptyConversation?.classList.toggle('is-hidden', !isEmpty)
  quickActions?.classList.toggle('is-hidden', !isEmpty)
}

// ── Temporary chat ──────────────────────────────────────────────────────────
// Not saved to Recent or memory; the server deletes it when we leave it (or
// when it restarts). It never becomes the shared active conversation.
let temporaryChat = false
const tempButton = document.getElementById('temp-chat-btn')
const tempBanner = document.getElementById('temp-banner')

function setTemporaryMode(on) {
  temporaryChat = on
  document.body.classList.toggle('is-temp-chat', on)
  if (tempBanner) tempBanner.hidden = !on
  tempButton?.setAttribute('aria-pressed', String(on))
  emptyConversation?.querySelectorAll('[data-normal]').forEach(node => {
    node.textContent = on ? node.dataset.temporary : node.dataset.normal
  })
}

function deleteConversationQuietly(id) {
  if (!id) return
  // keepalive: still sent when the page is closing.
  fetch(`${API_BASE}/api/chat/conversations/${id}`, { method: 'DELETE', keepalive: true })
    .catch(error => console.error('Could not delete temporary chat', error))
}

// Leaving a temporary chat deletes it — after its reply finishes, if one is still streaming.
function discardTemporaryChat() {
  if (!temporaryChat) return
  let waiting = false
  for (const stream of liveStreams) {
    if (stream.temporary && stream.conversationId === activeConversationId) { stream.discard = true; waiting = true }
  }
  if (!waiting) deleteConversationQuietly(activeConversationId)
  setTemporaryMode(false)
}

function startTemporaryChat() {
  discardTemporaryChat()
  document.querySelectorAll('.recent-item').forEach(item => item.classList.remove('is-active'))
  conversation?.querySelectorAll('.msg-row, .msg-time').forEach(message => message.remove())
  setEmptyState(true)
  activeConversationId = null
  viewToken += 1
  setTemporaryMode(true)
  updateSendState()
  showChat()
  composerInput?.focus()
}

tempButton?.addEventListener('click', () => (temporaryChat ? startNewChat() : startTemporaryChat()))
document.getElementById('temp-end-btn')?.addEventListener('click', () => startNewChat())
window.addEventListener('pagehide', discardTemporaryChat)

function startNewChat() {
  discardTemporaryChat()
  document.querySelectorAll('.recent-item').forEach(item => item.classList.remove('is-active'))
  conversation?.querySelectorAll('.msg-row, .msg-time').forEach(message => message.remove())
  setEmptyState(true)
  activeConversationId = null
  viewToken += 1
  syncActiveConversation(null)
  updateSendState()
  showChat()
  composerInput?.focus()
}


// A suggestion fills the message box with a starter to finish, e.g.
// "Create an itinerary for " — it doesn't send on its own.
const QUICK_ACTION_STARTERS = {
  'create itinerary': 'Create an itinerary for ',
  'suggest hotels': 'Suggest hotels in ',
  'food recommendations': 'Recommend places to eat in ',
  'travel tips': 'Give me travel tips for ',
}
quickActions?.querySelectorAll('button').forEach(button => {
  button.addEventListener('click', () => {
    const label = button.textContent.trim().toLowerCase()
    const starter = QUICK_ACTION_STARTERS[label] || `${button.textContent.trim()}: `
    composerInput.value = starter
    composerInput.focus()
    composerInput.setSelectionRange(starter.length, starter.length)
  })
})

// Composer + backend chat stream.
const composerInput = document.querySelector('.composer-input')
const sendBtn = document.querySelector('.send-btn')

// Replies still streaming. Switching chats clears the message list, so each
// stream keeps its own reply row and puts it back when its chat is reopened.
const liveStreams = new Set()
// Changes whenever the user opens another chat or starts a new one, so a
// stream never moves the user back to its conversation.
let viewToken = 0

function streamFor(conversationId) {
  for (const stream of liveStreams) {
    if (stream.conversationId === conversationId) return stream
  }
  return null
}

function updateSendState() {
  const busy = Boolean(streamFor(activeConversationId))
  sendBtn.disabled = busy
  sendBtn.classList.toggle('is-sending', busy)
}

function clearConversationView() {
  conversation?.querySelectorAll('.msg-row, .msg-time').forEach(message => message.remove())
  setEmptyState(false)
}

function appendConversationMessage(message) {
  if (message.role === 'user') {
    appendUserMessage(message.content, message.attachments || [], message.created_at)
    return
  }
  const text = createAssistantMessage()
  setAssistantContent(text, message.content)
}

async function openConversation(id) {
  discardTemporaryChat()
  try {
    const response = await fetch(`${API_BASE}/api/chat/conversations/${id}`)
    if (!response.ok) throw new Error(`Conversation returned ${response.status}`)
    const data = await response.json()
    activeConversationId = data.id
    viewToken += 1
    syncActiveConversation(data.id)
    clearConversationView()
    data.messages.forEach(appendConversationMessage)
    // A reply still being written isn't in the history yet: put the live row back.
    const live = streamFor(data.id)
    if (live?.row && data.messages[data.messages.length - 1]?.role === 'user') conversation.append(live.row)
    updateSendState()
    document.querySelectorAll('.recent-item').forEach(item => item.classList.toggle('is-active', item.dataset.conversationId === String(id)))
    showChat()
    conversation.scrollTop = conversation.scrollHeight
  } catch (error) {
    console.error('Could not open conversation', error)
  }
}

// ── Chat options menu (⋯ on each recent chat) ──────────────────────────────
let openMenu = null

function closeChatMenu() {
  openMenu?.menu.remove()
  openMenu?.row.classList.remove('menu-open')
  openMenu = null
}

function openChatMenu(row, item) {
  const wasOpen = openMenu?.row === row
  closeChatMenu()
  if (wasOpen) return
  const menu = document.createElement('div')
  menu.className = 'chat-menu'
  menu.setAttribute('role', 'menu')
  menu.addEventListener('click', event => event.stopPropagation())

  const ICON = {
    pin: '<path d="M9 4h6l-1 6 3.5 3.5h-11L10 10zM12 13.5V20"/>',
    rename: '<path d="M4.5 19.5l1-4L15.8 5.2a2 2 0 0 1 2.9 2.9L8.5 18.5zM14 7l3 3"/>',
    delete: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6"/>',
  }
  const showActions = () => {
    const action = (name, label, run, className = '') => {
      const button = document.createElement('button')
      button.type = 'button'
      button.className = `chat-menu-item ${className}`
      button.setAttribute('role', 'menuitem')
      button.innerHTML = `<svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round">${ICON[name]}</svg><span>${label}</span>`
      button.addEventListener('click', run)
      return button
    }
    menu.replaceChildren(
      action('pin', item.pinned ? 'Unpin' : 'Pin', event => updateConversation(item.id, { pinned: !item.pinned }, event.currentTarget)),
      action('rename', 'Rename', showRename),
      action('delete', 'Delete', showConfirm, 'is-danger'),
    )
    menu.querySelector('button').focus()
  }

  const showRename = () => {
    menu.innerHTML = '<form><p class="chat-menu-title">Rename chat</p><input class="chat-menu-input" type="text" maxlength="200" aria-label="Chat name" />' +
      '<div class="chat-menu-actions"><button type="button" class="chat-menu-btn">Cancel</button><button type="submit" class="chat-menu-btn is-primary">Save</button></div></form>'
    const input = menu.querySelector('input')
    input.value = item.title || ''
    menu.querySelector('.chat-menu-btn').addEventListener('click', closeChatMenu)
    menu.querySelector('form').addEventListener('submit', event => {
      event.preventDefault()
      const title = input.value.trim()
      if (!title) return input.focus()
      if (title === item.title) return closeChatMenu()
      updateConversation(item.id, { title }, menu.querySelector('.is-primary'))
    })
    input.focus()
    input.select()
  }

  // Deleting can't be undone (messages and attached files go too), so confirm in place.
  const showConfirm = () => {
    menu.innerHTML = '<p class="chat-menu-title">Delete this chat?</p>' +
      '<p class="chat-menu-note">Its messages and attached files will be permanently deleted.</p>' +
      '<div class="chat-menu-actions"><button type="button" class="chat-menu-btn">Cancel</button>' +
      '<button type="button" class="chat-menu-btn is-danger">Delete</button></div>'
    const [cancel, confirm] = menu.querySelectorAll('.chat-menu-btn')
    cancel.addEventListener('click', closeChatMenu)
    confirm.addEventListener('click', () => deleteConversation(item.id, confirm))
    confirm.focus()
  }

  showActions()
  row.classList.add('menu-open')
  // Attached to <body> with fixed coordinates: the recent list scrolls and
  // would clip a menu placed inside it.
  document.body.append(menu)
  const anchor = row.querySelector('.recent-more').getBoundingClientRect()
  const place = () => {
    const height = menu.offsetHeight
    const below = anchor.bottom + 4
    menu.style.top = `${below + height > window.innerHeight - 8 ? Math.max(8, anchor.top - height - 4) : below}px`
    menu.style.left = `${Math.max(8, anchor.right - menu.offsetWidth)}px`
  }
  place()
  new MutationObserver(place).observe(menu, { childList: true })  // confirm step is taller
  openMenu = { row, menu }
}

// Rename or pin a chat.
async function updateConversation(id, changes, button) {
  button.disabled = true
  try {
    const response = await fetch(`${API_BASE}/api/chat/conversations/${id}`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(changes),
    })
    if (!response.ok) throw new Error(`Chat update returned ${response.status}`)
    closeChatMenu()
    await loadConversations()
  } catch (error) {
    console.error('Could not update conversation', error)
    button.disabled = false
    ;(button.querySelector('span') || button).textContent = 'Try again'
  }
}

async function deleteConversation(id, button) {
  button.disabled = true
  button.textContent = 'Deleting…'
  try {
    const response = await fetch(`${API_BASE}/api/chat/conversations/${id}`, { method: 'DELETE' })
    if (!response.ok) throw new Error(`Delete returned ${response.status}`)
    closeChatMenu()
    if (id === activeConversationId) startNewChat()
    await loadConversations()
  } catch (error) {
    console.error('Could not delete conversation', error)
    button.disabled = false
    button.textContent = 'Try again'
  }
}

document.addEventListener('click', closeChatMenu)
document.addEventListener('keydown', event => { if (event.key === 'Escape') closeChatMenu() })

async function loadConversations() {
  const list = document.getElementById('recent-list')
  if (!list) return
  try {
    const response = await fetch(`${API_BASE}/api/chat/conversations?limit=20`)
    if (!response.ok) throw new Error(`Conversations returned ${response.status}`)
    const conversations = await response.json()
    conversationRetries = 0
    list.innerHTML = ''
    if (!conversations.length) {
      list.innerHTML = '<li class="recent-empty">No conversations yet</li>'
      return
    }
    conversations.forEach(item => {
      const li = document.createElement('li')
      li.className = `recent-row${item.pinned ? ' is-pinned' : ''}`
      const button = document.createElement('button')
      button.className = 'recent-item'
      button.dataset.conversationId = item.id
      button.type = 'button'
      button.innerHTML = item.pinned
        ? '<svg viewBox="0 0 24 24" width="16" height="16" role="img" aria-label="Pinned"><path d="M9 4h6l-1 6 3.5 3.5h-11L10 10zM12 13.5V20" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg><span></span>'
        : '<svg viewBox="0 0 24 24" width="16" height="16"><path d="M4 5h16v11H8l-4 4z" stroke="currentColor" stroke-width="2" fill="none" stroke-linejoin="round"/></svg><span></span>'
      button.querySelector('span').textContent = item.title || `Conversation ${item.id}`
      button.addEventListener('click', () => openConversation(item.id))
      if (item.id === activeConversationId) button.classList.add('is-active')

      const more = document.createElement('button')
      more.className = 'recent-more'
      more.type = 'button'
      more.setAttribute('aria-label', 'Chat options')
      more.setAttribute('aria-haspopup', 'menu')
      more.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16"><circle cx="5" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="19" cy="12" r="1.6" fill="currentColor"/></svg>'
      more.addEventListener('click', event => {
        event.stopPropagation()
        openChatMenu(li, item)
      })

      li.append(button, more)
      list.append(li)
    })
  } catch (error) {
    // A network error (not an HTTP error) usually means the server is still starting
    // or briefly unreachable: keep trying for a minute before giving up.
    const offline = error instanceof TypeError
    if (offline && conversationRetries < 30) {
      conversationRetries += 1
      list.innerHTML = '<li class="recent-empty">Connecting to Luna…</li>'
      setTimeout(loadConversations, 2000)
      return
    }
    list.innerHTML = '<li class="recent-empty">Could not load conversations</li>'
    console.error('Could not load conversations', error)
  }
}
let conversationRetries = 0

// My day: one list of the user's Google tasks and the ones Luna added. Today also has what's
// overdue and what has no date; another day picked in the calendar has what's due then.
let homeTasks = null          // null until loaded, false when both sources failed
let homeTasksNote = ''
let homeDay = null            // { year, month, day } picked in the calendar
async function loadTasks() {
  const load = async (path) => {
    const response = await fetch(API_BASE + path)
    const body = await response.json().catch(() => null)
    if (!response.ok) throw Object.assign(new Error(body?.detail?.message || `Tasks returned ${response.status}`), { kind: body?.detail?.kind })
    return body
  }
  const [luna, google] = await Promise.allSettled([load('/api/calendar/tasks?completed=false'), load('/api/tasks/google')])
  for (const part of [luna, google]) if (part.status === 'rejected' && part.reason.kind !== 'not_configured') console.error('Could not load tasks', part.reason)
  homeTasksNote = google.status === 'rejected' && google.reason.kind !== 'not_configured' ? (google.reason.kind ? google.reason.message : 'Couldn’t reach Google Tasks.')
    : luna.status === 'rejected' ? 'Couldn’t load the tasks Luna added.' : ''
  homeTasks = luna.status === 'rejected' && google.status === 'rejected' ? false : [
    ...(google.value?.tasks || []).map(task => {
      const [y, m, d] = (task.due || '').split('-').map(Number)      // a day, not a moment: no time zone
      return { key: `google:${task.id}`, title: task.title, at: task.due ? new Date(y, m - 1, d, 23, 59) : null,
        done: ['POST', `/api/tasks/google/${encodeURIComponent(task.list_id)}/${encodeURIComponent(task.id)}/complete`] }
    }),
    ...(luna.value || []).map(task => ({ key: `luna:${task.id}`, title: task.title, at: task.due_date ? new Date(task.due_date) : null,
      done: ['PATCH', `/api/calendar/tasks/${task.id}/complete`] })),
  ]
  drawDayTasks()
}

function drawDayTasks() {
  const list = document.getElementById('task-list')
  if (!list || !homeDay) return
  const start = new Date(homeDay.year, homeDay.month, homeDay.day), end = new Date(homeDay.year, homeDay.month, homeDay.day + 1)
  const isToday = new Date().toDateString() === start.toDateString()
  const line = text => myDayEl('li', 'task-empty', text)
  if (homeTasks === null) return list.replaceChildren(line('Loading tasks…'))
  if (!homeTasks) return list.replaceChildren(line('Could not load tasks.'))
  const shown = homeTasks.filter(task => (task.at ? task.at < end && (isToday || task.at >= start) : isToday))
    .sort((a, b) => (a.at ?? Infinity) - (b.at ?? Infinity))
  const rows = shown.map(task => {
    const item = myDayEl('li', 'task-item')
    const label = myDayEl('label')
    const checkbox = Object.assign(document.createElement('input'), { type: 'checkbox' })
    const check = myDayEl('span', 'task-check')
    check.setAttribute('aria-hidden', 'true')
    label.append(checkbox, check, myDayEl('span', 'task-title', task.title))
    if (task.at) {
      const late = isToday && task.at < start
      const wholeDay = task.at.getHours() === 23 && task.at.getMinutes() === 59
      label.append(myDayEl('span', `task-due${late ? ' is-late' : ''}`, late ? `Overdue · ${task.at.toLocaleDateString([], { month: 'short', day: 'numeric' })}`
        : wholeDay ? (isToday ? 'Today' : '') : task.at.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })))
    }
    item.append(label)
    checkbox.addEventListener('change', async () => {
      checkbox.disabled = true
      try {
        const [method, path] = task.done
        const response = await fetch(API_BASE + path, { method })
        if (!response.ok) throw new Error((await response.json().catch(() => null))?.detail?.message || 'Couldn’t check that off.')
        item.classList.add('is-complete')
        homeTasks = (homeTasks || []).filter(other => other.key !== task.key)
        setTimeout(drawDayTasks, 260)
      } catch (error) {
        checkbox.checked = false
        checkbox.disabled = false
        showToast(error.message)
        console.error('Could not complete task', error)
      }
    })
    return item
  })
  if (!rows.length) rows.push(line(isToday ? 'Nothing to do.' : 'Nothing due this day.'))
  if (homeTasksNote) rows.push(line(homeTasksNote))
  list.replaceChildren(...rows)
}

function formatMessageTime(date) {
  if (Number.isNaN(date.getTime())) date = new Date()
  const clock = date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  const today = new Date()
  if (date.toDateString() === today.toDateString()) return clock
  const yesterday = new Date(today); yesterday.setDate(today.getDate() - 1)
  if (date.toDateString() === yesterday.toDateString()) return `Yesterday ${clock}`
  return `${date.toLocaleDateString([], { month: 'short', day: 'numeric' })} ${clock}`
}

function appendUserMessage(text, attachments = [], sentAt = null) {
  setEmptyState(false)
  const row = document.createElement('div')
  row.className = 'msg-row msg-row-user'
  row.innerHTML = `<div class="bubble bubble-user"><p></p></div><span class="avatar avatar-sm">J</span>`
  row.querySelector('p').textContent = text
  if (attachments.length) {
    const list = document.createElement('div')
    list.className = 'msg-attachments'
    attachments.forEach(att => list.append(buildFileChip(att, { sent: true })))
    row.querySelector('.bubble').prepend(list)
  }
  conversation?.append(row)
  const time = document.createElement('p')
  time.className = 'msg-time msg-time-user'
  // History shows when each message was actually sent (API times are UTC ISO).
  time.textContent = formatMessageTime(sentAt ? new Date(sentAt) : new Date())
  conversation?.append(time)
}

function createAssistantMessage() {
  const row = document.createElement('div')
  row.className = 'msg-row msg-row-luna'
  row.innerHTML = `<span class="avatar avatar-luna"><img src="../../resources/logo_icon.png" width="16" height="16" alt="" /></span><div class="bubble bubble-luna"><div class="md"></div></div>`
  conversation?.append(row)
  return row.querySelector('.bubble .md')
}

// Command tags are executed by the backend and stripped from live replies, but
// stored history still contains them — hide them when re-rendering.
const COMMAND_TAG_RE = /\s*\[(?:LAUNCH|TASK|EVENT|SPOTIFY|BROWSE|MAP|WIDGET|FACE|WEB_SEARCH|WEB_RESEARCH|WEB_FETCH|AWAY):[^\]]*\]/g

// Result cards (product photos etc.) ride along as <!--luna-cards:[...]-->.
const CARDS_RE = /<!--luna-cards:([\s\S]*?)-->/

// A store price comparison rides along as <!--luna-prices:{...}-->; when present it
// replaces the plain-text list (kept for clients that can't draw it).
const PRICES_RE = /<!--luna-prices:([\s\S]*?)-->/

// The weather widget rides along as <!--luna-weather:{...}-->.
const WEATHER_RE = /<!--luna-weather:([\s\S]*?)-->/
// The live news widget rides along as <!--luna-news:{...}-->; it replaces the cards/list
// fallback. <!--luna-speak:"..."--> is only for voice.
const NEWS_RE = /<!--luna-news:([\s\S]*?)-->/
const WIDGET_RE = /<!--luna-widget:([\s\S]*?)-->/
const SPEAK_RE = /<!--luna-speak:[\s\S]*?-->/g

// Follow-up buttons (e.g. news categories) ride along as <!--luna-suggest:[{label, message}]-->.
const SUGGEST_RE = /<!--luna-suggest:([\s\S]*?)-->/

function suggestionButtons(items) {
  const valid = (Array.isArray(items) ? items : [])
    .filter(s => s && typeof s.label === 'string' && typeof s.message === 'string').slice(0, 12)
  if (!valid.length) return null
  const row = document.createElement('div')
  row.className = 'md-suggest'
  for (const s of valid) {
    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'md-suggest-btn'
    button.textContent = s.label
    button.dataset.message = s.message
    row.append(button)
  }
  return row
}

// Luna replies are Markdown; markdown.js escapes everything before adding tags.
function setAssistantContent(element, markdown) {
  let text = String(markdown || '').replace(COMMAND_TAG_RE, '').replace(SPEAK_RE, '').trim()
  const news = text.match(NEWS_RE)
  if (news && typeof window.renderNews === 'function') {
    let html = ''
    try { html = window.renderNews(JSON.parse(news[1])) } catch { html = '' }
    if (html) {
      element.innerHTML = html
      return
    }
  }
  text = text.replace(NEWS_RE, '').trim()
  let cards = []
  let suggestions = []
  const match = text.match(CARDS_RE)
  if (match) {
    try { cards = JSON.parse(match[1]) } catch { cards = [] }
    text = text.replace(CARDS_RE, '').trim()
  }
  // Weather and the luna-widget kinds (agenda, reminders, music, map, meeting) sit above the text.
  let weatherHtml = ''
  if (WEATHER_RE.test(text) || WIDGET_RE.test(text)) {
    const widget = window.lunaWidgets?.fromReply(text.replace(CARDS_RE, '').replace(PRICES_RE, '')) || {}
    weatherHtml = widget.html || ''
    text = text.replace(WEATHER_RE, '').replace(WIDGET_RE, '').trim()
    if (weatherHtml && window.lunaWidgets.standsAlone(widget.kind)) {
      element.innerHTML = weatherHtml
      window.lunaWidgets.mount(element)
      return
    }
  }
  const suggest = text.match(SUGGEST_RE)
  if (suggest) {
    try { suggestions = JSON.parse(suggest[1]) } catch { suggestions = [] }
    text = text.replace(SUGGEST_RE, '').trim()
  }
  const prices = text.match(PRICES_RE)
  if (prices) {
    text = text.replace(PRICES_RE, '').trim()
    let block = null
    try { block = JSON.parse(prices[1]) } catch { block = null }
    const html = block && typeof window.renderPriceCompare === 'function' ? window.renderPriceCompare(block) : ''
    if (html) {
      element.innerHTML = html
      return
    }
  }
  if (typeof window.renderMarkdown !== 'function') {
    element.textContent = text
    return
  }
  const cardsHtml = cards.length && typeof window.renderCards === 'function' ? window.renderCards(cards) : ''
  const body = weatherHtml + window.renderMarkdown(text)
  // A short first line ("**Tech** · Sunday") reads as a heading for the cards below it.
  const lead = body.match(/^<p>([\s\S]*?)<\/p>/)
  element.innerHTML = lead && lead[1].replace(/<[^>]+>/g, '').length <= 80
    ? lead[0] + cardsHtml + body.slice(lead[0].length)
    : cardsHtml + body
  const buttons = suggestionButtons(suggestions)
  if (buttons) element.append(buttons)
  if (weatherHtml) window.lunaWidgets?.mount(element)
}

// Tapping a follow-up button sends its message as if typed.
conversation?.addEventListener('click', event => {
  const button = event.target.closest?.('.md-suggest-btn')
  if (!button || streamFor(activeConversationId)) return
  composerInput.value = button.dataset.message || button.textContent
  sendMessage()
})

// A card image that fails to load (hotlink-blocked, removed) collapses to a
// neutral placeholder instead of a broken-image icon.
conversation?.addEventListener('error', event => {
  const img = event.target
  if (img instanceof HTMLImageElement && img.closest('.md-card-img')) {
    img.closest('.md-card-img').classList.add('is-empty')
    img.remove()
  }
}, true)

// Links in replies open in the system browser — never navigate the app window.
conversation?.addEventListener('click', event => {
  const anchor = event.target.closest('a.md-link')
  if (!anchor) return
  event.preventDefault()
  window.electronAPI?.openUrl?.(anchor.href)
})

// What a streaming draft should show: no hidden reasoning (<think>…</think>, including an
// unfinished block), no internal command tags ([LAUNCH: …]) or UI markers (<!--luna-…-->).
function visibleDraft(text) {
  let out = String(text || '').replace(/<think>[\s\S]*?<\/think>/gi, '')
  const open = out.search(/<think>/i)
  if (open !== -1) out = out.slice(0, open)
  out = out
    .replace(/\[(?:LAUNCH|TASK|EVENT|SPOTIFY|BROWSE|MAP|WIDGET|FACE|WEB_SEARCH|WEB_RESEARCH|WEB_FETCH):[^\]]*(?:\]|$)/g, '')
    .replace(/<!--[\s\S]*?(?:-->|$)/g, '')
  return out.trim()
}

// Keep following the reply only if the user hasn't scrolled up to read something.
function nearBottom() {
  return conversation.scrollHeight - conversation.scrollTop - conversation.clientHeight < 160
}

async function sendMessage({ spoken, onPart, skillId, files = [] } = {}) {
  let text = (spoken ?? composerInput.value).trim()
  if (streamFor(activeConversationId) || (!text && !pendingAttachments.length && !files.length)) return
  if (pendingAttachments.some(a => a.status === 'uploading')) {
    // Like hosted chat apps: the message goes out once its files are ready.
    sendBtn.classList.add('is-waiting')
    await Promise.allSettled(pendingAttachments.map(a => a.promise))
    sendBtn.classList.remove('is-waiting')
  }
  // `files`: already-uploaded attachments from another view (voice-only mode's scan photo).
  const ready = [...pendingAttachments.filter(a => a.status === 'ready').map(a => a.data), ...files.filter(f => f?.id)]
  if (!text && !ready.length) return
  if (!text) text = ready.length === 1 ? 'Take a look at this file.' : 'Take a look at these files.'

  // A skill picked from the + menu (or passed by another view, e.g. the
  // barcode scanner) applies to this one message.
  const skill = skillId ? { id: skillId } : (window.lunaComposerSkill?.take?.() || null)
  // "Put yourself in wake up mode": a switch on this device (voice-only.js), nothing for the server to answer.
  const switched = spoken === undefined && !ready.length ? window.lunaWakeCommand?.(text) : ''
  if (switched) {
    composerInput.value = ''
    appendUserMessage(text)
    setAssistantContent(createAssistantMessage(), switched)
    conversation.scrollTop = conversation.scrollHeight
    return switched
  }
  const origin = { conversationId: activeConversationId, view: viewToken }
  const stream = { conversationId: activeConversationId, row: null, temporary: temporaryChat, discard: false }
  liveStreams.add(stream)
  updateSendState()
  if (spoken === undefined) composerInput.value = ''
  clearPendingAttachments()
  appendUserMessage(text, ready)
  const assistantText = createAssistantMessage()
  stream.row = assistantText.closest('.msg-row')
  assistantText.textContent = ready.length ? 'Reading your file' + (ready.length > 1 ? 's' : '') + '…' : 'Thinking…'
  conversation.scrollTop = conversation.scrollHeight
  // Only follow this stream's conversation while the user is still looking at it.
  const stillHere = () => viewToken === origin.view

  try {
    // A just-clicked "New chat" must reach the backend first, or this message
    // would be appended to the previous active conversation.
    await contextSync
    const response = await fetch(`${API_BASE}/api/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message: text,
        conversation_id: activeConversationId,
        attachment_ids: ready.map(a => a.id),
        ...(skill ? { skill: skill.id } : {}),
        ...(stream.temporary ? { temporary: true } : {}),
      }),
    })
    if (!response.ok || !response.body) throw new Error(`Backend returned ${response.status}`)

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    const steps = typeof window.createAgentSteps === 'function' ? window.createAgentSteps(assistantText) : null
    let buffer = ''
    let assistant = ''
    // Live draft: tokens as the model writes them (message_delta). The finished reply
    // (message_part, after formatting and cards) replaces it at the end.
    let draft = ''
    let draftFrame = 0
    const paintDraft = () => {
      draftFrame = 0
      if (assistant) return
      const visible = visibleDraft(draft)
      if (!visible) return
      setAssistantContent(assistantText, visible)
      assistantText.classList.add('is-streaming')
      if (stream.row?.isConnected && nearBottom()) conversation.scrollTop = conversation.scrollHeight
    }
    const clearDraft = () => {
      draft = ''
      if (draftFrame) cancelAnimationFrame(draftFrame)
      draftFrame = 0
      assistantText.classList.remove('is-streaming')
    }
    while (true) {
      const { value, done } = await reader.read()
      buffer += decoder.decode(value || new Uint8Array(), { stream: !done })
      const events = buffer.split(/\n\n/)
      buffer = events.pop() || ''
      for (const event of events) {
        const line = event.split('\n').find(item => item.startsWith('data:'))
        if (!line) continue
        const payload = JSON.parse(line.slice(5).trim())
        if (steps && steps.handle(payload)) {
          // Tool steps render in their own panel; drop the "Thinking…" placeholder.
          if (!assistant && payload.type === 'tool_call') {
            clearDraft()
            assistantText.textContent = ''
          }
        } else if (payload.type === 'message_delta') {
          if (!assistant) {
            draft += payload.content || ''
            if (!draftFrame) draftFrame = requestAnimationFrame(paintDraft)
          }
        } else if (payload.type === 'draft_reset') {
          // The model's text before a tool call wasn't the answer.
          if (!assistant && draft) {
            clearDraft()
            assistantText.textContent = 'Thinking…'
          }
        } else if (payload.type === 'meta' || payload.type === 'done') {
          if (payload.conversation_id) {
            stream.conversationId = payload.conversation_id
            if (stillHere()) activeConversationId = payload.conversation_id
          }
        } else if (payload.type === 'message_part') {
          if (draft) clearDraft()   // the finished reply replaces the live draft
          // The backend streams one paragraph per part without separators.
          const part = payload.content || ''
          const needsBreak = assistant && part && !/\n\s*$/.test(assistant) && !/^\s*\n/.test(part)
          assistant += needsBreak ? `\n\n${part}` : part
          setAssistantContent(assistantText, assistant)
          if (part) onPart?.(part)
        } else if (payload.type === 'error') {
          throw Object.assign(new Error(payload.message || 'Luna could not respond'), { fromLuna: true })
        }
        if (stream.row?.isConnected) conversation.scrollTop = conversation.scrollHeight
      }
      if (done) break
    }
    if (draftFrame) cancelAnimationFrame(draftFrame)
    assistantText.classList.remove('is-streaming')
    if (!assistant && draft && visibleDraft(draft)) {
      // The stream ended without a final reply (e.g. dropped connection): keep what arrived.
      assistant = visibleDraft(draft)
      setAssistantContent(assistantText, assistant)
    }
    if (!assistant) assistantText.textContent = 'I did not receive a response.'
    await loadConversations()
    window.dispatchEvent(new Event('luna:reply-done'))   // e.g. the personality panel refreshes its mood
    return assistant
  } catch (error) {
    assistantText.textContent = error.fromLuna ? error.message : `I couldn't reach Luna's backend. ${error.message}`
    assistantText.classList.add('chat-error')
    throw error
  } finally {
    liveStreams.delete(stream)
    // The user left this temporary chat while it was replying.
    if (stream.discard) deleteConversationQuietly(stream.conversationId)
    updateSendState()
    if (stream.row?.isConnected) composerInput.focus()
  }
}

function flashSend() {
  if ((!composerInput.value.trim() && !pendingAttachments.length) || streamFor(activeConversationId)) return
  // Sending empties the box, so the live talk button lands under the pointer: a double click mustn't start it.
  const talk = document.getElementById('voice-mode-btn')
  if (talk) { talk.disabled = true; setTimeout(() => { talk.disabled = false }, 600) }
  sendBtn.style.transform = 'scale(0.9)'
  setTimeout(() => { sendBtn.style.transform = '' }, 120)
  sendMessage().catch(() => {})   // the error is already shown in the reply bubble
}

// Voice mode (voice-input.js) sends spoken turns through the normal chat path
// and hears each reply paragraph as it streams in.
window.lunaChat = {
  isBusy: () => !!streamFor(activeConversationId),
  send(text, { onPart, files } = {}) {
    return sendMessage({ spoken: text, onPart, files })
  },
}
sendBtn?.addEventListener('click', flashSend)
composerInput?.addEventListener('keydown', e => {
  if (e.key === 'Enter') flashSend()
})
loadConversations()

async function initializeChat() {
  try {
    const response = await fetch(`${API_BASE}/api/chat/context`)
    const context = response.ok ? await response.json() : {}
    if (context.active_conversation_id) {
      await openConversation(context.active_conversation_id)
    } else {
      startNewChat()
    }
  } catch (error) {
    console.error('Could not initialize chat', error)
    startNewChat()
  }
  // Land on the activity dashboard; the chat above is restored and waits behind it.
  showDashboard()
}

initializeChat()

// ── Pages ──────────────────────────────────────────────────────────────────
const viewChat = document.getElementById('view-chat')
const viewDashboard = document.getElementById('view-dashboard')
const viewKnowledge = document.getElementById('view-knowledge')
const viewMood = document.getElementById('view-mood')
const viewSettings = document.getElementById('view-settings')
const viewLibrary = document.getElementById('view-library')
const viewMeeting = document.getElementById('view-meeting')
const viewNews = document.getElementById('view-news')
const viewBudget = document.getElementById('view-budget')
const viewApps = document.getElementById('view-apps')
const viewTasks = document.getElementById('view-tasks')
const viewNotes = document.getElementById('view-notes')
const viewRemote = document.getElementById('view-remote')

// Exactly one view is visible at a time — hiding only some of them left the
// previous view stacked under the new one.
function showView(target) {
  ;[viewChat, viewDashboard, viewKnowledge, viewMood, viewSettings, viewLibrary, viewMeeting, viewNews, viewBudget, viewApps, viewTasks, viewNotes, viewRemote].forEach(view => {
    view?.classList.toggle('is-hidden', view !== target)
  })
}

// Luna's mood and what moves it (mood-brain.js).
window.lunaOpenMood = () => showView(viewMood)

// App pages, opened from the Apps screen.
window.lunaOpenBudget = () => {
  showView(viewBudget)
  window.loadBudgetView?.()
}
window.lunaOpenTasks = () => {
  showView(viewTasks)
  window.loadTasksView?.()
}
window.lunaOpenNotes = () => {
  showView(viewNotes)
  window.loadNotesView?.()
}
window.lunaOpenRemote = () => {
  showView(viewRemote)
  window.loadRemoteView?.()
}
window.lunaOpenNews = () => {
  showView(viewNews)
  window.loadNewsView?.()
}
window.lunaOpenLibrary = () => {
  showView(viewLibrary)
  window.loadLibraryView?.()
}

// Library rows link back to the chat a file was shared in.
window.lunaOpenConversation = id => openConversation(id)

// Other views (e.g. News "Ask Luna") start a fresh chat with a ready message.
window.lunaAskInNewChat = (text, { skill } = {}) => {
  if (!text?.trim()) return
  startNewChat()
  // Passed directly (not through the one-line message box) so line breaks survive.
  return sendMessage({ spoken: text, skillId: skill }).catch(() => {})   // errors show in the reply bubble
}

// Deskspace (deskspace.js) is its own page: its Home button comes back here.
window.lunaShowHome = () => showDashboard()

// Home's clock, weather and mail: the same data as the left page of the voice screen.
const homeVisible = () => !document.hidden && !viewDashboard.classList.contains('is-hidden') && !document.body.classList.contains('voice-only-open')
function tickHome() {
  const now = new Date(), h = now.getHours()
  document.getElementById('home-greeting').textContent = h >= 5 && h < 12 ? 'GOOD MORNING' : h >= 12 && h < 17 ? 'GOOD AFTERNOON' : h >= 17 && h < 22 ? 'GOOD EVENING' : 'LATE NIGHT'
  document.getElementById('home-time').textContent = now.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  document.getElementById('home-date').textContent = now.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' })
}
let glanceLoadedAt = 0
async function loadHomeGlance() {
  glanceLoadedAt = Date.now()
  const list = document.getElementById('home-mail'), count = document.getElementById('home-mail-count')
  let glance
  try {
    const response = await fetch(`${API_BASE}/api/hud/glance`)
    if (!response.ok) throw new Error(`Glance returned ${response.status}`)
    glance = await response.json()
  } catch (error) {
    console.warn('Mail unavailable', error)
    if (!list.querySelector('b')) list.replaceChildren(myDayEl('li', 'dev-empty', 'Couldn’t reach Luna’s backend.'))
    return
  }
  const wx = glance.weather
  document.getElementById('home-weather').textContent = wx ? ` · ${wx.temp_f}° ${wx.condition}${wx.city ? ` · ${wx.city}` : ''}` : ''
  count.hidden = !glance.mail.count
  count.textContent = `${glance.mail.count} unread`
  const gmail = glance.sources?.gmail || {}
  list.replaceChildren(...(glance.mail.items.length ? glance.mail.items.map(mail => {
    const li = myDayEl('li')
    li.append(myDayEl('b', '', mail.title), myDayEl('span', '', mail.detail))
    return li
  }) : [myDayEl('li', 'dev-empty', gmail.status === 'ok' ? 'Inbox clear.' : gmail.status === 'off' ? 'Gmail isn’t connected.' : gmail.note || 'Gmail didn’t answer.')]))
}
document.getElementById('home-mail-open')?.addEventListener('click', () => {
  const url = 'https://mail.google.com'
  if (window.electronAPI?.openUrl) window.electronAPI.openUrl(url)
  else window.open(url, '_blank', 'noopener')
})
tickHome()
setInterval(() => {
  if (!homeVisible()) return
  tickHome()
  if (Date.now() - glanceLoadedAt > 60000) { loadHomeGlance(); loadTasks() }
}, 5000)

function showDashboard() {
  showView(viewDashboard)
  tickHome()
  loadHomeGlance()
  renderCalendar()
  loadTasks()
}
function showChat() {
  showView(viewChat)
}
window.lunaShowChat = showChat   // the voice screen's side bar
// ── Activity calendar (real): messages per local day from the backend ──────
let calendarMonth = (() => { const d = new Date(); return { year: d.getFullYear(), month: d.getMonth() } })()
let calendarData = null
let calendarEvents = { items: [], google: '' }

// Events on one day. Dates are read as the server wrote them (your time zone); an event over
// several days is on each of them, and an end at midnight doesn't count as another day.
function eventsOn(year, month, day) {
  const key = `${year}-${String(month + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`
  return (calendarEvents.items || []).filter(i => {
    const from = i.start.slice(0, 10), end = i.end || i.start, to = end.slice(0, 10)
    return from === key || (from < key && (to > key || (to === key && end.slice(11, 16) !== '00:00')))
  })
}
async function renderCalendar() {
  const grid = document.getElementById('calendar-grid')
  const navLabel = document.getElementById('month-nav-label')
  const now = new Date()
  const { year, month } = calendarMonth
  const isCurrentMonth = year === now.getFullYear() && month === now.getMonth()
  if (navLabel) navLabel.textContent = new Date(year, month, 1).toLocaleDateString(undefined, { month: 'long', year: 'numeric' })

  // Luna chats shade each day; events (Google Calendar, Luna) and reminders show as dots.
  const load = async path => {
    const response = await fetch(`${API_BASE}${path}?year=${year}&month=${month + 1}`)
    if (!response.ok) throw new Error(`${path} returned ${response.status}`)
    return response.json()
  }
  const [activity, events] = await Promise.allSettled([load('/api/chat/activity'), load('/api/calendar/month')])
  if (calendarMonth.year !== year || calendarMonth.month !== month) return     // another month was opened meanwhile
  if (activity.status === 'rejected') console.error('Could not load activity', activity.reason)
  if (events.status === 'rejected') console.error('Could not load the calendar', events.reason)
  calendarData = activity.value || { days: [] }
  calendarEvents = events.value || { items: [], google: 'unavailable' }
  const note = { reconnect: 'Google Calendar needs reconnecting on the Luna server.', off: 'Google Calendar isn’t connected.',
    error: 'Google Calendar didn’t answer.', unavailable: 'Couldn’t load your calendar events.' }[calendarEvents.google]
  document.getElementById('calendar-note').textContent = note || ''

  const byDay = new Map((calendarData.days || []).map(d => [d.day, d]))
  const firstWeekday = new Date(year, month, 1).getDay()
  const daysInMonth = new Date(year, month + 1, 0).getDate()
  grid.innerHTML = ''
  const addCell = (day, className, title) => {
    const cell = document.createElement('div')
    cell.className = className
    if (day != null) {
      cell.innerHTML = `<span class="cal-day-num">${day}</span>`
      cell.dataset.day = String(day)
      cell.title = title
      const on = eventsOn(year, month, day)
      if (on.length) {
        const dots = document.createElement('span')
        dots.className = 'cal-dots'
        on.slice(0, 3).forEach(i => dots.append(Object.assign(document.createElement('i'), { className: i.source === 'google' ? 'is-google' : '' })))
        cell.append(dots)
        cell.title = `${on.map(i => i.title).join(', ')} · ${title}`
      }
      cell.addEventListener('click', () => selectDay(day))
    }
    grid.appendChild(cell)
  }
  for (let i = 0; i < firstWeekday; i++) addCell(null, 'cal-day is-empty')
  for (let day = 1; day <= daysInMonth; day++) {
    const info = byDay.get(day) || { level: 0, messages: 0 }
    const isToday = isCurrentMonth && day === now.getDate()
    const isFuture = isCurrentMonth && day > now.getDate()
    const title = info.messages ? `${info.messages} message${info.messages === 1 ? '' : 's'}` : 'No chats'
    addCell(day, `cal-day level-${info.level}${isToday ? ' is-today' : ''}${isFuture ? ' is-future' : ''}`, title)
  }
  const trailing = (7 - ((firstWeekday + daysInMonth) % 7)) % 7
  for (let i = 0; i < trailing; i++) addCell(null, 'cal-day is-empty')

  selectDay(isCurrentMonth ? now.getDate() : 1)
}

document.getElementById('month-prev')?.addEventListener('click', () => {
  calendarMonth = calendarMonth.month === 0 ? { year: calendarMonth.year - 1, month: 11 } : { year: calendarMonth.year, month: calendarMonth.month - 1 }
  renderCalendar()
})
document.getElementById('month-next')?.addEventListener('click', () => {
  calendarMonth = calendarMonth.month === 11 ? { year: calendarMonth.year + 1, month: 0 } : { year: calendarMonth.year, month: calendarMonth.month + 1 }
  renderCalendar()
})

function selectDay(day) {
  document.querySelectorAll('.cal-day').forEach(cell => cell.classList.remove('is-selected'))
  document.querySelector(`.cal-day[data-day="${day}"]`)?.classList.add('is-selected')

  const now = new Date()
  const { year, month } = calendarMonth
  const isToday = year === now.getFullYear() && month === now.getMonth() && day === now.getDate()
  document.getElementById('day-detail-date').textContent = isToday
    ? 'Today'
    : new Date(year, month, day).toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })

  homeDay = { year, month, day }
  drawDayTasks()
}

// ── Reminders from Luna (event heads-ups, task due) ─────────────────────────
// The backend also raises a Windows notification; this shows it in-app too.
const toastHost = document.createElement('div')
toastHost.className = 'luna-toasts'
document.body.append(toastHost)

function showToast(message) {
  const toast = document.createElement('div')
  toast.className = 'luna-toast'
  const text = document.createElement('span')
  text.textContent = message
  const close = document.createElement('button')
  close.type = 'button'
  close.setAttribute('aria-label', 'Dismiss')
  close.textContent = '×'
  close.addEventListener('click', () => toast.remove())
  toast.append(text, close)
  toastHost.append(toast)
  setTimeout(() => toast.classList.add('is-leaving'), 12000)
  setTimeout(() => toast.remove(), 12600)
}

async function pollReminders() {
  try {
    const response = await fetch(`${API_BASE}/api/system/proactive`)
    if (response.ok) ((await response.json()).messages || []).forEach(showToast)
  } catch { /* backend restarting — try again next tick */ }
}
setInterval(pollReminders, 30000)
