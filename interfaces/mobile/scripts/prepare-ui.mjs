#!/usr/bin/env node
/** Copies Luna's UI (interfaces/desktop/src/renderer, the one the desktop app and the server use) into www/ for the iPhone app. */
import { cpSync, existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

const here = resolve(import.meta.dirname, '..')
const desktop = resolve(here, '..', 'desktop')
const www = join(here, 'www')

rmSync(www, { recursive: true, force: true })
cpSync(join(desktop, 'src', 'renderer'), www, { recursive: true })
// The UI links its images as ../../resources/, which is /resources/ from the app's root.
mkdirSync(join(www, 'resources'))
for (const name of ['logo_icon.png', 'logo.png']) {
  const file = join(desktop, 'resources', name)
  if (existsSync(file)) cpSync(file, join(www, 'resources', name))
}
const { version } = JSON.parse(readFileSync(join(desktop, 'package.json'), 'utf8'))
writeFileSync(join(www, 'version.js'), `window.lunaAppVersion = '${version}'\n`)

// Capacitor deletes a folder called "plugins" from the app, so Luna's Plugins page ships under another name.
renameSync(join(www, 'plugins'), join(www, 'plugins-page'))
const page = join(www, 'index.html')
writeFileSync(page, readFileSync(page, 'utf8').replace(/(src|href)="plugins\//g, '$1="plugins-page/'))
