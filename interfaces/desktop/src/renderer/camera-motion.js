/**
 * Did the camera itself move? (Visual intelligence)
 *
 * Compares a tiny grayscale copy of the frame (64×36) with a reference copy taken while the view was still.
 * People are masked out of both, so someone walking around isn't a camera move. Zero-mean normalized
 * correlation ignores the webcam's auto-exposure.
 *
 *   - "still":   the view matches the reference.
 *   - "shift":   the picture matches the reference moved by (dx, dy): the camera panned or tilted.
 *   - "changed": nothing lines up: the camera is pointed somewhere new.
 *   - null:      can't tell (mostly covered by a person, or in between) — wait for the next look.
 *
 * A move only counts once it has settled (the same answer on consecutive looks), so a camera being
 * turned is reported once, when it stops.
 */
;(function (root) {
  const W = 64, H = 36
  const MAX_DX = 16, MAX_DY = 9
  const STILL = 0.8          // correlation at no shift above this: nothing moved
  const MATCH = 0.75         // a shift explains the picture this well: it panned
  const LOST = 0.45          // nothing better than this: pointed somewhere new
  const MIN_PIXELS = 0.3     // need this share of the picture unmasked to judge at all

  function gray(rgba, w = W, h = H) {
    const g = new Float32Array(w * h)
    for (let i = 0; i < g.length; i++) g[i] = rgba[i * 4] * 0.299 + rgba[i * 4 + 1] * 0.587 + rgba[i * 4 + 2] * 0.114
    return g
  }

  // Boxes (0..1) → a mask of the thumbnail; 1 = a person is there.
  function maskFrom(boxes) {
    const m = new Uint8Array(W * H)
    for (const b of boxes) {
      const x1 = Math.max(0, Math.floor(b[0] * W)), x2 = Math.min(W, Math.ceil(b[2] * W))
      const y1 = Math.max(0, Math.floor(b[1] * H)), y2 = Math.min(H, Math.ceil(b[3] * H))
      for (let y = y1; y < y2; y++) m.fill(1, y * W + x1, y * W + x2)
    }
    return m
  }

  // Correlation of cur with ref moved by (sx, sy): cur(x, y) ≈ ref(x - sx, y - sy).
  function ncc(ref, refMask, cur, curMask, sx, sy) {
    let n = 0, sa = 0, sb = 0, saa = 0, sbb = 0, sab = 0
    for (let y = Math.max(0, sy); y < Math.min(H, H + sy); y++) {
      const ry = y - sy
      for (let x = Math.max(0, sx); x < Math.min(W, W + sx); x++) {
        const i = y * W + x, j = ry * W + x - sx
        if (curMask[i] || refMask[j]) continue
        const a = cur[i], b = ref[j]
        n++; sa += a; sb += b; saa += a * a; sbb += b * b; sab += a * b
      }
    }
    if (n < W * H * MIN_PIXELS) return null
    const va = saa - sa * sa / n, vb = sbb - sb * sb / n
    if (va < 1e-3 || vb < 1e-3) return null          // a flat picture (dark, covered lens): can't tell
    return (sab - sa * sb / n) / Math.sqrt(va * vb)
  }

  // One look: compare with the reference.
  function compare(ref, refMask, cur, curMask) {
    const still = ncc(ref, refMask, cur, curMask, 0, 0)
    if (still === null) return { kind: null }
    if (still >= STILL) return { kind: 'still', score: still }
    let best = { score: -2, sx: 0, sy: 0 }
    for (let sy = -MAX_DY; sy <= MAX_DY; sy++) {
      for (let sx = -MAX_DX; sx <= MAX_DX; sx++) {
        const s = ncc(ref, refMask, cur, curMask, sx, sy)
        if (s !== null && s > best.score) best = { score: s, sx, sy }
      }
    }
    if (best.score >= MATCH && Math.max(Math.abs(best.sx), Math.abs(best.sy)) >= 2) {
      return { kind: 'shift', score: best.score, sx: best.sx, sy: best.sy, dx: best.sx / W, dy: best.sy / H }
    }
    if (best.score < LOST) return { kind: 'changed', score: best.score }
    return { kind: null, score: best.score }        // in between: someone moving, a light switched — wait
  }

  // Tracks the reference and decides when a move has settled.
  class CameraMotion {
    constructor({ settle = 2, settleChanged = 3, refreshMs = 30000 } = {}) {
      Object.assign(this, { settle, settleChanged, refreshMs, ref: null, refMask: null, refAt: 0, pending: null })
    }

    reset() { this.ref = null; this.pending = null }

    // cur: gray thumbnail; people: boxes of people now. Returns a settled move, or null.
    look(cur, people = [], now = Date.now()) {
      const mask = maskFrom(people)
      if (!this.ref) { this.setRef(cur, mask, now); return null }
      const r = compare(this.ref, this.refMask, cur, mask)
      if (r.kind === 'still') {
        this.pending = null
        if (now - this.refAt > this.refreshMs) this.setRef(cur, mask, now)   // follow slow light changes
        return null
      }
      if (!r.kind) { this.pending = null; return null }
      const p = this.pending
      const same = p && p.kind === r.kind && (r.kind === 'changed' || (Math.abs(p.sx - r.sx) <= 1 && Math.abs(p.sy - r.sy) <= 1))
      this.pending = same ? { ...r, count: p.count + 1 } : { ...r, count: 1 }
      if (this.pending.count < (r.kind === 'shift' ? this.settle : this.settleChanged)) return null
      this.pending = null
      this.setRef(cur, mask, now)
      return r
    }

    setRef(cur, mask, now) { this.ref = cur; this.refMask = mask; this.refAt = now }
  }

  const api = { W, H, gray, maskFrom, ncc, compare, CameraMotion }
  if (typeof module === 'object' && module.exports) module.exports = api
  else root.LunaCameraMotion = api
})(typeof window !== 'undefined' ? window : globalThis)
