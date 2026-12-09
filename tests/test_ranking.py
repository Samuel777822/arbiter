"""Sonnet ranks every team, the organizer chooses N deep reviews (never shrunk), and judges and organizers can override the order."""
import json

from arbiter import ai, engine, quote, ranking, events as ev
from arbiter.db import DB, new_id, now, short_code
from tests.conftest import sign_in, without_judges
from tests.test_engine import FakeGitHub, FakeModels, live_event, one, all_
from tests.test_setup import approved_org, new_event


def event_with_reports(app, scores, deep_n=0, winners=3):
    """An event in judging with one team per score, each with a first report: the state just before ranking."""
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    d = DB()
    e = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    d.run("UPDATE events SET status = 'judging', max_deep_reviews = ?, starts_at = '2026-12-05T09:00', ends_at = '2026-12-06T09:00' "
          "WHERE id = ?", (deep_n, e["id"]))
    d.run("DELETE FROM prizes WHERE event_id = ?", (e["id"],))
    d.insert("prizes", {"id": new_id(), "event_id": e["id"], "name": "Winners", "kind": "winner", "places": winners, "track_id": "",
                        "reward": "", "position": 0})
    ids = []
    for i, s in enumerate(scores):
        tid = new_id()
        d.insert("teams", {"id": tid, "event_id": e["id"], "name": f"Team {i:03d}", "slug": f"team-{i:03d}", "project_name": f"P{i:03d}",
                           "repo_url": f"https://github.com/x/p{i}", "invite_code": short_code(), "created_by": "x", "created_at": now()})
        d.insert("reports", {"id": new_id(), "team_id": tid, "phase_id": "", "kind": "base", "version": 1, "score": s, "confidence": "medium",
                             "body": json.dumps({"plain_summary": f"P{i:03d} summary", "criteria": []}), "model": "m", "created_at": now()})
        ids.append(tid)
    d.commit()
    e = d.one("SELECT * FROM events WHERE id = ?", (e["id"],))
    d.close()
    return c, token, org, slug, e, ids


def rank_now(event):
    d = DB()
    try:
        engine.job_rank(d, {"event_id": event["id"], "team_id": "", "payload": "{}"})
        d.commit()
    finally:
        d.close()


def test_every_team_gets_a_place_and_the_organizers_n_get_a_deep_review(app, monkeypatch):
    models = FakeModels(monkeypatch)
    scores = [(i * 37) % 101 for i in range(60)]                      # 60 teams: more than two groups of 25
    c, token, org, slug, e, ids = event_with_reports(app, scores, deep_n=20)
    rank_now(e)
    rows = all_("SELECT * FROM ranking WHERE event_id = ? ORDER BY ai_rank", (e["id"],))
    assert [r["ai_rank"] for r in rows] == list(range(1, 61))         # 1 to 60, every team, no gaps
    assert sum(r["deep"] for r in rows) == 20                         # exactly the organizer's N, not a capped number
    assert [r["base_score"] for r in rows] == sorted(scores, reverse=True)
    deep_jobs = all_("SELECT * FROM jobs WHERE kind = 'deep' AND event_id = ?", (e["id"],))
    assert len(deep_jobs) == 20
    rank_calls = [x for x in models.calls if "rank these teams from best to worst" in x["system"]]
    assert len(rank_calls) == 4 and all(x["model"] == "anthropic/claude-sonnet-5.5" for x in rank_calls)   # 3 groups + the merge
    first = json.loads(rank_calls[0]["user"].split("<team_data>")[1].split("</team_data>")[0])
    assert max(c["score"] for c in first) - min(c["score"] for c in first) > 80      # each group spans the whole range


def test_the_model_cannot_move_a_team_more_than_15_points_and_ties_go_to_the_first_score(app, monkeypatch):
    def wild(model, messages, max_tokens, json_mode):
        cards = json.loads(messages[1]["content"][0]["text"].split("<team_data>")[1].split("</team_data>")[0])
        ranked = sorted(cards, key=lambda c: c["score"])                 # the model puts the worst first, with huge scores
        return {"text": json.dumps({"ranking": [{"team": c["team"], "score": 100 if c["score"] < 50 else 0, "reason": "x"}
                                                for c in ranked]}), "tokens_in": 10, "tokens_out": 10, "cached": 0, "cost_usd": 0}
    monkeypatch.setattr(ai, "TRANSPORT", wild)
    c, token, org, slug, e, ids = event_with_reports(app, [90, 80, 30, 20], deep_n=2)
    rank_now(e)
    rows = all_("SELECT * FROM ranking WHERE event_id = ? ORDER BY ai_rank", (e["id"],))
    assert [r["base_score"] for r in rows] == [90, 80, 30, 20]       # 90-15=75 and 80-15=65 still beat 30+15=45 and 20+15=35
    assert [r["ai_score"] for r in rows] == [75, 65, 45, 35]
    assert engine.clamp_shift(50, "nonsense") == 50 and engine.clamp_shift(95, 200) == 100 and engine.clamp_shift(5, -50) == 0


