"""Images for students: the share card (with a QR code to the team's project page) and certificates (on the organizer's own
template, or on Arbiter's), each with a code anyone can check at /c/<code>. Drawn with Pillow from fonts and marks in cardkit/."""
from __future__ import annotations

import io
import secrets
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

KIT = Path(__file__).resolve().parent / "cardkit"
ART = Path(__file__).resolve().parent / "static" / "art"
CREAM, PAPER, INK, INK2, MUTED, WINE, BRASS = "#F4EAE2", "#FCF8F3", "#1E1917", "#4A3F3A", "#7D6E66", "#6E2B2E", "#A8823F"


@lru_cache(maxsize=64)
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(KIT / f"{name}.ttf"), size)


@lru_cache(maxsize=8)
def _image(path: str) -> Image.Image:
    return Image.open(path).convert("RGBA")


def mark(name: str, height: int) -> Image.Image:
    im = _image(str(KIT / name))
    return im.resize((max(1, round(im.width * height / im.height)), height), Image.LANCZOS)


def wrap(draw: ImageDraw.ImageDraw, text: str, f, width: int, max_lines: int) -> list[str]:
    words, lines, line = (text or "").split(), [], ""
    for w in words:
        test = (line + " " + w).strip()
        if draw.textlength(test, font=f) <= width:
            line = test
        else:
            if line:
                lines.append(line)
            line = w
        if len(lines) == max_lines:
            break
    if line and len(lines) < max_lines:
        lines.append(line)
    if len(lines) == max_lines and " ".join(lines) != " ".join(words):
        last = lines[-1]
        while last and draw.textlength(last + "…", font=f) > width:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return lines


def fit(draw, text: str, name: str, start: int, smallest: int, width: int, max_lines: int):
    """The biggest size (from start down to smallest) at which the text fits in max_lines lines."""
    size = start
    while size > smallest:
        f = font(name, size)
        lines = wrap(draw, text, f, width, max_lines)
        if " ".join(lines).replace("…", "") == " ".join(text.split()):
            return f, lines
        size -= 4
    f = font(name, smallest)
    return f, wrap(draw, text, f, width, max_lines)


def qr_image(url: str, size: int, dark: str = INK, light: str = PAPER) -> Image.Image:
    import segno
    q = segno.make(url, error="m")
    matrix = [list(row) for row in q.matrix]
    n, quiet = len(matrix), 2
    cells = n + 2 * quiet
    im = Image.new("RGB", (cells, cells), light)
    px = im.load()
    for y, row in enumerate(matrix):
        for x, v in enumerate(row):
            if v:
                px[x + quiet, y + quiet] = Image.new("RGB", (1, 1), dark).getpixel((0, 0))
    return im.resize((size, size), Image.NEAREST)


