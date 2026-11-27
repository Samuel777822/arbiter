"""27 Nov: a real website. Public pages with a top bar and footer, an account menu with Sign out on every signed-in page,
a contact form that reaches the founders, and drawings that are embossed into the page (no rectangle)."""
import re
from pathlib import Path

from PIL import Image

from arbiter.db import DB
from tests.conftest import csrf_of, sign_in

PUBLIC = ["/", "/how-it-works", "/pricing", "/about", "/contact", "/faq", "/privacy", "/terms", "/demo", "/login"]
ART = Path(__file__).resolve().parent.parent / "arbiter" / "static" / "art"


def test_every_public_page_has_the_top_bar_the_footer_and_a_drawing(client):
    for url in PUBLIC:
        page = client.get(url).get_data(as_text=True)
        assert 'class="site-head"' in page and 'class="site-foot"' in page, url
        for link in ("/how-it-works", "/pricing", "/about", "/contact", "/faq", "/privacy", "/terms", "/demo"):
            assert f'href="{link}"' in page, (url, link)
        assert 'class="page-art art-' in page, url
        assert 'class="side"' not in page, url                                   # no app sidebar on public pages
    assert "Sign in" in client.get("/").get_data(as_text=True)


def test_signed_in_pages_have_the_account_menu_with_sign_out_and_the_footer(client):
    sign_in(client, "student@college.edu", "Asha")
    page = client.get("/welcome").get_data(as_text=True)
    assert 'class="acct"' in page and "Sign out" in page and 'class="site-foot"' in page
    top = page.split('class="topbar"')[1].split("</div>\n    {%")[0]
    assert 'action="/logout"' in top                                           # sign out is at the top, not only in the side menu
    home = client.get("/").get_data(as_text=True)
    assert "Open Arbiter" in home and 'class="acct"' in home                   # the public pages know you're signed in


def test_sign_out_from_the_account_menu_works(client):
    token = sign_in(client, "student@college.edu")
    assert client.post("/logout", data={"csrf": token}).status_code == 302
    assert client.get("/welcome").status_code in (302, 401)


def test_the_contact_form_reaches_both_founders(app, client, monkeypatch):
    monkeypatch.setenv("FOUNDER_EMAILS", "one@arbiter.test,two@arbiter.test")
    token = csrf_of(client, "/contact")
    resp = client.post("/contact", data={"csrf": token, "topic": "host", "name": "Meera", "email": "meera@college.edu",
                                          "org": "RVCE", "teams": "120", "message": "We run a hackathon on 5 January."})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/contact?sent=1")
    d = DB()
    mails = d.all("SELECT * FROM outbox WHERE kind = 'contact' ORDER BY to_email")
    d.close()
    assert [m["to_email"] for m in mails] == ["one@arbiter.test", "two@arbiter.test"]
    assert "Host a hackathon" in mails[0]["subject"] and "meera@college.edu" in mails[0]["body"] and "120" in mails[0]["body"]
    assert "Thank you" in client.get("/contact?sent=1").get_data(as_text=True)


def test_the_contact_form_checks_its_fields_refuses_robots_and_limits_floods(app, client):
    token = csrf_of(client, "/contact")
    bad = client.post("/contact", data={"csrf": token, "name": "", "email": "not-an-email", "message": "hi"})
    assert bad.status_code == 400
    text = bad.get_data(as_text=True)
    assert "your name" in text and "email address" in text and "a message" in text
    good = {"csrf": token, "name": "A", "email": "a@b.co", "message": "A long enough message."}
    client.post("/contact", data={**good, "website": "http://spam"})          # the hidden field: silently ignored
    d = DB()
    assert d.value("SELECT COUNT(*) AS n FROM outbox WHERE kind = 'contact'") == 0
    for _ in range(5):
        client.post("/contact", data=good)
    sent = d.value("SELECT COUNT(*) AS n FROM outbox WHERE kind = 'contact'")
    assert client.post("/contact", data=good).status_code == 400              # the sixth in an hour is refused
    assert d.value("SELECT COUNT(*) AS n FROM outbox WHERE kind = 'contact'") == sent
    d.close()


def test_the_about_page_shows_both_founders_with_photos(client):
    page = client.get("/about").get_data(as_text=True)
    assert "Abhay Samuel H" in page and "Pranav V Rao" in page
    for photo in re.findall(r'src="(/static/people/[^"]+)"', page):
        assert client.get(photo).status_code == 200


def test_the_angels_are_carved_into_the_page_with_no_rectangle(app):
    """27 Nov: the two angels (redrawn as reliefs on a flat wall) keep only the carving; the wall itself is see-through, so
    the page's paper runs under them. The man looking up is gone."""
    for name in ("angel-relief", "guardian"):
        im = Image.open(ART / f"{name}.webp").convert("RGBA")
        a = im.getchannel("A")
        w, h = im.size
        edges = [a.getpixel((x, 0)) for x in range(0, w, 7)] + [a.getpixel((x, h - 1)) for x in range(0, w, 7)] +                 [a.getpixel((0, y)) for y in range(0, h, 7)] + [a.getpixel((w - 1, y)) for y in range(0, h, 7)]
        assert max(edges) == 0, name
        assert a.getpixel((40, h // 2)) == 0, name                                 # the empty wall shows the page
    assert not (ART / "herald.webp").exists()


def test_the_demo_page_plays_the_video_and_it_is_small(client):
    page = client.get("/demo").get_data(as_text=True)
    assert "<video" in page and "arbiter-demo.webm" in page and "poster.webp" in page
    video = Path(__file__).resolve().parent.parent / "arbiter" / "static" / "demo" / "arbiter-demo.webm"
    assert video.stat().st_size < 5_000_000                                     # loads quickly on a phone
    assert client.get("/static/demo/arbiter-demo.webm").status_code == 200
