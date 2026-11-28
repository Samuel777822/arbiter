"""Milestone 4: teams join a hackathon, fill in their project page and submit each round."""
import io
import json
from datetime import datetime, timezone

from arbiter import clock
from arbiter.db import DB
from tests.conftest import sign_in
from tests.test_setup import approved_org, new_event, setup_of


def ready_event(app, **extra):
    """An approved organization with a priced, accepted hackathon (5-6 Dec 2026) that has an extra 'Pitch deck' file question."""
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    c.post(f"{base}/format", data={"csrf": token, "starts_at": "2026-12-05T09:00", "ends_at": "2026-12-06T09:00",
                                   "teams_min": "10", "teams_max": "40", "kinds": ["web"]})
    final = setup_of(slug)["phases"][0]
    c.post(f"{base}/submit", data={"csrf": token, "do": "add_field", "phase_id": final["id"], "label": "Pitch deck", "type": "file"})
    c.post(f"{base}/submit", data={"csrf": token, "do": "add_field", "phase_id": final["id"], "label": "Your numbers", "type": "metrics",
                                   "options": "Visitors\nSign-ups"})
    d = DB()
    d.run("UPDATE events SET status = 'ready', team_max = ? WHERE slug = ?", (extra.get("team_max", 3), slug))
    d.commit()
    code = d.one("SELECT join_code FROM events WHERE slug = ?", (slug,))["join_code"]
    d.close()
    return c, token, org, slug, code


def student(app, email, name=""):
    s = app.test_client()
    return s, sign_in(s, email, name)


def at(local):                       # a moment in India time
    clock.set_now(clock.to_utc(local))


def test_students_find_the_event_create_a_team_and_teammates_join(app):
    c, token, org, slug, code = ready_event(app)
    lead, ltoken = student(app, "ananya@college.edu", "Ananya R")
    assert lead.post("/join", data={"csrf": ltoken, "code": code}).headers["Location"].endswith(f"/e/{slug}/join")
    lead.post(f"/e/{slug}/join", data={"csrf": ltoken, "do": "create", "event_code": code, "name": "Team Lumen", "github": "ananya-r"})
    assert lead.get("/home").headers["Location"].endswith(f"/e/{slug}/team")
    home = lead.get(f"/e/{slug}/team").get_data(as_text=True)
    assert "Welcome aboard, Team Lumen." in home
    invite = DB().one("SELECT invite_code FROM teams WHERE name = 'Team Lumen'")["invite_code"]
    assert invite in home

    mate, mtoken = student(app, "vikram@college.edu")
    page = mate.post(f"/e/{slug}/join", data={"csrf": mtoken, "do": "join", "event_code": code, "code": "WRONG1"}, follow_redirects=True).get_data(as_text=True)
    assert "No team with that code" in page
    mate.post(f"/e/{slug}/join", data={"csrf": mtoken, "do": "join", "event_code": code, "code": invite.lower(), "github": "vikram-s"})
    assert "vikram@college.edu" in lead.get(f"/e/{slug}/team/members").get_data(as_text=True)
    page = mate.post(f"/e/{slug}/join", data={"csrf": mtoken, "do": "create", "event_code": code, "name": "Second"}, follow_redirects=True)
    assert "already in a team" in page.get_data(as_text=True)

    third, ttoken = student(app, "divya@college.edu")
    third.post(f"/e/{slug}/join", data={"csrf": ttoken, "do": "join", "event_code": code, "code": invite})
    fourth, ftoken = student(app, "late@college.edu")
    page = fourth.post(f"/e/{slug}/join", data={"csrf": ftoken, "do": "join", "event_code": code, "code": invite}, follow_redirects=True)
    assert "That team is full (3 people)" in page.get_data(as_text=True)