def test_equal_ranking_scores_keep_the_first_report_order(app, monkeypatch):
    def flat(model, messages, max_tokens, json_mode):
        cards = json.loads(messages[1]["content"][0]["text"].split("<team_data>")[1].split("</team_data>")[0])
        return {"text": json.dumps({"ranking": [{"team": c["team"], "score": 60, "reason": "same"} for c in reversed(cards)]}),
                "tokens_in": 1, "tokens_out": 1, "cached": 0, "cost_usd": 0}
    monkeypatch.setattr(ai, "TRANSPORT", flat)
    c, token, org, slug, e, ids = event_with_reports(app, [55, 70, 62], deep_n=1)
    rank_now(e)
    assert [r["base_score"] for r in all_("SELECT * FROM ranking WHERE event_id = ? ORDER BY ai_rank", (e["id"],))] == [70, 62, 55]


def test_deep_count_is_the_organizers_number_and_is_never_shrunk():
    setup = {"event": {"max_deep_reviews": 50}, "prizes": [{"places": 3, "kind": "winner"}]}
    assert quote.deep_count(setup, 200) == 50 and quote.deep_count(setup, 30) == 30        # only limited by the teams there are
    setup["event"]["max_deep_reviews"] = 0
    assert quote.deep_count(setup, 200) == quote.shortlist_size(setup, 200) == 3 + 1 + 5    # the default from the prizes
    assert quote.top_picks(setup) == 3


def test_the_organizer_sets_n_in_setup_and_the_price_counts_it(app):
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    c.post(f"{base}/format", data={"csrf": token, "starts_at": "2026-12-05T09:00", "ends_at": "2026-12-06T09:00",
                                   "teams_min": "100", "teams_max": "200", "kinds": ["web"]})
    page = c.get(f"{base}/judging").get_data(as_text=True)
    assert "How many teams get the deep review?" in page
    c.post(f"{base}/judging", data={"csrf": token, "do": "save_deep", "deep_reviews": "25"})
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    assert e["max_deep_reviews"] == 25
    d = DB()
    est = quote.estimate(ev.load(d, e))
    d.close()
    assert est["shortlist"] == 25 and "25 teams" in est["lines"][-1][2]


def test_judges_and_organizers_override_the_order_and_it_is_recorded(app, monkeypatch):
    FakeModels(monkeypatch)
    c, token, org, slug, e, ids = event_with_reports(app, [90, 80, 70, 60, 50], deep_n=2)
    rank_now(e)
    last =one("SELECT * FROM teams WHERE project_name = 'P004'")
    c.post(f"/org/{org['slug']}/e/{slug}/move", data={"csrf": token, "team_id": last["id"], "to": "1"})
    d = DB()
    order = [r["team"]["project_name"] for r in ranking.order(d, e)]
    d.close()
    assert order == ["P004", "P000", "P001", "P002", "P003"]           # the team ranked last is now first
    move = one("SELECT * FROM rank_moves WHERE event_id = ?", (e["id"],))
    assert move["from_rank"] == 5 and move["to_rank"] == 1 and move["by_email"] == "asha@club.edu" and move["role"] == "organizer"
    g = one("SELECT * FROM ranking WHERE team_id = ?", (last["id"],))
    assert g["ai_rank"] == 5 and g["human_rank"] == 1 and g["moved_by"] == "asha@club.edu" and g["moved_at"]
    page = c.get(f"/org/{org['slug']}/e/{slug}/results").get_data(as_text=True)
    assert page.index("P004") < page.index("P000") and "moved by asha@club.edu" in page and "Arbiter placed it #5" in page

    c.post(f"/org/{org['slug']}/e/{slug}/move", data={"csrf": token, "do": "reset"})
    d = DB()
    assert [r["team"]["project_name"] for r in ranking.order(d, e)][0] == "P000"
    d.close()
    without_judges(c, token, f"/org/{org['slug']}/e/{slug}")
    c.post(f"/org/{org['slug']}/e/{slug}/results", data={"csrf": token, "do": "publish"})
    c.post(f"/org/{org['slug']}/e/{slug}/publish", data={"csrf": token})                 # the final check: publish anyway
    assert c.post(f"/org/{org['slug']}/e/{slug}/move", data={"csrf": token, "team_id": last["id"], "to": "1"}).status_code == 403


def test_a_judge_can_move_a_team_too(app, monkeypatch):
    from tests.test_judges import judged_event
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    d = DB()
    rows = ranking.order(d, e)
    d.close()
    bottom = rows[-1]["team"]
    judge.post(f"/judge/{slug}/move", data={"csrf": jtoken, "team_id": bottom["id"], "to": "1"})
    d = DB()
    assert ranking.order(d, e)[0]["team"]["id"] == bottom["id"]
    d.close()
    assert one("SELECT role FROM rank_moves WHERE event_id = ?", (e["id"],))["role"] == "judge"
    outsider = app.test_client()
    otoken = sign_in(outsider, "stranger@else.org")
    assert outsider.post(f"/judge/{slug}/move", data={"csrf": otoken, "team_id": bottom["id"], "to": "2"}).status_code == 404


