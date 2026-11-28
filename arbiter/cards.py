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
CREAM, PAPER, INK, INK2, MUTED, WINE, BRASS = "#F6F0E6", "#FCF9F4", "#16181D", "#3B3F47", "#767B85", "#7A1E2C", "#B8913A"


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
    d.text((M, y), team_label(team), font=who, fill=INK)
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
def team_label(team: str) -> str:
    """'Team Lumen' stays as it is; 'Lumen' becomes 'Team Lumen'."""
    team = (team or "").strip()
    return team if team.lower().startswith("team") else f"Team {team}"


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
        sub.append(team_label(team) + (f" · {project}" if project and project != team else ""))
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


def _tracked(d, x, y, text, f, fill, spacing, anchor="c"):
    """Letter-spaced capitals, as engraved certificates use. anchor c centres on x, l starts at x."""
    widths = [d.textlength(ch, font=f) for ch in text]
    total = sum(widths) + spacing * (len(text) - 1)
    cx = x - total / 2 if anchor == "c" else x
    for ch, w in zip(text, widths):
        d.text((cx, y), ch, font=f, fill=fill)
        cx += w + spacing
    return total


def _divider(d, cx, y, half, colour):
    """A rule with a small diamond in the middle."""
    d.line((cx - half, y, cx - 16, y), fill=colour, width=2)
    d.line((cx + 16, y, cx + half, y), fill=colour, width=2)
    d.polygon([(cx, y - 9), (cx + 9, y), (cx, y + 9), (cx - 9, y)], fill=colour)


def _corner(d, x, y, sx, sy, colour):
    """An L-shaped bracket with a diamond, at one corner of the inner frame."""
    L = 70
    d.line((x, y, x + sx * L, y), fill=colour, width=5)
    d.line((x, y, x, y + sy * L), fill=colour, width=5)
    c = (x + sx * 22, y + sy * 22)
    d.polygon([(c[0], c[1] - 9), (c[0] + 9, c[1]), (c[0], c[1] + 9), (c[0] - 9, c[1])], fill=colour)


def _tint(im: Image.Image, colour: str, strength: float = 1.0) -> Image.Image:
    """A drawing or wordmark in one colour, keeping its shape (its alpha) and its line weight (its darkness)."""
    im = im.convert("RGBA")
    grey = im.convert("L")
    alpha = Image.eval(im.getchannel("A"), lambda v: v)
    ink = Image.eval(grey, lambda v: 255 - v)                       # dark lines count most
    a = Image.composite(ink, Image.new("L", im.size, 0), alpha)
    a = Image.eval(a, lambda v: min(255, round(v * 1.6 * strength)))
    out = Image.new("RGBA", im.size, colour); out.putalpha(a)
    return out


def _wine_background(W: int, H: int) -> Image.Image:
    """Wine red with a soft light from the top right, and the Arbiter emblem in gold on the right."""
    base = Image.new("RGB", (W, H), "#4A111A")
    glow = Image.radial_gradient("L").resize((round(W * 1.5), round(H * 1.7)))
    glow = Image.eval(glow, lambda v: 255 - v)
    light = Image.new("RGB", glow.size, "#93303F")
    canvas = Image.new("RGB", glow.size, "#4A111A")
    canvas = Image.composite(light, canvas, glow)
    base.paste(canvas.crop((round(W * 0.15), round(H * 0.45), round(W * 0.15) + W, round(H * 0.45) + H)))
    em = _image(str(ART / "emblem.webp"))
    h = round(H * 0.66)
    em = em.resize((round(em.width * h / em.height), h), Image.LANCZOS)
    em = _tint(em, "#D9B56A", 0.62)
    base.paste(em, (round(W * 0.75 - em.width / 2), round((H - h) / 2) - 20), em)
    return base


def _emblem_background(W: int, H: int) -> Image.Image:
    """Ivory paper with the Arbiter emblem standing on the right; the left stays calm for the words."""
    paper = Image.new("RGB", (W, H), CREAM)
    em = _image(str(ART / "emblem.webp"))
    h = round(H * 0.66)
    em = em.resize((round(em.width * h / em.height), h), Image.LANCZOS)
    alpha = em.getchannel("A").point(lambda v: round(v * 0.82))
    em.putalpha(alpha)
    paper.paste(em, (round(W * 0.75 - em.width / 2), round((H - h) / 2) - 20), em)
    return paper