def test_teams_cannot_join_before_the_hackathon_is_ready(app):
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)                    # still a draft
    code = DB().one("SELECT join_code FROM events WHERE slug = ?", (slug,))["join_code"]
    s, stoken = student(app, "kid@college.edu")
    page = s.post(f"/e/{slug}/join", data={"csrf": stoken, "do": "create", "event_code": code, "name": "Too Early"}, follow_redirects=True)
    assert "not open" in page.get_data(as_text=True)


def test_the_project_page_checks_links_and_keeps_good_answers(app):
    c, token, org, slug, code = ready_event(app)
    lead, ltoken = student(app, "ananya@college.edu")
    lead.post(f"/e/{slug}/join", data={"csrf": ltoken, "do": "create", "event_code": code, "name": "Team Lumen"})
    page = lead.post(f"/e/{slug}/team", data={"csrf": ltoken, "project_name": "FarmAssist", "tagline": "Crop disease from a photo",
                                              "repo_url": "gitlab.com/x/y", "live_url": "https://farmassist.app", "github_username": "ananya-r"},
                     follow_redirects=True).get_data(as_text=True)
    assert "must be a GitHub link" in page
    team = DB().one("SELECT * FROM teams WHERE name = 'Team Lumen'")
    assert team["project_name"] == "FarmAssist" and team["live_url"] == "https://farmassist.app" and team["repo_url"] == ""
    lead.post(f"/e/{slug}/team", data={"csrf": ltoken, "project_name": "FarmAssist", "repo_url": "https://github.com/lumen/farmassist.git"})
    assert DB().one("SELECT repo_url FROM teams WHERE id = ?", (team["id"],))["repo_url"] == "https://github.com/lumen/farmassist.git"


def test_a_round_saves_every_kind_of_answer_and_submits_on_time(app):
    c, token, org, slug, code = ready_event(app)
    lead, ltoken = student(app, "ananya@college.edu")
    lead.post(f"/e/{slug}/join", data={"csrf": ltoken, "do": "create", "event_code": code, "name": "Team Lumen"})
    lead.post(f"/e/{slug}/team", data={"csrf": ltoken, "repo_url": "https://github.com/lumen/farmassist"})
    s = setup_of(slug)
    phase = s["phases"][0]
    f = {x["key"]: x for x in s["fields"]}
    at("2026-12-05T20:00")
    url = f"/e/{slug}/team/round/{phase['id']}"
    assert "Pitch deck" in lead.get(url).get_data(as_text=True)
    form = {"csrf": ltoken, "do": "submit", f"f_{f['elevator_pitch']['id']}": "Farmers photograph a leaf and get the disease.",
            f"f_{f['description']['id']}": "Full write-up", f"f_{f['tech_stack']['id']}": ["React", "Python"],
            f"f_{f['tech_stack']['id']}_extra": "TensorFlow Lite, FastAPI", f"f_{f['demo_video']['id']}": "not a link",
            f"f_{f['your_numbers']['id']}_0": "1,200", f"f_{f['your_numbers']['id']}_1": "80"}
    page = lead.post(url, data=form, follow_redirects=True).get_data(as_text=True)
    assert "must be a link" in page                                           # demo video is not a link: not submitted
    sub = DB().one("SELECT * FROM submissions WHERE phase_id = ?", (phase["id"],))
    assert sub["status"] == "draft"
    form[f"f_{f['demo_video']['id']}"] = "https://youtu.be/abc"
    lead.post(url, data=form)
    d = DB()
    sub = d.one("SELECT * FROM submissions WHERE phase_id = ?", (phase["id"],))
    ans = {r["field_id"]: r["value"] for r in d.all("SELECT * FROM answers WHERE submission_id = ?", (sub["id"],))}
    d.close()
    assert sub["status"] == "submitted" and sub["late"] == 0
    assert json.loads(ans[f["tech_stack"]["id"]]) == ["React", "Python", "TensorFlow Lite", "FastAPI"]
    assert json.loads(ans[f["your_numbers"]["id"]]) == {"Visitors": 1200, "Sign-ups": 80}
    assert "Submitted" in lead.get(f"/e/{slug}/team").get_data(as_text=True)


