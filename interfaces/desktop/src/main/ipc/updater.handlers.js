'use strict'

const { ipcMain } = require('electron')
const IPC = require('../../shared/ipc-channels')
const updaterService = require('../services/updater-service')

function registerUpdaterHandlers() {
  ipcMain.handle(IPC.updater.check, () => updaterService.checkForUpdates())
  ipcMain.handle(IPC.updater.info, () => updaterService.info())
  ipcMain.handle(IPC.updater.automatic, (_event, on) => updaterService.setAutomatic(on))
  ipcMain.handle(IPC.updater.download, () => updaterService.downloadUpdate())
  ipcMain.handle(IPC.updater.install, () => updaterService.installDownloadedUpdate())
}

module.exports = { registerUpdaterHandlers }
