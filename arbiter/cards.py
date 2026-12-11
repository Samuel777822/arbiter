"""Images for participants: the share card (with a QR code to the team's project page) and certificates (on the organizer's own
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
# 30 Nov redesign (v2): the dark stage with Crimson light. B1 beam, B2 core, B3 shadow; FG text on the stage.
STAGE, FG, FG2, FG3, B1, B2, B3, ACC = "#070508", "#F4F1EC", "#C2BDC6", "#9A95A0", "#FF2D4A", "#FFB35C", "#5C0A1C", "#FF4D63"
# the names the drawing code uses → the font files in cardkit/ (Space Grotesk, Newsreader italic, Geist Mono, Arbiter Display v2;
# TechGates Display stays the TechGates brand's own)
FONT_FILES = {"TextMedium": "SpaceGrotesk-Medium", "TextBold": "SpaceGrotesk-Bold", "ArbiterDisplay": "ArbiterDisplay-v2",
              "Serif": "Newsreader-Italic", "Mono": "GeistMono-Medium", "TechGatesDisplay": "TechGatesDisplay"}


@lru_cache(maxsize=64)
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(KIT / f"{FONT_FILES.get(name, name)}.ttf"), size)


@lru_cache(maxsize=16)
def draw_mark(height: int, colour: str = FG) -> Image.Image:
    """Mark B, the balance A (the B1 drawing in templates/_sprite.html), drawn at 6x and scaled down for smooth edges."""
    k = 6 * height / 32
    big = Image.new("RGBA", (round(32 * k), round(32 * k)), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)

    def line(x1, y1, x2, y2, w):
        w = max(1, round(w * k))
        d.line((x1 * k, y1 * k, x2 * k, y2 * k), fill=colour, width=w)
        for x, y in ((x1, y1), (x2, y2)):                         # round caps
            d.ellipse((x * k - w / 2, y * k - w / 2, x * k + w / 2, y * k + w / 2), fill=colour)
    r, w = 2.1 * k, 1.8 * k
    d.ellipse((16 * k - r, 5 * k - r, 16 * k + r, 5 * k + r), outline=colour, width=max(1, round(w)))   # the pivot ring
    line(15.2, 7, 9.4, 28, 2.3); line(16.8, 7, 22.6, 28, 2.3)       # the legs of the A
    line(4, 14.2, 28, 14.2, 2.3)                                    # the beam
    for cx in (4.6, 27.4):
        line(cx, 14.2, cx - 2, 20, 1.1); line(cx, 14.2, cx + 2, 20, 1.1)   # the cords
        d.pieslice(((cx - 3) * k, 17 * k, (cx + 3) * k, 23 * k), 0, 180, fill=colour)   # the pan
    line(7.6, 28, 11.6, 28, 1.8); line(20.4, 28, 24.4, 28, 1.8)     # the feet
    return big.resize((height, height), Image.LANCZOS)


def wordmark(height: int, colour: str = FG) -> Image.Image:
    """The word "Arbiter" in Arbiter Display (as static/art/arbiter-word.svg), tightly cropped."""
    f = font("ArbiterDisplay", round(height * 1.45))
    tmp = Image.new("RGBA", (round(f.getlength("Arbiter")) + 40, round(height * 2.6)), (0, 0, 0, 0))
    ImageDraw.Draw(tmp).text((20, 10), "Arbiter", font=f, fill=colour)
    return tmp.crop(tmp.getbbox() or (0, 0, 1, 1))


def stage_background(W: int, H: int, beams_from: float = 0.45) -> Image.Image:
    """The site's dark stage (a fresh copy, safe to draw on). 11 Dec (audit): drawing it took about 2 seconds of CPU (the
    beams' blur on a 3,800-pixel square), and every certificate download drew it again. It depends only on its size, so it is
    drawn once per size and kept (memoization); each caller gets its own copy, in a few milliseconds."""
    return _stage_background(W, H, beams_from).copy()


@lru_cache(maxsize=4)
def _stage_background(W: int, H: int, beams_from: float = 0.45) -> Image.Image:
    """The site's dark stage: near-black, drifting Crimson light beams on the right, a faint grid, darker where the words sit."""
    from PIL import ImageChops, ImageFilter
    base = Image.new("RGB", (W, H), STAGE)
    L = round(max(W, H) * 1.9)
    beams = Image.new("RGB", (L, L), (0, 0, 0))
    bd = ImageDraw.Draw(beams)
    stops = [(0, B3), (.3, B1), (.48, B2), (.56, B1), (.8, B3), (1, (0, 0, 0))]

    def hexrgb(c):
        return c if isinstance(c, tuple) else tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
    for x, wdt, strength in ((.40, .018, .5), (.46, .035, .95), (.52, .02, .7), (.57, .045, 1), (.64, .022, .65), (.70, .04, .8), (.78, .02, .5), (.84, .03, .45)):
        for yy in range(0, L, 4):                                   # each beam: a vertical gradient strip
            t = yy / L
            for (a, ca), (b, cb) in zip(stops, stops[1:]):
                if a <= t <= b:
                    m = (t - a) / (b - a)
                    c = tuple(round((hexrgb(ca)[i] * (1 - m) + hexrgb(cb)[i] * m) * strength) for i in range(3))
                    break
            bd.rectangle((round(L * x), yy, round(L * (x + wdt)), yy + 4), fill=c)
    beams = beams.filter(ImageFilter.GaussianBlur(round(L * .007))).rotate(-28, resample=Image.BICUBIC)
    off = ((L - W) // 2 - round(W * (beams_from - .45)), (L - H) // 2)
    beams = beams.crop((off[0], off[1], off[0] + W, off[1] + H))
    base = ImageChops.screen(base, beams)
    # darker on the left, where the words go
    shade = Image.linear_gradient("L").rotate(90, expand=True).resize((W, H))
    shade = Image.eval(shade, lambda v: round(255 * min(1, max(0, (v / 255 - .35) * 2.2))))
    base = Image.composite(base, Image.new("RGB", (W, H), STAGE), shade)
    grid = Image.new("RGB", (W, H), (0, 0, 0))                     # a faint grid, only where the stage is dark (lighten blend)
    g = ImageDraw.Draw(grid)
    for gx in range(0, W, 64):
        g.line((gx, 0, gx, H), fill=(20, 16, 20))
    for gy in range(0, H, 64):
        g.line((0, gy, W, gy), fill=(20, 16, 20))
    return ImageChops.lighter(base, grid)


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


def png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "PNG", compress_level=3)   # 11 Dec (audit): optimize=True took 1.8 s; this 0.14 s, 16% bigger
    return buf.getvalue()


