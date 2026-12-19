// Single-object tracking (interfaces/desktop/src/renderer/object-tracker.js). Run: node --test tests/renderer
'use strict'
const test = require('node:test')
const assert = require('node:assert')
const { ObjectTracker, iou } = require('../../interfaces/desktop/src/renderer/object-tracker.js')

const W = 192, H = 108

// A textured background (so there's something to match against) with a textured square "object".
function frame(objX, objY, size = 20, { hide = false, noise = 0, seed = 1 } = {}) {
  const g = new Float32Array(W * H)
  let r = seed
  const rand = () => { r = (r * 16807) % 2147483647; return r / 2147483647 }
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) g[y * W + x] = 60 + 20 * Math.sin(x / 7) * Math.cos(y / 9) + noise * (rand() - 0.5)
  if (!hide) {
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
      const px = objX + x, py = objY + y
      if (px < W && py < H) g[py * W + px] = ((x >> 2) + (y >> 2)) % 2 ? 230 : 20   // checkerboard
    }
  }
  return g
}

const norm = (x, y, s = 20) => [x / W, y / H, (x + s) / W, (y + s) / H]

test('follows an object that moves between frames', () => {
  const t = new ObjectTracker(frame(50, 40), W, H, norm(50, 40))
  let x = 50, y = 40
  for (let i = 0; i < 10; i++) {
    x += 3; y += 1
    const r = t.update(frame(x, y), W, H)
    assert.ok(!r.lost, `lost at step ${i}`)
    assert.ok(iou(r.box, norm(x, y)) > 0.8, `drifted at step ${i}: ${r.box}`)
  }
})

test('stays put when nothing moves', () => {
  const t = new ObjectTracker(frame(100, 60), W, H, norm(100, 60))
  const r = t.update(frame(100, 60), W, H)
  assert.ok(r.score > 0.99)
  assert.ok(iou(r.box, norm(100, 60)) > 0.95)
})

test('copes with camera noise', () => {
  const t = new ObjectTracker(frame(70, 30, 20, { noise: 10 }), W, H, norm(70, 30))
  const r = t.update(frame(74, 32, 20, { noise: 10, seed: 7 }), W, H)
  assert.ok(!r.lost)
  assert.ok(iou(r.box, norm(74, 32)) > 0.75)
})

test('a blocked object is reported lost and keeps its last place', () => {
  const t = new ObjectTracker(frame(80, 50), W, H, norm(80, 50))
  t.update(frame(82, 50), W, H)
  const r = t.update(frame(0, 0, 0, { hide: true }), W, H)
  assert.ok(r.lost, `score ${r.score}`)
  assert.ok(iou(r.box, norm(82, 50)) > 0.9)
})

test('a jump beyond the search radius is lost, not snapped to something else', () => {
  const t = new ObjectTracker(frame(20, 20), W, H, norm(20, 20))
  const r = t.update(frame(150, 80), W, H)
  assert.ok(r.lost)
})

test('reset re-syncs to a fresh detection', () => {
  const t = new ObjectTracker(frame(20, 20), W, H, norm(20, 20))
  t.reset(frame(150, 80), W, H, norm(150, 80))
  const r = t.update(frame(152, 81), W, H)
  assert.ok(!r.lost)
  assert.ok(iou(r.box, norm(152, 81)) > 0.8)
})

test('boxes at the frame edge are clamped and still tracked', () => {
  const t = new ObjectTracker(frame(W - 20, H - 20), W, H, [1 - 20 / W, 1 - 20 / H, 1.05, 1.05])
  const r = t.update(frame(W - 22, H - 21), W, H)
  assert.ok(!r.lost)
})

test('iou', () => {
  assert.strictEqual(iou([0, 0, 1, 1], [0, 0, 1, 1]), 1)
  assert.strictEqual(iou([0, 0, 0.5, 0.5], [0.5, 0.5, 1, 1]), 0)
})

// A room with a thin dark bottle (4 px wide) and lookalikes: another dark stripe and a cable nearby.
function bottleRoom({ bottleX = 100, noise = 6, seed = 1 } = {}) {
  const g = new Float32Array(W * H)
  let r = seed
  const rand = () => { r = (r * 16807) % 2147483647; return r / 2147483647 }
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    g[y * W + x] = 150 + 25 * Math.sin(x / 11) * Math.cos(y / 13) + noise * (rand() - 0.5)
  }
  const stripe = (x0, y0, w, h, v) => { for (let y = y0; y < y0 + h; y++) for (let x = x0; x < x0 + w; x++) g[y * W + x] = v }
  stripe(bottleX, 60, 4, 20, 25)          // the bottle
  stripe(bottleX + 2, 57, 1, 3, 40)       // its cap
  stripe(bottleX + 11, 58, 4, 22, 28)     // a lookalike: another dark bottle 11 px to the right
  stripe(bottleX - 9, 50, 2, 40, 35)      // a cable on the left
  return g
}

test('a thin object stays on itself, not on lookalikes next to it', () => {
  const box = [100 / W, 57 / H, 104 / W, 80 / H]
  const t = new ObjectTracker(bottleRoom(), W, H, box)
  for (let i = 0; i < 30; i++) {
    const r = t.update(bottleRoom({ seed: i + 2 }), W, H)   // same scene, camera noise only
    assert.ok(!r.lost, `lost at frame ${i}`)
    assert.ok(Math.abs(r.box[0] - box[0]) * W <= 1, `jumped at frame ${i}: x=${(r.box[0] * W).toFixed(1)}`)
  }
})

test('a thin object that moves is still followed', () => {
  const t = new ObjectTracker(bottleRoom({ bottleX: 100 }), W, H, [100 / W, 57 / H, 104 / W, 80 / H])
  for (const x of [102, 104, 106, 108]) {
    const r = t.update(bottleRoom({ bottleX: x }), W, H)
    assert.ok(!r.lost)
    assert.ok(Math.abs(r.box[0] * W - x) <= 1, `expected x≈${x}, got ${(r.box[0] * W).toFixed(1)}`)
  }
})
