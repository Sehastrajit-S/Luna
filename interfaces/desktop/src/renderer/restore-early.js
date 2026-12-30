'use strict'
// Runs in <head>, before anything is drawn. When a refresh is about to reopen the page you were on
// (side-rail.js saves it, app.js reopens it), hide the page area until then so Home doesn't flash.
;(function () {
  try {
    const page = sessionStorage.getItem('luna.page')
    if (!page || page === 'voice' || page === 'vision' || new URLSearchParams(location.search).get('view')) return
    const root = document.documentElement
    root.classList.add('luna-restoring')
    setTimeout(() => root.classList.remove('luna-restoring'), 6000)   // never stay hidden
  } catch { /* storage unavailable: nothing to restore */ }
})()
