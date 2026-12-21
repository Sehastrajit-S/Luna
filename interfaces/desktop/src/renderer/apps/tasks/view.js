'use strict'

document.currentScript.insertAdjacentHTML('beforebegin', `
<div id="view-tasks" class="view is-hidden">
  <div class="tasks-app">
    <div class="app-page-header">
      <div class="dashboard-header">
        <p class="eyebrow">APPS</p>
        <h1>Tasks</h1>
        <p class="sub">Everything on your plate, including tasks Luna adds from chat.</p>
      </div>
      <button class="app-form-action" id="tk-plan" type="button">Plan my day</button>
    </div>
    <div class="tk-layout">
      <nav class="tk-views" id="tk-views" role="tablist" aria-label="Task views"></nav>
      <section class="tk-main">
        <div class="tk-main-head">
          <h2 id="tk-view-title">Today</h2>
          <label class="search-box tk-search">
            <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><circle cx="11" cy="11" r="7" stroke="currentColor" stroke-width="2" fill="none"/><path d="M21 21l-4.3-4.3" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
            <input type="search" id="tk-search" placeholder="Search tasks…" autocomplete="off" aria-label="Search tasks" />
          </label>
        </div>
        <form class="tk-add" id="tk-add" autocomplete="off">
          <span class="tk-add-plus" aria-hidden="true">+</span>
          <input id="tk-add-input" type="text" maxlength="300" placeholder="Add a task…" aria-label="Add a task" enterkeyhint="done" />
          <button class="app-form-action is-primary tk-add-btn" type="submit">Add</button>
        </form>
        <div class="tk-add-preview" id="tk-add-preview" hidden></div>
        <p class="tk-add-hint" id="tk-add-hint">Try “Call mom tomorrow 5pm #family !high”: dates, times, #list and !high are picked up.</p>
        <p class="app-form-status" id="tk-status" role="status" hidden></p>
        <div id="tk-list" aria-live="polite"></div>
        <button class="app-form-link tk-clear" id="tk-clear" type="button" hidden>Clear completed</button>
      </section>
    </div>
  </div>

  <div class="meeting-sheet app-form-sheet" id="tk-sheet" hidden>
    <form class="meeting-sheet-card app-form-sheet-card" id="tk-form" role="dialog" aria-modal="true" aria-labelledby="tk-form-heading" novalidate>
      <div class="app-form-sheet-head">
        <h2 id="tk-form-heading">Edit task</h2>
        <button class="meeting-sheet-close" id="tk-form-close" type="button" aria-label="Close">×</button>
      </div>
      <div class="app-form-fields">
        <label class="app-form-field"><span class="app-form-field-label">Task</span><input class="app-form-input" name="task_title" type="text" maxlength="300" /></label>
        <label class="app-form-field"><span class="app-form-field-label">Notes</span><textarea class="app-form-input tk-notes-input" name="notes" rows="3" maxlength="5000" placeholder="Details, links…"></textarea></label>
        <div class="app-form-field-row tk-when">
          <label class="app-form-field"><span class="app-form-field-label">Due date</span><input class="app-form-input" name="date" type="date" /></label>
          <label class="app-form-field"><span class="app-form-field-label">Time</span><input class="app-form-input" name="time" type="time" /></label>
        </div>
        <div class="app-form-field"><span class="app-form-field-label">Priority</span>
          <div class="app-form-seg tk-priority" id="tk-priority" role="radiogroup" aria-label="Priority">
            <button class="app-form-seg-btn" type="button" role="radio" data-priority="low">Low</button>
            <button class="app-form-seg-btn" type="button" role="radio" data-priority="medium">Normal</button>
            <button class="app-form-seg-btn" type="button" role="radio" data-priority="high">High</button>
          </div>
        </div>
        <label class="app-form-field"><span class="app-form-field-label">List</span><input class="app-form-input" name="task_list" type="text" maxlength="40" list="tk-list-options" placeholder="None" /></label>
        <datalist id="tk-list-options"></datalist>
      </div>
      <p class="app-form-error" id="tk-form-error" role="alert" hidden></p>
      <div class="app-form-sheet-foot">
        <button class="app-form-action is-danger" id="tk-form-delete" type="button">Delete</button>
        <button class="app-form-action" id="tk-form-done" type="button">Mark done</button>
        <button class="app-form-action is-primary" id="tk-form-save" type="submit">Save</button>
      </div>
    </form>
  </div>
</div>
`)