def pdf(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "PDF", resolution=200)
    return buf.getvalue()


# ---------------------------------------------------------------- the share card (1080 × 1350, for WhatsApp, Instagram, LinkedIn)
def share_card(*, event_name: str, project: str, tagline: str, team: str, members: list[str], url: str, award: str = "") -> bytes:
    """The share card (1080 × 1350) in the site's look: the dark stage with Crimson light, mark B and the Arbiter wordmark."""
    W, H, M = 1080, 1350, 84
    im = stage_background(W, H)
    d = ImageDraw.Draw(im)
    # header: mark B, Arbiter, by TechGates (the TechGates word in white, as on the dark site)
    mk = draw_mark(84)
    im.paste(mk, (M - 6, 70), mk)
    aw = wordmark(40)
    im.paste(aw, (M + 98, 84), aw)
    d.text((M + 100, 138), "BY", font=font("TechGatesDisplay", 18), fill=FG3)
    tg = _tint(mark("techgates-word.png", 17), FG, 1.6)
    im.paste(tg, (M + 134, 139), tg)
    # what was built, and where
    y = 300
    label = font("Mono", 24)
    d.text((M, y), "§  BUILT AT " + (event_name or "").upper()[:46], font=label, fill=ACC)
    y += 62
    f, lines = fit(d, project or team, "TextBold", 116, 62, W - 2 * M, 3)
    for line in lines:
        d.text((M, y), line, font=f, fill=FG)
        y += round(f.size * 1.02)
    y += 26
    if tagline:
        tf = font("Serif", 42)
        for line in wrap(d, tagline, tf, W - 2 * M - 40, 3):
            d.text((M, y), line, font=tf, fill="#DDD7E0")
            y += 56
    y += 26
    d.text((M, y), team_label(team), font=font("TextBold", 32), fill=FG)
    y += 48
    if members:
        mf = font("TextMedium", 27)
        for line in wrap(d, " · ".join(members), mf, W - 2 * M, 2):
            d.text((M, y), line, font=mf, fill=FG3)
            y += 38
    if award:                                                   # the award on a lit pill
        af = font("TextBold", 30)
        text = award.upper()
        tw = d.textlength(text, font=af) + 22
        pill = Image.linear_gradient("L").rotate(90, expand=True).resize((round(tw + 64), 64))
        lit = Image.composite(Image.new("RGB", pill.size, B2), Image.new("RGB", pill.size, B1), pill)
        maskp = Image.new("L", pill.size, 0); ImageDraw.Draw(maskp).rounded_rectangle((0, 0, pill.width - 1, 63), radius=32, fill=255)
        im.paste(lit, (M, y + 22), maskp)
        d.ellipse((M + 28, y + 48, M + 40, y + 60), fill="#FFFFFF")      # a lit dot, like the site's chips
        d.text((M + 54, y + 36), text, font=af, fill="#FFFFFF")
    # the QR panel, light so every phone camera reads it
    py = H - 300
    rounded(d, (M - 20, py, W - M + 20, H - 64), 28, FG, outline=None)
    q = qr_image(url, 186, dark=STAGE, light=FG)
    im.paste(q, (M + 6, py + 25))
    d.text((M + 226, py + 44), "Scan to see the project", font=font("TextBold", 36), fill=STAGE)
    uf = font("Mono", 22)
    ty = py + 100
    short = url.replace("https://", "").replace("http://", "")
    host, _, path = short.partition("/")
    for line in (host, "/" + path):                       # the link on two lines: the site, then the page
        while d.textlength(line, font=uf) > W - 2 * M - 240:
            line = line[:-2] + "…"
        d.text((M + 226, ty), line, font=uf, fill="#4F4A54")
        ty += 32
    d.text((M + 226, py + 176), "Made with Arbiter", font=font("Serif", 30), fill="#9B1B30")
    return png(im)


