"""Screenshots of the redesigned pages, both themes, desktop (1440) and phone (390).

    .venv\\Scripts\\python redesign\\build\\shots.py http://localhost:8802 redesign\\build\\shots  [name ...]

Signs in with the localhost-only test sign-in (refused in production). Animations are frozen so every reveal is shown.
Each page: (name, path, who) where who is an email, "founder" (first FOUNDER_EMAILS in .env) or None (signed out).
"""
from __future__ import annotations

import pathlib
import sys

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEMO = "demo-hackathon-30-nov-14-28"


def founder() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("FOUNDER_EMAILS="):
            return line.split("=", 1)[1].split(",")[0].strip()
    raise SystemExit("FOUNDER_EMAILS not in .env")


PAGES = [
    ("arbiter", "/arbiter", None),
    ("pricing", "/pricing", None),
    ("login", "/login", None),
    ("choose", "/choose", "judge1@test-college.example"),
    ("design", "/design", None),
    ("room", f"/judge/{DEMO}", "founder"),
    ("teams", f"/judge/{DEMO}/teams", "founder"),
    ("compare", f"/judge/{DEMO}/compare", "founder"),
    ("flags", f"/judge/{DEMO}/flags", "founder"),
    ("team", f"/judge/{DEMO}/t/@first", "founder"),
    ("org-results", f"/org/demo-college/e/{DEMO}/results", "founder"),
    ("org-home", "/org/test-college-hackathon-club", "organizer@test-college.example"),
    ("participant", "/e/arbiter-test-hackathon/team", "student1@test-college.example"),
    ("founders", "/founders", "founder"),
    ("portal", "/", None),
    ("how", "/how-it-works", None),
    ("faq", "/faq", None),
    ("about", "/about", None),
    ("contact", "/contact", None),
    ("welcome", "/welcome", "student1@test-college.example"),
    ("event", "/e/arbiter-test-hackathon", "student1@test-college.example"),
    ("team-results", "/e/arbiter-test-hackathon/team/results", "student1@test-college.example"),
    ("leaderboard", "/e/arbiter-test-hackathon/leaderboard", "student1@test-college.example"),
    ("gallery", "/g/arbiter-test-hackathon", None),
    ("setup", "/org/test-college-hackathon-club/e/critic-test-hackathon/setup", "organizer@test-college.example"),
    ("setup-rounds", "/org/test-college-hackathon-club/e/critic-test-hackathon/setup/rounds", "organizer@test-college.example"),
    ("org-teams", "/org/test-college-hackathon-club/e/arbiter-test-hackathon/teams", "organizer@test-college.example"),
    ("org-judges", "/org/test-college-hackathon-club/judges", "organizer@test-college.example"),
    ("progress", f"/progress/{DEMO}", "founder"),
    ("f-events", "/founders/events", "founder"),
    ("f-outbox", "/founders/outbox", "founder"),
]
FREEZE = "*,*::before,*::after{animation-delay:0s!important;animation-duration:0s!important;transition:none!important}"


def main() -> None:
    base, out = sys.argv[1].rstrip("/"), pathlib.Path(sys.argv[2])
    only = set(sys.argv[3:])
    out.mkdir(parents=True, exist_ok=True)
    me = founder()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        contexts: dict = {}

        def ctx(who, width):
            key = (who, width)
            if key not in contexts:
                c = browser.new_context(viewport={"width": width, "height": 900}, device_scale_factor=1,
                                        is_mobile=width < 500, has_touch=width < 500)
                if who:
                    pg = c.new_page()
                    pg.goto(base + "/login")
                    pg.fill("#email", me if who == "founder" else who)
                    pg.click("form[action='/dev-login'] button[type=submit]")
                    pg.wait_for_load_state()
                    pg.close()
                contexts[key] = c
            return contexts[key]

        for name, path, who in PAGES:
            if only and name not in only:
                continue
            for width, tag in ((1440, "desktop"), (390, "phone")):
                c = ctx(who, width)
                pg = c.new_page()
                url = path
                if "@first" in path:                       # the first team in the room
                    pg.goto(base + f"/judge/{DEMO}")
                    href = pg.eval_on_selector("a[href*='/t/']", "a => a.getAttribute('href')")
                    url = href
                for theme in ("dark", "light"):
                    pg.add_init_script(f"try{{localStorage.setItem('arb-theme','{theme}')}}catch(e){{}}")
                    resp = pg.goto(base + url)
                    pg.add_style_tag(content=FREEZE)
                    pg.wait_for_timeout(250)
                    f = out / f"{name}-{theme}-{tag}.png"
                    pg.screenshot(path=str(f), full_page=True)
                    print(resp.status if resp else "?", f.name, pg.url.replace(base, ""))
                pg.close()
        browser.close()


if __name__ == "__main__":
    main()
