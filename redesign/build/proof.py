"""Proof of the redesign: every one of the 65 pages in redesign/current/pages.json, shot again after the redesign.

    .venv\\Scripts\\python redesign\\build\\proof.py http://localhost:8800

Writes redesign/after/<role>/<n>-{dark,light,phone}.png, redesign/after/index.html (before | dark | light | phone, per page)
and one contact sheet per role, redesign/after/sheet-<role>.png. Localhost-only test sign-in; animations frozen for the shot.
"""
from __future__ import annotations

import html
import json
import pathlib
import sys

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[2]
CUR = ROOT / "redesign" / "current"
OUT = ROOT / "redesign" / "after"
FREEZE = "*,*::before,*::after{animation-delay:0s!important;animation-duration:0s!important;transition:none!important}"


def founder() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("FOUNDER_EMAILS="):
            return line.split("=", 1)[1].split(",")[0].strip()
    raise SystemExit("FOUNDER_EMAILS not in .env")


WHO = {"1-visitor": None, "2-new-user": "new.person@test-college.example", "3-organizer": "organizer@test-college.example",
       "4-judge": "judge1@test-college.example", "5-participant": "student1@test-college.example", "6-founder": "founder",
       "7-mobile": None}


def main() -> None:
    base = sys.argv[1].rstrip("/")
    pages = json.loads((CUR / "pages.json").read_text(encoding="utf-8"))
    OUT.mkdir(exist_ok=True)
    me = founder()
    done = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctxs = {}

        def ctx(role, width):
            key = (role, width)
            if key not in ctxs:
                c = browser.new_context(viewport={"width": width, "height": 900}, is_mobile=width < 500, has_touch=width < 500)
                who = WHO.get(role)
                if who:
                    pg = c.new_page()
                    pg.goto(base + "/login")
                    pg.fill("#email", me if who == "founder" else who)
                    pg.click("form[action='/dev-login'] button[type=submit]")
                    pg.wait_for_load_state()
                    pg.close()
                ctxs[key] = c
            return ctxs[key]

        for i, item in enumerate(pages, 1):
            role, path = item["role"], item["path"]
            folder = OUT / role
            folder.mkdir(exist_ok=True)
            stem = pathlib.Path(item["file"]).stem
            shots = {}
            for tag, width, theme in (("dark", 1440, "dark"), ("light", 1440, "light"), ("phone", 390, "dark")):
                pg = ctx(role, width).new_page()
                pg.add_init_script(f"try{{localStorage.setItem('arb-theme','{theme}');localStorage.setItem('arb-coach','1')}}catch(e){{}}")
                resp = pg.goto(base + path)
                pg.add_style_tag(content=FREEZE)
                pg.wait_for_timeout(150)
                f = folder / f"{stem}-{tag}.png"
                pg.screenshot(path=str(f), full_page=True)
                shots[tag] = f
                status = resp.status if resp else 0
                final = pg.url.replace(base, "")
                pg.close()
            done.append({**item, "after": {k: str(v.relative_to(OUT)).replace("\\", "/") for k, v in shots.items()},
                         "status_after": status, "final_after": final})
            print(f"{i:2}/65 {status} {role} {path}")
        browser.close()

    (OUT / "pages.json").write_text(json.dumps(done, indent=1), encoding="utf-8")
    write_index(done)
    for role in WHO:
        sheet(role, [d for d in done if d["role"] == role])


def write_index(done) -> None:
    css = ("body{font:14px system-ui;background:#0b0a0d;color:#eee;margin:0;padding:28px}h1{font-weight:600}"
           "h2{margin:36px 0 10px;border-bottom:1px solid #333;padding-bottom:6px}.row{display:grid;grid-template-columns:repeat(3,1fr) .45fr;"
           "gap:10px;margin:0 0 22px}figure{margin:0;background:#16151a;border-radius:10px;overflow:hidden}img{width:100%;height:300px;"
           "object-fit:cover;object-position:top;display:block}figcaption{padding:6px 9px;font-size:12px;color:#aaa}.p{color:#ff4d63;"
           "font:12px ui-monospace,monospace;margin:0 0 6px}a{color:inherit}")
    out = [f"<!doctype html><meta charset='utf-8'><title>Arbiter redesign: all 65 pages, before and after</title><style>{css}</style>",
           "<h1>Arbiter redesign: all 65 pages</h1><p>Before (old site) · after, dark · after, light · after, phone (390 px). "
           "Click any image for the full page.</p>"]
    role = None
    for d in done:
        if d["role"] != role:
            role = d["role"]
            out.append(f"<h2>{html.escape(role)}</h2>")
        before = "../current/" + d["file"]
        cells = [("Before", before)] + [(f"After · {k}", v) for k, v in d["after"].items()]
        out.append(f"<p class='p'>{html.escape(d['path'])}</p><div class='row'>" + "".join(
            f"<a href='{html.escape(src)}' target='_blank'><figure><img loading='lazy' src='{html.escape(src)}'>"
            f"<figcaption>{cap}</figcaption></figure></a>" for cap, src in cells) + "</div>")
    (OUT / "index.html").write_text("\n".join(out), encoding="utf-8")


def sheet(role, items) -> None:
    """One image per role: a row per page, before | dark | light | phone (the top of each page)."""
    if not items:
        return
    W, H, P = 420, 300, 140
    rows = []
    for d in items:
        cells = []
        for src, w in ((CUR / d["file"], W), (OUT / d["after"]["dark"], W), (OUT / d["after"]["light"], W), (OUT / d["after"]["phone"], P)):
            try:
                im = Image.open(src).convert("RGB")
            except OSError:
                im = Image.new("RGB", (w, H), "#222")
            im = im.crop((0, 0, im.width, min(im.height, int(im.width * H / w))))
            cells.append(im.resize((w, int(im.height * w / im.width))))
        rows.append(cells)
    total_w = W * 3 + P + 4 * 8
    sh = Image.new("RGB", (total_w, len(rows) * (H + 10)), "#0b0a0d")
    for r, cells in enumerate(rows):
        x = 0
        for c in cells:
            sh.paste(c, (x, r * (H + 10)))
            x += c.width + 8
    sh.save(OUT / f"sheet-{role}.png")


if __name__ == "__main__":
    main()