# ---------------------------------------------------------------- certificates
def team_label(team: str) -> str:
    """'Team Lumen' stays as it is; 'Lumen' becomes 'Team Lumen'."""
    team = (team or "").strip()
    return team if team.lower().startswith("team") else f"Team {team}"


def new_code() -> str:
    """1 Dec (security review): 12 random characters from 32 (60 bits, about 10^18 codes), so guessing a real certificate is
    hopeless even with forged addresses, and no global lockout is needed. Older 8-character codes still check."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "ARB-" + "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))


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


def erase_colour(im: Image.Image, box: tuple[int, int, int, int], pad: int = 6) -> str:
    """4 Dec (boss): the colour to fill an erased area with: the median of a thin ring of pixels around it. The median, not the
    average, so a letter touching the edge can't tint the fill."""
    from statistics import median
    x0, y0, x1, y1 = box
    W, H = im.size
    strips = [(x0 - pad, y0 - pad, x1 + pad, y0), (x0 - pad, y1, x1 + pad, y1 + pad),
              (x0 - pad, y0, x0, y1), (x1, y0, x1 + pad, y1)]
    px = []
    for a, b, c, d in strips:
        a, b, c, d = max(0, a), max(0, b), min(W, c), min(H, d)
        if c > a and d > b:
            raw = im.crop((a, b, c, d)).convert("RGB").tobytes()          # (getdata is deprecated in Pillow 13)
            px.extend(zip(raw[0::3], raw[1::3], raw[2::3]))
    if not px:
        return "#FFFFFF"
    return "#%02x%02x%02x" % tuple(int(median(p[i] for p in px)) for i in range(3))


def _box_px(b: dict, w: int, h: int) -> tuple[int, int, int, int]:
    """A box saved in percent of the design → pixels, corners in order and inside the image."""
    x0, x1 = sorted((float(b.get("x0", 0)), float(b.get("x1", 0))))
    y0, y1 = sorted((float(b.get("y0", 0)), float(b.get("y1", 0))))
    return (max(0, round(w * x0 / 100)), max(0, round(h * y0 / 100)), min(w, round(w * x1 / 100)), min(h, round(h * y1 / 100)))


