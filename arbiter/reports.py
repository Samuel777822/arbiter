"""Turning a team's report and facts into what judges and organizers see, plus the architecture picture (drawn from the
model's components and links, so it is always readable and never invented by an image model)."""
from __future__ import annotations

import json
from html import escape

from . import engine, teams as tm
from .db import DB

KIND_ORDER = ["device", "frontend", "backend", "ai", "database", "external_api", "other"]
KIND_LABEL = {"device": "Device", "frontend": "What users see", "backend": "Server", "ai": "AI", "database": "Data",
              "external_api": "Outside services", "other": "Other"}


def team_view(db: DB, event: dict, team: dict) -> dict:
    rep = engine.latest_report(db, team["id"])
    data = (rep or {}).get("data") or {}
    answers = []
    for phase in db.all("SELECT * FROM phases WHERE event_id = ? ORDER BY position", (event["id"],)):
        sub = db.one("SELECT * FROM submissions WHERE team_id = ? AND phase_id = ?", (team["id"], phase["id"]))
        values = tm.answers(db, sub["id"]) if sub else {}
        rows = []
        for f in db.all("SELECT * FROM form_fields WHERE phase_id = ? ORDER BY position", (phase["id"],)):
            v = values.get(f["id"], "")
            if v and v not in ("[]", "{}"):
                rows.append({"label": f["label"], "value": _pretty(f["type"], v)})
        files = db.all("SELECT * FROM attachments WHERE submission_id = ?", (sub["id"],)) if sub else []
        answers.append({"phase": phase, "sub": sub, "rows": rows, "files": files})
    short = db.one("SELECT * FROM shortlist WHERE event_id = ? AND team_id = ?", (event["id"], team["id"]))
    ps = db.one("SELECT * FROM problem_statements WHERE id = ?", (team["problem_statement_id"],)) if team["problem_statement_id"] else None
    tr = db.one("SELECT * FROM tracks WHERE id = ?", (team["track_id"],)) if team["track_id"] else None
    return {"team": team, "report": rep, "r": data, "members": tm.members(db, team["id"]), "answers": answers, "shortlist": short,
            "problem": ps, "track": tr,
            "repo": engine.get_facts(db, team["id"], "repo"), "commits": engine.get_facts(db, team["id"], "commits"),
            "build": engine.get_facts(db, team["id"], "build"), "browser": engine.get_facts(db, team["id"], "browser"),
            "watch": engine.get_facts(db, team["id"], "watch"), "arch_svg": arch_svg(data.get("architecture") or {})}


def _pretty(ftype: str, value: str) -> str:
    if ftype in ("chips", "multi_choice"):
        try:
            return ", ".join(json.loads(value))
        except ValueError:
            return value
    if ftype == "metrics":
        try:
            return " · ".join(f"{k}: {v:,}" if isinstance(v, (int, float)) else f"{k}: {v}" for k, v in json.loads(value).items())
        except (ValueError, AttributeError):
            return value
    return value


