// Voice in the demo, with the browser's own speech tools in place of Luna's Whisper and Kokoro.
//
// Hearing: while the page holds the microphone, SpeechRecognition runs beside it and POST /api/voice/transcribe
// answers with what it heard. Speaking: POST /api/voice/speak answers with a silent WAV that carries a number;
// when the UI plays that WAV, the browser reads the matching text aloud, and ends the WAV when it's done. So the
// UI's own queue, interruptions and "speaking" state work unchanged.
'use strict'

window.lunaDemoSpeech = (() => {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
  const synth = window.speechSynthesis
  let live = 0                 // microphone streams in use
  let recognition = null
  let words = []               // finished phrases since the last transcribe
  let partial = ''
  let blocked = ''
  let speaking = 0

  function listen() {
    if (!Recognition || recognition || !live || blocked) return
    const r = recognition = new Recognition()
    r.continuous = true
    r.interimResults = true
    r.lang = navigator.language || 'en-US'
    r.onresult = event => {
      if (speaking) { partial = ''; return }          // that's Luna's own voice
      partial = ''
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const said = event.results[i][0].transcript.trim()
        if (event.results[i].isFinal) { if (said) words.push({ said, at: Date.now() }) } else partial += ` ${said}`
      }
    }
    r.onerror = event => { if (['not-allowed', 'service-not-allowed', 'language-not-supported'].includes(event.error)) blocked = event.error }
    r.onend = () => { recognition = null; if (live && !blocked) setTimeout(listen, 200) }      // browsers stop it now and then
    try { r.start() } catch { recognition = null }
  }

  const media = navigator.mediaDevices
  if (media?.getUserMedia) {
    const real = media.getUserMedia.bind(media)
    media.getUserMedia = async constraints => {
      const stream = await real(constraints)
      const tracks = stream.getAudioTracks()
      if (!tracks.length) return stream
      live++
      words = []
      partial = ''
      listen()
      let over = false
      const done = () => { if (over) return; over = true; live--; if (!live) { recognition?.stop(); recognition = null } }
      for (const track of tracks) {
        const stop = track.stop.bind(track)
        track.stop = () => { stop(); done() }          // stop() doesn't fire "ended"
        track.addEventListener('ended', done)
      }
      return stream
    }
  }

  const wait = ms => new Promise(resolve => setTimeout(resolve, ms))
  const taken = () => { const text = [...words.map(w => w.said), partial.trim()].filter(Boolean).join(' '); words = []; partial = ''; return text }
  async function heard() {
    if (!Recognition || blocked) return null
    for (let i = 0; i < 8 && !words.length; i++) await wait(150)      // the last phrase arrives a moment after the pause
    return taken()
  }

  // ── Speaking ──
  const RATE = 8000, HEADER = 44
  const lines = new Map()
  let nextLine = 1
  function wav(id, seconds) {
    const samples = Math.round(RATE * seconds)
    const view = new DataView(new ArrayBuffer(HEADER + samples * 2 + 12))
    const text = (at, s) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)))
    text(0, 'RIFF'); view.setUint32(4, view.byteLength - 8, true); text(8, 'WAVEfmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true)
    view.setUint16(22, 1, true); view.setUint32(24, RATE, true); view.setUint32(28, RATE * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true)
    text(36, 'data'); view.setUint32(40, samples * 2, true)
    text(HEADER + samples * 2, 'luna'); view.setUint32(HEADER + samples * 2 + 4, 4, true); view.setUint32(HEADER + samples * 2 + 8, id, true)
    return new Blob([view.buffer], { type: 'audio/wav' })
  }
  function lineOf(buffer) {
    if (buffer.byteLength < HEADER + 12) return 0
    const view = new DataView(buffer), at = buffer.byteLength - 12
    return view.getUint32(at) === 0x6c756e61 ? view.getUint32(at + 8, true) : 0       // "luna"
  }
  function speechFor(text) {
    const id = nextLine++
    lines.set(id, text)
    return wav(id, Math.min(120, 4 + text.length * 0.12))
  }

  function pickVoice() {
    const voices = synth.getVoices(), lang = (navigator.language || 'en').slice(0, 2)
    const mine = voices.filter(v => v.lang.startsWith('en') || v.lang.startsWith(lang))
    return mine.find(v => /natural|neural/i.test(v.name) && /female|aria|jenny|ava|emma/i.test(v.name)) || mine.find(v => /samantha|google us english|zira|aria/i.test(v.name)) || mine[0] || null
  }
  // Reads a line aloud; end() is called once, when it finishes or can't start. Returns a function that stops it.
  function sayLine(id, end) {
    const text = lines.get(id)
    lines.delete(id)
    let over = false
    const finish = () => { if (over) return; over = true; clearTimeout(guard); setTimeout(() => { speaking = Math.max(0, speaking - 1) }, 300); end() }
    speaking++
    let guard = setTimeout(finish, 2500)               // no voice on this computer: move on, the text is on screen
    if (!text || !synth) { finish(); return () => {} }
    const line = new SpeechSynthesisUtterance(text)
    line.voice = pickVoice()
    line.rate = 1.03
    line.onstart = () => clearTimeout(guard)
    line.onend = line.onerror = finish
    synth.speak(line)
    return () => { if (!over) { synth.cancel(); finish() } }
  }

  const Context = window.AudioContext || window.webkitAudioContext
  if (Context && window.AudioBufferSourceNode) {
    const lineIds = new WeakMap(), stops = new WeakMap()
    const base = window.BaseAudioContext?.prototype || Context.prototype
    const decode = base.decodeAudioData
    base.decodeAudioData = async function (data, ...rest) {
      const id = lineOf(data)
      const buffer = await decode.call(this, data, ...rest)
      if (id) lineIds.set(buffer, id)
      return buffer
    }
    const node = AudioBufferSourceNode.prototype
    const start = node.start, stop = window.AudioScheduledSourceNode.prototype.stop
    node.start = function (...args) {
      const id = this.buffer && lineIds.get(this.buffer)
      start.apply(this, args)
      if (id) stops.set(this, sayLine(id, () => { try { stop.call(this) } catch { /* already over */ } }))
    }
    node.stop = function (...args) {
      stops.get(this)?.()
      return stop.apply(this, args)
    }
  }
  synth?.getVoices()
  window.addEventListener('pagehide', () => synth?.cancel())

  return { heard, speechFor, supported: Boolean(Recognition), blocked: () => blocked, peek: () => [...words.map(w => w.said), partial.trim()].filter(Boolean).join(' '), taken }
})()
