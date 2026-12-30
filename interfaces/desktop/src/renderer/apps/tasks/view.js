'use strict'

document.currentScript.insertAdjacentHTML('beforebegin', `
<div id="view-tasks" class="view is-hidden">
  <main class="fx-app" id="tk-app">
    <header class="fx-header"><h1>Tasks</h1></header>
    <div class="fx-tabs" role="group" aria-label="Tasks views"></div>
    <div class="fx-content">
      <section class="fx-screen" data-screen="tasks" aria-label="Tasks"></section>
      <section class="fx-screen" data-screen="projects" aria-label="Projects" hidden></section>
      <section class="fx-screen" data-screen="roadmaps" aria-label="Roadmaps" hidden></section>
      <section class="fx-screen" data-screen="timeline" aria-label="Timeline" hidden></section>
    </div>
    <nav class="fx-nav" aria-label="Tasks screens"></nav>
  </main>
</div>
`)
