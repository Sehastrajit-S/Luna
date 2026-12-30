# README video

Makes `docs/media/luna-demo.webp` (plays in the README) and `docs/media/luna-demo.mp4` (with sound). It films the live demo in `docs/site`, so the interface is Luna's own and all the data is made up.

```bash
# 1. Run the website
cd docs/site && npx next build && npx next start -p 3111

# 2. Film the clips, then render (needs Playwright's Chromium, ffmpeg and an internet connection for the font)
python scripts/screenshots/video/shoot.py /tmp/luna-film
python scripts/screenshots/video/render.py /tmp/luna-film
```

- `shoot.py` clicks through the app and saves what it shows. Add a clip's name to film only that one. `apps` saves the names and icons of the built-in apps.
- `film.html` holds the scenes, captions, timing and camera moves.
- `render.py /tmp/luna-film 3 14.5` saves only those seconds as pictures, to check a change quickly.

The music is taken from the existing `luna-demo.mp4`, so the film stays 47.5 seconds long.