def test_deadlines_close_rounds_or_mark_them_late(app):
    c, token, org, slug, code = ready_event(app)
    lead, ltoken = student(app, "ananya@college.edu")
    lead.post(f"/e/{slug}/join", data={"csrf": ltoken, "do": "create", "event_code": code, "name": "Team Lumen"})
    lead.post(f"/e/{slug}/team", data={"csrf": ltoken, "repo_url": "https://github.com/lumen/farmassist"})
    s = setup_of(slug)
    phase, f = s["phases"][0], {x["key"]: x for x in s["fields"]}
    url = f"/e/{slug}/team/round/{phase['id']}"
    good = {"csrf": ltoken, "do": "submit", f"f_{f['elevator_pitch']['id']}": "Pitch", f"f_{f['description']['id']}": "Desc",
            f"f_{f['tech_stack']['id']}": ["React"]}
    at("2026-12-06T09:30")                                                    # 30 minutes after the deadline
    assert lead.post(url, data=good).status_code == 403
    d = DB()
    d.run("UPDATE phases SET late_allowed = 1 WHERE id = ?", (phase["id"],))
    d.commit()
    d.close()
    lead.post(url, data=good)
    sub = DB().one("SELECT * FROM submissions WHERE phase_id = ?", (phase["id"],))
    assert sub["status"] == "submitted" and sub["late"] == 1


def test_files_are_checked_and_only_the_right_people_can_open_them(app):
    c, token, org, slug, code = ready_event(app)
    lead, ltoken = student(app, "ananya@college.edu")
    lead.post(f"/e/{slug}/join", data={"csrf": ltoken, "do": "create", "event_code": code, "name": "Team Lumen"})
    s = setup_of(slug)
    phase, deck = s["phases"][0], next(x for x in s["fields"] if x["type"] == "file")
    at("2026-12-05T20:00")
    url = f"/e/{slug}/team/round/{phase['id']}"
    page = lead.post(url, data={"csrf": ltoken, "do": "upload", "field_id": deck["id"], "file": (io.BytesIO(b"MZ..."), "virus.exe")},
                     content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)
    assert "Please upload an image, PDF" in page
    big = io.BytesIO(b"x" * (2 * 1024 * 1024 + 10))
    page = lead.post(url, data={"csrf": ltoken, "do": "upload", "field_id": deck["id"], "file": (big, "deck.pdf")},
                     content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)
    assert "at most 2 MB" in page
    lead.post(url, data={"csrf": ltoken, "do": "upload", "field_id": deck["id"], "file": (io.BytesIO(b"%PDF-1.4 deck"), "deck.pdf")},
              content_type="multipart/form-data")
    att = DB().one("SELECT * FROM attachments")
    assert lead.get(f"/files/{att['id']}").data == b"%PDF-1.4 deck"
    from arbiter import teams as tm
    assert DB().one("SELECT size_bytes FROM stored_files WHERE key = ?", (att["storage_key"],))["size_bytes"] == 13
    assert not tm.upload_root().exists() or not list(tm.upload_root().rglob("*.pdf"))   # nothing written to disk
    assert c.get(f"/files/{att['id']}").status_code == 200                    # the organizer
    stranger, _ = student(app, "other@college.edu")
    assert stranger.get(f"/files/{att['id']}").status_code == 404


def test_another_teams_round_and_page_are_out_of_reach(app):
    c, token, org, slug, code = ready_event(app)
    a, atoken = student(app, "a@college.edu")
    a.post(f"/e/{slug}/join", data={"csrf": atoken, "do": "create", "event_code": code, "name": "Alpha"})
    b, btoken = student(app, "b@college.edu")
    b.post(f"/e/{slug}/join", data={"csrf": btoken, "do": "create", "event_code": code, "name": "Beta"})
    a.post(f"/e/{slug}/team", data={"csrf": atoken, "project_name": "Mine"})
    assert DB().one("SELECT project_name FROM teams WHERE name = 'Beta'")["project_name"] == ""
    assert "Alpha" not in b.get(f"/e/{slug}/team").get_data(as_text=True)


