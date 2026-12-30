/**
 * Luna's Windows features (interfaces/desktop/native): the quick-question box, away
 * screen, work setup and tray menu. They run in a helper process that Luna starts,
 * points at the chosen server, and closes. On macOS and Linux this does nothing.
 *
 * JSON lines both ways: we send `config` then `show`; it sends `ready`, `open`, `quit`.
 */
'use strict'

const fs = require('fs')
const path = require('path')
const { spawn } = require('child_process')
const { app } = require('electron')
const logger = require('./logger')

const SHORTCUTS = ['Ctrl+Alt+Space', 'Ctrl+Shift+Space', 'Ctrl+Alt+L', 'Off']
const DEFAULTS = Object.freeze({ enabled: true, shortcut: SHORTCUTS[0] })
const MAX_RESTARTS = 3

let child = null
let hooks = null
let restarts = 0
let stopping = false

const configPath = () => path.join(app.getPath('userData'), 'pc.json')
const helperPath = () => app.isPackaged
  ? path.join(process.resourcesPath, 'pc', 'LunaDesk.exe')
  : path.join(__dirname, '..', '..', '..', 'vendor', 'pc', 'LunaDesk.exe')

const supported = () => process.platform === 'win32'

function load() {
  try {
    const saved = JSON.parse(fs.readFileSync(configPath(), 'utf8'))
    return {
      enabled: saved.enabled !== false,
      shortcut: SHORTCUTS.includes(saved.shortcut) ? saved.shortcut : DEFAULTS.shortcut,
    }
  } catch {
    return { ...DEFAULTS }
  }
}

function status() {
  // Antivirus can remove the helper, so say so rather than failing silently.
  return { supported: supported(), missing: supported() && !fs.existsSync(helperPath()), running: Boolean(child), shortcuts: SHORTCUTS, ...load() }
}

function send(message) {
  if (child?.stdin.writable) child.stdin.write(`${JSON.stringify(message)}\n`)
}

function receive(line) {
  let type
  try { type = JSON.parse(line).type } catch { return }
  if (type === 'ready') { restarts = 0; hooks.onRunning(true) }
  else if (type === 'open') hooks.onOpen()
  else if (type === 'quit') app.quit()
}

function launch() {
  const file = helperPath()
  if (!supported() || child || !load().enabled) return
  if (!fs.existsSync(file)) { logger.warn(`Windows features not found at ${file}`); return }

  const proc = spawn(file, ['--with-luna'], { stdio: ['pipe', 'pipe', 'ignore'], cwd: path.dirname(file) })
  child = proc
  let buffer = ''
  proc.stdout.setEncoding('utf8')
  proc.stdout.on('data', text => {
    const lines = (buffer + text).split(/\r?\n/)
    buffer = lines.pop()
    lines.forEach(receive)
  })
  proc.stdin.on('error', () => {}) // it closed first; 'exit' handles it
  let ended = false
  const end = reason => {
    if (ended) return
    ended = true
    if (child === proc) child = null
    if (stopping) return
    hooks.onRunning(false)
    logger.warn(`Windows features stopped (${reason})`)
    if (load().enabled && restarts++ < MAX_RESTARTS) setTimeout(() => { if (!stopping) launch() }, 2000 * restarts)
  }
  proc.on('error', error => end(error.message))
  proc.on('exit', code => end(`exit ${code}`))
  send({ type: 'config', ...hooks.getConnection(), shortcut: load().shortcut, launcher: app.isPackaged ? process.execPath : '' })
}

function start(options) {
  hooks = options
  launch()
}

/** Closing its input is the signal to leave; it also happens by itself if Luna crashes. */
function stop() {
  stopping = true
  child?.stdin.end()
}

async function configure(input = {}) {
  const next = {
    enabled: Boolean(input.enabled),
    shortcut: SHORTCUTS.includes(input.shortcut) ? input.shortcut : load().shortcut,
  }
  fs.mkdirSync(path.dirname(configPath()), { recursive: true })
  fs.writeFileSync(configPath(), JSON.stringify(next, null, 2), 'utf8')
  const old = child
  if (old) {
    child = null
    old.removeAllListeners('exit')
    const gone = new Promise(resolve => { old.once('exit', resolve); setTimeout(resolve, 5000) })
    old.stdin.end()
    await gone
    hooks.onRunning(false)
  }
  restarts = 0
  launch()
  return status()
}

function show(name) {
  if (!child || !['work', 'settings'].includes(name)) return false
  send({ type: 'show', window: name })
  return true
}

module.exports = { start, stop, status, configure, show }
