#!/usr/bin/env node
// Draws Luna's logo (a moon made of dots, with one star) and exports it wherever Luna shows it.
// The desktop and iOS app icons are the originals of this drawing and are not touched.
import sharp from 'sharp'
import { readFileSync, writeFileSync, copyFileSync } from 'node:fs'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')
const at = path => resolve(root, path)

const MOON = `
........................
........................
........................
........................
.......###..............
......###...............
.....###................
....####.........o......
...#####................
...#####................
...#####................
..######................
..######................
..#######...............
...#######..............
...########........#....
...##########....##.....
....###############.....
.....#############......
......###########.......
.......#########........
...........#............
........................
........................`.trim().split('\n')

// All in a 1024 square.
const STEP = 36.55, FIRST = 91.5
const place = n => +(FIRST + n * STEP).toFixed(1)
const dot = (row, col, r) => `M${(place(col) - r).toFixed(1)} ${place(row)}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0-${2 * r} 0`
const dots = (mark, r = 14.8) => MOON.flatMap((line, row) => [...line].flatMap((c, col) => c === mark ? [dot(row, col, r)] : [])).join('')
// Dots not lit. `extra` carries the pattern on past the square.
const unlit = (extra = 0) => {
  let path = ''
  for (let row = -extra; row < 24 + extra; row++) for (let col = -extra; col < 24 + extra; col++) if (!MOON[row]?.[col] || MOON[row][col] === '.') path += dot(row, col, 14.8)
  return `<path fill="#202020" d="${path}"/>`
}
const lit = (moon = '#c4b5fd', star = '#f4f3ef') => `<path fill="${moon}" d="${dots('#')}"/><path fill="${star}" d="${dots('o', 22.5)}"/>`
const INK = '#0c0c0c'
const mark = (corner = 218) => `<rect width="1024" height="1024" rx="${corner}" fill="${INK}"/>${unlit()}${lit()}`
const svg = (body, w = 1024, h = w, box = `0 0 ${w} ${h}`) => `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="${box}">${body}</svg>`
// The logo inside a bigger drawing.
const put = (x, y, size, corner) => `<g transform="translate(${x} ${y}) scale(${+(size / 1024).toFixed(5)})">${mark(corner)}</g>`

const png = (source, path, size) => {
  const image = sharp(Buffer.from(source), { density: 144 })
  return (size ? image.resize(size, size) : image).png({ compressionLevel: 9 }).toFile(at(path))
}
const LOGO = svg(mark())
const SQUARE = svg(mark(0))

// ── Drawings ──
writeFileSync(at('interfaces/desktop/resources/logo_icon.svg'), LOGO + '\n')
// Shown at 20 to 28 px, where fine dots turn grey: bigger dots, closer in, and no unlit ones.
const SMALL = svg(`<rect width="1024" height="1024" rx="218" fill="${INK}"/><g transform="translate(-154 -236) scale(1.4)"><path fill="#cfc2ff" stroke="#cfc2ff" stroke-width="9" d="${dots('#', 17.5)}"/><path fill="#fff" d="${dots('o', 46)}"/></g>`)
for (const path of ['docs/site/public/images/logo.svg', 'interfaces/web/public/images/logo.svg']) writeFileSync(at(path), SMALL + '\n')
// VS Code fills this one with its own colour, so it is the lit dots alone.
writeFileSync(at('external_apps/vscode/media/luna-icon.svg'), svg(lit('currentColor', 'currentColor'), 24, 24, '130 200 690 690') + '\n')
writeFileSync(at('external_apps/office/assets/icon-32.svg'), LOGO + '\n')

// ── Site, VS Code, Office ──
copyFileSync(at('interfaces/desktop/resources/icon.ico'), at('docs/site/public/favicon.ico'))
const jobs = [
  png(LOGO, 'docs/site/public/images/icon-512.png', 512),
  png(SQUARE, 'docs/site/public/images/apple-touch-icon.png', 180),
  png(LOGO, 'external_apps/vscode/media/luna-icon.png', 128),
  ...[16, 32, 64, 80].map(size => png(LOGO, `external_apps/office/assets/icon-${size}.png`, size)),
]