def test_only_the_hackathons_code_lets_a_student_create_a_team(app):
    """27 Nov: knowing (or guessing) a hackathon's address is not enough. Students never see other hackathons or their codes."""
    c, token, org, slug, code = ready_event(app)
    s, stoken = student(app, "guesser@college.edu")
    page = s.get(f"/e/{slug}/join").get_data(as_text=True)
    assert "Enter the hackathon code" in page and 'value="create"' not in page
    page = s.post(f"/e/{slug}/join", data={"csrf": stoken, "do": "create", "name": "Sneaky"}, follow_redirects=True).get_data(as_text=True)
    assert "code first. Your organizers give it to you." in page
    s.post(f"/e/{slug}/join", data={"csrf": stoken, "do": "create", "event_code": "WRONG123", "name": "Sneaky"})
    assert DB().one("SELECT 1 AS x FROM teams WHERE name = 'Sneaky'") is None
    welcome = s.get("/welcome").get_data(as_text=True)
    assert code not in welcome and "Enter the code your hackathon's organizers gave you" in welcome
    assert s.post("/join", data={"csrf": stoken, "code": code.lower()}).headers["Location"].endswith(f"/e/{slug}/join")
    assert 'value="create"' in s.get(f"/e/{slug}/join").get_data(as_text=True)          # with the code: create a team
    s.post(f"/e/{slug}/join", data={"csrf": stoken, "do": "create", "name": "Honest"})
    assert DB().one("SELECT 1 AS x FROM teams WHERE name = 'Honest'")
    welcome = s.get("/welcome").get_data(as_text=True)
    assert "Your hackathons:" in welcome and "team Honest" in welcome
    assert DB().all("SELECT * FROM outbox WHERE kind = 'join_code'") == []                # codes are never emailed to students


def test_students_get_friendly_links_a_kept_draft_and_a_receipt(app):
    """27 Nov: https:// is added for them, a wrong link stays in its box with the problem beside it, unticking the gallery
    really hides the project (off by default), files sit before Submit, and every member gets a confirmation email."""
    c, token, org, slug, code = ready_event(app)
    lead, ltoken = student(app, "ananya@college.edu", "Ananya R")
    lead.post(f"/e/{slug}/join", data={"csrf": ltoken, "do": "create", "event_code": code, "name": "Team Lumen"})
    team = DB().one("SELECT * FROM teams WHERE name = 'Team Lumen'")
    assert team["gallery_visible"] == 0
    page = lead.post(f"/e/{slug}/team", data={"csrf": ltoken, "project_name": "Lumen", "repo_url": "github.com/ananya",
                                             "live_url": "lumen.app"}, follow_redirects=True).get_data(as_text=True)
    assert 'value="github.com/ananya"' in page and 'class="err"' in page and "Saved, except for the box marked below." in page
    assert DB().one("SELECT live_url FROM teams WHERE id = ?", (team["id"],))["live_url"] == "https://lumen.app"
    page = lead.post(f"/e/{slug}/team", data={"csrf": ltoken, "project_name": "Lumen", "repo_url": "github.com/ananya/lumen",
                                             "gallery_visible": "1"}, follow_redirects=True).get_data(as_text=True)
    assert "Saved." in page and "Found on GitHub, and public." in page and "Link check" in page
    members = lead.get(f"/e/{slug}/team/members").get_data(as_text=True)
    assert "/join?team=" in members and "Copy the invitation" in members
    assert DB().one("SELECT gallery_visible FROM teams WHERE id = ?", (team["id"],))["gallery_visible"] == 0     # saving never publishes
    lead.post(f"/e/{slug}/team/public", data={"csrf": ltoken, "public": "1"})
    assert DB().one("SELECT gallery_visible FROM teams WHERE id = ?", (team["id"],))["gallery_visible"] == 1
    lead.post(f"/e/{slug}/team/public", data={"csrf": ltoken, "public": "0"})
    assert DB().one("SELECT gallery_visible FROM teams WHERE id = ?", (team["id"],))["gallery_visible"] == 0
    final = setup_of(slug)["phases"][0]
    form = lead.get(f"/e/{slug}/team/round/{final['id']}").get_data(as_text=True)
    assert "What Arbiter will look at" in form and "https://github.com/ananya/lumen" in form
    assert "Slides, pitch deck or screenshots" in form and form.index('type="file"') < form.index('value="submit"')
    fields = {f["key"]: f for f in setup_of(slug)["fields"]}
    data = {"csrf": ltoken, "do": "submit", f"f_{fields['elevator_pitch']['id']}": "A pitch.", f"f_{fields['description']['id']}": "Long.",
            f"f_{fields['tech_stack']['id']}": "React", f"f_{fields['demo_video']['id']}": "youtu.be/abc"}
    page = lead.post(f"/e/{slug}/team/round/{final['id']}", data=data, follow_redirects=True).get_data(as_text=True)
    assert "Submitted." in page
    answers = {r["value"] for r in DB().all("SELECT value FROM answers")}
    assert "https://youtu.be/abc" in answers
    mail = DB().one("SELECT * FROM outbox WHERE kind = 'submitted'")
    assert mail["to_email"] == "ananya@college.edu" and "https://github.com/ananya/lumen" in mail["body"]


