'use strict'

const { ipcMain } = require('electron')
const IPC = require('../../shared/ipc-channels')
const pcService = require('../services/pc-service')

function registerPcHandlers() {
  ipcMain.handle(IPC.pc.get, () => pcService.status())
  ipcMain.handle(IPC.pc.save, (_event, input) => pcService.configure(input))
  ipcMain.handle(IPC.pc.show, (_event, name) => pcService.show(name))
}

module.exports = { registerPcHandlers }
