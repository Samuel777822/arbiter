"""The ranking people see and change. Arbiter's order (ai_rank) is only a recommendation: any judge or organizer can move any
team to any place, and once someone has, the human order (human_rank) is the one every page and the results use. Each move is
kept with who made it and when."""
from __future__ import annotations

from . import engine, quote, events as ev
from .db import DB, new_id, now


def has_ranking(db: DB, event: dict) -> bool:
    return bool(db.one("SELECT 1 AS x FROM ranking WHERE event_id = ?", (event["id"],)))


def human_moved(db: DB, event: dict) -> bool:
    return bool(db.one("SELECT 1 AS x FROM ranking WHERE event_id = ? AND human_rank > 0", (event["id"],)))


def order(db: DB, event: dict) -> list[dict]:
    """Every active team, best first: the human order if anyone moved a team, else Arbiter's. Teams Arbiter has not ranked yet
    (reports still being written) follow, by their first-report score."""
    rows = {r["team_id"]: r for r in db.all("SELECT * FROM ranking WHERE event_id = ?", (event["id"],))}
    moved = any(r["human_rank"] for r in rows.values())
    teams = db.all("SELECT * FROM teams WHERE event_id = ? AND status = 'active'", (event["id"],))
    reports = engine.latest_reports(db, event["id"])              # one query for every team's report, not one per team
    out = []
    for t in teams:
        g = rows.get(t["id"])
        rep = reports.get(t["id"])
        out.append({"team": t, "g": g, "report": rep,
                    "key": ((g["human_rank"] if moved and g["human_rank"] else g["ai_rank"]) if g else 10**6,
                            -((rep or {}).get("score") or -1), (t["project_name"] or t["name"]).lower())})
    out.sort(key=lambda r: r["key"])
    for i, r in enumerate(out, start=1):
        r["rank"] = i
    return out


def tiers(db: DB, event: dict) -> dict:
    """The judging room's three parts: Arbiter's top K picks, the rest of the deep-reviewed top N, then every other team."""
    rows = order(db, event)
    setup = ev.load(db, event)
    k = quote.top_picks(setup)
    deep_n = sum(1 for r in rows if r["g"] and r["g"]["deep"])
    picks = rows[:k] if any(r["g"] for r in rows) else []
    rest = rows[len(picks):]
    deep = [r for r in rest if (r["report"] or {}).get("kind") == "deep" or (r["g"] and r["g"]["deep"])]
    others = [r for r in rest if r not in deep]
    return {"picks": picks, "deep": deep, "others": others, "k": k, "n": deep_n, "all": rows, "moved": human_moved(db, event)}


def move(db: DB, event: dict, team_id: str, to_rank: int, by_email: str, role: str) -> tuple[int, int]:
    """Put one team at place to_rank; everyone between shifts by one. Returns (from, to). Saves the whole order as the human order."""
    rows = order(db, event)
    ids = [r["team"]["id"] for r in rows]
    if team_id not in ids:
        raise ValueError("That team is not in this hackathon.")
    to_rank = max(1, min(len(ids), int(to_rank)))
    frm = ids.index(team_id) + 1
    ids.remove(team_id)
    ids.insert(to_rank - 1, team_id)
    have = {r["team_id"] for r in db.all("SELECT team_id FROM ranking WHERE event_id = ?", (event["id"],))}
    for pos, tid in enumerate(ids, start=1):
        if tid not in have:                                       # not ranked by Arbiter yet: it gets a row now
            db.insert("ranking", {"event_id": event["id"], "team_id": tid, "ai_rank": 0, "ai_score": 0, "base_score": 0, "reason": "",
                                  "deep": 0, "pick": 0, "human_rank": pos, "moved_by": "", "moved_at": "", "created_at": now()})
        else:
            db.run("UPDATE ranking SET human_rank = ? WHERE event_id = ? AND team_id = ?", (pos, event["id"], tid))
    db.run("UPDATE ranking SET moved_by = ?, moved_at = ? WHERE event_id = ? AND team_id = ?", (by_email, now(), event["id"], team_id))
    db.insert("rank_moves", {"id": new_id(), "event_id": event["id"], "team_id": team_id, "from_rank": frm, "to_rank": to_rank,
                             "by_email": by_email, "role": role, "created_at": now()})
    db.audit("rank_moved", by_email, org_id=event["org_id"], event_id=event["id"], team=team_id, frm=frm, to=to_rank, role=role)
    return frm, to_rank


