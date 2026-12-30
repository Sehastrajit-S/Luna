#!/usr/bin/env node
/**
 * Build Luna's Windows features (interfaces/desktop/native) into interfaces/desktop/vendor/pc,
 * where electron-builder picks them up. .NET is included, so nobody has to install it to use Luna.
 *
 * Usage: node scripts/build-pc.mjs      Needs the .NET 10 SDK (https://dotnet.microsoft.com/download).
 */
import { spawnSync } from 'node:child_process'
import { existsSync, rmSync } from 'node:fs'
import { join, resolve } from 'node:path'

const desktop = join(resolve(import.meta.dirname, '..'), 'interfaces', 'desktop')
const out = join(desktop, 'vendor', 'pc')

rmSync(out, { recursive: true, force: true })
const result = spawnSync('dotnet', ['publish', join(desktop, 'native'), '-c', 'Release', '-r', 'win-x64', '--self-contained',
  '-p:EnableWindowsTargeting=true', '-p:DebugType=none', '--nologo', '-o', out], { stdio: 'inherit' })
if (result.error || result.status !== 0) {
  console.error(result.error?.code === 'ENOENT'
    ? 'The .NET 10 SDK is needed to build Luna for Windows: https://dotnet.microsoft.com/download'
    : 'Could not build Luna\'s Windows features.')
  process.exit(1)
}
for (const name of ['LunaDesk.exe', 'LunaDesk.dll']) {
  if (existsSync(join(out, name))) continue
  console.error(`${name} disappeared after building. Antivirus software may have removed it.`)
  process.exit(1)
}
