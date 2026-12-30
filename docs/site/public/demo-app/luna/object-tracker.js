/**
 * Single-object trackers for Visual intelligence: detect once, then track.
 *
 * The vision model finds objects every few seconds; between detections each
 * confirmed object is followed frame to frame by its own tracker, so boxes
 * stay on things as the camera or the things move, at ~15 fps, for almost no
 * cost. Each tracker keeps a small grayscale template of its object (at most
 * MAX_TEMPLATE samples a side) and finds the best normalized cross-correlation
 * match near the last position in a small grayscale copy of the frame:
 * coarse search every 2 px, then refined around the best spot. A weak match
 * (blocked, out of view, lighting change) marks the track lost until the next
 * detection re-syncs it.
 *
 * Small things (a thin bottle a few pixels wide in the tracking frame) are tracked together with some of
 * their surroundings (at least MIN_TEMPLATE_PX a side): a 4-pixel stripe matches every cable and table leg,
 * the stripe plus what's around it matches only one place. And since most things in a room stay put, the
 * search prefers the nearby spot: a far one must score clearly better (MOVE_PENALTY) before the box jumps.
 *
 * Works on any grayscale buffer (Float32Array, width × height), so it's tested
 * in Node without a browser (tests/renderer/object-tracker.test.js).
 */
'use strict'

