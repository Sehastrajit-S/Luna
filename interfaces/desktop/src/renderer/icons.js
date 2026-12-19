/**
 * Shared vector icons. The UI never uses emoji or symbol characters as icons; use these instead.
 *   lunaIcon('play')            → SVG markup, sized 1em (follows the font size), coloured by currentColor
 *   lunaIcon.node('play', 16)   → the same as an element
 *   <span data-icon="mic">      → filled in when the page loads
 */
'use strict'

;(function () {
  const solid = d => `<path d="${d}" fill="currentColor" stroke="none"/>`
  const CLOUD = '<path d="M7 18.5a4 4 0 0 1-.4-8 5.5 5.5 0 0 1 10.6-1.2A4.6 4.6 0 0 1 17 18.5z" class="wx-c-cloud"/>'
  const HIGH_CLOUD = '<path d="M7 15a3.8 3.8 0 0 1-.4-7.6 5.5 5.5 0 0 1 10.6-.9A4.3 4.3 0 0 1 17 15z" class="wx-c-cloud"/>'
  const PATHS = {
    // Playback
    play: solid('M8 5.8v12.4a.8.8 0 0 0 1.2.7l10-6.2a.8.8 0 0 0 0-1.4l-10-6.2A.8.8 0 0 0 8 5.8z'),
    pause: '<rect x="6.5" y="5" width="4" height="14" rx="1.2" fill="currentColor" stroke="none"/><rect x="13.5" y="5" width="4" height="14" rx="1.2" fill="currentColor" stroke="none"/>',
    next: solid('M5.5 6.4v11.2a.8.8 0 0 0 1.2.7l8.6-5.6a.8.8 0 0 0 0-1.4L6.7 5.7a.8.8 0 0 0-1.2.7z') + '<rect x="16.5" y="5.5" width="2.6" height="13" rx="1" fill="currentColor" stroke="none"/>',
    prev: solid('M18.5 6.4v11.2a.8.8 0 0 1-1.2.7l-8.6-5.6a.8.8 0 0 1 0-1.4l8.6-5.6a.8.8 0 0 1 1.2.7z') + '<rect x="4.9" y="5.5" width="2.6" height="13" rx="1" fill="currentColor" stroke="none"/>',
    music: '<path d="M9 18V6l11-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="17.5" cy="16" r="2.5"/>',
    // General
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    x: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    warn: '<path d="M12 4l9 15.5H3z"/><path d="M12 10v4.5M12 17h.01"/>',
    sparkle: '<path d="M12 3.5l2 6.5 6.5 2-6.5 2-2 6.5-2-6.5-6.5-2 6.5-2z"/>',
    calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="3.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
    alarm: '<circle cx="12" cy="13" r="7.5"/><path d="M12 9v4l2.5 2M3.5 6.5l3-2.7M20.5 6.5l-3-2.7"/>',
    clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6L7 7M17 17l1.4 1.4M5.6 18.4L7 17M17 7l1.4-1.4"/>',
    diamond: '<path d="M12 4l8 8-8 8-8-8z"/>',
    list: '<path d="M8.5 6.5h11M8.5 12h11M8.5 17.5h11M4.5 6.5h.01M4.5 12h.01M4.5 17.5h.01"/>',
    tasks: '<rect x="4" y="4" width="16" height="16" rx="4.5"/><path d="M8.5 12.2l2.4 2.4 4.6-4.8"/>',
    pen: '<path d="M4.5 19.5l1-4L15.8 5.2a2 2 0 0 1 2.9 2.9L8.5 18.5z"/><path d="M14 7l3 3"/>',
    mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
    devices: '<rect x="3" y="5" width="13" height="10" rx="2"/><path d="M6 19h6M9.5 15v4"/><rect x="17" y="10" width="4.5" height="9" rx="1.2"/>',
    barcode: '<path d="M4 6v12M7.5 6v12M11 6v12M13.5 6v12M17 6v12M20 6v12"/>',
    eye: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
    news: '<rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="M7 9h5v4H7zM15 9h2.5M15 13h2.5M7 16h10.5"/>',
    library: '<rect x="3.5" y="4" width="4.2" height="16" rx="1.2"/><rect x="9.7" y="4" width="4.2" height="16" rx="1.2"/><path d="M15.8 5.6l3.4-.9 3 14.6-3.4.9z"/>',
    pie: '<path d="M12 3.5a8.5 8.5 0 1 0 8.5 8.5H12z"/><path d="M15.5 3.8a8.5 8.5 0 0 1 4.7 4.7h-4.7z"/>',
    mail: '<rect x="3.5" y="5.5" width="17" height="13" rx="3"/><path d="M5 8l7 5 7-5"/>',
    grid: '<rect x="4" y="4" width="7" height="7" rx="1.2"/><rect x="13" y="4" width="7" height="7" rx="1.2"/><rect x="4" y="13" width="7" height="7" rx="1.2"/><rect x="13" y="13" width="7" height="7" rx="1.2"/>',
    branch: '<circle cx="7" cy="5.5" r="2"/><circle cx="7" cy="18.5" r="2"/><circle cx="17" cy="8.5" r="2"/><path d="M7 7.5v9M17 10.5c0 3.5-5 3-10 4.5"/>',
    globe: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.4 2.4 3.5 5.3 3.5 8.5s-1.1 6.1-3.5 8.5c-2.4-2.4-3.5-5.3-3.5-8.5s1.1-6.1 3.5-8.5z"/>',
    tag: '<path d="M4 5.5A1.5 1.5 0 0 1 5.5 4H12l8 8-8 8-8-8z"/><path d="M8.5 8.5h.01"/>',
    income: '<path d="M12 5v13M6.5 12.5L12 18l5.5-5.5"/>',
    // Budget categories (names are stored in the database: at most 8 characters)
    cart: '<path d="M3 4.5h2.5l2 10.5h10l2-7.5H6.2"/><circle cx="9" cy="19" r="1.4"/><circle cx="16" cy="19" r="1.4"/>',
    dining: '<path d="M7 3.5V20.5M4.5 3.5V8a2.5 2.5 0 0 0 5 0V3.5M17 20.5v-17c-2.2 1-3.5 3.5-3.5 6.5v3.5H17"/>',
    car: '<path d="M4 16.5v-4L6 7a2 2 0 0 1 1.9-1.5h8.2A2 2 0 0 1 18 7l2 5.5v4zM4.5 12h15M7 14.5h.01M17 14.5h.01M6 16.5v2M18 16.5v2"/>',
    home: '<path d="M4 11l8-7 8 7v8a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19z"/><path d="M9.5 20.5v-6h5v6"/>',
    bulb: '<path d="M9 17c0-2-3-3.5-3-7.5a6 6 0 0 1 12 0c0 4-3 5.5-3 7.5zM10 20.5h4"/>',
    bag: '<path d="M5.5 8h13l1 12.5h-15z"/><path d="M9 10.5V7a3 3 0 0 1 6 0v3.5"/>',
    health: '<path d="M12 20S4 15 4 9.5A4.3 4.3 0 0 1 12 7.2a4.3 4.3 0 0 1 8 2.3C20 15 12 20 12 20z"/>',
    film: '<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M8 5v14M16 5v14M3.5 9.5H8M3.5 14.5H8M16 9.5h4.5M16 14.5h4.5"/>',
    box: '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/>',
    paw: '<path d="M8 17c0-2.5 2-4.5 4-4.5s4 2 4 4.5c0 3-2.5 2-4 2s-4 1-4-2z"/><circle cx="6" cy="11" r="1.5"/><circle cx="9.5" cy="7" r="1.5"/><circle cx="14.5" cy="7" r="1.5"/><circle cx="18" cy="11" r="1.5"/>',
    plane: '<path d="M21 3L3 10.5l6.5 3L12.5 20z"/><path d="M21 3L9.5 13.5"/>',
    gift: '<rect x="4" y="9" width="16" height="11" rx="1.5"/><path d="M4 13h16M12 9v11M12 9S7 9 7.5 6 12 5.5 12 9zM12 9s5 0 4.5-3S12 5.5 12 9z"/>',
    book: '<path d="M12 6.5C10 5 7 4.5 4 5v13c3-.5 6 0 8 1.5 2-1.5 5-2 8-1.5V5c-3-.5-6 0-8 1.5zM12 6.5v13"/>',
    // Weather
    'wx-sun': '<g class="wx-c-sun"><circle cx="12" cy="12" r="4.5" fill="currentColor"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/></g>',
    'wx-moon': '<path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z" class="wx-c-moon"/>',
    'wx-partly': '<g class="wx-c-sun"><circle cx="15.5" cy="8" r="3.5" fill="currentColor"/><path d="M15.5 1.8v1.2M21.7 8h-1.2M19.9 3.6l-.9.9M11.1 3.6l.9.9"/></g>' + CLOUD,
    'wx-cloud': CLOUD,
    'wx-fog': HIGH_CLOUD + '<path d="M5 18h14M7.5 21h9"/>',
    'wx-drizzle': HIGH_CLOUD + '<path d="M9 18v1.5M15 18v1.5" class="wx-c-rain"/>',
    'wx-rain': HIGH_CLOUD + '<path d="M8.5 17.5l-1 3.5M12.5 17.5l-1 3.5M16.5 17.5l-1 3.5" class="wx-c-rain"/>',
    'wx-snow': HIGH_CLOUD + '<path d="M8 18.5h.01M12 18.5h.01M16 18.5h.01M10 21.5h.01M14 21.5h.01" stroke-width="2.4"/>',
    'wx-storm': HIGH_CLOUD + '<path d="M12.8 12.5L9.5 17.5h2.7l-1 4.5 4-6h-2.7z" fill="currentColor" class="wx-c-sun"/>',
    thermometer: '<path d="M10 14V5.5a2 2 0 0 1 4 0V14a4 4 0 1 1-4 0z"/><path d="M12 9v8"/>',
    drop: '<path d="M12 3.5s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11z"/>',
    wind: '<path d="M3 9h11a2.5 2.5 0 1 0-2.5-2.5M3 13h15.5a2.5 2.5 0 1 1-2.5 2.5M3 17h8a2 2 0 1 1-2 2"/>',
    sunset: '<path d="M3 18h18M6.5 18a5.5 5.5 0 0 1 11 0M12 3v6M9.5 6.8L12 9.3l2.5-2.5M4.5 11.5l1.4 1.2M19.5 11.5l-1.4 1.2M8 21h8"/>',
  }

  // Budget categories saved before icons had names hold an emoji.
  const LEGACY = {
    '\u{1F6D2}': 'cart', '\u{1F37D}': 'dining', '\u{1F697}': 'car', '\u{1F3E0}': 'home', '\u{1F4A1}': 'bulb',
    '\u{1F6CD}': 'bag', '\u{1F48A}': 'health', '\u{1F3AC}': 'film', '\u{1F4E6}': 'box', '\u{1F436}': 'paw',
    '\u{1F431}': 'paw', '\u{2708}': 'plane', '\u{1F381}': 'gift', '\u{1F4DA}': 'book', '\u2022': 'tag',
  }

  function lunaIcon(name, size = '1em') {
    return `<svg class="li-icon" viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${PATHS[name] || PATHS.sparkle}</svg>`
  }
  lunaIcon.node = (name, size) => {
    const t = document.createElement('template')
    t.innerHTML = lunaIcon(name, size)
    return t.content.firstChild
  }
  /** A stored budget icon → its icon name, or '' when there is none. */
  lunaIcon.budgetName = stored => {
    const s = String(stored || '').replace(/\uFE0F/g, '')
    return LEGACY[s] || (lunaIcon.BUDGET.includes(s) ? s : '')
  }
  lunaIcon.BUDGET = ['cart', 'dining', 'car', 'home', 'bulb', 'bag', 'health', 'film', 'box', 'paw', 'plane', 'gift', 'book', 'music', 'tag']
  window.lunaIcon = lunaIcon

  const fill = () => document.querySelectorAll('[data-icon]:empty').forEach(n => { n.innerHTML = lunaIcon(n.dataset.icon) })
  fill()
  document.addEventListener('DOMContentLoaded', fill)
})()
