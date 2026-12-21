'use strict'

;(function () {
  const view = window.lunaApps.registerPage({
    id: 'example-counter',
    name: 'Example Counter',
    description: 'Count upward with a button.',
    collections: ['Work'],
  })
  view.innerHTML = `
    <section class="example-counter" aria-labelledby="example-counter-title">
      <h1 id="example-counter-title">Example Counter</h1>
      <output aria-live="polite">0</output>
      <button type="button">Add one</button>
    </section>`
  const count = view.querySelector('output')
  view.querySelector('button').addEventListener('click', () => {
    count.textContent = String(Number(count.textContent) + 1)
  })
})()
