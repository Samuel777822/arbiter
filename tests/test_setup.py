"""Milestones 2 and 3: the organization (judge list, co-organizers, emails) and the ten-section hackathon setup with its quote."""
import json

from arbiter import events as ev, people, quote
from arbiter.db import DB
from tests.conftest import sign_in

FULL = {"starts_at": "2026-12-05T09:00", "ends_at": "2026-12-06T09:00", "teams_min": "80", "teams_max": "125",
        "format": "offline", "audience": "college", "kinds": ["web", "ai_ml"]}


def approved_org(app, email="asha@club.edu", name="Coding Club"):
    c = app.test_client()
    token = sign_in(c, email, "Asha Rao")
    c.post("/organizations", data={"csrf": token, "name": name, "kind": "college", "judges": "ada@judges.org"})
    d = DB()
    org = d.one("SELECT * FROM organizations WHERE name = ?", (name,))
    people.set_org_status(d, org["id"], "approved", "founder@arbiter.test")
    d.commit()
    d.close()
    return c, token, org


def new_event(c, token, org, name="CodeFest 2026"):
    resp = c.post(f"/org/{org['slug']}/events", data={"csrf": token, "name": name})
    slug = resp.headers["Location"].split("/e/")[1].split("/")[0]
    return slug, f"/org/{org['slug']}/e/{slug}/setup"


def event_row(slug):
    d = DB()
    try:
        return d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    finally:
        d.close()


def setup_of(slug):
    d = DB()
    try:
        return ev.load(d, d.one("SELECT * FROM events WHERE slug = ?", (slug,)))
    finally:
        d.close()


def complete(c, token, base, org, judge="judge@x.org"):
    """Fill every section with sensible answers."""
    c.post(f"{base}/basics", data={"csrf": token, "name": "CodeFest 2026", "tagline": "24 hours to build for Bengaluru"})
    c.post(f"{base}/format", data={"csrf": token, **FULL})
    c.post(f"/org/{org['slug']}/judges", data={"csrf": token, "email": judge, "name": "Ritika Kapoor", "expertise": "AI/ML"})
    c.post(f"{base}/judges", data={"csrf": token, "do": "assign", "email": judge})
    c.post(f"{base}/expect", data={"csrf": token, "winning": "Deployed and useful", "wants": ["ranking", "judge_questions"]})


def outbox(kind):
    d = DB()
    try:
        return d.all("SELECT * FROM outbox WHERE kind = ? ORDER BY created_at", (kind,))
    finally:
        d.close()


# ---------------------------------------------------------------- the organization
def test_a_new_hackathon_starts_as_a_good_draft(app):
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    s = setup_of(slug)
    assert len(s["phases"]) == 1 and s["phases"][0]["name"] == "Final submission"
    assert {f["key"] for f in s["fields"]} >= {"elevator_pitch", "description", "tech_stack", "ai_tools", "demo_video"}
    assert sum(c_["weight"] for c_ in s["criteria"]) == 100 and s["prizes"][0]["places"] == 3
    for key in ev.SECTION_KEYS:                                       # every section page renders
        page = c.get(f"{base}/{key}")
        assert page.status_code == 200, key
    overview = c.get(base).get_data(as_text=True)
    assert "Still needed" in overview and event_row(slug)["join_code"] in overview


def test_judges_belong_to_the_organization_and_are_assigned_per_hackathon(app):
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    c.post(f"/org/{org['slug']}/judges", data={"csrf": token, "email": "Ritika@Judges.org", "name": "Ritika Kapoor", "expertise": "AI/ML"})
    assert "Ritika Kapoor" in c.get(f"/org/{org['slug']}/judges").get_data(as_text=True)
    assert [j["email"] for j in setup_of(slug)["judges"]] == ["ada@judges.org"]          # registered with the org: on it already
    c.post(f"{base}/judges", data={"csrf": token, "do": "unassign", "email": "ada@judges.org"})
    c.post(f"{base}/judges", data={"csrf": token, "do": "assign", "email": "stranger@x.org"})       # not on the list: refused
    assert setup_of(slug)["judges"] == []
    c.post(f"{base}/judges", data={"csrf": token, "do": "assign", "email": "ritika@judges.org"})
    assert [j["email"] for j in setup_of(slug)["judges"]] == ["ritika@judges.org"]
    mail = [m for m in outbox("judge_assigned") if m["to_email"] == "ritika@judges.org"][0]
    assert mail["to_email"] == "ritika@judges.org" and "CodeFest 2026" in mail["subject"] and "/login" in mail["body"]
    judge = app.test_client()
    sign_in(judge, "ritika@judges.org")
    assert judge.get("/home").headers["Location"].endswith(f"/judge/{slug}")
    c.post(f"/org/{org['slug']}/judges", data={"csrf": token, "do": "remove", "email": "ritika@judges.org"})
    assert setup_of(slug)["judges"] == [] and judge.get(f"/judge/{slug}").status_code == 404


