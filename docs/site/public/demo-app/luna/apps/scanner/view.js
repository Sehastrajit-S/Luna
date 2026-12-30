'use strict'

document.currentScript.insertAdjacentHTML('beforebegin', `
<div class="meeting-sheet scan-sheet" id="scan-sheet" hidden>
  <div class="meeting-sheet-card scan-card" role="dialog" aria-modal="true" aria-labelledby="scan-title">
    <div class="scan-head">
      <h2 id="scan-title">Scan a barcode</h2>
      <button class="meeting-sheet-close" id="scan-close" type="button" aria-label="Close scanner">×</button>
    </div>

    <div class="scan-step" data-step="scan">
      <div class="scan-viewfinder" id="scan-viewfinder" hidden>
        <video id="scan-video" playsinline muted></video>
        <div class="scan-frame" aria-hidden="true"><span class="scan-laser"></span></div>
      </div>
      <p class="scan-status" id="scan-status" role="status"></p>
      <div class="scan-actions">
        <!-- The file input itself covers the button, invisible, so the tap lands
             on it directly. iPhone Safari won't open the camera from a label for
             a hidden input or from a script-triggered click. -->
        <div class="scan-btn is-primary scan-photo" id="scan-photo-btn">
          <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M4 8.5A1.5 1.5 0 0 1 5.5 7h2l1.5-2h6l1.5 2h2A1.5 1.5 0 0 1 20 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5z" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linejoin="round"/><circle cx="12" cy="13" r="3.5" stroke="currentColor" stroke-width="1.8" fill="none"/></svg>
          <span id="scan-photo-label">Take a photo of the barcode</span>
          <input type="file" class="scan-file" id="scan-photo" accept="image/*" capture="environment" aria-label="Take a photo of the barcode" />
        </div>
      </div>
      <form class="scan-manual" id="scan-manual">
        <input id="scan-code" type="text" inputmode="numeric" autocomplete="off" placeholder="Or type the number under the barcode" maxlength="18" />
        <button class="scan-btn" type="submit">Look up</button>
      </form>
    </div>

    <div class="scan-step" data-step="product" hidden>
      <div class="scan-product">
        <img class="scan-product-img" id="scan-product-img" alt="" referrerpolicy="no-referrer" />
        <div class="scan-product-text">
          <span class="scan-product-meta" id="scan-product-meta"></span>
          <span class="scan-product-title" id="scan-product-title"></span>
        </div>
      </div>
      <p class="scan-note" id="scan-product-note"></p>
      <form class="scan-compare" id="scan-compare">
        <label class="scan-label" for="scan-query">Compare prices for</label>
        <input id="scan-query" type="text" autocomplete="off" maxlength="160" required />
        <div class="scan-actions">
          <button class="scan-btn is-primary" type="submit">Compare prices</button>
          <button class="scan-btn" id="scan-again" type="button">Scan another</button>
        </div>
      </form>
    </div>
  </div>
</div>
`)
