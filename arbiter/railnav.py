"""Turn a page's `{% block nav %}` links into the icon rail (and the phone tab bar).

Every role's menu is still written as plain links (`<a href class="on">Label <small>3</small></a>`), so pages
don't need to know about the new shell. This filter reads those links once per page and draws each as an icon
button with a tooltip: the icon is chosen from the link's address, `class="on"` becomes `aria-current="page"`,
and a `<small>` count becomes a badge. Numbered links ("3. Rounds") show their number instead of an icon.
"""
from __future__ import annotations

import html
import re

from markupsafe import Markup, escape

_LINK = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.S | re.I)
_ATTR = re.compile(r'([\w-]+)\s*=\s*"([^"]*)"')
_SMALL = re.compile(r"<small\b[^>]*>(.*?)</small>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_NUMBERED = re.compile(r"^(\d+)\.\s+(.*)$", re.S)

# First match wins, so the specific addresses come before the general ones.
_ICONS: list[tuple[re.Pattern[str], str]] = [(re.compile(p), i) for p, i in [
    (r"^/judge/[^/]+/?$", "rank"),
    (r"^/judge/[^/]+/teams", "search"),
    (r"/compare", "cmp"),
    (r"/flags", "flag"),
    (r"^/progress/", "pulse"),
    (r"^/founders/?$", "home"),
    (r"^/founders/events", "calendar"),
    (r"^/founders/health", "pulse"),
    (r"^/founders/outbox", "mail"),
    (r"/judges$", "scale"),
    (r"/people$", "users"),
    (r"/setup", "sliders"),
    (r"/results$", "trophy"),
    (r"/leaderboard", "rank"),
    (r"/certificates", "cert"),
    (r"^/[gp]/", "gallery"),
    (r"/team/project", "code"),
    (r"/team/members", "users"),
    (r"/team/share", "share"),
    (r"/team$", "home"),
    (r"/teams$", "team"),
    (r"/join$", "plus"),
    (r"^/e/[^/]+/?$", "calendar"),
    (r"^/org/[^/]+/?$", "calendar"),
    (r"^/(home|arbiter|choose)/?$", "home"),
]]


def icon_for(href: str) -> str:
    path = href.split("?", 1)[0].split("#", 1)[0]
    for pattern, name in _ICONS:
        if pattern.search(path):
            return name
    return "dot"


def _text(fragment: str) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", fragment)).split())


def links(nav_html: str) -> list[dict]:
    """The links in a nav block, as {href, label, on, badge, num, icon, external}."""
    out = []
    for attrs, inner in _LINK.findall(str(nav_html or "")):
        a = dict(_ATTR.findall(attrs))
        href = a.get("href", "")
        if not href:
            continue
        small = _SMALL.search(inner)
        badge = _text(small.group(1)) if small else ""
        label = _text(_SMALL.sub("", inner))
        external = label.endswith("↗") or a.get("target") == "_blank"
        label = label.rstrip("↗ ").strip()
        num = ""
        m = _NUMBERED.match(label)
        if m:
            num, label = m.group(1), m.group(2).strip()
        out.append({"href": href, "label": label, "on": "on" in a.get("class", "").split(),
                    "badge": badge, "num": num, "icon": icon_for(href), "external": external})
    return out


PHONE_SHORT = {"Overview": "Home", "Leaderboard": "Ranks", "The hackathon": "Event", "Certificates": "Certs"}


def render(nav_html: str, phone: bool = False) -> Markup:
    """Icon buttons for the rail (or, with phone=True, the bottom tab bar: same markup, its CSS shows the label)."""
    parts = []
    for ln in links(nav_html):
        glyph = (f'<span class="ri-num" aria-hidden="true">{escape(ln["num"])}</span>' if ln["num"]
                 else f'<svg aria-hidden="true"><use href="#i-{ln["icon"]}"/></svg>')
        current = ' aria-current="page"' if ln["on"] else ""
        badge = ""
        if ln["badge"]:
            done = ln["badge"] == "✓"
            badge = f'<span class="badge{" ok" if done else ""}">{escape(ln["badge"])}</span>'
        # Badges like "·" (step not done) say nothing on their own: drop them.
        if ln["badge"] in ("·", "•"):
            badge = ""
        ext = ' target="_blank" rel="noopener"' if ln["external"] else ""
        label = ln["label"] if not (phone and ln["num"]) else f'{ln["num"]}. {ln["label"]}'
        if phone and label in PHONE_SHORT:                  # 11 Dec (audit BUG-026): 7 tabs share a 390 px phone
            ext += f' aria-label="{escape(label)}"'
            label = PHONE_SHORT[label]
        parts.append(f'<a class="ri" href="{escape(ln["href"])}"{current}{ext}>{glyph}'
                     f'<span class="tip">{escape(label)}</span>{badge}</a>')
    return Markup("".join(parts))
