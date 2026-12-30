"""Films Luna's demo app for film.html. See README.md.

python shoot.py <work folder> [clip...]     frames go to <work folder>/clips/<clip>/<milliseconds>.jpg
"""

import base64, json, os, re, shutil, sys, time
from concurrent.futures import ProcessPoolExecutor
from playwright.sync_api import sync_playwright

APPS = ["Tasks", "Notes", "Budget", "Meeting notes", "Knowledge base", "News", "Recipes", "Clock", "Scan & compare", "Missions"]
PRETEND = r"\\n\\nThis is the demo.s pretend mailbox, so no real email went out\."
U = "http://localhost:3111/demo-app/luna/index.html?view="
CURSOR = """(()=>{const go=()=>{if(window!==top||document.getElementById('fc'))return;const c=document.createElement('div');c.id='fc';c.style.cssText='position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;width:26px;height:26px;transition:scale .12s;transform:translate(900px,560px)';c.innerHTML='<svg width="26" height="26" viewBox="0 0 24 24"><path d="M5 2.500v17l4.600-4.300 2.900 6.500 3-1.300-2.900-6.400H19z" fill="#111" stroke="#fff" stroke-width="1.600" stroke-linejoin="round"/></svg>';document.documentElement.append(c);window.__c=(x,y,s)=>{c.style.transform=`translate(${x-5}px,${y-2}px)`;c.style.scale=s}};document.readyState=='loading'?addEventListener('DOMContentLoaded',go):go()})()"""


class Cam:
    def __init__(s, pg, name, cursor=True):
        s.pg = pg
        s.name = name
        s.x, s.y = 900, 560
        s.cur = cursor
        s.f = []

    def wait(s, t):
        s.pg.wait_for_timeout(int(t * 1000))

    def roll(s):
        d = f"clips/{s.name}"
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        s.cdp = s.pg.context.new_cdp_session(s.pg)
        t0 = [None]

        def on(e):
            t = e["metadata"]["timestamp"]
            t0[0] = t0[0] or t
            open(f"{d}/{int((t - t0[0]) * 1000):06d}.jpg", "wb").write(base64.b64decode(e["data"]))
            s.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

        s.cdp.on("Page.screencastFrame", on)
        s.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "everyNthFrame": 1})
        s.t = time.time()

    def mark(s, l):
        print(s.name, l, round(time.time() - s.t, 2))

    def cut(s):
        s.cdp.send("Page.stopScreencast")
        s.wait(0.2)
        print(s.name, len(os.listdir(f"clips/{s.name}")), "frames", round(time.time() - s.t, 1), "s")

    def move(s, x, y, d=0.55):
        n = max(2, int(d * 30))
        a, b = s.x, s.y
        for i in range(1, n + 1):
            k = i / n
            k = k * k * (3 - 2 * k)
            s.pg.evaluate("([x,y])=>window.__c?.(x,y,1)", [a + (x - a) * k, b + (y - b) * k])
            s.pg.wait_for_timeout(16)
        s.x, s.y = x, y

    def click(s, loc, d=0.55, label=None):
        b = loc.bounding_box()
        x, y = b["x"] + min(b["width"] / 2, 150), b["y"] + b["height"] / 2
        s.move(x, y, d)
        s.pg.evaluate("([x,y])=>window.__c?.(x,y,.8)", [x, y])
        s.wait(0.1)
        s.pg.mouse.click(x, y)
        s.pg.evaluate("([x,y])=>window.__c?.(x,y,1)", [x, y])
        if label:
            s.mark(label)


def voice(c):
    c.wait(0.2)
    c.roll()
    c.wait(6)
    c.cut()


def chat(c, q):
    pg = c.pg
    pg.locator(".vo-rail-item", has_text="Chat").click()
    c.wait(0.6)
    n = pg.locator("button:visible", has_text="New chat")
    if n.count():
        n.first.click()
        c.wait(0.5)
    pg.locator("button:visible, [role=button]:visible", has_text="Chats").first.click()
    c.wait(0.6)
    i = pg.locator(".composer-input:visible")
    c.roll()
    c.wait(0.4)
    c.click(i, 0.45)
    c.mark("type")
    i.press_sequentially(q, delay=38)
    c.wait(0.25)
    i.press("Enter")
    c.mark("sent")


def water(c):
    pg = c.pg
    chat(c, "Make me a water counter app")
    c.wait(2.3)
    c.click(pg.locator(".vo-rail-item", has_text="Apps"), 0.6, "apps")
    c.wait(0.6)
    t = pg.locator(".app-tile:visible", has_text="Water Counter")
    t.evaluate("e=>e.scrollIntoView({behavior:'smooth',block:'center'})")
    c.wait(0.8)
    c.click(t, 0.5, "open")
    c.wait(0.7)
    a = pg.frame_locator("iframe[srcdoc]").get_by_text("Add one")
    c.click(a, 0.5, "add")
    for _ in range(3):
        c.wait(0.3)
        c.click(a, 0.05)
    c.wait(1.2)
    c.cut()


