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
        assert 'class="bg-arbiter"' in page and 'class="rain"' in page, url    # 28 Nov: the Arbiter in the waves, light rain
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


def test_only_the_three_white_drawings_and_the_two_oceans_remain(app):
    """28 Nov: no angels. The emblem, the sword and the wings are white ink with see-through paper; the two ocean backgrounds
    are small; the custom heading font is ours and small."""
    for name in ("angel-relief", "guardian", "herald"):
        assert not (ART / f"{name}.webp").exists(), name
    for name in ("emblem", "seal", "wing"):
        im = Image.open(ART / f"{name}.webp").convert("RGBA")
        r, g, b, a = im.getpixel((im.width // 2, im.height // 2))
        assert a == 0 or (r > 200 and g > 200 and b > 200), name                    # white where it is drawn
        assert im.getchannel("A").getpixel((2, 2)) == 0, name                       # the paper is see-through
    for name in ("ocean", "arbiter-ocean"):
        assert (ART / f"{name}.webp").stat().st_size < 150_000, name
    font = ART.parent / "fonts" / "ArbiterDisplay.woff2"
    assert font.stat().st_size < 60_000 and (ART.parent / "fonts" / "OFL.txt").exists()


def test_the_demo_page_plays_the_video_and_it_is_small(client):
    page = client.get("/demo").get_data(as_text=True)
    assert "<video" in page and "arbiter-demo.webm" in page and "poster.webp" in page
    video = Path(__file__).resolve().parent.parent / "arbiter" / "static" / "demo" / "arbiter-demo.webm"
    assert video.stat().st_size < 5_000_000                                     # loads quickly on a phone
    assert client.get("/static/demo/arbiter-demo.webm").status_code == 200


def test_arbiter_is_by_techgates_with_its_founders_and_readable_fonts(client):
    """28 Nov: Arbiter by TechGates (part of Agent Daemon); founders as on GateHub's About page; the book serif for reading."""
    page = client.get("/about").get_data(as_text=True)
    assert "techgates-lockup.svg" in page and 'made by <img class="tg-word"' in page              # TechGates in its own lettering
    for text in ("Co-founder &amp; CEO", "Co-founder &amp; CTO", "Cyclist", "mixed martial arts", "people/pranav.webp"):
        assert text in page, text
    home = client.get("/").get_data(as_text=True)
    assert 'by <img class="tg-word"' in home and "arbiter-word-gold.svg" in home and "Literata" in home
    css = (ART.parent / "arbiter.css").read_text(encoding="utf-8")
    assert '--serif:"Literata"' in css and "h1{font-family:var(--display)" in css and "h3{font-family:var(--serif)" in css
    assert "TechGatesDisplay.woff2" in home and "--wine:#E3C48E" in css                 # TechGates' own capitals; gold accent
    assert "#d7a35e" in (ART / "techgates-lockup.svg").read_text(encoding="utf-8")       # the logo in its own gold
