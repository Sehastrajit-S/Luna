/**
 * Wraps electron-updater. Every consumer goes through this module instead
 * of importing autoUpdater directly, so status events always reach every
 * open window the same way.
 */
'use strict'

const fs = require('fs')
const path = require('path')
const { app, shell } = require('electron')
const { autoUpdater } = require('electron-updater')
const logger = require('./logger')

let mainWindow = null
let checked = false
let last = { state: 'idle' }

const CHECK_EVERY_MS = 6 * 60 * 60 * 1000
// macOS only lets a signed app replace itself, so there Luna opens the download page.
const BY_HAND = process.platform === 'darwin'
const DOWNLOAD_PAGE = 'https://github.com/Sehastrajit-S/Luna/releases/latest'
const configPath = () => path.join(app.getPath('userData'), 'updates.json')

/** Automatic installing is off until someone turns it on; looking for updates always happens. */
function isAutomatic() {
  try { return JSON.parse(fs.readFileSync(configPath(), 'utf8')).automatic === true } catch { return false }
}

function setAutomatic(on) {
  fs.writeFileSync(configPath(), JSON.stringify({ automatic: Boolean(on) }), 'utf8')
  autoUpdater.autoDownload = Boolean(on) && !BY_HAND
  if (on && !BY_HAND && last.state === 'available') downloadUpdate()
  return info()
}

/** Updates come from GitHub releases, so only an installed copy can take one. */
function info() {
  return { version: app.getVersion(), supported: app.isPackaged, automatic: isAutomatic(), last }
}

function broadcast(channel, status) {
  last = status
  const IPC = require('../../shared/ipc-channels')
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send(IPC.updater.status, status)
  }
}

function init(win) {
  mainWindow = win
  autoUpdater.autoDownload = isAutomatic() && !BY_HAND
  autoUpdater.autoInstallOnAppQuit = true

  autoUpdater.on('update-available', info => broadcast('status', { state: 'available', version: info.version }))
  autoUpdater.on('update-not-available', () => broadcast('status', { state: 'none' }))
  autoUpdater.on('download-progress', p => broadcast('status', { state: 'downloading', percent: p.percent }))
  autoUpdater.on('update-downloaded', () => broadcast('status', { state: 'ready' }))
  autoUpdater.on('error', err => {
    logger.error(`Updater error: ${err.message}`)
    broadcast('status', { state: 'error', message: err.message })
  })

  if (!app.isPackaged) return
  setTimeout(checkForUpdates, 15000)
  setInterval(checkForUpdates, CHECK_EVERY_MS).unref?.()
}

async function checkForUpdates() {
  checked = true
  try {
    const result = await autoUpdater.checkForUpdates()
    return { ok: true, version: result?.updateInfo?.version ?? null }
  } catch (e) {
    return { ok: false, error: e.message }
  }
}

async function downloadUpdate() {
  try {
    if (BY_HAND) {
      await shell.openExternal(DOWNLOAD_PAGE)
      broadcast('status', last)
      return { ok: true }
    }
    await autoUpdater.downloadUpdate()
    return { ok: true }
  } catch (e) {
    return { ok: false, error: e.message }
  }
}

async function installDownloadedUpdate() {
  if (!checked || last.state !== 'ready') return { ok: false, error: 'No update has been downloaded yet.' }
  autoUpdater.quitAndInstall()
  return { ok: true }
}

module.exports = { init, info, setAutomatic, checkForUpdates, downloadUpdate, installDownloadedUpdate }
