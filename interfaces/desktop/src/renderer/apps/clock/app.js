'use strict'

;(function () {
  const assets = new URL('assets/', document.currentScript.src)
  const root = window.lunaApps.registerPage({
    id: 'clock',
    name: 'Clock',
    description: 'World time, alarms, stopwatch and timer',
    collections: ['Work'],
    icon: '<svg viewBox="0 0 24 24" width="30" height="30" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
    onOpen: () => tick(),
  })

  const icons = {
    list: '<circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 4 4"/>',
    time: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l2.5 1.5"/>',
    map: '<circle cx="12" cy="12" r="8"/><ellipse cx="12" cy="12" rx="3.6" ry="8"/><path d="M4 12h16"/>',
    alarms: '<circle cx="12" cy="13" r="7"/><path d="M12 9v4l2.5 1.5M5 4l-2 3m16-3 2 3M7 19l-2 2m12-2 2 2"/>',
    stopwatch: '<circle cx="12" cy="14" r="7"/><path d="M10 3h4m-2 0v4m5 2 2-2m-7 4v3"/>',
    timer: '<path d="M6 3h12M6 21h12M7 3v3c0 2 2.5 4 5 6-2.5 2-5 4-5 6v3m10-18v3c0 2-2.5 4-5 6 2.5 2 5 4 5 6v3"/>',
  }
  const key = 'luna.clock.v1'
  const localZone = Intl.DateTimeFormat().resolvedOptions().timeZone
  const cities = {
    'Asia/Tokyo': [139.69, 35.68], 'Australia/Sydney': [151.21, -33.87],
    'America/Los_Angeles': [-118.24, 34.05], 'America/New_York': [-74.01, 40.71],
    'Europe/London': [-0.13, 51.51], 'Africa/Algiers': [3.06, 36.75],
    'Europe/Paris': [2.35, 48.86], 'Asia/Kolkata': [88.36, 22.57],
    'Asia/Dubai': [55.27, 25.2], 'America/Phoenix': [-112.07, 33.45],
    'America/Sao_Paulo': [-46.63, -23.55], 'Pacific/Auckland': [174.76, -36.85],
  }
  const zones = [...new Set([localZone, 'UTC', ...Object.keys(cities), ...(Intl.supportedValuesOf?.('timeZone') ?? [])])]
  const tabs = ['World', 'Alarms', 'Stopwatch', 'Timer']
  const cityPhotos = {
    'Asia/Tokyo': 'tokyo', 'Australia/Sydney': 'sydney', 'America/Los_Angeles': 'los-angeles',
    'America/New_York': 'new-york', 'Europe/London': 'london',
  }
  const places = {
    'Asia/Tokyo': ['Tokyo', 'Japan'], 'Australia/Sydney': ['Sydney', 'Australia'],
    'America/Los_Angeles': ['Los Angeles', 'California, USA'], 'America/New_York': ['New York', 'USA'],
    'Europe/London': ['London', 'United Kingdom'], 'Africa/Algiers': ['Algiers', 'Algeria'],
    'America/Phoenix': ['Phoenix', 'Arizona, USA'], 'Europe/Paris': ['Paris', 'France'],
  }
  const state = {
    zones: Object.keys(cities).slice(0, 5), selected: localZone, hour12: false,
    alarms: [], timerEnd: null, timerLeft: 0,
  }
  try { Object.assign(state, JSON.parse(localStorage.getItem(key)) || {}) } catch { /* Use defaults. */ }
  const save = () => {
    try { localStorage.setItem(key, JSON.stringify(state)) } catch { /* Storage may be unavailable. */ }
  }
  const zoneFormatters = new Map()
  const format = (zone, options) => {
    const id = JSON.stringify([zone, options])
    if (!zoneFormatters.has(id)) zoneFormatters.set(id, new Intl.DateTimeFormat(undefined, { timeZone: zone, ...options }))
    return zoneFormatters.get(id)
  }
  const pad = n => String(n).padStart(2, '0')
  const clockTime = (date, zone) => format(zone, { hour: '2-digit', minute: '2-digit', hour12: state.hour12 }).format(date)
  const city = zone => zone.split('/').pop().replaceAll('_', ' ')
  const region = zone => zone.includes('/') ? zone.split('/')[0].replaceAll('_', ' ') : 'Time zone'
  const timeOffset = (date, zone) => format(zone, { timeZoneName: 'shortOffset' }).formatToParts(date)
    .find(part => part.type === 'timeZoneName')?.value.replace('GMT', 'UTC') || 'UTC'
  let solarCache

  // Approximate sunrise and sunset from the NOAA solar position equations.
  // Use the selected city's calendar date so the result rolls over in that zone.
  function daylightFor(date, zone) {
    const point = cities[zone]
    if (!point) return null
    const parts = format(zone, {
      year: 'numeric', month: 'numeric', day: 'numeric', numberingSystem: 'latn', calendar: 'gregory',
    }).formatToParts(date)
    const values = Object.fromEntries(parts.map(part => [part.type, Number(part.value)]))
    const midnight = Date.UTC(values.year, values.month - 1, values.day)
    if (solarCache?.zone === zone && solarCache.midnight === midnight) return solarCache.result
    const day = (midnight - Date.UTC(values.year, 0, 1)) / 86400000 + 1
    const angle = 2 * Math.PI / 365 * (day - 1)
    const equation = 229.18 * (.000075 + .001868 * Math.cos(angle) - .032077 * Math.sin(angle)
      - .014615 * Math.cos(2 * angle) - .040849 * Math.sin(2 * angle))
    const declination = .006918 - .399912 * Math.cos(angle) + .070257 * Math.sin(angle)
      - .006758 * Math.cos(2 * angle) + .000907 * Math.sin(2 * angle)
      - .002697 * Math.cos(3 * angle) + .00148 * Math.sin(3 * angle)
    const [longitude, latitudeDegrees] = point
    const latitude = latitudeDegrees * Math.PI / 180
    const horizon = (Math.cos(90.833 * Math.PI / 180) / (Math.cos(latitude) * Math.cos(declination)))
      - Math.tan(latitude) * Math.tan(declination)
    let result = null
    if (Math.abs(horizon) <= 1) {
      const halfDay = Math.acos(horizon) * 180 / Math.PI * 4
      const noon = 720 - 4 * longitude - equation
      result = {
        rise: new Date(midnight + (noon - halfDay) * 60000),
        set: new Date(midnight + (noon + halfDay) * 60000),
        duration: Math.round(2 * halfDay),
      }
    }
    solarCache = { zone, midnight, result }
    return result
  }
  const elapsed = (ms, fractional = false) => {
    const seconds = Math.floor(ms / 1000)
    const time = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60].map(pad).join(':')
    return fractional ? time + '.' + pad(Math.floor(ms / 10) % 100) : time
  }
  function button(label, action, className) {
    const el = document.createElement('button')
    el.type = 'button'
    el.textContent = label
    if (className) el.className = className
    el.addEventListener('click', action)
    return el
  }

  root.innerHTML = `
    <main class="clock-app">
      <header class="clock-header"><h1>Clock</h1></header>
      <div class="clock-tabs" role="group" aria-label="Clock views"></div>
      <div class="clock-alert" role="status" hidden></div>
      <div class="clock-content">
      <section class="clock-world" data-clock-panel="World" data-phone-view="time">
        <section class="clock-card clock-cities"><div class="clock-city-toolbar"><div class="clock-city-strip"></div><button type="button" class="clock-finish-edit clock-secondary">Done</button><button type="button" class="clock-add" aria-label="Add city">+</button></div><header><h2>World Time</h2></header><div class="clock-city-list"></div></section>
        <section class="clock-card clock-local"><header><span class="clock-mode">Local time</span><div class="clock-hours" role="group" aria-label="Time format"></div></header>
          <div class="clock-readout"><div class="clock-digits" aria-label="Current time"><span></span><span></span></div><div class="clock-readout-detail"><p class="clock-date"></p><p class="clock-seconds"></p></div></div>
          <div class="clock-location"><p class="clock-place"></p><div class="clock-solar" hidden><span></span><small></small></div><p class="clock-region"></p></div>
        </section>
        <section class="clock-card clock-map-card"><div class="clock-city-toolbar"><div class="clock-city-strip"></div><button type="button" class="clock-add" aria-label="Add city to map">+</button></div><header><h2>World Time</h2><span class="clock-map-offset"></span></header>
          <!-- The bundled map uses public-domain Natural Earth boundaries. -->
          <div class="clock-map" tabindex="0" role="group" aria-label="World time map" aria-describedby="clock-map-instructions">
            <div class="clock-map-plane"><img src="${new URL('map.webp', assets).href}" alt="" width="960" height="480" draggable="false"><div class="clock-map-pins"></div></div>
            <div class="clock-meridian" role="slider" tabindex="0" aria-label="GMT offset" aria-valuemin="-12" aria-valuemax="14" aria-orientation="horizontal"><span aria-hidden="true"></span><i aria-hidden="true" hidden></i></div>
            <div class="clock-map-controls" role="group" aria-label="Map controls"></div>
            <div class="clock-map-caption"><span><small class="clock-map-caption-offset"></small><span class="clock-map-city"></span></span><strong class="clock-map-time"></strong></div>
          </div><div class="clock-offset-ruler" role="group" aria-label="Nearby GMT offsets"></div>
          <p id="clock-map-instructions" hidden>Hold and drag the red line to change GMT offset, or use its arrow keys. Select a city pin to see local time. Drag the map to pan and pinch to zoom.</p>
        </section>
      </section>
      <section class="clock-tool clock-card" data-clock-panel="Alarms" aria-label="Alarms" hidden>
        <header><h2>Alarms</h2><button class="clock-add clock-open-alarm" type="button" aria-label="New alarm">+</button></header>
        <div class="clock-alarm-list"></div><p class="clock-note">Alarms repeat daily while Luna is running.</p>
      </section>
      <section class="clock-tool clock-card" data-clock-panel="Stopwatch" aria-label="Stopwatch" hidden>
        <h2>Stopwatch</h2><div class="clock-tool-time clock-stopwatch-time"></div><div class="clock-actions clock-stopwatch-actions"></div><ol class="clock-laps" aria-label="Laps"></ol>
      </section>
      <section class="clock-tool clock-card" data-clock-panel="Timer" aria-label="Timer" hidden>
        <h2>Timer</h2><div class="clock-tool-time clock-timer-time"></div>
        <form class="clock-timer-form"><label>Hours <input type="number" min="0" max="99" value="0" required></label><label>Minutes <input type="number" min="0" max="59" value="5" required></label><label>Seconds <input type="number" min="0" max="59" value="0" required></label><button class="clock-primary">Start</button></form>
        <div class="clock-actions clock-timer-actions"></div><p class="clock-note">Keep Luna running to hear the timer.</p>
      </section>
      </div>
      <dialog class="clock-card clock-picker clock-alarm-picker" aria-labelledby="clock-alarm-title">
        <form class="clock-alarm-form"><h2 id="clock-alarm-title">New alarm</h2>
        <p class="clock-wheel-hint">Scroll to set the time</p><div class="clock-alarm-wheels" role="group" aria-label="Alarm time"></div>
        <label>Label <input type="text" maxlength="60" placeholder="Alarm"></label>
        <div class="clock-actions"><button class="clock-secondary clock-cancel-alarm" type="button">Cancel</button><button class="clock-primary">Add alarm</button></div></form>
      </dialog>
      <dialog class="clock-card clock-picker clock-city-picker" aria-labelledby="clock-picker-title"><form method="dialog">
        <h2 id="clock-picker-title">Add city</h2><label>City or time zone <input type="search" autocomplete="off"></label>
        <div class="clock-picker-list"></div><div class="clock-actions clock-city-options">
        <button type="button" class="clock-secondary clock-use-local">Local time</button>
        <button type="button" class="clock-secondary clock-edit-cities">Edit cities</button>
        <button class="clock-secondary">Cancel</button></div>
      </form></dialog>
      <nav class="clock-phone-nav" aria-label="Clock screens"></nav>
    </main>`

  const get = selector => root.querySelector(selector)
  const tabControls = get('.clock-tabs')
  const phoneNav = get('.clock-phone-nav')
  const content = get('.clock-content')
  const worldPanel = get('.clock-world')
  const cityList = get('.clock-city-list')
  const map = get('.clock-map')
  const plane = get('.clock-map-plane')
  const mapPins = get('.clock-map-pins')
  const mapControls = get('.clock-map-controls')
  const meridian = get('.clock-meridian')
  const offsetRuler = get('.clock-offset-ruler')
  const mapPhone = matchMedia('(max-width: 620px)')
  const mapView = { x: .5, y: .5, zoom: 1 }
  const mapPointers = new Map()
  let fixedOffset = null
  let meridianDrag = null
  let mapAnimation = 0
  const picker = get('.clock-city-picker')
  const citySearch = picker.querySelector('input')
  const pickerList = picker.querySelector('.clock-picker-list')
  const timerForm = get('.clock-timer-form')
  const timerActions = get('.clock-timer-actions')
  const timeDigits = [...root.querySelectorAll('.clock-digits span')]
  let mode = 'World'
  let stopwatchStarted = null
  let stopwatchElapsed = 0
  let lastAlarmCheck = Date.now() - 1000
  let audio

  function armAudio() {
    if (!window.AudioContext) return
    try {
      audio ||= new AudioContext()
      audio.resume().catch(() => {})
    } catch { /* Audio is optional. */ }
  }

  function alertUser(message) {
    const alert = get('.clock-alert')
    alert.replaceChildren(document.createTextNode(message), button('Dismiss', () => { alert.hidden = true }))
    alert.hidden = false
    window.electronAPI?.notify?.('Luna Clock', message)?.catch?.(() => {})
    if (audio?.state === 'running') {
      for (const delay of [0, .25, .5]) {
        const oscillator = audio.createOscillator()
        const volume = audio.createGain()
        const start = audio.currentTime + delay
        oscillator.frequency.value = 740
        volume.gain.setValueAtTime(.12, start)
        volume.gain.exponentialRampToValueAtTime(.001, start + .18)
        oscillator.connect(volume).connect(audio.destination)
        oscillator.start(start)
        oscillator.stop(start + .18)
      }
    }
  }

  function show(tab) {
    mode = tab
    for (const panel of root.querySelectorAll('[data-clock-panel]')) panel.hidden = panel.dataset.clockPanel !== tab
    for (const control of tabControls.children) control.setAttribute('aria-pressed', String(control.textContent === tab))
    const activeScreen = tab === 'World' ? worldPanel.dataset.phoneView : tab.toLowerCase()
    for (const item of phoneNav.children) item.setAttribute('aria-pressed', String(item.dataset.screen === activeScreen))
    tick()
  }

  for (const tab of tabs) tabControls.append(button(tab, () => show(tab)))
  get('.clock-use-local').addEventListener('click', () => {
    picker.close()
    selectZone(localZone)
    selectScreen('time')
  })
  get('.clock-edit-cities').addEventListener('click', () => {
    picker.close()
    selectScreen('list')
    cityList.setAttribute('data-editing', '')
    get('.clock-finish-edit').focus()
  })
  get('.clock-finish-edit').addEventListener('click', () => {
    cityList.removeAttribute('data-editing')
    get('.clock-cities .clock-add').focus()
  })
  const screens = { list: 'City list', time: 'Clock face', map: 'Time zone map', alarms: 'Alarms', stopwatch: 'Stopwatch', timer: 'Timer' }
  const screenOrder = Object.keys(screens)

  function selectScreen(view) {
    const previous = mode === 'World' ? worldPanel.dataset.phoneView : mode.toLowerCase()
    if (previous === view) return
    const worldClass = { list: 'cities', time: 'local', map: 'map-card' }[view]
    const tab = worldClass ? 'World' : tabs.find(name => name.toLowerCase() === view)
    if (worldClass) worldPanel.dataset.phoneView = view
    if (view === 'list' && !state.zones.includes(state.selected) && state.zones.length) {
      const now = new Date()
      const localHours = cityOffset(now)
      const nearest = state.zones.reduce((best, zone) =>
        Math.abs(cityOffset(now, zone) - localHours) < Math.abs(cityOffset(now, best) - localHours) ? zone : best)
      selectZone(nearest)
    }
    worldPanel.scrollTop = 0
    show(tab)
    if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
      get(worldClass ? `.clock-world > .clock-${worldClass}` : `[data-clock-panel="${tab}"]`).animate([
        { opacity: .5 }, { opacity: 1 },
      ], { duration: 160, easing: 'ease-out' })
    }
  }

  for (const [view, label] of Object.entries(screens)) {
    const control = button('', () => selectScreen(view))
    control.dataset.screen = view
    control.setAttribute('aria-label', label)
    control.title = label
    control.setAttribute('aria-pressed', String(view === 'time'))
    control.innerHTML = `<svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" aria-hidden="true">${icons[view]}</svg>`
    phoneNav.append(control)
  }
  const requestedScreen = new URLSearchParams(location.search).get('clock')
  let swipeStart
  content.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.pointerType === 'mouse' || !mapPhone.matches ||
      event.target.closest('.clock-map, input, select, textarea')) return
    swipeStart = {
      id: event.pointerId, x: event.clientX, y: event.clientY,
      zone: event.target.closest('button[data-clock-zone]')?.dataset.clockZone,
    }
  })
  content.addEventListener('pointercancel', () => { swipeStart = null })
  content.addEventListener('pointerup', event => {
    if (swipeStart?.id !== event.pointerId) return
    const dx = event.clientX - swipeStart.x
    const dy = event.clientY - swipeStart.y
    const { zone } = swipeStart
    swipeStart = null
    if (zone && Math.abs(dx) < 10 && Math.abs(dy) < 10) {
      selectZone(zone)
      return
    }
    if (Math.abs(dx) < 48 || Math.abs(dx) < Math.abs(dy) * 1.3) return
    const current = mode === 'World' ? worldPanel.dataset.phoneView : mode.toLowerCase()
    const view = screenOrder[screenOrder.indexOf(current) - Math.sign(dx)]
    if (view) selectScreen(view)
  })
  for (const hour12 of [true, false]) {
    const control = button(hour12 ? '12h' : '24h', () => {
      state.hour12 = hour12
      save()
      updateHourControls()
      updateWorld(new Date())
    })
    get('.clock-hours').append(control)
  }

  function updateHourControls() {
    [...get('.clock-hours').children].forEach((control, index) =>
      control.setAttribute('aria-pressed', String(index === (state.hour12 ? 0 : 1))))
  }

  function selectZone(zone) {
    if (state.selected === zone && fixedOffset === null) return
    fixedOffset = null
    state.selected = zone
    save()
    centerMap(false)
    updateWorld(new Date())
  }

  const clamp = (value, min, max) => Math.max(min, Math.min(max, value))
  const minimumOffset = -12
  const maximumOffset = 14
  const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)')

  function cityOffset(date = new Date(), zone = state.selected) {
    const match = timeOffset(date, zone).match(/([+-])(\d+)(?::(\d+))?/)
    return match ? (match[1] === '-' ? -1 : 1) * (Number(match[2]) + Number(match[3] || 0) / 60) : 0
  }

  function offsetLabel(offset) {
    const minutes = Math.round(Math.abs(offset) * 60)
    if (!minutes) return 'GMT'
    return 'GMT' + (offset < 0 ? '−' : '+') + Math.floor(minutes / 60) + (minutes % 60 ? ':' + pad(minutes % 60) : '')
  }

  function offsetLongitude() {
    // Named cities use their measured longitude. Fixed offsets use 15° per hour.
    return ((fixedOffset === null ? cities[state.selected]?.[0] ?? cityOffset() * 15 : fixedOffset * 15) + 180) / 360
  }

  function mapSize() {
    const width = map.clientWidth
    const height = map.clientHeight
    const worldWidth = Math.max(width * (mapPhone.matches ? 2 : 1), height * 2) * mapView.zoom
    return { width, height, worldWidth, worldHeight: worldWidth / 2 }
  }

  function renderMapView() {
    const { width, height, worldWidth, worldHeight } = mapSize()
    if (!width || !height) return
    mapView.x = ((mapView.x % 1) + 1) % 1
    const marginY = height / (2 * worldHeight)
    mapView.y = clamp(mapView.y, marginY, 1 - marginY)
    plane.style.width = worldWidth + 'px'
    plane.style.left = width / 2 - mapView.x * worldWidth + 'px'
    plane.style.top = height / 2 - mapView.y * worldHeight + 'px'
    if (!meridianDrag) {
      const distance = offsetLongitude() - mapView.x
      meridian.style.left = clamp(width / 2 + (distance - Math.round(distance)) * worldWidth, 10, width - 10) + 'px'
    }
    // Duplicate pins use the same coordinates on wrapped copies of the world.
    const positions = [...mapPins.children].map(pin => {
      const x = Number(pin.dataset.x)
      return { pin, x: x + Math.round(mapView.x - x), y: Number(pin.dataset.y) }
    })
    for (const { pin, x, y } of positions) {
      pin.style.left = x * 100 + '%'
      const spacing = Math.min(...positions.filter(other => other.pin !== pin)
        .map(other => Math.hypot((x - other.x) * worldWidth, (y - other.y) * worldHeight)))
      pin.style.setProperty('--clock-pin-size', clamp(spacing - 1, 8, 36) + 'px')
      const onScreen = Math.abs(x - mapView.x) * worldWidth <= width / 2
        && Math.abs(y - mapView.y) * worldHeight <= height / 2
      pin.tabIndex = onScreen ? 0 : -1
    }
  }

  function centerMap(resetZoom) {
    cancelAnimationFrame(mapAnimation)
    if (resetZoom) mapView.zoom = 1
    const point = cities[state.selected]
    mapView.x = offsetLongitude()
    mapView.y = fixedOffset === null && point ? (90 - point[1]) / 180 : .5
    renderMapView()
  }

  function settleMeridian(lineFrom) {
    cancelAnimationFrame(mapAnimation)
    const from = mapView.x
    const distance = offsetLongitude() - from
    const delta = distance - Math.round(distance)
    if (reduceMotion.matches || (lineFrom === undefined && Math.abs(delta) < .0001)) {
      mapView.x = from + delta
      renderMapView()
      return
    }
    const start = performance.now()
    function frame(now) {
      const fraction = Math.min((now - start) / 310, 1)
      const progress = 1 - (1 - fraction) ** 3
      mapView.x = from + delta * progress
      renderMapView()
      if (lineFrom !== undefined) meridian.style.left = lineFrom + (map.clientWidth / 2 - lineFrom) * progress + 'px'
      if (fraction < 1) mapAnimation = requestAnimationFrame(frame)
    }
    mapAnimation = requestAnimationFrame(frame)
  }

  function renderOffsetRuler(offset, base) {
    const first = clamp(Math.round(base) - 2, minimumOffset, maximumOffset - 4)
    if (Number(offsetRuler.dataset.first) !== first) {
      const restoreFocus = offsetRuler.contains(document.activeElement)
      offsetRuler.dataset.first = String(first)
      offsetRuler.replaceChildren(...Array.from({ length: 5 }, (_, index) => {
        const value = first + index
        const tick = button(offsetLabel(value), () => {
          fixedOffset = value
          updateMapTime(new Date())
          settleMeridian()
        })
        tick.dataset.offset = String(value)
        return tick
      }))
      if (restoreFocus) offsetRuler.querySelector(`[data-offset="${Math.round(offset)}"]`)?.focus({ preventScroll: true })
    }
    for (const tick of offsetRuler.children) {
      tick.setAttribute('aria-pressed', String(Number(tick.dataset.offset) === Math.round(offset)))
    }
  }

  function updateMapTime(date) {
    const offset = fixedOffset ?? cityOffset(date)
    const label = offsetLabel(offset)
    const caption = get('.clock-map-caption')
    if (caption.dataset.offset !== undefined && Number(caption.dataset.offset) !== offset && !reduceMotion.matches) {
      get('.clock-map-time').animate([{ opacity: .65, transform: 'translateY(3px)' }, { opacity: 1, transform: 'translateY(0)' }], { duration: 180 })
    }
    caption.dataset.offset = String(offset)
    get('.clock-map-offset').textContent = label
    get('.clock-map-caption-offset').textContent = label
    get('.clock-map-city').textContent = fixedOffset === null ? city(state.selected) : 'Fixed offset'
    get('.clock-map-time').textContent = fixedOffset === null ? clockTime(date, state.selected)
      : clockTime(new Date(+date + offset * 3600000), 'UTC')
    meridian.setAttribute('aria-valuenow', String(offset))
    meridian.setAttribute('aria-valuetext', label)
    meridian.querySelector('i').hidden = fixedOffset === null
    renderOffsetRuler(offset, meridianDrag?.offset ?? offset)
    for (const pin of mapPins.children) {
      pin.setAttribute('aria-pressed', String(fixedOffset === null && pin.dataset.zone === state.selected))
    }
  }

  meridian.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.button !== 0) return
    cancelAnimationFrame(mapAnimation)
    const bounds = map.getBoundingClientRect()
    const line = meridian.getBoundingClientRect()
    meridianDrag = {
      pointer: event.pointerId, startX: event.clientX, width: bounds.width,
      startLeft: line.left + line.width / 2 - bounds.left, offset: fixedOffset ?? cityOffset(),
      original: fixedOffset,
    }
    meridian.setPointerCapture(event.pointerId)
    meridian.classList.add('is-scrubbing')
  })
  meridian.addEventListener('pointermove', event => {
    if (meridianDrag?.pointer !== event.pointerId) return
    const { startX, startLeft, width, offset } = meridianDrag
    const dx = event.clientX - startX
    if (Math.abs(dx) < 4 && !meridianDrag.moved) return
    meridianDrag.moved = true
    const step = Math.max(24, width / 7)
    const movement = clamp(dx, (minimumOffset - offset) * step, (maximumOffset - offset) * step)
    fixedOffset = clamp(Math.round(offset + movement / step), minimumOffset, maximumOffset)
    meridian.style.left = clamp(startLeft + movement, 10, width - 10) + 'px'
    updateMapTime(new Date())
  })
  function finishMeridianDrag(event) {
    if (meridianDrag?.pointer !== event.pointerId) return
    const { moved, original } = meridianDrag
    const lineFrom = parseFloat(meridian.style.left)
    meridianDrag = null
    meridian.classList.remove('is-scrubbing')
    if (event.type === 'pointercancel') fixedOffset = original
    updateMapTime(new Date())
    if (moved) settleMeridian(Number.isFinite(lineFrom) ? lineFrom : undefined)
  }
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) meridian.addEventListener(type, finishMeridianDrag)
  meridian.addEventListener('keydown', event => {
    const offset = fixedOffset ?? cityOffset()
    let next
    if (event.key === 'ArrowLeft' || event.key === 'ArrowDown') next = Math.ceil(offset) - 1
    else if (event.key === 'ArrowRight' || event.key === 'ArrowUp') next = Math.floor(offset) + 1
    else if (event.key === 'Home') next = minimumOffset
    else if (event.key === 'End') next = maximumOffset
    else return
    event.preventDefault()
    fixedOffset = clamp(next, minimumOffset, maximumOffset)
    updateMapTime(new Date())
    settleMeridian()
  })

  function moveMap(dx, dy) {
    cancelAnimationFrame(mapAnimation)
    const { worldWidth, worldHeight } = mapSize()
    if (!worldWidth || !worldHeight) return
    mapView.x -= dx / worldWidth
    mapView.y -= dy / worldHeight
    renderMapView()
  }

  function zoomMap(factor, atX = map.clientWidth / 2, atY = map.clientHeight / 2) {
    const before = mapSize()
    if (!before.width || !before.height) return
    mapView.zoom = clamp(mapView.zoom * factor, 1, 5)
    const after = mapSize()
    mapView.x += (atX - before.width / 2) * (1 / before.worldWidth - 1 / after.worldWidth)
    mapView.y += (atY - before.height / 2) * (1 / before.worldHeight - 1 / after.worldHeight)
    renderMapView()
  }

  function renderMapPins() {
    mapPins.replaceChildren()
    for (const zone of new Set([localZone, ...state.zones, state.selected])) {
      const point = cities[zone]
      if (!point) continue
      const [longitude, latitude] = point
      const pin = button('', () => {
        if (fixedOffset === null && state.selected === zone) centerMap(false)
        else selectZone(zone)
      }, 'clock-map-marker')
      pin.dataset.zone = zone
      pin.dataset.x = String((longitude + 180) / 360)
      pin.dataset.y = String((90 - latitude) / 180)
      pin.style.top = Number(pin.dataset.y) * 100 + '%'
      pin.setAttribute('aria-label', 'Show time in ' + city(zone))
      pin.title = city(zone)
      mapPins.append(pin)
    }
    renderMapView()
  }

  for (const [label, symbol, action] of [
    ['Zoom in', '+', () => zoomMap(1.3)],
    ['Zoom out', '−', () => zoomMap(1 / 1.3)],
    ['Recenter map', '⌖', () => centerMap(true)],
  ]) {
    const control = button(symbol, action)
    control.setAttribute('aria-label', label)
    control.title = label
    mapControls.append(control)
  }
  map.addEventListener('keydown', event => {
    if (event.target !== map) return
    const direction = { ArrowLeft: [42, 0], ArrowRight: [-42, 0], ArrowUp: [0, 42], ArrowDown: [0, -42] }[event.key]
    if (direction) moveMap(...direction)
    else if (event.key === '+' || event.key === '=') zoomMap(1.3)
    else if (event.key === '-') zoomMap(1 / 1.3)
    else if (event.key === 'Home') centerMap(true)
    else return
    event.preventDefault()
  })
  map.addEventListener('wheel', event => {
    if (!event.ctrlKey && document.activeElement !== map) return
    event.preventDefault()
    const bounds = map.getBoundingClientRect()
    zoomMap(Math.exp(-event.deltaY / 500), event.clientX - bounds.left, event.clientY - bounds.top)
  }, { passive: false })

  map.addEventListener('pointerdown', event => {
    if (event.button !== 0 || event.target.closest('button, [role="slider"]') || meridianDrag || mapPointers.size >= 2) return
    mapPointers.set(event.pointerId, { x: event.clientX, y: event.clientY })
    map.setPointerCapture(event.pointerId)
    map.classList.add('is-panning')
  })
  map.addEventListener('pointermove', event => {
    const previous = mapPointers.get(event.pointerId)
    if (!previous) return
    const current = { x: event.clientX, y: event.clientY }
    const other = [...mapPointers].find(([id]) => id !== event.pointerId)?.[1]
    if (other) {
      const before = Math.hypot(previous.x - other.x, previous.y - other.y)
      const after = Math.hypot(current.x - other.x, current.y - other.y)
      const bounds = map.getBoundingClientRect()
      if (before > 8 && after > 8) {
        zoomMap(after / before, (previous.x + other.x) / 2 - bounds.left, (previous.y + other.y) / 2 - bounds.top)
      }
    }
    const count = mapPointers.size
    moveMap((current.x - previous.x) / count, (current.y - previous.y) / count)
    mapPointers.set(event.pointerId, current)
  })
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    map.addEventListener(type, event => {
      mapPointers.delete(event.pointerId)
      if (!mapPointers.size) map.classList.remove('is-panning')
    })
  }
  new ResizeObserver(renderMapView).observe(map)

  function renderCities() {
    cityList.replaceChildren()
    for (const zone of [...new Set([localZone, ...state.zones])]) {
      const row = document.createElement('div')
      row.className = 'clock-city-row'
      if (zone === localZone && !state.zones.includes(zone)) row.classList.add('clock-device-city')
      row.dataset.zone = zone
      const control = button('', () => selectZone(zone), 'clock-city')
      control.dataset.clockZone = zone
      control.innerHTML = '<span><small></small><strong></strong></span><time><span class="clock-city-time"></span><span class="clock-city-period"></span></time>'
      control.querySelector('strong').textContent = zone === localZone ? city(zone) + ' · Local' : city(zone)
      const daylight = document.createElement('span')
      daylight.className = 'clock-daylight'
      daylight.setAttribute('aria-hidden', 'true')
      row.append(control, daylight)
      if (state.zones.includes(zone)) {
        const remove = button('×', () => {
          state.zones = state.zones.filter(item => item !== zone)
          if (state.selected === zone) {
            state.selected = localZone
            centerMap(false)
          }
          save()
          renderCities()
        }, 'clock-remove')
        remove.setAttribute('aria-label', 'Remove ' + city(zone))
        row.append(remove)
      }
      cityList.append(row)
    }
    for (const strip of root.querySelectorAll('.clock-city-strip')) {
      strip.replaceChildren(...state.zones.slice(0, 5).map((zone, index) => {
        const shortcut = button(city(zone).slice(0, 2), () => selectZone(zone))
        shortcut.dataset.zone = zone
        shortcut.dataset.clockZone = zone
        if (cityPhotos[zone]) {
          const photo = document.createElement('img')
          photo.src = new URL(cityPhotos[zone] + '.webp', assets).href
          photo.alt = ''
          photo.addEventListener('error', () => photo.replaceWith(city(zone).slice(0, 2)))
          shortcut.replaceChildren(photo)
        }
        shortcut.style.setProperty('--clock-chip', String(index))
        shortcut.setAttribute('aria-label', city(zone))
        shortcut.title = city(zone)
        return shortcut
      }))
    }
    renderMapPins()
    updateWorld(new Date())
  }

  function updateWorld(date) {
    for (const row of cityList.children) {
      const { zone } = row.dataset
      row.querySelector('button').setAttribute('aria-pressed', String(zone === state.selected))
      row.querySelector('small').textContent = timeOffset(date, zone)
      const parts = format(zone, {
        hour: '2-digit', minute: '2-digit', hourCycle: state.hour12 ? 'h12' : 'h23',
      }).formatToParts(date)
      row.querySelector('.clock-city-time').textContent = parts.filter(part => part.type !== 'dayPeriod').map(part => part.value).join('').trim()
      row.querySelector('.clock-city-period').textContent = parts.find(part => part.type === 'dayPeriod')?.value || ''
      const hour = Number(format(zone, { hour: 'numeric', hourCycle: 'h23' }).formatToParts(date).find(part => part.type === 'hour')?.value)
      row.querySelector('.clock-daylight').textContent = hour >= 6 && hour < 18 ? '☀' : '☾'
    }
    for (const shortcut of root.querySelectorAll('.clock-city-strip button')) {
      shortcut.setAttribute('aria-pressed', String(shortcut.dataset.zone === state.selected))
    }
    const zone = state.selected
    const parts = Object.fromEntries(format(zone, {
      hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: state.hour12 ? 'h12' : 'h23',
    }).formatToParts(date).map(part => [part.type, part.value]))
    timeDigits[0].textContent = parts.hour
    timeDigits[1].textContent = parts.minute
    const seconds = get('.clock-seconds')
    seconds.textContent = [parts.second, parts.dayPeriod].filter(Boolean).join(' ')
    seconds.dataset.before = pad((Number(parts.second) + 59) % 60)
    seconds.dataset.after = pad((Number(parts.second) + 1) % 60)
    get('.clock-digits').setAttribute('aria-label', clockTime(date, zone))
    const dateParts = Object.fromEntries(format(zone, { weekday: 'short', day: 'numeric', month: 'short' }).formatToParts(date).map(part => [part.type, part.value]))
    get('.clock-date').textContent = dateParts.weekday + ',\n' + dateParts.day + ' ' + dateParts.month
    get('.clock-mode').textContent = zone === localZone ? 'Local time' : 'Selected city'
    get('.clock-place').textContent = places[zone]?.join(',\n') || city(zone)
    get('.clock-region').textContent = region(zone) + ' · ' + timeOffset(date, zone)
    const daylight = daylightFor(date, zone)
    const solar = get('.clock-solar')
    solar.hidden = !daylight
    if (daylight) {
      solar.querySelector('span').textContent = '☀ ' + Math.floor(daylight.duration / 60) + 'h ' + pad(daylight.duration % 60) + 'm'
      solar.querySelector('small').textContent = clockTime(daylight.rise, zone) + ' – ' + clockTime(daylight.set, zone)
      solar.title = 'Approximate daylight, sunrise and sunset'
    }
    updateMapTime(date)
  }

  function filterCities() {
    const query = citySearch.value.trim().toLowerCase()
    const matches = zones.filter(zone => !state.zones.includes(zone) &&
      zone.replaceAll('_', ' ').toLowerCase().includes(query)).slice(0, 32)
    pickerList.replaceChildren(...matches.map(zone => button(city(zone) + ' · ' + region(zone), () => {
      state.zones.push(zone)
      state.selected = zone
      save()
      renderCities()
      centerMap(false)
      picker.close()
    })))
    if (!matches.length) pickerList.textContent = 'No matching cities or time zones.'
  }

  for (const add of worldPanel.querySelectorAll('.clock-add')) add.addEventListener('click', () => {
    citySearch.value = ''
    filterCities()
    picker.showModal()
    citySearch.focus()
  })
  citySearch.addEventListener('input', filterCities)
  citySearch.addEventListener('keydown', event => {
    if (event.key === 'Enter') { event.preventDefault(); pickerList.querySelector('button')?.click() }
  })

  const alarmForm = get('.clock-alarm-form')
  const alarmPicker = get('.clock-alarm-picker')
  const alarmWheels = get('.clock-alarm-wheels')
  let alarmTime

  function timeWheel(label, options, initial) {
    const column = document.createElement('div')
    column.className = 'clock-wheel-column'
    const caption = document.createElement('span')
    caption.className = 'clock-wheel-caption'
    caption.textContent = label

    const wheel = document.createElement('div')
    wheel.className = 'clock-time-wheel'
    wheel.tabIndex = 0
    wheel.setAttribute('role', 'spinbutton')
    wheel.setAttribute('aria-label', label)
    wheel.setAttribute('aria-valuemin', String(options[0].value))
    wheel.setAttribute('aria-valuemax', String(options.at(-1).value))
    const rows = options.map(option => {
      const row = document.createElement('div')
      row.className = 'clock-wheel-row'
      row.textContent = option.text
      row.setAttribute('aria-hidden', 'true')
      wheel.append(row)
      return row
    })
    column.append(caption, wheel)
    alarmWheels.append(column)

    const rowHeight = () => rows[0].getBoundingClientRect().height
    const indexAtScroll = () => Math.max(0, Math.min(rows.length - 1, Math.round(wheel.scrollTop / rowHeight())))
    let selected = -1

    function update() {
      const index = indexAtScroll()
      if (index === selected) return
      rows[selected]?.classList.remove('is-selected')
      rows[index].classList.add('is-selected')
      selected = index
      wheel.setAttribute('aria-valuenow', String(options[index].value))
      wheel.setAttribute('aria-valuetext', options[index].text)
    }

    function goTo(index) {
      wheel.scrollTop = Math.max(0, Math.min(rows.length - 1, index)) * rowHeight()
      update()
    }

    rows.forEach((row, index) => row.addEventListener('click', () => {
      wheel.focus({ preventScroll: true })
      goTo(index)
    }))
    wheel.addEventListener('scroll', update, { passive: true })
    wheel.addEventListener('keydown', event => {
      const index = indexAtScroll()
      const target = {
        ArrowUp: index + 1, ArrowDown: index - 1, PageUp: index + 5, PageDown: index - 5,
        Home: 0, End: rows.length - 1,
      }[event.key]
      if (target === undefined) return
      event.preventDefault()
      goTo(target)
    })
    goTo(options.findIndex(option => option.value === initial))
    return { wheel, value: () => options[indexAtScroll()].value }
  }

  get('.clock-open-alarm').addEventListener('click', () => {
    alarmPicker.showModal()
    alarmWheels.replaceChildren()
    const nextMinute = new Date(Date.now() + 60_000)
    const numbers = (count, start = 0) => Array.from({ length: count }, (_, i) => ({ value: i + start, text: pad(i + start) }))
    const hour = timeWheel('Hours', state.hour12 ? numbers(12, 1) : numbers(24),
      state.hour12 ? nextMinute.getHours() % 12 || 12 : nextMinute.getHours())
    const minute = timeWheel('Minutes', numbers(60), nextMinute.getMinutes())
    const period = state.hour12 ? timeWheel('AM or PM', [{ value: 0, text: 'AM' }, { value: 1, text: 'PM' }],
      Number(nextMinute.getHours() >= 12)) : null
    alarmTime = () => `${pad(period ? hour.value() % 12 + period.value() * 12 : hour.value())}:${pad(minute.value())}`
    hour.wheel.focus({ preventScroll: true })
  })
  get('.clock-cancel-alarm').addEventListener('click', () => alarmPicker.close())
  alarmForm.addEventListener('submit', event => {
    event.preventDefault()
    const label = alarmForm.querySelector('input')
    state.alarms.push({ time: alarmTime(), label: label.value.trim() || 'Alarm', enabled: true, last: null })
    armAudio()
    save()
    renderAlarms()
    alarmForm.reset()
    alarmPicker.close()
  })

  function renderAlarms() {
    const list = get('.clock-alarm-list')
    list.replaceChildren()
    if (!state.alarms.length) list.textContent = 'No alarms set.'
    for (const alarm of state.alarms) {
      const row = document.createElement('div')
      row.className = 'clock-alarm-row'
      const name = document.createElement('span')
      const time = document.createElement('strong')
      time.textContent = alarm.time
      const label = document.createElement('small')
      label.textContent = alarm.label
      name.append(time, label)
      const toggle = button(alarm.enabled ? 'On' : 'Off', () => {
        armAudio()
        alarm.enabled = !alarm.enabled
        toggle.textContent = alarm.enabled ? 'On' : 'Off'
        toggle.setAttribute('aria-pressed', String(alarm.enabled))
        save()
      }, 'clock-secondary')
      toggle.setAttribute('aria-label', 'Enable ' + alarm.label + ' at ' + alarm.time)
      toggle.setAttribute('aria-pressed', String(alarm.enabled))
      const remove = button('Remove', () => {
        state.alarms = state.alarms.filter(item => item !== alarm)
        save()
        renderAlarms()
      }, 'clock-secondary')
      remove.setAttribute('aria-label', 'Remove ' + alarm.label + ' at ' + alarm.time)
      row.append(name, toggle, remove)
      list.append(row)
    }
  }

  function stopwatchNow() {
    return stopwatchElapsed + (stopwatchStarted === null ? 0 : performance.now() - stopwatchStarted)
  }

  const stopwatchActions = get('.clock-stopwatch-actions')
  const stopwatchToggle = button('Start', () => {
    if (stopwatchStarted === null) stopwatchStarted = performance.now()
    else {
      stopwatchElapsed = stopwatchNow()
      stopwatchStarted = null
    }
    stopwatchToggle.textContent = stopwatchStarted === null ? 'Resume' : 'Pause'
    lap.disabled = stopwatchStarted === null
    tick()
  }, 'clock-primary')
  const lap = button('Lap', () => {
    const row = document.createElement('li')
    row.textContent = elapsed(stopwatchNow(), true)
    get('.clock-laps').append(row)
  }, 'clock-secondary')
  lap.disabled = true
  stopwatchActions.append(stopwatchToggle, lap, button('Reset', () => {
    stopwatchStarted = null
    stopwatchElapsed = 0
    stopwatchToggle.textContent = 'Start'
    lap.disabled = true
    get('.clock-laps').replaceChildren()
    tick()
  }, 'clock-secondary'))

  function timerDuration() {
    const [hours, minutes, seconds] = [...timerForm.querySelectorAll('input')].map(input =>
      input.validity.valid ? input.valueAsNumber : 0)
    return (hours * 3600 + minutes * 60 + seconds) * 1000
  }

  timerForm.addEventListener('input', tick)
  timerForm.addEventListener('submit', event => {
    event.preventDefault()
    const ms = timerDuration()
    if (!ms) return
    armAudio()
    state.timerEnd = Date.now() + ms
    state.timerLeft = 0
    save()
    renderTimer()
    tick()
  })
  const pauseTimer = button('Pause', () => {
    if (state.timerEnd) {
      state.timerLeft = Math.max(0, state.timerEnd - Date.now())
      state.timerEnd = null
    } else {
      armAudio()
      state.timerEnd = Date.now() + state.timerLeft
      state.timerLeft = 0
    }
    save()
    renderTimer()
    tick()
  }, 'clock-primary')
  timerActions.append(pauseTimer, button('Reset', () => {
    state.timerEnd = null
    state.timerLeft = 0
    save()
    renderTimer()
    tick()
  }, 'clock-secondary'))

  function renderTimer() {
    timerForm.hidden = Boolean(state.timerEnd || state.timerLeft)
    timerActions.hidden = !timerForm.hidden
    pauseTimer.textContent = state.timerEnd ? 'Pause' : 'Resume'
  }

  function checkAlarms(now) {
    if (now - lastAlarmCheck < 1000) return
    const previous = lastAlarmCheck
    lastAlarmCheck = now
    for (const alarm of state.alarms) {
      if (!alarm.enabled) continue
      const [hour, minute] = alarm.time.split(':').map(Number)
      const due = new Date(now)
      due.setHours(hour, minute, 0, 0)
      if (+due > previous && +due <= now && now - due <= 60_000 && alarm.last !== due.toDateString()) {
        alarm.last = due.toDateString()
        save()
        alertUser(alarm.label)
      }
    }
  }

  function tick() {
    const now = Date.now()
    checkAlarms(now)
    if (state.timerEnd && state.timerEnd <= now) {
      state.timerEnd = null
      save()
      renderTimer()
      alertUser('Timer finished')
    }
    if (root.classList.contains('is-hidden')) return
    if (mode === 'World') {
      const second = Math.floor(now / 1000)
      if (second !== lastWorldSecond) {
        lastWorldSecond = second
        updateWorld(new Date(now))
      }
    }
    if (mode === 'Stopwatch') get('.clock-stopwatch-time').textContent = elapsed(stopwatchNow(), true)
    if (mode === 'Timer') {
      const remaining = state.timerEnd ? state.timerEnd - now : state.timerLeft || timerDuration()
      get('.clock-timer-time').textContent = elapsed(Math.ceil(remaining / 1000) * 1000)
    }
  }

  let lastWorldSecond = -1
  updateHourControls()
  renderCities()
  centerMap(true)
  renderAlarms()
  renderTimer()
  show('World')
  if (screenOrder.includes(requestedScreen) && mapPhone.matches) selectScreen(requestedScreen)
  let ticker
  function scheduleTick() {
    tick()
    const showStopwatch = mode === 'Stopwatch' && !root.classList.contains('is-hidden')
    ticker = setTimeout(scheduleTick, showStopwatch ? 50 : 250)
  }
  scheduleTick()
  window.addEventListener('pagehide', () => clearTimeout(ticker))
  window.addEventListener('pageshow', event => { if (event.persisted) scheduleTick() })
})()
