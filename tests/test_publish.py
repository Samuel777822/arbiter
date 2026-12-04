"""4 Dec (boss): the judges' scores are final. Once a judge has scored every team the ranking follows the judges' scores; the
judge publishes it from the judging room; that is the judgment: the leaderboard goes live and participants see their results."""
import io

from PIL import Image

from arbiter import ranking
from arbiter.db import DB
from tests.conftest import sign_in
from tests.test_engine import one, all_
from tests.test_judges import judged_event


def design():
    buf = io.BytesIO()
    Image.new("RGB", (1600, 1131), (250, 240, 225)).save(buf, "PNG")
    return (io.BytesIO(buf.getvalue()), "cert.png")


def score(judge, jtoken, slug, team, value, go=""):
    crit = all_("SELECT id FROM criteria WHERE event_id = ?", (team["event_id"],))
    data = {"csrf": jtoken, **{f"s_{c['id']}": str(value) for c in crit}}
    if go:
        data["go"] = go
    return judge.post(f"/judge/{slug}/t/{team['slug']}/score", data=data)


def order_names(e):
    d = DB()
    try:
        return [r["team"]["project_name"] for r in ranking.order(d, e)]
    finally:
        d.close()


def test_the_judges_scores_rank_the_teams_and_the_judge_publishes_the_results(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    teams = {t["project_name"]: t for t in all_("SELECT * FROM teams WHERE event_id = ?", (e["id"],))}
    assert order_names(e) == ["FarmAssist", "CampusCarbon", "MediQueue"]           # Arbiter's recommendation

    lead = app.test_client()
    sign_in(lead, "lead0@college.edu")
    assert 'class="lb-rank"' not in lead.get(f"/e/{slug}/leaderboard").get_data(as_text=True)   # nothing ranked before publishing

    # the judge scores the opposite way round; until the last team, publishing is not possible
    score(judge, jtoken, slug, teams["MediQueue"], 9)
    score(judge, jtoken, slug, teams["CampusCarbon"], 7)
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert 'id="publish"' in room and "<b>1</b> still to score" in room and f'href="/judge/{slug}/publish"' not in room
    r = judge.post(f"/judge/{slug}/publish", data={"csrf": jtoken})
    assert r.status_code == 302 and one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "judging"
    assert order_names(e) == ["FarmAssist", "CampusCarbon", "MediQueue"]           # not every team scored: no reordering yet

    r = score(judge, jtoken, slug, teams["FarmAssist"], 3, go="next")              # the last team
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/judge/{slug}#publish")
    assert order_names(e) == ["MediQueue", "CampusCarbon", "FarmAssist"]           # the judge's scores decide
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "the judges&#39; scores" in room or "the judges' scores" in room
    assert f'href="/judge/{slug}/publish"' in room and "Publish results" in room and "Every team scored." in room

    # Publish results opens the final check: the warning, the ranking as it will be published, two choices
    check = judge.get(f"/judge/{slug}/publish").get_data(as_text=True)
    assert "you cannot change the order of the ranking any more" in check and "Publish anyway" in check
    assert "Look at the scores again" in check and f'href="/judge/{slug}#ranking"' in check
    assert check.index("MediQueue") < check.index("CampusCarbon") < check.index("FarmAssist")
    assert f"/judge/{slug}/t/{teams['FarmAssist']['slug']}?from=publish" in check     # Change score on every team
    assert one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "judging"   # looking publishes nothing

    # "Change score": FarmAssist goes up to 10; saving comes back to the check with the order rearranged
    page = judge.get(f"/judge/{slug}/t/{teams['FarmAssist']['slug']}?from=publish").get_data(as_text=True)
    assert 'name="back" value="publish"' in page and "Back to the final check" in page
    crit = all_("SELECT id FROM criteria WHERE event_id = ?", (e["id"],))
    r = judge.post(f"/judge/{slug}/t/{teams['FarmAssist']['slug']}/score",
                   data={"csrf": jtoken, "back": "publish", **{f"s_{c['id']}": "10" for c in crit}})
    assert r.headers["Location"].endswith(f"/judge/{slug}/publish")
    check = judge.get(f"/judge/{slug}/publish").get_data(as_text=True)
    assert "The ranking is rearranged with your new score." in check
    assert check.index("FarmAssist") < check.index("MediQueue") < check.index("CampusCarbon")
    assert order_names(e) == ["FarmAssist", "MediQueue", "CampusCarbon"]
    score(judge, jtoken, slug, teams["FarmAssist"], 3)                              # and back to 3 for the rest of this test
    assert order_names(e) == ["MediQueue", "CampusCarbon", "FarmAssist"]
    assert "Judges&#39; score: 90 out of 100" in room and 'class="rk-ai"' in room   # the ring is the judges' score; Arbiter's beside it

    # saving the same scores again changes nothing and adds nothing to the history
    before = len(all_("SELECT id FROM rank_moves WHERE event_id = ?", (e["id"],)))
    score(judge, jtoken, slug, teams["FarmAssist"], 3)
    assert len(all_("SELECT id FROM rank_moves WHERE event_id = ?", (e["id"],))) == before

    # an organizer looking at the room cannot publish as a judge (they publish from their results page)
    assert c.post(f"/judge/{slug}/publish", data={"csrf": token}).status_code == 404

    r = judge.post(f"/judge/{slug}/publish", data={"csrf": jtoken})
    assert r.status_code == 302
    assert one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "results"
    audit = one("SELECT * FROM audit_log WHERE action = 'results_published'")
    assert audit and audit["actor_email"] == "ritika@judges.org"
    assert one("SELECT 1 AS x FROM outbox WHERE kind = 'results' AND to_email = 'lead0@college.edu'")   # participants are emailed

    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "Results published." in room and 'class="rk-up"' not in room and f"/e/{slug}/leaderboard" in room
    assert judge.post(f"/judge/{slug}/move", data={"csrf": jtoken, "team_id": teams["FarmAssist"]["id"], "to": "1"}).status_code == 403
    assert score(judge, jtoken, slug, teams["FarmAssist"], 10).status_code == 403  # the judgment is made

    board = lead.get(f"/e/{slug}/leaderboard").get_data(as_text=True)              # the leaderboard is live, in the judges' order
    assert board.count('class="lb-rank"') == 3 and 'class="podium"' in board
    final = board.split("Final standings")[1]
    assert final.index("MediQueue") < final.index("CampusCarbon") < final.index("FarmAssist")
    assert "The results are out." in lead.get(f"/e/{slug}/team").get_data(as_text=True)

    # the last step: certificates. No design was uploaded during setup, so the judge is asked to upload one first
    assert not all_("SELECT * FROM certificates WHERE kind = 'official'")              # not issued with the results
    assert lead.get(f"/e/{slug}/team/certificate.pdf").status_code == 404
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert 'id="certificates"' in room and f'href="/judge/{slug}/certificates"' in room and "Set up the certificates" in room
    page = judge.get(f"/judge/{slug}/certificates").get_data(as_text=True)          # 4 Dec: the judges' Certificates page
    assert "Upload your certificate design first" in page and 'value="upload"' in page
    refused = judge.post(f"/judge/{slug}/certificates", data={"csrf": jtoken, "do": "publish"}, follow_redirects=True)
    assert "Upload your certificate design first" in refused.get_data(as_text=True)
    assert one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "results"
    judge.post(f"/judge/{slug}/certificates", data={"csrf": jtoken, "do": "upload", "template": design()},
               content_type="multipart/form-data")
    page = judge.get(f"/judge/{slug}/certificates").get_data(as_text=True)
    assert f"/judge/{slug}/certificates/preview.png" in page and 'value="publish"' in page and "Final check" in page
    assert judge.get(f"/judge/{slug}/certificates/preview.png").mimetype == "image/png"
    done = judge.post(f"/judge/{slug}/certificates", data={"csrf": jtoken, "do": "publish"}, follow_redirects=True).get_data(as_text=True)
    assert "has been emailed their results and their certificate" in done and "The hackathon is over." in done
    assert one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "closed"
    cert = one("SELECT c.* FROM certificates c JOIN users u ON u.id = c.user_id WHERE u.email = 'lead0@college.edu' AND c.kind = 'official'")
    assert cert and one("SELECT 1 AS x FROM outbox WHERE kind = 'certificate' AND to_email = 'lead0@college.edu' AND body LIKE ?",
                        (f"%{cert['code']}%",))                                        # emailed with its own code
    assert "This certificate is genuine." in app.test_client().get(f"/c/{cert['code']}").get_data(as_text=True)   # anyone can verify
    assert lead.get(f"/e/{slug}/team/certificate.pdf").data[:4] == b"%PDF"
    assert cert["code"] in lead.get(f"/e/{slug}/team/results").get_data(as_text=True)
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "The hackathon is over." in room and "Certificates published" in room
    again = judge.post(f"/judge/{slug}/certificates", data={"csrf": jtoken, "do": "publish"}, follow_redirects=True)
    assert "already published" in again.get_data(as_text=True)
    assert lead.get(f"/e/{slug}/leaderboard").status_code == 200                       # still live after the hackathon closes


def test_an_organizer_can_publish_from_the_results_page_and_a_design_from_setup_is_used(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    base = f"/org/{org['slug']}/e/{slug}"
    c.post(f"{base}/certificates", data={"csrf": token, "do": "upload", "template": design()}, content_type="multipart/form-data")
    r = c.post(f"{base}/results", data={"csrf": token, "do": "publish"})              # organizers can publish too: first the check
    assert r.headers["Location"].endswith(f"{base}/publish")
    check = c.get(f"{base}/publish").get_data(as_text=True)
    assert "Publish anyway" in check and f'href="{base}/results#ranking"' in check and "Change score" not in check
    assert one("SELECT status FROM events WHERE slug = ?", (slug,))["status"] == "judging"
    r = c.post(f"{base}/publish", data={"csrf": token})
    assert r.status_code == 302 and r.headers["Location"].endswith("/certificates#publish-certs")   # → the last step
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "Results published." in room and "Check and publish the certificates" in room   # the design from setup, ready
    assert "Set up the certificates" not in room
    page = c.post(f"{base}/certificates", data={"csrf": token, "do": "publish_certs"}, follow_redirects=True).get_data(as_text=True)
    assert "The hackathon is over." in page and "Certificates published" in page
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    assert e["status"] == "closed" and all_("SELECT * FROM certificates WHERE event_id = ? AND kind = 'official'", (e["id"],))


def test_the_final_ranking_is_the_judges_scores_and_ties_go_to_arbiters_higher_score(app, monkeypatch):
    """4 Dec (boss): the highest judge score is #1. Equal judge scores → the team Arbiter scored higher goes first. Nothing
    else (an arrow move, the order on screen) can change the published ranking."""
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    teams = {t["project_name"]: t for t in all_("SELECT * FROM teams WHERE event_id = ?", (e["id"],))}
    ai = {n: one("SELECT score FROM reports WHERE team_id = ? ORDER BY created_at DESC LIMIT 1", (t["id"],))["score"]
          for n, t in teams.items()}
    assert ai["FarmAssist"] > ai["CampusCarbon"] > ai["MediQueue"]                  # Arbiter: Farm, Campus, Medi

    # MediQueue moved to #1 by hand before scoring; the judge gives every team the same score: Arbiter's scores break the tie
    c.post(f"/org/{org['slug']}/e/{slug}/move", data={"csrf": token, "team_id": teams["MediQueue"]["id"], "to": "1"})
    assert order_names(e)[0] == "MediQueue"
    for name in ("MediQueue", "CampusCarbon", "FarmAssist"):
        score(judge, jtoken, slug, teams[name], 7)
    assert order_names(e) == ["FarmAssist", "CampusCarbon", "MediQueue"]

    room = judge.get(f"/judge/{slug}").get_data(as_text=True)                       # the order is the scores: no arrows to fight it
    assert "Ranked by the judges' scores." in room or "Ranked by the judges&#39; scores." in room
    assert 'class="rk-up"' not in room and 'id="reset-form"' not in room

    score(judge, jtoken, slug, teams["MediQueue"], 8)                               # a higher judge score is #1, whatever Arbiter said
    assert order_names(e) == ["MediQueue", "FarmAssist", "CampusCarbon"]

    # a second judge scores one team: the averages re-sort the shared order at once
    c.post(f"/org/{org['slug']}/judges", data={"csrf": token, "email": "arun@judges.org", "name": "Arun"})
    c.post(f"/org/{org['slug']}/e/{slug}/setup/judges", data={"csrf": token, "do": "assign", "email": "arun@judges.org"})
    second = app.test_client()
    stoken = sign_in(second, "arun@judges.org", "Arun")
    score(second, stoken, slug, teams["CampusCarbon"], 10)                          # Campus: (70 + 100) / 2 = 85 > Medi 80 > Farm 70
    assert order_names(e) == ["CampusCarbon", "MediQueue", "FarmAssist"]

    # an organizer tries to move a team by hand: refused, the judges' scores are the ranking
    r = c.post(f"/org/{org['slug']}/e/{slug}/move", data={"csrf": token, "team_id": teams["FarmAssist"]["id"], "to": "1"},
               follow_redirects=True)
    assert "The ranking follows the judges" in r.get_data(as_text=True)
    j = judge.post(f"/judge/{slug}/move", data={"team_id": teams["FarmAssist"]["id"], "to": "1"},
                   headers={"X-CSRF-Token": jtoken, "Accept": "application/json"})
    assert j.status_code == 409 and not j.get_json()["ok"]
    assert order_names(e) == ["CampusCarbon", "MediQueue", "FarmAssist"]
    c.post(f"/org/{org['slug']}/e/{slug}/results", data={"csrf": token, "do": "publish"})
    c.post(f"/org/{org['slug']}/e/{slug}/publish", data={"csrf": token})                 # the final check: publish anyway
    assert order_names(e) == ["CampusCarbon", "MediQueue", "FarmAssist"]
    final = app.test_client().get(f"/e/{slug}/leaderboard").get_data(as_text=True).split("Final standings")[1]
    assert final.index("CampusCarbon") < final.index("MediQueue") < final.index("FarmAssist")


def test_judged_order_sorts_by_score_then_arbiters_score_and_puts_unscored_teams_last():
    def row(name, ai_score, ai_rank):
        return {"team": {"id": name, "name": name, "project_name": name}, "report": {"score": ai_score}, "g": {"ai_rank": ai_rank}}
    rows = [row("A", 90, 1), row("B", 80, 2), row("C", 70, 3), row("D", 95, 4)]
    got = ranking.judged_order(rows, {"A": 60.0, "B": 75.5, "C": 75.5})
    assert [r["team"]["id"] for r in got] == ["B", "C", "A", "D"]                 # 75.5 tie → B (Arbiter 80) before C (70); D unscored last