def _default_certificate(*, name, team, project, event_name, org_name, date_text, award, code, verify_url, complimentary=False) -> Image.Image:
    """Arbiter's certificate, laid out the way formal certificates are: issuer, title, "this is to certify that", the name
    (the largest thing on the page), what they did, the award, then signatures, date and a verifiable ID with a QR code.
    The words sit in a left column with generous margins; the Arbiter emblem stands on the right."""
    W, H = 2000, 1414
    # on wine: cream words, gold for the title, the frame and the ribbon
    INK, INK2, MUTED, WINE, BRASS, PAPER, TAILS = "#FBF3EA", "#EADBCB", "#CDB7A4", "#C9A043", "#C9A043", "#3A0E15", "#8C6A1E"
    im = _wine_background(W, H)
    d = ImageDraw.Draw(im)
    # frame: a gold outer rule, a fine gold inner rule, brackets in the corners
    d.rectangle((40, 40, W - 40, H - 40), outline=WINE, width=6)
    d.rectangle((62, 62, W - 62, H - 62), outline=BRASS, width=2)
    for x, y, sx, sy in ((84, 84, 1, 1), (W - 84, 84, -1, 1), (84, H - 84, 1, -1), (W - 84, H - 84, -1, -1)):
        _corner(d, x, y, sx, sy, BRASS)
    page = im
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))   # the words go on their own layer, so a long block can be fitted
    d = ImageDraw.Draw(im)

    L, R = 190, 1070                         # the text column
    cx = (L + R) / 2
    width = R - L
    y = 136
    # the issuer
    issuer = "ARBITER BY TECHGATES" if complimentary else (org_name or "").upper()
    lf = font("TechGatesDisplay", 30)
    while _tracked(ImageDraw.Draw(Image.new("RGB", (1, 1))), 0, 0, issuer, lf, INK, 6) > width and lf.size > 18:
        lf = font("TechGatesDisplay", lf.size - 2)
    _tracked(d, cx, y, issuer, lf, MUTED, 6)
    y += lf.size + 34
    # the title
    if complimentary:
        _centered(d, cx, y, "Congratulations", font("ArbiterDisplay", 104), WINE)
        y += 138
        _tracked(d, cx, y, "CERTIFICATE OF PARTICIPATION", font("TechGatesDisplay", 34), INK, 8)
    else:
        _centered(d, cx, y, "Certificate", font("ArbiterDisplay", 112), WINE)
        y += 146
        _tracked(d, cx, y, "OF ACHIEVEMENT" if award else "OF PARTICIPATION", font("TechGatesDisplay", 38), INK, 10)
    y += 62
    _divider(d, cx, y, 220, BRASS)
    y += 42
    _centered(d, cx, y, "This is to certify that", font("TextMedium", 36), INK2)
    y += 70
    # the name, the largest thing on the page, on a rule
    nf, lines = fit(d, name, "ArbiterDisplay", 118, 66, width, 1)
    if " ".join(lines).endswith("…"):                       # a long name: two lines, never cut
        nf, lines = fit(d, name, "ArbiterDisplay", 84, 56, width, 2)
    for line in lines:
        _centered(d, cx, y, line, nf, INK)
        y += round(nf.size * 1.18)
    y += round(nf.size * 0.22)
    d.line((cx - 380, y, cx + 380, y), fill=BRASS, width=3)
    y += 38
    # what they did: one fact per line, then team and project as two labelled fields, never one long sentence
    _centered(d, cx, y, "has successfully participated in", font("TextMedium", 32), INK2)
    y += 52
    ef, elines = fit(d, event_name, "TextBold", 52, 34, width, 1)
    _centered(d, cx, y, elines[0] if elines else event_name, ef, INK)
    y += round(ef.size * 1.32)
    if complimentary and org_name:                          # the organizer is named at the top and signs the official one
        of, ol = fit(d, f"organized by {org_name}", "TextMedium", 28, 22, width, 1)
        _centered(d, cx, y, ol[0] if ol else org_name, of, MUTED)
        y += round(of.size * 1.3)
    y += 40
    fields = [("TEAM", team)] + ([("PROJECT", project)] if project and project != team else [])
    lab = font("TechGatesDisplay", 20)
    col = width / len(fields)
    tallest = 0
    for i, (label, value) in enumerate(fields):
        fx = L + col * i + col / 2
        _tracked(d, fx, y, label, lab, MUTED, 5)
        vf, vl = fit(d, value, "TextBold", 34, 24, round(col) - 50, 1)
        if " ".join(vl).endswith("…"):
            vf, vl = fit(d, value, "TextBold", 28, 22, round(col) - 50, 2)
        vy = y + 36
        for line in vl:
            _centered(d, fx, vy, line, vf, INK)
            vy += round(vf.size * 1.25)
        tallest = max(tallest, vy - y)
    if len(fields) == 2:
        d.line((cx, y + 4, cx, y + tallest - 6), fill=BRASS, width=2)
    y += tallest + 8
    if complimentary:
        y += 34
        note = f"A complimentary certificate from Arbiter by TechGates, not the official certificate of {event_name}."
        nf2 = font("TextMedium", 25)
        for line in wrap(d, note, nf2, width - 120, 2):
            _centered(d, cx, y, line, nf2, MUTED)
            y += 36
    # the award, on a wine ribbon
    if award:
        y += 40
        af = font("TechGatesDisplay", 38)
        text = award.upper()
        while d.textlength(text, font=af) + 10 * len(text) > width - 120 and af.size > 22:
            af = font("TechGatesDisplay", af.size - 2)
        tw = sum(d.textlength(ch, font=af) for ch in text) + 6 * (len(text) - 1)
        bw, bh = tw + 110, af.size + 40
        box = (cx - bw / 2, y, cx + bw / 2, y + bh)
        d.polygon([(box[0] - 26, y), (box[0], y + bh / 2), (box[0] - 26, y + bh)], fill=TAILS)   # ribbon tails
        d.polygon([(box[2] + 26, y), (box[2], y + bh / 2), (box[2] + 26, y + bh)], fill=TAILS)
        d.rectangle(box, fill=WINE)
        d.line((box[0] + 10, y + 8, box[2] - 10, y + 8), fill=PAPER, width=1)
        d.line((box[0] + 10, y + bh - 8, box[2] - 10, y + bh - 8), fill=PAPER, width=1)
        _tracked(d, cx, y + (bh - af.size) / 2 - 4, text, af, PAPER, 6)
        y += bh

    # fit the block above the signatures: very long names, events and awards shrink it evenly, never overlap
    sy = H - 284
    top, limit = 120, sy - 76
    block = im.crop((L - 90, top, R + 90, max(round(y) + 24, top + 1)))
    if top + block.height > limit:
        k = (limit - top) / block.height
        block = block.resize((round(block.width * k), round(block.height * k)), Image.LANCZOS)
    im = page
    im.paste(block, (round(cx - block.width / 2), top), block)
    d = ImageDraw.Draw(im)
    # signatures and the seal
    sf, cap = font("TextBold", 32), font("TechGatesDisplay", 22)
    left_x, right_x = L + 170, R - 170
    who = "Arbiter by TechGates" if complimentary else org_name
    wf, wl = fit(d, who, "TextBold", 32, 24, 380, 1)
    if " ".join(wl).endswith("…"):
        wf, wl = fit(d, who, "TextBold", 26, 20, 380, 2)
    for i, line in enumerate(wl):
        _centered(d, left_x, sy + (i - len(wl) + 1) * round(wf.size * 1.2), line, wf, INK)
    d.line((left_x - 170, sy + 50, left_x + 170, sy + 50), fill=INK2, width=2)
    _tracked(d, left_x, sy + 64, "ISSUED BY" if complimentary else "ORGANIZER", cap, MUTED, 4)
    _centered(d, right_x, sy, date_text, sf, INK)
    d.line((right_x - 170, sy + 50, right_x + 170, sy + 50), fill=INK2, width=2)
    _tracked(d, right_x, sy + 64, "DATE OF ISSUE", cap, MUTED, 4)
    seal = _tint(mark("../static/art/seal.webp", 176), "#D9B56A", 1.5)
    im.paste(seal, (round(cx - seal.width / 2), sy - 66), seal)

    # the footer: verification on the left, the makers on the right
    q = qr_image(verify_url, 96, light=CREAM)
    fy = H - 172
    im.paste(q, (L - 20, fy))
    small, smallb = font("TextMedium", 22), font("TextBold", 24)
    d.text((L + 104, fy + 14), "Certificate ID", font=small, fill=MUTED)
    d.text((L + 104, fy + 42), code, font=smallb, fill=INK)
    d.text((L + 104, fy + 74), "Scan or visit " + verify_url.split("://")[-1], font=small, fill=MUTED)
    aw = _tint(mark("arbiter-word.png", 30), INK, 1.6)
    tg = _tint(mark("techgates-word.png", 22), INK, 1.6)
    bx = W - 150 - (aw.width + 56 + tg.width)
    by = H - 150
    im.paste(aw, (bx, by), aw)
    d.text((bx + aw.width + 18, by + 4), "BY", font=font("TechGatesDisplay", 20), fill=MUTED)
    im.paste(tg, (bx + aw.width + 56, by + 4), tg)
    return im
