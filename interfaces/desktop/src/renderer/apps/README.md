# Built-in apps

Each app has its own folder. [Clock](clock/) is a working example with a script, stylesheet, and assets. [Launcher](launcher/) contains the sidebar Apps catalog and the shared interface for user-created apps.

1. Copy [_template](_template/) into a folder named for your app, such as `counter`.
2. Give the app a unique lowercase ID. Change the name, description, and page content in `app.js`.
3. In [index.html](../index.html), link its stylesheet near the other app styles and add its script after `apps/registry.js` and before `apps/launcher/index.js`.
4. Open **Apps**, search for your app, and launch it. Check the browser at phone width too.

`registerPage()` creates the view, registers the launcher tile, and enables a browser link such as `/?view=counter`. Use the returned view to query your own app elements. Pass an optional `onOpen(view)` callback when a page needs to refresh each time it opens. Scope CSS to your app's class or view ID. Resolve assets relative to the script or stylesheet so the app works in Electron and in the browser.

[Budget](budget/) and [Tasks](tasks/) keep the view markup in `view.js`, the UI logic in `app.js`, and styles in `app.css`. A view script mounts its markup at the point where it is included in the renderer. Pass the mounted `view` to `registerPage()` to reuse it. Keep app IDs stable so favorites and recents continue to work.

App-specific backend routes and logic live in [server/apps](../../../../../server/apps/). For example, [Budget's backend](../../../../../server/apps/budget/) contains its API router and transaction logic. Shared database models, integrations, and runtime services live in their respective server packages.

For an app that opens in an orb sheet, use `registerSheet()`. [Missions](missions/) shows how a sheet supplies its own render, submit, action, and badge handlers. [The orb shell](../orb-pages.js) handles navigation, sheet placement, and the shared composer.

For an app that users can import as a ZIP, use the [server app template](../../../../../server/apps/templates/starter/) and the [Apps guide](../../../../../docs/APPS.md). The [app server package](../../../../../server/apps/) contains ZIP validation, draft generation, and installed app storage.
