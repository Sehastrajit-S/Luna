'use strict'

document.currentScript.insertAdjacentHTML('beforebegin', `
<div id="view-budget" class="view is-hidden">
  <div class="budget">
    <div class="app-page-header">
      <div class="dashboard-header">
        <p class="eyebrow">APPS</p>
        <h1>Budget</h1>
        <p class="sub">Where your money went this month, and what’s left.</p>
      </div>
      <div class="bud-month" role="group" aria-label="Month">
        <button class="bud-month-btn" id="bud-prev" type="button" aria-label="Previous month">‹</button>
        <span class="bud-month-label" id="bud-month-label"></span>
        <button class="bud-month-btn" id="bud-next" type="button" aria-label="Next month">›</button>
      </div>
    </div>

    <section class="bud-hero" id="bud-hero" aria-live="polite"></section>

    <div class="bud-actions">
      <button class="app-form-action is-primary" id="bud-add-expense" type="button">＋ Expense</button>
      <button class="app-form-action" id="bud-add-income" type="button">＋ Income</button>
      <div class="app-form-action bud-receipt" id="bud-receipt-btn">
        <span>Scan receipt</span>
        <input class="bud-receipt-file" id="bud-receipt" type="file" accept="image/*" capture="environment" aria-label="Scan a receipt" />
      </div>
      <button class="app-form-action" id="bud-ask" type="button">Ask Luna</button>
      <button class="app-form-action" id="bud-export" type="button">Export CSV</button>
    </div>
    <p class="app-form-status" id="bud-status" role="status" hidden></p>

    <div class="bud-grid">
      <section class="bud-card">
        <div class="bud-card-head">
          <h2>Categories</h2>
          <button class="app-form-link" id="bud-add-category" type="button">＋ Category</button>
        </div>
        <ul class="bud-cats" id="bud-cats"></ul>
      </section>
      <section class="bud-card">
        <div class="bud-card-head"><h2>Last 6 months</h2><span class="bud-legend"><i class="is-spent"></i>Spent <i class="is-income"></i>Income</span></div>
        <div class="bud-trend" id="bud-trend"></div>
      </section>
    </div>

    <section class="bud-card bud-txns-card">
      <div class="bud-card-head">
        <h2>Transactions</h2>
        <label class="search-box bud-search">
          <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><circle cx="11" cy="11" r="7" stroke="currentColor" stroke-width="2" fill="none"/><path d="M21 21l-4.3-4.3" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
          <input type="search" id="bud-search" placeholder="Search…" autocomplete="off" />
        </label>
      </div>
      <div id="bud-txns"></div>
    </section>
  </div>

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
