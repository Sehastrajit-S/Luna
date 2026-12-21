/**
 * Visual intelligence (Apps → Visual intelligence): a live camera with a HUD.
 *
 * - While Luna listens, a frame goes to /api/vision/detect every couple of
 *   seconds and the objects it finds are boxed and labelled over the video.
 * - Talk to it hands-free (the same engine as voice mode, voice-input.js):
 *   each question is sent with the current frame, so "what is this?",
 *   "read that label" or "is this plant healthy?" are about what the camera
 *   sees. Luna answers in its voice, and the turn lands in the chat history.
 *
 * Labels pause while Luna thinks or speaks so the vision model doesn't
 * compete with the chat model for the GPU.
 *
 * Presence: when a person is in view the user counts as here; arrivals and
 * departures go to /api/vision/presence. That log answers "how long was I
 * here?", and Luna speaks up on its own when it matters: "welcome back" after
 * a long absence, or a check-in when the user said they were heading out but
 * is still in front of the camera a few minutes later.
 */
'use strict'

;(function () {
  const API = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
  const CAMERA_ID = Math.random().toString(36).slice(2, 12)     // several devices can have the camera open: one leads
  const IDLE_CAMERA_MS = 10000
  let claimLead = true
  const DETECT_EVERY_MS = 4000      // the vision model finds things; trackers follow them in between
  const TRACK_EVERY_MS = 66          // per-object trackers, ~15 fps
  const TRACK_WIDTH = 192            // trackers work on a small grayscale copy of the frame
  const RETRY_MS = 6000
  const FRAME_MAX_SIDE = 1280      // detection frames; the server resizes to the model's size anyway
  const PHOTO_MAX_SIDE = 1600      // frames sent with a question
  const REMEMBER = 'luna.vision.open'
  const PHASES = { listening: 'Listening', thinking: 'Analyzing', speaking: 'Speaking' }
  // People and body parts: faces and pose cover them, so they aren't boxed as objects
  const PERSON_RE = /\b(person|people|man|woman|boy|girl|child|kid|guy|lady|human|face|user|hands?|arms?|fingers?|head|legs?)\b/i
  const LEAVING_RE = /\b(i'?m|i am|i'll be|gonna be|about to)\b.{0,20}\b(going out|heading out|leaving|off now|out for|stepping out|head out|go out)\b|\b(gotta go|see you later|be right back|be back soon)\b/i
  const ARRIVE_STREAK = 2          // detections in a row with a person before counting as arrived
  const LEAVE_STREAK = 4           // …without a person before counting as gone

  const $ = id => document.getElementById(id)
  const root = $('vision-intel')
  if (!root) return
  const video = $('vi-video')
  const boxesEl = $('vi-boxes')
  const statusEl = $('vi-status')
  const heardEl = $('vi-heard')
  const replyEl = $('vi-reply')
  const trackEl = $('vi-track')
  const clockEl = $('vi-clock')
  const labelsBtn = $('vi-labels')
  const MUTED = 'luna.vision.muted'
  // Wake word: with it on (the default), only what starts or ends with "Luna" is a question for Luna; everything
  // else (talking to someone, a call, the TV) is left alone. Remembered in this browser.
  const WAKE = 'luna.vision.wake'
  const wakeBtn = $('vi-wake')
  const WAKE_LEAD = /^\W*(?:(?:hey|hi|ok|okay|yo)\W+)?(?:luna|lunar|loona|lona|luna's)\b[\s,.:;!?-]*/i
  const WAKE_TAIL = /[\s,]+(?:luna|lunar)\W*$/i
  // Opened from the voice page, or on a phone or tablet, it listens the way the voice page does: the same switch.
  // The desktop app's camera, which watches a room all day, keeps its own.
  const VOICE_WAKE = 'luna.voice.wake'
  let followVoice = false
  const wakeOn = () => (followVoice ? localStorage.getItem(VOICE_WAKE) === '1' : localStorage.getItem(WAKE) !== '0')
  let ignored = { text: '', until: 0 }   // heard, but not said to Luna: shown for a moment
  // Stepping away inside the home ("gonna take a bath"): overheard without "Luna", the server decides if it's a
  // trip (server/services/away/plans.py). While Luna's offer to move the music is open, a plain "yes" / "no" is
  // for Luna too.
  const AWAY_HINT = /\b(?:bath|bathe|bathing|shower|showering|bathroom|toilet|restroom|washroom|loo|teeth)\b/i
  const OFFER_ANSWER = /^\W*(?:yes|yeah|yep|yup|sure|ok(?:ay)?|please|do it|go ahead|no|nope|nah|leave it)\b/i
  const MUSIC_OFFER = /bathroom speaker\?/i
  const SILENT_RE = /\[SILENT:?\]/i       // the model's "that wasn't for me": nothing shown or said (speakable() drops it)
  let offerUntil = 0
  const answersOffer = text => Date.now() < offerUntil && OFFER_ANSWER.test(text)
  let lastReply = ''                     // what she said before this: was it a question?
  let tapUntil = 0                       // the orb was tapped: the next thing said is for Luna
  const liveOn = () => Boolean(window.lunaWidgets?.livePlaying(root))     // a newsreader is talking: only "Luna …" counts
  const forLuna = text => (!wakeOn() && !onCall && !liveOn()) || Date.now() < tapUntil || WAKE_LEAD.test(text) || WAKE_TAIL.test(text) || answersOffer(text)
  const stripWake = text => text.replace(WAKE_LEAD, '').replace(WAKE_TAIL, '').trim() || text
  // On a call (scripts/pc_activity_reporter.py on the PC sees a call window or another app holding the mic):
  // Luna only listens for its name — everything else said on the call is ignored and nothing of it is kept — it
  // never speaks up on its own, and sound recording for the dataset stops until the call ends.
  const CALL_CHECK_MS = 3000
  let onCall = false, callTimer = 0
  const flipBtn = $('vi-flip')
  const orbEl = $('vi-orb')

  let open = false
  let camera = null
  let facing = 'environment'
  let mirrored = false
  let phase = ''
  let reply = ''
  let labelsOn = true
  let detectTimer = null
  let detectBusy = false
  let detectToken = 0
  let clockTimer = null
  let objects = []                   // confirmed tracks from the server (stable ids, voted labels)
  const trackers = new Map()         // track id → LunaObjectTracker.ObjectTracker
  let trackRaf = 0, lastTrackAt = 0
  const trackCanvas = document.createElement('canvas')
  let present = false
  let seenStreak = 0
  let missStreak = 0
  let lastLeft = null             // ISO time of the last departure, from the server log
  let leavingSaidAt = 0           // when the user said they were heading out
  let speaking = null             // Audio for something Luna said on its own
  let faces = []                  // [{box, person_id, label, name}] from /api/vision/faces
  let faceTimer = null
  let faceBusy = false
  let namingId = null
  let people = []                   // last People listing (for the "This is me" box)
  const FACES_EVERY_MS = 700      // CPU on the server, so it runs while Luna thinks or speaks too
  const facesEl = $('vi-faces')
  const nameBox = $('vi-namebox')
  const nameInput = $('vi-namebox-input')
  const peopleEl = $('vi-people')
  const peopleList = $('vi-people-list')

  // Body keypoints (MediaPipe Pose, self-hosted under /api/vision/assets, runs in this browser)
  const POSE_ASSETS = `${API}/api/vision/assets`
  const POSE_EVERY_MS = 66                    // ~15 fps is plenty for a skeleton and keeps the fan quiet
  const POSE_HIDDEN_EVERY_MS = 2000           // page hidden (away clock in front): a slow check is enough
  const FACES_HIDDEN_EVERY_MS = 10000
  let poseHiddenTimer = 0, lastHiddenFacesAt = 0
  const BODY_EVERY_MS = 500                   // keypoints to the server for posture / time / sleep
  const BONES = [[11, 12], [11, 13], [13, 15], [12, 14], [14, 16], [11, 23], [12, 24], [23, 24],
    [23, 25], [25, 27], [24, 26], [26, 28], [15, 19], [16, 20], [0, 11], [0, 12]]
  const poseCanvas = $('vi-pose')
  const activityEl = $('vi-activity')
  let poseLandmarker = null
  let poseLoading = null
  let poseOn = true
  let poseRaf = 0
  let lastPoseAt = 0
  let bodies = []                             // [[{x, y, visibility} × 33], …]
  let lastBodyPost = 0
  const poseTimes = []                        // recent pose frame times, for the Stats page's fps
  let bodyBusy = false
  let bodyState = null                        // latest from /api/vision/body
  let activityTimer = null

  // ── Camera ──
  function cameraPossible() {
    return Boolean(navigator.mediaDevices?.getUserMedia) && (window.isSecureContext || location.hostname === 'localhost')
  }

  const openCamera = which => navigator.mediaDevices.getUserMedia({
    audio: false, video: { ...which, width: { ideal: 1920 }, height: { ideal: 1080 } },
  })
  const cameraId = stream => stream.getVideoTracks()[0]?.getSettings?.().deviceId || ''

  // The other camera. Asking for "user" or "environment" as a wish isn't enough (an iPad may hand back the same
  // one), so it's demanded first, then each of the other cameras is tried by its id.
  async function otherCamera(want, currentId) {
    const devices = await navigator.mediaDevices.enumerateDevices().catch(() => [])
    const others = devices.filter(d => d.kind === 'videoinput' && d.deviceId && d.deviceId !== currentId)
    let failed = null
    for (const which of [{ facingMode: { exact: want } }, ...others.map(d => ({ deviceId: { exact: d.deviceId } }))]) {
      try {
        const stream = await openCamera(which)
        if (!currentId || cameraId(stream) !== currentId) return stream
        stream.getTracks().forEach(track => track.stop())
      } catch (error) { failed = error }
    }
    throw failed || new Error('no other camera found')
  }

  async function startCamera(find = () => openCamera({ facingMode: { ideal: facing } })) {
    stopCamera()
    const stream = await find()
    if (!open) return stream.getTracks().forEach(track => track.stop())
    camera = stream
    video.srcObject = camera
    // Selfie cameras are shown mirrored, like a mirror; the boxes follow.
    const settings = camera.getVideoTracks()[0]?.getSettings?.() || {}
    mirrored = settings.facingMode === 'user'
    if (settings.facingMode) facing = settings.facingMode
    root.classList.toggle('is-mirrored', mirrored)
    video.play().catch(() => {})
    const devices = await navigator.mediaDevices.enumerateDevices().catch(() => [])
    flipBtn.hidden = devices.filter(d => d.kind === 'videoinput').length < 2
  }

  function stopCamera() {
    camera?.getTracks().forEach(track => track.stop())
    camera = null
    video.srcObject = null
  }

  // Back from another app: the camera may have been taken away, and the video stands still.
  async function cameraAgain() {
    if (document.hidden || !open || !camera) return
    const was = camera
    await new Promise(resolve => setTimeout(resolve, 1200))          // the microphone first (voice-input.js)
    if (document.hidden || !open || camera !== was) return
    const track = was.getVideoTracks()[0]
    if (track?.readyState === 'live' && !track.muted) { video.play().catch(() => {}); return }
    await startCamera().catch(error => console.warn('Camera could not be opened again', error))
  }
  document.addEventListener('visibilitychange', cameraAgain)
  // The snapshot sound copies the voice microphone on an iPad: a new microphone needs a new copy.
  document.addEventListener('luna:mic-reopened', () => { if (soundRec && ONE_MIC) { stopSound(); startSound() } })

  function grabFrame(maxSide, quality) {
    if (!video.videoWidth) return Promise.resolve(null)
    const scale = Math.min(1, maxSide / Math.max(video.videoWidth, video.videoHeight))
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(video.videoWidth * scale)
    canvas.height = Math.round(video.videoHeight * scale)
    canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height)
    return new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', quality))
  }

  // ── Live labels ──
  function scheduleDetect(delay = DETECT_EVERY_MS) {
    clearTimeout(detectTimer)
    if (open) detectTimer = setTimeout(detectOnce, delay)
  }

  // ── Room memory checks: is each remembered thing really still at its spot? ──
  // One crop per call, run between detections (never at the same time), only while listening.
  const VERIFY_EVERY_ROUNDS = 1
  let detectRounds = 0, verifyLater = false, verifying = null, lastVerified = null

  // Where people are (0..1 boxes): each body down to the bottom of the frame, each arm and hand (an arm reaching
  // across a shelf covers things far from the body), and faces. What's there is covered, not missing.
  function peopleBoxes() {
    const covers = []
    const box = (pts, pad, toBottom = false) => {
      pts = pts.filter(p => p && (p.visibility ?? 0) >= 0.3)
      if (!pts.length) return
      const xs = pts.map(p => p.x), ys = pts.map(p => p.y)
      covers.push([Math.min(...xs) - pad, Math.min(...ys) - pad * 1.5, Math.max(...xs) + pad, toBottom ? 1 : Math.max(...ys) + pad])
    }
    for (const b of bodies) {
      box(b, 0.08, true)
      box([11, 13, 15, 17, 19, 21].map(i => b[i]), 0.07)
      box([12, 14, 16, 18, 20, 22].map(i => b[i]), 0.07)
    }
    for (const f of faces) if (f.box) covers.push([f.box[0] - 0.05, f.box[1] - 0.05, f.box[2] + 0.05, 1])
    return covers
  }

  // ── The camera itself moved? Look once a second; when a move settles, re-align everything with the new view ──
  const CAMERA_LOOK_MS = 1000
  const cameraMotion = window.LunaCameraMotion ? new LunaCameraMotion.CameraMotion() : null
  const camThumbCanvas = document.createElement('canvas')
  let cameraTimer = 0, cameraMovedAt = 0, cameraDark = null

  // Movement inside the bed's box, about once a second: the share of its pixels that changed since the last look.
  // Under a blanket there's no body to track, so this is how Luna tells asleep (still) from awake (turning over).
  // The bed's box is remembered when the detector stops seeing the bed (someone lying in it hides its shape).
  const BED_RE = /\b(?:bed|mattress|bunk)\b/i
  const BED_W = 160, BED_H = 90, BED_DIFF = 18
  const bedCanvas = document.createElement('canvas')
  let bedPrev = null, bedBox = null, bedMotion = null

  function lookAtBed() {
    const bed = shownObjects().find(o => BED_RE.test(o.label) && !o.occluded)
    if (bed) bedBox = bed.box
    if (!bedBox || !video.videoWidth) { bedMotion = null; return }
    bedCanvas.width = BED_W; bedCanvas.height = BED_H
    const ctx = bedCanvas.getContext('2d', { willReadFrequently: true })
    ctx.drawImage(video, 0, 0, BED_W, BED_H)
    const cur = LunaCameraMotion.gray(ctx.getImageData(0, 0, BED_W, BED_H).data, BED_W, BED_H)
    const prev = bedPrev
    bedPrev = cur
    if (!prev || Date.now() - cameraMovedAt < 3000) { bedMotion = null; return }   // the camera moved: not the sleeper
    const x1 = Math.max(0, Math.floor(bedBox[0] * BED_W)), x2 = Math.min(BED_W, Math.ceil(bedBox[2] * BED_W))
    const y1 = Math.max(0, Math.floor(bedBox[1] * BED_H)), y2 = Math.min(BED_H, Math.ceil(bedBox[3] * BED_H))
    let changed = 0, n = 0
    for (let y = y1; y < y2; y++) for (let x = x1; x < x2; x++) {
      const i = y * BED_W + x
      n++
      if (Math.abs(cur[i] - prev[i]) > BED_DIFF) changed++
    }
    bedMotion = n ? +(changed / n).toFixed(4) : null
  }

  function cameraLook() {
    if (open && camera && video.videoWidth && window.LunaCameraMotion) lookAtBed()   // also while the page is covered
    if (!open || !camera || !cameraMotion || !video.videoWidth || document.hidden) return
    const { W, H } = LunaCameraMotion
    camThumbCanvas.width = W; camThumbCanvas.height = H
    const ctx = camThumbCanvas.getContext('2d', { willReadFrequently: true })
    ctx.drawImage(video, 0, 0, W, H)
    const dark = isDark()
    if (dark !== cameraDark) { cameraDark = dark; cameraMotion.reset() }   // lights on/off isn't a camera move
    const move = cameraMotion.look(LunaCameraMotion.gray(ctx.getImageData(0, 0, W, H).data), peopleBoxes())
    if (move) { cameraMoved(move); bedBox = null; bedPrev = null }
  }

  function cameraMoved(move) {
    cameraMovedAt = Date.now()
    const shift = move.kind === 'shift'
    // What's on screen now: shift it with the picture, or drop it when the view is new; the next detection re-syncs.
    objects = shift
      ? objects.map(o => ({ ...o, box: [o.box[0] + move.dx, o.box[1] + move.dy, o.box[2] + move.dx, o.box[3] + move.dy] }))
      : []
    trackers.clear()
    renderBoxes()
    showActivity(shift ? 'Camera moved — re-aligning the room' : 'New view — finding things again', 4000)
    fetch(`${API}/api/vision/camera`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(shift ? { kind: 'shift', dx: +move.dx.toFixed(4), dy: +move.dy.toFixed(4) } : { kind: 'changed' }),
    }).catch(() => {})
    scheduleDetect(0)
  }

  async function verifyOnce() {
    verifyLater = false
    const blob = await grabFrame(FRAME_MAX_SIDE, 0.85)
    if (!blob) return
    detectBusy = true
    try {
      const form = new FormData()
      form.append('frame', blob, 'frame.jpg')
      form.append('skip', objects.filter(o => !o.occluded).map(o => o.label).join(','))
      const covers = peopleBoxes()
      if (covers.length) form.append('blocked', covers.map(c => c.map(v => v.toFixed(3)).join(',')).join(';'))
      verifying = { label: '…', at: Date.now() }
      const data = await fetch(`${API}/api/vision/verify`, { method: 'POST', body: form }).then(r => r.ok ? r.json() : null)
      const c = data?.checked
      if (c) {
        lastVerified = { ...c, at: Date.now() }
        const e = c.event
        if (e?.kind === 'missing') showActivity(`${e.label} isn’t there any more — forgotten`, 5000)
        else if (e?.kind === 'relabeled') showActivity(`that ${e.from_label} is actually a ${e.label}`, 5000)
      }
    } catch {
      // next round
    } finally {
      verifying = null
      detectBusy = false
    }
  }

  async function detectOnce() {
    if (!open || detectBusy) return
    if (verifyLater && labelsOn && camera && phase === 'listening' && !document.hidden && bodyState?.state !== 'sleeping') {
      await verifyOnce()
      return scheduleDetect(500)
    }
    // Asleep: no object labels, so the GPU stays free (and quiet).
    if (!labelsOn || !camera || phase !== 'listening' || document.hidden || bodyState?.state === 'sleeping') return scheduleDetect()
    const capturedBody = bodies[0]?.map(p => ({ ...p }))   // where the hands were when this frame was taken
    const blob = await grabFrame(FRAME_MAX_SIDE, 0.8)
    if (!blob) return scheduleDetect()
    detectBusy = true
    const token = ++detectToken
    try {
      const form = new FormData()
      form.append('frame', blob, 'frame.jpg')
      form.append('camera', CAMERA_ID)
      if (claimLead) form.append('claim', 'true')
      claimLead = false
      const response = await fetch(`${API}/api/vision/detect`, { method: 'POST', body: form })
      const data = await response.json().catch(() => null)
      if (!open || token !== detectToken) return
      if (!response.ok) {
        trackEl.textContent = data?.code === 'not_configured' ? 'NO VISION MODEL' : 'VISION OFFLINE'
        return scheduleDetect(RETRY_MS)
      }
      if (data.busy) {                     // the GPU is answering someone, or another device's camera leads
        if (data.leading === false) { objects = []; trackers.clear(); renderBoxes(); trackEl.textContent = 'ANOTHER CAMERA LEADS' }
        return scheduleDetect(data.leading === false ? IDLE_CAMERA_MS : DETECT_EVERY_MS)
      }
      objects = (data.objects || []).filter(o => !PERSON_RE.test(o.label))   // people get face boxes and a skeleton instead
      syncTrackers(capturedBody)
      renderBoxes()
      if (data.moved?.length) showActivity(`${data.moved[0].label} moved`, 4000)
      updatePresence(faces.length > 0 || objects.some(o => PERSON_RE.test(o.label)))
      trackEl.textContent = `TRACKING ${String(objects.length).padStart(2, '0')} · ${(data.elapsed_ms / 1000).toFixed(1)}s`
      if (++detectRounds % VERIFY_EVERY_ROUNDS === 0) verifyLater = true
      scheduleDetect()
    } catch (error) {
      if (open) {
        trackEl.textContent = 'VISION OFFLINE'
        scheduleDetect(RETRY_MS)
      }
    } finally {
      detectBusy = false
    }
  }

  // ── Per-object tracking between detections ──
  function trackingFrame() {
    if (!video.videoWidth) return null
    const width = TRACK_WIDTH, height = Math.round(TRACK_WIDTH * video.videoHeight / video.videoWidth)
    if (trackCanvas.width !== width || trackCanvas.height !== height) { trackCanvas.width = width; trackCanvas.height = height }
    const ctx = trackCanvas.getContext('2d', { willReadFrequently: true })
    ctx.drawImage(video, 0, 0, width, height)
    return { gray: LunaObjectTracker.grayFromRGBA(ctx.getImageData(0, 0, width, height).data, width, height), width, height }
  }

  // A fresh detection: start trackers for new things, re-sync any that drifted or got lost, drop the gone.
  function syncTrackers(capturedBody) {
    if (!window.LunaObjectTracker) return
    const f = trackingFrame()
    if (!f) return
    const ids = new Set(objects.map(o => o.id))
    for (const id of trackers.keys()) if (!ids.has(id)) trackers.delete(id)
    for (const o of objects) {
      if (o.occluded) continue                       // nothing to lock onto right now
      let t = trackers.get(o.id)
      if (!t) trackers.set(o.id, t = new LunaObjectTracker.ObjectTracker(f.gray, f.width, f.height, o.box))
      else if (t.lost || t.held || LunaObjectTracker.iou(t.box, o.box) < 0.3) t.reset(f.gray, f.width, f.height, o.box)
      t.held = holdingHand(o.box, capturedBody)
      if (t.held) followHand(t)            // jump to where that hand is now; the detection is seconds old
    }
  }

  // In someone's hand? Then the box rides on that hand: a template can't follow a thing moving and turning in a hand.
  const HAND_POINTS = [19, 20, 15, 16]
  function holdingHand(box, body) {
    if (!body) return null
    const pad = 0.03
    for (const i of HAND_POINTS) {
      const p = body[i]
      if (!p || (p.visibility ?? 0) < 0.6) continue
      if (p.x >= box[0] - pad && p.x <= box[2] + pad && p.y >= box[1] - pad && p.y <= box[3] + pad) {
        return { index: i, dx: box[0] - p.x, dy: box[1] - p.y, w: box[2] - box[0], h: box[3] - box[1] }
      }
    }
    return null
  }

  function followHand(t) {
    const p = bodies[0]?.[t.held.index]
    if (!p || (p.visibility ?? 0) < 0.5) { t.lost = true; return }
    const x = p.x + t.held.dx, y = p.y + t.held.dy
    t.box = [x, y, x + t.held.w, y + t.held.h]
    t.lost = false
    t.score = 1
  }

  function trackLoop(now) {
    if (!open) return
    trackRaf = requestAnimationFrame(trackLoop)
    if (now - lastTrackAt < TRACK_EVERY_MS || !trackers.size || !labelsOn || document.hidden) return
    lastTrackAt = now
    const f = trackingFrame()
    if (!f) return
    for (const t of trackers.values()) {
      if (t.held) followHand(t)
      else t.update(f.gray, f.width, f.height)
    }
    renderBoxes()
  }

  // What's on screen: the tracker's position when it has one, else the last detection.
  function shownObjects() {
    return objects.map(o => {
      const t = trackers.get(o.id)
      return t ? { ...o, box: t.box, occluded: t.lost } : o
    })
  }

  // Normalized boxes → screen pixels over a video shown with object-fit: cover.
  function renderBoxes() {
    const vw = video.videoWidth, vh = video.videoHeight
    const w = boxesEl.clientWidth, h = boxesEl.clientHeight
    // A face box already marks each person, so the model's own "person" boxes would only clutter the view.
    const shown = labelsOn && vw && vh ? shownObjects() : []
    const scale = Math.max(w / (vw || 1), h / (vh || 1))
    const dw = vw * scale, dh = vh * scale
    const ox = (w - dw) / 2, oy = (h - dh) / 2
    while (boxesEl.children.length > shown.length) boxesEl.lastElementChild.remove()
    shown.forEach((object, i) => {
      let el = boxesEl.children[i]
      if (!el) {
        el = document.createElement('div')
        el.className = 'vi-box'
        el.innerHTML = '<span class="vi-box-label"><i></i><b></b></span>'
        boxesEl.append(el)
      }
      let [x1, y1, x2, y2] = object.box
      if (mirrored) [x1, x2] = [1 - x2, 1 - x1]
      el.style.left = `${ox + x1 * dw}px`
      el.style.top = `${oy + y1 * dh}px`
      el.style.width = `${(x2 - x1) * dw}px`
      el.style.height = `${(y2 - y1) * dh}px`
      el.classList.toggle('is-top', oy + y1 * dh < 64)
      el.classList.toggle('is-occluded', Boolean(object.occluded))   // blocked from view: remembered from a few seconds ago   // label would sit under the top bar: put it inside
      el.querySelector('i').textContent = String(i + 1).padStart(2, '0')
      el.querySelector('b').textContent = object.label
    })
  }

  // ── Faces ──
  // Normalized box → pixels over the cover-fitted (and maybe mirrored) video.
  function place(el, box) {
    const vw = video.videoWidth, vh = video.videoHeight
    const w = boxesEl.clientWidth, h = boxesEl.clientHeight
    const scale = Math.max(w / vw, h / vh)
    const dw = vw * scale, dh = vh * scale
    const ox = (w - dw) / 2, oy = (h - dh) / 2
    let [x1, y1, x2, y2] = box
    if (mirrored) [x1, x2] = [1 - x2, 1 - x1]
    el.style.left = `${ox + x1 * dw}px`
    el.style.top = `${oy + y1 * dh}px`
    el.style.width = `${(x2 - x1) * dw}px`
    el.style.height = `${(y2 - y1) * dh}px`
  }

  function scheduleFaces(delay = FACES_EVERY_MS) {
    clearTimeout(faceTimer)
    if (open) faceTimer = setTimeout(facesOnce, delay)
  }

  async function facesOnce() {
    if (!open || faceBusy) return
    if (!camera) return scheduleFaces()
    if (document.hidden) {                       // behind the away clock: still check now and then
      if (Date.now() - lastHiddenFacesAt < FACES_HIDDEN_EVERY_MS) return scheduleFaces()
      lastHiddenFacesAt = Date.now()
    }
    const heads = bodies.map(head)   // where each head was when this frame was taken
    const blob = await grabFrame(960, 0.85)
    if (!blob) return scheduleFaces()
    faceBusy = true
    try {
      const form = new FormData()
      form.append('frame', blob, 'frame.jpg')
      const response = await fetch(`${API}/api/vision/faces`, { method: 'POST', body: form })
      const data = await response.json().catch(() => null)
      if (!open) return
      if (!response.ok) {
        faces = []
        renderFaces()
        return scheduleFaces(data?.code === 'not_configured' ? 60000 : RETRY_MS)
      }
      faces = (data.faces || []).map(face => ({ ...face, anchor: anchorFor(face.box, heads) }))
      renderFaces()
      // Faces are cheap and frequent, so they keep presence current even while labels are paused.
      if (phase !== 'listening' || !labelsOn) updatePresence(faces.length > 0)
      if (!peopleEl.hidden && faces.some(f => f.new)) loadPeople()
      scheduleFaces()
    } catch {
      if (open) scheduleFaces(RETRY_MS)
    } finally {
      faceBusy = false
    }
  }

  // Head position from pose keypoints: nose plus eye spacing (for scale).
  function head(body) {
    const nose = body?.[0], le = body?.[2], re = body?.[5]
    if (!nose || (nose.visibility ?? 1) < 0.5) return null
    const eyes = le && re ? Math.hypot(le.x - re.x, le.y - re.y) : 0
    return { x: nose.x, y: nose.y, eyes }
  }

  // The head (at capture time) whose nose is inside this face box.
  function anchorFor(box, heads) {
    return heads.find(h => h && h.x >= box[0] && h.x <= box[2] && h.y >= box[1] && h.y <= box[3]) || null
  }

  // A face box moved and scaled with its head since the frame was taken, so it keeps up between server updates.
  function trackedBox(face) {
    if (!face.anchor || !poseOn) return face.box
    const now = bodies.map(head).filter(Boolean)
      .map(h => ({ h, d: Math.hypot(h.x - face.anchor.x, h.y - face.anchor.y) }))
      .sort((a, b) => a.d - b.d)[0]
    if (!now || now.d > 0.2) return face.box
    const { h } = now
    const scale = face.anchor.eyes && h.eyes ? Math.min(1.4, Math.max(0.7, h.eyes / face.anchor.eyes)) : 1
    const [x1, y1, x2, y2] = face.box
    const cx = (x1 + x2) / 2 + (h.x - face.anchor.x), cy = (y1 + y2) / 2 + (h.y - face.anchor.y)
    const hw = (x2 - x1) / 2 * scale, hh = (y2 - y1) / 2 * scale
    return [cx - hw, cy - hh, cx + hw, cy + hh]
  }

  function renderFaces() {
    const shown = video.videoWidth ? faces : []
    while (facesEl.children.length > shown.length) facesEl.lastElementChild.remove()
    shown.forEach((face, i) => {
      let el = facesEl.children[i]
      if (!el) {
        el = document.createElement('button')
        el.type = 'button'
        el.className = 'vi-face'
        el.innerHTML = '<span class="vi-face-label"></span>'
        el.addEventListener('click', () => askName(el.dataset.personId, el.dataset.name || ''))
        facesEl.append(el)
      }
      place(el, trackedBox(face))
      el.dataset.personId = face.person_id
      el.dataset.name = face.name || ''
      el.classList.toggle('is-named', Boolean(face.name))
      el.title = face.name ? `${face.name}: tap to rename` : 'Tap to name this person'
      el.querySelector('.vi-face-label').textContent = face.name ? face.label : `${face.label} · name?`
    })
  }

  function askName(personId, current) {
    namingId = personId
    $('vi-namebox-photo').src = `${API}/api/vision/people/${personId}/photo?t=${Date.now()}`
    nameInput.value = current
    $('vi-namebox-me').checked = Boolean(people.find(p => p.id === personId)?.owner)
    nameBox.hidden = false
    nameInput.focus()
  }

  async function updatePerson(personId, method, body) {
    const response = await fetch(`${API}/api/vision/people/${personId}`, {
      method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined,
    })
    const data = await response.json().catch(() => null)
    if (!response.ok) throw new Error(data?.error || `HTTP ${response.status}`)
    return data
  }

  async function loadPeople() {
    try {
      const response = await fetch(`${API}/api/vision/people`)
      ;({ people = [] } = await response.json())
      peopleList.replaceChildren(...people.map(person => {
        const li = document.createElement('li')
        const img = document.createElement('img')
        img.src = `${API}/api/vision/people/${person.id}/photo`
        img.alt = ''
        const text = document.createElement('div')
        const name = document.createElement('b')
        name.textContent = person.label
        const meta = document.createElement('small')
        meta.textContent = `Seen ${person.seen}× · last ${new Date(person.last_seen).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}`
        text.append(name, meta)
        const edit = document.createElement('button')
        edit.type = 'button'
        edit.className = 'vi-btn'
        edit.textContent = person.name ? 'Rename' : 'Name'
        edit.addEventListener('click', () => askName(person.id, person.name || ''))
        li.append(img, text, edit)
        if (!person.name) li.classList.add('is-unnamed')
        return li
      }))
      if (!people.length) peopleList.innerHTML = '<li class="vi-people-empty">No faces yet. Look at the camera.</li>'
    } catch (error) {
      peopleList.innerHTML = '<li class="vi-people-empty">Couldn’t load people.</li>'
    }
  }

  nameBox.addEventListener('submit', async event => {
    event.preventDefault()
    if (!namingId) return
    try {
      const result = await updatePerson(namingId, 'PATCH', { name: nameInput.value, owner: $('vi-namebox-me').checked })
      statusEl.textContent = result.merged_from ? `Merged into ${result.label}.` : `Saved: ${result.label}.`
    } catch (error) {
      statusEl.textContent = `Couldn’t save the name: ${error.message}`
    }
    nameBox.hidden = true
    namingId = null
    scheduleFaces(0)
    if (!peopleEl.hidden) loadPeople()
  })
  $('vi-namebox-forget').addEventListener('click', async () => {
    if (!namingId) return
    try {
      await updatePerson(namingId, 'DELETE')
      statusEl.textContent = 'Forgotten.'
    } catch (error) {
      statusEl.textContent = `Couldn’t forget: ${error.message}`
    }
    nameBox.hidden = true
    namingId = null
    if (!peopleEl.hidden) loadPeople()
  })
  $('vi-namebox-cancel').addEventListener('click', () => { nameBox.hidden = true; namingId = null })
  $('vi-people-btn').addEventListener('click', () => {
    peopleEl.hidden = !peopleEl.hidden
    if (!peopleEl.hidden) loadPeople()
  })
  $('vi-people-close').addEventListener('click', () => { peopleEl.hidden = true })

  // ── Body keypoints ──
  function loadPose() {
    poseLoading ??= (async () => {
      const { FilesetResolver, PoseLandmarker } = await import(`${POSE_ASSETS}/vision_bundle.mjs`)
      const fileset = await FilesetResolver.forVisionTasks(`${POSE_ASSETS}/wasm`)
      const options = delegate => ({
        baseOptions: { modelAssetPath: `${POSE_ASSETS}/pose_landmarker_full.task`, delegate },
        runningMode: 'VIDEO', numPoses: 1,           // one body: a second, ghost skeleton did more harm than good
        minPoseDetectionConfidence: 0.6, minPosePresenceConfidence: 0.6, minTrackingConfidence: 0.6,
      })
      try {
        poseLandmarker = await PoseLandmarker.createFromOptions(fileset, options('GPU'))
      } catch {
        poseLandmarker = await PoseLandmarker.createFromOptions(fileset, options('CPU'))
      }
      return poseLandmarker
    })().catch(error => {
      poseLoading = null
      throw error
    })
    return poseLoading
  }

  async function startPose() {
    if (!poseOn || !camera) return
    try {
      await loadPose()
    } catch (error) {
      console.warn('Body tracking unavailable', error)
      showActivity('Body tracking unavailable', 4000)
      return
    }
    cancelAnimationFrame(poseRaf)
    clearInterval(poseHiddenTimer)
    // Hidden (the away clock covers this page at night): animation frames stop, so a slow timer keeps the body
    // tracked — otherwise Luna can't see you get up in the morning.
    poseHiddenTimer = setInterval(() => {
      if (document.hidden && open && poseOn) tick(performance.now(), POSE_HIDDEN_EVERY_MS)
    }, POSE_HIDDEN_EVERY_MS)
    const step = now => {
      if (!open || !poseOn) return
      poseRaf = requestAnimationFrame(step)
      tick(now, POSE_EVERY_MS)
    }
    const tick = (now, every) => {
      if (now - lastPoseAt < every * 0.9 || !video.videoWidth || video.readyState < 2) return
      lastPoseAt = now
      let raw = []
      try {
        raw = poseLandmarker.detectForVideo(poseSource(), now).landmarks || []
      } catch {
        raw = []
      }
      bodies = smooth(raw)
      poseTimes.push(now)
      if (poseTimes.length > 30) poseTimes.shift()
      drawPose()
      renderFaces()
      watchBody(now)
      if (recording) sampleTrack(now)
    }
    poseRaf = requestAnimationFrame(step)
  }

  // Adaptive smoothing (a light One-Euro filter): steady when still, quick to follow real movement.
  function smooth(raw) {
    if (raw.length !== bodies.length) return raw.map(b => b.map(p => ({ ...p })))
    return raw.map((body, n) => body.map((p, i) => {
      const prev = bodies[n]?.[i]
      if (!prev) return { ...p }
      const speed = Math.hypot(p.x - prev.x, p.y - prev.y)
      const a = Math.min(0.9, Math.max(0.25, speed * 12))
      return { x: prev.x + (p.x - prev.x) * a, y: prev.y + (p.y - prev.y) * a, z: p.z, visibility: p.visibility }
    }))
  }

  // In a dark room (lights off, going to sleep) the pose model can't find a body in the raw frame:
  // give it a brightened, contrast-stretched copy instead. Same coordinates, so nothing else changes.
  const darkCanvas = document.createElement('canvas')
  function poseSource() {
    if (!isDark() || !video.videoWidth) return video
    const w = 640, h = Math.round(640 * video.videoHeight / video.videoWidth)
    if (darkCanvas.width !== w || darkCanvas.height !== h) { darkCanvas.width = w; darkCanvas.height = h }
    const ctx = darkCanvas.getContext('2d')
    ctx.filter = `brightness(${darkBoost()}) contrast(1.25)`
    ctx.drawImage(video, 0, 0, w, h)
    ctx.filter = 'none'
    return darkCanvas
  }
  function darkBoost() { return Math.min(8, Math.max(2, 90 / Math.max(darkLevel, 4))) }

  // ── Training-data recording: a snapshot every ~10 s while a session runs on the server ──
  // Between snapshots the page keeps a 5-per-second track of the body (33 points), both hands (21 points each)
  // and where the head is facing; each snapshot sends a full-quality frame plus that track and what's tracked
  // now. The server adds a structured description, a depth map and its own context (dataset_recorder.py).
  const RECORD_CHECK_MS = 15000, TRACK_SAMPLE_MS = 200
  let recording = null, recordTimer = 0, recordCheckTimer = 0, lastSampleAt = 0, track = [], recordBusy = false
  let handLandmarker = null, handLoading = null
  const recBadge = document.createElement('div')
  recBadge.className = 'vi-rec'
  recBadge.hidden = true
  root.appendChild(recBadge)

  function loadHands() {
    handLoading ??= (async () => {
      const { FilesetResolver, HandLandmarker } = await import(`${POSE_ASSETS}/vision_bundle.mjs`)
      const fileset = await FilesetResolver.forVisionTasks(`${POSE_ASSETS}/wasm`)
      const options = delegate => ({
        baseOptions: { modelAssetPath: `${POSE_ASSETS}/hand_landmarker.task`, delegate },
        runningMode: 'VIDEO', numHands: 2, minHandDetectionConfidence: 0.5, minTrackingConfidence: 0.5,
      })
      try { handLandmarker = await HandLandmarker.createFromOptions(fileset, options('GPU')) }
      catch { handLandmarker = await HandLandmarker.createFromOptions(fileset, options('CPU')) }
      return handLandmarker
    })().catch(error => { handLoading = null; console.warn('Hand tracking unavailable', error); return null })
    return handLoading
  }

  // Where the head faces, from the face points of the pose: yaw -1 (turned to the image's left) … 1 (right),
  // pitch: negative = looking up. "away" when the ears show but the face doesn't.
  function headDirection(b) {
    if (!b) return null
    const v = i => (b[i]?.visibility ?? 0) >= 0.5
    const nose = b[0], le = b[7], re = b[8], ley = b[2], rey = b[5]
    if (!v(0) && (v(7) || v(8))) return { facing: 'away' }
    if (!v(0) || !v(7) || !v(8)) return null
    const span = Math.abs(re.x - le.x) || 1e-3
    const yaw = Math.max(-1, Math.min(1, (nose.x - (le.x + re.x) / 2) / (span / 2)))
    const eyesY = ((ley?.y ?? nose.y) + (rey?.y ?? nose.y)) / 2
    const pitch = Math.max(-1, Math.min(1, ((nose.y - eyesY) / span - 0.35) * 2))
    return { yaw: +yaw.toFixed(2), pitch: +pitch.toFixed(2), facing: Math.abs(yaw) < 0.35 ? 'camera' : yaw < 0 ? 'left' : 'right' }
  }

  const r3 = v => Math.round(v * 1000) / 1000
  function sampleTrack(now) {
    if (now - lastSampleAt < TRACK_SAMPLE_MS) return
    lastSampleAt = now
    let hands = []
    if (handLandmarker) {
      try {
        const res = handLandmarker.detectForVideo(poseSource(), now)
        const sides = res.handednesses || res.handedness || []
        hands = (res.landmarks || []).map((pts, i) => ({
          side: sides[i]?.[0]?.categoryName || '',
          score: +(sides[i]?.[0]?.score ?? 0).toFixed(2),
          pts: pts.map(p => [r3(p.x), r3(p.y), r3(p.z)]),
        }))
      } catch { hands = [] }
    }
    const b = bodies[0]
    track.push({ t: Date.now(), body: b ? b.map(p => [r3(p.x), r3(p.y), r3(p.z ?? 0), +(p.visibility ?? 0).toFixed(2)]) : null,
                 hands, head: headDirection(b) })
    if (track.length > 100) track.shift()
  }

  // Sound for the dataset: its own microphone stream (so it records while voice mode is muted), one clip per
  // snapshot, plus how loud it was. Never during a call: the recorder stops and the mic is released.
  let soundStream = null, soundRec = null, soundParts = [], soundLevels = [], soundTimer = 0, soundCtx = null

  // iPhones and iPads run one microphone at a time: a second one silences the first, and Luna would stop hearing.
  const ONE_MIC = /iPad|iPhone|iPod/.test(navigator.userAgent) || (/Mac/.test(navigator.platform) && navigator.maxTouchPoints > 1)

  async function startSound() {
    if (soundRec || onCall || !recording) return
    try {
      if (ONE_MIC) {
        const track = window.lunaVoice?.stream?.()?.getAudioTracks()[0]?.clone()
        if (!track) return                 // the voice engine isn't listening yet: the next check tries again
        track.enabled = true
        soundStream = new MediaStream([track])
      } else {
        soundStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: false } })
      }
    } catch (error) {
      console.warn('Dataset sound unavailable', error)
      return
    }
    if (onCall || !recording) return stopSound()
    soundCtx = new AudioContext()
    const analyser = soundCtx.createAnalyser()
    analyser.fftSize = 1024
    soundCtx.createMediaStreamSource(soundStream).connect(analyser)
    const buf = new Float32Array(analyser.fftSize)
    soundTimer = setInterval(() => {
      analyser.getFloatTimeDomainData(buf)
      let sum = 0
      for (const v of buf) sum += v * v
      soundLevels.push(Math.sqrt(sum / buf.length))
    }, 250)
    newSoundClip()
  }

  function newSoundClip() {
    soundParts = []
    soundLevels = []
    soundRec = new MediaRecorder(soundStream, MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? { mimeType: 'audio/webm;codecs=opus' } : undefined)
    soundRec.ondataavailable = e => { if (e.data.size) soundParts.push(e.data) }
    soundRec.start()
  }

  // The clip since the last snapshot, and start the next one.
  function takeSoundClip() {
    if (!soundRec || soundRec.state !== 'recording') return Promise.resolve(null)
    const rec = soundRec, parts = soundParts, levels = soundLevels
    return new Promise(resolve => {
      rec.onstop = () => {
        const level = levels.length ? { mean: +(levels.reduce((a, b) => a + b, 0) / levels.length).toFixed(4),
                                        peak: +Math.max(...levels).toFixed(4) } : null
        resolve(parts.length ? { blob: new Blob(parts, { type: rec.mimeType || 'audio/webm' }), level } : null)
      }
      rec.stop()
      if (!onCall && recording && soundStream) newSoundClip()
    })
  }

  function stopSound() {
    clearInterval(soundTimer)
    if (soundRec && soundRec.state !== 'inactive') { soundRec.onstop = null; soundRec.stop() }   // dropped, not sent
    soundRec = null
    soundParts = []
    soundStream?.getTracks().forEach(t => t.stop())
    soundStream = null
    soundCtx?.close().catch(() => {})
    soundCtx = null
  }

  // Video for the dataset: what happened since the last snapshot, as a short clip (actions, not just a still).
  // Video only (sound has its own recorder above); ~1 Mbit/s, so a 10 s clip is about 1 MB.
  let clipRec = null, clipParts = [], clipStart = 0
  const CLIP_TYPE = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'].find(t => MediaRecorder.isTypeSupported(t))

  function newVideoClip() {
    const stream = video.srcObject
    const track = stream?.getVideoTracks?.()[0]
    if (!recording || !track || track.readyState !== 'live') { clipRec = null; return }
    clipParts = []
    clipStart = performance.now()
    try {
      clipRec = new MediaRecorder(new MediaStream([track]), { mimeType: CLIP_TYPE, videoBitsPerSecond: 1_000_000 })
      clipRec.ondataavailable = e => { if (e.data.size) clipParts.push(e.data) }
      clipRec.start()
    } catch (error) {
      console.warn('Dataset video unavailable', error)
      clipRec = null
    }
  }

  // The clip since the last snapshot, and start the next one.
  function takeVideoClip() {
    if (!clipRec || clipRec.state !== 'recording') { newVideoClip(); return Promise.resolve(null) }
    const rec = clipRec, parts = clipParts, seconds = (performance.now() - clipStart) / 1000
    return new Promise(resolve => {
      rec.onstop = () => resolve(parts.length ? { blob: new Blob(parts, { type: rec.mimeType || 'video/webm' }), seconds: +seconds.toFixed(1) } : null)
      rec.stop()
      newVideoClip()
    })
  }

  function stopVideoClips() {
    if (clipRec && clipRec.state !== 'inactive') { clipRec.onstop = null; clipRec.stop() }
    clipRec = null
    clipParts = []
  }

  async function recordSnapshot() {
    // Not skipped when the page is hidden (Chrome calls a fully covered window hidden): the frame is still worth
    // keeping, even though the body/hand track pauses until the window shows again.
    if (!recording || recordBusy || !camera || !video.videoWidth) return
    recordBusy = true
    try {
      const blob = await grabFrame(1920, 0.9)
      if (!blob) return
      const [sound, clip] = await Promise.all([onCall ? null : takeSoundClip(), takeVideoClip()])
      const meta = {
        t: new Date().toISOString(), track, dark: isDark(), dark_level: darkLevel, phase, camera_moved_at: cameraMovedAt || null,
        posture: bodyState?.state || '', seat: bodyState?.seat || null, bed_motion: bedMotion,
        objects: shownObjects().map(o => ({ id: o.id, label: o.label, box: o.box.map(r3), occluded: Boolean(o.occluded),
                                            held: Boolean(trackers.get(o.id)?.held) })),
        faces: faces.map(f => ({ label: f.label, name: f.name || null, box: f.box?.map(r3), similarity: f.similarity })),
        video: { width: video.videoWidth, height: video.videoHeight },
        on_call: onCall, audio_level: sound?.level || null, clip_seconds: clip?.seconds || null,
      }
      track = []
      const form = new FormData()
      form.append('frame', blob, 'frame.jpg')
      form.append('meta', JSON.stringify(meta))
      if (sound?.blob && !onCall) form.append('audio', sound.blob, 'sound.webm')
      if (clip?.blob) form.append('clip', clip.blob, 'clip.webm')
      const res = await fetch(`${API}/api/vision/dataset/snapshot`, { method: 'POST', body: form })
      const data = await res.json().catch(() => null)
      if (res.status === 409) return setRecording(null)
      if (data?.active) showRec(data)
    } catch (error) {
      console.warn('Dataset snapshot failed', error)
    } finally {
      recordBusy = false
    }
  }

  function showRec(s) {
    recBadge.hidden = false
    const mic = (clipRec ? ' · video' : '') + (onCall ? ' · sound paused (call)' : soundRec ? ' · sound' : '')
    recBadge.textContent = `REC · ${s.snapshots}${mic} · ${Math.ceil(s.minutes_left)} min left`
  }

  function setRecording(s) {
    const was = Boolean(recording)
    recording = s?.active ? s : null
    clearInterval(recordTimer)
    if (recording) {
      loadHands()
      showRec(recording)
      recordTimer = setInterval(recordSnapshot, (recording.every_seconds || 10) * 1000)
      if (!was) { track = []; showActivity('Recording training data', 4000); newVideoClip() }
      startSound()
    } else {
      stopSound()
      stopVideoClips()
      recBadge.hidden = true
      track = []
      if (was) showActivity('Recording finished', 4000)
    }
  }

  async function checkRecording() {
    if (!open) return
    try {
      setRecording(await fetch(`${API}/api/vision/dataset`).then(r => r.json()))
    } catch {
      // next check
    }
  }

  function stopPose() {
    cancelAnimationFrame(poseRaf)
    clearInterval(poseHiddenTimer)
    bodies = []
    drawPose()
  }

  // Normalized point → canvas pixels (cover-fitted, maybe mirrored video).
  function toScreen(p, w, h) {
    const vw = video.videoWidth, vh = video.videoHeight
    const scale = Math.max(w / vw, h / vh)
    const dw = vw * scale, dh = vh * scale
    const x = mirrored ? 1 - p.x : p.x
    return [(w - dw) / 2 + x * dw, (h - dh) / 2 + p.y * dh]
  }

  function drawPose() {
    const dpr = window.devicePixelRatio || 1
    const w = boxesEl.clientWidth, h = boxesEl.clientHeight
    if (poseCanvas.width !== Math.round(w * dpr) || poseCanvas.height !== Math.round(h * dpr)) {
      poseCanvas.width = Math.round(w * dpr)
      poseCanvas.height = Math.round(h * dpr)
    }
    const ctx = poseCanvas.getContext('2d')
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, w, h)
    if (!video.videoWidth) return
    ctx.lineCap = 'round'
    bodies.forEach((body, n) => {
      const seen = i => (body[i]?.visibility ?? 1) > 0.65 && body[i].x > -0.02 && body[i].x < 1.02 && body[i].y > -0.02 && body[i].y < 1.02
      ctx.strokeStyle = 'rgba(255, 255, 255, .85)'
      ctx.shadowColor = 'rgba(16, 16, 18, .5)'
      ctx.shadowBlur = 3
      ctx.lineWidth = 2.5
      for (const [a, b] of BONES) {
        if (!seen(a) || !seen(b)) continue
        const [x1, y1] = toScreen(body[a], w, h)
        const [x2, y2] = toScreen(body[b], w, h)
        ctx.beginPath()
        ctx.moveTo(x1, y1)
        ctx.lineTo(x2, y2)
        ctx.stroke()
      }
      ctx.shadowBlur = 0
      for (const i of [0, 11, 12, 13, 14, 15, 16, 19, 20, 23, 24, 25, 26, 27, 28]) {
        if (!seen(i)) continue
        const [x, y] = toScreen(body[i], w, h)
        ctx.fillStyle = '#fff'
        ctx.beginPath()
        ctx.arc(x, y, i === 19 || i === 20 ? 5 : 3.5, 0, Math.PI * 2)
        ctx.fill()
      }
    })
  }

  function showActivity(text, ms = 0) {
    clearTimeout(activityTimer)
    activityEl.textContent = text
    activityEl.hidden = !text
    if (ms) activityTimer = setTimeout(() => { activityEl.hidden = true }, ms)
  }

  // Posture, time, sleep and hands on things are worked out on the server (server/services/activity/body_state.py)
  // from the first body's keypoints, posted a couple of times a second.
  async function watchBody(now) {
    if (bodyBusy || now - lastBodyPost < BODY_EVERY_MS) return
    lastBodyPost = now
    bodyBusy = true
    try {
      const body = bodies[0]
      const landmarks = body ? body.map(p => [+p.x.toFixed(4), +p.y.toFixed(4), +(p.visibility ?? 1).toFixed(2)]) : null
      const response = await fetch(`${API}/api/vision/body`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        // tracked boxes are current; the last detection may be seconds old
        body: JSON.stringify({ landmarks, dark: isDark(), objects: shownObjects().map(o => ({ label: o.label, box: o.box })),
                               bed_motion: bedMotion }),
      })
      if (!response.ok || !open) return
      const result = await response.json()
      bodyState = result
      for (const event of result.events || []) onBodyEvent(event)
    } catch {
      // the next sample will try again
    } finally {
      bodyBusy = false
    }
  }

  function onBodyEvent(event) {
    if (event.kind === 'touch') showActivity(`Hand on ${event.label}`, 3000)
    else if (event.kind === 'sit') showActivity(`Sitting · ${event.label}`, 3000)
    else if (event.kind === 'sit_long') {
      showActivity(`Sitting ${duration(event.minutes * 60)}`, 6000)   // the awareness rules decide whether to say it
    } else if (event.kind === 'state') {
      root.classList.toggle('is-sleeping', event.to === 'sleeping')
      if (event.to === 'sleeping') showActivity('Sleep detected · quiet mode')
      else if (event.from === 'sleeping') {
        showActivity(`Awake · slept ${duration((event.slept_minutes || 0) * 60)}`, 8000)
      } else if (event.to !== 'away') showActivity(event.to, 2000)
    }
  }

  // Average brightness of a tiny copy of the frame, checked every few seconds (lights off = dark).
  let darkAt = 0, darkValue = false, darkLevel = 128
  function isDark() {
    if (Date.now() - darkAt < 5000 || !video.videoWidth) return darkValue
    darkAt = Date.now()
    const c = document.createElement('canvas')
    c.width = 32; c.height = 18
    const ctx = c.getContext('2d', { willReadFrequently: true })
    ctx.drawImage(video, 0, 0, 32, 18)
    const d = ctx.getImageData(0, 0, 32, 18).data
    let sum = 0
    for (let i = 0; i < d.length; i += 4) sum += (d[i] + d[i + 1] + d[i + 2]) / 3
    darkLevel = sum / (d.length / 4)
    darkValue = darkLevel < 25
    return darkValue
  }

  // Time and sleep, for the model.
  async function bodyNote() {
    try {
      const s = await fetch(`${API}/api/vision/body`).then(r => r.json())
      const m = s.minutes || {}
      const spent = ['sitting', 'standing', 'lying', 'sleeping', 'away'].filter(k => m[k] >= 1)
        .map(k => `${k} ${duration(m[k] * 60)}`)
      const parts = []
      if (s.state && s.since) parts.push(`right now the user is ${s.state} (since ${clock(s.since)})`)
      if (spent.length) parts.push(`last 24 hours: ${spent.join(', ')}`)
      if (s.last_sleep) parts.push(`last sleep seen by the camera: ${clock(s.last_sleep.start)}–${clock(s.last_sleep.end)} (${duration(s.last_sleep.minutes * 60)})`)
      return parts.length ? `(Body and time from the camera: ${parts.join('; ')}.)` : ''
    } catch {
      return ''
    }
  }

  // What the camera remembers about the room, for the model.
  // A short note, not the whole memory: what's in view now and the last few events. Anything else (where's my X,
  // what changed today, what's near the desk) the chat model asks the room tools for, or the server answers directly.
  async function sceneNote() {
    try {
      const s = await fetch(`${API}/api/vision/scene`).then(r => r.json())
      const inView = [...new Set(shownObjects().filter(o => !o.occluded && !PERSON_RE.test(o.label)).map(o => o.label))]
      const verbs = { touch: 'touched', pick_up: 'picked up', sit: 'sat on', stand_up: 'got up from' }
      const events = (s.events || []).filter(e => e.kind !== 'camera_moved').slice(0, 3).map(e => e.kind === 'missing'
        ? `${clock(e.at)} the ${e.label} was no longer at ${e.where}`
        : e.kind === 'relabeled'
        ? `${clock(e.at)} what looked like a ${e.from_label} is actually a ${e.label}`
        : e.kind === 'moved'
        ? `${clock(e.at)} the ${e.label} moved to ${e.to}`
        : `${clock(e.at)} the user ${verbs[e.kind] || e.kind} the ${e.label}`)
      const parts = []
      if (inView.length) parts.push(`in view now: ${inView.slice(0, 12).join(', ')}`)
      if (events.length) parts.push(`latest: ${events.join('; ')}`)
      if (bodyState?.seat) parts.push(`the user is sitting on the ${bodyState.seat}`)
      if ((s.objects || []).length) parts.push(`${s.objects.length} things remembered in the room (look them up when asked)`)
      return parts.length ? `(Room camera: ${parts.join('. ')}.)` : ''
    } catch {
      return ''
    }
  }

  function setBody(on) {
    poseOn = on
    const btn = $('vi-body')
    btn.setAttribute('aria-pressed', String(on))
    btn.classList.toggle('is-on', on)
    if (on && open) startPose()
    else stopPose()
  }

  // ── Unprompted awareness ──
  // The server's rules (server/services/perception/vision_awareness.py) decide what's worth saying; this asks every few seconds.
  const AWARE_EVERY_MS = 4000
  let awareTimer = null
  async function awarenessOnce() {
    if (!open) return
    try {
      const response = await fetch(`${API}/api/vision/awareness`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ leaving_said_at: leavingSaidAt ? new Date(leavingSaidAt).toISOString() : null }),
      })
      if (response.ok && open) {
        for (const nudge of (await response.json()).nudges || []) {
          if (nudge.say) say(nudge.say)
          if (nudge.kind === 'late_night') offerUntil = Date.now() + 3 * 60000   // a bare "yes" winds down (away_mode)
          if (nudge.action === 'pause_media') showActivity('Paused the music · you fell asleep', 6000)
        }
      }
    } catch {
      // try again next time
    }
    if (open) awareTimer = setTimeout(awarenessOnce, AWARE_EVERY_MS)
  }

  // Overheard "gonna take a bath" (not said to Luna): the server notes the trip and Luna answers briefly.
  async function overheardTrip(text) {
    try {
      const res = await fetch(`${API}/api/vision/away`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }),
      })
      const heard = res.ok ? await res.json() : null
      if (!heard?.activity) return
      if (heard.offer) offerUntil = Date.now() + 60000
      if (heard.say) say(heard.say)
    } catch (error) {
      console.warn('Trip not noted', error)
    }
  }

  // ── Presence ──
  async function presenceApi(event) {
    const response = await fetch(`${API}/api/vision/presence`, event
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ event }) }
      : {})
    if (!response.ok) throw new Error(`presence ${response.status}`)
    return response.json()
  }

  function updatePresence(personSeen) {
    seenStreak = personSeen ? seenStreak + 1 : 0
    missStreak = personSeen ? 0 : missStreak + 1
    if (!present && seenStreak >= ARRIVE_STREAK) arrived()
    else if (present && missStreak >= LEAVE_STREAK) departed()
  }

  function arrived() {
    present = true
    presenceApi('arrive').catch(error => console.warn('Presence not saved', error))
    leavingSaidAt = 0
  }

  function departed() {
    present = false
    lastLeft = new Date().toISOString()
    leavingSaidAt = 0
    presenceApi('leave').catch(error => console.warn('Presence not saved', error))
  }

  function duration(seconds) {
    const minutes = Math.round(seconds / 60)
    if (minutes < 1) return 'less than a minute'
    if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'}`
    const hours = Math.floor(minutes / 60), rest = minutes % 60
    return `${hours} hour${hours === 1 ? '' : 's'}${rest ? ` ${rest} minute${rest === 1 ? '' : 's'}` : ''}`
  }

  function clock(iso) {
    return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  }

  // What the camera knows about the user's comings and goings, for the model.
  async function presenceNote() {
    try {
      const s = await presenceApi()
      const parts = []
      if (s.present) parts.push(`the user has been in front of the camera since ${clock(s.since)} (${duration(s.here_seconds)})`)
      else if (s.last_left) parts.push(`the user was last seen leaving at ${clock(s.last_left)}`)
      const earlier = (s.recent || []).filter(x => x.end).slice(-4)
        .map(x => `${clock(x.start)}–${clock(x.end)} (${duration(x.seconds)})`)
      if (earlier.length) parts.push(`earlier sessions: ${earlier.join(', ')}`)
      if (leavingSaidAt) parts.push(`the user said they were heading out ${duration((Date.now() - leavingSaidAt) / 1000)} ago`)
      if (s.plan) {
        const said = duration((Date.now() - new Date(s.plan.said)) / 1000)
        parts.push(s.plan.left
          ? `the user is away for ${s.plan.noun} (said so ${said} ago, left at ${clock(s.plan.left)}; usually about ${s.plan.expect_minutes} minutes), still home`
          : `the user said ${said} ago they're about to go for ${s.plan.noun}`)
      }
      const trip = s.last_trip
      if (trip?.back && Date.now() - new Date(trip.back) < 3 * 3600e3)
        parts.push(`latest trip: ${trip.noun}, ${clock(trip.left)}–${clock(trip.back)} (${duration(trip.seconds)})`)
      return parts.length ? `(Presence from the camera, now ${clock(new Date().toISOString())}: ${parts.join('; ')}.)` : ''
    } catch {
      return ''
    }
  }

  // Luna speaking up on its own (not a reply to something the user said).
  async function say(text) {
    if (!open || phase !== 'listening' || speaking || onCall) return
    replyEl.textContent = text
    heardEl.textContent = ''
    try {
      const response = await fetch(`${API}/api/voice/speak`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }),
      })
      if (!response.ok || !open) return
      const url = URL.createObjectURL(await response.blob())
      speaking = new Audio(url)
      speaking.onended = speaking.onerror = () => { URL.revokeObjectURL(url); speaking = null }
      await speaking.play()
    } catch (error) {
      speaking = null
      console.warn('Visual intelligence: could not speak', error)
    }
  }

  function setWake(on) {
    localStorage.setItem(followVoice ? VOICE_WAKE : WAKE, on ? '1' : '0')
    showWake()
    statusEl.textContent = phase === 'listening' ? callStatus() : statusEl.textContent
  }

  function showWake() {
    const on = wakeOn()
    orbEl.dataset.wake = on ? '1' : '0'
    wakeBtn?.setAttribute('aria-pressed', String(on))
    wakeBtn?.classList.toggle('is-on', on)
    if (wakeBtn) wakeBtn.title = on ? 'Only answers when you start (or end) with "Luna"' : 'Answers everything it hears'
  }

  function setOnCall(on, reason = '') {
    if (on === onCall) return
    onCall = on
    if (on) { speaking?.pause(); speaking = null }
    root.classList.toggle('is-on-call', on)
    if (on) stopSound(); else if (recording) startSound()
    statusEl.textContent = callStatus()
    showActivity(on ? 'On a call — say “Luna” if you need me' : 'Call ended', 5000)
  }

  async function checkCall() {
    if (!open) return
    try {
      const pc = await fetch(`${API}/api/vision/pc`).then(r => r.json())
      setOnCall(Boolean(pc.call), pc.call_reason || '')
    } catch {
      // next check
    }
  }

  function callStatus() {
    if (sessionStorage.getItem(MUTED)) return 'Muted. Tap the orb to unmute'
    if (onCall) return 'On a call — listening for “Luna” only'
    if (phase === 'listening' && Date.now() < ignored.until) return `Heard “${ignored.text}” — say “Luna” first if it’s for me`
    return phase === 'listening' && wakeOn() ? 'Listening for “Luna”' : (PHASES[phase] || '')
  }

  // Hold the orb: Luna stops listening (camera, labels and spoken replies carry on). Remembered across reloads.
  function setMuted(on) {
    if (window.lunaVoice?.active()) window.lunaVoice.setMuted(on)
    on ? sessionStorage.setItem(MUTED, '1') : sessionStorage.removeItem(MUTED)
    orbEl.dataset.muted = on ? '1' : '0'
    statusEl.textContent = callStatus()
  }

  function setLabels(on) {
    labelsOn = on
    labelsBtn.setAttribute('aria-pressed', String(on))
    labelsBtn.classList.toggle('is-on', on)
    if (!on) trackEl.textContent = 'LABELS OFF'
    renderBoxes()
    scheduleDetect(0)
  }

  // ── Conversation ──
  function setPhase(next) {
    phase = next
    root.dataset.phase = orbEl.dataset.phase = next
    statusEl.textContent = next === 'listening' ? callStatus() : (PHASES[next] || '')
    // Only new detections wait for the reply; one already in flight has used the GPU, so keep its result.
    if (next === 'listening') scheduleDetect(300)
  }

  async function upload(blob, request) {
    const form = new FormData()
    form.append('file', blob, `vision-${Date.now()}.jpg`)
    form.append('for_request', request)
    if (typeof activeConversationId === 'number') form.append('conversation_id', String(activeConversationId))
    const response = await fetch(`${API}/api/files`, { method: 'POST', body: form })
    const data = await response.json().catch(() => null)
    if (!response.ok || !data?.id || data.status === 'error') throw new Error(data?.error || data?.detail || 'Upload failed')
    return data
  }

  // Every question goes with what the camera sees right now.
  async function beforeSend(text) {
    if (!onCall && text.length < 90 && LEAVE_RE.test(stripWake(text))) {     // works without "Luna" too
      onClosed ||= () => window.lunaOpenVoiceOnly?.()
      closeVision()
      return null
    }
    const wakeReply = onCall ? '' : window.lunaWakeCommand?.(stripWake(text), setWake)
    if (wakeReply) {
      replyEl.textContent = wakeReply
      setPhase('speaking')
      await window.lunaSay?.(wakeReply)      // said before listening starts again, so she doesn't hear herself
      return null
    }
    if (Date.now() >= tapUntil && window.lunaJustListening?.(text, lastReply) && !answersOffer(text)) return null
    const mine = forLuna(text)
    tapUntil = 0
    if (!mine) return null              // talking to someone else (or on a call without saying "Luna"): not for Luna
    if (answersOffer(text)) { offerUntil = 0; return { text: stripWake(text) } }   // "yes": no photo needed
    text = stripWake(text)
    claimLead = true                    // the device being talked to leads
    const blob = camera ? await grabFrame(PHOTO_MAX_SIDE, 0.9) : null
    if (!open) return null
    if (!blob) return { text }
    statusEl.textContent = 'Looking…'
    try {
      const seen = objects.map(o => o.label).filter(Boolean)
      const who = [...new Set(faces.map(f => f.name || `an unnamed person (${f.label})`))]
      const hint = (seen.length ? `\n\n(Objects detected in view: ${[...new Set(seen)].join(', ')}.)` : '')
        + (who.length ? `\n(People recognized by face in view: ${who.join(', ')}.)` : '')
      const [file, note, scene, bodyInfo] = await Promise.all([upload(blob, text), presenceNote(), sceneNote(), bodyNote()])
      const extra = [note, scene, bodyInfo].filter(Boolean).map(x => `\n${x}`).join('')
      // Background first, the rule last: the model weighs what it read most recently, and long notes
      // placed after the rule got recited ("the white shelf is still there…").
      const background = `${hint}${extra}`.trim()
      const rule = '[Answer like JARVIS: only what was asked, in one short spoken sentence (two at most). '
        + 'The photo and notes above are background for you, not things to report: don\'t mention the room, objects, '
        + 'people, time, sleep or music unless the question is about them. Never comment on what the user is doing '
        + '(posture, being up, in bed) unless asked. Any question or request is for you: answer it. Only if the words are '
        + 'clearly not meant for you (filler like "yeah okay", half a sentence, talk with someone else), reply with exactly '
        + '[SILENT:] and nothing else. When in doubt, answer. No follow-up offers.]'
      return {
        text: `${text}\n\n[Background from the live camera; the attached photo is what it sees now.]\n${background}\n\n${rule}`,
        files: [file],
      }
    } catch (error) {
      console.error('Visual intelligence: frame upload failed', error)
      statusEl.textContent = 'Couldn’t send the frame, asking without it.'
      return { text }
    }
  }

  function plain(markdown) {
    return String(markdown).replace(/<!--[\s\S]*?-->/g, '').replace(/\s*\(vision-\d+\.jpe?g[^)]*\)/g, '').replace(/[*_#`>]+/g, '').replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').trim()
  }

  function tickClock() {
    clockEl.textContent = new Date().toLocaleTimeString([], { hour12: false })
  }

  // onClose: where to go back to (the voice screen, when "switch to vision mode" was said there).
  let onClosed = null
  const LEAVE_RE = /^\W*(?:(?:ok|okay|please|now)\W+)*(?:(?:can|could)\s+(?:you|u)\s+)?(?:(?:(?:switch|go|change|get)\s+)?(?:back\s+)?(?:to\s+)?(?:the\s+)?voice\s+(?:mode|page|screen)|(?:exit|close|leave|stop|end|turn\s+off|get\s+out\s+of)\s+(?:the\s+)?(?:(?:vision|visual|camera)\s+mode|visual\s+intelligence))(?:\s+(?:please|now|again))*\W*$/i

  async function openVision({ onClose = null, voiceWake = Boolean(onClose) } = {}) {
    if (open) return
    open = true
    onClosed = onClose
    followVoice = voiceWake || window.electronAPI?.isElectron === false || !window.electronAPI
    ignored.until = 0
    sessionStorage.setItem(REMEMBER, voiceWake ? 'voice' : '1')
    root.hidden = false
    showWake()
    orbEl.dataset.muted = sessionStorage.getItem(MUTED) ? '1' : '0'
    window.lunaOrbIn?.(orbEl)
    document.body.classList.add('vi-open')
    heardEl.textContent = ''
    replyEl.textContent = ''
    reply = ''
    objects = []
    renderBoxes()
    present = false
    seenStreak = missStreak = 0
    leavingSaidAt = 0
    presenceApi().then(s => { lastLeft = s.present ? null : s.last_left }).catch(() => {})
    root.dataset.phase = 'thinking'
    trackEl.textContent = 'INITIALIZING'
    statusEl.textContent = 'Starting the camera…'
    tickClock()
    clockTimer = setInterval(tickClock, 1000)

    if (!cameraPossible()) {
      statusEl.textContent = 'The camera needs a secure (https) connection. Open Luna through its https address.'
      trackEl.textContent = 'NO CAMERA'
    } else {
      try {
        await startCamera()
      } catch (error) {
        statusEl.textContent = `Couldn’t start the camera: ${error.message || error.name}. You can still talk to Luna.`
        trackEl.textContent = 'NO CAMERA'
      }
    }
    if (!open) return stopCamera()
    if (camera) {
      clearInterval(cameraTimer)
      cameraMotion?.reset()
      cameraTimer = setInterval(cameraLook, CAMERA_LOOK_MS)
      clearInterval(recordCheckTimer)
      checkRecording()
      recordCheckTimer = setInterval(checkRecording, RECORD_CHECK_MS)
      clearInterval(callTimer)
      checkCall()
      callTimer = setInterval(checkCall, CALL_CHECK_MS)
      scheduleFaces(0)
      startPose()
      cancelAnimationFrame(trackRaf)
      trackRaf = requestAnimationFrame(trackLoop)
    }
    clearTimeout(awareTimer)
    awareTimer = setTimeout(awarenessOnce, AWARE_EVERY_MS)

    if (!window.lunaVoice) {
      statusEl.textContent = 'Voice isn’t available here.'
      return
    }
    statusEl.textContent = 'Starting the microphone…'
    const started = await window.lunaVoice.start({
      onPhase: setPhase,
      onHeard: text => {
        if (reply) lastReply = reply
        if (Date.now() >= tapUntil && window.lunaJustListening?.(text, lastReply)) return
        const away = !onCall && AWAY_HINT.test(text)
        if (!onCall && !away && LEAVING_RE.test(text)) leavingSaidAt = Date.now()   // what you say on a call isn't for Luna
        if (away && !forLuna(text)) overheardTrip(text)
        if (!forLuna(text)) {                 // not for Luna: don't cut off what it's saying, don't show it as a question
          if (!onCall) {
            ignored = { text: text.length > 60 ? `${text.slice(0, 57)}…` : text, until: Date.now() + 5000 }
            setTimeout(() => { if (open && phase === 'listening') statusEl.textContent = callStatus() }, 5100)
          }
          return
        }
        speaking?.pause()
        speaking = null
        heardEl.textContent = text
        reply = ''
        replyEl.textContent = ''
      },
      onReplyPart: part => {
        if (SILENT_RE.test(part)) { part = part.replace(/\[SILENT:?\]/gi, '').trim(); if (!part) return }   // nothing for Luna
        if (MUSIC_OFFER.test(part)) offerUntil = Date.now() + 60000
        reply += (reply ? '\n\n' : '') + part
        const widget = window.lunaWidgets?.fromReply(reply, { max: 4 }) || {}
        const spoken = reply.match(/<!--luna-speak:([\s\S]*?)-->/)
        let shown = plain(reply) ? reply.replace(/\s*\(vision-\d+\.jpe?g[^)]*\)/g, '') : ''
        if (spoken && widget.html) { try { shown = JSON.parse(spoken[1]) } catch { /* keep the text */ } }
        window.lunaShowReply(replyEl, shown)
        if (widget.html) { replyEl.insertAdjacentHTML('beforeend', widget.html); window.lunaWidgets.mount(replyEl) }
        replyEl.scrollTop = 0
      },
      beforeSend,
      maxTurnMs: () => (liveOn() ? 12000 : 0),
      onSpeechError: () => { statusEl.textContent = 'Luna can’t speak right now (check Settings → Voice), so replies show as text.' },
      onMicSilent: silent => { statusEl.textContent = silent ? 'I can’t hear the microphone. Tap here, and close anything else using it.' : callStatus() },
      onExit: () => closeVision(true),
    })
    if (started && sessionStorage.getItem(MUTED)) setMuted(true)
    if (started && recording) startSound()
    if (!started && open) {
      statusEl.textContent = 'Couldn’t start the microphone. Allow microphone access and try again.'
      root.dataset.phase = 'error'
    }
  }

  function closeVision(fromEngine = false) {
    if (!open) return
    open = false
    sessionStorage.removeItem(REMEMBER)
    detectToken++
    clearTimeout(detectTimer)
    clearTimeout(faceTimer)
    clearTimeout(awareTimer)
    clearInterval(cameraTimer)
    clearInterval(recordCheckTimer)
    clearInterval(callTimer)
    onCall = false
    root.classList.remove('is-on-call')
    setRecording(null)
    cancelAnimationFrame(trackRaf)
    trackers.clear()
    clearInterval(clockTimer)
    faces = []
    facesEl.replaceChildren()
    stopPose()
    bodyState = null
    root.classList.remove('is-sleeping')
    showActivity('')
    nameBox.hidden = true
    peopleEl.hidden = true
    if (!fromEngine && window.lunaVoice?.active()) window.lunaVoice.stop()
    stopCamera()
    speaking?.pause()
    speaking = null
    // Closing the camera isn't leaving the room, but nothing is watching any more.
    if (present) departed()
    objects = []
    boxesEl.replaceChildren()
    root.hidden = true
    window.lunaOrbIn?.(null)
    document.body.classList.remove('vi-open')
    const back = onClosed
    onClosed = null
    if (back) setTimeout(back, 0)          // after the voice engine has finished stopping
  }

  $('vi-close').addEventListener('click', () => closeVision())
  labelsBtn.addEventListener('click', () => setLabels(!labelsOn))
  wakeBtn?.addEventListener('click', () => setWake(!wakeOn()))
  showWake()
  // The orb answers to the same touches as on the voice page: tap to talk or interrupt, double-tap for wake up mode,
  // hold to mute.
  function tapOrb() {
    if (sessionStorage.getItem(MUTED)) setMuted(false)
    if (!window.lunaVoice?.active()) return
    window.lunaVoice.interrupt()
    speaking?.pause()
    speaking = null
    ignored.until = 0
    tapUntil = Date.now() + 15000
    statusEl.textContent = 'Go ahead, I’m listening'
  }
  const HOLD_MS = 550, DOUBLE_MS = 400
  let holdTimer = 0, held = false, down = null, lastTap = 0
  orbEl.addEventListener('pointerdown', event => {
    down = { x: event.clientX, y: event.clientY }
    held = false
    clearTimeout(holdTimer)
    holdTimer = setTimeout(() => { held = true; navigator.vibrate?.(15); setMuted(!sessionStorage.getItem(MUTED)) }, HOLD_MS)
    orbEl.setPointerCapture?.(event.pointerId)
  })
  const letGo = () => { clearTimeout(holdTimer); down = null }
  orbEl.addEventListener('pointermove', event => { if (down && Math.hypot(event.clientX - down.x, event.clientY - down.y) > 18) letGo() })
  orbEl.addEventListener('pointercancel', letGo)
  orbEl.addEventListener('pointerup', () => {
    if (!down) return
    letGo()
    if (held) { lastTap = 0; return }
    if (Date.now() - lastTap < DOUBLE_MS) {
      lastTap = 0
      tapUntil = 0
      setWake(!wakeOn())
      showActivity(wakeOn() ? 'Wake up mode: say “Luna” first' : 'Listening to everything', 4000)
    } else {
      lastTap = Date.now()
      tapOrb()
    }
  })
  orbEl.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); tapOrb() } })
  orbEl.addEventListener('contextmenu', event => event.preventDefault())
  window.addEventListener('keydown', event => {
    if (!open || event.key.toLowerCase() !== 'm' || event.ctrlKey || event.metaKey || event.altKey) return
    if (/^(input|textarea|select)$/i.test(event.target?.tagName || '') || event.target?.isContentEditable) return
    setMuted(!sessionStorage.getItem(MUTED))
  })
  $('vi-body').addEventListener('click', () => setBody(!poseOn))
  let flipping = false
  async function flip() {
    if (flipping || !open) return
    flipping = flipBtn.disabled = true
    const was = facing, current = camera ? cameraId(camera) : ''
    detectToken++                          // whatever is being worked out is about the other camera
    objects = []
    faces = []
    bodies = []
    trackers.clear()
    facesEl.replaceChildren()
    renderBoxes()
    drawPose()
    cameraMotion?.reset()
    const want = facing === 'environment' ? 'user' : 'environment'
    try {
      facing = want
      await startCamera(() => otherCamera(want, current))
    } catch (error) {
      facing = was
      await startCamera().catch(() => {})
      showActivity(`Couldn’t switch camera: ${error.message || error.name}`, 6000)
    } finally {
      flipping = flipBtn.disabled = false
    }
    scheduleDetect(0)
  }
  flipBtn.addEventListener('click', flip)
  window.addEventListener('resize', () => { if (open) { renderBoxes(); renderFaces() } })
  // Esc ends voice mode (voice-input.js), which closes this view; this covers the case where voice never started.
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && open && !window.lunaVoice?.active()) closeVision()
  })
  setLabels(true)

  window.lunaOpenVision = openVision

  // A page refresh shouldn't throw the user out of the camera view (remembered for this tab only).
  if (sessionStorage.getItem(REMEMBER)) {
    const voiceWake = sessionStorage.getItem(REMEMBER) === 'voice'
    // after the rest of the app has set up (voice engine, chat), as if the user had tapped the tile
    window.addEventListener('load', () => setTimeout(() => window.lunaOpenVision({ onClose: () => window.lunaOpenVoiceOnly?.(), voiceWake }), 400), { once: true })
  }

  // For the Stats page (vision-stats.js): live numbers from this page, and the exact notes sent with a question.
  window.lunaVisionLive = () => ({
    open, phase, labelsOn, poseOn, video,
    poseFps: poseTimes.length > 1 ? Math.round((poseTimes.length - 1) * 1000 / (poseTimes[poseTimes.length - 1] - poseTimes[0])) : 0,
    bodies: bodies.length,
    faces: faces.map(f => ({ label: f.label, name: f.name, similarity: f.similarity, anchored: Boolean(f.anchor) })),
    // Where each body is: the middle of the shoulders and hips (normalized to the video frame), for the Stats map.
    bodyPoints: bodies.map(b => {
      const pts = [11, 12, 23, 24].map(i => b[i]).filter(p => p && (p.visibility ?? 0) >= 0.5)
      return pts.length ? { x: pts.reduce((s, p) => s + p.x, 0) / pts.length, y: pts.reduce((s, p) => s + p.y, 0) / pts.length } : null
    }).filter(Boolean),
    objects: shownObjects().map(o => ({ id: o.id, label: o.label, box: o.box, occluded: Boolean(o.occluded), confidence: o.confidence,
      tracker: trackers.get(o.id) ? (trackers.get(o.id).held ? 'in hand' : +trackers.get(o.id).score.toFixed(2)) : null })),
    trackers: trackers.size,
    verifying, lastVerified, cameraMovedAt, recording, onCall, wakeWord: wakeOn(), soundOn: Boolean(soundRec),
    bedMotion, bedBox, handsOn: Boolean(handLandmarker),
    lastTrackSample: track[track.length - 1] || null,
    bodyState: bodyState?.state || '',
    leavingSaidAt,
  })
  window.lunaVisionContext = async () => {
    const seen = shownObjects().map(o => o.label)
    const who = [...new Set(faces.map(f => f.name || `an unnamed person (${f.label})`))]
    const [presenceText, sceneText, bodyText] = await Promise.all([presenceNote(), sceneNote(), bodyNote()])
    return [
      ['Rule (sent last)', '[Answer like JARVIS: only what was asked, in one short spoken sentence (two at most). The photo and notes are background, not things to report … not for Luna → [SILENT:] … No follow-up offers.]'],
      ['Photo', 'The current camera frame, attached; the server describes it with the vision model.'],
      ['Objects in view', seen.length ? `(Objects detected in view: ${[...new Set(seen)].join(', ')}.)` : '(none)'],
      ['People in view', who.length ? `(People recognized by face in view: ${who.join(', ')}.)` : '(none)'],
      ['Presence', presenceText || '(none)'],
      ['Room memory', sceneText || '(none)'],
      ['Body and time', bodyText || '(none)'],
      ['Media (every chat)', 'Live from Spotify, plus recent tracks with times; older media is marked as past.'],
    ]
  }
})()
