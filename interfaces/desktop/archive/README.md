# Archived apps

Apps here aren't loaded or shipped. Nothing was deleted.

## deskspace

To bring it back, move `deskspace/` to `../src/renderer/apps/deskspace/` and add to `src/renderer/index.html`:
`apps/deskspace/app.css` with the other stylesheets, `apps/deskspace/view.js` with the other views, and
`apps/deskspace/app.js` with the other app scripts. Its server part (`server/apps/deskspace`) still runs,
because the live news player uses it.
