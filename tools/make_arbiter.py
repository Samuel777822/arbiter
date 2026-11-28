"""Arbiter lettering: the bespoke capitals of the ARBITER wordmark, drawn in code like Tech Gates' own lettering.

Built on a 100-unit cap height with the same stroke weights as the TECH GATES letters, so the two read as one family:
  A  a pointed arch, like a blade's tip, with a wave for its crossbar (the ocean Arbiter stands in)
  R  a straight stem and bowl with a leg that kicks out firmly
  B  two stacked bowls
  I  a sword: pommel, grip, crossguard and a blade that ends in a point (judgement)
  T  a lintel with a single drop on each side, its stem a column
  E  three arms, the middle one ending in a node
Writes arbiter/static/art/arbiter-word-{gold,white,wine}.svg.   Run:  python tools/make_arbiter.py
"""
from pathlib import Path

A = Path(__file__).resolve().parent.parent / "arbiter" / "static" / "art"
SW = 11          # stroke width of curved strokes (as Tech Gates)
GAP = 15         # letter spacing


def r(x, y, w, h):
    return f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}"/>'


def node(x, y, rad=7.5):
    return f'<circle cx="{x:g}" cy="{y:g}" r="{rad:g}"/>'


def stroke(d, w=SW, join="miter"):
    return f'<path d="{d}" fill="none" stroke-width="{w}" stroke-linecap="butt" stroke-linejoin="{join}"/>'


def poly(d):
    return f'<path d="{d}" stroke="none"/>'


GLYPHS = {
    # pointed arch with a wave crossbar
    "A": (80, [stroke("M6 100 L40 6 L74 100", 12.5), stroke("M17 66 C23 58 29 58 34.5 66 S46 74 51.5 66 S59 58 64 66", 8.5, "round")]),
    "R": (68, [r(0, 0, 12, 100), stroke("M6 5.5 H36 A21.5 22 0 0 1 36 49.5 H6"), stroke("M32 49.5 L64 100", 12.5)]),
    "B": (66, [r(0, 0, 12, 100), stroke("M6 5.5 H34 A20 21 0 0 1 34 47.5 H6"), stroke("M6 47.5 H38 A21.5 23.5 0 0 1 38 94.5 H6")]),
    # a sword: pommel, grip, crossguard, blade to a point
    "I": (34, [node(17, 4.5, 5.5), r(13, 9, 8, 11), r(0, 20, 34, 8), poly("M10.5 28 H23.5 V86 L17 100 L10.5 86 Z")]),
    "T": (66, [r(0, 0, 66, 12), r(0, 12, 7, 7), r(59, 12, 7, 7), r(27, 12, 12, 88)]),
    "E": (56, [r(0, 0, 12, 100), r(0, 0, 56, 11), r(0, 44.5, 38, 11), node(44, 50, 7.5), r(0, 89, 56, 11)]),
}

GOLD = """<defs><linearGradient id="ag" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="#f4dba6"/><stop offset=".55" stop-color="#d7a35e"/><stop offset="1" stop-color="#b47a3c"/></linearGradient></defs>"""


def word(text="ARBITER"):
    x, parts = 0, []
    for ch in text:
        w, els = GLYPHS[ch]
        parts.append(f'<g transform="translate({x:g} 0)">{"".join(els)}</g>')
        x += w + GAP
    return x - GAP, "".join(parts)


def svg(body, width, color):
    defs, attrs = (GOLD, 'fill="url(#ag)" stroke="url(#ag)"') if color == "gold" else ("", f'fill="{color}" stroke="{color}"')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-3 -3 {width + 6:g} 106" role="img" aria-label="Arbiter">'
            f'{defs}<g {attrs}>{body}</g></svg>')


def main():
    w, body = word()
    (A / "arbiter-word-gold.svg").write_text(svg(body, w, "gold"), encoding="utf-8")
    (A / "arbiter-word-white.svg").write_text(svg(body, w, "#F4EBD8"), encoding="utf-8")
    (A / "arbiter-word-wine.svg").write_text(svg(body, w, "#6E2B2E"), encoding="utf-8")         # on cream (28 Nov)
    print("ARBITER width", w)


if __name__ == "__main__":
    main()