def test_co_organizers_are_invited_by_email(app):
    c, token, org = approved_org(app)
    c.post(f"/org/{org['slug']}/people", data={"csrf": token, "email": "ravi@club.edu"})
    assert "Invited" in c.get(f"/org/{org['slug']}/people").get_data(as_text=True)
    ravi = app.test_client()
    sign_in(ravi, "ravi@club.edu")
    assert ravi.get("/home").headers["Location"].endswith(f"/org/{org['slug']}")
    assert ravi.get(f"/org/{org['slug']}/judges").status_code == 200
    assert outbox("co_organizer")[0]["to_email"] == "ravi@club.edu"


def test_founders_are_told_about_new_organizers_and_organizers_about_approval(app):
    approved_org(app)
    asked = outbox("org_requested")
    assert asked and asked[0]["to_email"] == "founder@arbiter.test" and "Coding Club" in asked[0]["subject"]
    assert outbox("org_approved")[0]["to_email"] == "asha@club.edu"


# ---------------------------------------------------------------- the sections
def test_kind_of_hackathon_tracks_problem_statements_and_startup_style(app):
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    c.post(f"{base}/kind", data={"csrf": token, "do": "save", "type": "mixed", "startup": "1"})
    s = setup_of(slug)
    assert s["event"]["hackathon_type"] == "mixed" and s["settings"]["startup_style"]
    assert [p["name"] for p in s["phases"]] == ["Final submission", "Traction submission"]
    assert {"monetization", "metrics", "learnings"} <= {f["key"] for f in s["fields"]}
    assert any(c_["name"] == "Business potential" for c_ in s["criteria"])
    assert "At least one track" in ev.completeness(s)["kind"]
    c.post(f"{base}/kind", data={"csrf": token, "do": "add_track", "name": "HealthTech", "sponsor": "Apollo"})
    track = setup_of(slug)["tracks"][0]
    c.post(f"{base}/kind", data={"csrf": token, "do": "add_problem", "title": "Shorter OPD queues", "description": "…", "track_id": track["id"]})
    s = setup_of(slug)
    assert s["problems"][0]["code"] == "PS-1" and s["problems"][0]["track_id"] == track["id"] and not ev.completeness(s)["kind"]
    c.post(f"{base}/kind", data={"csrf": token, "do": "delete_track", "id": track["id"]})
    assert setup_of(slug)["problems"][0]["track_id"] == ""                      # the problem stays, without its track


def test_rounds_and_questions_can_be_shaped_freely(app):
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    c.post(f"{base}/rounds", data={"csrf": token, "do": "add_phase", "name": "Idea submission", "deadline": "2026-12-05T13:00"})
    phases = setup_of(slug)["phases"]
    idea = next(p for p in phases if p["name"] == "Idea submission")
    c.post(f"{base}/submit", data={"csrf": token, "do": "add_field", "phase_id": idea["id"], "label": "Which AI did you use, and why?",
                                   "type": "long_text", "ai_use": "verify", "required": "1"})
    c.post(f"{base}/submit", data={"csrf": token, "do": "add_field", "phase_id": idea["id"], "label": "Theme",
                                   "type": "choice", "options": "Health\nClimate, Education"})
    fields = [f for f in setup_of(slug)["fields"] if f["phase_id"] == idea["id"]]
    assert [f["label"] for f in fields] == ["Which AI did you use, and why?", "Theme"]
    assert fields[0]["ai_use"] == "verify" and fields[0]["required"] == 1 and json.loads(fields[1]["options"]) == ["Health", "Climate", "Education"]
    c.post(f"{base}/submit", data={"csrf": token, "do": "up", "id": fields[1]["id"]})
    assert [f["label"] for f in setup_of(slug)["fields"] if f["phase_id"] == idea["id"]][0] == "Theme"
    c.post(f"{base}/submit", data={"csrf": token, "do": "add_field", "phase_id": idea["id"], "label": "x", "type": "virus"})
    assert len([f for f in setup_of(slug)["fields"] if f["phase_id"] == idea["id"]]) == 2           # unknown type refused
    final = next(p for p in phases if p["name"] == "Final submission")
    c.post(f"{base}/rounds", data={"csrf": token, "do": "delete_phase", "id": final["id"]})
    c.post(f"{base}/rounds", data={"csrf": token, "do": "delete_phase", "id": idea["id"]})          # the last round can't go
    assert [p["name"] for p in setup_of(slug)["phases"]] == ["Idea submission"]


def test_criteria_and_recognition_levels(app):
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    crit = setup_of(slug)["criteria"]
    form = {"csrf": token, "do": "save_criteria", **{f"weight_{x['id']}": "10" for x in crit}, f"name_{crit[0]['id']}": "Works end to end"}
    c.post(f"{base}/judging", data=form)
    crit = setup_of(slug)["criteria"]
    assert crit[0]["name"] == "Works end to end" and all(x["weight"] == 10 for x in crit)
    c.post(f"{base}/judging", data={"csrf": token, "remove": crit[-1]["id"]})
    assert len(setup_of(slug)["criteria"]) == len(crit) - 1
    c.post(f"{base}/judging", data={"csrf": token, "do": "add_prize", "name": "Top 25", "kind": "mention", "places": "25"})
    assert any(p["places"] == 25 for p in setup_of(slug)["prizes"])


