// Verify packaged first-launch setup without downloading into the user's profile.
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const vm = require('node:vm')
const { EventEmitter } = require('node:events')

function runtime(t, { missingUv = false, browserFails = false } = {}) {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'luna-runtime-test-'))
  t.after(() => fs.rmSync(base, { recursive: true, force: true }))
  const requirements = path.join(base, 'requirements.txt')
  fs.writeFileSync(requirements, 'playwright\n')
  const venv = path.join(base, process.platform === 'win32' ? 'python-3.11' : 'python')
  const python = path.join(venv, process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
  const stamp = path.join(venv, '.luna-stamp.json')
  const uv = path.join(base, 'uv', `${process.platform}-${process.arch}`, process.platform === 'win32' ? 'uv.exe' : 'uv')
  if (!missingUv) {
    fs.mkdirSync(path.dirname(uv), { recursive: true })
    fs.writeFileSync(uv, '')
  }
  const calls = []
  const module = { exports: {} }
  const context = {
    module, process: { platform: process.platform, arch: process.arch, resourcesPath: base, env: {} },
    require(name) {
      if (name === 'electron') return { app: { isPackaged: true, getPath: () => base, getVersion: () => 'test' } }
      if (name === '../services/logger') return { info() {}, warn() {} }
      if (name === 'child_process') return { spawn(bin, args, options) {
        calls.push({ bin, args, options })
        const proc = new EventEmitter()
        proc.stdout = new EventEmitter()
        proc.stderr = new EventEmitter()
        queueMicrotask(() => {
          if (args[0] === 'venv') {
            fs.mkdirSync(path.dirname(python), { recursive: true })
            fs.writeFileSync(python, '')
          }
          const failed = browserFails && args.includes('playwright')
          if (failed) proc.stderr.emit('data', Buffer.from('Download interrupted'))
          proc.emit('exit', failed ? 1 : 0)
        })
        return proc
      } }
      return require(name)
    },
  }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../interfaces/desktop/src/main/server/python-runtime.js'), 'utf8'), context)
  return { ensure: () => module.exports.ensurePython({ root: base, requirements }), calls, python, stamp }
}

test('fresh packaged setup installs Python, libraries and browser with hidden processes', async t => {
  const r = runtime(t)
  assert.equal(await r.ensure(), r.python)
  assert.equal(r.calls.length, 3)
  assert.equal(r.calls[0].args[0], 'venv')
  assert.equal(r.calls[0].args[2], process.platform === 'win32' ? '3.11.18' : '3.12')
  assert.equal(r.calls[1].args[0], 'pip')
  assert.equal(r.calls[2].bin, r.python)
  assert.equal(r.calls[2].args.join(' '), '-m playwright install chromium')
  assert.equal(r.calls[2].options.env.PLAYWRIGHT_BROWSERS_PATH, path.join(path.dirname(path.dirname(r.python)), '..', 'browsers'))
  assert.ok(r.calls.every(call => call.options.windowsHide === true))
  assert.equal(JSON.parse(fs.readFileSync(r.stamp)).browser, true)
  await r.ensure()
  assert.equal(r.calls.length, 3, 'second launch should not reinstall')
})

test('failed browser setup remains retryable and is not stamped complete', async t => {
  const r = runtime(t, { browserFails: true })
  await assert.rejects(r.ensure(), /Download interrupted/)
  assert.equal(fs.existsSync(r.stamp), false)
})

test('broken installer gives a repair message instead of requiring system Python', async t => {
  const r = runtime(t, { missingUv: true })
  await assert.rejects(r.ensure(), /Download the latest Luna installer/)
  assert.equal(r.calls.length, 0)
})
