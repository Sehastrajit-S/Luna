'use strict'

document.currentScript.insertAdjacentHTML('beforebegin', `
<main class="deskspace" id="deskspace" aria-label="Deskspace" hidden>
  <div class="ds-scene" aria-hidden="true"><i></i><i></i><i></i></div>
  <button class="ds-home" id="ds-close" type="button" aria-label="Home" title="Home">
    <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M4 11.2 12 4.5l8 6.7M6.5 9.5V19.5h4v-5h3v5h4V9.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
    <span>Home</span>
  </button>
  <div class="ds-center">
    <div class="ds-sphere" id="ds-sphere" aria-hidden="true">
      <!-- Luna's logo, rebuilt: a clear glass sphere whose rim thickens into a crescent moon, and a sparkle. -->
      <svg class="ds-moon" viewBox="0 0 200 200">
        <defs>
          <radialGradient id="ds-glass" cx="40%" cy="34%" r="74%">
            <stop offset="0" stop-color="#fff" stop-opacity="0.85"/>
            <stop offset="0.5" stop-color="#f3f5f9" stop-opacity="0.35"/>
            <stop offset="0.86" stop-color="#d9dde6" stop-opacity="0.45"/>
            <stop offset="1" stop-color="#a9b1bf" stop-opacity="0.7"/>
          </radialGradient>
          <linearGradient id="ds-rim" x1="0.15" y1="0.1" x2="0.85" y2="0.95">
            <stop offset="0" stop-color="#fff"/>
            <stop offset="0.55" stop-color="#aab2bf"/>
            <stop offset="1" stop-color="#7d8696"/>
          </linearGradient>
          <linearGradient id="ds-cres" x1="0.3" y1="0.1" x2="0.75" y2="1">
            <stop offset="0" stop-color="#eef1f6" stop-opacity="0.5"/>
            <stop offset="0.5" stop-color="#ffffff" stop-opacity="0.95"/>
            <stop offset="1" stop-color="#cfd5df" stop-opacity="0.95"/>
          </linearGradient>
          <linearGradient id="ds-cres-shade" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0.3" stop-color="#7f8898" stop-opacity="0"/>
            <stop offset="0.72" stop-color="#7f8898" stop-opacity="0.75"/>
            <stop offset="1" stop-color="#7f8898" stop-opacity="0.45"/>
          </linearGradient>
          <linearGradient id="ds-cres-glint" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0.3" stop-color="#fff" stop-opacity="0"/>
            <stop offset="0.7" stop-color="#fff" stop-opacity="1"/>
            <stop offset="1" stop-color="#fff" stop-opacity="0.7"/>
          </linearGradient>
          <mask id="ds-in-sphere"><circle cx="100" cy="100" r="83.5" fill="#fff"/></mask>
          <mask id="ds-cres-mask">
            <circle cx="100" cy="100" r="84" fill="#fff"/>
            <circle class="ds-cut" cx="88" cy="86" r="76" fill="#000"/>
          </mask>
          <radialGradient id="ds-shadow" cx="50%" cy="50%" r="50%">
            <stop offset="0" stop-color="#2d3340" stop-opacity="0.22"/>
            <stop offset="1" stop-color="#2d3340" stop-opacity="0"/>
          </radialGradient>
          <radialGradient id="ds-hl" cx="50%" cy="50%" r="50%">
            <stop offset="0" stop-color="#fff" stop-opacity="0.9"/>
            <stop offset="1" stop-color="#fff" stop-opacity="0"/>
          </radialGradient>
        </defs>
        <ellipse class="ds-floor" cx="104" cy="191" rx="64" ry="8" fill="url(#ds-shadow)"/>
        <circle cx="100" cy="100" r="84" fill="url(#ds-glass)"/>
        <g class="ds-phase">
          <circle cx="100" cy="100" r="84" fill="url(#ds-cres)" mask="url(#ds-cres-mask)"/>
          <g mask="url(#ds-in-sphere)">
            <circle class="ds-cut" cx="88" cy="86" r="76.6" fill="none" stroke="url(#ds-cres-shade)" stroke-width="1.6"/>
            <circle class="ds-glint ds-cut" cx="88" cy="86" r="78.4" fill="none" stroke="url(#ds-cres-glint)" stroke-width="2"/>
          </g>
        </g>
        <ellipse cx="72" cy="56" rx="34" ry="18" fill="url(#ds-hl)" opacity="0.55" transform="rotate(-30 72 56)"/>
        <circle cx="100" cy="100" r="84" fill="none" stroke="url(#ds-rim)" stroke-width="1.4"/>
        <circle cx="100" cy="100" r="82.4" fill="none" stroke="#fff" stroke-opacity="0.7" stroke-width="0.9"/>
        <g transform="translate(147 50)"><g class="ds-spark">
          <circle r="13" fill="url(#ds-hl)"/>
          <path d="M0 -12 C1 -2.8 2.8 -1 12 0 C2.8 1 1 2.8 0 12 C-1 2.8 -2.8 1 -12 0 C-2.8 -1 -1 -2.8 0 -12 Z" fill="#fff" stroke="#c3c9d4" stroke-width="0.6"/>
        </g></g>
      </svg>
    </div>
    <p class="ds-status" id="ds-status" role="status" aria-live="polite"></p>
    <p class="ds-heard" id="ds-heard"></p>
    <p class="ds-reply" id="ds-reply" aria-live="polite"></p>
  </div>
  <div class="ds-board" id="ds-board"></div>
  <form class="ds-form" id="ds-form" autocomplete="off">
    <input class="ds-input" id="ds-input" type="text" placeholder="Or type: latest tech news · live news on Sky · what’s playing" aria-label="Ask Luna" />
  </form>
</main>
`)