def mail(c):
    chat(c, "Email Maya that the draft looks good")
    b = c.pg.locator(".agent-confirm-btn.is-approve")
    b.wait_for()
    c.mark("ask")
    c.wait(1.3)
    c.click(b, 0.7, "approve")
    c.wait(2.6)
    c.cut()


def plan(c):
    pg = c.pg
    c.roll()
    c.wait(0.5)

    def T(t):
        return pg.locator(f':text-is("{t}"):visible').first

    c.click(T("Projects"), 0.5, "projects")
    c.wait(0.7)
    c.click(T("Spring launch"), 0.5, "launch")
    c.wait(1.5)
    c.click(T("Roadmaps"), 0.5, "roadmaps")
    c.wait(0.7)
    c.click(T("NeetCode 250"), 0.5, "neet")
    c.wait(0.9)
    pg.mouse.move(560, 450)
    [(pg.mouse.wheel(0, 14), pg.wait_for_timeout(16)) for _ in range(45)]
    c.wait(0.8)
    c.cut()


def theme(c):
    c.wait(0.5)
    c.pg.screenshot(path="still-light.png")
    c.pg.evaluate("document.documentElement.dataset.theme='dark'")
    c.wait(0.8)
    c.pg.screenshot(path="still-dark.png")


def apps(c):
    # Meeting notes and the knowledge base have no tile of their own, so theirs are drawn from Luna's icons for them.
    icons = c.pg.evaluate("""() => {
        const own = { 'Meeting notes': '#mic-btn svg', 'Knowledge base': '.vo-rail-item[aria-label="KBase"] svg, .vo-rail-item[title="KBase"] svg' }
        for (const [name, where] of Object.entries(own)) {
            const svg = (document.querySelector(where) || [...document.querySelectorAll('.vo-rail-item')].find(b => b.textContent.trim() === 'KBase').querySelector('svg')).cloneNode(true)
            svg.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
            svg.setAttribute('fill', 'none'); svg.setAttribute('stroke', 'currentColor'); svg.setAttribute('stroke-width', '1.8')
            lunaApps.register({ id: 'film-' + name.toLowerCase().replace(' ', '-'), name, icon: new XMLSerializer().serializeToString(svg) })
        }
        return Object.fromEntries(lunaApps.entries().map(a => [a.name, a.icon]))
    }""")
    assert not (missing := [name for name in APPS if name not in icons]), f"not in Luna: {missing}"
    with open("apps.json", "w", encoding="utf8") as f:
        json.dump([[name, icons[name]] for name in APPS], f)


def phone(c):
    c.wait(0.5)
    c.pg.screenshot(path="still-phone.png")


C = {
    "voice": ("", voice),
    "water": ("apps", water),
    "mail": ("apps", mail),
    "plan": ("tasks", plan),
    "theme": ("budget", theme),
    "phone": ("budget", phone),
    "apps": ("apps", apps),
}


def plain(route):  # the live demo adds that nothing was really sent; the film shows Luna's own reply
    r = route.fetch()
    route.fulfill(response=r, body=re.sub(PRETEND, "", r.text()))


def go(n):
    v, f = C[n]
    still = n in ("theme", "phone", "apps")
    with sync_playwright() as p:
        b = p.chromium.launch(
            args=["--use-angle=d3d11", "--enable-gpu"] + ([] if still else ["--force-device-scale-factor=1.6", "--window-size=1120,630"])
        )
        o = (
            dict(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
            if n == "phone"
            else dict(viewport={"width": 1120, "height": 630}, device_scale_factor=1.6)
            if n == "theme"
            else dict(no_viewport=True)
        )
        x = b.new_context(**o)
        if not still and n != "voice":
            x.add_init_script(CURSOR)
        x.route("**/demo/assistant.js", plain)
        pg = x.new_page()
        pg.set_default_timeout(6000)
        pg.goto(U + v)
        pg.wait_for_timeout(2500)
        try:
            f(Cam(pg, n))
        except Exception as e:
            print(n, "FAILED", str(e)[:400])
            pg.screenshot(path=f"fail-{n}.png")
        b.close()


if __name__ == "__main__":
    os.makedirs(sys.argv[1], exist_ok=True)
    os.chdir(sys.argv[1])
    with ProcessPoolExecutor(3) as e:
        list(e.map(go, sys.argv[2:] or C))
