"""23 Nov: the price uses the costs measured in the live test, watching is capped for long events, N deep reviews are charged
at ~₹25 each, and the shorter deep review is only an option (with its saving), never used silently."""
import json

from arbiter import ai, engine, prompts, quote
from arbiter.db import DB
from tests.conftest import sign_in
from tests.test_engine import FakeGitHub, FakeModels, live_event, one, run_all


def setup(teams, hours, deep=0, prizes=None, short=False):
    end = {24: "2026-12-06T09:00", 3201: "2027-04-18T18:00"}[hours]
    return {"event": {"expected_teams_max": teams, "starts_at": "2026-12-05T09:00", "ends_at": end, "max_deep_reviews": deep},
            "prizes": prizes or [{"places": 3, "kind": "winner"}], "settings": {"deep_short": short}}


def test_a_long_event_no_longer_inflates_the_price():
    """The 23 Nov test: 10 teams, fake dates 3,201 hours apart, 9 deep reviews: the quote said ₹690 a team (₹300 of watching)."""
    est = quote.estimate(setup(10, 3201, deep=9))
    assert est["watched_hours"] == 48
    base_line = est["lines"][0]
    assert base_line[1] / 10 == 26.4                     # every team's own work at worst, +20% safety: (3 + 0.2 + 48 reads × 0.35 + 2) × 1.2
    assert quote.estimate(setup(10, 24, deep=9))["lines"][0][1] < base_line[1]          # a long event costs no more than 48 reads
    assert est["lines"][2][2] == "9 teams × ₹35"                              # the deep reviews are the real cost, shown
    assert est["per_team"] < 100


def test_200_teams_with_the_top_25_deep_reviewed():
    est = quote.estimate(setup(200, 24, deep=25))
    assert est["shortlist"] == 25
    assert est["typical"] == 1335                                             # 200 × ₹3.55 (with the writer) + 25 × ₹25
    assert est["per_team"] == 40 and est["revenue"] == 8000 and est["profit_worst"] > 3000
    bigger = quote.estimate(setup(200, 24, deep=50))
    assert bigger["typical"] - est["typical"] == 25 * 25                       # each extra deep review is charged ~₹25
    assert bigger["shortlist"] == 50                                           # never shrunk


def test_the_cost_table_is_in_plain_words_with_the_measured_numbers():
    table = quote.cost_table(24)
    whats = " ".join(row[0] for row in table)
    assert "Reading a team's code" in whats and "live site" in whats and "Ranking every team" in whats and "deep review" in whats
    deep = next(row for row in table if row[0].startswith("The deep review"))
    assert "₹25" in deep[2] and "14.70-34.10" in deep[2]
    assert any("not used unless chosen" in row[2] for row in table)
    assert any(row[0] == "Writing the explanation judges read" and "₹0.75" in row[2] for row in table)
    assert any("at most 48 reads a team" in row[2] for row in table)


def test_the_shorter_deep_review_is_an_option_with_its_saving_and_off_by_default():
    est = quote.estimate(setup(200, 24, deep=25))
    assert est["deep_short"] is False and est["short_saving"] == 25 * 13
    short = quote.estimate(setup(200, 24, deep=25, short=True))
    assert short["typical"] == est["typical"] - 25 * 13 and "(shorter)" in short["lines"][2][0]
    s1, u1 = prompts.deep_prompt("r", "t", "f", {}, [], 0)
    s2, u2 = prompts.deep_prompt("r", "t", "f", {}, [], 0, short=True)
    assert "SHORTER REVIEW" not in u1 and "Shape:" in u1                      # the full rewrite stays the default
    assert "SHORTER REVIEW" in u2 and "Shape:" not in u2


def test_the_founder_chooses_the_shorter_review_on_the_quote_page(app, monkeypatch):
    from tests.test_setup import approved_org, new_event
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    founder = app.test_client()
    ftoken = sign_in(founder, "founder@arbiter.test")
    page = founder.get(f"/founders/quote/{e['id']}").get_data(as_text=True)
    assert "What one team costs us" in page and "Off unless you tick it" in page and "The message to the organizer" in page
    assert "Each team pays to join; the organizer pays nothing." in page and "What we collect and keep" in page
    founder.post(f"/founders/quote/{e['id']}", data={"csrf": ftoken, "per_team": "40", "min_fee": "2000", "deep": "20"})
    assert json.loads(one("SELECT settings FROM events WHERE id = ?", (e["id"],))["settings"])["deep_short"] is False
    founder.post(f"/founders/quote/{e['id']}", data={"csrf": ftoken, "per_team": "40", "min_fee": "2000", "deep": "20", "deep_short": "1"})
    assert json.loads(one("SELECT settings FROM events WHERE id = ?", (e["id"],))["settings"])["deep_short"] is True


