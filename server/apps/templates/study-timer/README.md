# Make your own Luna app

1. Open the study timer sample ZIP from your Luna server at `/api/apps/template`, then choose **Apps → Import app ZIP** to try it. For a neutral starting point, choose **Download app template** in Apps.
2. To build something else, unzip the template and open that folder in Claude Code, Codex, or another coding assistant.
3. Paste the prompt below and replace the bracketed description with what you want.
4. In Luna, choose **Apps → Import app ZIP** and select the ZIP your assistant creates. The app appears under **My apps** on devices connected to the same Luna server when they open Apps.

## Prompt to copy

> Turn this Luna app template into [describe your app]. Update app.json and index.html. Give it a new lowercase, hyphenated ID and a clear name and description. Put all HTML, CSS, and JavaScript in index.html. Make it usable on phones and desktops with keyboard-accessible controls. Use no external libraries, network requests, or browser storage. Keep app.json and index.html at the root of a ZIP named after my app, with the suffix .luna-app.zip. Check that the ZIP is under 2 MB and tell me where you saved it.

## Package format

- `app.json` has four string fields: `id`, `name`, `description`, and `version`. The ID must be unique on the server.
- `index.html` contains the app, including inline CSS and JavaScript. Embed images as data URLs if needed.
- Importing shares the app package across devices. A running timer or other in-app state is local to the open session. Closing the app ends that session.
- To replace a package, remove the installed app and import the new ZIP.
