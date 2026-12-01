"""27 Nov: a real website. Public pages with a top bar and footer, an account menu with Sign out on every signed-in page,
a contact form that reaches the founders, and drawings that are embossed into the page (no rectangle)."""
import re
from pathlib import Path

from PIL import Image

from arbiter.db import DB
from tests.conftest import csrf_of, sign_in

PUBLIC = ["/arbiter", "/how-it-works", "/pricing", "/about", "/contact", "/faq", "/privacy", "/terms", "/demo", "/login"]
ART = Path(__file__).resolve().parent.parent / "arbiter" / "static" / "art"


def test_every_public_page_has_the_top_bar_the_footer_and_a_drawing(client):
    for url in PUBLIC:
        page = client.get(url).get_data(as_text=True)
        assert 'class="site-head"' in page and 'class="site-foot"' in page, url
        for link in ("/how-it-works", "/pricing", "/about", "/contact", "/faq", "/privacy", "/terms", "/demo"):
            assert f'href="{link}"' in page, (url, link)
        assert 'class="mark' in page and "art/emblem.webp" not in page and "arbiter-relief" not in page, url   # 30 Nov: mark B, no old drawings
        assert 'class="side"' not in page, url                                   # no app sidebar on public pages
    assert "Sign in" in client.get("/arbiter").get_data(as_text=True)


def test_signed_in_pages_have_the_account_menu_with_sign_out_and_the_footer(client):
    sign_in(client, "student@college.edu", "Asha")
    page = client.get("/welcome").get_data(as_text=True)
    assert 'class="acct"' in page and "Sign out" in page and 'class="site-foot"' in page
    top = page.split('class="topbar"')[1].split("</div>\n    {%")[0]
    assert 'action="/logout"' in top                                           # sign out is at the top, not only in the side menu
    home = client.get("/arbiter").get_data(as_text=True)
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


def test_only_the_three_drawings_and_the_two_sea_sculptures_remain(app):
    """28 Nov: back to cream. No women; the emblem, the sword and the wings as sepia engravings; the carved sea backgrounds."""
    for name in ("angel-relief", "guardian", "herald", "ocean", "arbiter-ocean"):
        assert not (ART / f"{name}.webp").exists(), name
    for name in ("emblem", "seal", "wing"):
        im = Image.open(ART / f"{name}.webp").convert("RGBA")
        assert im.getchannel("A").getpixel((2, 2)) == 0, name                       # the paper is see-through
    for name in ("paper-waves", "arbiter-relief"):
        assert (ART / f"{name}.webp").stat().st_size < 150_000, name
    assert (ART.parent / "fonts" / "TechGatesDisplay.woff2").exists()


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
    home = client.get("/arbiter").get_data(as_text=True)
    assert 'by <img class="tg-word tg-ink"' in home and 'href="#w-arbiter"' in home and "googleapis" not in home   # own wordmark, self-hosted fonts
    css = (ART.parent / "arbiter.css").read_text(encoding="utf-8")
    assert '--sans:"Space Grotesk"' in css and '--serif:"Newsreader"' in css and "@layer tokens" in css and "!important" not in re.sub(r"/\*.*?\*/", "", css, flags=re.S)   # 30 Nov v2: no !important rules
    assert "TechGatesDisplay.woff2" in css and "--b1:#ff2d4a" in css and 'href="#w-arbiter"' in page                  # Crimson; TechGates untouched
    assert "#7a2414" in (ART / "techgates-lockup.svg").read_text(encoding="utf-8")       # the logo in its ink colour, on cream


def test_robots_and_sitemap_list_only_the_public_pages(client):
    robots = client.get("/robots.txt").get_data(as_text=True)
    assert "Disallow: /judge/" in robots and "Disallow: /org/" in robots and "Sitemap:" in robots
    sitemap = client.get("/sitemap.xml").get_data(as_text=True)
    assert "/pricing</loc>" in sitemap and "/judge" not in sitemap


def test_the_techgates_portal_is_home_and_arbiter_is_its_big_gate(client):
    """29 Nov: / is the TechGates portal. Arbiter is the large gate in the middle; Incident Agent and GateHub sit below it."""
    page = client.get("/").get_data(as_text=True)
    assert 'class="tgp-gate" href="/arbiter"' in page and "Running or joining a hackathon?" in page and "Enter Arbiter" in page
    assert "Taking part?" in page and "Organizing one?" in page and "Judging?" in page             # nobody wonders which way is theirs
    assert "Pranav V Rao" in page and "Abhay Samuel H" in page and "About TechGates" in page
    assert "Other TechGates services." in page and "https://incidentagent.agentdaemon.xyz" in page and "samuel777822.github.io/GateHub" in page
    assert page.index("Enter Arbiter") < page.index("Incident Agent</b>") < page.index("GATE HUB</b>")
    # 1 Dec (boss): the pasted-in logos looked "copy pasted"; each small gate now has a lit core drawn like Arbiter's
    assert 'href="#i-pulse"' in page and 'href="#i-cap"' in page and "agentdaemon-crest.webp" not in page
    assert 'class="wordmark tp-arb-word" viewBox="0 0 ' in page                  # the wordmark is drawn whole, never cut at the top
    assert "prefers-reduced-motion" in client.get("/static/arbiter.css").get_data(as_text=True)
    assert "Every project, read." in client.get("/arbiter").get_data(as_text=True)
    assert "<loc>" in client.get("/sitemap.xml").get_data(as_text=True) and "/arbiter</loc>" in client.get("/sitemap.xml").get_data(as_text=True)


def test_the_design_system_page_is_only_on_this_laptop(client):
    """30 Nov: /design shows the design system and the brand drafts (mark B1-B3, three typeface drafts). Never on the real site."""
    page = client.get("/design", base_url="http://localhost")
    if page.status_code == 200:                                   # the test sign-in (and /design) needs ARBITER_DEV_LOGIN=1
        text = page.get_data(as_text=True)
        assert "AD beam" in text and "AD verdict" in text and "AD ledger" in text and "#m-b1" in text and "#m-b3" in text
    assert client.get("/design", base_url="http://arbiter.agentdaemon.xyz").status_code == 404


def test_emails_have_a_branded_html_version_that_is_escaped():
    """30 Nov (Phase 8): every email also goes out as HTML in Arbiter's look; the plain text stays the message."""
    from arbiter import mail
    h = mail.html_of("Your judging room is ready", "Hello,\n\nIt is ready:\n\nhttps://arbiter.agentdaemon.xyz/judge/x\n\n<script>alert(1)</script>")
    assert "Open in Arbiter" in h and 'href="https://arbiter.agentdaemon.xyz/judge/x"' in h and "ARBITER" in h
    assert "<script>" not in h and "&lt;script&gt;" in h
