"""The ranking people see and change. Arbiter's order (ai_rank) is only a recommendation: any judge or organizer can move any
team to any place, and once someone has, the human order (human_rank) is the one every page and the results use. Each move is
kept with who made it and when."""
from __future__ import annotations

from collections.abc import Mapping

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
    p = panel(db, event, {t["id"] for t in teams}) if event.get("status") in ("judging", "results", "closed") else None
    final = p["final"] if p and p["revealed"] else {}   # nobody sees any judge's scores until every judge has submitted
    if final:
        out = judged_order(out, final)
    for i, r in enumerate(out, start=1):
        r["rank"] = i
        r["avg"] = shown(final.get(r["team"]["id"]))       # the judges' final score as shown (82, 81.5); None = not scored
        r["raw"] = shown(p["raw"].get(r["team"]["id"])) if p and final else None
    return out


# ── 9 Dec (boss): many judges. Each judge scores every team, then SUBMITS (their scores lock). Nobody sees any judge's scores
#    until every judge has submitted (or the organizer continued without a judge who never came). Then the scores are
#    normalised, so a strict judge and a generous judge count the same, and a judge or an organizer publishes. ──

MIN_TEAMS_TO_NORMALISE = 3     # with fewer teams a judge's "spread" means nothing: their scores are kept as given


def shown(v: float | None) -> str | None:
    """A score as people read it: one decimal at most, kept inside 0-100 (the ranking itself uses the exact value)."""
    return None if v is None else "%g" % round(max(0.0, min(100.0, v)), 1)


def normalise(per_judge: Mapping[str, Mapping[str, float]]) -> dict[str, float]:
    """Z-score normalisation. per_judge = {judge: {team: that judge's total out of 100}} -> {team: final score}.

    A strict judge may give 40-60 and a generous one 70-95 for the same work. Each judge's score becomes how far the team
    sits above or below THAT judge's own average, measured in THAT judge's own spread (standard deviation): z = (x - mean) / sd.
    The z is mapped back onto a familiar 0-100 scale (the judges' typical average and typical spread), and a team's final
    score is the average over the judges who scored it. One judge: the final score is exactly their own score. A judge who
    gave every team the same score has no preference, so they move no team (everyone sits at the typical average)."""
    stats = {}
    for email, scores in per_judge.items():
        vals = list(scores.values())
        if vals:
            m = sum(vals) / len(vals)
            stats[email] = (m, (sum((x - m) ** 2 for x in vals) / len(vals)) ** 0.5, len(vals))
    if not stats:
        return {}
    mean_ref = sum(m for m, _, _ in stats.values()) / len(stats)
    spreads = [sd for _, sd, n in stats.values() if sd > 0 and n >= MIN_TEAMS_TO_NORMALISE]
    sd_ref = sum(spreads) / len(spreads) if spreads else 0.0
    fair: dict[str, list] = {}
    for email, scores in per_judge.items():
        if email not in stats:                                  # 11 Dec: a judge who scored no team moves no team
            continue
        m, sd, n = stats[email]
        for tid, x in scores.items():
            if n < MIN_TEAMS_TO_NORMALISE:
                b = x                                           # too few teams to know this judge's habits
            elif sd > 0:
                b = mean_ref + (x - m) / sd * sd_ref
            else:
                b = mean_ref                                    # gave every team the same score: no preference to keep
            fair.setdefault(tid, []).append(b)
    return {tid: sum(v) / len(v) for tid, v in fair.items()}


