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
    assert 'id="publish"' in room and "<b>1</b> still to score" in room and f'action="/judge/{slug}/publish"' not in room
    r = judge.post(f"/judge/{slug}/publish", data={"csrf": jtoken})
    assert r.status_code == 302 and one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "judging"
    assert order_names(e) == ["FarmAssist", "CampusCarbon", "MediQueue"]           # not every team scored: no reordering yet

    r = score(judge, jtoken, slug, teams["FarmAssist"], 3, go="next")              # the last team
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/judge/{slug}#publish")
    assert order_names(e) == ["MediQueue", "CampusCarbon", "FarmAssist"]           # the judge's scores decide
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "the judges&#39; scores" in room or "the judges' scores" in room
    assert f'action="/judge/{slug}/publish"' in room and "Publish results" in room and "Every team scored." in room
    assert "✓ <b>90</b>" in room                                                     # each row shows the judge's own score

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
    assert 'id="certificates"' in room and "Upload the certificate design first." in room and 'value="upload"' in room
    refused = judge.post(f"/judge/{slug}/certificates", data={"csrf": jtoken, "do": "publish"}, follow_redirects=True)
    assert "Upload your certificate design first" in refused.get_data(as_text=True)
    assert one("SELECT status FROM events WHERE id = ?", (e["id"],))["status"] == "results"
    judge.post(f"/judge/{slug}/certificates", data={"csrf": jtoken, "do": "upload", "template": design()},
               content_type="multipart/form-data")
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert f"/judge/{slug}/certificates/preview.png" in room and 'value="publish"' in room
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
    r = c.post(f"{base}/results", data={"csrf": token, "do": "publish"})              # organizers can publish too
    assert r.status_code == 302 and r.headers["Location"].endswith("/certificates#publish-certs")   # → the last step
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "Results published." in room and f"/judge/{slug}/certificates/preview.png" in room   # the design from setup, ready
    assert "Upload the certificate design first." not in room
    page = c.post(f"{base}/certificates", data={"csrf": token, "do": "publish_certs"}, follow_redirects=True).get_data(as_text=True)
    assert "The hackathon is over." in page and "Certificates published" in page
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    assert e["status"] == "closed" and all_("SELECT * FROM certificates WHERE event_id = ? AND kind = 'official'", (e["id"],))
