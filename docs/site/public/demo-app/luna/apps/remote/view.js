'use strict'

document.currentScript.insertAdjacentHTML('beforebegin', `
<div id="view-remote" class="view is-hidden">
  <header class="rc-header">
    <div class="rc-picker">
      <button class="rc-picker-btn" id="rc-picker-btn" type="button" aria-haspopup="listbox" aria-expanded="false" aria-controls="rc-menu">
        <span class="rc-picker-icon" id="rc-picker-icon" aria-hidden="true"></span>
        <span class="rc-picker-text">
          <span class="rc-picker-eyebrow">Remote control</span>
          <span class="rc-picker-label" id="rc-picker-label">Pick a device</span>
        </span>
        <svg class="rc-picker-chevron" viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M6 9l6 6 6-6" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>
      </button>
      <div class="rc-menu" id="rc-menu" hidden>
        <p class="rc-menu-head">Devices <span>· pick one or more</span></p>
        <div class="rc-devices" id="rc-devices" role="listbox" aria-multiselectable="true" aria-label="Devices"></div>
        <p class="rc-notice" id="rc-notice" hidden></p>
        <button class="rc-menu-refresh" id="rc-refresh" type="button">
          <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>
          <span>Refresh devices</span>
        </button>
      </div>
    </div>
    <button class="rc-new" id="rc-new-session" type="button" title="Start a fresh conversation on each device">
      <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path d="M12 5v14M5 12h14" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>
      <span>New session</span>
    </button>
  </header>
  <section class="rc-conversation" id="rc-runs" aria-live="polite">
    <div class="empty-conversation rc-empty" id="rc-empty">
      <span class="empty-conversation-mark rc-empty-mark"><svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><rect x="3" y="4.5" width="13" height="9.5" rx="2" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M7 18h5M9.5 14v4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><rect x="17.5" y="8" width="4" height="11" rx="1.3" stroke="currentColor" stroke-width="1.6" fill="none"/></svg></span>
      <h2>Control your devices</h2>
      <p>Pick a device at the top and tell it what to do. Its own Luna does the work and answers here.</p>
      <div class="rc-suggestions" id="rc-suggestions">
        <button type="button" class="rc-suggestion">What apps are open?</button>
        <button type="button" class="rc-suggestion">Open Chrome</button>
        <button type="button" class="rc-suggestion">Mute the volume</button>
        <button type="button" class="rc-suggestion">How much battery is left?</button>
      </div>
    </div>
  </section>
  <footer class="composer rc-composer">
    <form class="composer-bar rc-bar" id="rc-form" autocomplete="off">
      <input type="text" class="composer-input rc-input" id="rc-input" maxlength="4000" placeholder="Pick a device first" aria-label="Task" />
      <button class="send-btn rc-send" id="rc-send" type="submit" aria-label="Send" disabled>
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>
      </button>
    </form>
  </footer>
</div>
`)
