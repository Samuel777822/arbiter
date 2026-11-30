"""Arbiter Display: Arbiter's own display lettering, drawn in code (30 Nov 2026).

Every letter is a skeleton of strokes (stems, bars, diagonals, elliptical arcs). The same skeleton is rendered in three
styles, the drafts the boss chooses from on /design:
  beam     monoline geometric capitals; the A's crossbar overhangs its legs like the balance beam in mark B
  verdict  high-contrast capitals (thick downstrokes, hairline bars), a partner for the Newsreader italic moments
  ledger   monoline with squarish (superellipse) rounds, a partner for the Geist Mono labels
Lowercase letters are small capitals, so "Arbiter" sets as A + small caps. Digits are lining, for rank numerals.

Overlapping strokes are fine: every outer contour runs clockwise (TrueType), so overlaps add up under the non-zero
winding rule; the holes of O, 0, 8... run the other way.

    .venv\\Scripts\\python tools\\make_arbiter_font.py            writes the three drafts + the chosen one + wordmark SVGs
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "arbiter" / "static" / "fonts"
ART = ROOT / "arbiter" / "static" / "art"
CHOSEN = "beam"                      # the draft shipped as ArbiterDisplay.woff2: Beam, chosen by the boss on 30 Nov 2026

CAP, SC = 700, 540                   # cap height; small-cap height
O = 10                               # overshoot of rounds past the baseline and cap height

STYLES: dict[str, dict[str, Any]] = {
    #           stem  hair  diag+ diag-  width  apex  beam-overhang  superellipse  name
    "beam":    dict(v=96, h=96, dp=96, dm=96, wf=1.0, apex=78, beam=40, n=2.0, name="Beam"),
    "verdict": dict(v=124, h=36, dp=118, dm=40, wf=0.9, apex=34, beam=0, n=2.0, name="Verdict"),
    "ledger":  dict(v=86, h=86, dp=86, dm=86, wf=1.05, apex=70, beam=0, n=4.6, name="Ledger"),
}


# ---------------------------------------------------------------------------------------------------------------- geometry
def area(pts):
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1])) / 2


def cw(pts):
    """TrueType outer contours run clockwise (negative area with y up)."""
    return pts[::-1] if area(pts) > 0 else pts


def ccw(pts):
    return pts[::-1] if area(pts) < 0 else pts


class Glyph:
    def __init__(self, st: dict, width: float, height: float = CAP):
        self.st, self.W, self.H, self.contours = st, width, height, []
        self.v, self.h, self.dp, self.dm = st["v"], st["h"], st["dp"], st["dm"]
        self.mono = st["v"] == st["h"]

    # -- straight strokes
    def rect(self, x0, y0, x1, y1):
        self.contours.append(cw([(x0, y0), (x0, y1), (x1, y1), (x1, y0)]))

    def stem(self, x0, y0=0, y1=None, w=None):
        w = self.v if w is None else w
        self.rect(x0, y0, x0 + w, self.H if y1 is None else y1)

    def bar(self, y0, x0, x1, w=None):
        w = self.h if w is None else w
        self.rect(x0, y0, x1, y0 + w)

    def seg(self, p, q, w):
        """A straight stroke from p to q with square-cut ends."""
        (x0, y0), (x1, y1) = p, q
        L = math.hypot(x1 - x0, y1 - y0) or 1
        nx, ny = -(y1 - y0) / L * w / 2, (x1 - x0) / L * w / 2
        self.contours.append(cw([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]))

    def diag(self, xb, xt, w, side_b="c", side_t="c", y0=0, y1=None):
        """A diagonal cut flat at y0 and y1. xb/xt are the x of its left edge ('L'), right edge ('R') or centre ('c')."""
        y1 = self.H if y1 is None else y1
        hw = w / 2
        for _ in range(4):                                     # the horizontal half-width depends on the slope
            cb = xb + hw if side_b == "L" else xb - hw if side_b == "R" else xb
            ct = xt + hw if side_t == "L" else xt - hw if side_t == "R" else xt
            dy, dx = y1 - y0, abs(ct - cb)
            hw = w / 2 * math.hypot(dx, dy) / dy
        self.contours.append(cw([(cb - hw, y0), (ct - hw, y1), (ct + hw, y1), (cb + hw, y0)]))
        return cb, ct, hw

    # -- curves
    def _pt(self, cx, cy, rx, ry, a, n):
        c, s = math.cos(a), math.sin(a)
        e = 2 / n
        return cx + rx * math.copysign(abs(c) ** e, c), cy + ry * math.copysign(abs(s) ** e, s)

    def width_at(self, a, wfun=None):
        if wfun:
            return wfun(a)
        if self.mono:
            return self.v
        return self.h + (self.v - self.h) * abs(math.cos(a)) ** 1.6      # thick where the stroke runs up and down

    def arc(self, cx, cy, rx, ry, a0, a1, wfun=None, n=None, step=4):
        """An open curved stroke along an ellipse (or superellipse) from angle a0 to a1 (degrees, counter-clockwise)."""
        n = self.st["n"] if n is None else n
        k = max(2, int(abs(a1 - a0) / step))
        angs = [math.radians(a0 + (a1 - a0) * i / k) for i in range(k + 1)]
        out, inn = [], []
        for i, a in enumerate(angs):
            p = self._pt(cx, cy, rx, ry, a, n)
            d = 1e-3
            q0, q1 = self._pt(cx, cy, rx, ry, a - d, n), self._pt(cx, cy, rx, ry, a + d, n)
            tx, ty = q1[0] - q0[0], q1[1] - q0[1]
            L = math.hypot(tx, ty) or 1
            nx, ny = ty / L, -tx / L                                    # outward normal for a counter-clockwise path
            w = self.width_at(a, wfun) / 2
            out.append((p[0] + nx * w, p[1] + ny * w))
            inn.append((p[0] - nx * w, p[1] - ny * w))
        self.contours.append(cw(out + inn[::-1]))

    def ring(self, cx, cy, rx, ry, wfun=None, n=None):
        n = self.st["n"] if n is None else n
        out, inn = [], []
        k = 90
        for i in range(k):
            a = 2 * math.pi * i / k
            p = self._pt(cx, cy, rx, ry, a, n)
            d = 1e-3
            q0, q1 = self._pt(cx, cy, rx, ry, a - d, n), self._pt(cx, cy, rx, ry, a + d, n)
            tx, ty = q1[0] - q0[0], q1[1] - q0[1]
            L = math.hypot(tx, ty) or 1
            nx, ny = ty / L, -tx / L
            w = self.width_at(a, wfun) / 2
            out.append((p[0] + nx * w, p[1] + ny * w))
            inn.append((p[0] - nx * w, p[1] - ny * w))
        self.contours.append(cw(out))
        self.contours.append(ccw(inn))

    def box_ring(self, x0, y0, x1, y1, wfun=None):
        """A ring whose outer edge fills the box (with overshoot)."""
        v, h = self.v, self.h
        self.ring((x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2 - v / 2, (y1 - y0) / 2 - h / 2 + O, wfun)

    def dot(self, x, y, size):
        if self.st["name"] == "Verdict":
            r = size / 2
            self.contours.append(cw([(x + r * math.cos(2 * math.pi * i / 32), y + r * math.sin(2 * math.pi * i / 32)) for i in range(32)]))
        else:
            self.rect(x - size / 2, y - size / 2, x + size / 2, y + size / 2)

    def mirror(self):
        """Turn the drawing half round (180 degrees): 6 becomes 9."""
        self.contours = [[(self.W - x, self.H - y) for x, y in c] for c in self.contours]


# ---------------------------------------------------------------------------------------------------------------- letters
def bowl(g, x_join, y_bot, y_top, right, wfun=None):
    """A bowl from the stem: two bars and a half-ellipse (B, D, P, R). y_bot/y_top are the outer edges of the bars."""
    h, v = g.h, g.v
    cy = (y_bot + y_top) / 2
    ry = (y_top - y_bot) / 2 - h / 2
    rx = right - v / 2 - x_join
    g.bar(y_top - h, g.v / 2, x_join + 1)
    g.bar(y_bot, g.v / 2, x_join + 1)
    g.arc(x_join, cy, rx, ry, -90, 90, wfun)


def L_A(g):
    W, st = g.W, g.st
    a = st["apex"]
    lc = g.diag(0, W / 2 - a / 2, g.dm, "L", "L")
    rc = g.diag(W, W / 2 + a / 2, g.dp, "R", "R")
    y = g.H * 0.27
    t = y / g.H
    xl = lc[0] + (lc[1] - lc[0]) * t
    xr = rc[0] + (rc[1] - rc[0]) * t
    ov = st["beam"]
    if ov:                                             # the balance beam: overhangs both legs
        g.bar(y, -ov * 0.5, W + ov * 0.5)
    else:
        g.bar(y, xl, xr)


def L_B(g):
    W, H, h = g.W, g.H, g.h
    g.stem(0)
    mid = H * 0.53
    bowl(g, W * 0.56, mid - h / 2, H, W * 0.93)
    bowl(g, W * 0.6, 0, mid + h / 2, W)


def L_C(g):
    W, H = g.W, g.H
    g.arc(W / 2, H / 2, W / 2 - g.v / 2, H / 2 - g.h / 2 + O, 42, 318)


def L_D(g):
    W, H = g.W, g.H
    g.stem(0)
    bowl(g, W * 0.42, 0, H, W)


def L_E(g):
    W, H, h = g.W, g.H, g.h
    g.stem(0)
    g.bar(H - h, 0, W)
    g.bar(H * 0.5 - h / 2, 0, W * 0.86)
    g.bar(0, 0, W)


def L_F(g):
    W, H, h = g.W, g.H, g.h
    g.stem(0)
    g.bar(H - h, 0, W)
    g.bar(H * 0.48 - h / 2, 0, W * 0.86)


def L_G(g):
    W, H, v, h = g.W, g.H, g.v, g.h
    g.arc(W / 2, H / 2, W / 2 - v / 2, H / 2 - h / 2 + O, 40, 352)
    g.bar(H * 0.44 - h / 2, W * 0.52, W)
    g.stem(W - v, H * 0.44 - h / 2, H * 0.44 + h / 2 - 1)
    g.stem(W - v, H * 0.18, H * 0.44 + h / 2)


def L_H(g):
    W, H, v, h = g.W, g.H, g.v, g.h
    g.stem(0)
    g.stem(W - v)
    g.bar(H * 0.5 - h / 2, 0, W)


def L_I(g):
    g.stem(0)


def L_J(g):
    W, H, v, h = g.W, g.H, g.v, g.h
    r = W / 2 - v / 2
    cy = h / 2 - O + r * 0.95
    g.stem(W - v, cy, H)
    g.arc(W / 2, cy, r, r * 0.95, 195, 360)


def L_K(g):
    W, H, v = g.W, g.H, g.v
    g.stem(0)
    j = H * 0.4
    g.diag(v * 0.6, W, g.dm, "c", "R", y0=j - g.dm * 0.4)
    g.diag(W, W * 0.28, g.dp, "R", "c", y0=0, y1=H * 0.56)


def L_L(g):
    g.stem(0)
    g.bar(0, 0, g.W)


def L_M(g):
    W, H, v = g.W, g.H, g.v
    g.stem(0, w=g.dm if not g.mono else v)
    g.stem(W - v)
    low = H * 0.16 if g.mono else 0                      # the vertex: raised on the monoline drafts, on the line for Verdict
    g.diag(W / 2, 0, g.dp, "c", "L", y0=low)
    g.diag(W / 2, W, g.dm, "c", "R", y0=low)


def L_N(g):
    W, H, v = g.W, g.H, g.v
    thin = g.dm if not g.mono else v
    g.stem(0, w=thin)
    g.stem(W - thin, w=thin)
    g.diag(W, 0, g.dp, "R", "L")


def L_O(g):
    g.box_ring(0, 0, g.W, g.H)


def L_P(g):
    W, H, h = g.W, g.H, g.h
    g.stem(0)
    bowl(g, W * 0.5, H * 0.4, H, W)


def L_Q(g):
    W, H = g.W, g.H
    g.box_ring(0, 0, W, H)
    g.seg((W * 0.56, H * 0.24), (W * 1.04, -H * 0.1), g.dp)


def L_R(g):
    W, H = g.W, g.H
    g.stem(0)
    bowl(g, W * 0.5, H * 0.42, H, W * 0.97)
    g.diag(W, W * 0.42, g.dp, "R", "c", y1=H * 0.44)


def L_S(g, spine=True):
    W, H, v, h = g.W, g.H, g.v, g.h
    ys = H * 0.52
    ru = (H - h / 2 + O - ys) / 2
    rl = (ys - h / 2 + O) / 2
    if g.mono:
        wu = wl = None
    else:                                              # the spine is the thick stroke of an S
        wu = lambda a: g.h + (g.v - g.h) * max(abs(math.cos(a)) ** 1.6, math.exp(-((math.degrees(a) % 360 - 235) / 40) ** 2))
        wl = lambda a: g.h + (g.v - g.h) * max(abs(math.cos(a)) ** 1.6, math.exp(-((math.degrees(a) % 360 - 55) / 40) ** 2))
    g.arc(W / 2, ys + ru, W / 2 - v / 2 - W * 0.04, ru, 18, 270, wu)
    g.arc(W / 2, ys - rl, W / 2 - v / 2, rl, -160, 90, wl)


def L_T(g):
    W, H, v, h = g.W, g.H, g.v, g.h
    g.bar(H - h, 0, W)
    g.stem(W / 2 - v / 2)


def L_U(g):
    W, H, v, h = g.W, g.H, g.v, g.h
    r = W / 2 - v / 2
    ry = min(r * 0.98, H * 0.45)
    cy = h / 2 - O + ry
    thin = g.dm if not g.mono else v
    g.stem(0, cy, H)
    g.stem(W - v, cy, H, w=v)
    g.arc(W / 2, cy, r, ry, 180, 360)


def L_V(g):
    W, H = g.W, g.H
    a = g.st["apex"]
    g.diag(W / 2 - a / 2, 0, g.dp, "L", "L")
    g.diag(W / 2 + a / 2, W, g.dm, "R", "R")


def L_W(g):
    W, H = g.W, g.H
    a = g.st["apex"] * 0.8
    q = W / 4
    g.diag(q - a / 2, 0, g.dp, "L", "L")
    g.diag(q + a / 2, W / 2 + a * 0.1, g.dm, "R", "c", y1=H * 0.86)
    g.diag(3 * q - a / 2, W / 2 - a * 0.1, g.dp, "L", "c", y1=H * 0.86)
    g.diag(3 * q + a / 2, W, g.dm, "R", "R")


def L_X(g):
    W = g.W
    g.diag(W, 0, g.dp, "R", "L")
    g.diag(0, W, g.dm, "L", "R")


def L_Y(g):
    W, H, v = g.W, g.H, g.v
    j = H * 0.44
    g.diag(W / 2, 0, g.dp, "c", "L", y0=j)
    g.diag(W / 2, W, g.dm, "c", "R", y0=j)
    g.stem(W / 2 - v / 2, 0, j + 2)


def L_Z(g):
    W, H, h = g.W, g.H, g.h
    g.bar(H - h, W * 0.04, W)
    g.bar(0, 0, W)
    g.diag(0, W, g.dp, "L", "R", y0=h * 0.5, y1=H - h * 0.5)


# ---------------------------------------------------------------------------------------------------------------- digits
def D0(g):
    g.box_ring(0, 0, g.W, g.H)


def D1(g):
    W, H, v = g.W, g.H, g.v
    x = W - v - W * 0.12
    g.stem(x)
    g.seg((x + v * 0.3, H - g.dm * 0.3), (W * 0.02, H * 0.74), g.dm)


def D2(g):
    W, H, v, h = g.W, g.H, g.v, g.h
    ry = H * 0.27
    cy = H - h / 2 + O - ry
    rx = W / 2 - v / 2
    g.arc(W / 2, cy, rx, ry, -38, 160)
    a = math.radians(-38)
    p = (W / 2 + rx * math.cos(a), cy + ry * math.sin(a))
    g.diag(v * 0.1, p[0] - g.dp * 0.2, g.dp, "L", "c", y0=h * 0.5, y1=p[1])
    g.bar(0, 0, W)


def D3(g):
    W, H, v, h = g.W, g.H, g.v, g.h
    ys = H * 0.54
    ru = (H - h / 2 + O - ys) / 2
    rl = (ys - h / 2 + O) / 2
    g.arc(W / 2, ys + ru, W / 2 - v / 2 - W * 0.05, ru, -90, 155)
    g.arc(W / 2, ys - rl, W / 2 - v / 2, rl, -155, 90)
    g.bar(ys - h / 2, W * 0.34, W / 2 + 1)


def D4(g):
    W, H, v, h = g.W, g.H, g.v, g.h
    x = W * 0.66
    g.stem(x)
    y = H * 0.28
    g.bar(y, 0, W)
    g.diag(0, x + v * 0.5, g.dm if not g.mono else v, "L", "c", y0=y + h * 0.5, y1=H)


def D5(g):
    W, H, v, h = g.W, g.H, g.v, g.h
    g.bar(H - h, W * 0.1, W * 0.96)
    rl = H * 0.31
    cy = h / 2 - O + rl
    g.stem(W * 0.1, cy + rl * 0.5, H)
    g.arc(W * 0.5, cy, W * 0.5 - v / 2, rl, -155, 125)


def D6(g):
    W, H, v, h = g.W, g.H, g.v, g.h
    rl = H * 0.31
    cy = h / 2 - O + rl
    g.ring(W / 2, cy, W / 2 - v / 2, rl)
    g.arc(W / 2 + W * 0.1, H / 2, W / 2 - v / 2 + W * 0.1, H / 2 - h / 2 + O, 70, 185)
    g.stem(0, cy, H * 0.5)


def D7(g):
    W, H, h = g.W, g.H, g.h
    g.bar(H - h, 0, W)
    g.diag(W * 0.3, W, g.dp, "c", "R", y1=H - h * 0.5)


def D8(g):
    W, H, v, h = g.W, g.H, g.v, g.h
    ys = H * 0.55
    ru = (H - h / 2 + O - ys) / 2
    rl = (ys - h / 2 + O) / 2
    g.ring(W / 2, ys + ru - h * 0.0, W / 2 - v / 2 - W * 0.06, ru)
    g.ring(W / 2, ys - rl, W / 2 - v / 2, rl)


def D9(g):
    D6(g)
    g.mirror()


# ---------------------------------------------------------------------------------------------------------------- marks
def P_period(g):
    g.dot(g.W / 2, g.v / 2, g.v)


def P_comma(g):
    g.dot(g.W / 2, g.v / 2, g.v)
    g.seg((g.W / 2 + g.v * 0.3, g.v * 0.4), (g.W / 2 - g.v * 0.2, -g.v * 1.2), g.v * 0.6)


def P_colon(g):
    g.dot(g.W / 2, g.v / 2, g.v)
    g.dot(g.W / 2, g.H * 0.55, g.v)


def P_hyphen(g):
    g.bar(g.H * 0.42 - g.h / 2, 0, g.W, w=max(g.h, g.v * 0.7))


def P_emdash(g):
    g.bar(g.H * 0.42 - g.h / 2, 0, g.W, w=max(g.h, g.v * 0.7))


def P_quote(g):
    g.diag(g.W / 2 + g.v * 0.1, g.W / 2, g.v * 0.8, "c", "c", y0=g.H * 0.66, y1=g.H)


def P_slash(g):
    g.diag(0, g.W, g.dm if not g.mono else g.v * 0.8, "L", "R", y0=-g.H * 0.06, y1=g.H * 1.06)


def P_excl(g):
    g.stem(g.W / 2 - g.v / 2, g.H * 0.3, g.H)
    g.dot(g.W / 2, g.v / 2, g.v)


def P_quest(g):
    W, H, v, h = g.W, g.H, g.v, g.h
    ry = H * 0.25
    cy = H - h / 2 + O - ry
    g.arc(W / 2, cy, W / 2 - v / 2, ry, -90, 165)
    g.stem(W / 2 - v / 2, H * 0.28, cy - ry + h / 2)
    g.dot(W / 2, v / 2, v)


def P_hash(g):
    W, H = g.W, g.H
    w = g.h if not g.mono else g.v * 0.8
    g.diag(W * 0.2, W * 0.42, g.v * 0.8, "c", "c", y0=H * 0.02, y1=H * 0.98)
    g.diag(W * 0.58, W * 0.8, g.v * 0.8, "c", "c", y0=H * 0.02, y1=H * 0.98)
    g.bar(H * 0.3 - w / 2, 0, W, w=w)
    g.bar(H * 0.66 - w / 2, 0, W, w=w)


def P_middot(g):
    g.dot(g.W / 2, g.H * 0.45, g.v)


def P_plus(g):
    W, H = g.W, g.H
    w = g.v * 0.8
    g.rect(W / 2 - w / 2, H * 0.14, W / 2 + w / 2, H * 0.74)
    g.rect(0, H * 0.44 - w / 2, W, H * 0.44 + w / 2)


def P_paren(g, right=False):
    W, H = g.W, g.H
    g.arc(W, H / 2, W - g.v / 2, H * 0.62, 112, 248, n=2.0)
    if right:
        g.mirror()


GLYPHS = {
    # name: (unicode chars, draw, width at cap height, left and right side bearing as a share of the stem)
    "A": ("A", L_A, 650, (0.15, 0.15)), "B": ("B", L_B, 560, (0.9, 0.5)), "C": ("C", L_C, 600, (0.5, 0.4)),
    "D": ("D", L_D, 620, (0.9, 0.5)), "E": ("E", L_E, 500, (0.9, 0.4)), "F": ("F", L_F, 480, (0.9, 0.3)),
    "G": ("G", L_G, 640, (0.5, 0.7)), "H": ("H", L_H, 600, (0.9, 0.9)), "I": ("I", L_I, 0, (0.9, 0.9)),
    "J": ("J", L_J, 460, (0.3, 0.9)), "K": ("K", L_K, 580, (0.9, 0.1)), "L": ("L", L_L, 470, (0.9, 0.2)),
    "M": ("M", L_M, 740, (0.9, 0.9)), "N": ("N", L_N, 620, (0.9, 0.9)), "O": ("O", L_O, 690, (0.5, 0.5)),
    "P": ("P", L_P, 540, (0.9, 0.4)), "Q": ("Q", L_Q, 690, (0.5, 0.4)), "R": ("R", L_R, 570, (0.9, 0.15)),
    "S": ("S", L_S, 520, (0.4, 0.4)), "T": ("T", L_T, 560, (0.12, 0.12)), "U": ("U", L_U, 610, (0.8, 0.8)),
    "V": ("V", L_V, 630, (0.1, 0.1)), "W": ("W", L_W, 900, (0.1, 0.1)), "X": ("X", L_X, 600, (0.1, 0.1)),
    "Y": ("Y", L_Y, 610, (0.08, 0.08)), "Z": ("Z", L_Z, 540, (0.3, 0.3)),
    "zero": ("0", D0, 560, (0.5, 0.5)), "one": ("1", D1, 400, (0.5, 0.6)), "two": ("2", D2, 520, (0.4, 0.4)),
    "three": ("3", D3, 520, (0.4, 0.5)), "four": ("4", D4, 560, (0.2, 0.3)), "five": ("5", D5, 520, (0.4, 0.4)),
    "six": ("6", D6, 540, (0.5, 0.4)), "seven": ("7", D7, 510, (0.3, 0.2)), "eight": ("8", D8, 540, (0.45, 0.45)),
    "nine": ("9", D9, 540, (0.4, 0.5)),
    "period": (".", P_period, 0, (0.6, 0.6)), "comma": (",", P_comma, 0, (0.6, 0.6)), "colon": (":", P_colon, 0, (0.6, 0.6)),
    "hyphen": ("-‐‑", P_hyphen, 300, (0.4, 0.4)), "emdash": ("—–", P_emdash, 760, (0.3, 0.3)),
    "quotesingle": ("'’‘", P_quote, 0, (0.6, 0.6)), "slash": ("/", P_slash, 380, (0.1, 0.1)),
    "exclam": ("!", P_excl, 0, (0.6, 0.6)), "question": ("?", P_quest, 440, (0.4, 0.4)), "numbersign": ("#", P_hash, 560, (0.3, 0.3)),
    "periodcentered": ("·", P_middot, 0, (0.6, 0.6)), "plus": ("+", P_plus, 520, (0.4, 0.4)),
    "parenleft": ("(", P_paren, 230, (0.6, 0.2)), "parenright": (")", lambda g: P_paren(g, True), 230, (0.2, 0.6)),
}
KERN = [("A", "T", -60), ("T", "A", -60), ("A", "V", -70), ("V", "A", -70), ("A", "W", -50), ("W", "A", -50), ("A", "Y", -70),
        ("Y", "A", -70), ("L", "T", -80), ("L", "V", -70), ("L", "Y", -80), ("P", "A", -50), ("F", "A", -40), ("T", "O", -20),
        ("A", "t", -50), ("A", "v", -50), ("A", "y", -50), ("R", "T", -20), ("T", "a", -40), ("one", "one", -30)]


def draw(name, style, small=False):
    st = STYLES[style]
    chars, fn, width, (sl, sr) = GLYPHS[name]
    height = SC if small else CAP
    k = (SC / CAP) * 1.06 if small else 1.0
    w = float(st["v"]) if width == 0 else width * float(st["wf"]) * k      # 0 = as wide as one stem (I, dots)
    g = Glyph(st, w, height)
    if small:                                          # small caps keep the strokes, only the letter shrinks
        g.st = dict(st, apex=st["apex"] * 0.9, beam=st["beam"] * 0.8)
    fn(g)
    ref = STYLES["beam"]["v"]
    lsb, rsb = sl * ref * 0.42 + 6, sr * ref * 0.42 + 6
    if name == "A" and g.st["beam"]:
        lsb = rsb = g.st["beam"] * 0.5 + 4
    return g, round(lsb), round(w + lsb + rsb)


def build(style: str):
    st = STYLES[style]
    names = [".notdef", "space"] + list(GLYPHS) + [c for c in "abcdefghijklmnopqrstuvwxyz"]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(names)
    cmap = {32: "space", 0xA0: "space"}
    glyphs, metrics = {}, {}
    pen = TTGlyphPen(None)
    glyphs[".notdef"] = pen.glyph()
    metrics[".notdef"] = (500, 0)
    pen = TTGlyphPen(None)
    glyphs["space"] = pen.glyph()
    metrics["space"] = (230, 0)
    outlines = {}

    def put(gname, g, lsb, adv):
        pen = TTGlyphPen(None)
        cs = []
        for c in g.contours:
            pts = [(round(x + lsb), round(y)) for x, y in c]
            pts = [p for i, p in enumerate(pts) if p != pts[i - 1]]
            if len(pts) < 3:
                continue
            pen.moveTo(pts[0])
            for p in pts[1:]:
                pen.lineTo(p)
            pen.closePath()
            cs.append(pts)
        glyphs[gname] = pen.glyph()
        xs = [p[0] for c in cs for p in c] or [0]
        metrics[gname] = (adv, min(xs))
        outlines[gname] = (cs, adv)

    for name, (chars, _fn, _w, _sb) in GLYPHS.items():
        g, lsb, adv = draw(name, style)
        put(name, g, lsb, adv)
        for ch in chars:
            cmap[ord(ch)] = name
    for ch in "abcdefghijklmnopqrstuvwxyz":
        g, lsb, adv = draw(ch.upper(), style, small=True)
        put(ch, g, lsb, adv)
        cmap[ord(ch)] = ch
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    for gname, gl in glyphs.items():                 # overlapping strokes: tell renderers so they union them cleanly
        if gl.numberOfContours > 0:
            gl.flags[0] |= 0x40
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=900, descent=-220)
    family = "Arbiter Display" if style == CHOSEN else f"Arbiter Display {st['name']}"
    fb.setupNameTable({"familyName": family, "styleName": "Regular", "uniqueFontIdentifier": f"ArbiterDisplay-{st['name']}-2026",
                       "fullName": family, "psName": f"ArbiterDisplay-{st['name']}", "version": "Version 1.000",
                       "copyright": "Copyright 2026 TechGates. Drawn for Arbiter.", "manufacturer": "TechGates"})
    fb.setupOS2(sTypoAscender=900, sTypoDescender=-220, sTypoLineGap=0, usWinAscent=1000, usWinDescent=260, sxHeight=SC,
                sCapHeight=CAP, achVendID="TGAT", fsType=0, fsSelection=0x40 | 0x80)
    fb.setupPost()
    fb.setupHead(unitsPerEm=1000)
    lines = [f"pos {a} {b} {v};" for a, b, v in KERN if a in glyphs and b in glyphs]
    small = [f"pos {a.lower()} {b.lower()} {round(v * 0.8)};" for a, b, v in KERN if len(a) == 1 and len(b) == 1 and a.isupper() and b.isupper()]
    addOpenTypeFeaturesFromString(fb.font, "feature kern {\n" + "\n".join(lines + small) + "\n} kern;\n")
    kern = {(a, b): v for a, b, v in KERN}
    kern.update({(a.lower(), b.lower()): round(v * 0.8) for a, b, v in KERN if len(a) == 1 and len(b) == 1})
    return fb.font, outlines, cmap, kern


def svg_word(text, outlines, cmap, kern, height=None):
    """The wordmark as one SVG path (no font needed), in currentColor."""
    x, parts, prev = 0, [], None
    for ch in text:
        name = cmap.get(ord(ch), "space")
        if prev and (prev, name) in kern:
            x += kern[(prev, name)]
        cs, adv = outlines.get(name, ([], 230))
        for c in cs:
            parts.append("M" + " L".join(f"{px + x} {900 - py}" for px, py in c) + "Z")
        x += adv
        prev = name
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 {900 - CAP - 20} {x} {CAP + 40}"><path fill="currentColor" d="{"".join(parts)}"/></svg>', x


def main():
    (FONTS / "drafts").mkdir(exist_ok=True)
    for style in STYLES:
        font, outlines, cmap, kern = build(style)
        font.flavor = "woff2"
        font.save(FONTS / "drafts" / f"ArbiterDisplay-{style}.woff2")
        if style == CHOSEN:
            font.save(FONTS / "ArbiterDisplay.woff2")
            for text, fn in (("Arbiter", "arbiter-word.svg"), ("ARBITER", "arbiter-word-caps.svg")):
                svg, _w = svg_word(text, outlines, cmap, kern)
                (ART / fn).write_text(svg, encoding="utf-8")
        print(style, (FONTS / "drafts" / f"ArbiterDisplay-{style}.woff2").stat().st_size, "bytes")


if __name__ == "__main__":
    sys.exit(main())