def test_a_shorter_deep_review_keeps_the_rest_of_the_first_report(app, monkeypatch):
    FakeGitHub(monkeypatch)
    real = FakeModels(monkeypatch)

    def short_deep(model, messages, max_tokens, json_mode):
        if "SHORTER REVIEW" in messages[1]["content"][0]["text"]:
            assert max_tokens == 6000
            return {"text": json.dumps({"judge_brief": {"what_it_is": ["x"], "what_works": [], "what_doesnt": [], "ask_them": []},
                                        "corrections": [], "criteria": [{"name": "It works", "score": 3, "reason": "r"}], "flags": []}),
                    "finish": "stop", "tokens_in": 10, "tokens_out": 10, "cached": 0, "cost_usd": 0.1}
        return real(model, messages, max_tokens, json_mode)
    monkeypatch.setattr(ai, "TRANSPORT", short_deep)
    c, token, org, slug = live_event(app, n_teams=1)
    d = DB()
    d.run("UPDATE events SET settings = ? WHERE slug = ?", (json.dumps({"deep_short": True}), slug))
    d.commit()
    d.close()
    run_all("2026-12-05T10:00")
    run_all("2026-12-06T09:20", rounds=40)
    body = json.loads(one("SELECT body FROM reports WHERE kind = 'deep'")["body"])
    assert body["judge_brief"]["what_it_is"] == ["x"] and body["checks"] and body["questions"] == ["q1", "q2", "q3"]
    assert one("SELECT score FROM reports WHERE kind = 'deep'")["score"] == 30


def test_the_price_is_the_worst_cost_per_team_at_the_fewest_teams_plus_20_percent():
    """27 Nov: teams pay. 10 teams, 5 deep reviews, 10 hours: one team costs ₹9.00 itself at worst (report ₹3, screenshots
    ₹0.20, 10 commit reads × ₹0.35, ranking ₹0.30, the judges' explanation ₹2), plus 5 × ₹35 deep reviews shared by 10 teams
    (₹17.50): ₹26.50. With 20% profit ₹31.80, rounded up to ₹35; our floor makes it ₹40."""
    s = {"event": {"expected_teams_min": 10, "expected_teams_max": 10, "starts_at": "2026-11-27T13:00", "ends_at": "2026-11-27T23:00",
                   "max_deep_reviews": 5}, "prizes": [{"places": 3, "kind": "winner"}], "settings": {}}
    p = quote.team_plan(s)
    assert (p["cost_worst"], p["exact"], p["from_costs"], p["suggested"]) == (26.5, 31.8, 35, 40)
    assert p["scenarios"][0]["collect"] == 400 and p["scenarios"][0]["margin_worst"] >= 20
    few = quote.team_plan({**s, "event": {**s["event"], "expected_teams_min": 4, "expected_teams_max": 40}})
    assert few["deep_share_worst"] == round(4 * 35 / 4, 2)                   # only 4 teams join: they carry the 4 deep reviews
    assert few["from_costs"] >= 40 and all(x["margin_worst"] >= 20 for x in few["scenarios"])
    msg = quote.organizer_message({"name": "Test", "starts_at": "", "ends_at": ""}, {"contact_name": "Asha Rao"}, p, "https://x/review")
    assert msg.startswith("Hi Asha,") and "Your organization pays nothing." in msg and "Each team pays ₹40 once" in msg


def test_the_organizer_message_never_shows_our_costs_or_profit():
    s = {"event": {"name": "RevHack", "expected_teams_min": 10, "expected_teams_max": 10, "starts_at": "2026-12-05T09:00",
                   "ends_at": "2026-12-06T09:00", "max_deep_reviews": 5}, "prizes": [{"places": 3, "kind": "winner"}], "settings": {}}
    p = quote.team_plan(s, price=55)
    msg = quote.organizer_message(s["event"], {"contact_name": "Asha"}, p, "https://x/review")
    assert "₹55" in msg
    for secret in (f"{p['cost_worst']:.2f}", f"{p['cost_typ']:.2f}", f"{p['exact']:.2f}", "20%", "profit", "costs us", "worst", "typical"):
        assert secret not in msg, secret
