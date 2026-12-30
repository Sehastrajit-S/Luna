"""Renders film.html around the clips from shoot.py. See README.md.

python render.py <work folder>            writes docs/media/luna-demo.mp4 and .webp
python render.py <work folder> 3 14.5     only saves those seconds as pictures, to check them
"""

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
MEDIA = HERE.parents[2] / "docs" / "media"
FPS, WORKERS = 30, min(12, max(2, (os.cpu_count() or 4) - 6))
INTER = "https://fonts.googleapis.com/css2?family=Inter:wght@100..900"


def draw(job):
    work, times = job
    clips = {d.name: [[int(f.stem), f.as_uri()] for f in sorted(d.glob("*.jpg"))] for d in (work / "clips").iterdir()}
    stills = {n: (work / f"still-{n}.png").as_uri() for n in ("light", "dark", "phone")}
    stills["font"] = "data:font/woff2;base64," + base64.b64encode((work / "inter.woff2").read_bytes()).decode()
    stills["apps"] = json.loads((work / "apps.json").read_text("utf8"))
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        page.goto((HERE / "film.html").as_uri())
        page.evaluate("([c, s]) => setup(c, s)", [clips, stills])
        for name, t in times:
            page.evaluate("t => seek(t)", t)
            page.screenshot(path=work / "frames" / f"{name}.jpg", type="jpeg", quality=95)
        browser.close()


def fetch_font(to):
    """The website's font, fetched once for every worker."""
    ask = urllib.request.Request(
        INTER,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"},
    )
    css = urllib.request.urlopen(ask, timeout=30).read().decode()
    latin = re.search(r"/\* latin \*/.*?url\((https://fonts\.gstatic\.com/[^)]+\.woff2)\)", css, re.S)
    to.write_bytes(urllib.request.urlopen(latin[1], timeout=30).read())


def main():
    work, checks = Path(sys.argv[1]).resolve(), [float(a) for a in sys.argv[2:]]
    frames = work / "frames"
    shutil.rmtree(frames, ignore_errors=True)
    frames.mkdir()
    fetch_font(work / "inter.woff2")
    times = [(f"at-{t:05.2f}", t) for t in checks] or [(f"{i:05d}", i / FPS) for i in range(int(47.5 * FPS))]
    with ProcessPoolExecutor(WORKERS) as pool:
        list(pool.map(draw, [(work, times[i::WORKERS]) for i in range(WORKERS) if times[i::WORKERS]]))
    if checks:
        return
    ffmpeg = ["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", str(frames / "%05d.jpg")]
    # The music comes from the video already in docs/media.
    mp4 = subprocess.Popen(
        [
            *ffmpeg,
            "-i",
            str(MEDIA / "luna-demo.mp4"),
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:a",
            "copy",
            "-c:v",
            "libx264",
            "-crf",
            "20",
            "-preset",
            "medium",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-t",
            "47.5",
            str(work / "luna-demo.mp4"),
        ]
    )
    webp = subprocess.Popen(
        [
            *ffmpeg,
            "-vf",
            "fps=15,scale=1120:-2:flags=lanczos",
            "-c:v",
            "libwebp_anim",
            "-q:v",
            "72",
            "-compression_level",
            "4",
            "-loop",
            "0",
            str(work / "luna-demo.webp"),
        ]
    )
    if mp4.wait() or webp.wait():
        sys.exit("ffmpeg failed, so docs/media is unchanged.")
    for name in ("luna-demo.mp4", "luna-demo.webp"):
        shutil.copy(work / name, MEDIA / name)


if __name__ == "__main__":
    main()
