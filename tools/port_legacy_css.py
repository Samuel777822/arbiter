"""One-off migration (30 Nov 2026): the old arbiter.css (8 dated :root layers, 52 !important, a zoom hack) becomes
static/legacy.css, the styles of the pages not redesigned yet, inside one cascade layer (`legacy`).

What it does to every rule of the old file (read from git, commit 3ca6b57):
  - drops :root blocks, @font-face, zoom, !important, and the per-context palette overrides (--ink, --accent... set on cards)
  - drops selectors the new design system owns (shell, buttons, panels, forms, headings, the site header and footer) and the
    selectors that only the judging room used (Phase 3 rewrote those pages)
  - maps hard-coded wine, gold, cream and grey colours to the new tokens, so these pages follow the dark and light themes
  - rules that turned logos white for the wine canvas now apply in the dark theme only
Each later phase deletes its part of legacy.css; when it is empty, the file goes.

    .venv\\Scripts\\python tools\\port_legacy_css.py
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "arbiter" / "static" / "legacy.css"
TEMPLATES = ROOT / "arbiter" / "templates"
SOURCE_COMMIT = "3ca6b57"

# ------------------------------------------------------------------------------------------------ a small CSS parser
def parse(css: str) -> list:
    """Top-level items: ('rule', selector, body) or ('at', prelude, children|body, is_block_of_rules)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    items, i, n = [], 0, len(css)
    while i < n:
        while i < n and css[i].isspace():
            i += 1
        if i >= n:
            break
        j = i
        depth_paren, quote = 0, None
        while j < n:
            c = css[j]
            if quote:
                if c == quote:
                    quote = None
            elif c in "\"'":
                quote = c
            elif c == "(":
                depth_paren += 1
            elif c == ")":
                depth_paren -= 1
            elif c in "{;" and depth_paren == 0:
                break
            j += 1
        prelude = css[i:j].strip()
        if j >= n:
            break
        if css[j] == ";":                                # @import / @charset ...
            i = j + 1
            continue
        k, depth, quote = j + 1, 1, None
        while k < n and depth:
            c = css[k]
            if quote:
                if c == quote:
                    quote = None
            elif c in "\"'":
                quote = c
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
            k += 1
        body = css[j + 1:k - 1]
        if prelude.startswith("@media") or prelude.startswith("@supports"):
            items.append(("at", prelude, parse(body), True))
        elif prelude.startswith("@"):
            items.append(("at", prelude, body, False))
        else:
            items.append(("rule", prelude, body))
        i = k
    return items


def split_top(s: str, sep: str) -> list[str]:
    out, depth, quote, cur = [], 0, None, ""
    for c in s:
        if quote:
            cur += c
            if c == quote:
                quote = None
            continue
        if c in "\"'":
            quote = c
        elif c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        if c == sep and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += c
    if cur.strip():
        out.append(cur)
    return [x.strip() for x in out if x.strip()]


# ------------------------------------------------------------------------------------------------ what the new system owns
OWNED = [r"^(html|body)\b(?!\.screen)", r"^\*", r"^a(:hover)?$", r"^:focus-visible", r"^h[1-4]$", r"^main\b",
         r"^(input|select|textarea)\b", r"^\.(app|side|brand|nav|who|topbar|topbar-r|back|viewer|acct|acct-[\w-]+|menu-who|menu-out|caret)\b",
         r"^\.(site-[\w-]+|foot-[\w-]+|made-by|page-art|burger|menu-word|frame|corner|rain|view|arb-word|drop)\b",
         r"^\.panel$", r"^\.panel \.hint$", r"^\.btn([.:][\w-]+)*( \.arr)?$", r"^\.flash$", r"^\.pill(\.\w+)?$", r"^\.field( label| small)?$",
         r"^table\.plain( t[hd])?$", r"^\.(over|lede|muted|small|hint|empty|inline|table-wrap|narrow)$", r"^\.empty h3$",
         r"^\.hero( > \*| h1| h1::after)?$", r"^\.rule\b", r"^\.view\b"]
OWNED_RE = [re.compile(p) for p in OWNED]

PALETTE = {"--paper", "--paper-deep", "--card", "--ink", "--ink-2", "--muted", "--faint", "--line", "--hair", "--accent", "--accent-2",
           "--accent-soft", "--on-accent", "--deco", "--deco-soft", "--gold", "--gold-deep", "--green", "--green-ink", "--green-soft",
           "--slate", "--orange", "--orange-soft", "--red", "--red-soft", "--pass", "--partial", "--fail", "--shadow", "--radius",
           "--display", "--serif", "--label", "--sans", "--mono", "--hatch-accent", "--hatch-gold"}


