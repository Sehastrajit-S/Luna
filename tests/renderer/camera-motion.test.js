// Camera-moved detection for Visual intelligence (interfaces/desktop/src/renderer/camera-motion.js).
const test = require('node:test')
const assert = require('node:assert')
const { W, H, compare, maskFrom, CameraMotion } = require('../../interfaces/desktop/src/renderer/camera-motion.js')

// A textured "room" bigger than the view, so the camera can pan across it.
function room(seed = 1) {
  const RW = W * 2, RH = H * 2, img = new Float32Array(RW * RH)
  let s = seed
  const rand = () => (s = (s * 16807) % 2147483647) / 2147483647
  for (let k = 0; k < 60; k++) {          // blocks of different brightness, like furniture
    const x = Math.floor(rand() * RW), y = Math.floor(rand() * RH), w = 4 + Math.floor(rand() * 14), h = 3 + Math.floor(rand() * 10), v = rand() * 255
    for (let yy = y; yy < Math.min(RH, y + h); yy++) for (let xx = x; xx < Math.min(RW, x + w); xx++) img[yy * RW + xx] = v
  }
  return { img, RW, RH }
}

function view(r, ox, oy, gain = 1) {
  const out = new Float32Array(W * H)
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) out[y * W + x] = r.img[(y + oy) * r.RW + x + ox] * gain
  return out
}

const none = new Uint8Array(W * H)

test('the same view is still, even when the webcam brightens it', () => {
  const r = room()
  assert.equal(compare(view(r, 20, 10), none, view(r, 20, 10, 1.4), none).kind, 'still')
})

test('a pan is found with its direction and size', () => {
  const r = room()
  const res = compare(view(r, 20, 10), none, view(r, 26, 8), none)   // camera turned right/up: picture moves left/down
  assert.equal(res.kind, 'shift')
  assert.deepEqual([res.sx, res.sy], [-6, 2])
})

test('pointing somewhere new is "changed"', () => {
  assert.equal(compare(view(room(1), 20, 10), none, view(room(99), 20, 10), none).kind, 'changed')
})

test('a person in front is masked out, not a camera move', () => {
  const r = room()
  const cur = view(r, 20, 10)
  for (let y = 4; y < H; y++) for (let x = 20; x < 44; x++) cur[y * W + x] = 30   // someone sits in the middle
  const people = maskFrom([[20 / W, 4 / H, 44 / W, 1]])
  assert.equal(compare(view(r, 20, 10), none, cur, people).kind, 'still')
})

test('a move is reported once, after it settles', () => {
  const r = room()
  const cam = new CameraMotion({ settle: 2 })
  assert.equal(cam.look(view(r, 20, 10), [], 0), null)        // first look: reference
  assert.equal(cam.look(view(r, 23, 10), [], 1000), null)     // turning…
  assert.equal(cam.look(view(r, 27, 10), [], 2000), null)     // …still turning (different shift)
  const move = cam.look(view(r, 27, 10), [], 3000)            // stopped: same shift twice
  assert.equal(move.kind, 'shift')
  assert.equal(move.sx, -7)
  assert.equal(cam.look(view(r, 27, 10), [], 4000), null)     // new reference: still
})
