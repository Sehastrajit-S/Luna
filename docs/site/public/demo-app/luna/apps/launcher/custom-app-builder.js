'use strict'

// Owns the draft dialog. The launcher provides the HTTP client and sandbox.
window.lunaMountAppBuilder = function ({ request, previewFrame, refresh }) {
  const dialog = document.createElement('dialog')
  dialog.className = 'custom-app-dialog'
  dialog.setAttribute('aria-labelledby', 'app-builder-title')
  dialog.innerHTML = `
    <header>
      <h2 id="app-builder-title">Create App</h2>
      <button type="button" data-close>Close</button>
    </header>
    <form class="app-builder-form">
      <label for="app-builder-description">What should your app do?</label>
      <textarea id="app-builder-description" rows="3" required maxlength="2000"
        placeholder="A study timer with 25-minute sessions and a Reset button"></textarea>
      <div class="custom-app-actions">
        <button type="submit">Generate preview</button>
        <button type="button" data-save disabled>Save to My apps</button>
      </div>
    </form>
    <p role="status"></p>
    <div data-preview></div>`
  document.body.append(dialog)

  const form = dialog.querySelector('form')
  const description = dialog.querySelector('textarea')
  const generate = dialog.querySelector('[type="submit"]')
  const save = dialog.querySelector('[data-save]')
  const close = dialog.querySelector('[data-close]')
  const preview = dialog.querySelector('[data-preview]')
  const status = dialog.querySelector('[role="status"]')
  let draft = null
  let generation = null
  let saving = false

  function discardDraft() {
    draft = null
    save.disabled = true
    preview.replaceChildren()
  }

  function reset() {
    generation?.abort()
    generation = null
    generate.disabled = false
    description.disabled = false
    form.reset()
    discardDraft()
    status.textContent = ''
  }

  close.addEventListener('click', () => dialog.close())
  dialog.addEventListener('cancel', event => {
    if (saving) event.preventDefault()
  })
  dialog.addEventListener('close', reset)
  description.addEventListener('input', () => {
    if (!draft) return
    discardDraft()
    status.textContent = 'Generate a new preview for the updated description.'
  })

  form.addEventListener('submit', async event => {
    event.preventDefault()
    if (generation || saving) return
    const prompt = description.value.trim()
    if (!prompt) {
      status.textContent = 'Describe what you want the app to do.'
      return
    }
    discardDraft()
    const work = new AbortController()
    generation = work
    generate.disabled = description.disabled = true
    status.textContent = 'Luna is building your app…'
    try {
      const response = await request('/draft', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ description: prompt }),
        signal: work.signal,
      })
      const result = await response.json()
      if (generation !== work || !dialog.open) return
      draft = result
      preview.replaceChildren(previewFrame({ name: draft.metadata.name, html: draft.html }))
      save.disabled = false
      status.textContent = 'Try your app below, then save it when you’re ready.'
    } catch (error) {
      if (generation === work && dialog.open) status.textContent = error.message
    } finally {
      if (generation === work) {
        generation = null
        generate.disabled = description.disabled = false
      }
    }
  })

  save.addEventListener('click', async () => {
    if (!draft || saving) return
    saving = true
    save.disabled = generate.disabled = description.disabled = close.disabled = true
    status.textContent = 'Saving to My apps…'
    try {
      await request('', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(draft),
      })
      await refresh()
      dialog.close()
    } catch (error) {
      status.textContent = error.message
      save.disabled = false
    } finally {
      saving = false
      generate.disabled = description.disabled = close.disabled = false
    }
  })

  return function openBuilder() {
    reset()
    dialog.showModal()
    description.focus()
  }
}