def classes_in(paths) -> set[str]:
    found = set()
    for p in paths:
        for m in re.finditer(r'class="([^"]*)"', p.read_text(encoding="utf-8")):
            for tok in re.sub(r"\{\{.*?\}\}|\{%.*?%\}", " ", m.group(1)).split():
                found.add(tok)
    return found


def judge_only() -> set[str]:
    """Classes nothing uses any more: no template or script mentions the name (the judging room and other redesigned pages
    were rebuilt with new classes, so their old rules are dead). A name in any template text or script counts as used, so
    classes added by scripts are kept."""
    words = set()
    for p in list(TEMPLATES.rglob("*.html")) + list((ROOT / "arbiter" / "static" / "js").glob("*.js")):
        words |= set(re.findall(r"[A-Za-z][\w-]*", p.read_text(encoding="utf-8")))
    old = subprocess.run(["git", "show", f"{SOURCE_COMMIT}:arbiter/static/arbiter.css"], cwd=ROOT, capture_output=True, text=True,
                         encoding="utf-8", check=True).stdout
    return set(re.findall(r"\.([A-Za-z][\w-]*)", old)) - words


# ------------------------------------------------------------------------------------------------ colours
def norm(c: str) -> str:
    c = c.upper()
    if re.fullmatch(r"#[0-9A-F]{3}", c):
        c = "#" + "".join(x * 2 for x in c[1:])
    return c


WINE = {"#7A1E2C", "#5E1622", "#9C3242", "#922C3B", "#8E2A38", "#8A2433", "#6E1A27", "#9B1B30"}
DEEP_WINE = {"#3A0E15", "#4A111A", "#4E1119", "#24070C", "#2A0A10"}
INK = {"#16181D", "#1C1714", "#000000", "#33363B", "#111111", "#0A0A0A"}
GOLD = {"#C9A043", "#E8C66A", "#E3BF6A", "#D3AA52", "#F3D894", "#B8913A", "#F0D08A", "#E7AE79"}
WHITE = {"#FFFFFF", "#FFFDF9", "#FBF5EC", "#FBF3EA", "#FAF7F2", "#FDFBF7"}
BEIGE = {"#F1E8DB", "#E6E9EE", "#E9DECD", "#EFE5D5", "#F3EADD", "#F4EBD8", "#E6D9C4", "#F5EFE6", "#F7F1E8"}
ACC_SOFT = {"#F6E9EB", "#FCEBEC", "#FBF4F5", "#F3E3E2", "#FBEAEA", "#F9EEF0"}
ACC_LINE = {"#EBCFD3", "#F2C9CD", "#E8B9BF", "#E3C2C8", "#D9C2BB", "#D9C2B9", "#E7C9CD"}
OK_SOFT = {"#E5F7EA", "#E6F2EA", "#E0EBDC"}
OK_LINE = {"#BDE8C9"}
WARN_SOFT = {"#FFF6E6", "#FBF0E2", "#FBF3EA"}
GREEN = {"#2C7A4B", "#3E8E5E", "#1E5233", "#2F6B45"}
RED = {"#C2413F", "#B3261E"}
ORANGE = {"#B26A12", "#C9761E", "#9A5B12"}
GREY2 = {"#5F636A", "#767B85", "#74675D", "#3E3530", "#3B3F47", "#6B6F78"}
GREY3 = {"#B4B9C2", "#B5A797", "#9AA0A8"}
LINES = {"#E4E7EC", "#DADDE2", "#E2E5EA", "#EEF0F3"}

HEX_RE = re.compile(r"#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b")
RGBA_RE = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)")
UNMAPPED: dict[str, int] = {}


def mix(token: str, pct: float) -> str:
    return f"color-mix(in srgb, var({token}) {round(pct)}%, transparent)"


def bg_kind(decls: list[tuple[str, str]]) -> str | None:
    has_bg = False
    for p, v in decls:
        if p.startswith("background"):
            hexes = {norm(h) for h in HEX_RE.findall(v)}
            if hexes & (WINE | DEEP_WINE) or "var(--accent)" in v:
                return "wine"
            if "var(--ink)" in v:
                return "inkvar"                              # an emphasis block filled with the ink colour: becomes the accent
            if hexes & INK:
                return "ink"
            if hexes & GOLD or "var(--gold)" in v or "var(--deco)" in v:
                return "gold"
            has_bg = True
    return "light" if has_bg else None


