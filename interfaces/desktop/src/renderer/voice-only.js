/**
 * Voice-only mode (Apps → Voice): a full-screen, hands-free conversation.
 * The same engine as the composer's voice mode (voice-input.js: listening,
 * end of speech, spoken replies, barge-in), shown big, plus one thing it adds:
 *
 *   "scan this …"  → the camera opens (back camera on a phone, webcam on a PC),
 *                    the photo is taken once the picture holds still, and goes
 *                    with the request: "…and find prices at stores",
 *                    "…QR and fill the form", "…what does it say".
 *
 * Over plain http a phone browser blocks the live camera, so it falls back to
 * the phone's camera app (one tap). Everything also lands in the chat history.
 */
'use strict'

;(function () {
  const API = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
  const $ = id => document.getElementById(id)
  const root = $('voice-only')
  if (!root) return

  const orb = $('vo-orb')
  const statusEl = $('vo-status')
  const heardEl = $('vo-heard')
  const replyEl = $('vo-reply')
  const video = $('vo-camera')
  const frame = $('vo-frame')
  const countEl = $('vo-count')
  const shotBtn = $('vo-shot')
  const photoLabel = $('vo-photo-label')
  const photoInput = $('vo-photo')
  const SCAN_RE = /\bscan(?:ned|ning)?\b/i
  const STEADY_FRAMES = 6          // ~1.2 s of a still picture
  const MIN_SCAN_MS = 1500         // time to bring the thing into view
  const MAX_SCAN_MS = 12000        // then take it anyway

  let open = false
  let camera = null                // MediaStream while scanning
  let scan = null                  // { resolve, timer } while a scan is waiting for a photo
  let reply = ''

  const NO_MIC = 'Couldn’t start the microphone. Allow access and tap to try again, or pull the orb down to type.'
  const NO_HTTPS = 'Talking needs Luna’s https address. Pull the orb down to type.'
  const TAP_TO_TALK = 'Tap to talk · pull the orb down to type'
  let idleNote = NO_MIC            // what the screen says while the microphone is off
  let opening = 0                  // counts openings, so a slow microphone prompt can't start a screen that was left
  const LABELS = { listening: 'Listening…', thinking: 'Thinking…', speaking: 'Speaking', scanning: 'Scanning — hold it steady' }

  // ── Orb gestures: double-tap = wake word on/off, hold = mute on/off, pull down = type ──
  // Wake word (same phrasing as Visual intelligence): only turns that start or end
  // with "Luna" go to Luna; everything else is ignored.
  const WAKE_KEY = 'luna.voice.wake'
  const MUTE_KEY = 'luna.voice.muted'
  const HINT_KEY = 'luna.voice.gestureHint'
  const WAKE_LEAD = /^\W*(?:(?:hey|hi|ok|okay|yo)\W+)?(?:luna|lunar|loona|lona|luna's)\b[\s,.:;!?-]*/i
  const WAKE_TAIL = /[\s,]+(?:luna|lunar)\W*$/i
  const wakeOn = () => localStorage.getItem(WAKE_KEY) === '1'
  const mutedOn = () => sessionStorage.getItem(MUTE_KEY) === '1'      // only until Luna is closed: a forgotten mute looked like a broken microphone
  // While live news plays on this page, only "Luna …" counts: the newsreader isn't talking to her.
  const liveOn = () => Boolean(window.lunaWidgets?.livePlaying(root))
  // A tap on the orb means the next thing said is for her, "Luna" or not.
  const TAP_TALK_MS = 15000
  let tapUntil = 0
  const tapped = () => Date.now() < tapUntil
  function tapToTalk() {
    if (!window.lunaVoice?.active()) return
    if (mutedOn()) setMuted(false)        // a tap means talk to me, as in Visual intelligence
    const stopped = window.lunaVoice.interrupt()
    if (!(stopped || wakeOn() || liveOn())) return
    tapUntil = Date.now() + TAP_TALK_MS
    renderFlags('Go ahead, I’m listening')
  }
  const forLuna = text => (!wakeOn() && !liveOn()) || tapped() || WAKE_LEAD.test(text) || WAKE_TAIL.test(text)
  const stripWake = text => text.replace(WAKE_LEAD, '').replace(WAKE_TAIL, '').trim() || text

  // "Mm", "oh", "okay": someone following along, not asking. She hears it and stays quiet. An "okay" or "yeah" does
  // count when she has just asked something; saying "Luna" or tapping the orb always gets an answer.
  const SOUNDS = "m+|h+m+|o+h+|a+h+|u+h+|u+m+|e+r+m*|wo+w|whoa|(?:ha)+h?|phew|ugh|you|the|i|d"     // the last ones: what silence is transcribed as
  const NODS = "m+[\\s-]*hm+|uh[\\s-]*huh|yeah|ok(?:ay)?|right|alright|cool|nice|got\\s+it|i\\s+see|true|exactly|interesting|good|great|fine|not\\s+bad|makes\\s+sense"
  const SOUND_RE = new RegExp(`^\\W*(?:(?:${SOUNDS})\\b[\\s,.!-]*){1,6}$`, 'i')
  const NOD_RE = new RegExp(`^\\W*(?:(?:${NODS}|${SOUNDS})\\b[\\s,.!-]*){1,6}$`, 'i')
  const ASKED_RE = /\?[^\w?]*$|\b(?:say yes|approve|confirm|go ahead)\b/i
  const justListening = (text, lastReply = '') => {
    const said = String(text || '').trim()
    if (!said || SOUND_RE.test(said)) return true
    return NOD_RE.test(said) && !ASKED_RE.test(String(lastReply).replace(/<!--[\s\S]*?-->/g, '').trim())
  }
  window.lunaJustListening = justListening
  let lastReply = ''

  // "Put yourself in wake up mode" / "turn off wake up mode": the same switch as the double-tap. → true | false | null
  const WAKE_NAME = '(?:(?:(?:wake|make)[\\s-]*(?:up|word)?|purple)[\\s-]+mode|wake[\\s-]*word|wake[\\s-]*up[\\s-]+more)'   // "makeup mode": as the microphone hears it
  const POLITE = "^\\W*(?:(?:ok|okay|please|now|and|so|hey|luna)[\\s,]+)*(?:(?:can|could|will|would)\\s+(?:you|u)\\s+)?(?:please\\s+)?"
  const WAKE_END = '(?:\\s+(?:please|now|again|luna))*\\W*$'
  const WAKE_OFF_RE = new RegExp(`${POLITE}(?:(?:exit|leave|stop|end|disable|cancel)\\s+(?:the\\s+|your\\s+)?${WAKE_NAME}`
    + `|(?:turn|switch)\\s+off\\s+(?:the\\s+|your\\s+)?${WAKE_NAME}|(?:(?:turn|switch)\\s+)?(?:the\\s+|your\\s+)?${WAKE_NAME}\\s+off`
    + `|(?:get|come|go)\\s+out\\s+of\\s+(?:the\\s+)?${WAKE_NAME}|(?:hear|listen\\s+to)\\s+everything`
    + `|(?:(?:go|switch|turn|make|get|put|set|change)\\s+)?(?:(?:it|you|(?:yo)?ur\\s*self)\\s+)?(?:back\\s+)?(?:(?:in\\s*to|to|in|on)\\s+)?(?:the\\s+|your\\s+)?always[\\s-]+listening(?:\\s+mode)?)${WAKE_END}`, 'i')
  const WAKE_ON_RE = new RegExp(`${POLITE}(?:(?:(?:put|for|set|switch|turn|get|go|change|start|enter|activate|enable|use|be)\\s+`
    + `(?:(?:(?:yo)?ur\\s*self|you)\\s+)?(?:back\\s+)?(?:(?:in\\s*to|in|to|on)\\s+)?(?:the\\s+|a\\s+|ur\\s+|your\\s+)?)?${WAKE_NAME}(?:\\s+on)?`
    + `|only\\s+(?:listen|hear|answer|respond)(?:\\s+(?:to\\s+)?me)?\\s+(?:when|if|after)\\s+i\\s+(?:say|call)\\s+(?:luna|(?:yo)?ur\\s+name))${WAKE_END}`, 'i')
  const wakeSaid = text => WAKE_OFF_RE.test(text) ? false : WAKE_ON_RE.test(text) ? true : null
  // Also when it comes in two sentences: "Make it back to always listening. Turn off the wake up mode."
  const wakeCommand = text => text.length > 120 ? null : wakeSaid(text) ?? text.split(/[.?!]+\s+/).map(wakeSaid).findLast(v => v !== null) ?? null
  // Does it and returns what to answer, or '' when the words aren't this command. The chat page (app.js) uses it too.
  // set: what flips the switch, on a page with its own (vision.js).
  function runWakeCommand(text, set = setWake) {
    const on = wakeCommand(String(text || '').trim())
    if (on === null) return ''
    set(on)
    return on ? 'Okay. I’ll only listen when you say my name first.' : 'Okay. I’m listening to everything again.'
  }
  window.lunaWakeCommand = runWakeCommand
  // "Switch to vision mode": Visual intelligence (vision.js) takes over from this screen, and closing it comes back here.
  const LIVE_OFF_RE = new RegExp(`${POLITE}(?:stop|close|turn\\s+off|switch\\s+off|end|hide|exit|pause|shut)(?:\\s+(?:it|this|that|the|live|news|tv|stream|video|channel|off|down|playing))*${WAKE_END}`, 'i')
  const VISION_RE = new RegExp(`${POLITE}(?:(?:switch|go|change|turn|open|start|enter|launch|activate|show(?:\\s+me)?|put|set|get)\\s+`
    + `(?:(?:(?:yo)?ur\\s*self|you)\\s+)?(?:(?:in\\s*to|in|to|on)\\s+)?(?:the\\s+|ur\\s+|your\\s+)?)?`
    + `(?:(?:vision|visual|camera)\\s+mode|visual\\s+intelligence)(?:\\s+on)?${WAKE_END}|${POLITE}(?:switch|change|go)\\s+(?:in)?to\\s+visuals?${WAKE_END}`, 'i')
  function runVisionCommand(text) {
    text = text.replace(/^\W*(?:no\W+)?i\s+mean[t]?\s+(?:to\s+say\s+)?(?:like\s+)?/i, '')       // "No, I meant to say like switch to …"
    if (!window.lunaOpenVision || text.length > 90 || !VISION_RE.test(text)) return false
    closeVoiceOnly()
    window.lunaOpenVision({ onClose: openVoiceOnly })
    return true
  }

  const flagsEl = document.createElement('p')
  flagsEl.className = 'vo-flags'
  flagsEl.setAttribute('aria-live', 'polite')
  statusEl.after(flagsEl)
  let flashTimer = 0

  function renderFlags(flash) {
    root.dataset.muted = mutedOn() ? '1' : '0'
    root.dataset.wake = wakeOn() ? '1' : '0'
    clearTimeout(flashTimer)
    if (flash) {
      flagsEl.textContent = flash
      flagsEl.classList.add('is-flash')
      flashTimer = setTimeout(() => { flagsEl.classList.remove('is-flash'); renderFlags() }, 1600)
      return
    }
    const parts = []
    if (liveOn() && !mutedOn()) parts.push('Live news is on · say “Luna …”')
    else if (mutedOn()) parts.push('Muted · tap the orb to unmute')
    else if (wakeOn()) parts.push('Wake word on · say “Luna …”')
    flagsEl.textContent = parts.join('')
  }

  function setPhase(phase) {
    root.dataset.phase = phase
    statusEl.textContent = (phase === 'listening' && mutedOn()) ? 'Muted' : (LABELS[phase] || '')
  }

  function buzz(ms) { try { navigator.vibrate?.(ms) } catch { /* no haptics */ } }

  function setWake(on) {
    localStorage.setItem(WAKE_KEY, on ? '1' : '0')
    buzz(on ? [20, 60, 20] : 20)
    renderFlags(on ? 'Wake word on — say “Luna …”' : 'Wake word off — Luna hears everything')
  }

  function setMuted(on) {
    sessionStorage.setItem(MUTE_KEY, on ? '1' : '0')
    window.lunaVoice?.setMuted?.(on)
    buzz(on ? 60 : [20, 40, 20])
    if (root.dataset.phase === 'listening') setPhase('listening')
    renderFlags(on ? 'Muted' : 'Unmuted')
  }

  // ── Chat box: pull the orb down to type instead of talking; pull it up, Back or Esc closes it ──
  let pulledAt = 0
  const chat = document.createElement('form')
  chat.className = 'jx-composer vo-chat'
  chat.autocomplete = 'off'
  chat.hidden = true
  chat.innerHTML = `<textarea rows="1" placeholder="Message Luna" aria-label="Message Luna"></textarea>
    <button class="jx-send" type="submit" aria-label="Send" disabled><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 19V5M5.5 11.5 12 5l6.5 6.5"/></svg></button>`
  root.append(chat)
  const chatInput = chat.querySelector('textarea')
  const chatSend = chat.querySelector('.jx-send')
  const coarse = window.matchMedia?.('(pointer: coarse)').matches
  const chatOpen = () => !chat.hidden
  function fitChat() {
    chatInput.style.height = 'auto'
    chatInput.style.height = `${Math.min(chatInput.scrollHeight, 120)}px`
    chatSend.disabled = !chatInput.value.trim()
  }
  function setChat(on) {
    chat.hidden = !on
    root.classList.toggle('vo-chat-open', on)
    buzz(20)
    if (on) { fitChat(); chatInput.focus() } else chatInput.blur()
  }
  function showPart(part) {
    reply += (reply ? '\n\n' : '') + part
    const widget = window.lunaWidgets?.fromReply(reply).kind || ''
    if (widget || !keepsPanel()) showWidget(reply)      // live news plays on, and a page stays open, while she answers
    const spoken = reply.match(/<!--luna-speak:([\s\S]*?)-->/)
    let shown = reply
    if (spoken) { try { shown = String(JSON.parse(spoken[1])) } catch { /* keep the text */ } }
    // These widgets already show what she says out loud.
    if (['devices', 'live', 'news', 'page'].includes(widget)) shown = ''
    window.lunaShowReply(replyEl, shown)
    root.classList.toggle('has-long', replyEl.children.length > 2)      // the orb makes room, as it does for a widget
  }
  function showError(error) {
    if (!reply) replyEl.textContent = error?.message || 'Luna couldn’t answer that.'
  }
  function showHeard(text) {
    heardEl.textContent = text
    if (!keepsPanel()) showWidget('')
    reply = ''
    replyEl.textContent = ''
    root.classList.remove('has-long')
  }
  // Returns false when Luna can't take the message now, so it stays in the box.
  function sendTyped(text) {
    if (window.lunaVoice?.active()) return window.lunaVoice.send(text)
    if (runVisionCommand(text)) return true
    const done = runWakeCommand(text)
    if (done) { showHeard(text); replyEl.textContent = done; return true }
    // No microphone (none, or not allowed): typing still works, the reply shows as text.
    if (!window.lunaChat || window.lunaChat.isBusy()) return false
    showHeard(text)
    setPhase('thinking')
    window.lunaChat.send(text, { onPart: showPart }).catch(showError).then(() => {
      if (!open) micOff(idleNote)
    })
    return true
  }
  chatInput.addEventListener('input', fitChat)
  chatInput.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey && !coarse && !event.isComposing) { event.preventDefault(); chat.requestSubmit() }
  })
  chat.addEventListener('submit', event => {
    event.preventDefault()
    const text = chatInput.value.trim()
    if (!text || !sendTyped(text)) return
    chatInput.value = ''
    fitChat()
    if (!coarse) chatInput.focus()        // on a phone the keyboard goes away, so the reply shows
  })
  // Touches and clicks in the box are not swipes, and not "tap to retry the microphone".
  for (const type of ['touchstart', 'pointerdown', 'click']) chat.addEventListener(type, event => event.stopPropagation(), { passive: true })
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || root.hidden || !chatOpen()) return
    event.preventDefault()
    event.stopImmediatePropagation()
    setChat(false)
  }, true)
  // iPad/iPhone: the keyboard covers the page instead of shrinking it, and iOS may also slide the page up (which
  // fires scroll, not resize). Measured from where this screen really ends, so the box always sits above the keyboard.
  function fitKeyboard() {
    const view = window.visualViewport
    if (!view || root.hidden) return
    if (chatOpen() && view.offsetTop > 0) window.scrollTo(0, 0)
    const covered = view.scale > 1.01 ? 0 : root.getBoundingClientRect().bottom - view.offsetTop - view.height
    root.style.setProperty('--kb', `${Math.max(0, Math.round(covered))}px`)
  }
  for (const type of ['resize', 'scroll']) window.visualViewport?.addEventListener(type, fitKeyboard)
  // iOS reports the size only once the keyboard has finished sliding: look again while it does.
  for (const type of ['focus', 'blur']) chatInput.addEventListener(type, () => { for (const ms of [50, 300, 700]) setTimeout(fitKeyboard, ms) })

  const stage = root.querySelector('.vo-stage')
  if (stage) {
    // Double-tap: the second touch lands within DOUBLE_MS of the first lifting off.
    const HOLD_MS = 550, DOUBLE_MS = 400, PULL_PX = 70
    let pulling = false, pull = 0
    let holdTimer = 0, held = false, lastUp = 0, second = false, downAt = null, moved = false
    stage.addEventListener('pointerdown', event => {
      if (root.dataset.phase === 'scanning') return
      held = false
      moved = false
      second = Date.now() - lastUp < DOUBLE_MS
      downAt = { x: event.clientX, y: event.clientY }
      clearTimeout(holdTimer)
      // Muting waits for the finger to lift, so hold-then-pull opens the chat box without muting.
      holdTimer = setTimeout(() => { held = true; buzz(15); renderFlags(`Let go to ${mutedOn() ? 'unmute' : 'mute'} · pull down to type`) }, HOLD_MS)
      stage.setPointerCapture?.(event.pointerId)
    })
    const cancelHold = () => clearTimeout(holdTimer)
    stage.addEventListener('pointermove', event => {
      if (!downAt) return
      const dx = event.clientX - downAt.x, dy = event.clientY - downAt.y
      if (!moved && Math.hypot(dx, dy) > 18) {
        moved = true
        cancelHold()
        // Down opens the chat box, up closes it; sideways belongs to the pages (orb-pages.js).
        pulling = (chatOpen() ? dy < 0 : dy > 0) && Math.abs(dy) > Math.abs(dx) * 1.2
        root.classList.toggle('vo-pulling', pulling)
      }
      if (!pulling) return
      pull = chatOpen() ? Math.min(0, dy) : Math.max(0, dy)
      const eased = Math.sign(pull) * 150 * (1 - Math.exp(-Math.abs(pull) / 150))   // gets heavier the further it goes
      root.style.setProperty('--vo-pull', `${eased.toFixed(1)}px`)
    })
    const endPull = () => {
      pulling = false
      pull = 0
      root.classList.remove('vo-pulling')
      root.style.removeProperty('--vo-pull')
    }
    stage.addEventListener('pointerleave', cancelHold)
    stage.addEventListener('pointercancel', () => { cancelHold(); downAt = null; held = false; endPull(); renderFlags() })
    stage.addEventListener('pointerup', () => {
      cancelHold()
      downAt = null
      if (pulling) {
        const far = Math.abs(pull) > PULL_PX
        pulledAt = Date.now()
        endPull()
        renderFlags()
        if (far) setChat(!chatOpen())
      } else if (held && !moved) setMuted(!mutedOn())
      else if (held) renderFlags()
      // A swipe (to the pages either side) is not a tap.
      if (held || moved || root.dataset.phase === 'scanning') { lastUp = 0; second = false; return }
      if (second) { second = false; lastUp = 0; tapUntil = 0; setWake(!wakeOn()) }
      else { lastUp = Date.now(); tapToTalk() }
    })
    stage.addEventListener('contextmenu', event => event.preventDefault())
  }

  // ── Speaking a short prompt during a scan (the engine isn't talking then) ──
  async function say(text) {
    try {
      const response = await fetch(`${API}/api/voice/speak`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }),
      })
      if (!response.ok) return
      const audio = new Audio(URL.createObjectURL(await response.blob()))
      await new Promise(resolve => { audio.onended = audio.onerror = resolve; audio.play().catch(resolve) })
    } catch { /* a silent prompt is fine */ }
  }
  window.lunaSay = say

  // ── Camera ──
  function liveCameraPossible() {
    return Boolean(navigator.mediaDevices?.getUserMedia) && (window.isSecureContext || location.hostname === 'localhost')
  }

  async function startCamera() {
    camera = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } },
    })
    video.srcObject = camera
    video.hidden = false
    frame.hidden = false
    await video.play().catch(() => {})
  }

  function stopCamera() {
    camera?.getTracks().forEach(track => track.stop())
    camera = null
    video.srcObject = null
    video.hidden = true
    frame.hidden = true
    shotBtn.hidden = true
    photoLabel.hidden = true
    countEl.textContent = ''
  }

  function grabFrame() {
    const canvas = document.createElement('canvas')
    canvas.width = video.videoWidth
    canvas.height = video.videoHeight
    canvas.getContext('2d').drawImage(video, 0, 0)
    return new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.92))
  }

  // Wait until the picture holds still (the item is in view and steady), then take it.
  function autoCapture() {
    return new Promise(resolve => {
      const probe = document.createElement('canvas')
      probe.width = 64
      probe.height = 48
      const ctx = probe.getContext('2d', { willReadFrequently: true })
      let previous = null
      let still = 0
      const started = Date.now()
      const tick = async () => {
        if (!scan || !camera) return resolve(null)
        const elapsed = Date.now() - started
        if (video.videoWidth) {
          ctx.drawImage(video, 0, 0, 64, 48)
          const pixels = ctx.getImageData(0, 0, 64, 48).data
          // Detail: a blank frame (camera still starting, lens covered) is "still" too, so it must not count.
          let sum = 0, sumSq = 0
          for (let i = 0; i < pixels.length; i += 4) { sum += pixels[i + 1]; sumSq += pixels[i + 1] * pixels[i + 1] }
          const n = 64 * 48
          const detailed = Math.sqrt(Math.max(0, sumSq / n - (sum / n) ** 2)) > 14
          if (previous) {
            let diff = 0
            for (let i = 0; i < pixels.length; i += 4) diff += Math.abs(pixels[i + 1] - previous[i + 1])
            still = detailed && diff / n < 4 ? still + 1 : 0
          }
          previous = pixels
          const ready = elapsed > MIN_SCAN_MS && still >= STEADY_FRAMES
          countEl.textContent = !detailed ? 'Point the camera at it…' : elapsed > MIN_SCAN_MS ? (still ? 'Hold…' : 'Steady…') : ''
          if (ready || elapsed > MAX_SCAN_MS) return resolve(await grabFrame())
        }
        scan.timer = setTimeout(tick, 200)
      }
      tick()
    })
  }

  function photoFromCameraApp() {
    // Plain http on a phone: the browser won't stream the camera, but the camera app works.
    photoLabel.hidden = false
    return new Promise(resolve => {
      photoInput.value = ''
      photoInput.onchange = () => resolve(photoInput.files?.[0] || null)
      scan.timer = setTimeout(() => resolve(null), 60000)
    })
  }

  async function upload(blob, request) {
    const form = new FormData()
    form.append('file', blob, `scan-${Date.now()}.jpg`)
    form.append('for_request', request)   // lets the server skip the slow photo description when it reads the scan itself
    if (typeof activeConversationId === 'number') form.append('conversation_id', String(activeConversationId))
    const response = await fetch(`${API}/api/files`, { method: 'POST', body: form })
    const data = await response.json().catch(() => null)
    if (!response.ok || !data?.id || data.status === 'error') throw new Error(data?.error || data?.detail || 'Upload failed')
    return data
  }

  async function takeScan() {
    setPhase('scanning')
    let blob = null
    scan = { timer: 0 }
    try {
      if (liveCameraPossible()) {
        try {
          await startCamera()
          shotBtn.hidden = false
          say('Hold it steady.')
          blob = await Promise.race([autoCapture(), new Promise(resolve => { scan.manual = resolve })])
        } catch (error) {
          console.warn('Live camera unavailable, using the camera app', error)
          stopCamera()
          say('Tap take photo.')
          blob = await photoFromCameraApp()
        }
      } else {
        say('Tap take photo.')
        blob = await photoFromCameraApp()
      }
    } finally {
      clearTimeout(scan?.timer)
      scan = null
      stopCamera()
    }
    return blob
  }

  shotBtn.addEventListener('click', async () => {
    if (scan?.manual && camera) scan.manual(await grabFrame())
  })

  // ── Engine hooks ──
  async function beforeSend(text, { typed = false } = {}) {
    // Cooking: "next step", "go back", "start the timer" are handled on the page at once,
    // with or without the wake word (orb-pages.js).
    if (window.lunaOrbCommand?.(stripWake(text))) return null
    if (!typed && !forLuna(text)) {
      renderFlags('Not for me — start with “Luna”')
      return null
    }
    if (!typed && !tapped() && justListening(text, lastReply)) return null
    tapUntil = 0
    if (!typed) text = stripWake(text)
    if (liveOn() && LIVE_OFF_RE.test(text)) { closePanel(); reply = ''; replyEl.textContent = 'Live news is off.'; return null }
    const panel = runPanelCommand(text)
    if (panel) return panel.text ? panel : null
    if (runVisionCommand(text)) return null
    const switched = runWakeCommand(text)
    if (switched) {
      replyEl.textContent = switched
      setPhase('speaking')
      await say(switched)                  // said before listening starts again, so she doesn't hear herself
      return null
    }
    if (!SCAN_RE.test(text)) return { text: text + onScreen() }
    const blob = await takeScan()
    if (!open) return null
    if (!blob) {
      replyEl.textContent = 'No photo taken, so I skipped that.'
      say('No photo, so I skipped that.')
      return null
    }
    setPhase('thinking')
    statusEl.textContent = 'Reading the photo…'
    try {
      const file = await upload(blob, text)
      return { text, files: [file] }
    } catch (error) {
      replyEl.textContent = `Couldn't send the photo: ${error.message}`
      say("I couldn't send the photo.")
      return null
    }
  }

  // Widgets that ride along in a reply are drawn above the reply text, or beside the orb.
  const widgetEl = document.createElement('div')
  widgetEl.className = 'vo-widget'
  replyEl.before(widgetEl)
  // Big ones get the side panel: the orb moves left (on a phone, small at the top) and they fill the rest.
  // Weather, music and reminders are small and stay under the orb.
  const LARGE = new Set(['news', 'live', 'page', 'map', 'prices', 'cards', 'devices', 'agenda', 'meeting'])
  // These stay while you keep talking about them; a new widget, the ×, or "close it" replaces them.
  const STAYS = new Set(['news', 'page', 'map', 'prices', 'cards'])
  const CLOSE = '<button type="button" class="vo-side-close" data-vo="close" aria-label="Close"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg></button>'
  let news = null                  // { data, index, all }: the news she's going through, one story at a time
  const keepsPanel = () => liveOn() || (STAYS.has(widgetEl.dataset.kind) && Boolean(widgetEl.innerHTML))
  function draw(html, kind, src) {
    widgetEl.dataset.src = html ? src : ''
    widgetEl.dataset.kind = html ? kind : ''
    const side = Boolean(html) && LARGE.has(kind)
    widgetEl.innerHTML = html + (side ? CLOSE : '')
    if (html) window.lunaWidgets?.mount(widgetEl)
    widgetEl.scrollTop = 0
    root.classList.toggle('has-widget', Boolean(html))
    root.classList.toggle('has-side', side)
  }
  function showWidget(markdown) {
    // Any reply widget (weather, news, agenda, reminders, music, map, meeting, prices, product cards, a web page).
    const found = window.lunaWidgets?.fromReply(markdown, { max: 10 }) || { html: '', src: '' }
    if (found.src && found.src === widgetEl.dataset.src) return     // already drawn (and maybe live since)
    if (found.kind !== 'page') news = null                          // a story being read can go back to the news
    if (found.kind === 'news' && found.data.stories?.some(s => s.say)) {
      news = { data: found.data, src: found.src, index: 0, all: false }
      return showStory(0)
    }
    draw(found.html + (found.kind === 'page' && news ? '<button type="button" class="vo-back-news" data-vo="back">Back to the news</button>' : ''), found.kind || '', found.src)
  }

  // ── The news, story by story: the panel shows the one she's on ──
  function showStory(index) {
    if (!news?.data.stories[index]) return
    news.index = index
    news.all = false
    draw(window.renderNewsStory(news.data, index), 'news', news.src)
  }
  function showAllNews() {
    if (!news) return
    news.all = true
    draw(window.renderNews(news.data, { max: news.data.stories.length }), 'news', news.src)
  }
  const storySteps = from => [...news.data.stories.slice(from).map((s, i) => ({ text: s.say || s.title, step: from + i })),
    { text: news.data.end || '', step: 'end' }].filter(s => s.text)
  function speechSteps(part) {
    const found = String(part).includes('<!--luna-news:') ? window.lunaWidgets?.fromReply(part) : null
    if (found?.kind !== 'news' || !news || news.src !== found.src) return null
    return [{ text: found.data.lead || '', step: 0 }, ...storySteps(0)].filter(s => s.text)
  }
  function onSpeak(step) {
    if (!news || widgetEl.dataset.kind !== 'news') return
    if (step === 'end') showAllNews()
    else if (news.all || news.index !== step) showStory(step)
  }
  function tellFrom(index) {
    index = Math.max(0, Math.min(news.data.stories.length - 1, index))
    replyEl.textContent = ''
    showStory(index)
    window.lunaVoice?.tell?.(storySteps(index))
  }
  // A story tapped in the list: shown big and read out. False when it isn't one of these (it opens in the browser).
  window.lunaVoiceStory = href => {
    const index = news ? news.data.stories.findIndex(s => s.link === href) : -1
    if (index < 0 || !open) return false
    tellFrom(index)
    return true
  }
  const readIt = () => ({ text: `Open this story: ${news.data.stories[news.index].link}` })

  // Said while the panel is open: "next", "go back", "show all", "open it", "close it".
  const said = words => new RegExp(`${POLITE}(?:${words})${WAKE_END}`, 'i')
  const NEXT_RE = said('(?:go\\s+to\\s+(?:the\\s+)?)?next(?:\\s+(?:one|story|news))?|skip(?:\\s+(?:this|it|that))?(?:\\s+(?:one|story))?|continue|go\\s+on|carry\\s+on|keep\\s+going|resume|move\\s+on')
  const PREV_RE = said('(?:go\\s+)?back|(?:go\\s+(?:back\\s+)?to\\s+(?:the\\s+)?)?(?:previous|last)(?:\\s+(?:one|story))?')
  const AGAIN_RE = said('repeat(?:\\s+(?:that|it|this))?|(?:say|read)\\s+(?:that|it|this)\\s+again')
  const ALL_RE = said('(?:show|see|list)(?:\\s+me)?\\s+(?:them\\s+)?all(?:\\s+(?:of\\s+(?:them|it)|the\\s+(?:news|stories|headlines)|stories))?|(?:show|go)(?:\\s+me)?(?:\\s+back)?(?:\\s+to)?\\s+the\\s+(?:list|headlines)')
  const READ_RE = said('(?:open|read|show)(?:\\s+me)?\\s+(?:it|this|that|(?:this|that|the)\\s+(?:one|story|article|page|full\\s+(?:story|article)))|(?:tell\\s+me|read|show(?:\\s+me)?)\\s+more(?:\\s+(?:about|on)\\s+(?:it|this|that)(?:\\s+(?:one|story))?)?')
  const BACK_RE = said('(?:go\\s+)?back(?:\\s+to\\s+(?:the\\s+)?(?:news|stories|list|headlines))?')
  const CLOSE_RE = said('(?:close|hide|dismiss|exit|clear|remove|get\\s+rid\\s+of)\\s+(?:it|this|that|(?:the\\s+|this\\s+|that\\s+)?(?:page|panel|widget|window|news|article|story|map|site|website))')
  // → null (not a command), {} (done here), or { text } to send instead.
  function runPanelCommand(text) {
    if (!root.classList.contains('has-side') || text.length > 80) return null
    if (CLOSE_RE.test(text)) { closePanel(); return {} }
    const kind = widgetEl.dataset.kind
    if (kind === 'page' && news && BACK_RE.test(text)) { backToNews(); return {} }
    if (kind !== 'news' || !news) return null
    if (ALL_RE.test(text)) { showAllNews(); return {} }
    if (news.all) return null
    if (NEXT_RE.test(text) && news.index < news.data.stories.length - 1) { tellLater(news.index + 1); return {} }
    if (PREV_RE.test(text)) { tellLater(news.index - 1); return {} }
    if (AGAIN_RE.test(text)) { tellLater(news.index); return {} }
    return READ_RE.test(text) ? readIt() : null
  }
  // After a spoken command the engine goes back to listening first; then she carries on.
  const tellLater = index => setTimeout(() => { if (news && open) tellFrom(index) }, 0)
  function closePanel() {
    news = null
    draw('', '', '')
  }
  function backToNews() {
    replyEl.textContent = ''
    if (news.all) showAllNews(); else showStory(news.index)
  }
  // What "this" means in a question about the story on screen. For the model only (app_context.py MARKERS).
  function onScreen() {
    if (widgetEl.dataset.kind !== 'news' || !news || news.all) return ''
    const s = news.data.stories[news.index]
    return `\n\n[On screen in voice mode: the news story “${s.title}” (${s.source || 'news'}, ${s.link}).${s.summary ? ` Summary: ${s.summary}` : ''}]`
  }
  widgetEl.addEventListener('click', event => {
    const act = event.target.closest?.('[data-vo]')?.dataset.vo
    if (!act) return
    event.stopPropagation()
    if (act === 'close') { window.lunaVoice?.interrupt(); closePanel() }
    else if (act === 'back') { window.lunaVoice?.interrupt(); backToNews() }
    else if (!news) return
    else if (act === 'all') { window.lunaVoice?.interrupt(); showAllNews() }
    else if (act === 'next') tellFrom(news.index + 1)
    else if (act === 'prev') tellFrom(news.index - 1)
    else if (act === 'read') sendTyped(readIt().text)
  })

  function plain(markdown) {
    return String(markdown).replace(/<!--[\s\S]*?-->/g, '').replace(/[*_#`>]+/g, '').replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').trim()
  }

  function micOff(note) {
    open = false
    idleNote = note
    root.dataset.phase = 'error'          // a tap anywhere starts it (below)
    statusEl.textContent = note
  }

  // Whether starting the microphone would go through without the browser asking.
  async function micAllowed() {
    if (window.electronAPI?.isElectron !== false || window.electronAPI.isPhoneApp || /; wv\)/.test(navigator.userAgent)) return true    // the desktop and phone apps
    try { return (await navigator.permissions.query({ name: 'microphone' })).state === 'granted' } catch { return false }
  }

  // landing: Luna was just opened. The screen shows, but the browser's microphone question waits for a tap.
  async function openVoiceOnly({ landing = false } = {}) {
    if (open) return
    const mine = ++opening
    open = true
    root.hidden = false
    document.body.classList.add('voice-only-open')
    heardEl.textContent = ''
    replyEl.textContent = ''
    renderFlags()
    if (!window.lunaVoice) { micOff(window.isSecureContext ? NO_MIC : NO_HTTPS); return }
    if (landing && (window.lunaVoice.needsTap || !(await micAllowed()))) { if (mine === opening && open) micOff(TAP_TO_TALK); return }
    if (mine !== opening || !open) return
    setPhase('thinking')
    statusEl.textContent = 'Starting the microphone…'
    const started = await window.lunaVoice.start({
      onPhase: phase => { if (!scan) setPhase(phase) },
      onHeard: (text, { typed = false } = {}) => {
        if (reply) lastReply = reply
        if (!typed && !tapped() && justListening(text, lastReply)) return      // what's on screen stays
        if (typed || forLuna(text)) showHeard(typed ? text : stripWake(text))
      },
      onReplyPart: showPart,
      speechSteps,
      onSpeak,
      onError: showError,
      beforeSend,
      maxTurnMs: () => (liveOn() ? 12000 : 0),      // a stream never goes quiet by itself
      onSpeechError: () => {
        if (!root.querySelector('.vo-mute-note')) {
          const note = document.createElement('p')
          note.className = 'vo-hint vo-mute-note'
          note.textContent = 'Luna can’t speak right now (check Settings → Voice), so replies show as text. Keep talking.'
          replyEl.after(note)
        }
      },
      onNeedTap: waiting => {
        // Safari plays sound only after a tap; voice mode can start without one.
        root.querySelector('.vo-tap-note')?.remove()
        if (!waiting) return
        const note = document.createElement('p')
        note.className = 'vo-hint vo-tap-note'
        note.textContent = 'Tap anywhere to hear Luna'
        replyEl.after(note)
      },
      onMicSilent: silent => {
        root.querySelector('.vo-mic-note')?.remove()
        if (!silent) return
        const note = document.createElement('p')
        note.className = 'vo-hint vo-mic-note'
        note.textContent = 'I can’t hear anything from the microphone. Tap here, and close any other tab or app that’s using it.'
        replyEl.after(note)
      },
      onExit: () => { if (mine === opening) closeVoiceOnly(true) },
    })
    if (mine !== opening || !open) {         // left (or reopened) while the browser was still asking
      if (started) window.lunaVoice.stop()
      return
    }
    if (!started) { micOff(NO_MIC); return }
    if (mutedOn()) window.lunaVoice.setMuted(true)
    if (localStorage.getItem(HINT_KEY) !== '1') {
      localStorage.setItem(HINT_KEY, '1')
      renderFlags('Orb: double-tap for wake word · hold to mute · pull down to type')
    } else {
      renderFlags()
    }
  }

  function closeVoiceOnly(fromEngine = false) {
    if (scan?.manual) scan.manual(null)
    stopCamera()
    if (!fromEngine && open && window.lunaVoice?.active()) window.lunaVoice.stop()
    open = false
    opening++
    if (chatOpen()) setChat(false)
    if (widgetEl.dataset.kind === 'live') closePanel()
    root.hidden = true
    root.querySelector('.vo-mute-note')?.remove()
    root.querySelector('.vo-tap-note')?.remove()
    root.querySelector('.vo-mic-note')?.remove()
    document.body.classList.remove('voice-only-open')
  }

  window.lunaLeaveVoice = () => closeVoiceOnly()     // the side bar (side-rail.js) opening another page
  window.lunaOpenVoiceOnly = openVoiceOnly
  // Leave voice mode without an on-screen button: Esc (desktop), Back (Luna phone app).
  window.lunaCloseVoiceOnly = () => {
    if (chatOpen()) { setChat(false); return true }
    if (!open) return false
    closeVoiceOnly()
    return true
  }

  // Microphone didn't start: tap anywhere to try again.
  root.addEventListener('click', () => { if (root.dataset.phase === 'error' && Date.now() - pulledAt > 500) openVoiceOnly() })

  // Voice is the landing page: on screen from the first moment, listening once Luna has loaded. A refresh in
  // Visual intelligence goes back there instead (vision.js), and closing it comes here.
  const reopening = (() => { try { const p = sessionStorage.getItem('luna.page'); return !!p && p !== 'voice' && p !== 'vision' } catch { return false } })()
if (!sessionStorage.getItem('luna.vision.open') && !reopening && new URLSearchParams(location.search).get('view') !== 'apps') {
    root.hidden = true
    const before = opening
    // A new installation needs a model before it can answer. Let setup decide
    // whether to show the voice landing page, rather than covering its settings.
    window.addEventListener('luna:setup-checked', event => {
      if (!event.detail?.ready || opening !== before) return
      root.hidden = false
      document.body.classList.add('voice-only-open')
      setTimeout(() => { if (opening === before && !root.hidden) openVoiceOnly({ landing: true }) }, 400)
    }, { once: true })
  }
})()
