"""28 Nov: the student journey on clear pages, the share card with QR, the public project page, feedback and certificates
(on the organizer's own design), and anyone checking a certificate by its code."""
import io

from PIL import Image

from arbiter import github, linkcheck
from arbiter.db import DB
from tests.conftest import sign_in
from tests.test_engine import one
from tests.test_teams import ready_event, student


def joined(app):
    c, token, org, slug, code = ready_event(app)
    lead, ltoken = student(app, "ananya@college.edu", "Ananya Rao")
    lead.post(f"/e/{slug}/join", data={"csrf": ltoken, "do": "create", "event_code": code, "name": "Team Lumen"})
    return c, token, org, slug, lead, ltoken


def test_the_overview_shows_every_step_and_the_next_one(app):
    c, token, org, slug, lead, ltoken = joined(app)
    page = lead.get(f"/e/{slug}/team").get_data(as_text=True)
    assert "Your next step" in page and "Add your project" in page and "Your hackathon, step by step" in page
    for step in ("Join the hackathon", "Build your team", "Submit before the deadline", "Share your project", "Judging",
                 "Results, feedback and certificates"):
        assert step in page, step
    for tab in ("/team/project", "/team/members", "/team/share", "/team/results"):
        assert f'href="/e/{slug}{tab}"' in page, tab
    lead.post(f"/e/{slug}/team", data={"csrf": ltoken, "project_name": "Lumen", "tagline": "Light for night classes",
                                      "repo_url": "https://github.com/ananya/lumen"})
    nxt = lambda: lead.get(f"/e/{slug}/team").get_data(as_text=True).split("Your next step")[1].split("</section>")[0]
    assert "Pay your team&#39;s fee" in nxt()                                        # teams pay: that comes next
    d = DB()
    d.run("UPDATE teams SET paid_status = 'paid' WHERE name = 'Team Lumen'")
    d.commit()
    d.close()
    assert "Submit before the deadline" in nxt()                                      # then submitting


def test_a_broken_link_is_told_at_once(app, monkeypatch):
    c, token, org, slug, lead, ltoken = joined(app)
    monkeypatch.setattr(linkcheck, "check_repo", lambda url: {"ok": False, "text": "We couldn't find this repository."})
    page = lead.post(f"/e/{slug}/team", data={"csrf": ltoken, "project_name": "Lumen", "repo_url": "https://github.com/ananya/nope"},
                     follow_redirects=True).get_data(as_text=True)
    assert "We couldn&#39;t find this repository." in page and 'class="lc-row bad"' in page
    assert "js-warn" in lead.get(f"/e/{slug}/team").get_data(as_text=True)


def test_the_link_check_never_visits_private_addresses(monkeypatch):
    import importlib
    real = importlib.reload(linkcheck)                       # the real checks, not the test stand-ins
    for url in ("http://localhost:8800/", "http://127.0.0.1/", "http://169.254.169.254/latest/meta-data/", "http://10.0.0.5/", "ftp://x.org"):
        r = real.check_live(url)
        assert r["ok"] is False, url
    monkeypatch.setattr(github, "repo_info", lambda o, r: (_ for _ in ()).throw(github.GitHubError("nf", 404)))
    assert "couldn't find" in real.check_repo("https://github.com/a/b")["text"]
    monkeypatch.setattr(github, "repo_info", lambda o, r: {"private": True})
    assert "private" in real.check_repo("https://github.com/a/b")["text"]
    assert real.check_repo("https://gitlab.com/a/b")["ok"] is False


def test_the_share_card_and_the_public_page(app):
    c, token, org, slug, lead, ltoken = joined(app)
    lead.post(f"/e/{slug}/team", data={"csrf": ltoken, "project_name": "Lumen", "tagline": "Light for night classes",
                                      "repo_url": "https://github.com/ananya/lumen"})
    share = lead.get(f"/e/{slug}/team/share").get_data(as_text=True)
    assert "Download the card" in share and "Make our page public" in share and f"/p/{slug}/team-lumen" in share
    r = lead.get(f"/e/{slug}/team/card.png")
    im = Image.open(io.BytesIO(r.data))
    assert r.mimetype == "image/png" and im.size == (1080, 1350)
    visitor = app.test_client()
    assert visitor.get(f"/p/{slug}/team-lumen").status_code == 404                     # private until the team turns it on
    assert lead.get(f"/p/{slug}/team-lumen").status_code == 200                        # the team can always preview it
    lead.post(f"/e/{slug}/team/public", data={"csrf": ltoken, "public": "1"})
    page = visitor.get(f"/p/{slug}/team-lumen").get_data(as_text=True)
    assert "Lumen" in page and "Light for night classes" in page and "ananya@college.edu" not in page
    stranger, stoken = student(app, "other@college.edu")
    assert stranger.get(f"/e/{slug}/team/card.png").status_code == 404


