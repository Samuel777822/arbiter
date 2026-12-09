"""4 Dec (boss): the certificate design is set once and used for every participant's certificate.
- One upload takes a blank template or a finished certificate; with no AI key Arbiter asks for manual placement.
- The upload answers JSON for the progress-bar upload, so the page reloads at the editor.
- The layout (name, QR, award badge, erased areas) is saved once; the final check shows real people's certificates.
- Every member of a team gets their own certificate with the team's award.
- "We give our own certificates": results only, then Finish the hackathon; participants get the complimentary one only."""
import io
import json

from PIL import Image

from arbiter import cards
from tests.conftest import sign_in, without_judges
from tests.test_certificates_flow import design
from tests.test_engine import all_, one
from tests.test_judges import judged_event


def results_out(c, token, org, slug, awards=None):
    base = f"/org/{org['slug']}/e/{slug}"
    without_judges(c, token, base)
    c.post(f"{base}/results", data={"csrf": token, "do": "publish", **(awards or {})})
    c.post(f"{base}/publish", data={"csrf": token})
    return base


def test_the_layout_is_set_once_checked_on_real_people_and_every_member_gets_the_team_award(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    farm = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    prize = one("SELECT * FROM prizes WHERE event_id = ?", (farm["event_id"],))
    base = results_out(c, token, org, slug, {f"award_{farm['id']}": prize["id"]})

    r = c.post(f"{base}/certificates", data={"csrf": token, "do": "upload", "template": design()},
               content_type="multipart/form-data", headers={"X-CD-Upload": "1"})
    assert r.is_json and r.get_json()["next"] == f"{base}/certificates"            # the progress-bar upload: JSON, not a redirect
    page = c.get(f"{base}/certificates").get_data(as_text=True)                    # Arbiter read it: a finished certificate
    assert "This looks like a finished certificate" in page and "place badge, sample name" in page
    assert 'id="cd-stage"' in page and 'name="cd-tool" value="erase"' in page
    read = json.loads(one("SELECT settings FROM events WHERE id = ?", (farm["event_id"],))["settings"])["cert"]
    assert (read["suggested_kind"], read["award_mode"], read["qr_x"], len(read["erase"])) == ("finished", "badge", 68, 3)
    assert one("SELECT * FROM agent_runs WHERE step = 'cert_design'")                  # charged to the event, like every call

    boxes = json.dumps([{"x0": 10, "y0": 10, "x1": 30, "y1": 20, "what": "sample name"}, {"x0": 90, "y0": 0, "x1": 80, "y1": 5}])
    c.post(f"{base}/certificates", data={"csrf": token, "do": "layout", "name_x": "40", "name_y": "45", "name_size": "6",
                                         "colour": "#112233", "font": "serif", "award_mode": "badge", "award_x": "15",
                                         "award_y": "50", "award_size": "14", "qr_x": "88", "qr_y": "80", "qr_size": "9",
                                         "erase": boxes})
    cert = json.loads(one("SELECT settings FROM events WHERE id = ?", (farm["event_id"],))["settings"])["cert"]
    assert (cert["name_x"], cert["qr_x"], cert["qr_y"], cert["award_mode"], cert["font"]) == (40, 88, 80, "badge", "serif")
    assert len(cert["erase"]) == 2 and all(b["x0"] < b["x1"] and b["c"].startswith("#") for b in cert["erase"])   # fill colour saved once
    assert cert["erase"][0]["c"].lower() == "#faf0e1"                              # the design's own background colour

    page = c.get(f"{base}/certificates").get_data(as_text=True)                    # the final check: real people
    assert "Final check" in page and "one from each award" in page and prize["name"] in page
    lead = one("SELECT u.* FROM users u JOIN team_members m ON m.user_id = u.id WHERE m.team_id = ? LIMIT 1", (farm["id"],))
    assert f"preview.png?u={lead['id']}" in page
    shot = c.get(f"{base}/certificates/preview.png?u={lead['id']}&v=1")
    assert shot.mimetype == "image/png" and "max-age=86400" in shot.headers.get("Cache-Control", "")

    # a second member joins FarmAssist: both get their own certificate with the team's award
    mate = app.test_client()
    mtoken = sign_in(mate, "mate@college.edu", "Meera Nair")
    from arbiter.db import DB
    d = DB()
    try:
        d.insert("team_members", {"team_id": farm["id"], "user_id": one("SELECT id FROM users WHERE email = 'mate@college.edu'")["id"],
                                  "role": "member", "joined_at": "2026-12-05T10:00:00"})
        d.commit()
    finally:
        d.close()
    c.post(f"{base}/certificates", data={"csrf": token, "do": "publish_certs"})
    mine = all_("SELECT * FROM certificates WHERE team_id = ? AND kind = 'official'", (farm["id"],))
    assert len(mine) == 2 and {m["name"] for m in mine} >= {"Meera Nair"} and all(prize["name"] in m["award"] for m in mine)
    team_page = c.get(f"{base}/certificates/t/{farm['slug']}").get_data(as_text=True)
    assert "Meera Nair" in team_page and all(m["code"] in team_page for m in mine)
    assert c.post(f"{base}/certificates", data={"csrf": token, "do": "layout", "name_x": "10"}).status_code in (302, 400)


def test_the_judges_page_lists_every_team_and_opens_each_members_certificate(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    base = results_out(c, token, org, slug)
    assert judge.get(f"/judge/{slug}/certificates/t/x").status_code == 404           # nothing published yet
    judge.post(f"/judge/{slug}/certificates", data={"csrf": jtoken, "do": "upload", "template": design()},
               content_type="multipart/form-data")
    judge.post(f"/judge/{slug}/certificates", data={"csrf": jtoken, "do": "publish"})
    page = judge.get(f"/judge/{slug}/certificates").get_data(as_text=True)
    farm = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    assert "The published certificates" in page and f"/judge/{slug}/certificates/t/{farm['slug']}" in page
    assert 'value="upload"' not in page                                              # published: the design is locked
    code = one("SELECT code FROM certificates WHERE team_id = ? AND kind = 'official'", (farm["id"],))["code"]
    assert code in judge.get(f"/judge/{slug}/certificates/t/{farm['slug']}").get_data(as_text=True)
    assert judge.get(f"/judge/{slug}/certificates/{code}.pdf").mimetype == "application/pdf"
    assert judge.post(f"/judge/{slug}/certificates", data={"csrf": jtoken, "do": "layout"}).status_code == 400
    assert judge.post(f"/judge/{slug}/certificates", data={"csrf": jtoken, "do": "nonsense"}).status_code == 400
    outsider = app.test_client()
    sign_in(outsider, "someone@else.org")
    assert outsider.get(f"/judge/{slug}/certificates/t/{farm['slug']}").status_code in (403, 404)


def test_we_give_our_own_certificates_finishes_with_only_the_complimentary_one(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    base = f"/org/{org['slug']}/e/{slug}"
    c.post(f"{base}/certificates", data={"csrf": token, "do": "own", "on": "1"})    # chosen before the results: fine
    page = c.get(f"{base}/certificates").get_data(as_text=True)
    assert "We give our own certificates" in page and 'id="cd-upload"' not in page  # no design needed
    refused = c.post(f"{base}/certificates", data={"csrf": token, "do": "finish"}, follow_redirects=True).get_data(as_text=True)
    assert "Publish the results first." in refused
    results_out(c, token, org, slug)
    assert 'value="finish"' in c.get(f"{base}/certificates").get_data(as_text=True)
    no = c.post(f"{base}/certificates", data={"csrf": token, "do": "publish_certs"}, follow_redirects=True).get_data(as_text=True)
    assert "give your own certificates" in no and not all_("SELECT * FROM certificates WHERE kind = 'official'")

    judge.post(f"/judge/{slug}/certificates", data={"csrf": jtoken, "do": "finish"})   # a judge can do the last step too
    event = one("SELECT * FROM events WHERE slug = ?", (slug,))
    assert event["status"] == "closed" and not all_("SELECT * FROM certificates WHERE kind = 'official'")
    told = all_("SELECT * FROM outbox WHERE kind = 'hackathon_finished'")
    assert told and "ritika@judges.org" in {m["to_email"] for m in told} and "Arbiter made none" in told[0]["body"]
    assert "The hackathon is over" in c.get(f"{base}/certificates").get_data(as_text=True)
    again = c.post(f"{base}/certificates", data={"csrf": token, "do": "own", "on": "0"}, follow_redirects=True).get_data(as_text=True)
    assert "can no longer change" in again

    lead = app.test_client()
    sign_in(lead, "lead0@college.edu")
    results = lead.get(f"/e/{slug}/team/results").get_data(as_text=True)
    assert "who give it to you directly" in results and "complimentary.pdf" in results
    assert lead.get(f"/e/{slug}/team/complimentary.pdf").mimetype == "application/pdf"


def test_a_finished_certificate_is_cleaned_by_the_layout():
    """The REVHACK case: a sample name printed on the design is filled with the colour around it, then the real name goes on."""
    im = Image.new("RGB", (1000, 700), (250, 240, 225))
    for x in range(300, 700):
        for y in range(300, 340):
            im.putpixel((x, y), (20, 20, 20))                                       # "Abhay Samuel H", printed
    buf = io.BytesIO()
    im.save(buf, "PNG")
    box = {"x0": 28, "y0": 41, "x1": 72, "y1": 50}
    clean = cards.template_base(buf.getvalue(), {"erase": [dict(box, c=cards.erase_colour(im, cards._box_px(box, 1000, 700)))]})
    assert clean.getpixel((500, 320))[:3] == (250, 240, 225)


def test_no_participants_means_no_publishing_and_says_why(app, monkeypatch):
    """4 Dec (boss): teams added by their repo link have no members, so "0 issued · every participant notified" was wrong."""
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    from arbiter.db import DB
    d = DB()
    try:
        d.run("DELETE FROM team_members")
        d.commit()
    finally:
        d.close()
    base = results_out(c, token, org, slug)
    c.post(f"{base}/certificates", data={"csrf": token, "do": "upload", "template": design()}, content_type="multipart/form-data")
    page = c.get(f"{base}/certificates").get_data(as_text=True)
    assert "No participants to make certificates for yet" in page and 'value="publish_certs"' not in page
    no = c.post(f"{base}/certificates", data={"csrf": token, "do": "publish_certs"}, follow_redirects=True).get_data(as_text=True)
    assert "No participant has joined a team yet" in no
    assert one("SELECT status FROM events WHERE slug = ?", (slug,))["status"] == "results"     # not closed by an empty publish
    d = DB()                                        # a hackathon published that way before this fix: say plainly none were issued
    try:
        row = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
        conf = json.loads(row["settings"] or "{}")
        conf["cert"] = {**conf.get("cert", {}), "published_at": "2026-12-04T10:00:00+00:00"}
        d.run("UPDATE events SET settings = ?, status = 'closed' WHERE id = ?", (json.dumps(conf), row["id"]))
        d.commit()
    finally:
        d.close()
    for page in (c.get(f"{base}/certificates"), judge.get(f"/judge/{slug}/certificates")):
        text = page.get_data(as_text=True)
        assert "Certificates published, none issued yet" in text and "0 official certificates" not in text
