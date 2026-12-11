"""Turning a team's report and facts into what judges and organizers see, plus the architecture picture (drawn from the
model's components and links, so it is always readable and never invented by an image model)."""
from __future__ import annotations

import json
from html import escape

from . import engine, events as ev, teams as tm
from .db import DB



def team_view(db: DB, event: dict, team: dict, order: list | None = None) -> dict:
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
            elif f["type"] != "file":                           # 1 Dec: a question left blank is shown as blank, never hidden
                rows.append({"label": f["label"], "value": "", "empty": True})
        files = db.all("SELECT * FROM attachments WHERE submission_id = ?", (sub["id"],)) if sub else []
        answers.append({"phase": phase, "sub": sub, "rows": rows, "files": files})
    short = db.one("SELECT * FROM shortlist WHERE event_id = ? AND team_id = ?", (event["id"], team["id"]))
    ps = db.one("SELECT * FROM problem_statements WHERE id = ?", (team["problem_statement_id"],)) if team["problem_statement_id"] else None
    tr = db.one("SELECT * FROM tracks WHERE id = ?", (team["track_id"],)) if team["track_id"] else None
    return {"team": team, "report": rep, "r": data, "members": tm.members(db, team["id"]), "answers": answers, "shortlist": short,
            "problem": ps, "track": tr,
            "repo": engine.get_facts(db, team["id"], "repo"), "commits": engine.get_facts(db, team["id"], "commits"),
            "build": engine.get_facts(db, team["id"], "build"), "browser": engine.get_facts(db, team["id"], "browser"),
            "watch": engine.get_facts(db, team["id"], "watch"), "arch_stack": arch_stack(data.get("architecture") or {}),
            "arch_links": arch_links(data.get("architecture") or {}),
            "breakdown": score_breakdown(ev.load(db, event), data), "brief": brief_of(data),
            "story": engine.get_facts(db, team["id"], "story"),
            "shots": sorted((engine.get_facts(db, team["id"], "browser").get("screens") or {}).keys()),
            "journey": journey(data, engine.get_facts(db, team["id"], "browser"), team["id"]),
            "glossary": [g for g in data.get("glossary") or [] if isinstance(g, dict) and g.get("term")][:8],
            "place": _place(db, event, team, order),
            "total": db.value("SELECT COUNT(*) AS n FROM teams WHERE event_id = ? AND status = 'active'", (event["id"],), 0)}


def _place(db: DB, event: dict, team: dict, order: list | None = None) -> dict | None:
    from . import ranking
    for r in (order if order is not None else ranking.order(db, event)):
        if r["team"]["id"] == team["id"]:
            return {"rank": r["rank"], "of": None, "g": r["g"], "avg": r.get("avg")}
    return None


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


def score_breakdown(setup: dict, data: dict) -> dict:
    """Every score Arbiter gave, in the organizer's criteria order: x/10, the weight, the points it adds to the total out of 100,
    and why. The total is exactly engine.score_of (unscored criteria are shown but left out of the total)."""
    by_name = {str(c.get("name", "")).strip().lower(): c for c in data.get("criteria") or [] if isinstance(c, dict)}
    rows, total_w = [], 0.0
    for c in setup["criteria"]:
        hit = by_name.get(c["name"].strip().lower())
        score = None
        if hit is not None and c["weight"] > 0:
            try:
                score = max(0.0, min(10.0, float(hit.get("score", 0))))
            except (TypeError, ValueError):
                score = None
        if score is not None:
            total_w += c["weight"]
        rows.append({"name": c["name"], "description": c["description"], "weight": c["weight"], "score": score,
                     "reason": str((hit or {}).get("reason", "")) if hit else "Not scored by Arbiter."})
    for r in rows:
        r["points"] = round(100 * r["weight"] * r["score"] / 10 / total_w, 1) if r["score"] is not None and total_w else 0
        r["out_of"] = round(100 * r["weight"] / total_w, 1) if r["score"] is not None and total_w else 0
        r["score_txt"] = ("%g" % round(r["score"], 1)) if r["score"] is not None else "—"
    return {"rows": rows, "total": engine.score_of(setup, data), "weights": sum(c["weight"] for c in setup["criteria"])}


