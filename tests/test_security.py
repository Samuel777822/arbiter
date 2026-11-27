"""27 Nov security review: who may open what (an access matrix), rate limits, the redirect after sign-in, headers, screenshots."""
import io

from arbiter import files
from arbiter.views.public import safe_next
from tests.conftest import sign_in
from tests.test_engine import one
from tests.test_judges import judged_event


def protected_urls(slug, org_slug, team):
    return [f"/judge/{slug}", f"/judge/{slug}/t/{team['slug']}", f"/judge/{slug}/compare", f"/judge/{slug}/flags",
            f"/judge/{slug}/teams", f"/progress/{slug}/live", f"/screens/{team['id']}/desktop",
            f"/org/{org_slug}", f"/org/{org_slug}/e/{slug}/teams", f"/org/{org_slug}/e/{slug}/results",
            f"/org/{org_slug}/e/{slug}/setup", f"/org/{org_slug}/e/{slug}/export.csv", f"/org/{org_slug}/judges",
            "/founders", "/founders/events", "/founders/health", "/founders/outbox", f"/founders/teams/{team['id']}/story"]


def test_only_the_right_people_open_each_page(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    team = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    urls = protected_urls(slug, org["slug"], team)
    signed_out = app.test_client()
    for url in urls:                                                     # signed out: always to the sign-in page
        r = signed_out.get(url)
        assert r.status_code == 302 and "/login" in r.headers["Location"], url
    stranger = app.test_client()
    sign_in(stranger, "nobody@elsewhere.org")
    other_lead = app.test_client()
    sign_in(other_lead, "lead1@college.edu")                            # a student of this very hackathon (another team)
    for who in (stranger, other_lead):
        for url in urls:
            assert who.get(url).status_code == 404, url                  # never shown, never hinted at
    assert stranger.get(f"/e/{slug}/team").status_code == 302           # no team: sent to the code page, sees nothing
    assert judge.get(f"/org/{org['slug']}/e/{slug}/teams").status_code == 404          # a judge is not an organizer
    assert judge.get("/founders").status_code == 404
    assert judge.get(f"/judge/{slug}").status_code == 200
    assert other_lead.post(f"/judge/{slug}/t/{team['slug']}/score", data={"csrf": "x"}).status_code == 403   # no csrf, no score


def test_code_guessing_is_slowed_down(app):
    s = app.test_client()
    token = sign_in(s, "guesser@college.edu")
    codes = [s.post("/join", data={"csrf": token, "code": f"WRONG{i:03d}"}).status_code for i in range(21)]
    assert codes[:20] == [302] * 20 and codes[20] == 429
    assert "Please wait a few minutes" in s.post("/join", data={"csrf": token, "code": "X"}).get_data(as_text=True)


def test_the_redirect_after_sign_in_stays_on_this_site():
    for bad in ("https://evil.com", "//evil.com", "/\\evil.com", "\\\\evil.com", "/\tevil", "javascript:alert(1)", ""):
        assert safe_next(bad) == "/home", bad
    assert safe_next("/judge/x?y=1") == "/judge/x?y=1"


def test_every_page_sends_the_security_headers(client):
    r = client.get("/")
    csp = r.headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in csp and "object-src 'none'" in csp and "form-action 'self'" in csp
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["X-Content-Type-Options"] == "nosniff"


def test_screenshots_are_stored_small():
    from PIL import Image
    im = Image.merge("RGB", [Image.effect_noise((1366, 900), 40 + 10 * i) for i in range(3)])     # photo-like, as real sites are
    buf = io.BytesIO()
    im.save(buf, "PNG")
    data, mime = files.shrink_screenshot(buf.getvalue())
    assert mime == "image/jpeg" and files.image_mime(data) == "image/jpeg" and len(data) < len(buf.getvalue())
    assert files.shrink_screenshot(b"not an image") == (b"not an image", "image/png")


def test_founders_find_an_email_send_themselves_a_copy_and_send_again(app):
    from arbiter import mail
    from arbiter.db import DB
    d = DB()
    first = mail.send(d, "navina@college.edu", "Your judging room for CodeFest", "Hello Navina Chandra, your room is ready.", kind="judge_assigned")
    d.commit()
    d.close()
    founder = app.test_client()
    token = sign_in(founder, "founder@arbiter.test")
    page = founder.get("/founders/outbox?q=navina").get_data(as_text=True)
    assert "Your judging room for CodeFest" in page and "Send me a test copy" in page and "Send again to navina@college.edu" in page
    founder.post(f"/founders/outbox/{first['id']}/copy", data={"csrf": token})
    copy = one("SELECT * FROM outbox WHERE to_email = 'founder@arbiter.test' AND subject LIKE '[Test copy]%'")
    assert copy and "The original went to navina@college.edu" in copy["body"] and "Hello Navina Chandra" in copy["body"]
    founder.post(f"/founders/outbox/{first['id']}/resend", data={"csrf": token})
    assert len([m for m in DB().all("SELECT * FROM outbox WHERE to_email = 'navina@college.edu'")]) == 2
    founder.post("/founders/outbox/test", data={"csrf": token})
    assert one("SELECT * FROM outbox WHERE kind = 'test' AND subject = 'Arbiter test email'")
    stranger = app.test_client()
    stoken = sign_in(stranger, "nobody@x.org")
    assert stranger.post(f"/founders/outbox/{first['id']}/resend", data={"csrf": stoken}).status_code == 404


def test_founders_ask_brevo_what_happened_to_an_email(app, monkeypatch):
    from arbiter import mail
    monkeypatch.setattr(mail, "brevo_events", lambda email, days=7: {"events": [
        {"when": "2026-11-27 16:19:02", "subject": "Your room", "event": "blocked", "what": mail.EVENT_WORDS["blocked"], "reason": "hard bounce before"}]})
    founder = app.test_client()
    sign_in(founder, "founder@arbiter.test")
    page = founder.get("/founders/outbox/track?email=naveena@x.com").get_data(as_text=True)
    assert "Blocked by Brevo" in page and "hard bounce before" in page
    stranger = app.test_client()
    sign_in(stranger, "nobody@x.org")
    assert stranger.get("/founders/outbox/track?email=naveena@x.com").status_code == 404


def test_founders_write_an_email_and_others_cannot(app):
    founder = app.test_client()
    token = sign_in(founder, "founder@arbiter.test")
    founder.post("/founders/outbox/write", data={"csrf": token, "to": "Mate@Example.com", "subject": "Check Arbiter", "body": "Hi, have a look."})
    m = one("SELECT * FROM outbox WHERE kind = 'founder_note'")
    assert m["to_email"] == "mate@example.com" and m["subject"] == "Check Arbiter" and m["body"] == "Hi, have a look."
    stranger = app.test_client()
    stoken = sign_in(stranger, "nobody@x.org")
    assert stranger.post("/founders/outbox/write", data={"csrf": stoken, "to": "a@b.co", "subject": "x", "body": "spam"}).status_code == 404