def rounded(draw, box, radius, fill, outline=None, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def waves_background(w: int, h: int) -> Image.Image:
    bg = Image.new("RGB", (w, h), CREAM)
    waves = _image(str(ART / "paper-waves.webp"))
    scale = max(w / waves.width, h * 0.62 / waves.height)
    sw, sh = round(waves.width * scale), round(waves.height * scale)
    wv = waves.resize((sw, sh), Image.LANCZOS)
    bg.paste(wv.convert("RGB"), ((w - sw) // 2, h - sh))
    return bg


def png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()


def pdf(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "PDF", resolution=200)
    return buf.getvalue()


# ---------------------------------------------------------------- the share card (1080 × 1350, for WhatsApp, Instagram, LinkedIn)
def share_card(*, event_name: str, project: str, tagline: str, team: str, members: list[str], url: str, award: str = "") -> bytes:
    W, H, M = 1080, 1350, 84
    im = waves_background(W, H)
    d = ImageDraw.Draw(im)
    # header: the emblem, ARBITER, by TECH GATES
    em = mark("emblem.webp", 112)
    im.paste(em, (M - 10, 64), em)
    aw = mark("arbiter-word.png", 46)
    im.paste(aw, (M + em.width + 6, 88), aw)
    by = font("TechGatesDisplay", 20)
    d.text((M + em.width + 8, 146), "BY", font=by, fill=MUTED)
    tg = mark("techgates-word.png", 19)
    im.paste(tg, (M + em.width + 44, 146), tg)
    # what was built, and where
    y = 290
    label = font("TechGatesDisplay", 28)
    d.text((M, y), ("BUILT AT " + event_name).upper()[:60], font=label, fill=WINE)
    d.line((M, y + 50, M + 120, y + 50), fill=BRASS, width=3)
    y += 84
    f, lines = fit(d, project or team, "ArbiterDisplay", 112, 64, W - 2 * M, 3)
    for line in lines:
        d.text((M, y), line, font=f, fill=INK)
        y += round(f.size * 1.08)
    y += 34
    if tagline:
        tf = font("TextMedium", 38)
        for line in wrap(d, tagline, tf, W - 2 * M, 3):
            d.text((M, y), line, font=tf, fill=INK2)
            y += 54
    y += 22
    who = font("TextBold", 32)
    d.text((M, y), f"Team {team}", font=who, fill=INK)
    y += 48
    if members:
        mf = font("TextMedium", 28)
        for line in wrap(d, " · ".join(members), mf, W - 2 * M, 2):
            d.text((M, y), line, font=mf, fill=MUTED)
            y += 40
    if award:
        af = font("TechGatesDisplay", 30)
        tw = d.textlength(award.upper(), font=af)
        rounded(d, (M, y + 22, M + tw + 56, y + 84), 31, WINE)
        d.text((M + 28, y + 36), award.upper(), font=af, fill="#FBF3EF")
    # the QR panel
    py = H - 320
    rounded(d, (M - 20, py, W - M + 20, H - 70), 28, PAPER, outline="#E2D2C4", width=2)
    q = qr_image(url, 196)
    im.paste(q, (M + 8, py + 27))
    d.text((M + 236, py + 52), "Scan to see the project", font=font("TextBold", 36), fill=INK)
    uf = font("TextMedium", 24)
    ty = py + 104
    short = url.replace("https://", "").replace("http://", "")
    host, _, path = short.partition("/")
    for line in (host, "/" + path):                       # the link on two lines: the site, then the page
        while d.textlength(line, font=uf) > W - 2 * M - 250:
            line = line[:-2] + "…"
        d.text((M + 236, ty), line, font=uf, fill=MUTED)
        ty += 34
    d.text((M + 236, py + 186), "Made with Arbiter", font=font("TechGatesDisplay", 22), fill=WINE)
    return png(im)


# ---------------------------------------------------------------- certificates
def new_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "ARB-" + "".join(secrets.choice(alphabet) for _ in range(4)) + "-" + "".join(secrets.choice(alphabet) for _ in range(4))


def certificate(*, name: str, team: str, project: str, event_name: str, org_name: str, date_text: str, award: str,
                code: str, verify_url: str, template: bytes | None = None, layout: dict | None = None,
                complimentary: bool = False) -> Image.Image:
    if complimentary:
        return _default_certificate(name=name, team=team, project=project, event_name=event_name, org_name=org_name,
                                    date_text=date_text, award=award, code=code, verify_url=verify_url, complimentary=True)
    if template:
        return _on_template(name=name, team=team, project=project, award=award, code=code, verify_url=verify_url,
                            template=template, layout=layout or {})
    return _default_certificate(name=name, team=team, project=project, event_name=event_name, org_name=org_name,
                                date_text=date_text, award=award, code=code, verify_url=verify_url)


def _centered(d, cx, y, text, f, fill):
    d.text((cx - d.textlength(text, font=f) / 2, y), text, font=f, fill=fill)


def _on_template(*, name, team, project, award, code, verify_url, template: bytes, layout: dict) -> Image.Image:
    im = Image.open(io.BytesIO(template)).convert("RGB")
    if im.width > 3000:
        im = im.resize((3000, round(im.height * 3000 / im.width)), Image.LANCZOS)
    d = ImageDraw.Draw(im)
    w, h = im.size
    cx, cy = w * float(layout.get("name_x", 50)) / 100, h * float(layout.get("name_y", 50)) / 100
    size = max(12, round(w * float(layout.get("name_size", 5)) / 100))
    colour = layout.get("colour") or INK
    nf = font("TextBold" if layout.get("font") != "display" else "ArbiterDisplay", size)
    _centered(d, cx, cy - size * .6, name, nf, colour)
    sub = []
    if layout.get("show_team", True):
        sub.append(f"Team {team}" + (f" · {project}" if project and project != team else ""))
    if award and layout.get("show_award", True):
        sub.append(award)
    sf = font("TextMedium", max(10, round(size * .42)))
    y = cy + size * .75
    for line in sub:
        _centered(d, cx, y, line, sf, colour)
        y += sf.size * 1.4
    # the check, small, bottom right
    qs = max(60, round(w * .07))
    q = qr_image(verify_url, qs, dark=INK, light="#FFFFFF")
    im.paste(q, (w - qs - round(w * .025), h - qs - round(h * .035)))
    cf = font("TextMedium", max(10, round(w * .009)))
    t = f"Verify {code}"
    d.text((w - qs - round(w * .025) - d.textlength(t, font=cf) - 12, h - round(h * .035) - cf.size * 1.3), t, font=cf, fill=colour)
    return im


def _default_certificate(*, name, team, project, event_name, org_name, date_text, award, code, verify_url, complimentary=False) -> Image.Image:
    W, H = 2000, 1414
    im = waves_background(W, H)
    d = ImageDraw.Draw(im)
    d.rectangle((48, 48, W - 48, H - 48), outline=BRASS, width=4)
    d.rectangle((64, 64, W - 64, H - 64), outline="#D9C7AE", width=2)
    em = mark("emblem.webp", 170)
    im.paste(em, ((W - em.width) // 2, 110), em)
    title = "CERTIFICATE OF APPRECIATION" if complimentary else "CERTIFICATE OF " + ("ACHIEVEMENT" if award else "PARTICIPATION")
    _centered(d, W / 2, 310, title, font("TechGatesDisplay", 44), WINE)
    d.line((W / 2 - 90, 378, W / 2 + 90, 378), fill=BRASS, width=3)
    _centered(d, W / 2, 430, "This certifies that", font("TextMedium", 40), INK2)
    nf, lines = fit(d, name, "ArbiterDisplay", 120, 64, W - 400, 1)
    _centered(d, W / 2, 500, lines[0] if lines else name, nf, INK)
    body = f"took part in {event_name}, organized by {org_name}, with team {team}" + (f", building {project}" if project and project != team else "") + "."
    bf = font("TextMedium", 40)
    y = 680
    for line in wrap(d, body, bf, W - 520, 3):
        _centered(d, W / 2, y, line, bf, INK2)
        y += 58
    if award:
        _centered(d, W / 2, y + 20, f"and was awarded {award}.", font("TextBold", 44), WINE)
    if complimentary:
        _centered(d, W / 2, y + (90 if award else 24), f"A complimentary certificate from Arbiter by TechGates. The official certificate of {event_name} comes from its organizers.",
                  font("TextMedium", 24), MUTED)
    # the signature row
    sy = H - 330
    sf, lf = font("TextBold", 34), font("TechGatesDisplay", 22)
    _centered(d, 520, sy, "Arbiter by TechGates" if complimentary else org_name, sf, INK)
    d.line((340, sy + 52, 700, sy + 52), fill=BRASS, width=2)
    _centered(d, 520, sy + 66, "WITH CONGRATULATIONS" if complimentary else "ORGANIZED BY", lf, MUTED)
    _centered(d, W - 520, sy, date_text, sf, INK)
    d.line((W - 700, sy + 52, W - 340, sy + 52), fill=BRASS, width=2)
    _centered(d, W - 520, sy + 66, "DATE", lf, MUTED)
    q = qr_image(verify_url, 150)
    im.paste(q, ((W - 150) // 2, H - 360))
    _centered(d, W / 2, H - 196, f"Verify {code}", font("TextMedium", 24), MUTED)
    aw = mark("arbiter-word.png", 30)
    im.paste(aw, ((W - aw.width) // 2 - 70, H - 150), aw)
    tg = mark("techgates-word.png", 22)
    d.text(((W - aw.width) // 2 - 70 + aw.width + 18, H - 146), "BY", font=font("TechGatesDisplay", 20), fill=MUTED)
    im.paste(tg, ((W - aw.width) // 2 - 70 + aw.width + 56, H - 146), tg)
    return im
