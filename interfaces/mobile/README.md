# Luna for phones

`ios/` is the iPhone app. It carries the same UI as the desktop app and the server, and asks for your server's address the first time it opens.
`android/` still wraps the older `../web` build.

## Put it on your iPhone (needs a Mac with Xcode)

```bash
npm install
npm run build:ios      # copies the UI in and syncs the Xcode project
npm run open:ios       # opens Xcode
```

In Xcode choose your team under Signing & Capabilities, and change the bundle identifier if Apple says it is taken. Then pick your iPhone and press Run.
With a free Apple account the app stops opening after 7 days until you run it again.
