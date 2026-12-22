'use strict'

document.currentScript.insertAdjacentHTML('beforebegin', `
<div id="view-meeting" class="view is-hidden" data-luna-app-view="meeting">
  <div class="meeting" id="meeting" data-state="idle">
    <button class="meeting-orb" id="meeting-orb" type="button" aria-label="Start recording the meeting">
      <span class="meeting-orb-halo" aria-hidden="true"></span>
      <span class="meeting-orb-ring" aria-hidden="true"></span>
      <span class="meeting-orb-core" aria-hidden="true"><img src="../../resources/logo_icon.png" alt="" /></span>
    </button>
    <p class="meeting-time" id="meeting-time" aria-live="off"></p>
    <p class="meeting-status" id="meeting-status" role="status">Tap the orb to start recording</p>
    <button class="meeting-link" id="meeting-view" type="button" hidden>View minutes</button>
  </div>
  <div class="meeting-sheet" id="meeting-sheet" hidden>
    <div class="meeting-sheet-card" role="dialog" aria-modal="true" aria-label="Meeting minutes">
      <div class="meeting-sheet-head">
        <button class="meeting-sheet-copy" id="meeting-copy" type="button">Copy</button>
        <button class="meeting-sheet-close" id="meeting-sheet-close" type="button" aria-label="Close minutes">×</button>
      </div>
      <div class="bubble meeting-sheet-body"><div class="md" id="meeting-minutes"></div>
        <details class="meeting-transcript"><summary>Transcript</summary><div class="md" id="meeting-transcript"></div></details>
        <p class="meeting-saved" id="meeting-saved"></p>
      </div>
    </div>
  </div>
</div>
`)