// ── Name and logo together ──
const FONT = 'font-family="Inter, Segoe UI, Arial, sans-serif"'
const wordmark = svg(`<rect width="1254" height="1254" fill="${INK}"/>${put(262, 492, 270)}<text x="566" y="698" ${FONT} font-size="200" font-weight="700" letter-spacing="-6" fill="#fff">Luna</text>`, 1254)
jobs.push(png(wordmark, 'logo.png', 1254), png(wordmark, 'interfaces/desktop/resources/logo.png', 1254))
jobs.push(sharp(Buffer.from(svg(`
  <defs><radialGradient id="g" cx=".5" cy="1" r=".95"><stop stop-color="#3b1787"/><stop offset="1" stop-color="#02020a"/></radialGradient></defs>
  <rect width="1280" height="640" fill="url(#g)"/>${put(108, 160, 320)}
  <g ${FONT}>
    <text x="500" y="290" font-size="128" font-weight="800" letter-spacing="-5" fill="#fff">Luna</text>
    <text x="504" y="352" font-size="38" font-weight="600" letter-spacing="-.6" fill="#c4b5fd">The open-source AI engine you own</text>
    <text x="504" y="412" font-size="28" fill="#d6d1e4">Works with any model. Voice, memory and your own apps.</text>
    <text x="504" y="462" font-size="28" fill="#d6d1e4">github.com/Sehastrajit-S/Luna</text>
  </g>`, 1280, 640))).png({ compressionLevel: 9 }).toFile(at('docs/site/public/images/og.png')))

// The strip at the top of the README and of every release: the moon, the name, one line.
jobs.push(sharp(Buffer.from(svg(`
  <rect width="1280" height="320" rx="28" fill="${INK}"/>
  <g transform="translate(216 6) scale(.285)">${lit()}</g>
  <g ${FONT}>
    <text x="528" y="164" font-size="92" font-weight="700" letter-spacing="-3.5" fill="#fff">Luna</text>
    <text x="532" y="216" font-size="31" letter-spacing="-.3" fill="#b9b4c7">The open-source AI engine you own</text>
  </g>`, 2560, 640, '0 0 1280 320'))).png({ compressionLevel: 9 }).toFile(at('docs/site/public/images/banner.png')))

// ── Android ──
const RES = 'interfaces/mobile/android/app/src/main/res/'
const round = svg(`<clipPath id="c"><circle cx="512" cy="512" r="512"/></clipPath><g clip-path="url(#c)"><rect width="1024" height="1024" fill="${INK}"/><g transform="translate(128 128) scale(.75)">${unlit(4)}${lit()}</g></g>`)
// Android cuts its own shape out of the middle two thirds of this one.
const foreground = svg(`<g transform="translate(174 174) scale(.66)">${unlit(6)}${lit()}</g>`)
for (const [name, size] of [['mdpi', 48], ['hdpi', 72], ['xhdpi', 96], ['xxhdpi', 144], ['xxxhdpi', 192]]) {
  jobs.push(png(LOGO, `${RES}mipmap-${name}/ic_launcher.png`, size), png(round, `${RES}mipmap-${name}/ic_launcher_round.png`, size), png(foreground, `${RES}mipmap-${name}/ic_launcher_foreground.png`, size * 2.25))
}
const color = at(`${RES}values/ic_launcher_background.xml`)
writeFileSync(color, readFileSync(color, 'utf8').replace(/#[0-9A-Fa-f]{6}/, INK.toUpperCase()))
const splash = (w, h, path) => {
  const size = Math.round(Math.min(w, h) * 0.3)
  return sharp(Buffer.from(svg(`<rect width="${w}" height="${h}" fill="#e4e6e9"/>${put((w - size) / 2, (h - size) / 2, size)}`, w, h))).png({ compressionLevel: 9 }).toFile(at(`${RES}${path}/splash.png`))
}
jobs.push(splash(480, 320, 'drawable'))
for (const [name, long, short] of [['mdpi', 480, 320], ['hdpi', 800, 480], ['xhdpi', 1280, 720], ['xxhdpi', 1600, 960], ['xxxhdpi', 1920, 1280]]) jobs.push(splash(long, short, `drawable-land-${name}`), splash(short, long, `drawable-port-${name}`))
await Promise.all(jobs)
console.log(`Logo drawn: ${jobs.length} images.`)