def _bullets(value) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def brief_of(data: dict) -> dict:
    """The four-part brief judges read first: What it is / What works / What doesn't / Ask them. From the deep review's brief,
    else the first report's, else built from its summary, strengths and weaknesses (reports written before briefs existed)."""
    src = data.get("judge_brief") if isinstance(data.get("judge_brief"), dict) else (data.get("brief") if isinstance(data.get("brief"), dict) else {})
    out = {"what_it_is": _bullets(src.get("what_it_is")) or _bullets(data.get("plain_summary")),
           "what_works": _bullets(src.get("what_works")) or _bullets(data.get("strengths")),
           "what_doesnt": _bullets(src.get("what_doesnt")) or _bullets(data.get("weaknesses")),
           "ask_them": (_bullets(src.get("ask_them")) or _bullets(data.get("questions")))[:3]}
    out["old_text"] = data["judge_brief"] if isinstance(data.get("judge_brief"), str) else ""    # an older deep review's paragraphs
    return out


def journey(data: dict, browser: dict, team_id: str) -> list[dict]:
    """How someone uses it, as numbered steps; the live site's screenshots sit beside the first steps where we have them."""
    steps = [{"text": s} for s in _bullets(data.get("how_it_works"))[:8]]
    shots = [(v, f"/screens/{team_id}/{v}") for v in ("desktop", "mobile") if (browser.get("screens") or {}).get(v)]
    for step, (view, url) in zip(steps, shots):
        step.update(shot=url, view=view)
    return steps


LAYERS = [("user", "People using it"), ("frontend", "What users see"), ("backend", "Server"), ("data", "Data, AI and outside services")]
LAYER_OF = {"device": "user", "frontend": "frontend", "backend": "backend", "database": "data", "ai": "data", "external_api": "data",
            "other": "data"}
KIND_WORD = {"device": "device", "frontend": "app", "backend": "server", "ai": "AI", "database": "database", "external_api": "outside service",
             "other": ""}


def arch_stack(arch: dict) -> list[dict]:
    """'Built with' (1 Dec, boss: scrap the drawn diagram): the team's parts grouped by layer, in order (what users see, the
    server, data / AI / outside services), each as {name, tech}. Drawn as a strip of chips, so it follows both themes."""
    comps = [c for c in (arch.get("components") or []) if isinstance(c, dict) and c.get("name")][:12]
    by_layer: dict[str, list] = {}
    for c in comps:
        by_layer.setdefault(LAYER_OF.get(c.get("kind"), "data"), []).append(
            {"name": str(c.get("name", ""))[:60], "tech": str(c.get("tech", "") or KIND_WORD.get(c.get("kind"), ""))[:60]})
    return [{"key": key, "label": label, "parts": by_layer[key]} for key, label in LAYERS if key != "user" and by_layer.get(key)]


def arch_links(arch: dict) -> list[str]:
    """What each arrow means, in words under the diagram (labels on the drawing itself overlapped)."""
    names = {str(c.get("id")): str(c.get("name", "")) for c in arch.get("components") or [] if isinstance(c, dict)}
    out = []
    for lk in (arch.get("links") or [])[:20]:
        if isinstance(lk, dict) and names.get(str(lk.get("from"))) and names.get(str(lk.get("to"))):
            out.append(f"{names[str(lk['from'])]} → {names[str(lk['to'])]}" + (f": {lk['label']}" if lk.get("label") else ""))
    return out


def can_view_team(db: DB, user_id: str, team: dict) -> bool:
    event = db.one("SELECT * FROM events WHERE id = ?", (team["event_id"],))
    user = db.one("SELECT email FROM users WHERE id = ?", (user_id,))
    from .people import is_founder
    if user and is_founder(user["email"]):
        return True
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
    reps = engine.latest_reports(db, event["id"])               # 11 Dec (audit BUG-010): one query, not one per team
    for t in teams:
        rep = reps.get(t["id"])
        if rep and any(f.get("severity") == "warn" for f in rep["data"].get("flags") or []):
            flagged += 1
    settings = json.loads(event.get("settings") or "{}")
    return {"teams": len(teams), "reviewed": reviewed, "picks": picks, "flagged": flagged, "ready": bool(settings.get("reports_ready"))}


FLAG_WORDS = {"prior_code": "Code from before the event", "claim_mismatch": "A claim doesn't match the code",
              "secrets": "A secret key in the code", "not_working": "Something doesn't work", "missing_repo": "No code found",
              "plagiarism_risk": "May be copied", "prompt_injection": "Text aimed at the AI", "other": "Worth a look"}


