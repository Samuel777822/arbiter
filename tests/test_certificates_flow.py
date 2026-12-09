"""1 Dec (boss): the organizer's own certificate design → publish → every participant gets an official certificate with
their award; organizers and judges are told; the organizer sees and opens every certificate; anyone can verify by code
(or by the QR, which opens the same check page); old guessable codes are retired.
4 Dec (boss): certificates are their own, last step after the results: no design → upload one first → Publish certificates →
every participant emailed, the hackathon is over."""
import io

from PIL import Image

from arbiter.db import DB
from tests.conftest import without_judges
from tests.test_engine import all_, one
from tests.test_judges import judged_event


def design():
    buf = io.BytesIO()
    Image.new("RGB", (1600, 1131), (250, 240, 225)).save(buf, "PNG")
    return (io.BytesIO(buf.getvalue()), "cert.png")


def publish_with_certificates(c, token, org, slug, awards=None):
    """Results first, then the organizer's design, then Publish certificates (the last step)."""
    base = f"/org/{org['slug']}/e/{slug}"
    without_judges(c, token, base)
    c.post(f"{base}/results", data={"csrf": token, "do": "publish", **(awards or {})})
    c.post(f"{base}/publish", data={"csrf": token})                 # the final check: publish anyway
    c.post(f"{base}/certificates", data={"csrf": token, "do": "upload", "template": design()}, content_type="multipart/form-data")
    return c.post(f"{base}/certificates", data={"csrf": token, "do": "publish_certs"}, follow_redirects=True).get_data(as_text=True)


def test_publish_issues_official_certificates_tells_everyone_and_anyone_can_verify(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    base = f"/org/{org['slug']}/e/{slug}"
    farm = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    prize = one("SELECT * FROM prizes WHERE event_id = ?", (farm["event_id"],))
    without_judges(c, token, base)
    c.post(f"{base}/results", data={"csrf": token, "do": "publish", f"award_{farm['id']}": prize["id"]})
    c.post(f"{base}/publish", data={"csrf": token})                 # the final check: publish anyway
    assert not all_("SELECT * FROM certificates WHERE event_id = ? AND kind = 'official'", (farm["event_id"],))   # not with the results
    page = c.get(f"{base}/certificates").get_data(as_text=True)
    assert "Upload your certificate design first" in page and 'value="publish_certs"' not in page
    refused = c.post(f"{base}/certificates", data={"csrf": token, "do": "publish_certs"}, follow_redirects=True).get_data(as_text=True)
    assert "Upload your certificate design first" in refused and not all_("SELECT * FROM certificates WHERE kind = 'official'")
    c.post(f"{base}/certificates", data={"csrf": token, "do": "upload", "template": design()}, content_type="multipart/form-data")
    assert 'value="publish_certs"' in c.get(f"{base}/certificates").get_data(as_text=True)
    done = c.post(f"{base}/certificates", data={"csrf": token, "do": "publish_certs"}, follow_redirects=True).get_data(as_text=True)
    assert "has been emailed their results and their certificate" in done and "The hackathon is over." in done
    assert one("SELECT status FROM events WHERE id = ?", (farm["event_id"],))["status"] == "closed"
    lead_mail = all_("SELECT * FROM outbox WHERE kind = 'certificate'")
    assert lead_mail and all("/c/ARB-" in m["body"] and "/verify" in m["body"] for m in lead_mail)   # each participant: their code

    certs = all_("SELECT * FROM certificates WHERE event_id = ? AND kind = 'official'", (farm["event_id"],))
    assert certs and all(len(x["code"]) == 18 for x in certs)
    winner = next(x for x in certs if x["team_id"] == farm["id"])
    assert prize["name"] in winner["award"]                                         # the winner's award is on it

    told = all_("SELECT * FROM outbox WHERE kind = 'certificates_published'")
    assert any(f"{base}/certificates" in m["body"] and "/verify" in m["body"] for m in told)   # organizers: where to see them
    judges = {r["email"] for r in all_("SELECT email FROM event_judges WHERE event_id = ?", (farm["event_id"],))}
    assert judges and judges <= {m["to_email"] for m in told}                     # every judge is told too

    page = c.get(f"{base}/certificates").get_data(as_text=True)                    # 4 Dec: the organizer's list, team by team
    assert "The published certificates" in page and f"{base}/certificates/t/{farm['slug']}" in page
    team_page = c.get(f"{base}/certificates/t/{farm['slug']}").get_data(as_text=True)  # a team: every member's certificate
    assert winner["code"] in team_page and f"{winner['code']}.pdf" in team_page and prize["name"] in team_page
    small = c.get(f"{base}/certificates/{winner['code']}.png?w=600&v=x")
    assert small.mimetype == "image/jpeg" and "max-age=86400" in small.headers.get("Cache-Control", "")
    assert c.get(f"{base}/certificates/{winner['code']}.png").mimetype == "image/png"
    assert c.get(f"{base}/certificates/{winner['code']}.pdf").mimetype == "application/pdf"

    anyone = app.test_client()                                                      # verify by typing the code
    r = anyone.get(f"/verify?code={winner['code'].lower()}")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/c/{winner['code']}")
    check = anyone.get(f"/c/{winner['code']}").get_data(as_text=True)
    assert "This certificate is genuine." in check and winner["name"] in check
    assert anyone.get("/c/ARB-AAAA-BBBB-CCCC").status_code == 404
    assert "Take or upload a photo of the QR code" in anyone.get("/verify").get_data(as_text=True)


def test_an_old_short_code_is_renewed_and_no_longer_checks(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    base = f"/org/{org['slug']}/e/{slug}"
    publish_with_certificates(c, token, org, slug)
    row = one("SELECT * FROM certificates WHERE kind = 'official' LIMIT 1")
    d = DB()
    try:
        d.run("UPDATE certificates SET code = 'ARB-OLD1-CODE' WHERE code = ?", (row["code"],))
        d.commit()
    finally:
        d.close()
    assert app.test_client().get("/c/ARB-OLD1-CODE").status_code == 404            # 40-bit codes are not accepted any more
    c.get(f"{base}/certificates")                                                   # listing renews it
    assert len(one("SELECT code FROM certificates WHERE user_id = ? AND kind = 'official'", (row["user_id"],))["code"]) == 18
