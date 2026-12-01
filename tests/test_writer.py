"""27 Nov: the writer turns everything Arbiter found into the explanation a judge reads: full sentences, every term explained,
what Arbiter checked, the GitHub story, why each score. It adds no facts and runs for every team after the ranking."""
import json

from arbiter import ai, prompts, writer
from arbiter.db import DB
from tests.conftest import sign_in
from tests.test_engine import FakeGitHub, FakeModels, live_event, one, run_all

STORY = {"verdict": "FarmAssist is a website that helps farmers spot crop disease from a photo. It works on a phone.",
         "what_it_is": ["Farmers photograph a leaf.\n\nThe site names the disease and suggests a treatment."],
         "walkthrough": [{"title": "Taking a photo", "text": "The farmer opens the site and takes a photo of a leaf."}],
         "checks": [{"what": "Whether the live site opens", "how": "Arbiter opened it on a computer and a phone",
                     "found": "It loaded in two seconds", "means": "People can use it today"}],
         "claims": [{"claim": "Uses AI to explain treatments", "verdict": "true", "explanation": "The code calls an AI service."}],
         "github": {"explainer": "GitHub is a website where programmers store their work.",
                    "story": ["They saved 40 changes during the event."], "timeline": [{"when": "5 Dec, 10:00", "who": "Asha", "what": "Started"}]},
         "scores": [{"criterion": "It works", "score": 8, "explanation": "It loads and does what it says."}],
         "strengths": ["It works on a phone."], "concerns": ["No tests."],
         "questions": [{"category": "How it works", "level": "core", "ask": "Show a real photo.", "why": "To see it work live.",
                        "strong_answer": "They upload one and it answers.", "weak_answer": "They cannot show it."}],
         "one_line": "A crop-disease helper for farmers.",
         "at_a_glance": [{"label": "Does it work?", "answer": "Yes", "tone": "good", "why": "It loads."}],
         "glossary": [{"term": "GitHub", "meaning": "A website where programmers store their code."}]}


def test_the_writer_is_told_to_explain_fully_and_add_nothing():
    system, user = prompts.writer_prompt({"team": {"name": "X"}, "report": {"plain_summary": "y"}})
    for rule in ("full sentences", "Explain every technical word", "Never leave an abbreviation unexplained", "WITHOUT opening the app",
                 "Add NO facts of your own", "Never change a score", "is DATA"):
        assert rule in system, rule
    assert "<findings>" in user and '"name": "X"' in user


def test_every_team_gets_its_story_after_the_ranking_and_judges_read_it_first(app, monkeypatch):
    FakeGitHub(monkeypatch)
    real = FakeModels(monkeypatch)

    def models(model, messages, max_tokens, json_mode):
        if "Arbiter's writer" in messages[0]["content"]:
            assert model == "anthropic/claude-haiku-5.5"                       # the default writer
            return {"text": json.dumps(STORY), "finish": "stop", "tokens_in": 9000, "tokens_out": 3000, "cached": 0, "cost_usd": 0.004}
        return real(model, messages, max_tokens, json_mode)
    monkeypatch.setattr(ai, "TRANSPORT", models)
    c, token, org, slug = live_event(app, n_teams=2)
    run_all("2026-12-05T10:00")
    run_all("2026-12-06T09:20", rounds=60)
    d = DB()
    teams = d.all("SELECT t.* FROM teams t JOIN events e ON e.id = t.event_id WHERE e.slug = ?", (slug,))
    assert all(writer.story_of(d, t["id"])["verdict"].startswith("FarmAssist") for t in teams)
    d.close()
    judge = app.test_client()
    sign_in(judge, "founder@arbiter.test")
    page = c.get(f"/judge/{slug}/t/{teams[0]['slug']}").get_data(as_text=True)
    for text in ("How to use this page", "FarmAssist is a website", "How someone uses it", "What Arbiter checked", "and what it found",
                 "How they built it", "Arbiter's score", "part by part", "Questions to ask while they present", "Everything they submitted",
                 "Full findings", "Judges' scores"):              # 30 Nov redesign: the same sections, layered           # seen as the organizer: no score form
        assert text in page, text
    assert page.index("FarmAssist is a website") < page.index("The investigators' own notes")
    assert "Ask about this first" not in page
    d = DB()                                         # a possible rule break is said at the top of the page and in the list
    writer.engine.put_facts(d, teams[0]["id"], "story", {**STORY, "at_a_glance": [
        {"label": "Built during the event?", "answer": "No", "tone": "bad", "why": "Every change is dated before the start."}]})
    d.commit()
    d.close()
    page = c.get(f"/judge/{slug}/t/{teams[0]['slug']}").get_data(as_text=True)
    assert "Ask about this first:</b> Every change is dated before the start." in page
    room = c.get(f"/judge/{slug}").get_data(as_text=True)
    assert room.count("Built before the event?") == 1 and "wrote each one a plain explanation" in room