def panel(db: DB, event: dict, team_ids: set | None = None) -> dict:
    """Everything about the judges of one hackathon, in three queries:
    judges: [{email, name, scored, submitted, skipped, counted}] · active: judges not left out · submitted: of those, how many
    submitted · waiting: the active judges who haven't · revealed: every active judge has submitted (or the results are out)
    · can_publish · per: {team: {judge: total}} · raw: {team: plain average} · final: {team: normalised score}.
    Only counted judges' scores are used: submitted and not left out. (Results published before 9 Dec had no submit step:
    there every judge who wasn't left out counts.)"""
    if team_ids is None:
        team_ids = {r["id"] for r in db.all("SELECT id FROM teams WHERE event_id = ? AND status = 'active'", (event["id"],))}
    n_criteria = db.value("SELECT COUNT(*) AS n FROM criteria WHERE event_id = ?", (event["id"],), 0) or 0
    sums: dict[tuple, list] = {}
    for r in db.all("SELECT s.judge_email, s.team_id, s.score, c.weight FROM judge_scores s JOIN criteria c ON c.id = s.criterion_id "
                    "WHERE s.event_id = ?", (event["id"],)):
        got = sums.setdefault((r["judge_email"], r["team_id"]), [0.0, 0.0, 0])
        got[0] += r["weight"] * r["score"]
        got[1] += r["weight"]
        got[2] += 1                                             # criteria this judge scored for this team
    totals: dict[str, dict[str, int]] = {}                      # {judge: {team: total out of 100, rounded as the judge sees it}}
    partial: dict[str, set] = {}                                # 11 Dec (audit BUG-005): teams a judge scored only in part
    for (email, tid), (num, w, n) in sums.items():
        if tid not in team_ids:
            continue
        if n < n_criteria:
            partial.setdefault(email, set()).add(tid)
        if w:
            totals.setdefault(email, {})[tid] = round(10 * num / w)
    after = event.get("status") in ("results", "closed")
    rows = db.all("SELECT email, name, submitted_at, skipped_at FROM event_judges WHERE event_id = ? ORDER BY created_at, email",
                  (event["id"],))
    legacy = after and not any(r["submitted_at"] or r["skipped_at"] for r in rows)
    judges = []
    for r in rows:
        half = partial.get(r["email"], set())
        scored = len(set(totals.get(r["email"], {})) - half)          # a team counts as scored only with EVERY criterion scored
        judges.append({"email": r["email"], "name": r["name"] or r["email"].split("@")[0], "scored": scored, "partial": sorted(half),
                       "all_scored": bool(team_ids) and scored >= len(team_ids), "submitted": bool(r["submitted_at"]),
                       "submitted_at": r["submitted_at"], "skipped": bool(r["skipped_at"]),
                       "counted": not r["skipped_at"] and (bool(r["submitted_at"]) or legacy)})
    active = [j for j in judges if not j["skipped"]]
    done = [j for j in active if j["submitted"] or legacy]
    revealed = after or (event.get("status") == "judging" and bool(active) and len(done) == len(active))
    use = {j["email"]: totals.get(j["email"], {}) for j in judges if j["counted"]}
    per: dict[str, dict[str, int]] = {}
    for email, scores in use.items():
        for tid, v in scores.items():
            per.setdefault(tid, {})[email] = v
    return {"judges": judges, "active": len(active), "submitted": len(done), "waiting": [j for j in active if not (j["submitted"] or legacy)],
            "revealed": revealed, "can_publish": event.get("status") == "judging" and len(done) == len(active),
            "teams": len(team_ids), "per": per, "raw": {tid: sum(v.values()) / len(v) for tid, v in per.items()},
            "final": normalise(use) if revealed else {}}


def submit(db: DB, event: dict, email: str) -> dict:
    """A judge submits their scores: they lock. Every team must be scored first. Returns the panel after submitting."""
    p = panel(db, event)
    me = next((j for j in p["judges"] if j["email"] == email), None)
    if not me:
        raise ValueError("Only this hackathon's judges submit scores.")
    if me["skipped"]:
        raise ValueError("The organizers are continuing without your scores. Ask them to count you again first.")
    if not me["all_scored"]:
        if me["partial"]:                                       # 11 Dec (audit BUG-005): a blank criterion is never counted as done
            names = [t["project_name"] or t["name"] for t in db.all(
                f"SELECT name, project_name FROM teams WHERE id IN ({','.join('?' * len(me['partial'][:5]))}) ORDER BY name",
                tuple(me["partial"][:5]))]
            more = len(me["partial"]) - len(names)
            raise ValueError("Some teams still have a criterion without a score: " + ", ".join(names)
                             + (f" and {more} more" if more > 0 else "") + ". Score every criterion of every team, then submit.")
        raise ValueError(f"Score every team first: {p['teams'] - me['scored']} still to score.")
    if not me["submitted"]:
        db.run("UPDATE event_judges SET submitted_at = ? WHERE event_id = ? AND email = ?", (now(), event["id"], email))
        db.audit("scores_submitted", email, org_id=event["org_id"], event_id=event["id"])
    p = panel(db, event)
    if p["revealed"]:
        follow_judges(db, event, email, "judge")                # the last judge submitted: the ranking is the final scores now
    return p


