"""4 Dec (boss): the judges' scores are final; the judge publishes from the judging room; that is the judgment: the leaderboard
goes live and participants see their results.
9 Dec (boss): many judges. Each judge scores every team, then submits (their scores lock). Nobody, organizers included, sees
any judge's scores until every judge has submitted (or an organizer continued without a judge who never came). Then the
scores are normalised and any judge or organizer publishes."""
import io

from PIL import Image

from arbiter import ranking
from arbiter.db import DB
from tests.conftest import sign_in, without_judges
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


def leave_out_ada(c, token, org, slug):
    """The test hackathon has a second judge, Ada, who never scores: the organizer continues without her."""
    r = c.post(f"/org/{org['slug']}/e/{slug}/judge-scores", data={"csrf": token, "email": "ada@judges.org", "do": "skip"})
    assert r.status_code == 302


def order_names(e):
    d = DB()
    try:
        return [r["team"]["project_name"] for r in ranking.order(d, e)]
    finally:
        d.close()


def test_the_judges_scores_rank_the_teams_and_the_judge_publishes_the_results(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    leave_out_ada(c, token, org, slug)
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
    assert order_names(e) == ["FarmAssist", "CampusCarbon", "MediQueue"]           # scored, not submitted: still sealed
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "Every team scored." in room and f'action="/judge/{slug}/submit"' in room and "Submit my scores" in room
    assert f'href="/judge/{slug}/publish"' not in room
    assert judge.get(f"/judge/{slug}/publish").status_code == 302                  # no final check before every judge submits
    base = f"/org/{org['slug']}/e/{slug}"
    results = c.get(f"{base}/results").get_data(as_text=True)                     # the organizer sees no score either
    assert "0/1" in results and "Judges · sealed" in results and "Scored, not submitted" in results
    c.post(f"{base}/publish", data={"csrf": token})
    assert one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "judging"

    # the judge submits: their scores lock, and (the only judge) the ranking is now the judge's scores
    r = judge.post(f"/judge/{slug}/submit", data={"csrf": jtoken}, follow_redirects=True).get_data(as_text=True)
    assert "Every judge has submitted." in r
    assert one("SELECT submitted_at FROM event_judges WHERE email = 'ritika@judges.org'")["submitted_at"]
    assert order_names(e) == ["MediQueue", "CampusCarbon", "FarmAssist"]           # the judge's scores decide
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "the judges&#39; normalised scores" in room or "the judges' normalised scores" in room
    assert f'href="/judge/{slug}/publish"' in room and "Publish results" in room
    assert "Judges&#39; score: 90 out of 100" in room and 'class="rk-ai"' in room   # the ring is the judges' score; Arbiter's beside it
    assert score(judge, jtoken, slug, teams["FarmAssist"], 10).status_code == 403  # submitted scores are locked
    team_page = judge.get(f"/judge/{slug}/t/{teams['FarmAssist']['slug']}").get_data(as_text=True)
    assert "submitted your scores, so they" in team_page and 'name="go" value="next"' not in team_page

    # Publish results opens the final check: the warning, the ranking as it will be published, two choices
    check = judge.get(f"/judge/{slug}/publish").get_data(as_text=True)
    assert "you cannot change the order of the ranking any more" in check and "Publish anyway" in check
    assert "Back to the ranking" in check and f'href="/judge/{slug}#ranking"' in check and "Final score" in check
    assert check.index("MediQueue") < check.index("CampusCarbon") < check.index("FarmAssist")
    assert "Ask an organizer to reopen your scores" in check
    assert one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "judging"   # looking publishes nothing

    # a score to change: the organizer reopens the judge's scores; sealed again until the judge submits again
    c.post(f"{base}/judge-scores", data={"csrf": token, "email": "ritika@judges.org", "do": "reopen"})
    assert judge.get(f"/judge/{slug}/publish").status_code == 302
    assert score(judge, jtoken, slug, teams["FarmAssist"], 10).status_code == 302
    judge.post(f"/judge/{slug}/submit", data={"csrf": jtoken})
    assert order_names(e) == ["FarmAssist", "MediQueue", "CampusCarbon"]
    before = len(all_("SELECT id FROM rank_moves WHERE event_id = ?", (e["id"],)))
    judge.post(f"/judge/{slug}/submit", data={"csrf": jtoken})                     # submitting again changes nothing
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
    assert final.index("FarmAssist") < final.index("MediQueue") < final.index("CampusCarbon")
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
    assert "being emailed their certificate" in done and "The hackathon is over." in done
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
    without_judges(c, token, base)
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
    leave_out_ada(c, token, org, slug)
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
    assert order_names(e)[0] == "MediQueue"                                         # sealed until the judge submits
    judge.post(f"/judge/{slug}/submit", data={"csrf": jtoken})
    assert order_names(e) == ["FarmAssist", "CampusCarbon", "MediQueue"]

    room = judge.get(f"/judge/{slug}").get_data(as_text=True)                       # the order is the scores: no arrows to fight it
    assert "Ranked by the judges' normalised scores." in room or "Ranked by the judges&#39; normalised scores." in room
    assert 'class="rk-up"' not in room and 'id="reset-form"' not in room

    # a second judge joins: everything is sealed again until they submit too
    c.post(f"/org/{org['slug']}/judges", data={"csrf": token, "email": "arun@judges.org", "name": "Arun"})
    c.post(f"/org/{org['slug']}/e/{slug}/setup/judges", data={"csrf": token, "do": "assign", "email": "arun@judges.org"})
    second = app.test_client()
    stoken = sign_in(second, "arun@judges.org", "Arun")
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "Your scores are submitted." in room and "Waiting for 1 of 2" in room and "Arun" in room
    assert "Judges&#39; score: 70" not in room                                       # nobody's score shows while sealed
    score(second, stoken, slug, teams["CampusCarbon"], 10)
    score(second, stoken, slug, teams["MediQueue"], 6)
    score(second, stoken, slug, teams["FarmAssist"], 8)
    assert "Judges · sealed" in c.get(f"/org/{org['slug']}/e/{slug}/results").get_data(as_text=True)
    second.post(f"/judge/{slug}/submit", data={"csrf": stoken})
    # Ritika gave every team 70 (no preference: she moves no team); Arun 100 / 60 / 80 -> Campus, Farm, Medi
    assert order_names(e) == ["CampusCarbon", "FarmAssist", "MediQueue"]

    # an organizer tries to move a team by hand: refused, the judges' scores are the ranking
    r = c.post(f"/org/{org['slug']}/e/{slug}/move", data={"csrf": token, "team_id": teams["MediQueue"]["id"], "to": "1"},
               follow_redirects=True)
    assert "The ranking follows the judges" in r.get_data(as_text=True)
    j = judge.post(f"/judge/{slug}/move", data={"team_id": teams["MediQueue"]["id"], "to": "1"},
                   headers={"X-CSRF-Token": jtoken, "Accept": "application/json"})
    assert j.status_code == 409 and not j.get_json()["ok"]
    check = c.get(f"/org/{org['slug']}/e/{slug}/publish").get_data(as_text=True)    # both judges' own totals beside the final score
    assert "Final score" in check and "Average" in check and ">Ritika<" in check and ">Arun<" in check
    c.post(f"/org/{org['slug']}/e/{slug}/results", data={"csrf": token, "do": "publish"})
    c.post(f"/org/{org['slug']}/e/{slug}/publish", data={"csrf": token})                 # the final check: publish anyway
    assert order_names(e) == ["CampusCarbon", "FarmAssist", "MediQueue"]
    final = app.test_client().get(f"/e/{slug}/leaderboard").get_data(as_text=True).split("Final standings")[1]
    assert final.index("CampusCarbon") < final.index("FarmAssist") < final.index("MediQueue")


def test_a_judge_who_never_comes_can_be_left_out_and_counted_again(app, monkeypatch):
    """9 Dec (boss): one judge can't hold the results hostage. The organizer continues without them (their scores stop
    counting), can count them again, and a judge left out cannot score or publish."""
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    leave_out_ada(c, token, org, slug)
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    base = f"/org/{org['slug']}/e/{slug}"
    teams = {t["project_name"]: t for t in all_("SELECT * FROM teams WHERE event_id = ?", (e["id"],))}
    c.post(f"/org/{org['slug']}/judges", data={"csrf": token, "email": "ghost@judges.org", "name": "Gita Ghosh"})
    c.post(f"{base}/setup/judges", data={"csrf": token, "do": "assign", "email": "ghost@judges.org"})
    ghost = app.test_client()
    gtoken = sign_in(ghost, "ghost@judges.org", "Gita Ghosh")
    score(ghost, gtoken, slug, teams["FarmAssist"], 1)                              # one team, then gone
    for name, v in (("MediQueue", 9), ("CampusCarbon", 7), ("FarmAssist", 3)):
        score(judge, jtoken, slug, teams[name], v)
    assert "Submit your scores" in judge.get(f"/judge/{slug}").get_data(as_text=True)   # the hero button says what's next
    judge.post(f"/judge/{slug}/submit", data={"csrf": jtoken})
    assert judge.post(f"/judge/{slug}/publish", data={"csrf": jtoken}).status_code == 302
    assert one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "judging"   # waiting for Gita
    page = c.get(f"{base}/results").get_data(as_text=True)
    assert "1 of 2 judges submitted" in page and "Not started" not in page and "Scoring" in page and "Continue without" in page
    assert 'type="button" disabled title="Every judge submits first"' in page
    r = c.post(f"{base}/publish", data={"csrf": token}, follow_redirects=True).get_data(as_text=True)
    assert "Waiting for 1 of 2: Gita Ghosh" in r

    r = c.post(f"{base}/judge-scores", data={"csrf": token, "email": "ghost@judges.org", "do": "skip"}, follow_redirects=True)
    assert "Continuing without Gita Ghosh" in r.get_data(as_text=True)
    assert order_names(e) == ["MediQueue", "CampusCarbon", "FarmAssist"]           # only Ritika's scores count (Gita's 10 doesn't)
    assert score(ghost, gtoken, slug, teams["MediQueue"], 1).status_code == 403    # left out: can't score
    assert ghost.post(f"/judge/{slug}/publish", data={"csrf": gtoken}).status_code == 302
    assert one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "judging"
    assert one("SELECT 1 AS x FROM audit_log WHERE action = 'judge_skip'")

    c.post(f"{base}/judge-scores", data={"csrf": token, "email": "ghost@judges.org", "do": "count"})   # she came after all
    assert "Waiting for 1 of 2" in judge.get(f"/judge/{slug}").get_data(as_text=True)
    c.post(f"{base}/judge-scores", data={"csrf": token, "email": "ghost@judges.org", "do": "skip"})    # no: continue without
    judge.post(f"/judge/{slug}/publish", data={"csrf": jtoken})
    assert one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "results"
    assert c.post(f"{base}/judge-scores", data={"csrf": token, "email": "ghost@judges.org", "do": "count"}).status_code == 400


def test_judged_order_sorts_by_score_then_arbiters_score_and_puts_unscored_teams_last():
    def row(name, ai_score, ai_rank):
        return {"team": {"id": name, "name": name, "project_name": name}, "report": {"score": ai_score}, "g": {"ai_rank": ai_rank}}
    rows = [row("A", 90, 1), row("B", 80, 2), row("C", 70, 3), row("D", 95, 4)]
    got = ranking.judged_order(rows, {"A": 60.0, "B": 75.5, "C": 75.5})
    assert [r["team"]["id"] for r in got] == ["B", "C", "A", "D"]                 # 75.5 tie → B (Arbiter 80) before C (70); D unscored last


def test_any_number_of_judges_all_submit_and_all_count(app, monkeypatch):
    """9 Dec (boss): not only 3 judges: however many the organization puts on the hackathon. Ten judges here; the results
    wait for every one of them, and the final check shows every judge's own column."""
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    leave_out_ada(c, token, org, slug)
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    base = f"/org/{org['slug']}/e/{slug}"
    teams = [t for t in all_("SELECT * FROM teams WHERE event_id = ? ORDER BY project_name", (e["id"],))]
    judges = [(judge, jtoken, "Ritika Kapoor")]
    for i in range(9):
        email, name = f"j{i}@judges.org", f"Judge{i} Panel"
        c.post(f"/org/{org['slug']}/judges", data={"csrf": token, "email": email, "name": name})
        c.post(f"{base}/setup/judges", data={"csrf": token, "do": "assign", "email": email})
        client = app.test_client()
        judges.append((client, sign_in(client, email, name), name))
    assert len(all_("SELECT * FROM event_judges WHERE event_id = ? AND skipped_at = ''", (e["id"],))) == 10
    for n, (client, tok, _) in enumerate(judges):
        for k, t in enumerate(teams):
            score(client, tok, slug, t, 3 + (n + k) % 7)                            # every judge has their own habits
        client.post(f"/judge/{slug}/submit", data={"csrf": tok})
        done = one("SELECT COUNT(*) AS n FROM event_judges WHERE event_id = ? AND submitted_at != ''", (e["id"],))["n"]
        assert done == n + 1
        if n < 9:                                                                   # still sealed for everyone
            assert c.post(f"{base}/publish", data={"csrf": token}).status_code == 302
            assert one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "judging"
            assert f"{n + 1} of 10 judges submitted" in c.get(f"{base}/results").get_data(as_text=True)
    page = c.get(f"{base}/results").get_data(as_text=True)
    assert "Every judge has submitted." in page and page.count('<i class="on"></i>') == 10
    check = c.get(f"{base}/publish").get_data(as_text=True)
    assert "(10 judges" in check and "pb-wide" in check
    assert all(f">{name.split(' ')[0]}<" in check for _, _, name in judges)          # a column for every judge
    p = ranking.panel(DB(), e)
    assert p["revealed"] and len(p["final"]) == 3 and all(len(v) == 10 for v in p["per"].values())
    c.post(f"{base}/publish", data={"csrf": token})
    assert one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "results"
