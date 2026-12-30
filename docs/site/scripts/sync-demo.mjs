// Copies Luna's real UI (interfaces/desktop/src/renderer) into public/demo-app/luna for the /demo page.
//
//   node docs/site/scripts/sync-demo.mjs
//
// Run it after changing the renderer, then commit the result: Vercel builds with docs/site as its root, so the
// demo can't read files outside it. Only public/demo-app/luna is replaced. The simulated server that the demo
// talks to is written by hand in public/demo-app/demo.
import { cpSync, copyFileSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync, existsSync } from 'node:fs'
import { dirname, join, relative, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

const site = join(dirname(fileURLToPath(import.meta.url)), '..')
const repo = join(site, '..', '..')
const from = join(repo, 'interfaces', 'desktop', 'src', 'renderer')
const out = join(site, 'public', 'demo-app', 'luna')
const data = join(site, 'public', 'demo-app', 'data')
const SCRIPTS = ['settings-schema.js', 'seed.js', 'speech.js', 'assistant.js', 'backend.js']

rmSync(out, { recursive: true, force: true })
const skip = path => {
  const p = relative(from, path).split(sep).join('/')
  return /(^|\/)README\.md$/.test(p) || p.startsWith('apps/_template') || p === 'away-clock.html'
}
cpSync(from, out, { recursive: true, filter: path => !skip(path) })
copyFileSync(join(repo, 'interfaces', 'desktop', 'resources', 'logo_icon.png'), join(out, 'logo_icon.png'))

// Words that would be untrue in the demo. Each must still be found, so a change in the UI is noticed here.
for (const [file, was, now] of [
  ['apps/news/app.js', 'Headlines from BBC, The Guardian and NPR ·', 'From Wikipedia and Hacker News ·'],
  ['apps/news/view.js', 'Headlines from BBC, The Guardian and NPR.', 'From Wikipedia and Hacker News.'],
  ['index.html', "Saved to Luna's .env and applied right away.", 'Saved in this browser and applied right away.'],
  ['index.html', '>J</span>', '>A</span>'],
  ['app.js', '>J</span>', '>A</span>'],
]) {
  const path = join(out, file), text = readFileSync(path, 'utf8')
  if (!text.includes(was)) throw new Error(`${file} no longer contains “${was}”`)
  writeFileSync(path, text.replaceAll(was, now))
}

const index = join(out, 'index.html')
let html = readFileSync(index, 'utf8')
const replace = (find, put) => {
  if (!html.includes(find)) throw new Error(`index.html no longer contains ${find}: update sync-demo.mjs`)
  html = html.replaceAll(find, put)
}
replace('../../resources/logo_icon.png', 'logo_icon.png')
// The simulated server must be in place before the UI's first request (theme.js).
replace('<script src="theme.js"></script>', `<meta name="robots" content="noindex" />
<script type="importmap">{"imports":{"/api/vision/assets/vision_bundle.mjs":"/demo-app/demo/vision.mjs"}}</script>
${SCRIPTS.map(name => `<script src="../demo/${name}"></script>`).join('\n')}
<script src="theme.js"></script>`)
writeFileSync(index, html)

// Data the server would send: the study roadmaps and the built-in skills.
mkdirSync(data, { recursive: true })
const json = path => JSON.parse(readFileSync(path, 'utf8'))
const lists = join(repo, 'server', 'apps', 'projects', 'lists')
writeFileSync(join(data, 'roadmaps.json'), JSON.stringify(['neetcode', 'aws'].map(n => json(join(lists, `${n}.json`)))))
const skillsDir = join(repo, 'server', 'skills')
const skills = readdirSync(skillsDir, { withFileTypes: true })
  .filter(d => d.isDirectory() && !d.name.startsWith('_') && !d.name.startsWith('.'))
  .flatMap(d => {
    const file = readdirSync(join(skillsDir, d.name)).find(f => f.endsWith('.json'))
    if (!file) return []
    const { id, name, description, trigger = '', category = '', search } = json(join(skillsDir, d.name, file))
    return [{ id, name, description, trigger, category, origin: 'builtin', pickable: Boolean(search) }]
  })
writeFileSync(join(data, 'skills.json'), JSON.stringify(skills))
if (!existsSync(join(site, 'public', 'demo-app', 'demo', 'backend.js'))) throw new Error('public/demo-app/demo is missing')
console.log(`Copied the UI to ${relative(repo, out)}; ${skills.length} skills`)
