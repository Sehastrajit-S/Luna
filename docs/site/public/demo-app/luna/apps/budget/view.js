'use strict'

document.currentScript.insertAdjacentHTML('beforebegin', `
<div id="view-budget" class="view is-hidden">
  <main class="fx-app budget" id="bud-app">
    <header class="fx-header"><h1>Budget</h1></header>
    <div class="fx-tabs" role="group" aria-label="Budget views"></div>
    <div class="fx-content">
      <p class="fx-note bud-status" id="bud-status" role="status" hidden></p>
      <section class="fx-screen" data-screen="overview" aria-label="Overview">
        <section class="fx-card">
          <div class="fx-bar">
            <div class="bud-month" role="group" aria-label="Month">
              <button class="fx-round" id="bud-prev" type="button" aria-label="Previous month">‹</button>
              <span class="bud-month-label" id="bud-month-label"></span>
              <button class="fx-round" id="bud-next" type="button" aria-label="Next month">›</button>
            </div>
            <button class="fx-round" id="bud-add-expense" type="button" aria-label="Add expense" title="Add expense">+</button>
          </div>
          <div id="bud-hero" aria-live="polite"></div>
        </section>
        <section class="fx-card">
          <div class="bud-stats" id="bud-stats"></div>
          <p class="fx-label"><span>Last 6 months</span><span class="bud-legend"><i class="is-spent"></i>Spent <i class="is-income"></i>Income</span></p>
          <div class="bud-trend" id="bud-trend"></div>
          <div class="fx-actions">
            <button class="fx-pill" id="bud-add-income" type="button">Add income</button>
            <label class="fx-pill bud-receipt">Scan receipt<input class="bud-receipt-file" id="bud-receipt" type="file" accept="image/*" capture="environment" aria-label="Scan a receipt" /></label>
            <button class="fx-pill" id="bud-ask" type="button">Ask Luna</button>
            <button class="fx-pill" id="bud-export" type="button">Export CSV</button>
          </div>
        </section>
      </section>
      <section class="fx-screen is-wide" data-screen="categories" aria-label="Categories" hidden>
        <section class="fx-card">
          <div class="fx-bar"><h2 class="fx-title">Categories</h2><button class="fx-round" id="bud-add-category" type="button" aria-label="New category" title="New category">+</button></div>
          <ul class="fx-rows bud-cats" id="bud-cats"></ul>
        </section>
      </section>
      <section class="fx-screen is-wide" data-screen="activity" aria-label="Activity" hidden>
        <section class="fx-card">
          <div class="fx-bar"><h2 class="fx-title">Activity</h2><button class="fx-round" id="bud-add-entry" type="button" aria-label="Add expense" title="Add expense">+</button></div>
          <input class="bud-search" type="search" id="bud-search" placeholder="Search" aria-label="Search transactions" autocomplete="off" />
          <div id="bud-txns"></div>
        </section>
      </section>
    </div>
    <nav class="fx-nav" aria-label="Budget screens"></nav>
  </main>

  <div class="meeting-sheet app-form-sheet" id="bud-sheet" hidden>
    <form class="meeting-sheet-card app-form-sheet-card" id="bud-form" role="dialog" aria-modal="true" aria-labelledby="bud-form-title" novalidate>
      <div class="app-form-sheet-head">
        <h2 id="bud-form-title">Add expense</h2>
        <button class="meeting-sheet-close" id="bud-form-close" type="button" aria-label="Close">×</button>
      </div>
      <div class="app-form-fields" id="bud-fields"></div>
      <p class="app-form-error" id="bud-form-error" role="alert" hidden></p>
      <div class="app-form-sheet-foot">
        <button class="app-form-action is-danger" id="bud-form-delete" type="button" hidden>Delete</button>
        <button class="app-form-action is-primary" id="bud-form-save" type="submit">Save</button>
      </div>
    </form>
  </div>
</div>
`)