def reset(db: DB, event: dict, by_email: str, role: str) -> None:
    """Back to Arbiter's order. The history of moves stays."""
    db.run("UPDATE ranking SET human_rank = 0, moved_by = '', moved_at = '' WHERE event_id = ?", (event["id"],))
    db.insert("rank_moves", {"id": new_id(), "event_id": event["id"], "team_id": "", "from_rank": 0, "to_rank": 0,
                             "by_email": by_email, "role": role, "created_at": now()})
    db.audit("rank_reset", by_email, org_id=event["org_id"], event_id=event["id"], role=role)


def order_by_judges(db: DB, event: dict, averages: dict[str, int], by_email: str, role: str) -> None:
    """The human order becomes the judges' average scores (teams no judge scored keep their place after them, in the current order)."""
    rows = order(db, event)
    scored = sorted([r for r in rows if r["team"]["id"] in averages], key=lambda r: (-averages[r["team"]["id"]], r["rank"]))
    rest = [r for r in rows if r["team"]["id"] not in averages]
    have = {r["team_id"] for r in db.all("SELECT team_id FROM ranking WHERE event_id = ?", (event["id"],))}
    for pos, r in enumerate(scored + rest, start=1):
        tid = r["team"]["id"]
        if tid not in have:
            db.insert("ranking", {"event_id": event["id"], "team_id": tid, "ai_rank": 0, "ai_score": 0, "base_score": 0, "reason": "",
                                  "deep": 0, "pick": 0, "human_rank": pos, "moved_by": "", "moved_at": "", "created_at": now()})
        else:
            db.run("UPDATE ranking SET human_rank = ? WHERE event_id = ? AND team_id = ?", (pos, event["id"], tid))
    db.insert("rank_moves", {"id": new_id(), "event_id": event["id"], "team_id": "", "from_rank": -1, "to_rank": -1,
                             "by_email": by_email, "role": role, "created_at": now()})
    db.audit("rank_by_judges", by_email, org_id=event["org_id"], event_id=event["id"], role=role)


def follow_judges(db: DB, event: dict, by_email: str, role: str) -> bool:
    """4 Dec (boss): the judges' scores are final. Once a judge has scored every team, the shared order becomes the judges'
    average scores (ties keep their current order). Nothing is written when the order already matches, so saving the same
    scores again adds nothing to the history. Returns True when the order changed."""
    from .views.org_event import judges_view
    averages = {tid: v["average"] for tid, v in judges_view(db, event).items()}
    if not averages:
        return False
    rows = order(db, event)
    want = [r["team"]["id"] for r in sorted([r for r in rows if r["team"]["id"] in averages],
                                            key=lambda r: (-averages[r["team"]["id"]], r["rank"]))]
    want += [r["team"]["id"] for r in rows if r["team"]["id"] not in averages]
    if want == [r["team"]["id"] for r in rows] and human_moved(db, event):
        return False
    order_by_judges(db, event, averages, by_email, role)
    return True


def scored_by(db: DB, event: dict, email: str) -> set[str]:
    return {r["team_id"] for r in db.all("SELECT DISTINCT team_id FROM judge_scores WHERE event_id = ? AND judge_email = ?",
                                          (event["id"], email))}


def judges_done(db: DB, event: dict) -> tuple[int, int]:
    """(judges who have scored every active team, all judges of the hackathon). Two queries, not one per judge."""
    teams = {r["id"] for r in db.all("SELECT id FROM teams WHERE event_id = ? AND status = 'active'", (event["id"],))}
    judges = [r["email"] for r in db.all("SELECT email FROM event_judges WHERE event_id = ?", (event["id"],))]
    got: dict[str, set] = {}
    for r in db.all("SELECT DISTINCT judge_email, team_id FROM judge_scores WHERE event_id = ?", (event["id"],)):
        got.setdefault(r["judge_email"], set()).add(r["team_id"])
    return sum(1 for j in judges if teams and teams <= got.get(j, set())), len(judges)


def moves(db: DB, event: dict, limit: int = 30) -> list[dict]:
    return db.all("SELECT m.*, t.name, t.project_name FROM rank_moves m LEFT JOIN teams t ON t.id = m.team_id "
                  "WHERE m.event_id = ? ORDER BY m.created_at DESC LIMIT ?", (event["id"], limit))


def summary_of(report: dict | None) -> str:
    data = (report or {}).get("data") or {}
    brief = data.get("judge_brief")
    if isinstance(brief, dict) and brief.get("what_it_is"):
        first = brief["what_it_is"]
        return first[0] if isinstance(first, list) and first else str(first)
    return str(data.get("plain_summary", ""))