def test_the_hackathon_page_tells_students_how_they_are_judged(app):
    c, token, org, slug, code = ready_event(app)
    page = app.test_client().get(f"/e/{slug}").get_data(as_text=True)
    for text in ("Rounds and deadlines", "How you'll be judged", "Prizes", "Rules", "I have the code: join"):
        assert text in page, text


def test_teammates_need_the_hackathon_code_then_the_team_code(app):
    """28 Nov: everyone enters the hackathon code first; teammates then the team code. How each joined is recorded."""
    c, token, org, slug, code = ready_event(app)
    lead, ltoken = student(app, "lead@college.edu", "Lead One")
    lead.post(f"/e/{slug}/join", data={"csrf": ltoken, "do": "create", "event_code": code, "name": "Team Nova"})
    invite = DB().one("SELECT invite_code FROM teams WHERE name = 'Team Nova'")["invite_code"]
    mate, mtoken = student(app, "mate@college.edu", "Mate Two")
    page = mate.get(f"/e/{slug}/join?team={invite}").get_data(as_text=True)
    assert "Step 1 of 2" in page and "Enter the hackathon code" in page and invite in page and 'value="join"' not in page
    page = mate.post(f"/e/{slug}/join", data={"csrf": mtoken, "do": "join", "code": invite}, follow_redirects=True).get_data(as_text=True)
    assert "Enter your hackathon&#39;s code first" in page
    r = mate.post("/join", data={"csrf": mtoken, "code": code.lower(), "team": invite})
    assert r.headers["Location"].endswith(f"/e/{slug}/join?team={invite}")
    page = mate.get(r.headers["Location"]).get_data(as_text=True)
    assert "Hackathon code accepted" in page and f'value="{invite}"' in page
    mate.post(f"/e/{slug}/join", data={"csrf": mtoken, "do": "join", "code": invite})
    rows = {r["role"]: r["joined_via"] for r in DB().all("SELECT m.* FROM team_members m JOIN teams t ON t.id = m.team_id WHERE t.name = 'Team Nova'")}
    assert rows == {"lead": "created", "member": "team_code"}
    assert DB().one("SELECT * FROM audit_log WHERE action = 'team_joined'")
    members = lead.get(f"/e/{slug}/team/members").get_data(as_text=True)
    assert "created the team" in members and "joined with the team code" in members
