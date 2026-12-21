'use strict'

window.lunaApps.register({
  id: 'training',
  name: "Training",
  description: "Review what Luna learns from",
  collections: ["Development"],
  icon: '<svg viewBox="0 0 24 24" width="30" height="30" aria-hidden="true"><path d="M12 4.5l7.5 4-7.5 4-7.5-4z" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linejoin="round"/><path d="M7.5 10.5v4.2c0 1.5 2 2.8 4.5 2.8s4.5-1.3 4.5-2.8v-4.2" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M19.5 8.5v5.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  href: () => new URL("/apps/training/", window.electronAPI?.apiBase || location.origin).href,
})
