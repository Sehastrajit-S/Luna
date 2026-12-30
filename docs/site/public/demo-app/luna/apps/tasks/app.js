/**
 * Tasks app: your to-dos (/api/tasks), projects with milestones and subtasks (/api/projects),
 * study roadmaps (/api/roadmaps) and a timeline of everything with a date. Looks like Clock (apps/face.js).
 */
'use strict'

;(function () {
  const API = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
  const root = document.getElementById('view-tasks')
  if (!root) return
  const { el, svg, row, readout, line, dialog, ask } = window.lunaFace
  const app = document.getElementById('tk-app')
  const panel = id => app.querySelector(`[data-screen="${id}"]`)

  let tasks = [], lists = [], completedTotal = 0
  let projects = [], maps = [], done = {}, leetcode = {}
  const problem = { tasks: '', projects: '', roadmaps: '' }      // why a part couldn't load
  let path = []                 // in Projects: [project, milestone, task, subtask, …]
  let roadmap = null, topic = null
  let day = null
  let doneShown = 30

  const pad = window.lunaFace.two
  const dayKey = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
  const today = () => dayKey(new Date())
  const fromKey = k => new Date(`${k}T00:00:00`)
  const addDays = (k, n) => { const d = fromKey(k); d.setDate(d.getDate() + n); return dayKey(d) }
  const short = k => fromKey(k).toLocaleDateString(undefined, { month: 'short', day: 'numeric', ...(Math.abs(fromKey(k) - Date.now()) > 270 * 864e5 && { year: 'numeric' }) })
  const dateText = k => { const d = fromKey(k); return `${d.toLocaleDateString(undefined, { weekday: 'short' })},\n${d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}` }
  const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

  async function call(url, method = 'GET', body) {
    let r
    try { r = await fetch(`${API}/api/${url}`, { method, headers: body ? { 'Content-Type': 'application/json' } : undefined, body: body && JSON.stringify(body) }) }
    catch { throw new Error('Can’t reach Luna’s server.') }
    if (r.status === 204) return null
    const data = await r.json().catch(() => ({}))
    if (!r.ok) {
      const d = data.detail
      const error = new Error(d?.message || (Array.isArray(d) ? 'Check the fields and try again.' : `Something went wrong (${r.status}).`))
      error.status = r.status
      throw error
    }
    return data
  }
  const tell = error => { dialog(app, { title: 'That didn’t work', note: error.message, saveText: 'OK', save: () => {} }) }
  const act = fn => async (...args) => { try { await fn(...args) } catch (e) { tell(e) } }

  async function loadTasks() {
    const d = await call('tasks')
    tasks = d.tasks; lists = d.lists; completedTotal = d.completed_total
  }
  const loadProjects = async () => { projects = (await call('projects')).projects }
  async function loadRoadmaps() { const d = await call('roadmaps'); maps = d.maps; setState(d.state) }
  function setState(s) { done = Object.fromEntries(Object.entries(s.done).map(([k, v]) => [k, new Set(v)])); leetcode = s.leetcode }
  async function load() {
    await Promise.all([['tasks', loadTasks], ['projects', loadProjects], ['roadmaps', loadRoadmaps]].map(async ([k, fn]) => {
      try { await fn(); problem[k] = '' }
      catch (e) { problem[k] = e.status === 404 ? 'This needs a newer Luna server. Update the server Luna runs on.' : e.message }
    }))
    render()
  }

  const card = (...c) => el('section', { className: 'fx-card' }, c)
  const bar = (...c) => el('div', { className: 'fx-bar' }, c)
  const plus = (label, click) => el('button', { className: 'fx-round', 'aria-label': label, title: label, on: { click } }, '+')
  const back = (text, click) => el('button', { className: 'fx-pill is-back', on: { click } }, `‹ ${text}`)
  const pill = (text, click, cls = '') => el('button', { className: `fx-pill ${cls}`, on: { click } }, text)
  const place = text => el('p', { className: 'fx-place' }, text)
  const note = text => el('p', { className: 'fx-note' }, text)
  const label = (text, right) => el('p', { className: 'fx-label' }, el('span', {}, text), right && el('span', {}, right))
  const rows = items => el('ul', { className: 'fx-rows' }, items)
  const empty = text => el('p', { className: 'fx-empty' }, text)

  // ── To-dos ──
  const isDateOnly = d => d.getHours() === 23 && d.getMinutes() === 59
  const due = t => t.due_date ? new Date(t.due_date) : null
  const late = t => { const d = due(t); return Boolean(d && !t.completed && dayKey(d) < today()) }
  const toggle = act(async t => {
    Object.assign(t, await call(`tasks/${t.id}`, 'PATCH', { completed: !t.completed }))
    completedTotal += t.completed ? 1 : -1
    render()
  })
  function taskRow(t) {
    const d = due(t), k = d && dayKey(d)
    return row({
      title: t.title, done: t.completed, open: () => editTask(t),
      meta: [t.priority === 'high' && 'High priority', t.list_name, d && !isDateOnly(d) && d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })].filter(Boolean).join(' · '),
      value: k && !t.completed ? (k === today() ? 'Today' : k === addDays(today(), 1) ? 'Tomorrow' : short(k)) : null, valueBad: late(t),
      check: { pct: t.completed ? 100 : 0, toggle: () => toggle(t) },
    })
  }
  function renderTasks() {
    const open = tasks.filter(t => !t.completed).sort((a, b) => (due(a) ?? Infinity) - (due(b) ?? Infinity) || b.id - a.id)
    const closed = tasks.filter(t => t.completed).sort((a, b) => (b.completed_at || '').localeCompare(a.completed_at || ''))
    const overdue = open.filter(late), now = open.filter(t => !late(t) && t.due_date && dayKey(due(t)) === today()), rest = open.filter(t => !late(t) && !now.includes(t))
    const group = (name, items) => items.length ? [label(name, String(items.length)), rows(items.map(taskRow))] : []
    panel('tasks').replaceChildren(
      card(bar(plus('New task', () => editTask())), readout(pad(open.length), { date: dateText(today()), reel: overdue.length + now.length }),
        place(open.length === 1 ? 'Open task' : 'Open tasks'),
        note([overdue.length && `${overdue.length} overdue`, now.length && `${now.length} due today`, `${completedTotal} done so far`].filter(Boolean).join(' · '))),
      card(problem.tasks && empty(problem.tasks), group('Overdue', overdue), group('Today', now), group(overdue.length || now.length ? 'Later' : 'To do', rest),
        !tasks.length && !problem.tasks && empty('Nothing to do. Add a task with +, or tell Luna.'),
        closed.length > 0 && [label('Done', String(completedTotal)), rows(closed.slice(0, doneShown).map(taskRow)),
          closed.length > doneShown && el('div', { className: 'fx-actions' }, pill('Show more', () => { doneShown += 50; render() }))]))
  }
  function editTask(t) {
    const d = t && due(t)
    const box = dialog(app, {
      title: t ? 'Edit task' : 'New task', saveText: t ? 'Save' : 'Add',
      fields: [
        { label: 'Name', name: 'title', value: t?.title, maxlength: '300', placeholder: 'What needs doing?' },
        [{ label: 'Due date', name: 'date', type: 'date', value: d ? dayKey(d) : '' }, { label: 'Time', name: 'time', type: 'time', value: d && !isDateOnly(d) ? `${pad(d.getHours())}:${pad(d.getMinutes())}` : '' }],
        [{ label: 'Priority', name: 'priority', type: 'select', value: t?.priority || 'medium', options: [['low', 'Low'], ['medium', 'Normal'], ['high', 'High']] },
          { label: 'List', name: 'list', value: t?.list_name, maxlength: '40', placeholder: 'None', list: 'tk-lists' }],
        { label: 'Notes', name: 'notes', type: 'textarea', value: t?.description, maxlength: '5000', rows: '3' },
      ],
      save: async v => {
        if (!v.title.trim()) throw new Error('Give the task a name.')
        const body = { title: v.title.trim(), description: v.notes, priority: v.priority, list_name: v.list.trim() || null,
          due_date: v.date ? new Date(`${v.date}T${v.time || '23:59'}:00`).toISOString() : null }
        await call(t ? `tasks/${t.id}` : 'tasks', t ? 'PATCH' : 'POST', body)
        await load()
      },
      remove: t && (async () => { await call(`tasks/${t.id}`, 'DELETE'); await load() }),
    })
    box.append(el('datalist', { id: 'tk-lists' }, lists.map(name => new Option(name))))
  }

  // ── Projects ──
  const progress = n => n.subtasks?.length ? Math.round(n.subtasks.reduce((s, c) => s + progress(c), 0) / n.subtasks.length) : n.progress || 0
  const setAll = (n, pct) => { if (n.subtasks?.length) n.subtasks.forEach(c => setAll(c, pct)); else n.progress = pct }
  const allTasks = p => p.milestones.flatMap(m => m.tasks)
  function projectPct(p) {
    const all = allTasks(p), weight = all.reduce((s, t) => s + (t.weight || 1), 0)
    return weight ? Math.round(all.reduce((s, t) => s + (t.weight || 1) * progress(t), 0) / weight) : 0
  }
  const newId = () => 'x' + crypto.getRandomValues(new Uint32Array(2)).reduce((s, n) => s + n.toString(36), '')
  // Every change works on a copy: what's on screen only changes once the server has saved it.
  async function change(pid, edit) {
    const copy = structuredClone(projects.find(p => p.id === pid))
    edit(copy)
    try {
      const saved = await call(`projects/${pid}`, 'PUT', copy)
      projects = projects.map(p => p.id === pid ? saved : p)
    } catch (e) {
      if (e.status === 409 || e.status === 404) { await loadProjects().catch(() => {}); render() }
      throw e
    }
    render()
  }
  const find = (p, [mid, ...ids]) => {
    const m = p?.milestones.find(x => x.id === mid)
    return ids.reduce((node, id) => (node?.tasks || node?.subtasks || []).find(x => x.id === id), m)
  }
  const goTo = next => { path = next; screens.show('projects', { quiet: true }); render(); app.querySelector('.fx-content').scrollTop = 0; app.scrollTop = 0 }

  function renderProjects() {
    const p = projects.find(x => x.id === path[0]), node = p && path.length > 2 ? find(p, path.slice(1)) : null
    if (node) return renderNode(p, node)
    path = p ? [p.id] : []
    if (p) return renderProject(p)
    const active = projects.filter(x => !x.archived), old = projects.filter(x => x.archived)
    const pct = active.length ? Math.round(active.reduce((s, x) => s + projectPct(x), 0) / active.length) : 0
    const projectRow = x => {
      const all = allTasks(x), n = all.filter(t => progress(t) >= 100).length
      return row({ title: x.title, meta: [`${n} of ${plural(all.length, 'task')}`, x.deadline && `due ${short(x.deadline)}`].filter(Boolean).join(' · '),
        metaBad: x.deadline && x.deadline < today() && projectPct(x) < 100, value: `${projectPct(x)}%`, open: () => goTo([x.id]) })
    }
    panel('projects').replaceChildren(
      card(bar(!problem.projects && plus('New project', () => editProject())), readout(pct, { unit: '%', date: dateText(today()), reel: active.length }), place(active.length === 1 ? 'One project' : 'All projects'), line(pct)),
      card(problem.projects && empty(problem.projects), rows(active.map(projectRow)),
        !active.length && !problem.projects && empty('No projects yet. Add one with +, or bring them over from a Progress app.'),
        old.length > 0 && el('details', { className: 'fx-more' }, el('summary', {}, `Archived (${old.length})`), rows(old.map(projectRow))),
        !problem.projects && el('div', { className: 'fx-actions' }, pill('Import from Progress', importProgress))))
  }
  function renderProject(p) {
    const pct = projectPct(p), all = allTasks(p), n = all.filter(t => progress(t) >= 100).length
    panel('projects').replaceChildren(
      card(bar(back('Projects', () => goTo([])), pill('Edit', () => editProject(p)), plus('Add task', () => editNode(p, null))),
        readout(pct, { unit: '%', date: p.deadline ? `Due\n${short(p.deadline)}` : 'No\ndeadline', reel: all.length - n }), place(p.title), note(`${n} of ${plural(all.length, 'task')} done`), line(pct)),
      card(p.milestones.map(m => [
        label(m.title, `${m.tasks.filter(t => progress(t) >= 100).length}/${m.tasks.length}`),
        m.tasks.length ? rows(m.tasks.map(t => nodeRow(p, [p.id, m.id, t.id], t, true))) : note('No tasks yet'),
      ]), el('div', { className: 'fx-actions' }, pill('Add milestone', () => dialog(app, { title: 'New milestone', saveText: 'Add', fields: [{ label: 'Name', name: 'title', maxlength: '200' }],
        save: v => { if (!v.title.trim()) throw new Error('Give it a name.'); return change(p.id, c => { c.milestones.push({ id: newId(), title: v.title.trim(), tasks: [] }) }) } })))))
  }
  function nodeRow(p, at, n, whole) {
    const pct = progress(n), subs = n.subtasks || []
    return row({
      title: n.title, done: pct >= 100, open: () => goTo(at), value: subs.length || (pct > 0 && pct < 100) ? `${pct}%` : null,
      meta: [n.dueDate && short(n.dueDate), n.priority === 'high' && 'High priority', subs.length && plural(subs.length, 'subtask')].filter(Boolean).join(' · '),
      metaBad: n.dueDate && n.dueDate < today() && pct < 100,
      check: { pct, label: `${pct}%`, toggle: act(() => change(p.id, c => {
        const x = find(c, at.slice(1))
        if (whole || x.subtasks?.length) setAll(x, pct >= 100 ? 0 : 100)
        else x.progress = pct >= 100 ? 0 : Math.min(100, pct + 25)      // a subtask fills up a quarter at a time
      })) },
    })
  }
  function renderNode(p, n) {
    const subs = n.subtasks || [], pct = progress(n), up = path.length > 3 ? path.slice(0, -1) : [p.id], at = [...path]
    const parent = path.length > 3 ? find(p, path.slice(1, -1)).title : p.title
    panel('projects').replaceChildren(
      card(bar(back(parent.length > 18 ? parent.slice(0, 17) + '…' : parent, () => goTo(up)), pill('Edit', () => editNode(p, at, n)), plus('Add subtask', () => editNode(p, at))),
        readout(pct, { unit: '%', date: n.dueDate ? `Due\n${short(n.dueDate)}` : null, reel: subs.length ? subs.filter(s => progress(s) < 100).length : null }), place(n.title),
        note([subs.length ? `${subs.filter(s => progress(s) >= 100).length} of ${plural(subs.length, 'subtask')} done` : 'No subtasks', n.priority && `${n.priority} priority`, n.weight > 1 && `counts ${n.weight}×`].filter(Boolean).join(' · ')), line(pct)),
      card(n.notes && [label('Notes'), el('p', { className: 'fx-empty', style: 'white-space:pre-wrap;padding:0 2px' }, n.notes)], subs.length > 0 && label('Subtasks'), rows(subs.map(s => nodeRow(p, [...at, s.id], s, false))),
        !subs.length && el('div', { className: 'fx-actions' }, [0, 25, 50, 75, 100].map(v => pill(`${v}%`, act(() => change(p.id, c => { find(c, at.slice(1)).progress = v })), v === pct ? 'is-main' : '')))))
  }
  function editProject(p) {
    dialog(app, {
      title: p ? 'Edit project' : 'New project', saveText: p ? 'Save' : 'Create', removeText: 'Delete',
      fields: [{ label: 'Name', name: 'title', value: p?.title, maxlength: '200' }, { label: 'Deadline', name: 'deadline', type: 'date', value: p?.deadline },
        ...(p ? [{ label: 'Status', name: 'archived', type: 'select', value: p.archived ? 'yes' : '', options: [['', 'Active'], ['yes', 'Archived']] }] : [])],
      save: async v => {
        if (!v.title.trim()) throw new Error('Give the project a name.')
        if (p) return change(p.id, c => { c.title = v.title.trim(); c.deadline = v.deadline || null; c.archived = v.archived === 'yes' })
        const made = await call('projects', 'POST', { title: v.title.trim(), deadline: v.deadline || null })
        projects.push(made)
        goTo([made.id])
      },
      remove: p && (() => { ask(app, `Delete ${p.title}?`, 'Its milestones and tasks go too. This can’t be undone.', async () => { await call(`projects/${p.id}`, 'DELETE'); await loadProjects(); goTo([]) }) }),
    })
  }
  // at: where it goes (null = pick a milestone). n: the one being edited, which sits at `at`.
  function editNode(p, at, n) {
    const top = !at || (n && at.length === 3)
    dialog(app, {
      title: n ? 'Edit' : at ? 'New subtask' : 'New task', saveText: n ? 'Save' : 'Add',
      fields: [{ label: 'Name', name: 'title', value: n?.title, maxlength: '300' },
        [{ label: 'Due date', name: 'dueDate', type: 'date', value: n?.dueDate }, { label: 'Priority', name: 'priority', type: 'select', value: n?.priority || '', options: [['', 'None'], ['low', 'Low'], ['medium', 'Normal'], ['high', 'High']] }],
        ...(top ? [[{ label: 'Weight (1–10)', name: 'weight', type: 'number', value: String(n?.weight || 1), min: '1', max: '10' },
          ...(n ? [] : [{ label: 'Milestone', name: 'milestone', type: 'select', value: p.milestones[0]?.id, options: p.milestones.map(m => [m.id, m.title]) }])]] : []),
        { label: 'Notes', name: 'notes', type: 'textarea', value: n?.notes, maxlength: '5000', rows: '3' }],
      save: v => {
        if (!v.title.trim()) throw new Error('Give it a name.')
        const fields = { title: v.title.trim(), dueDate: v.dueDate || null, priority: v.priority || null, notes: v.notes.trim() }
        if (top) fields.weight = Math.max(1, Math.min(10, parseInt(v.weight) || 1))
        return change(p.id, c => {
          if (n) return Object.assign(find(c, at.slice(1)), fields)
          const fresh = { id: newId(), progress: 0, subtasks: [], ...fields }
          if (!at) return c.milestones.find(m => m.id === v.milestone).tasks.push(fresh)
          const parentNode = find(c, at.slice(1));
          (parentNode.subtasks ||= []).push(fresh)
        })
      },
      remove: n && (async () => {
        const id = at.at(-1), up = at.length > 3 ? at.slice(0, -1) : [p.id]
        await change(p.id, c => { const holder = find(c, at.slice(1, -1)), key = holder.tasks ? 'tasks' : 'subtasks'; holder[key] = holder[key].filter(x => x.id !== id) })
        goTo(up)
      }),
    })
  }
  function importProgress() {
    dialog(app, {
      title: 'Import from Progress', saveText: 'Import', note: 'Copies projects, quick tasks and roadmap ticks into Luna. Your Progress app isn’t changed, and running it twice adds nothing twice.',
      fields: [{ label: 'Progress address, as Luna’s server reaches it', name: 'url', type: 'url', placeholder: 'http://my-server:8892', autocapitalize: 'off', autocomplete: 'off' }, { label: 'Or its exported file', name: 'file', type: 'file', accept: '.json,application/json' }],
      save: async v => {
        let body
        if (v.url.trim()) body = { url: v.url.trim() }
        else if (v.file?.size) { try { body = { projects: JSON.parse(await v.file.text()) } } catch { throw new Error('That file isn’t a Progress export.') } }
        else throw new Error('Give an address or choose a file.')
        const r = await call('projects/import', 'POST', body)
        await load()
        dialog(app, { title: 'Imported', note: `${plural(r.projects, 'project')}, ${plural(r.tasks, 'task')} and ${plural(r.roadmap_items, 'roadmap tick')} added.`, saveText: 'OK', save: () => {} })
      },
    })
  }

  // ── Roadmaps ──
  const items = m => m.topics.flatMap(t => t.items)
  const count = (m, list) => list.filter(i => done[m.id]?.has(i.id)).length
  const pctOf = (a, b) => b ? Math.round(a / b * 100) : 0
  function renderRoadmaps() {
    const m = maps.find(x => x.id === roadmap), t = m?.topics.find(x => x.id === topic), box = panel('roadmaps')
    box.classList.toggle('is-wide', Boolean(m && !t))
    if (t) return renderTopic(m, t)
    if (m) return renderMap(m)
    const all = maps.flatMap(items).length, n = maps.reduce((s, x) => s + count(x, items(x)), 0)
    box.replaceChildren(
      card(bar(), readout(pctOf(n, all), { unit: '%', date: dateText(today()), reel: maps.length }), place('Roadmaps'), note(`${n} of ${all} done`), line(pctOf(n, all))),
      card(problem.roadmaps && empty(problem.roadmaps), rows(maps.map(x => { const k = items(x).length, d = count(x, items(x))
        return row({ title: x.title, meta: `${d} of ${plural(k, x.noun)}`, value: `${pctOf(d, k)}%`, open: () => openMap(x.id) }) }))))
  }
  function openMap(id, t = null) { roadmap = id; topic = t; render(); app.querySelector('.fx-content').scrollTop = 0; app.scrollTop = 0; if (id && !t) syncLeetcode() }
  function renderMap(m) {
    const list = items(m), n = count(m, list), left = list.length - n
    const graph = el('div', { className: 'tk-graph', 'data-no-swipe': true })
    panel('roadmaps').replaceChildren(card(
      bar(back('Roadmaps', () => openMap(null)), m.id === 'neetcode' && pill(leetcode.username ? 'LeetCode' : 'Connect LeetCode', leetcodeDialog)),
      readout(pctOf(n, list.length), { unit: '%', date: `${n} done,\n${left} left` }), place(m.title),
      note(m.tags.map(tag => { const of = list.filter(i => i.tag === tag); return `${tag} ${count(m, of)}/${of.length}` }).join(' · ')),
      m.id === 'neetcode' && leetcode.username && el('p', { className: `fx-note${leetcode.error ? ' is-bad' : ''}` }, leetcode.error || `LeetCode checked ${leetcode.syncedAt ? new Date(leetcode.syncedAt).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : 'soon'}`),
      m.id === 'aws' && note('Start at the top. The order and labels are a guide, not AWS’s own.'), graph))
    drawGraph(graph, m)
  }
  function drawGraph(box, m) {
    const width = box.clientWidth
    if (!width) return
    const wide = width >= 760, P = {}
    if (wide) {
      const xs = m.topics.map(t => t.x), x0 = Math.min(...xs), y0 = Math.min(...m.topics.map(t => t.y)), span = Math.max(...xs) - x0
      const scale = Math.min(1, width / (span + 200)), w = 200 * scale, left = (width - span * scale - w) / 2
      for (const t of m.topics) P[t.id] = { x: left + (t.x - x0) * scale, y: t.y - y0, w, h: 62 }
    } else {
      const w = (width - 24) / 3
      for (const t of m.topics) P[t.id] = { x: t.col * (w + 12), y: t.row * 112, w, h: 76 }
    }
    const H = Math.max(...Object.values(P).map(p => p.y + p.h)) + 4
    // A line that would run behind another box goes down the gap beside it instead.
    const link = (a, b) => {
      const x1 = a.x + a.w / 2, y1 = a.y + a.h, x2 = b.x + b.w / 2, y2 = b.y, mid = (y1 + y2) / 2
      const between = Object.values(P).filter(p => p !== a && p !== b && p.y > y1 && p.y + p.h < b.y)
      if (wide || !between.length) return `M${x1} ${y1} C${x1} ${mid} ${x2} ${mid} ${x2} ${y2}`
      const half = (a.w + 12) / 2
      const x = [x1, x1 + half, x1 - half].sort((p, q) => Math.abs(p - x2) - Math.abs(q - x2)).find(v => !between.some(p => v > p.x - 2 && v < p.x + p.w + 2)) ?? x1
      return `M${x1} ${y1} V${y1 + 12} H${x} V${b.y - 14} H${x2} V${y2}`
    }
    const lines = m.topics.flatMap(t => t.parents.map(id => { const parent = m.topics.find(x => x.id === id)
      return `<path class="${count(m, parent.items) === parent.items.length ? 'is-full' : ''}" d="${link(P[id], P[t.id])}"/>` })).join('')
    const art = svg(lines)
    art.removeAttribute('viewBox'); art.setAttribute('width', width); art.setAttribute('height', H)
    box.style.height = `${H}px`
    box.replaceChildren(art, ...m.topics.map(t => {
      const p = P[t.id], n = count(m, t.items)
      const node = el('button', { className: `tk-node${n === t.items.length ? ' is-full' : ''}`, 'aria-label': `${t.title}, ${n} of ${t.items.length} done`, on: { click: () => openMap(m.id, t.id) } }, el('span', {}, t.title), line(pctOf(n, t.items.length)))
      Object.assign(node.style, { left: `${p.x}px`, top: `${p.y}px`, width: `${p.w}px`, height: `${p.h}px` })
      return node
    }))
  }
  function renderTopic(m, t) {
    const n = count(m, t.items)
    panel('roadmaps').replaceChildren(
      card(bar(back(m.title, () => openMap(m.id))), readout(pctOf(n, t.items.length), { unit: '%', reel: t.items.length - n, date: `${n} of\n${t.items.length}` }), place(t.title), line(pctOf(n, t.items.length)),
        t.parents.length > 0 && [label('Learn first'), el('div', { className: 'fx-actions', style: 'margin-top:0' }, t.parents.map(id => pill(m.topics.find(x => x.id === id).title, () => openMap(m.id, id))))]),
      card(rows(t.items.map(i => {
        const on = Boolean(done[m.id]?.has(i.id))
        const r = row({ title: i.title, meta: [i.tag, i.desc].filter(Boolean).join(' · '), href: i.url, done: on,
          check: { pct: on ? 100 : 0, toggle: act(async () => { setState(await call(`roadmaps/${m.id}/${i.id}`, 'PUT', { done: !on })); render() }) } })
        const extra = [i.video && ['▶', 'Video', i.video], i.guide && ['‹›', 'On NeetCode', i.guide]].filter(Boolean)
        if (extra.length) r.append(el('span', { className: 'tk-links' }, extra.map(([mark, name, href]) => el('a', { className: 'fx-round', href, target: '_blank', rel: 'noopener', title: name, 'aria-label': `${name}: ${i.title}` }, mark))))
        return r
      }))))
  }
  async function syncLeetcode() {
    if (roadmap !== 'neetcode' || !leetcode.username) return
    try { setState(await call('roadmaps/leetcode/sync', 'POST')) } catch { return }
    if (roadmap === 'neetcode' && !topic && screens.current === 'roadmaps') render()
  }
  // LeetCode's own full list, or any text with problem links or one problem name per line.
  function readSolved(text) {
    try { const d = JSON.parse(text); if (Array.isArray(d.stat_status_pairs)) return d.stat_status_pairs.filter(p => p.status === 'ac').map(p => p.stat.question__title_slug) } catch { /* plain text */ }
    const names = Object.fromEntries(items(maps.find(m => m.id === 'neetcode')).flatMap(i => [[i.title.toLowerCase(), i.id], [i.id, i.id]]))
    return [...[...text.matchAll(/leetcode\.com\/problems\/([a-z0-9-]+)/gi)].map(x => x[1].toLowerCase()), ...text.split('\n').map(l => names[l.trim().replace(/^\d+\.\s*/, '').toLowerCase()]).filter(Boolean)]
  }
  function leetcodeDialog() {
    dialog(app, {
      title: 'LeetCode', note: 'New solves get ticked by themselves, checked every 10 minutes. Your LeetCode profile must be public; no password is needed. LeetCode only shares your latest 20, so paste older ones below.',
      fields: [{ label: 'LeetCode username', name: 'username', value: leetcode.username, autocapitalize: 'off', autocomplete: 'off', spellcheck: 'false' }, { label: 'Solved before (names or links, one per line)', name: 'solved', type: 'textarea', rows: '4' }],
      save: async v => {
        if (v.solved.trim()) {
          const solved = readSolved(v.solved)
          if (!solved.length) throw new Error('No problems from this roadmap found in that text.')
          setState(await call('roadmaps/leetcode/import', 'POST', { solved }))
        }
        if (v.username.trim() !== (leetcode.username || '')) setState(await call('roadmaps/leetcode', 'PUT', { username: v.username.trim() }))
        render()
        if (leetcode.username && leetcode.error) throw new Error(leetcode.error)
      },
    })
  }

  // ── Timeline: everything with a date ──
  function dated() {
    const out = tasks.filter(t => t.due_date).map(t => ({ day: dayKey(due(t)), pct: t.completed ? 100 : 0, row: () => taskRow(t) }))
    const walk = (p, at, n, top) => {
      if (n.dueDate) out.push({ day: n.dueDate, pct: progress(n), row: () => { const r = nodeRow(p, at, n, top); r.querySelector('.fx-row-text').prepend(el('small', {}, p.title)); return r } })
      for (const s of n.subtasks || []) walk(p, [...at, s.id], s, false)
    }
    for (const p of projects) if (!p.archived) for (const m of p.milestones) for (const t of m.tasks) walk(p, [p.id, m.id, t.id], t, true)
    return out.sort((a, b) => a.day.localeCompare(b.day))
  }
  function renderTimeline() {
    day ||= today()
    const all = dated(), here = all.filter(x => x.day === day), open = all.filter(x => x.pct < 100 && x.day !== day)
    const start = addDays(day, -fromKey(day).getDay()), d = fromKey(day)
    const pick = k => () => { day = k; render() }
    const week = el('div', { className: 'tk-week', 'data-no-swipe': true },
      el('button', { 'aria-label': 'Previous week', on: { click: pick(addDays(day, -7)) } }, '‹'),
      [0, 1, 2, 3, 4, 5, 6].map(i => { const k = addDays(start, i), x = fromKey(k)
        return el('button', { className: `tk-day${k === today() ? ' is-today' : ''}${all.some(a => a.day === k && a.pct < 100) ? ' has-tasks' : ''}`, 'aria-pressed': String(k === day), 'aria-label': x.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' }), on: { click: pick(k) } },
          el('small', {}, x.toLocaleDateString(undefined, { weekday: 'narrow' })), el('strong', {}, String(x.getDate())), el('i')) }),
      el('button', { 'aria-label': 'Next week', on: { click: pick(addDays(day, 7)) } }, '›'))
    let from = null
    week.addEventListener('touchstart', e => { from = e.touches[0].clientX }, { passive: true })
    week.addEventListener('touchend', e => { const dx = e.changedTouches[0].clientX - from; if (Math.abs(dx) > 50) { day = addDays(day, dx < 0 ? 7 : -7); render() } })
    panel('timeline').replaceChildren(
      card(bar(day !== today() && pill('Today', pick(today()))), readout(pad(d.getDate()), { date: `${d.toLocaleDateString(undefined, { weekday: 'long' })},\n${d.toLocaleDateString(undefined, { month: 'short', year: 'numeric' })}`, reel: here.filter(x => x.pct < 100).length }), week),
      card(label(day === today() ? 'Today' : short(day)), here.length ? rows(here.map(x => x.row())) : note('Nothing due this day.'),
        open.length > 0 && [label('Everything else open', String(open.length)), rows(open.map(x => { const r = x.row(); if (!r.querySelector('.fx-row-value')) r.querySelector('.fx-row-main').append(el('span', { className: 'fx-row-value' }, short(x.day))); return r }))]))
  }

  function render() { ({ tasks: renderTasks, projects: renderProjects, roadmaps: renderRoadmaps, timeline: renderTimeline })[screens.current]() }
  const screens = window.lunaFace.screens(app, {
    tasks: { label: 'Tasks', icon: '<circle cx="12" cy="12" r="8.5"/><path d="M8.3 12.3l2.6 2.6 5-5.3"/>' },
    projects: { label: 'Projects', icon: '<path d="M3.8 7.2c0-1 .7-1.7 1.7-1.7h4l2 2.3h7c1 0 1.7.7 1.7 1.7v7.3c0 1-.7 1.7-1.7 1.7h-13c-1 0-1.7-.7-1.7-1.7z"/>' },
    roadmaps: { label: 'Roadmaps', icon: '<circle cx="12" cy="5" r="2"/><circle cx="6" cy="18.5" r="2"/><circle cx="18" cy="18.5" r="2"/><path d="M12 7v4.5M6 16.5v-2a3 3 0 0 1 3-3h6a3 3 0 0 1 3 3v2"/>' },
    timeline: { label: 'Timeline', icon: '<rect x="4" y="5.5" width="16" height="14.5" rx="3"/><path d="M4 10.3h16M8.5 3.5v3.8M15.5 3.5v3.8"/>' },
  }, (id, again) => {
    if (again) { if (id === 'projects') path = []; if (id === 'roadmaps') roadmap = topic = null; if (id === 'timeline') day = today() }
    render()
  })
  screens.show('tasks')
  let resizing
  addEventListener('resize', () => { clearTimeout(resizing); resizing = setTimeout(() => { if (!root.classList.contains('is-hidden') && screens.current === 'roadmaps' && roadmap && !topic) render() }, 100) })
  document.addEventListener('visibilitychange', () => { if (!document.hidden && !root.classList.contains('is-hidden') && !app.querySelector('dialog')) load() })

  window.lunaApps.registerPage({
    id: "tasks",
    name: "Tasks",
    description: "To-dos, projects, roadmaps and due dates",
    collections: ["Work"],
    icon: '<svg viewBox="0 0 24 24" width="30" height="30" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="4" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M8.5 12.2l2.4 2.4 4.8-5" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    view: root,
    onOpen() { load() },
  })
})()