# background kind of every selector that sets one (last rule wins), so a child rule like ".wd:nth-child(2) h3"
# knows it sits on ".wd:nth-child(2)"'s gold, and picks readable text for it
CONTEXT: dict[str, str] = {}
_STEP = re.compile(r"\s*[>+~]\s*|\s+")


def sel_key(sel: str) -> list[str]:
    return [t for t in _STEP.split(sel.strip()) if t]


def learn_context(items) -> None:
    for it in items:
        if it[0] == "at":
            if it[3]:
                learn_context(it[2])
            continue
        _, sel, body = it
        decls = []
        for d in split_top(body, ";"):
            if ":" in d:
                k, v = d.split(":", 1)
                decls.append((k.strip(), v.strip()))
        kind = bg_kind(decls)
        if kind:
            for one in split_top(sel, ","):
                CONTEXT[" ".join(sel_key(one))] = kind


def context_for(sels: list[str]) -> str:
    for one in sels:
        parts = sel_key(one)
        for cut in range(len(parts) - 1, 0, -1):
            kind = CONTEXT.get(" ".join(parts[:cut]))
            if kind:
                return kind
    return "light"


def map_hex(h: str, kind: str, bg: str) -> str:
    h = norm(h)
    if kind == "text":
        if h in WHITE:
            return {"wine": "#fff", "inkvar": "#fff", "gold": "#1c1013"}.get(bg, "var(--fg)")
        if h in INK or h in DEEP_WINE:
            return "#1c1013" if bg == "gold" else "var(--fg)"
        if h in WINE:
            return "#fff" if bg == "wine" else "var(--a)"
        if h in GOLD:
            return "var(--a)"
        if h in GREY2:
            return "var(--fg-2)"
        if h in GREY3:
            return "var(--fg-3)"
        if h in GREEN:
            return "var(--ok)"
        if h in RED:
            return "var(--bad)"
        if h in ORANGE:
            return "var(--warn)"
    elif kind == "border":
        if h in WINE:
            return "var(--a)"
        if h in GOLD:
            return "var(--b2)"
        if h in ACC_LINE:
            return mix("--a", 35)
        if h in OK_LINE:
            return mix("--ok", 35)
        if h in LINES | BEIGE | WHITE:
            return "var(--line-2)"
        if h in INK | DEEP_WINE:
            return "var(--fg)"
        if h in GREY2 | GREY3:
            return "var(--line-2)"
        if h in GREEN:
            return "var(--ok)"
        if h in RED:
            return "var(--bad)"
    else:                                                     # backgrounds, fills, gradients
        if h in WHITE:
            return "var(--panel)"
        if h in BEIGE | LINES:
            return "var(--panel-2)"
        if h in ACC_SOFT:
            return mix("--a", 10)
        if h in OK_SOFT:
            return mix("--ok", 12)
        if h in WARN_SOFT:
            return mix("--warn", 12)
        if h in WINE:
            return "var(--b3)"
        if h in DEEP_WINE:
            return "color-mix(in srgb, var(--b3) 70%, #000)"
        if h in INK:
            return "var(--panel-2)"
        if h in GOLD:
            return "var(--b2)"
        if h in GREEN:
            return "var(--ok)"
        if h in RED:
            return "var(--bad)"
        if h in ORANGE:
            return "var(--warn)"
        if h in ACC_LINE:
            return mix("--a", 25)
        if h in GREY2:
            return "var(--panel-2)"
        if h in GREY3:
            return "var(--fg-3)"
    guess = guess_hex(h, kind, bg)
    if guess:
        return guess
    UNMAPPED[h] = UNMAPPED.get(h, 0) + 1
    return h


def guess_hex(h: str, kind: str, bg: str) -> str:
    """A token for a colour not in the lists, by its lightness and hue (the old palette was parchment, blush, wine, gold)."""
    import colorsys
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    reddish = sat > .25 and (hue < .04 or hue > .9)
    warm = sat > .25 and .04 <= hue < .17                           # cream, peach, gold, brown
    if kind == "text":
        if light > .8:
            return "#fff" if bg in ("wine", "ink", "inkvar") else "var(--fg)"
        if light < .25:
            return "var(--fg)"
        return "var(--a)" if reddish or warm else "var(--fg-2)"
    if kind == "border":
        if reddish:
            return mix("--a", 35)
        if warm:
            return mix("--b2", 40)
        return "var(--fg)" if light < .25 else "var(--line-2)"
    # backgrounds
    if light > .9:
        return mix("--a", 8) if reddish else (mix("--warn", 10) if warm else "var(--panel)")
    if light > .78:
        return mix("--a", 14) if reddish else (mix("--warn", 14) if warm else "var(--panel-2)")
    if light < .25:
        return "color-mix(in srgb, var(--b3) 70%, #000)" if reddish or warm else "var(--panel-2)"
    if reddish:
        return mix("--a", 30)
    if warm:
        return "var(--b2)"
    return "var(--fg-3)"


