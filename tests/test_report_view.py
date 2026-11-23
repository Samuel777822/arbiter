"""24 Nov: the report judges read: every score shown with its weight, points and reason; a four-part brief in plain words;
the user's journey as steps; an architecture diagram drawn top to bottom that stays readable."""
import re

from arbiter import engine, prompts, reports

SETUP = {"criteria": [{"name": "It works", "description": "", "weight": 25}, {"name": "Fits the brief", "description": "", "weight": 20},
                      {"name": "Presentation", "description": "", "weight": 10}]}


def test_the_breakdown_shows_every_score_and_adds_up_to_the_total():
    data = {"criteria": [{"name": "it works", "score": 8, "reason": "The site opens and search works."},
                         {"name": "Fits the brief", "score": 5, "reason": "Half the brief."}]}
    b = reports.score_breakdown(SETUP, data)
    assert b["total"] == engine.score_of(SETUP, data) == 67                     # (25*8 + 20*5) / 45 * 10 = 66.7
    works, fits, pres = b["rows"]
    assert works["score_txt"] == "8" and works["weight"] == 25 and works["reason"] == "The site opens and search works."
    assert abs(works["points"] + fits["points"] - b["total"]) <= 1
    assert pres["score"] is None and pres["score_txt"] == "—" and pres["reason"] == "Not scored by Arbiter."


def test_the_brief_has_four_parts_from_any_kind_of_report():
    new = reports.brief_of({"judge_brief": {"what_it_is": ["A Bible study app"], "what_works": ["Search"], "what_doesnt": ["No login"],
                                            "ask_them": ["a", "b", "c", "d"]}})
    assert new["what_it_is"] == ["A Bible study app"] and new["ask_them"] == ["a", "b", "c"] and not new["old_text"]
    old = reports.brief_of({"judge_brief": "Para one.\nPara two.", "plain_summary": "S.", "strengths": ["x"], "weaknesses": ["y"],
                            "questions": ["q"]})
    assert old["what_it_is"] == ["S."] and old["what_works"] == ["x"] and old["what_doesnt"] == ["y"] and old["old_text"]
    base = reports.brief_of({"brief": {"what_it_is": ["B"], "what_works": [], "what_doesnt": []}, "strengths": ["s"]})
    assert base["what_it_is"] == ["B"] and base["what_works"] == ["s"]


def test_the_journey_puts_the_screenshots_beside_the_first_steps():
    steps = reports.journey({"how_it_works": ["Opens the site", "Types a verse", "Reads the notes"]},
                            {"screens": {"desktop": "k1", "mobile": "k2"}}, "T1")
    assert [s["text"] for s in steps] == ["Opens the site", "Types a verse", "Reads the notes"]
    assert steps[0]["shot"] == "/screens/T1/desktop" and steps[1]["view"] == "mobile" and "shot" not in steps[2]


def _boxes(svg):
    return [tuple(float(v) for v in m) for m in re.findall(r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)" rx="10"', svg)]


def test_the_architecture_is_drawn_top_to_bottom_without_overlaps():
    arch = {"components": [{"id": "c1", "name": "Bible reading web app with notes", "kind": "frontend", "tech": "React + Vite"},
                           {"id": "c2", "name": "API server", "kind": "backend", "tech": "Flask"},
                           {"id": "c3", "name": "Database", "kind": "database", "tech": "SQLite"},
                           {"id": "c4", "name": "AI explanations", "kind": "ai", "tech": "OpenAI"},
                           {"id": "c5", "name": "Bible text service", "kind": "external_api", "tech": "bible-api.com"},
                           {"id": "c6", "name": "Payments", "kind": "external_api", "tech": "Stripe"}],
             "links": [{"from": "c1", "to": "c2", "label": "asks for verses"}, {"from": "c2", "to": "c3"}, {"from": "c2", "to": "c4"},
                       {"from": "c2", "to": "c5", "label": "fetches chapters"}]}
    svg = reports.arch_svg(arch)
    assert reports.arch_links(arch)[0] == "Bible reading web app with notes → API server: asks for verses"
    assert svg.startswith("<svg viewBox=\"0 0 360 ") and "PEOPLE USING IT" in svg and "asks for verses" not in svg and "WHAT USERS SEE" in svg and "SERVER" in svg
    boxes = _boxes(svg)
    assert len(boxes) == 7                                                      # the 6 parts + the people using it
    for i, (x, y, w, h) in enumerate(boxes):
        assert x >= 0 and x + w <= 360
        for (x2, y2, w2, h2) in boxes[i + 1:]:
            assert x + w <= x2 or x2 + w2 <= x or y + h <= y2 or y2 + h2 <= y   # no two boxes overlap
    tops = {name: y for (x, y, w, h), name in zip(boxes, ["user", "front", "back", "d1", "d2", "d3", "d4"])}
    assert tops["user"] < tops["front"] < tops["back"] < tops["d1"]           # people at the top, data at the bottom
    assert ">Bible reading<" in svg and ">web app with…<" in svg              # a long name wraps onto two lines
    assert svg.count("marker-end") + svg.count("marker-start") == 5           # 4 links + people → the app
    assert reports.arch_svg({}) == ""


def test_without_links_each_layer_points_to_the_next():
    svg = reports.arch_svg({"components": [{"id": "a", "name": "App", "kind": "frontend"}, {"id": "b", "name": "Server", "kind": "backend"}]})
    assert svg.count("marker-end") == 2                                         # people → app → server


def test_the_prompts_ask_for_plain_words_explained_terms_and_short_bullets():
    assert "knows NOTHING about the project's topic" in prompts.PRINCIPLES and "John 3 (a chapter" in prompts.PRINCIPLES
    shape = prompts.REPORT_SHAPE
    for key in ('"brief"', '"what_it_is"', '"what_works"', '"what_doesnt"', '"glossary"'):
        assert key in shape, key
    system, user = prompts.deep_prompt("<rulebook/>", "<team_data/>", "<facts/>", {}, [], 0)
    assert '"ask_them"' in user and "under 220 words" in user and "Keep your full, careful review" in user