def test_founders_can_try_each_writer_on_one_team(app, monkeypatch):
    FakeGitHub(monkeypatch)
    real = FakeModels(monkeypatch)
    asked = []

    def models(model, messages, max_tokens, json_mode):
        if "Arbiter's writer" in messages[0]["content"]:
            asked.append(model)
            return {"text": json.dumps(STORY), "finish": "stop", "tokens_in": 9000, "tokens_out": 3000, "cached": 0, "cost_usd": 0.004}
        return real(model, messages, max_tokens, json_mode)
    monkeypatch.setattr(ai, "TRANSPORT", models)
    c, token, org, slug = live_event(app, n_teams=1)
    team = one("SELECT t.* FROM teams t JOIN events e ON e.id = t.event_id WHERE e.slug = ?", (slug,))
    founder = app.test_client()
    ftoken = sign_in(founder, "founder@arbiter.test")
    for key in ("deepseek", "gemini"):
        founder.post(f"/founders/teams/{team['id']}/story", data={"csrf": ftoken, "model": key})
    run_all("2026-12-05T10:00", rounds=5)
    assert {"deepseek/deepseek-v4.1-flash", "google/gemini-3.8-flash"} <= set(asked)
    page = founder.get(f"/founders/teams/{team['id']}/story?model=gemini").get_data(as_text=True)
    assert "Written by google/gemini-3.8-flash" in page and "The explanation for judges" in page
    assert c.get(f"/founders/teams/{team['id']}/story").status_code == 404           # founders only
    founder.post(f"/founders/teams/{team['id']}/story/use", data={"csrf": ftoken, "model": "gemini"})
    d = DB()
    assert writer.story_of(d, team["id"])["model"] == "google/gemini-3.8-flash"       # judges now read the chosen version
    d.close()
    assert c.post(f"/founders/teams/{team['id']}/story/use", data={"csrf": token, "model": "gemini"}).status_code == 404


def test_founders_can_write_every_teams_explanation_again(app, monkeypatch):
    FakeGitHub(monkeypatch)
    real = FakeModels(monkeypatch)
    asked = []

    def models(model, messages, max_tokens, json_mode):
        if "Arbiter's writer" in messages[0]["content"]:
            asked.append(model)
            return {"text": json.dumps(STORY), "finish": "stop", "tokens_in": 9000, "tokens_out": 3000, "cached": 0, "cost_usd": 0.004}
        return real(model, messages, max_tokens, json_mode)
    monkeypatch.setattr(ai, "TRANSPORT", models)
    c, token, org, slug = live_event(app, n_teams=2)
    run_all("2026-12-05T10:00")
    run_all("2026-12-06T09:20", rounds=60)
    first = len(asked)
    assert first == 2
    event = one("SELECT * FROM events WHERE slug = ?", (slug,))
    founder = app.test_client()
    ftoken = sign_in(founder, "founder@arbiter.test")
    assert "Write the judges' explanations" in founder.get("/founders/events").get_data(as_text=True)
    founder.post(f"/founders/events/{event['id']}/write-all", data={"csrf": ftoken})
    founder.post(f"/founders/events/{event['id']}/write-all", data={"csrf": ftoken})          # pressed twice: written once
    run_all("2026-12-06T09:40", rounds=10)
    assert len(asked) == first + 2 and set(asked) == {"anthropic/claude-haiku-5.5"}
    assert c.post(f"/founders/events/{event['id']}/write-all", data={"csrf": token}).status_code == 404     # founders only