def flag_labels(flags: list[dict], skip_timing: bool = False) -> list[str]:
    """The kinds of warning on a team, in a few words each, once each (27 Nov: '3 things to check' on every team told a judge
    nothing). With skip_timing, the 'built before the event' warning is left out because it is already shown on its own."""
    out = []
    for f in flags:
        kind = f.get("kind") or "other"
        if skip_timing and kind == "prior_code":
            continue
        word = FLAG_WORDS.get(kind, FLAG_WORDS["other"])
        if word not in out:
            out.append(word)
    return out


def same_name(team: dict) -> bool:
    """'GateHub · GateHub' or 'bible well · Bible Well': the team and project share a name, so show it once."""
    a, b = (team.get("project_name") or "").replace(" ", "").lower(), (team.get("name") or "").replace(" ", "").lower()
    return not a or a == b


def judge_totals(db: DB, event: dict, email: str) -> dict:
    """{team_id: this judge's own total out of 100} for every team they scored, weighted by the organizer's criteria."""
    weights = {c["id"]: c["weight"] for c in db.all("SELECT id, weight FROM criteria WHERE event_id = ?", (event["id"],))}
    sums: dict = {}
    for r in db.all("SELECT team_id, criterion_id, score FROM judge_scores WHERE event_id = ? AND judge_email = ?", (event["id"], email)):
        w = weights.get(r["criterion_id"], 0)
        got, total = sums.get(r["team_id"], (0.0, 0.0))
        sums[r["team_id"]] = (got + r["score"] * w, total + w)
    return {tid: round(10 * got / total) for tid, (got, total) in sums.items() if total}


def all_teams(db: DB, event: dict, q: str = "") -> list[dict]:
    rows = []
    reps = engine.latest_reports(db, event["id"])               # 11 Dec (audit BUG-010): one query, not one per team
    for t in db.all("SELECT * FROM teams WHERE event_id = ? AND status = 'active' ORDER BY name", (event["id"],)):
        if q and q.lower() not in f"{t['name']} {t['project_name']} {t['tagline']}".lower():
            continue
        rep = reps.get(t["id"])
        data = (rep or {}).get("data") or {}
        flags = [f for f in data.get("flags") or [] if f.get("severity") == "warn"]
        rows.append({**t, "score": (rep or {}).get("score"), "kind": (rep or {}).get("kind"), "summary": data.get("plain_summary", ""),
                     "flags": flags, "flag_labels": flag_labels(flags), "same_name": same_name(t)})
    return sorted(rows, key=lambda r: -(r["score"] if r["score"] is not None else -1))


def room(db: DB, event: dict) -> dict:
    """Everything the judging room lists, light enough for 200 teams: each team's place, score, summary, the score breakdown,
    the four-part brief and its flags, split into the three tiers (Arbiter's top K, the deep-reviewed top N, everyone else)."""
    from . import ranking
    setup = ev.load(db, event)
    t = ranking.tiers(db, event)
    for r in t["all"]:
        data = (r["report"] or {}).get("data") or {}
        r["score"] = (r["report"] or {}).get("score")
        r["kind"] = (r["report"] or {}).get("kind")
        r["brief"] = brief_of(data)
        r["summary"] = ranking.summary_of(r["report"])
        r["breakdown"] = score_breakdown(setup, data) if r["report"] else None
        r["flags"] = [f for f in data.get("flags") or [] if isinstance(f, dict) and f.get("severity") == "warn"]
        r["same_name"] = same_name(r["team"])
        r["unchecked"] = data.get("unchecked", "")                    # 1 Dec: Arbiter could not check it; the judge must
        if r["unchecked"]:
            r["score"] = None                                         # never show a 0 that looks like a verdict
    lines = {}                                       # each team's one line from the writer, for the room's list
    for f in db.all("SELECT f.team_id, f.data FROM facts f JOIN teams tm ON tm.id = f.team_id WHERE tm.event_id = ? AND f.kind = 'story'",
                    (event["id"],)):
        try:
            story = json.loads(f["data"]) or {}
            lines[f["team_id"]] = (story.get("one_line") or "",
                                   any(x.get("label") == "Built during the event?" and x.get("tone") == "bad"
                                       for x in story.get("at_a_glance") or [] if isinstance(x, dict)))
        except ValueError:
            pass
    for r in t["all"]:
        r["one_line"], r["rule_break"] = lines.get(r["team"]["id"], ("", False))
        r["flag_labels"] = flag_labels(r["flags"], skip_timing=r["rule_break"])
    t["total"] = len(t["all"])
    return t