def test_the_deep_reviews_order_the_top_n_and_the_top_k_are_the_picks(app, monkeypatch):
    FakeGitHub(monkeypatch)
    FakeModels(monkeypatch, {"FarmAssist": 6, "MediQueue": 9, "CampusCarbon": 8})
    from tests.test_engine import run_all
    c, token, org, slug = live_event(app)
    d = DB()
    e = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    d.run("UPDATE prizes SET places = 1, kind = 'winner' WHERE event_id = ?", (e["id"],))
    d.run("UPDATE events SET max_deep_reviews = 3 WHERE id = ?", (e["id"],))
    d.commit()
    d.close()
    run_all("2026-12-05T10:00")
    for t in ("2026-12-06T09:20", "2026-12-06T09:22", "2026-12-06T09:24"):
        run_all(t, rounds=40)
    rows = all_("SELECT g.*, t.project_name FROM ranking g JOIN teams t ON t.id = g.team_id WHERE g.event_id = ? ORDER BY g.ai_rank", (e["id"],))
    assert [r["project_name"] for r in rows] == ["MediQueue", "CampusCarbon", "FarmAssist"]
    assert [r["pick"] for r in rows] == [1, 0, 0] and all(r["deep"] for r in rows)


def test_drag_and_drop_moves_save_as_json_for_judges_and_organizers(app, monkeypatch):
    """Regression (30 Nov): with several ranked teams nobody could move one. The old popover sat under the next row (every row
    was its own stacking context). The room is now a drag-and-drop list that saves each drop with fetch + the X-CSRF-Token header."""
    from tests.test_judges import judged_event
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    d = DB()
    start = [r["team"]["id"] for r in ranking.order(d, e)]
    d.close()
    assert len(start) >= 3

    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert f'data-move-url="/judge/{slug}/move"' in room and "jr-move" not in room and "Move to place" not in room
    assert room.count('class="rk-up"') == len(start) == room.count('class="rk-down"')   # ▲ ▼ on every team (1 Dec: arrows, not drag)
    assert "Changes the shared order that every judge and organizer sees" in room

    # a judge drags the last team to the top: no csrf form field, only the header, JSON back
    r = judge.post(f"/judge/{slug}/move", data={"team_id": start[-1], "to": "1"},
                   headers={"X-CSRF-Token": jtoken, "Accept": "application/json"})
    assert r.status_code == 200 and r.is_json
    body = r.get_json()
    assert body["ok"] and body["from"] == len(start) and body["to"] == 1 and body["moved"]
    assert [o["id"] for o in body["order"]] == [start[-1]] + start[:-1]
    assert body["order"][0]["ai_rank"] == len(start)                       # Arbiter's place stays known: "Arbiter #3 → #1"
    assert body["moves"][0]["who"] == "Ritika Kapoor" and body["moves"][0]["role"] == "judge"
    d = DB()
    assert [r["team"]["id"] for r in ranking.order(d, e)] == [o["id"] for o in body["order"]]   # saved for everyone
    d.close()

    # undo = another move back (the history stays honest), then the organizer moves one from the results page
    judge.post(f"/judge/{slug}/move", data={"team_id": start[-1], "to": str(len(start))}, headers={"X-CSRF-Token": jtoken})
    r = c.post(f"/org/{org['slug']}/e/{slug}/move", data={"team_id": start[1], "to": "1"}, headers={"X-CSRF-Token": token})
    assert r.is_json and r.get_json()["order"][0]["id"] == start[1]
    assert [m["role"] for m in all_("SELECT role FROM rank_moves WHERE event_id = ? ORDER BY created_at", (e["id"],))] == \
        ["judge", "judge", "organizer"]
    results = c.get(f"/org/{org['slug']}/e/{slug}/results").get_data(as_text=True)
    assert f'data-move-url="/org/{org["slug"]}/e/{slug}/move"' in results

    # a wrong token is refused; reset goes back to Arbiter's order
    assert judge.post(f"/judge/{slug}/move", data={"team_id": start[0], "to": "2"}, headers={"X-CSRF-Token": "nope"}).status_code in (400, 403)
    r = judge.post(f"/judge/{slug}/move", data={"do": "reset"}, headers={"X-CSRF-Token": jtoken})
    assert r.get_json()["reset"] and [o["id"] for o in r.get_json()["order"]] == start

    without_judges(c, token, f"/org/{org['slug']}/e/{slug}")
    c.post(f"/org/{org['slug']}/e/{slug}/results", data={"csrf": token, "do": "publish"})
    c.post(f"/org/{org['slug']}/e/{slug}/publish", data={"csrf": token})                 # the final check: publish anyway
    r = judge.post(f"/judge/{slug}/move", data={"team_id": start[0], "to": "2"}, headers={"X-CSRF-Token": jtoken})
    assert r.status_code == 403 and r.get_json()["ok"] is False             # results are out: the order is locked