def map_rgba(m: re.Match, kind: str, bg: str) -> str:
    r, g, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
    a = float(m.group(4)) if m.group(4) is not None else 1.0
    rgb = (r, g, b)
    if rgb in ((255, 255, 255), (251, 243, 234), (255, 253, 249)):
        if kind == "text":
            return mix("--fg", a * 100) if bg != "wine" else f"rgba(255,255,255,{a})"
        if kind == "border":
            return "var(--line-2)"
        if kind == "shadow":
            return m.group(0)
        return "var(--panel)" if a >= .4 else mix("--fg", max(3, a * 14))
    if rgb in ((232, 198, 106), (201, 160, 67), (227, 191, 106), (184, 145, 58), (240, 208, 138)):
        return mix("--b2", a * 100)
    if rgb in ((122, 30, 44), (94, 22, 34), (146, 44, 59)):
        return mix("--a", a * 100)
    return m.group(0)                                             # shadows (rgba(20,4,8,...)) and the rest stay


def map_value(prop: str, value: str, bg: str, text_clip: bool = False) -> str:
    if text_clip and prop.startswith("background"):
        # gradient TEXT (background-clip:text): its colours are text colours, so they must read on the page background
        value = RGBA_RE.sub(lambda m: map_rgba(m, "text", bg), value)
        value = HEX_RE.sub(lambda m: map_hex(m.group(0), "text", bg), value)
        return value.replace("var(--b3)", "var(--a)")
    if prop in ("color", "fill", "-webkit-text-fill-color", "caret-color", "text-decoration-color"):
        kind = "text"
    elif "shadow" in prop:
        kind = "shadow"
    elif "border" in prop or "outline" in prop or prop in ("stroke", "column-rule"):
        kind = "border"
    else:
        kind = "bg"
    if kind == "shadow":
        value = RGBA_RE.sub(lambda m: map_rgba(m, kind, bg), value)
        return HEX_RE.sub(lambda m: "var(--a)" if norm(m.group(0)) in WINE else m.group(0), value)
    value = RGBA_RE.sub(lambda m: map_rgba(m, kind, bg), value)
    value = HEX_RE.sub(lambda m: map_hex(m.group(0), kind, bg), value)
    if kind == "bg":
        value = value.replace("var(--ink)", "var(--a)")      # ink fills were dark emphasis (white text on them): the accent reads in both themes
    if kind == "bg" and "padding-box" in value:
        # a padding-box fill sits over a border-box gradient (the card edge): it must be opaque or the edge bleeds through
        value = value.replace("%, transparent)", "%, var(--panel))")
    return value


FONT_NAMES = re.compile(r'"Plus Jakarta Sans"|\'Plus Jakarta Sans\'|"Crimson Pro"|\'Crimson Pro\'|"Arbiter Display"|\bLiterata\b|"Literata"|\bInter\b')


def port_decls(body: str, sels: list[str] | None = None) -> tuple[str, bool]:
    decls = []
    for d in split_top(body, ";"):
        if ":" not in d:
            continue
        p, v = d.split(":", 1)
        p, v = p.strip(), v.strip()
        v = re.sub(r"\s*!important", "", v)
        if p == "zoom" or p in PALETTE:
            continue
        decls.append((p, v))
    text_clip = any(p in ("background-clip", "-webkit-background-clip") and "text" in v for p, v in decls)
    bg = "light" if text_clip else (bg_kind(decls) or context_for(sels or []))
    out, invert = [], False
    for p, v in decls:
        v = v.replace("var(--serif)", "var(--sans)").replace("var(--display)", "var(--sans)").replace("var(--label)", "var(--sans)")
        v = re.sub(r'"IBM Plex Mono"|\'IBM Plex Mono\'', "var(--mono)", v)
        v = FONT_NAMES.sub("var(--sans)", v)
        v = map_value(p, v, bg, text_clip)
        if p == "filter" and "invert(1)" in v:
            invert = True
        out.append(f"{p}:{v}")
    return "; ".join(out), invert