;(function (root) {
  const MAX_TEMPLATE = 24     // template samples per side
  const SEARCH = 0.08         // search radius as a fraction of the frame width
  const LOST = 0.6            // NCC below this: the object isn't where we're looking (strict: better lost than wrong)
  const MIN_TEMPLATE_PX = 16  // track at least this much (pixels of the tracking frame) around small things
  const MOVE_PENALTY = 0.12   // score cost of moving the whole search radius: lookalikes nearby don't steal the box

  function grayFromRGBA(data, width, height) {
    const out = new Float32Array(width * height)
    for (let i = 0, p = 0; i < out.length; i++, p += 4) out[i] = 0.299 * data[p] + 0.587 * data[p + 1] + 0.114 * data[p + 2]
    return out
  }

  // Box in pixels of the tracking frame, clamped inside it.
  function toPixels(box, width, height) {
    const x1 = Math.max(0, Math.min(width - 2, Math.round(box[0] * width)))
    const y1 = Math.max(0, Math.min(height - 2, Math.round(box[1] * height)))
    const x2 = Math.max(x1 + 2, Math.min(width, Math.round(box[2] * width)))
    const y2 = Math.max(y1 + 2, Math.min(height, Math.round(box[3] * height)))
    return [x1, y1, x2, y2]
  }

  // Sampled, zero-mean, unit-variance template of the box.
  function template(gray, width, height, box) {
    const [x1, y1, x2, y2] = toPixels(box, width, height)
    const w = x2 - x1, h = y2 - y1
    const step = Math.max(1, Math.ceil(Math.max(w, h) / MAX_TEMPLATE))
    const cols = Math.max(2, Math.floor(w / step)), rows = Math.max(2, Math.floor(h / step))
    const values = new Float32Array(cols * rows)
    let sum = 0
    for (let j = 0; j < rows; j++) {
      for (let i = 0; i < cols; i++) {
        const v = gray[Math.min(height - 1, y1 + j * step) * width + Math.min(width - 1, x1 + i * step)]
        values[j * cols + i] = v
        sum += v
      }
    }
    const mean = sum / values.length
    let sq = 0
    for (let k = 0; k < values.length; k++) { values[k] -= mean; sq += values[k] * values[k] }
    const norm = Math.sqrt(sq) || 1
    for (let k = 0; k < values.length; k++) values[k] /= norm
    return { values, cols, rows, step, w, h, flat: sq / values.length < 4 }
  }

  // NCC of the template placed with its top-left at (x0, y0); -1 if it doesn't fit.
  function ncc(gray, width, height, tpl, x0, y0) {
    if (x0 < 0 || y0 < 0 || x0 + (tpl.cols - 1) * tpl.step >= width || y0 + (tpl.rows - 1) * tpl.step >= height) return -1
    const n = tpl.values.length
    let sum = 0, sumSq = 0, cross = 0
    for (let j = 0, k = 0; j < tpl.rows; j++) {
      const row = (y0 + j * tpl.step) * width + x0
      for (let i = 0; i < tpl.cols; i++, k++) {
        const v = gray[row + i * tpl.step]
        sum += v
        sumSq += v * v
        cross += v * tpl.values[k]
      }
    }
    const variance = sumSq - (sum * sum) / n
    return variance > 1e-6 ? cross / Math.sqrt(variance) : 0
  }

  // The area actually tracked: the box, grown to at least MIN_TEMPLATE_PX a side around its center.
  function contextBox(box, width, height) {
    const minW = MIN_TEMPLATE_PX / width, minH = MIN_TEMPLATE_PX / height
    const w = Math.max(box[2] - box[0], minW), h = Math.max(box[3] - box[1], minH)
    const cx = (box[0] + box[2]) / 2, cy = (box[1] + box[3]) / 2
    const x1 = Math.min(Math.max(0, cx - w / 2), 1 - w), y1 = Math.min(Math.max(0, cy - h / 2), 1 - h)
    return [x1, y1, x1 + w, y1 + h]
  }

  class ObjectTracker {
    constructor(gray, width, height, box) {
      this.reset(gray, width, height, box)
    }

    reset(gray, width, height, box) {
      const area = contextBox(box, width, height)
      this.tpl = template(gray, width, height, area)
      const [x1, y1] = toPixels(area, width, height)
      this.x = x1
      this.y = y1
      // where the object's own box sits relative to the tracked area's top-left (normalized)
      this.offset = [box[0] - x1 / width, box[1] - y1 / height]
      this.size = [box[2] - box[0], box[3] - box[1]]
      this.box = box.slice()
      this.score = 1
      this.lost = false
    }

    // Follow the object into a new frame. Returns { box, score, lost }.
    update(gray, width, height) {
      if (this.tpl.flat) return { box: this.box, score: this.score, lost: this.lost }   // featureless (a blank wall): nothing to lock onto
      const radius = Math.max(4, Math.round(SEARCH * width))
      const step = this.tpl.cols * this.tpl.step < 24 ? 1 : 2      // small templates: every pixel counts
      // Ranked by match minus a cost for moving: things mostly stay put, so a lookalike a few pixels away
      // has to be clearly better than the spot we're on before the box jumps to it.
      const rank = (s, dx, dy) => s - MOVE_PENALTY * Math.hypot(dx, dy) / radius
      let best = -2, bestRank = -3, bx = this.x, by = this.y
      const look = (dx, dy) => {
        const s = ncc(gray, width, height, this.tpl, this.x + dx, this.y + dy)
        const r = rank(s, dx, dy)
        if (r > bestRank) { bestRank = r; best = s; bx = this.x + dx; by = this.y + dy }
      }
      for (let dy = -radius; dy <= radius; dy += step) {
        for (let dx = -radius; dx <= radius; dx += step) look(dx, dy)
      }
      if (step > 1) {
        const cx = bx - this.x, cy = by - this.y   // refine around the coarse best, which must stay fixed while we look
        for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) look(cx + dx, cy + dy)
      }
      this.score = best
      this.lost = best < LOST
      if (!this.lost) {
        this.x = bx
        this.y = by
        const x1 = bx / width + this.offset[0], y1 = by / height + this.offset[1]
        this.box = [x1, y1, x1 + this.size[0], y1 + this.size[1]]
      }
      return { box: this.box, score: best, lost: this.lost }
    }
  }

  function iou(a, b) {
    const ix = Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0]))
    const iy = Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]))
    const inter = ix * iy
    const union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return union > 0 ? inter / union : 0
  }

  const api = { ObjectTracker, grayFromRGBA, iou, LOST }
  if (typeof module !== 'undefined' && module.exports) module.exports = api
  else root.LunaObjectTracker = api
})(typeof window !== 'undefined' ? window : globalThis)