def arch_svg(arch: dict) -> str:
    """Boxes in columns by kind (what users see → server → AI / data → outside services), arrows for the links."""
    comps = [c for c in (arch.get("components") or []) if isinstance(c, dict)][:12]
    if not comps:
        return ""
    cols: dict[str, list] = {}
    for c in comps:
        kind = c.get("kind") if c.get("kind") in KIND_ORDER else "other"
        cols.setdefault(kind, []).append(c)
    order = [k for k in KIND_ORDER if k in cols]
    bw, bh, gx, gy = 150, 50, 56, 22
    pos = {}
    height = max(len(v) for v in cols.values()) * (bh + gy) + 30
    width = len(order) * (bw + gx) - gx + 20
    parts = []
    for ci, kind in enumerate(order):
        x = 10 + ci * (bw + gx)
        parts.append(f'<text x="{x + bw / 2}" y="14" text-anchor="middle" font-family="Inter" font-size="10.5" fill="#8E7F72" '
                     f'letter-spacing="1.5">{escape(KIND_LABEL[kind].upper())}</text>')
        for ri, c in enumerate(cols[kind]):
            y = 26 + ri * (bh + gy)
            pos[str(c.get("id"))] = (x, y)
            name, tech = escape(str(c.get("name", ""))[:22]), escape(str(c.get("tech", ""))[:24])
            parts.append(f'<rect x="{x}" y="{y}" width="{bw}" height="{bh}" rx="10" fill="rgba(255,255,255,.7)" stroke="#D6CABA"/>'
                         f'<text x="{x + bw / 2}" y="{y + 21}" text-anchor="middle" font-family="Inter" font-size="13" font-weight="600" fill="#2E2520">{name}</text>'
                         f'<text x="{x + bw / 2}" y="{y + 38}" text-anchor="middle" font-family="Inter" font-size="11" fill="#8E7F72">{tech}</text>')
    arrows = []
    for link in (arch.get("links") or [])[:20]:
        a, b = pos.get(str(link.get("from"))), pos.get(str(link.get("to")))
        if not a or not b or a == b:
            continue
        (x1, y1), (x2, y2) = a, b
        if x2 > x1:
            sx, sy, ex, ey = x1 + bw, y1 + bh / 2, x2 - 4, y2 + bh / 2
        elif x2 < x1:
            sx, sy, ex, ey = x1, y1 + bh / 2, x2 + bw + 4, y2 + bh / 2
        else:
            sx, sy, ex, ey = x1 + bw / 2, y1 + bh, x2 + bw / 2, y2 - 4
        mx = (sx + ex) / 2
        arrows.append(f'<path d="M{sx} {sy} C{mx} {sy}, {mx} {ey}, {ex} {ey}" fill="none" stroke="#A8998A" stroke-width="1.3" marker-end="url(#ah)"/>')
        if link.get("label"):
            arrows.append(f'<text x="{mx}" y="{(sy + ey) / 2 - 5}" text-anchor="middle" font-family="Inter" font-size="10.5" fill="#7A3B33">'
                          f'{escape(str(link["label"])[:26])}</text>')
    return (f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="How it is built" style="max-width:{width}px">'
            '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            '<path d="M0 0L10 5L0 10z" fill="#A8998A"/></marker></defs>' + "".join(arrows) + "".join(parts) + "</svg>")


def can_view_team(db: DB, user_id: str, team: dict) -> bool:
    event = db.one("SELECT * FROM events WHERE id = ?", (team["event_id"],))
    return bool(db.one("SELECT 1 AS x FROM event_judges WHERE event_id = ? AND user_id = ?", (event["id"], user_id))
                or db.one("SELECT 1 AS x FROM org_members m JOIN organizations o ON o.id = m.org_id WHERE m.org_id = ? AND m.user_id = ? "
                          "AND o.status = 'approved'", (event["org_id"], user_id))
                or db.one("SELECT 1 AS x FROM team_members WHERE team_id = ? AND user_id = ?", (team["id"], user_id)))


def overview(db: DB, event: dict) -> dict:
    teams = db.all("SELECT * FROM teams WHERE event_id = ? AND status = 'active'", (event["id"],))
    reviewed = db.value("SELECT COUNT(DISTINCT r.team_id) AS n FROM reports r JOIN teams t ON t.id = r.team_id WHERE t.event_id = ?",
                        (event["id"],), 0)
    picks = db.all("SELECT s.*, t.name, t.slug, t.project_name, t.tagline, t.track_id, r.score, r.body FROM shortlist s "
                   "JOIN teams t ON t.id = s.team_id LEFT JOIN reports r ON r.id = (SELECT id FROM reports WHERE team_id = t.id "
                   "ORDER BY CASE kind WHEN 'deep' THEN 0 ELSE 1 END, version DESC LIMIT 1) WHERE s.event_id = ? ORDER BY s.rank",
                   (event["id"],))
    for p in picks:
        body = json.loads(p.pop("body") or "{}")
        p["summary"] = body.get("plain_summary", "")
    flagged = 0
    for t in teams:
        rep = engine.latest_report(db, t["id"])
        if rep and any(f.get("severity") == "warn" for f in rep["data"].get("flags") or []):
            flagged += 1
    settings = json.loads(event.get("settings") or "{}")
    return {"teams": len(teams), "reviewed": reviewed, "picks": picks, "flagged": flagged, "ready": bool(settings.get("reports_ready"))}


def all_teams(db: DB, event: dict, q: str = "") -> list[dict]:
    rows = []
    for t in db.all("SELECT * FROM teams WHERE event_id = ? AND status = 'active' ORDER BY name", (event["id"],)):
        if q and q.lower() not in f"{t['name']} {t['project_name']} {t['tagline']}".lower():
            continue
        rep = engine.latest_report(db, t["id"])
        data = (rep or {}).get("data") or {}
        rows.append({**t, "score": (rep or {}).get("score"), "kind": (rep or {}).get("kind"), "summary": data.get("plain_summary", ""),
                     "flags": [f for f in data.get("flags") or [] if f.get("severity") == "warn"]})
    return sorted(rows, key=lambda r: -(r["score"] if r["score"] is not None else -1))