def test_after_results_teams_get_feedback_and_certificates_on_the_organizers_design(app):
    c, token, org, slug, lead, ltoken = joined(app)
    base = f"/org/{org['slug']}/e/{slug}/certificates"
    assert "Certificates and feedback" in c.get(base).get_data(as_text=True)
    buf = io.BytesIO()
    Image.new("RGB", (1600, 1131), (250, 240, 225)).save(buf, "PNG")
    c.post(base, data={"csrf": token, "do": "upload", "template": (io.BytesIO(buf.getvalue()), "cert.png")}, content_type="multipart/form-data")
    bad = c.post(base, data={"csrf": token, "do": "upload", "template": (io.BytesIO(b"not an image"), "cert.png")},
                 content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)
    assert "isn&#39;t an image" in bad
    c.post(base, data={"csrf": token, "do": "layout", "name_x": "50", "name_y": "42", "name_size": "6", "colour": "#6E2B2E",
                       "show_team": "1", "show_award": "1"})
    assert Image.open(io.BytesIO(c.get(base + "/preview.png").data)).size[0] <= 1400
    c.post(base, data={"csrf": token, "do": "turn", "enabled": "1"})
    c.post(base, data={"csrf": token, "do": "feedback", "enabled": "1"})
    team = one("SELECT * FROM teams WHERE name = 'Team Lumen'")
    assert "appear here after the judging" in lead.get(f"/e/{slug}/team/results").get_data(as_text=True)
    assert lead.get(f"/e/{slug}/team/certificate.pdf").status_code == 404            # not before the results
    d = DB()
    from arbiter import engine
    engine.put_facts(d, team["id"], "story", {"strengths": ["It works on a phone."], "concerns": ["Add tests."], "one_line": "x"})
    prize = d.one("SELECT * FROM prizes WHERE event_id = ?", (team["event_id"],))
    d.insert("awards", {"event_id": team["event_id"], "team_id": team["id"], "prize_id": prize["id"], "label": "Winners", "created_at": "2026-12-07"})
    d.run("UPDATE events SET status = 'results' WHERE id = ?", (team["event_id"],))
    d.commit()
    d.close()
    assert lead.get(f"/e/{slug}/team/certificate.pdf").status_code == 404            # 4 Dec: not until the certificates are published
    c.post(base, data={"csrf": token, "do": "publish_certs"})                        # the last step, on the uploaded design
    page = lead.get(f"/e/{slug}/team/results").get_data(as_text=True)
    assert "Your award" in page and "Winners" in page and "It works on a phone." in page and "Add tests." in page
    assert "Download PDF" in page
    r = lead.get(f"/e/{slug}/team/certificate.pdf")
    assert r.mimetype == "application/pdf" and r.data[:4] == b"%PDF"
    cert = one("SELECT * FROM certificates WHERE team_id = ?", (team["id"],))
    assert cert["name"] == "Ananya Rao" and cert["award"] == "Winners"
    check = app.test_client().get(f"/c/{cert['code']}").get_data(as_text=True)
    assert "This certificate is genuine." in check and "Ananya Rao" in check and "Winners" in check
    assert app.test_client().get("/c/ARB-FAKE-0000").status_code == 404
    other = app.test_client()
    sign_in(other, "nobody@x.org")
    assert other.get(base).status_code == 404


def test_organizers_create_every_certificate_and_email_results_and_everyone_gets_a_complimentary_one(app):
    c, token, org, slug, lead, ltoken = joined(app)
    base = f"/org/{org['slug']}/e/{slug}/certificates"
    c.post(base, data={"csrf": token, "do": "turn", "enabled": "1"})
    team = one("SELECT * FROM teams WHERE name = 'Team Lumen'")
    assert lead.get(f"/e/{slug}/team/complimentary.pdf").status_code == 404           # only after the results
    d = DB()
    d.run("UPDATE events SET status = 'results' WHERE id = ?", (team["event_id"],))
    d.commit()
    d.close()
    page = c.get(base).get_data(as_text=True)
    assert "Upload your certificate design first" in page and "Email every participant their results" in page   # 4 Dec: design first
    buf = io.BytesIO()
    Image.new("RGB", (1600, 1131), (250, 240, 225)).save(buf, "PNG")
    c.post(base, data={"csrf": token, "do": "upload", "template": (io.BytesIO(buf.getvalue()), "cert.png")}, content_type="multipart/form-data")
    assert "Publish certificates for 1 participant" in c.get(base).get_data(as_text=True)
    c.post(base, data={"csrf": token, "do": "email_results"})
    c.post(base, data={"csrf": token, "do": "publish_certs"})
    assert one("SELECT COUNT(*) AS n FROM certificates WHERE kind = 'official'")["n"] == 1
    c.post(base, data={"csrf": token, "do": "email_results"})                                  # never twice
    mails = DB().all("SELECT * FROM outbox WHERE kind = 'results'")
    assert len(mails) == 1 and mails[0]["to_email"] == "ananya@college.edu" and f"/e/{slug}/team/results" in mails[0]["body"]
    results = lead.get(f"/e/{slug}/team/results").get_data(as_text=True)
    assert "Official · from your organizers" in results and "not your official certificate" in results
    r = lead.get(f"/e/{slug}/team/complimentary.pdf")
    assert r.data[:4] == b"%PDF" and r.headers["ETag"] and "private" in r.headers["Cache-Control"]
    again = lead.get(f"/e/{slug}/team/complimentary.pdf", headers={"If-None-Match": r.headers["ETag"]})
    assert again.status_code == 304 and again.data == b""          # 11 Dec: opened again, nothing is drawn
    assert lead.get(f"/e/{slug}/team/certificate.pdf", headers={"If-None-Match": r.headers["ETag"]}).status_code == 200
    comp = one("SELECT * FROM certificates WHERE kind = 'complimentary'")
    check = app.test_client().get(f"/c/{comp['code']}").get_data(as_text=True)
    assert "complimentary" in check and "not the official certificate" in check
