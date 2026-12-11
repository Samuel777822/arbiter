"""The public website around the product: how it works, pricing, about the founders, contact, questions, privacy, terms and
the demo. Like Agent Daemon's site, but for hackathons."""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from flask import abort, flash, g, redirect, render_template, request, session

from .. import auth, mail, quote

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$")
TOPICS = {"host": "Host a hackathon with Arbiter", "judge": "I'm a judge", "student": "I'm a student in a hackathon",
          "question": "A question", "other": "Something else"}
CONTACT_LIMIT, CONTACT_WINDOW = 5, 3600          # at most 5 messages an hour from one browser
DEMO_VIDEO = Path(__file__).resolve().parent.parent / "static" / "demo" / "arbiter-demo.webm"

FOUNDERS = [       # 28 Nov: as on TechGates' GateHub About page, with what each does on Arbiter
    {"name": "Pranav V Rao", "role": "Co-founder & CEO", "photo": "people/pranav.webp",
     "lines": ["AI & ML engineering student", "Cyclist", "Interested in military and defence technology"],
     "bio": ["Pranav designs Arbiter's system architecture and the backend that powers it: the AI workers, the infrastructure "
             "and deployment, and connecting every part so it runs as one reliable system, from the first commit a team pushes "
             "to the judges' final decision."],
     "links": [("GitHub", "https://github.com/pranavvrao1-ai"), ("LinkedIn", "https://www.linkedin.com/in/pranav-v-rao-061040393/")]},
    {"name": "Abhay Samuel H", "role": "Co-founder & CTO", "photo": "people/abhay.webp",
     "lines": ["Computer Science engineering student at BMS College of Engineering, Bengaluru", "Trains in mixed martial arts (MMA)",
               "Complementarian Christian and a keen student of theology alongside engineering"],
     "bio": ["Abhay builds the core of Arbiter and owns its testing and quality: every flow is covered by automated tests that "
             "run end to end before anything reaches you."],
     "links": [("GitHub", "https://github.com/Samuel777822")]},
]



def founder_emails() -> list[str]:
    return [e.strip().lower() for e in os.getenv("FOUNDER_EMAILS", "").split(",") if e.strip()]


def register(app):
    def page(name, **ctx):
        auth.load_user()
        return render_template(f"site/{name}.html", **ctx)

    PUBLIC_PAGES = ("/", "/how-it-works", "/pricing", "/about", "/faq", "/demo", "/contact", "/privacy", "/terms")

    @app.get("/robots.txt")
    def robots():
        """Search engines may read the public pages; everything behind a sign-in stays out."""
        lines = ["User-agent: *", "Allow: /", "Disallow: /org/", "Disallow: /judge/", "Disallow: /founders/", "Disallow: /progress/",
                 "Disallow: /e/", "Disallow: /files/", "Disallow: /screens/", f"Sitemap: {mail.base_url()}/sitemap.xml"]
        return "\n".join(lines) + "\n", 200, {"Content-Type": "text/plain; charset=utf-8"}

    @app.get("/favicon.ico")
    def favicon():
        """11 Dec (audit BUG-024): browsers and bots ask for /favicon.ico by habit; send them to Arbiter's mark."""
        return redirect("/static/art/mark.svg?v=1", code=301)

    @app.get("/sitemap.xml")
    def sitemap():
        base = mail.base_url()
        urls = "".join(f"<url><loc>{base}{path}</loc></url>" for path in PUBLIC_PAGES)
        body = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
        return body, 200, {"Content-Type": "application/xml; charset=utf-8"}

    @app.get("/design")
    def design_page():
        """The design system and the brand drafts to choose from. Only on this laptop (like the test sign-in), never on the real site."""
        if not auth.dev_login_allowed():
            abort(404)
        return page("design")

    @app.get("/how-it-works")
    def how_it_works():
        return page("how")

    @app.get("/pricing")
    def pricing():
        return page("pricing", costs=quote.COSTS)

    @app.get("/about")
    def about():
        return page("about", founders=FOUNDERS)

    @app.get("/faq")
    def faq():
        return page("faq")

    @app.get("/privacy")
    def privacy():
        return page("privacy")

    @app.get("/terms")
    def terms():
        return page("terms")

    @app.get("/demo")
    def demo():
        return page("demo", has_video=DEMO_VIDEO.is_file())

    @app.get("/contact")
    def contact():
        topic = request.args.get("topic", "")
        me = auth.load_user()
        return page("contact", topics=TOPICS, topic=topic if topic in TOPICS else "", form={"email": me["email"] if me else "",
                                                                                          "name": (me or {}).get("name", "")})

    @app.post("/contact")
    def contact_send():
        auth.load_user()
        f = {k: (request.form.get(k) or "").strip() for k in ("name", "email", "org", "topic", "teams", "message", "website")}
        if f["website"]:                                   # a field people never see: only robots fill it in
            return redirect("/contact?sent=1")
        problems = []
        if not f["name"] or len(f["name"]) > 120:
            problems.append("Please tell us your name.")
        if not EMAIL_RE.match(f["email"]):
            problems.append("Please give an email address we can reply to.")
        if len(f["message"]) < 10 or len(f["message"]) > 5000:
            problems.append("Please write a message (at least a sentence).")
        if f["topic"] not in TOPICS:
            f["topic"] = "question"
        sent = [t for t in session.get("contact_sent", []) if t > time.time() - CONTACT_WINDOW]
        if len(sent) >= CONTACT_LIMIT:
            problems.append("You've sent several messages in the last hour. Please email contact@agentdaemon.xyz instead.")
        if problems:
            for p in problems:
                flash(p)
            return render_template("site/contact.html", topics=TOPICS, topic=f["topic"], form=f), 400
        body = (f"{TOPICS[f['topic']]}\n\nFrom: {f['name']} <{f['email']}>\nOrganization: {f['org'][:200] or '-'}\n"
                f"Expected teams: {f['teams'][:20] or '-'}\n\n{f['message'][:5000]}\n\n(Sent from the contact page. Reply to {f['email']}.)")
        for to in founder_emails() or ["contact@agentdaemon.xyz"]:
            mail.send(g.db, to, f"Arbiter contact: {TOPICS[f['topic']]} from {f['name'][:60]}", body, kind="contact")
        g.db.audit("contact_message", f["email"], topic=f["topic"])
        session["contact_sent"] = sent + [time.time()]
        return redirect("/contact?sent=1")
