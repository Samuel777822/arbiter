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
    """Every active team, best first.
    4 Dec (boss): once judging has scores, THE JUDGES' SCORES ARE THE RANKING: as soon as one judge has scored every team (and
    always after the results), the order is computed from the scores every time it is shown: highest judge average first, equal
    scores -> the team Arbiter scored higher first, teams no judge scored last. Nothing stored (an old arrow move) can beat it.
    Before that: the human order if anyone moved a team, else Arbiter's; teams Arbiter has not ranked yet follow."""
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
    averages: dict[str, float] = {}
    if event.get("status") in ("judging", "results", "closed"):
        averages, finished, _ = score_state(db, event, {t["id"] for t in teams})
        if averages and (finished or event.get("status") != "judging"):
            out = judged_order(out, averages)
        else:
            averages = {}       # judges score independently: nobody sees others' scores until the ranking follows them
    for i, r in enumerate(out, start=1):
        r["rank"] = i
        avg = averages.get(r["team"]["id"])
        r["avg"] = None if avg is None else "%g" % round(avg, 1)   # the judges' score as shown (82, 81.5); None = no judge yet
    return out


def score_state(db: DB, event: dict, team_ids: set | None = None) -> tuple[dict[str, float], int, int]:
    """(judges' average per team out of 100, judges who scored every active team, all judges). Each judge's total is weighted
    by the organizer's criteria and rounded as the judge sees it; the average across judges is exact. Two queries."""
    if team_ids is None:
        team_ids = {r["id"] for r in db.all("SELECT id FROM teams WHERE event_id = ? AND status = 'active'", (event["id"],))}
    per: dict[tuple, list] = {}
    for r in db.all("SELECT s.judge_email, s.team_id, s.score, c.weight FROM judge_scores s JOIN criteria c ON c.id = s.criterion_id "
                    "WHERE s.event_id = ?", (event["id"],)):
        got = per.setdefault((r["judge_email"], r["team_id"]), [0.0, 0.0])
        got[0] += r["weight"] * r["score"]
        got[1] += r["weight"]
    totals: dict[str, list] = {}
    covered: dict[str, set] = {}
    for (email, tid), (num, w) in per.items():
        if w and tid in team_ids:
            totals.setdefault(tid, []).append(round(10 * num / w))
            covered.setdefault(email, set()).add(tid)
    judges = [r["email"] for r in db.all("SELECT email FROM event_judges WHERE event_id = ?", (event["id"],))]
    finished = sum(1 for j in judges if team_ids and team_ids <= covered.get(j, set()))
    return {tid: sum(v) / len(v) for tid, v in totals.items()}, finished, len(judges)


def publish_rows(db: DB, event: dict, email: str = "") -> tuple[list[dict], int, int]:
    """The final check before publishing (4 Dec, boss): the ranking exactly as it will be published, each team with the judges'
    average, this judge's own total and Arbiter's score. Returns (rows, judges who scored every team, all judges)."""
    from . import reports
    rows = order(db, event)
    averages, finished, n = score_state(db, event, {r["team"]["id"] for r in rows})
    mine = reports.judge_totals(db, event, email) if email else {}
    return ([{**r, "avg": averages.get(r["team"]["id"]), "mine": mine.get(r["team"]["id"]),
              "ai": (r["report"] or {}).get("score")} for r in rows], finished, n)


def by_scores(db: DB, event: dict) -> bool:
    """True when the ranking is the judges' scores (see order): arrows can't change it."""
    if event.get("status") not in ("judging", "results", "closed"):
        return False
    averages, finished, _ = score_state(db, event)
    return bool(averages) and (bool(finished) or event.get("status") != "judging")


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


def _ai_key(r: dict) -> tuple:
    """Arbiter's own view of a team, used only to break a tie between equal judge scores: higher Arbiter score first, then
    Arbiter's place, then the name (so the order is always the same)."""
    rep_score = (r.get("report") or {}).get("score")
    g = r.get("g") or {}
    ai_score = rep_score if rep_score is not None else (g.get("ai_score") or g.get("base_score") or -1)
    return (-ai_score, g.get("ai_rank") or 10**6, ((r["team"].get("project_name") or r["team"]["name"]) or "").lower())


def judged_order(rows: list[dict], averages: dict[str, float]) -> list[dict]:
    """4 Dec (boss): the final ranking is the judges' scores, highest first. Equal judge scores → the team Arbiter scored
    higher goes first. Teams no judge scored come after every scored team, by Arbiter's score."""
    scored = sorted([r for r in rows if r["team"]["id"] in averages], key=lambda r: (-averages[r["team"]["id"]], *_ai_key(r)))
    rest = sorted([r for r in rows if r["team"]["id"] not in averages], key=_ai_key)
    return scored + rest


def judge_averages(db: DB, event: dict) -> dict[str, float]:
    """{team_id: the judges' average score out of 100}, exact (not rounded), so 82.4 beats 82.0 instead of tying."""
    return score_state(db, event)[0]


def order_by_judges(db: DB, event: dict, averages: dict[str, float], by_email: str, role: str) -> None:
    """The human order becomes the judges' scores (see judged_order: ties go to Arbiter's higher score; unscored teams last)."""
    rows = order(db, event)
    have = {r["team_id"] for r in db.all("SELECT team_id FROM ranking WHERE event_id = ?", (event["id"],))}
    for pos, r in enumerate(judged_order(rows, averages), start=1):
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
    """4 Dec (boss): the judges' scores are final. The shared order becomes the judges' average scores, highest first; equal
    scores go to the team Arbiter scored higher. Runs when a judge has scored every team and again at publishing, so the
    published ranking is always the scores. Nothing is written when the order already matches. Returns True if it changed."""
    averages = judge_averages(db, event)
    if not averages:
        return False
    rows = order(db, event)
    want = [r["team"]["id"] for r in judged_order(rows, averages)]
    stored = sorted(rows, key=lambda r: (((r["g"] or {}).get("human_rank") or 10**6), r["rank"]))
    if want == [r["team"]["id"] for r in stored] and human_moved(db, event):
        return False                                          # the saved order already is the scores: nothing to write
    order_by_judges(db, event, averages, by_email, role)
    return True


def scored_by(db: DB, event: dict, email: str) -> set[str]:
    return {r["team_id"] for r in db.all("SELECT DISTINCT team_id FROM judge_scores WHERE event_id = ? AND judge_email = ?",
                                          (event["id"], email))}


def judges_done(db: DB, event: dict) -> tuple[int, int]:
    """(judges who have scored every active team, all judges of the hackathon)."""
    _, finished, n = score_state(db, event)
    return finished, n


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

