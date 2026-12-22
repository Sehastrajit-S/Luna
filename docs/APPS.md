# Apps in Luna

Open **Apps → Add app → Create App**, describe what the app should do, then choose **Generate preview**. Try it in the preview and choose **Save to My apps** when ready. Changing your description clears the preview so you can generate a new one. Luna sends the description to the chat model configured in Settings.

For a ZIP you already have, choose **Import app ZIP**. **Download app template** gives you a [generic starter and a prompt](../server/apps/templates/starter/README.md) for a coding assistant. The [study timer](../server/apps/templates/study-timer/README.md) is a working example, also available from `GET /api/apps/template`.

Created and imported apps share one server registry. Open **Apps** on another device connected to the same server to see them. An open preview is local to its dialog. The runtime runs a self-contained HTML page in a sandboxed iframe, with in-memory state for each launch.

The sidebar **Apps** page lets you search built-in and personal apps by name or description. Swipe left from the voice orb to open **My apps** in a compact icon grid. Choose **Add app** to create or import an app. Use the app card to remove it. The sidebar also opens Visual Intelligence directly.

## Contribute a built-in app

Start with the [renderer apps guide](../interfaces/desktop/src/renderer/apps/README.md). The starter folder includes a page, styles, and a launcher registration.

## Where to make changes

| Area | File |
| --- | --- |
| API contracts and error responses | [apps.py](../server/routers/apps.py) |
| Generation prompt and extracting the HTML draft | [app_builder.py](../server/services/app_builder.py) |
| ZIP parsing, validation, and SQLite storage | [app_registry.py](../server/services/app_registry.py) |
| Create dialog and preview-to-save flow | [custom-app-builder.js](../interfaces/desktop/src/renderer/apps/launcher/custom-app-builder.js) |
| Shared launcher, import, and sandboxed iframe | [custom-apps.js](../interfaces/desktop/src/renderer/apps/launcher/custom-apps.js) |
| Shared Apps layout and built-in launch actions | [index.html](../interfaces/desktop/src/renderer/index.html) · [launcher](../interfaces/desktop/src/renderer/apps/launcher/index.js) |
| Browser regression test | [test_app_import_ui.py](../tests/e2e/test_app_import_ui.py) |

`POST /api/apps/draft` returns app metadata and HTML for preview. `POST /api/apps` validates and saves that payload. ZIP import uses the same validation and save function. Both launchers retrieve saved apps through `GET /api/apps`.
