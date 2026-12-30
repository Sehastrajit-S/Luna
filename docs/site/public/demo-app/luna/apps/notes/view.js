'use strict'

document.currentScript.insertAdjacentHTML('beforebegin', `
<div id="view-notes" class="view is-hidden">
  <div class="notes-app">
    <aside class="notes-side">
      <div class="notes-side-head">
        <div>
          <p class="eyebrow">APPS</p>
          <h1>Notes</h1>
        </div>
        <button class="notes-new" id="notes-new" type="button" aria-label="New note" title="New note">
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 5v14M5 12h14" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>
        </button>
      </div>
      <label class="search-box notes-search">
        <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><circle cx="11" cy="11" r="7" stroke="currentColor" stroke-width="2" fill="none"/><path d="M21 21l-4.3-4.3" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
        <input type="search" id="notes-search" placeholder="Search notes…" autocomplete="off" aria-label="Search notes" />
      </label>
      <ul class="notes-list" id="notes-list" aria-live="polite"></ul>
    </aside>
    <section class="notes-main">
      <div class="note-placeholder" id="note-placeholder">
        <p>Pick a note, or start a new one.</p>
        <button class="app-form-action is-primary" id="note-placeholder-new" type="button">＋ New note</button>
      </div>
      <div class="note-editor" id="note-editor" hidden>
        <div class="note-toolbar">
          <button class="note-tool note-back" id="note-back" type="button" aria-label="Back to notes">
            <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M15 6l-6 6 6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
            <span>Notes</span>
          </button>
          <span class="note-date" id="note-date"></span>
          <span class="note-saved" id="note-saved" role="status"></span>
          <button class="note-tool" id="note-pin" type="button" aria-pressed="false" title="Pin to top" aria-label="Pin">
            <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M9 4h6l-1 5 3 3v2H7v-2l3-3zM12 14v6" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round"/></svg>
          </button>
          <button class="note-tool" id="note-ask" type="button" title="Ask Luna about this note">Ask Luna</button>
          <button class="note-tool is-danger" id="note-delete" type="button" title="Delete note" aria-label="Delete note">
            <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M5 7h14M10 7V5h4v2M7 7l1 13h8l1-13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round"/></svg>
          </button>
        </div>
        <input class="note-title" id="note-title" type="text" maxlength="300" placeholder="Title" aria-label="Note title" />
        <textarea class="note-body" id="note-body" placeholder="Start writing…" aria-label="Note"></textarea>
      </div>
    </section>
  </div>
</div>
`)
