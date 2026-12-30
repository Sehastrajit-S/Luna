/**
 * Voice input for the chat box (local, open-source speech-to-text).
 *
 * Click the mic to start, click again to stop — or hold it (or hold Alt+L
 * anywhere in the window) and release. The
 * audio is recorded here (WebM/Opus), transcribed by the backend's local
 * Whisper model, and the text is placed in the message box to review/send.
 * Esc cancels a recording. The microphone is released as soon as it stops.
 *
 * Voice mode (the button beside the mic) is a hands-free spoken conversation:
 * see the section at the bottom of this file.
 */
'use strict'

;(function () {
  const API = window.electronAPI?.apiBase || 'http://127.0.0.1:8899'
  const HOLD_MS = 350                 // press longer than this = push-to-talk
  const MAX_RECORDING_MS = 5 * 60 * 1000

  const micBtn = document.getElementById('mic-btn')
  const input = document.querySelector('.composer-input')
  const voiceBtn = document.getElementById('voice-mode-btn')
  if (!micBtn || !input || !navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
    voiceBtn?.remove()
    return
  }
  const composerBar = micBtn.closest('.composer-bar')
  const wave = document.getElementById('voice-wave')
  const waveBars = wave?.querySelector('.voice-wave-bars')
  const waveTime = wave?.querySelector('.voice-wave-time')

  // ── Live waveform ──────────────────────────────────────────────────────────
  // Black/charcoal rounded bars, mirrored around the center: low (voice)
  // frequencies in the middle, higher ones toward the edges, so the shape
  // peaks centrally and tapers out — driven by the real microphone signal.
  const BAR_COUNT = 45
  const MIN_H = 3
  const MAX_H = 30
  const bars = []
  const levels = new Float32Array(BAR_COUNT)
  const texture = Array.from({ length: BAR_COUNT }, (_, i) => 0.78 + 0.22 * Math.abs(Math.sin(i * 12.9898) * 43758.5453 % 1))
  const envelope = Array.from({ length: BAR_COUNT }, (_, i) => {
    const x = Math.abs(i - (BAR_COUNT - 1) / 2) / ((BAR_COUNT - 1) / 2)
    return 0.18 + 0.82 * Math.pow(Math.cos(x * Math.PI / 2), 1.4)
  })
  let audioCtx = null
  let analyser = null
  let outputAnalyser = null           // voice mode: Luna's own voice drives the bars while she speaks
  let waveFrozen = false              // hold the resting silhouette (transcribing / thinking)
  let freq = null
  let rafId = 0

  if (waveBars) {
    for (let i = 0; i < BAR_COUNT; i++) {
      const bar = document.createElement('span')
      bar.className = 'voice-wave-bar' + (i % 3 === 1 ? ' is-charcoal' : '')
      bar.style.setProperty('--i', String(Math.abs(i - (BAR_COUNT - 1) / 2)))
      waveBars.append(bar)
      bars.push(bar)
    }
  }

  // ready: a sound engine already made inside the tap, which is when an iPad lets one run.
  const newSound = () => { try { const ctx = new (window.AudioContext || window.webkitAudioContext)(); ctx.resume().catch(() => {}); return ctx } catch { return null } }

  function startWaveform(mediaStream, ready = null) {
    if (!bars.length) { ready?.close().catch(() => {}); return }
    try {
      audioCtx = ready || new (window.AudioContext || window.webkitAudioContext)()
      analyser = audioCtx.createAnalyser()
      analyser.fftSize = 1024
      analyser.smoothingTimeConstant = 0.55
      audioCtx.createMediaStreamSource(mediaStream).connect(analyser)
      freq = new Uint8Array(analyser.frequencyBinCount)
    } catch (error) {
      console.warn('Waveform unavailable', error)
      analyser = null
    }
    levels.fill(0)
    const half = Math.ceil(BAR_COUNT / 2)
    const binHz = (audioCtx?.sampleRate || 48000) / 1024
    const lo = Math.max(1, Math.round(90 / binHz))
    const hi = Math.round(4200 / binHz)
    const render = () => {
      rafId = requestAnimationFrame(render)
      if (waveFrozen) return
      const source = outputAnalyser || analyser
      if (source) source.getByteFrequencyData(freq)
      for (let j = 0; j < half; j++) {
        // Log-spaced speech band: j = 0 is the center bar (lowest band).
        const b0 = Math.round(lo * Math.pow(hi / lo, j / half))
        const b1 = Math.max(b0 + 1, Math.round(lo * Math.pow(hi / lo, (j + 1) / half)))
        let sum = 0
        for (let b = b0; b < b1; b++) sum += source ? freq[b] : 0
        const value = Math.min(1, Math.pow((sum / (b1 - b0)) / 255 * 1.5, 1.25))
        for (const i of [Math.floor((BAR_COUNT - 1) / 2) - j, Math.ceil((BAR_COUNT - 1) / 2) + j]) {
          if (i < 0 || i >= BAR_COUNT) continue
          const target = value * envelope[i] * texture[i]
          levels[i] += (target - levels[i]) * (target > levels[i] ? 0.55 : 0.16)   // fast attack, soft release
          bars[i].style.height = `${(MIN_H + levels[i] * (MAX_H - MIN_H)).toFixed(1)}px`
        }
      }
    }
    render()
  }

  function stopWaveform() {
    cancelAnimationFrame(rafId)
    rafId = 0
    audioCtx?.close().catch(() => {})
    audioCtx = analyser = outputAnalyser = freq = null
    waveFrozen = false
  }

  // Resting silhouette (center-peaked) that ripples while text is prepared.
  function restingBars() {
    bars.forEach((bar, i) => { bar.style.height = `${(MIN_H + envelope[i] * texture[i] * 16).toFixed(1)}px` })
  }

  const defaultPlaceholder = input.placeholder
  let state = 'idle'                  // idle | starting | recording | transcribing
  let recorder = null
  let stream = null
  let chunks = []
  let cancelled = false
  let startedAt = 0
  let timer = null
  let pressTimer = null
  let holdMode = false
  let noticeTimer = null
  let stopRequested = false          // released before the mic finished opening
  let keyHeld = false                // Alt+L push-to-talk in progress

  function setState(next) {
    state = next
    micBtn.classList.toggle('is-recording', next === 'recording')
    micBtn.classList.toggle('is-busy', next === 'starting' || next === 'transcribing')
    micBtn.setAttribute('aria-pressed', String(next === 'recording'))
    // Voice mode: the waveform replaces the text box.
    composerBar?.classList.toggle('is-voice', next === 'recording' || next === 'transcribing')
    wave?.classList.toggle('is-transcribing', next === 'transcribing')
    if (next === 'transcribing') restingBars()
    if (next === 'idle') {
      input.placeholder = defaultPlaceholder
      if (waveTime) waveTime.textContent = ''
    }
  }

  function notice(text) {
    clearTimeout(noticeTimer)
    input.placeholder = text
    noticeTimer = setTimeout(() => { if (state === 'idle') input.placeholder = defaultPlaceholder }, 6000)
  }

  function tick() {
    const secs = Math.floor((Date.now() - startedAt) / 1000)
    if (waveTime) waveTime.textContent = `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}`
    micBtn.title = holdMode ? 'Release to stop' : 'Click to stop · Esc to cancel'
    if (Date.now() - startedAt >= MAX_RECORDING_MS) stop()
  }

  function releaseMic() {
    stopWaveform()
    stream?.getTracks().forEach(track => track.stop())
    stream = null
    micBtn.title = 'Voice input — click to talk, or hold (Alt+L)'
  }

  function openMic() {
    return navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    })
  }

  function micUnavailable(error) {
    const blocked = error?.name === 'NotAllowedError' || error?.name === 'SecurityError'
    notice(blocked
      ? 'Microphone is blocked — allow it in Windows Settings › Privacy › Microphone.'
      : 'No microphone found.')
    console.error('Microphone unavailable', error)
  }

  function recorderMimeType() {
    return MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : ''
  }

  async function transcribeBlob(blob, signal) {
    const form = new FormData()
    form.append('audio', blob, 'dictation.webm')
    const response = await fetch(`${API}/api/voice/transcribe`, { method: 'POST', body: form, signal })
    const data = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(data.error || `Transcription failed (${response.status})`)
    return String(data.text || '').trim()
  }

  function describeError(error) {
    return error.message.includes('fetch') ? 'Couldn’t reach Luna’s backend.' : error.message
  }

  async function start() {
    if (state !== 'idle' || voiceMode) return
    setState('starting')
    cancelled = false
    stopRequested = false
    chunks = []
    try {
      stream = await openMic()
    } catch (error) {
      setState('idle')
      micUnavailable(error)
      return
    }
    const mimeType = recorderMimeType()
    recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
    recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
    recorder.onstop = onRecorderStop
    recorder.start(250)
    startedAt = Date.now()
    setState('recording')
    startWaveform(stream)
    tick()
    timer = setInterval(tick, 500)
    if (stopRequested) stop()
  }

  function stop({ cancel = false } = {}) {
    if (state === 'starting') {
      stopRequested = true       // applied as soon as recording actually begins
      return
    }
    if (state !== 'recording' || !recorder) return
    cancelled = cancel
    clearInterval(timer)
    recorder.stop()
  }

  async function onRecorderStop() {
    releaseMic()
    const blob = new Blob(chunks, { type: recorder?.mimeType || 'audio/webm' })
    recorder = null
    chunks = []
    if (cancelled) {
      setState('idle')
      return
    }
    if (blob.size < 2000 || Date.now() - startedAt < 400) {
      setState('idle')
      notice('Didn’t catch that — hold the mic a little longer.')
      return
    }
    setState('transcribing')
    try {
      const text = await transcribeBlob(blob)
      setState('idle')
      if (!text) {
        notice('Didn’t hear any speech — try again.')
        return
      }
      insertText(text)
    } catch (error) {
      setState('idle')
      notice(describeError(error))
      console.error('Transcription failed', error)
    }
  }

  function insertText(text) {
    const current = input.value
    const needsSpace = current && !/\s$/.test(current)
    input.value = current + (needsSpace ? ' ' : '') + text
    input.focus()
    input.setSelectionRange(input.value.length, input.value.length)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  }

  // Click = toggle; press-and-hold = push-to-talk (release stops).
  micBtn.addEventListener('pointerdown', event => {
    if (event.button !== 0 || voiceMode) return
    if (state === 'recording') return          // the click handler below stops it
    holdMode = false
    clearTimeout(pressTimer)
    pressTimer = setTimeout(() => { holdMode = true }, HOLD_MS)
    start()
  })
  micBtn.addEventListener('pointerup', () => {
    clearTimeout(pressTimer)
    if (holdMode && state === 'recording') stop()
  })
  micBtn.addEventListener('pointerleave', () => {
    clearTimeout(pressTimer)
    if (holdMode && state === 'recording') stop()
  })
  micBtn.addEventListener('click', () => {
    // A click that started the recording (pointerdown) must not immediately stop it.
    if (state === 'recording' && !holdMode && Date.now() - startedAt > HOLD_MS) stop()
  })

  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && state === 'recording') {
      event.preventDefault()
      stop({ cancel: true })
      return
    }
    // Hold Alt+L anywhere in the window to talk; release to stop.
    if (event.altKey && !event.ctrlKey && !event.metaKey && event.code === 'KeyL') {
      event.preventDefault()
      if (event.repeat || keyHeld || state !== 'idle' || voiceMode) return
      keyHeld = true
      holdMode = true
      start()
    }
  })

  function releaseKey() {
    if (!keyHeld) return
    keyHeld = false
    if (state === 'recording' || state === 'starting') stop()
  }

  window.addEventListener('keyup', event => {
    // Letting go of either key ends the recording.
    if (event.code === 'KeyL' || event.key === 'Alt') {
      // Releasing Alt would otherwise focus the window's menu bar.
      if (keyHeld && event.key === 'Alt') event.preventDefault()
      releaseKey()
    }
  })
  // Switching away mid-hold never leaves the mic running.
  window.addEventListener('blur', releaseKey)

  // ── Voice mode (voice-to-voice) ────────────────────────────────────────────
  // Hands-free conversation: Luna listens, detects when you've finished
  // speaking, sends the transcript as a normal chat message, reads the reply
  // aloud as it streams in, then listens again. Talking over Luna interrupts
  // her. Click the button again (or press Esc) to leave voice mode.
  const TICK_MS = 50
  const SPEECH_MIN_MS = 200           // sustained sound before it counts as speech
  // A pause isn't the end: after PAUSE_MS of quiet the text is worked out, but the microphone keeps recording, and
  // speaking again before it's sent carries on the same message. It's never sent before SEND_AFTER_MS of quiet,
  // nor before UNFINISHED_MS when the sentence stops half way ("… and").
  const PAUSE_MS = 1100
  const SEND_AFTER_MS = 2000
  const UNFINISHED_MS = 6500
  const UNFINISHED_RE = /(?:[,\u2026-]|\.\.\.|\b(?:and|or|but|so|because|the|a|an|to|of|with|for|my|your|if|then|than|um+|uh+|er+m?))[\s.]*$/i
  const BARGE_IN_MS = 350             // sustained loud speech that interrupts Luna
  const IDLE_RESTART_MS = 20 * 1000   // drop silent audio instead of growing the buffer
  const MAX_TURN_MS = 4 * 60 * 1000
  const SPEAK_CHUNK_CHARS = 320
  const PHASE_LABELS = { listening: 'Listening', thinking: 'Thinking', speaking: 'Speaking' }

  let voiceMode = null
  // Safari: say up front that this page both listens and speaks, so the iPad doesn't pick a sound mode without one of them.
  const audioSession = type => { try { if (navigator.audioSession) navigator.audioSession.type = type } catch { /* not settable here */ } }
  // An iPad or iPhone ends a microphone that was started without a tap, and a second one ends the first.
  const APPLE_TOUCH = /iPad|iPhone|iPod/.test(navigator.userAgent) || (/Mac/.test(navigator.platform) && navigator.maxTouchPoints > 1)
  let asking = null                   // the microphone question, while the browser is asking it
  let entries = 0

  function micLevel(v) {
    if (!analyser) return 0
    analyser.getFloatTimeDomainData(v.samples)
    let sum = 0
    for (const sample of v.samples) sum += sample * sample
    return Math.sqrt(sum / v.samples.length)
  }

  function setPhase(v, phase) {
    v.phase = phase
    try { v.opts?.onPhase?.(phase) } catch { /* the view's problem, not the conversation's */ }
    composerBar?.setAttribute('data-voice-phase', phase)
    if (waveTime) waveTime.textContent = PHASE_LABELS[phase] || ''
    wave?.classList.toggle('is-transcribing', phase === 'thinking')
    waveFrozen = phase === 'thinking'
    if (waveFrozen) restingBars()
  }

  // opts (voice-only mode): onPhase(phase), onHeard(text), onReplyPart(text), onError(error), onExit(),
  // beforeSend(text) → { text, files } to send, or null to skip this turn (e.g. a scan was cancelled).
  async function enterVoiceMode(opts = {}) {
    if (voiceMode || state !== 'idle') return false
    voiceBtn.classList.add('is-busy')
    const entry = ++entries
    let micStream
    const ready = newSound()            // before any waiting: still inside the tap
    audioSession('play-and-record')     // before the microphone opens: changing it later interrupts it
    const slow = setTimeout(() => { tellServer('mic_waiting', ''); opts.onMicSilent?.(true) }, 12000)      // the question is still open, or Safari is stuck
    try {
      micStream = await (asking ||= openMic().finally(() => { asking = null }))      // one browser question at a time
      clearTimeout(slow)
      opts.onMicSilent?.(false)
    } catch (error) {
      voiceBtn.classList.remove('is-busy')
      clearTimeout(slow)
      ready?.close().catch(() => {})
      audioSession('auto')
      micUnavailable(error)
      tellServer('mic_blocked', error?.name)
      return
    }
    voiceBtn.classList.remove('is-busy')
    if (entry !== entries) { ready?.close().catch(() => {}); return false }   // a newer opening takes it
    const v = {
      stream: micStream, phase: '', turn: 0, samples: null, timer: null,
      recording: null, heard: false, checking: null, backMs: 0, speechMs: 0, silenceMs: 0, turnStart: 0, noise: 0.01, loudMs: 0,
      queue: [], synthChain: Promise.resolve(), playing: false, current: null,
      replyDone: true, pendingReply: Promise.resolve(), opts,
    }
    voiceMode = v
    startWaveform(micStream, ready)
    if (!analyser) {
      exitVoiceMode()
      notice('Voice mode needs microphone audio analysis, which isn’t available here.')
      return
    }
    audioCtx.resume().catch(() => {})
    v.samples = new Float32Array(analyser.fftSize)
    composerBar?.classList.add('is-voice', 'is-conversation')
    voiceBtn.classList.add('is-active')
    voiceBtn.setAttribute('aria-pressed', 'true')
    voiceBtn.title = 'End live talk (Esc)'
    v.timer = setInterval(monitor, TICK_MS)
    watchMic(v)
    checkFrom = Date.now()
    listen(v)
    return true
  }

  // ── Coming back from another app ──
  // "Open original", a call, another app: an iPad takes the microphone and the sound away, and gives back a page that
  // still says Listening but hears nothing. On return (and on a tap) it's checked, and opened again if it's gone.
  const BACK_CHECK_MS = 20 * 1000     // a silent-but-"live" microphone counts as gone only this soon after opening or coming back
  let backAt = 0
  let checkFrom = 0                   // when that check started: a freshly loaded page can get a dead microphone too

  function watchMic(v) {
    const track = v.stream.getAudioTracks()[0]
    if (track) track.onended = () => { if (voiceMode === v && v.stream.getAudioTracks()[0] === track && !document.hidden) { if (APPLE_TOUCH) needTap(v); else checkMic() } }
  }

  // Opening it again without a tap would only be ended again, over and over: say so and wait for the tap.
  function needTap(v) {
    if (v.micGone || v.reopening) return
    v.silent = v.micGone = true
    tellServer('mic_silent')
    v.opts?.onMicSilent?.(true)
  }

  async function micWorks(v) {
    const track = v.stream.getAudioTracks()[0]
    if (!track || track.readyState !== 'live') return false
    if (audioCtx && audioCtx.state !== 'running') {
      await Promise.race([audioCtx.resume().catch(() => {}), new Promise(resolve => setTimeout(resolve, 600))])
    }
    if (track.muted) await new Promise(resolve => setTimeout(resolve, 800))       // often given back a moment later
    return track.readyState === 'live' && !track.muted && audioCtx?.state === 'running'
      && !(v.phase === 'listening' && v.recording?.recorder.state !== 'recording')
  }

  // Shown in the log on Luna's dashboard: from the server, a dead microphone just looks like silence.
  const micState = () => `sound ${audioCtx?.state || 'none'}, track ${voiceMode?.stream.getAudioTracks()[0]?.readyState || 'none'}${voiceMode?.stream.getAudioTracks()[0]?.muted ? ' muted' : ''}${APPLE_TOUCH ? ', iPad or iPhone' : ''}`
  const tellServer = (kind, detail = micState()) => fetch(`${API}/api/engine/client-event`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind, detail: String(detail || '').slice(0, 80) }),
  }).catch(() => {})

  async function checkMic({ force = false, tapped = false } = {}) {
    const v = voiceMode
    if (!v || v.reopening || document.hidden) return
    v.reopening = true
    let ready = tapped ? newSound() : null
    try {
      if (!force && await micWorks(v)) { v.micGone = false; v.opts?.onMicSilent?.(false); return }
      if (voiceMode !== v || document.hidden) return
      if (APPLE_TOUCH && !tapped) { v.reopening = false; needTap(v); return }
      console.warn('Voice mode: the microphone stopped while the app was away; opening it again')
      const awaitingReply = v.phase === 'thinking' && !v.checking
      v.checking?.abort()
      v.checking = null
      const recording = v.recording
      v.recording = null
      try { if (recording?.recorder.state !== 'inactive') recording?.recorder.stop() } catch { /* already gone */ }
      v.stream.getTracks().forEach(track => { track.onended = null; track.stop() })       // one microphone at a time on iOS
      const fresh = await openMic()
      if (voiceMode !== v) { fresh.getTracks().forEach(track => track.stop()); return }
      v.stream = fresh
      if (v.phase === 'speaking') { v.turn++; stopPlayback(v) }       // her sound went away with the page
      stopWaveform()
      startWaveform(fresh, ready)
      ready = null
      if (!analyser) throw new Error('no audio analysis')
      audioCtx.resume().catch(() => {})
      v.samples = new Float32Array(analyser.fftSize)
      if (v.muted) fresh.getAudioTracks().forEach(track => { track.enabled = false })
      watchMic(v)
      v.micGone = false
      v.silent = v.gaveSound = false
      v.flatMs = 0
      v.opts?.onMicSilent?.(false)
      document.dispatchEvent(new CustomEvent('luna:mic-reopened'))
      tellServer('mic_reopened')
      if (v.phase !== 'thinking' || !awaitingReply) listen(v)       // a reply on its way goes on, then she listens
    } catch (error) {
      if (voiceMode !== v) return
      if (!v.micGone) tellServer('mic_failed', error?.name)
      v.opts?.onMicSilent?.(true)
      v.micGone = true                 // the next tap (or coming back again) tries once more
      console.warn('Voice mode: the microphone could not be opened again', error)
    } finally {
      ready?.close().catch(() => {})
      v.reopening = false
    }
  }

  const cameBack = () => { if (!document.hidden) { backAt = checkFrom = Date.now(); if (voiceMode) { voiceMode.flatTries = 0; voiceMode.gaveSound = false } checkMic() } }
  document.addEventListener('visibilitychange', cameBack)
  window.addEventListener('pageshow', event => { if (event.persisted) cameBack() })

  function exitVoiceMode() {
    const v = voiceMode
    if (!v) return
    voiceMode = null
    clearInterval(v.timer)
    stopPlayback(v)
    if (v.recording?.recorder.state === 'recording') v.recording.recorder.stop()
    v.recording = null
    stopWaveform()
    v.stream.getTracks().forEach(track => track.stop())
    audioSession('auto')
    composerBar?.classList.remove('is-voice', 'is-conversation')
    composerBar?.removeAttribute('data-voice-phase')
    wave?.classList.remove('is-transcribing')
    if (waveTime) waveTime.textContent = ''
    voiceBtn.classList.remove('is-active')
    voiceBtn.setAttribute('aria-pressed', 'false')
    voiceBtn.title = 'Live talk: speak with Luna hands-free'
    try { v.opts?.onExit?.() } catch { /* ignore */ }
  }

  // ── Listening ──
  function listen(v) {
    if (voiceMode !== v) return
    setPhase(v, 'listening')
    startRecording(v)
  }

  function startRecording(v) {
    const mimeType = recorderMimeType()
    const parts = []
    let recorder
    try {
      recorder = new MediaRecorder(v.stream, mimeType ? { mimeType } : undefined)
      recorder.ondataavailable = event => { if (event.data.size) parts.push(event.data) }
      recorder.start(250)
    } catch (error) {                   // the microphone went away under it
      console.warn('Voice mode: recording could not start', error)
      v.recording = null
      if (!v.reopening) checkMic({ force: true })
      return
    }
    v.recording = { recorder, parts }
    v.heard = false
    v.checking = null
    v.speechMs = v.silenceMs = v.backMs = 0
    v.turnStart = Date.now()
  }

  function finishRecording(v) {
    const recording = v.recording
    v.recording = null
    return new Promise(resolve => {
      if (!recording || recording.recorder.state === 'inactive') return resolve(null)
      recording.recorder.onstop = () => resolve(new Blob(recording.parts, { type: recording.recorder.mimeType || 'audio/webm' }))
      recording.recorder.stop()
    })
  }

  const maxTurn = v => v.opts?.maxTurnMs?.() || MAX_TURN_MS

  function monitor() {
    const v = voiceMode
    if (!v) return
    const level = micLevel(v)
    if (v.silent && level > 0) { v.silent = v.micGone = false; v.opts?.onMicSilent?.(false) }      // it was only very quiet
    // "Live", but not one sample of sound: the microphone is only there in name. Opened once more; still nothing
    // means Safari wants a tap first, or another tab or app has it, so the page says so instead of "Listening".
    if (level > 0) v.gaveSound = true           // it works: from here on, silence is just silence
    if (checkFrom && !v.gaveSound && !v.muted && !v.reopening && !v.micGone && !document.hidden && v.phase === 'listening' && Date.now() - checkFrom < BACK_CHECK_MS) {
      v.flatMs = level === 0 ? (v.flatMs || 0) + TICK_MS : 0
      if (v.flatMs >= 2500) {
        v.flatMs = 0
        v.flatTries = (v.flatTries || 0) + 1
        if (v.flatTries === 1) checkMic({ force: true })
        else { v.silent = v.micGone = true; tellServer('mic_silent'); v.opts?.onMicSilent?.(true) }
      }
    }
    if (v.muted) {
      // Muted: the mic track is off, nothing counts as speech and no turn starts.
      v.heard = false
      v.speechMs = v.loudMs = 0
      if (v.phase === 'listening' && v.recording && Date.now() - v.turnStart >= IDLE_RESTART_MS) {
        finishRecording(v)
        startRecording(v)
      }
    } else if (v.phase === 'listening' && v.recording) {
      // Adaptive threshold: speech is a few times louder than the room.
      // Once you're talking, softer words (the end of a sentence) still count.
      if (level > (v.heard ? Math.max(0.007, v.noise * 2) : Math.max(0.012, v.noise * 3))) {
        v.speechMs += TICK_MS
        v.silenceMs = 0
        if (v.speechMs >= SPEECH_MIN_MS) v.heard = true
      } else {
        v.silenceMs += TICK_MS
        if (!v.heard) {
          v.speechMs = Math.max(0, v.speechMs - TICK_MS)
          v.noise += (level - v.noise) * 0.05
        }
      }
      const elapsed = Date.now() - v.turnStart
      if (v.heard && (v.silenceMs >= PAUSE_MS || elapsed >= maxTurn(v))) {
        endUtterance(v)
      } else if (!v.heard && elapsed >= IDLE_RESTART_MS) {
        finishRecording(v)
        startRecording(v)
      }
    } else if (v.checking && v.recording) {
      // Quiet, and the text is being worked out: speaking again takes it back.
      v.silenceMs += TICK_MS
      v.backMs = level > Math.max(0.012, v.noise * 3) ? v.backMs + TICK_MS : Math.max(0, v.backMs - TICK_MS)
      if (v.backMs >= SPEECH_MIN_MS && Date.now() - v.turnStart < maxTurn(v)) {
        v.checking.abort()
        v.checking = null
        v.silenceMs = 0
        setPhase(v, 'listening')
      }
    } else if (v.phase === 'speaking') {
      // A much higher bar than listening, so Luna's own voice doesn't interrupt her.
      v.loudMs = level > Math.max(0.05, v.noise * 8) ? v.loudMs + TICK_MS : 0
      if (v.loudMs >= BARGE_IN_MS) bargeIn(v)
    }
  }

  async function endUtterance(v) {
    const turn = v.turn
    const check = v.checking = new AbortController()
    const mine = () => voiceMode === v && v.turn === turn && v.checking === check     // not left, replaced or taken back
    v.backMs = 0
    setPhase(v, 'thinking')
    const { recorder, parts } = v.recording
    const blob = new Blob(parts, { type: recorder.mimeType || 'audio/webm' })          // so far; it goes on recording
    let text = ''
    try {
      if (blob.size >= 2000) text = await transcribeBlob(blob, check.signal)
    } catch (error) {
      if (!mine()) return
      if (document.hidden || Date.now() - backAt < BACK_CHECK_MS) {       // cut off by leaving the app, not a fault
        finishRecording(v)
        listen(v)
        return
      }
      exitVoiceMode()
      notice(describeError(error))
      console.error('Voice mode transcription failed', error)
      return
    }
    const enough = UNFINISHED_RE.test(text) ? UNFINISHED_MS : SEND_AFTER_MS
    while (mine() && text && v.recording && v.silenceMs < enough) await new Promise(resolve => setTimeout(resolve, TICK_MS))
    if (!mine()) return
    v.checking = null
    finishRecording(v)
    if (!text) {
      listen(v)
      return
    }
    try { v.opts?.onHeard?.(text) } catch { /* ignore */ }
    reply(v, text)
  }

  // ── Replying ──
  async function reply(v, text, { typed = false } = {}) {
    const turn = ++v.turn
    await v.pendingReply              // a reply the user talked over may still be streaming
    if (voiceMode !== v || v.turn !== turn) return
    if (!window.lunaChat || window.lunaChat.isBusy()) {
      listen(v)
      return
    }
    let files = []
    if (v.opts?.beforeSend) {
      // Voice-only mode: "scan this …" takes a photo first, and it goes with the message.
      let prepared = null
      try { prepared = await v.opts.beforeSend(text, { typed }) } catch (error) { console.error('Voice-only step failed', error) }
      if (voiceMode !== v || v.turn !== turn) return
      if (prepared === null) {
        listen(v)
        return
      }
      text = prepared.text ?? text
      files = prepared.files || []
    }
    v.replyDone = false
    v.synthChain = Promise.resolve()
    const pending = window.lunaChat.send(text, {
      files,
      onPart: part => {
        if (voiceMode !== v || v.turn !== turn) return
        try { v.opts?.onReplyPart?.(part) } catch { /* ignore */ }
        enqueueSpeech(v, turn, part)
      },
    })
    let failed = null
    v.pendingReply = pending.then(() => {}, error => { failed = error })
    await v.pendingReply
    if (voiceMode !== v || v.turn !== turn) return
    // The chat's reply bubble shows the error too, but voice-only mode covers it.
    if (failed) { try { v.opts?.onError?.(failed) } catch { /* ignore */ } }
    v.replyDone = true
    if (!v.playing) listen(v)
  }

  // Markdown → plain sentences worth saying out loud.
  function speakable(markdown) {
    // A reply can carry its own spoken version (<!--luna-speak:"..."-->, e.g. three headlines, not twelve).
    const say = String(markdown).match(/<!--luna-speak:([\s\S]*?)-->/)
    if (say) { try { markdown = String(JSON.parse(say[1])) } catch { /* fall back to the text */ } }
    return String(markdown)
      .replace(/<!--[\s\S]*?-->/g, ' ')
      .replace(/\[SILENT:?\]/gi, ' ')          // the model's "that wasn't for me"
      .replace(/```[\s\S]*?(```|$)/g, ' ')
      .replace(/\[[A-Z_]+:[^\]]*\]/g, ' ')
      .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
      .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
      .replace(/https?:\/\/\S+/g, ' ')
      .replace(/`([^`]*)`/g, '$1')
      .replace(/^\s{0,3}(#{1,6}|>|[-*+]|\d+[.)])\s+/gm, '')
      .replace(/[*_~|#]+/g, '')
      .replace(/[\p{Extended_Pictographic}\p{Regional_Indicator}\p{Emoji_Modifier}\u200d\u20e3\ufe0f]+/gu, ' ')   // emojis are shown, not read out
      .replace(/[ \t]+([.,!?;:])/g, '$1')
      .replace(/([^.!?:;,\s])[ \t]*\n+/g, '$1. ')   // headings and list items get a pause
      .replace(/\s+/g, ' ')
      .trim()
  }

  function speechChunks(text) {
    const sentences = text.match(/[^.!?]+(?:[.!?]+["')\]]*|$)\s*/g) || []
    const chunks = []
    let current = ''
    for (const sentence of sentences) {
      if (current && (current + sentence).length > SPEAK_CHUNK_CHARS) {
        chunks.push(current.trim())
        current = ''
      }
      current += sentence
    }
    if (current.trim()) chunks.push(current.trim())
    return chunks.map(chunk => chunk.slice(0, 2000))
  }

  async function synthesize(text) {
    const response = await fetch(`${API}/api/voice/speak`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    })
    if (!response.ok) {
      const data = await response.json().catch(() => ({}))
      throw new Error(data.error || `Speech failed (${response.status})`)
    }
    return response.blob()
  }

  // steps: [{ text, step }], said in order; opts.onSpeak(step) runs as each starts (the news panel follows along).
  function enqueueSpeech(v, turn, part, steps = null) {
    if (!steps) { try { steps = v.opts?.speechSteps?.(part) } catch (error) { console.error('Speech steps failed', error) } }
    const parts = steps?.length ? steps : [{ text: part }]
    const chunks = parts.flatMap(({ text, step }) => speechChunks(speakable(text)).map((chunk, i) => ({ chunk, step: i ? undefined : step })))
    for (const { chunk, step } of chunks) {
      // Synthesize in order, one at a time, while earlier chunks play. Nothing more once she's interrupted.
      const audio = v.synthChain.then(() => (voiceMode === v && v.turn === turn ? synthesize(chunk) : null)).catch(error => {
        if (voiceMode === v && v.turn === turn) {
          if (v.opts?.onSpeechError) v.opts.onSpeechError(error)   // voice-only: keep going, show the text
          else {
            exitVoiceMode()
            notice(describeError(error))
          }
        }
        console.error('Voice mode speech failed', error)
        return null
      })
      v.synthChain = audio
      v.queue.push({ audio, step })
    }
    if (!v.playing) speakQueue(v, turn)
  }

  async function speakQueue(v, turn) {
    v.playing = true
    while (voiceMode === v && v.turn === turn && v.queue.length) {
      const next = v.queue.shift()
      const blob = await next.audio
      if (voiceMode !== v || v.turn !== turn) return
      if (next.step !== undefined) { try { v.opts?.onSpeak?.(next.step) } catch (error) { console.error('Speech step failed', error) } }
      if (!blob) continue
      if (v.phase !== 'speaking') setPhase(v, 'speaking')
      await play(v, blob)
    }
    if (voiceMode !== v || v.turn !== turn) return
    v.playing = false
    if (v.replyDone) listen(v)
    else setPhase(v, 'thinking')     // more of the reply is still streaming in
  }

  // ── Playing Luna's voice ────────────────────────────────────────────────
  // Through Web Audio when it's running: Safari (iPad/iPhone) lets a page make sound only
  // after a tap, but once the audio context is resumed in a tap it can play every later
  // reply. Voice mode often starts without a tap (it's the landing page), so when sound is
  // blocked Luna asks for one tap (opts.onNeedTap) instead of skipping her reply in silence.
  const tapWaiters = []
  // An iPad can leave the page's sound engine dead after another app or site had the sound: the microphone and her
  // voice both go quiet, and resuming does nothing. A new one made inside the tap itself is allowed to run.
  function freshSound() {
    const v = voiceMode
    if (!v || !audioCtx || audioCtx.state === 'running' || v.reopening || v.stream.getAudioTracks()[0]?.readyState !== 'live') return
    const was = audioCtx.state
    const frozen = waveFrozen
    stopWaveform()
    startWaveform(v.stream)
    waveFrozen = frozen
    if (!analyser) return
    v.samples = new Float32Array(analyser.fftSize)
    audioCtx.resume().catch(() => {})
    tellServer('sound_restarted', was)
  }
  let lastTapAt = 0                     // one tap is several events
  function unlockAudio({ type } = {}) {
    if (audioCtx && audioCtx.state !== 'running') audioCtx.resume().catch(() => {})
    // Once per tap, at an event Safari counts as one.
    if (type !== 'pointerup' && Date.now() - lastTapAt > 700) {
      lastTapAt = Date.now()
      if (voiceMode && (voiceMode.micGone || voiceMode.stream.getAudioTracks()[0]?.readyState === 'ended')) {
        checkFrom = Date.now()
        voiceMode.flatTries = 0
        checkMic({ force: true, tapped: true })
      } else if (audioCtx && audioCtx.state !== 'running') setTimeout(freshSound, 250)        // give the resume above its chance
    }
    try {                                   // a silent blip inside the gesture unlocks output on iOS
      if (audioCtx) {
        const blip = audioCtx.createBufferSource()
        blip.buffer = audioCtx.createBuffer(1, 1, 22050)
        blip.connect(audioCtx.destination)
        blip.start(0)
      }
    } catch { /* nothing to unlock yet */ }
    while (tapWaiters.length) tapWaiters.shift()()
  }
  for (const type of ['pointerup', 'touchend', 'click', 'keydown']) {
    document.addEventListener(type, unlockAudio, { capture: true, passive: true })
  }
  function waitForTap(v) {
    v.opts?.onNeedTap?.(true)
    return new Promise(resolve => tapWaiters.push(resolve)).finally(() => v.opts?.onNeedTap?.(false))
  }

  async function play(v, blob) {
    if (audioCtx && audioCtx.state !== 'running') {
      await audioCtx.resume().catch(() => {})
      // Still suspended: no tap yet on this page. Wait for one (barge-in or leaving voice mode drops it).
      if (audioCtx && audioCtx.state !== 'running') {
        const turn = v.turn
        await waitForTap(v)
        if (voiceMode !== v || v.turn !== turn) return
        await audioCtx?.resume().catch(() => {})
      }
    }
    if (audioCtx?.state === 'running') {
      try {
        const buffer = await audioCtx.decodeAudioData(await blob.arrayBuffer())
        if (voiceMode !== v) return
        return await playBuffer(v, buffer)
      } catch (error) {
        console.warn('Web Audio playback failed; using an audio element', error)
      }
    }
    return playElement(v, blob)
  }

  function playBuffer(v, buffer) {
    return new Promise(resolve => {
      const source = audioCtx.createBufferSource()
      const tap = audioCtx.createAnalyser()
      tap.fftSize = 1024
      tap.smoothingTimeConstant = 0.55
      source.buffer = buffer
      source.connect(tap)
      tap.connect(audioCtx.destination)
      outputAnalyser = tap
      let finished = false
      const done = () => {
        if (finished) return
        finished = true
        if (v.current?.source === source) v.current = null
        try { source.stop() } catch { /* already stopped */ }
        source.disconnect()
        tap.disconnect()
        if (outputAnalyser === tap) outputAnalyser = null
        resolve()
      }
      v.current = { source, done }
      source.onended = done
      source.start()
    })
  }

  function playElement(v, blob) {
    return new Promise(resolve => {
      const url = URL.createObjectURL(blob)
      const audio = new Audio(url)
      let source = null
      let tap = null
      const done = () => {
        if (v.current?.audio !== audio) return
        v.current = null
        audio.pause()
        source?.disconnect()
        tap?.disconnect()
        if (outputAnalyser === tap) outputAnalyser = null
        URL.revokeObjectURL(url)
        resolve()
      }
      v.current = { audio, done }
      audio.onended = done
      audio.onerror = done
      if (audioCtx?.state === 'running') {
        try {
          source = audioCtx.createMediaElementSource(audio)
          tap = audioCtx.createAnalyser()
          tap.fftSize = 1024
          tap.smoothingTimeConstant = 0.55
          source.connect(tap)
          tap.connect(audioCtx.destination)
          outputAnalyser = tap
        } catch {
          source = tap = null      // plain playback still works
        }
      }
      audio.play().catch(async error => {
        // Blocked (no tap yet): ask for one and try again inside it, instead of skipping the reply.
        if (error?.name === 'NotAllowedError' && voiceMode === v) {
          await waitForTap(v)
          if (v.current?.audio === audio) { audio.play().catch(done); return }
        }
        done()
      })
    })
  }

  function stopPlayback(v) {
    v.queue = []
    v.playing = false
    while (tapWaiters.length) tapWaiters.shift()()   // a reply waiting for a tap is dropped too
    v.current?.done()
  }

  function bargeIn(v) {
    v.turn++                          // ignore the rest of the interrupted reply
    v.loudMs = 0
    stopPlayback(v)
    listen(v)
  }

  // For voice-only mode (voice-only.js): the same conversation engine, its own screen.
  window.lunaVoice = {
    start: opts => enterVoiceMode(opts),
    stop: () => exitVoiceMode(),
    active: () => Boolean(voiceMode),
    needsTap: APPLE_TOUCH,
    stream: () => voiceMode?.stream || null,
    // A typed message in voice mode: it replaces whatever is being heard or said, even while muted.
    send: text => {
      const v = voiceMode
      text = String(text || '').trim()
      if (!v || !text) return false
      stopPlayback(v)
      v.checking?.abort()
      v.checking = null
      finishRecording(v)
      setPhase(v, 'thinking')
      try { v.opts?.onHeard?.(text, { typed: true }) } catch { /* ignore */ }
      reply(v, text, { typed: true })
      return true
    },
    phase: () => voiceMode?.phase || '',
    // A tap on the orb: stop talking (or thinking) and listen. False when she was already listening.
    interrupt: () => {
      const v = voiceMode
      if (!v || (v.phase !== 'speaking' && v.phase !== 'thinking')) return false
      v.checking?.abort()
      v.checking = null
      finishRecording(v)
      bargeIn(v)
      return true
    },
    // Speak a line in voice mode (a notification, a test) as if it were part of a reply.
    say: text => {
      const v = voiceMode
      if (!v || !String(text || '').trim()) return false
      enqueueSpeech(v, v.turn, String(text))
      return true
    },
    // Say these steps now, in place of whatever she's saying (the news panel's Next and Back).
    tell: steps => {
      const v = voiceMode
      if (!v || !steps?.length) return false
      v.checking?.abort()
      v.checking = null
      finishRecording(v)
      v.turn++
      stopPlayback(v)
      v.replyDone = true
      v.synthChain = Promise.resolve()
      setPhase(v, 'thinking')
      enqueueSpeech(v, v.turn, '', steps)
      return true
    },
    // Mute the mic without leaving voice mode: Luna stops hearing (the track is disabled), replies still play.
    setMuted: on => {
      const v = voiceMode
      if (!v) return false
      v.muted = Boolean(on)
      v.stream.getAudioTracks().forEach(track => { track.enabled = !v.muted })
      if (v.muted && v.recording) { finishRecording(v); if (v.phase === 'listening') startRecording(v) }   // drop half-heard audio
      return true
    },
    muted: () => Boolean(voiceMode?.muted),
    // 0…1 loudness right now: Luna's voice while she speaks, otherwise the mic (Deskspace's sphere follows it).
    level: () => {
      const source = outputAnalyser || analyser
      if (!voiceMode || !source) return 0
      const buf = levelBuf && levelBuf.length === source.fftSize ? levelBuf : (levelBuf = new Float32Array(source.fftSize))
      source.getFloatTimeDomainData(buf)
      let sum = 0
      for (const x of buf) sum += x * x
      return Math.min(1, Math.sqrt(sum / buf.length) * 6)
    },
    speaking: () => Boolean(voiceMode?.playing),
  }
  let levelBuf = null

  voiceBtn?.addEventListener('click', () => {
    if (voiceMode) exitVoiceMode()
    else enterVoiceMode()
  })
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && voiceMode) {
      event.preventDefault()
      exitVoiceMode()
    }
  })
})()
