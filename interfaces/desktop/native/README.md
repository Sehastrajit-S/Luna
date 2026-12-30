# Luna's Windows features

The part of the desktop app that needs Windows itself: the quick-question box, the away screen, work setup, the tray
icon, and telling Luna's server what this PC is doing. Luna starts it (`src/main/services/pc-service.js`), tells it which
server to use, and it closes with Luna. It is not a separate app.

`node scripts/build-pc.mjs` builds it into `interfaces/desktop/vendor/pc` (needs the .NET 10 SDK); `npm run build:desktop`
does that for you. People who install Luna don't need .NET.

Luna and this process talk in JSON lines: Luna sends `config`, then `show`; this sends `ready`, `open` and `quit`.
Settings are in `%APPDATA%\LunaDesk`. Don't run `scripts/pc_activity_reporter.py` as well: each takes the other's commands.