def test_nobody_edits_another_organizations_hackathon(app):
    a, atoken, org_a = approved_org(app, "a@one.edu", "College One")
    b, btoken, org_b = approved_org(app, "b@two.edu", "College Two")
    slug_b, base_b = new_event(b, btoken, org_b, "Hack Two")
    for section in ev.SECTION_KEYS:
        assert a.get(f"{base_b}/{section}").status_code == 404
    assert a.post(f"{base_b}/basics", data={"csrf": atoken, "name": "Hijacked"}).status_code == 404
    slug_a, base_a = new_event(a, atoken, org_a, "Hack One")
    field_b = setup_of(slug_b)["fields"][0]
    a.post(f"{base_a}/submit", data={"csrf": atoken, "do": "delete_field", "id": field_b["id"]})     # their row, through my event
    assert field_b["id"] in {f["id"] for f in setup_of(slug_b)["fields"]}
    assert event_row(slug_b)["name"] == "Hack Two"


# ---------------------------------------------------------------- the price
def test_the_quote_follows_the_prizes_and_size(app):
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    c.post(f"{base}/format", data={"csrf": token, **FULL})
    small = quote.estimate(setup_of(slug))
    assert small["teams"] == 125 and small["hours"] == 24 and small["shortlist"] == 3 + 1 + 5
    assert small["worst"] > small["typical"] > 0 and small["per_team"] >= 40 and small["profit_worst"] > 0
    c.post(f"{base}/judging", data={"csrf": token, "do": "add_prize", "name": "Top 25", "kind": "mention", "places": "25"})
    c.post(f"{base}/kind", data={"csrf": token, "do": "save", "type": "tracks"})
    c.post(f"{base}/kind", data={"csrf": token, "do": "add_track", "name": "HealthTech"})
    track = setup_of(slug)["tracks"][0]
    c.post(f"{base}/judging", data={"csrf": token, "do": "add_prize", "name": "Best HealthTech", "kind": "track", "places": "2", "track_id": track["id"]})
    big = quote.estimate(setup_of(slug))
    assert big["shortlist"] == 25 + 5 + 2 + 5 and big["worst"] > small["worst"]


def test_from_setup_to_an_accepted_price(app):
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    c.post(f"{base}/review", data={"csrf": token, "do": "request_quote"})
    assert event_row(slug)["status"] == "draft"                                   # incomplete: not sent
    complete(c, token, base, org)
    assert not ev.completeness(setup_of(slug))["review"]
    c.post(f"{base}/review", data={"csrf": token, "do": "request_quote"})
    assert event_row(slug)["status"] == "quote_requested"
    assert outbox("quote_requested")[0]["to_email"] == "founder@arbiter.test"

    founder = app.test_client()
    ftoken = sign_in(founder, "founder@arbiter.test")
    assert "CodeFest 2026" in founder.get("/founders").get_data(as_text=True)
    event_id = event_row(slug)["id"]
    page = founder.get(f"/founders/quote/{event_id}").get_data(as_text=True)
    assert "Worst case" in page and "Deployed and useful" in page and "What one team costs us" in page
    assert c.get(f"/founders/quote/{event_id}").status_code == 404                # organizers can't see our costs
    founder.post(f"/founders/quote/{event_id}", data={"csrf": ftoken, "per_team": "50", "min_fee": "2000", "deep": "12", "note": "Welcome!"})
    e = event_row(slug)
    assert e["status"] == "quoted" and e["price_per_team_paise"] == 5000 and e["max_deep_reviews"] == 12
    mail_body = outbox("quote_sent")[0]["body"]
    assert "Each team pays ₹50 once" in mail_body and "Your organization pays nothing." in mail_body

    review = c.get(f"{base}/review").get_data(as_text=True)
    assert "Each team pays" in review and "₹50" in review and "Your organization pays" in review
    c.post(f"{base}/review", data={"csrf": token, "do": "accept_quote"})
    e = event_row(slug)
    assert e["status"] == "ready" and e["ai_budget_paise"] > 0


def test_changing_size_or_prizes_after_asking_withdraws_the_quote(app):
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    complete(c, token, base, org)
    c.post(f"{base}/review", data={"csrf": token, "do": "request_quote"})
    c.post(f"{base}/format", data={"csrf": token, **FULL, "teams_max": "300"})
    assert event_row(slug)["status"] == "draft"
    c.post(f"{base}/review", data={"csrf": token, "do": "request_quote"})
    c.post(f"{base}/basics", data={"csrf": token, "name": "CodeFest 2026", "tagline": "A new line"})     # not about price: kept
    assert event_row(slug)["status"] == "quote_requested"


def test_a_started_hackathon_is_locked(app):
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    d = DB()
    d.run("UPDATE events SET status = 'live' WHERE slug = ?", (slug,))
    d.commit()
    d.close()
    assert c.post(f"{base}/basics", data={"csrf": token, "name": "Changed"}).status_code == 403
    assert "can no longer change" in c.get(f"{base}/basics").get_data(as_text=True)
