"""Record the one-minute demo video for /demo, from the test hackathon on this laptop (real AI reports from the 23 Nov live
test). Needs the local server running (python run_local.py) and Microsoft Edge (Playwright drives it; Windows blocks
Playwright's own Chromium on this laptop).

    python tools/record_demo.py            writes arbiter/static/demo/arbiter-demo.webm and poster.webp
    (then shrink it: Playwright's ffmpeg, -c:v libvpx-vp9 -b:v 450k -crf 36, about 2.5 MB)"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:8800"
OUT = Path(__file__).resolve().parent.parent / "arbiter" / "static" / "demo"
EVENT, ORG, TEAM = "arbiter-test-hackathon", "test-college-hackathon-club", "bible-well"
ORGANIZER, JUDGE = "organizer@test-college.example", "judge1@test-college.example"
SIZE = {"width": 1280, "height": 720}

CAPTION_JS = """(text) => {
  let el = document.getElementById('demo-caption');
  if (!el) {
    el = document.createElement('div'); el.id = 'demo-caption';
    el.style.cssText = 'position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:9999;max-width:880px;' +
      'padding:14px 26px;border-radius:14px;background:rgba(46,37,32,.9);color:#FBF3EF;font:500 19px Inter,system-ui,sans-serif;' +
      'line-height:1.4;text-align:center;box-shadow:0 18px 40px -12px rgba(0,0,0,.45);transition:opacity .35s';
    document.body.appendChild(el);
  }
  el.style.opacity = 0; setTimeout(() => { el.textContent = text; el.style.opacity = 1; }, 180);
}"""


def caption(page, text: str, hold: int = 2600) -> None:
    page.evaluate(CAPTION_JS, text)
    page.wait_for_timeout(hold)


def glide(page, pixels: int, steps: int = 30, pause: int = 45) -> None:
    for _ in range(steps):
        page.mouse.wheel(0, pixels / steps)
        page.wait_for_timeout(pause)


def sign_in(aux, email: str) -> None:
    """Sign in on a second, unfilmed tab (same cookies), so the laptop-only test sign-in never appears in the video."""
    aux.goto(f"{BASE}/login")
    aux.fill("#email", email)
    with aux.expect_navigation():
        aux.click("text=Sign in for testing")


def sign_out(aux) -> None:
    aux.goto(f"{BASE}/choose")
    with aux.expect_navigation():
        aux.evaluate("document.querySelector('form[action=\"/logout\"]').submit()")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / "_raw"
    shutil.rmtree(tmp, ignore_errors=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        ctx = browser.new_context(viewport=SIZE, record_video_dir=str(tmp), record_video_size=SIZE, device_scale_factor=1)
        page = ctx.new_page()
        aux = ctx.new_page()
        page.bring_to_front()

        page.goto(f"{BASE}/")
        page.wait_for_timeout(600)
        caption(page, "Arbiter reads, tests and explains every hackathon project, so judges can focus on the teams.", 3600)
        glide(page, 700)
        caption(page, "Built for organizers, judges and students. Arbiter recommends; people decide.", 2600)

        sign_in(aux, ORGANIZER)
        page.goto(f"{BASE}/org/{ORG}/e/{EVENT}/setup")
        caption(page, "Organizers set up the hackathon: rounds, what teams submit, criteria and their weights, prizes.", 3400)
        glide(page, 600)

        page.goto(f"{BASE}/progress/{EVENT}")
        caption(page, "At the deadline Arbiter reads the code, builds the app and opens the live site, for every team.", 3400)
        caption(page, "A live progress board shows each team's step, with a plain reason if anything fails.", 3000)

        page.goto(f"{BASE}/org/{ORG}/e/{EVENT}/teams")
        caption(page, "Every team gets a short, plain report and a score on the organizer's own criteria.", 3200)
        sign_out(aux)

        sign_in(aux, JUDGE)
        page.goto(f"{BASE}/judge/{EVENT}")
        page.wait_for_timeout(500)
        page.screenshot(path=str(OUT / "poster.png"))
        from PIL import Image
        Image.open(OUT / "poster.png").convert("RGB").save(OUT / "poster.webp", "WEBP", quality=80)
        (OUT / "poster.png").unlink()
        caption(page, "Judges open their room: every team ranked, Arbiter's top picks first.", 3200)
        first = page.locator("details.trow summary, .trow summary").first
        if first.count():
            first.click()
            page.wait_for_timeout(900)
            caption(page, "Open any team for its score, the reasons, and what to ask.", 3000)

        page.goto(f"{BASE}/judge/{EVENT}/t/{TEAM}")
        caption(page, "Each score out of 10, its weight, and why. Technical words are explained in plain English.", 3600)
        glide(page, 900, steps=40)
        caption(page, "A five-minute brief: what it is, what works, what doesn't, and the questions worth asking.", 3600)
        glide(page, 900, steps=40)
        caption(page, "Screenshots of the live site on a computer and a phone, and how someone uses it.", 3400)
        glide(page, 1100, steps=40)
        caption(page, "Judges score and can move any team. Every move is recorded. The final order is theirs.", 3600)
        sign_out(aux)

        page.goto(f"{BASE}/contact?topic=host")
        caption(page, "Running a hackathon? Tell us the date and size: arbiter.agentdaemon.xyz", 3600)

        video = page.video
        ctx.close()
        browser.close()
        raw = Path(video.path())
    final = OUT / "arbiter-demo.webm"
    shutil.move(str(raw), final)
    shutil.rmtree(tmp, ignore_errors=True)
    print(final, round(final.stat().st_size / 1e6, 1), "MB")


if __name__ == "__main__":
    sys.exit(main())