def template_base(template: bytes, layout: dict) -> Image.Image:
    """The organizer's design at most 3,000 px wide, with the areas they erased (sample name, another site's QR...) filled."""
    im = Image.open(io.BytesIO(template)).convert("RGB")
    if im.width > 3000:
        im = im.resize((3000, round(im.height * 3000 / im.width)), Image.LANCZOS)
    d = ImageDraw.Draw(im)
    for b in layout.get("erase") or []:
        box = _box_px(b, *im.size)
        if box[2] > box[0] and box[3] > box[1]:
            d.rectangle(box, fill=b.get("c") or erase_colour(im, box))
    return im


def _fit(d, text: str, name: str, size: int, width: float) -> ImageFont.FreeTypeFont:
    """The font at `size`, made smaller until the text fits in `width` (long names, long award labels)."""
    f = font(name, size)
    while size > 10 and d.textlength(text, font=f) > width:
        size = int(size * .92)
        f = font(name, size)
    return f


def _ink_on(colour: str) -> str:
    """Dark or white text, whichever reads better on `colour`."""
    c = colour.lstrip("#")
    try:
        r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return INK
    return "#111111" if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else "#FFFFFF"


def _badge(im: Image.Image, d, cx: float, cy: float, award: str, colour: str, width: float) -> None:
    """The award as a badge (4 Dec, boss): a filled tile with the award in it, e.g. where the design had a "2ND PLACE" block."""
    lines = [s.strip() for s in award.replace(" · ", ",").split(",") if s.strip()][:3] or [award]
    pad = width * .09
    fonts = [_fit(d, ln, "TextBold", round(width * (.2 if i == 0 else .1)), width - 2 * pad) for i, ln in enumerate(lines)]
    heights = [f.size * 1.15 for f in fonts]
    h = sum(heights) + 2 * pad
    x0, y0 = cx - width / 2, cy - h / 2
    d.rounded_rectangle((x0, y0, x0 + width, y0 + h), radius=round(width * .06), fill=colour)
    ink = _ink_on(colour)
    y = y0 + pad
    for ln, f, lh in zip(lines, fonts, heights):
        _centered(d, cx, y, ln, f, ink)
        y += lh