def set_judge(db: DB, event: dict, email: str, do: str, by_email: str) -> str:
    """The organizer's controls for one judge, while judging: reopen (their scores unlock; hidden again from everyone until
    they submit again), skip (continue without them: their scores stop counting), count (count them again). Returns a message."""
    j = db.one("SELECT * FROM event_judges WHERE event_id = ? AND email = ?", (event["id"], email))
    if not j:
        raise ValueError("That judge is not on this hackathon.")
    name = j["name"] or email
    if do == "reopen":
        db.run("UPDATE event_judges SET submitted_at = '' WHERE event_id = ? AND email = ?", (event["id"], email))
        msg = f"{name}'s scores are open again. Everyone's scores stay hidden until {name} submits again."
    elif do == "skip":
        db.run("UPDATE event_judges SET skipped_at = ?, skipped_by = ? WHERE event_id = ? AND email = ?", (now(), by_email, event["id"], email))
        msg = f"Continuing without {name}: their scores don't count."
    elif do == "count":
        db.run("UPDATE event_judges SET skipped_at = '', skipped_by = '' WHERE event_id = ? AND email = ?", (event["id"], email))
        msg = f"{name} counts again. Their scores count once they submit."
    else:
        raise ValueError("Unknown action.")
    db.audit("judge_" + do, by_email, org_id=event["org_id"], event_id=event["id"], judge=email)
    if panel(db, event)["revealed"]:
        follow_judges(db, event, by_email, "organizer")
    return msg


def score_state(db: DB, event: dict, team_ids: set | None = None) -> tuple[dict[str, float], int, int]:
    """(the final scores, {} until every judge has submitted; judges who submitted; judges who count)."""
    p = panel(db, event, team_ids)
    return p["final"], p["submitted"], p["active"]


def publish_rows(db: DB, event: dict, email: str = "") -> tuple[list[dict], dict]:
    """The final check before publishing (4 Dec, boss): the ranking exactly as it will be published, each team with its final
    (normalised) score, the plain average, every judge's own total and Arbiter's score. Returns (rows, panel)."""
    rows = order(db, event)
    p = panel(db, event, {r["team"]["id"] for r in rows})
    return ([{**r, "final": p["final"].get(r["team"]["id"]), "per": p["per"].get(r["team"]["id"], {}),
              "mine": p["per"].get(r["team"]["id"], {}).get(email) if email else None, "ai": (r["report"] or {}).get("score")} for r in rows], p)


def by_scores(db: DB, event: dict) -> bool:
    """True when the ranking is the judges' final scores (see order): arrows can't change it."""
    if event.get("status") not in ("judging", "results", "closed"):
        return False
    p = panel(db, event)
    return bool(p["final"])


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
    """{team_id: the judges' final (normalised) score out of 100}, exact (not rounded), so 82.4 beats 82.0 instead of tying.
    Empty until every judge has submitted."""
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
    """4 Dec (boss): the judges' scores are final. The shared order becomes the judges' final (normalised) scores, highest
    first; equal scores go to the team Arbiter scored higher. Runs when the last judge submits and again at publishing, so the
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
    """The teams this judge has scored on EVERY criterion (11 Dec, audit BUG-005: a team with a blank criterion is not done)."""
    n = db.value("SELECT COUNT(*) AS n FROM criteria WHERE event_id = ?", (event["id"],), 0) or 0
    return {r["team_id"] for r in db.all("SELECT team_id, COUNT(*) AS n FROM judge_scores WHERE event_id = ? AND judge_email = ? "
                                          "GROUP BY team_id", (event["id"], email)) if r["n"] >= n}


def judges_done(db: DB, event: dict) -> tuple[int, int]:
    """(judges who have submitted their scores, judges who count: everyone the organizer hasn't left out)."""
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