# ------------------------------------------------------------------------------------------------ the port
def port(items, drop_classes, stats, depth=0) -> list[str]:
    lines = []
    for it in items:
        if it[0] == "at":
            _, prelude, inner, block = it
            if prelude.startswith("@font-face"):
                continue
            if block:
                body = port(inner, drop_classes, stats, depth + 1)
                if body:
                    lines.append(f"{prelude}{{\n" + "\n".join("  " + x for x in body) + "\n}")
            else:
                lines.append(f"{prelude}{{{inner.strip()}}}")
            continue
        _, sel, body = it
        if sel.strip() == ":root":
            for d in split_top(body, ";"):
                p = d.split(":", 1)[0].strip()
                if p.startswith("--") and p not in PALETTE:
                    stats["root"].append(d.strip())
            continue
        keep = []
        for s in split_top(sel, ","):
            if any(r.search(s) for r in OWNED_RE):
                stats["owned"] += 1
                continue
            cls = set(re.findall(r"\.([\w-]+)", s))
            if cls and cls <= drop_classes:
                stats["judge"] += 1
                continue
            keep.append(s)
        if not keep:
            continue
        decls, invert = port_decls(body, keep)
        if not decls:
            continue
        if invert:                                             # white logos were for the wine canvas: dark theme only
            keep = [f'[data-theme="dark"] {s}' for s in keep]
        lines.append(",".join(keep) + "{" + decls + "}")
        stats["rules"] += 1
    return lines


# Hand fixes the colour mapping cannot infer (text set with an old variable on a block whose background is set elsewhere).
PATCHES = """/* hand fixes (tools/port_legacy_css.py PATCHES) */
.tones > .panel:nth-child(2) h3,.tones > .panel:nth-child(2) .muted,.tones > .panel:nth-child(2) p{color:#1c1013; -webkit-text-fill-color:#1c1013; background:none}
"""


# classes the design system's `kit` layer owns: a legacy rule made only of these (and judge-only classes) is dropped
KIT = set("""hero page-head hero-home over lede block-title ns-label sec sec-head grid2 grid3 rule panel ac gcard stat org-card ev-card todo-card
tier story mail cert-panel tones list picks row meta places place place-top place-line place-text steps done next table-wrap plain calc-table
cta-band cta-row num big-num code-inline code accent small tight block prose more-body all-clear pill ok wait off empty flash muted hint
btn quiet link big danger field menu inline""".split())


def main():
    old = subprocess.run(["git", "show", f"{SOURCE_COMMIT}:arbiter/static/arbiter.css"], cwd=ROOT, capture_output=True, text=True,
                         encoding="utf-8", check=True).stdout
    drop = judge_only() | KIT
    stats = {"owned": 0, "judge": 0, "rules": 0, "root": []}
    tree = parse(old)
    learn_context(tree)
    body = port(tree, drop, stats)
    root = ""
    if stats["root"]:
        seen = {}
        for d in stats["root"]:
            seen[d.split(":", 1)[0].strip()] = d
        root = ":root{" + "; ".join(seen.values()) + "}\n"
    head = ("/* Arbiter: the pages not redesigned yet (30 Nov 2026). Ported once from the old arbiter.css by tools/port_legacy_css.py:\n"
            "   colours now come from the design-system tokens (so these pages follow the dark and light themes), no !important, no zoom.\n"
            "   Loaded only on pages that are not redesigned; each later phase deletes its part. Lives in the `legacy` cascade layer. */\n")
    OUT.write_text(head + "@layer legacy {\n" + root + "\n".join(body) + "\n" + PATCHES + "}\n", encoding="utf-8")
    print(f"rules kept {stats['rules']}, selectors dropped: {stats['owned']} owned by the new system, {stats['judge']} judging room only")
    print("unmapped colours:", sorted(UNMAPPED.items(), key=lambda x: -x[1])[:30])
    new_css = (ROOT / "arbiter" / "static" / "arbiter.css").read_text(encoding="utf-8")
    shell = set(re.findall(r"\.([a-z][\w-]*)", new_css.split("@layer pages")[0]))
    legacy = set(re.findall(r"\.([a-z][\w-]*)", OUT.read_text(encoding="utf-8")))
    print("class names in both the new shell/components and legacy:", sorted(shell & legacy))
    print("size", OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    sys.exit(main())