def _on_template(*, name, team, project, award, code, verify_url, template: bytes, layout: dict) -> Image.Image:
    """A certificate on the organizer's design. 4 Dec (boss): erased areas first, then the name, the award (a line under the name,
    or a badge where the organizer put it), and Arbiter's QR + code where the organizer put it (bottom right by default)."""
    im = template_base(template, layout)
    d = ImageDraw.Draw(im)
    w, h = im.size
    cx, cy = w * float(layout.get("name_x", 50)) / 100, h * float(layout.get("name_y", 50)) / 100
    size = max(12, round(w * float(layout.get("name_size", 5)) / 100))
    colour = layout.get("colour") or INK
    face = {"display": "ArbiterDisplay", "serif": "Serif"}.get(layout.get("font") or "", "TextBold")
    nf = _fit(d, name, face, size, w * .8)
    _centered(d, cx, cy - nf.size * .6, name, nf, colour)
    mode = layout.get("award_mode") or ("line" if layout.get("show_award", True) else "none")
    sub = []
    if layout.get("show_team", True):
        sub.append(team_label(team) + (f" · {project}" if project and project != team else ""))
    if award and mode == "line":
        sub.append(award)
    sf = font("TextMedium", max(10, round(size * .42)))
    y = cy + nf.size * .75
    for line in sub:
        _centered(d, cx, y, line, _fit(d, line, "TextMedium", sf.size, w * .8), colour)
        y += sf.size * 1.4
    if award and mode == "badge":
        _badge(im, d, w * float(layout.get("award_x", 12)) / 100, h * float(layout.get("award_y", 47)) / 100, award,
               layout.get("award_colour") or colour, w * float(layout.get("award_size", 15)) / 100)
    # the check: Arbiter's QR and code, where the organizer put it (bottom right until they move it)
    qs = max(60, round(w * float(layout.get("qr_size", 7)) / 100))
    if layout.get("qr_x") is not None:
        qx, qy = round(w * float(layout["qr_x"]) / 100 - qs / 2), round(h * float(layout["qr_y"]) / 100 - qs / 2)
    else:
        qx, qy = w - qs - round(w * .025), h - qs - round(h * .035)
    qx, qy = max(0, min(w - qs, qx)), max(0, min(h - qs, qy))
    pad = max(4, qs // 14)
    d.rectangle((qx - pad, qy - pad, qx + qs + pad, qy + qs + pad), fill="#FFFFFF")
    im.paste(qr_image(verify_url, qs, dark=INK, light="#FFFFFF"), (qx, qy))
    cf = font("TextMedium", max(10, round(w * .009)))
    t = f"Verify {code}"
    if layout.get("qr_x") is not None:
        ty = qy + qs + pad + cf.size * .4
        if ty + cf.size * 1.2 > h:
            ty = qy - pad - cf.size * 1.5
        _centered(d, qx + qs / 2, ty, t, cf, colour)
    else:
        d.text((qx - d.textlength(t, font=cf) - 12, h - round(h * .035) - cf.size * 1.3), t, font=cf, fill=colour)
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


def _default_certificate(*, name, team, project, event_name, org_name, date_text, award, code, verify_url, complimentary=False) -> Image.Image:
    """Arbiter's certificate, laid out the way formal certificates are: issuer, title, "this is to certify that", the name
    (the largest thing on the page), what they did, the award, then signatures, date and a verifiable ID with a QR code.
    The words sit in a left column with generous margins; the Arbiter emblem stands on the right."""
    W, H = 2000, 1414
    # 30 Nov v2: on the dark stage with Crimson light; light words, amber for the title, Crimson for the frame and ribbon
    INK, INK2, MUTED, WINE, BRASS, PAPER, TAILS = FG, FG2, FG3, B2, ACC, "#FFFFFF", B3
    im = stage_background(W, H, beams_from=.62)
    big = draw_mark(560, FG)                                     # mark B standing in the light on the right
    glow = big.copy().filter(__import__("PIL.ImageFilter", fromlist=["GaussianBlur"]).GaussianBlur(26))
    im.paste(Image.new("RGB", glow.size, B2), (round(W * .76 - 280), round(H / 2 - 300)), glow)
    im.paste(big, (round(W * .76 - 280), round(H / 2 - 300)), big)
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
        _centered(d, cx, y, "Congratulations", font("Serif", 112), WINE)
        y += 138
        _tracked(d, cx, y, "CERTIFICATE OF PARTICIPATION", font("TechGatesDisplay", 34), INK, 8)
    else:
        _centered(d, cx, y, "Certificate", font("Serif", 124), WINE)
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
        d.rectangle(box, fill=B1)                              # the ribbon: Crimson, white words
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
    seal = draw_mark(120, B2)                                    # the seal: mark B in a lit ring
    ring = Image.new("RGBA", (176, 176), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse((4, 4, 171, 171), outline=B2, width=4)
    ring.paste(seal, (28, 26), seal)
    im.paste(ring, (round(cx - 88), sy - 66), ring)

    # the footer: verification on the left, the makers on the right
    q = qr_image(verify_url, 96, dark=STAGE, light=FG)
    fy = H - 172
    im.paste(q, (L - 20, fy))
    small, smallb = font("TextMedium", 22), font("TextBold", 24)
    d.text((L + 104, fy + 14), "Certificate ID", font=small, fill=MUTED)
    d.text((L + 104, fy + 42), code, font=smallb, fill=INK)
    d.text((L + 104, fy + 74), "Scan or visit " + verify_url.split("://")[-1], font=small, fill=MUTED)
    aw = wordmark(30, INK)
    tg = _tint(mark("techgates-word.png", 22), INK, 1.6)
    bx = W - 150 - (aw.width + 56 + tg.width)
    by = H - 150
    im.paste(aw, (bx, by), aw)
    d.text((bx + aw.width + 18, by + 4), "BY", font=font("TechGatesDisplay", 20), fill=MUTED)
    im.paste(tg, (bx + aw.width + 56, by + 4), tg)
    return im
