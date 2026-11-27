"""The price of a hackathon, worked out from its setup. Founders see the typical and the worst case and decide the price.

The costs are MEASURED in the 23 Nov 2026 live test (real models on OpenRouter, in rupees, OpenRouter's fee included):
DeepSeek's report on a team ₹0.4-0.7 (Haiku's ₹0.5-1.0 when DeepSeek fails), Haiku reading the screenshots ₹0.07, Sonnet's
deep review ₹14.80-27.40. Watching commits during the event is estimated (≈ ₹0.06 a call) and counted for at most
WATCH_HOURS_CAP hours, so a long event (or a wrong date: the test's 3,201 hours once made it ₹300 a team) cannot inflate it.
Change only the numbers in COSTS."""
from __future__ import annotations

import math

from . import events as ev

COSTS = {                          # rupees
    "review_typical": 0.6,         # DeepSeek's full report on one team (measured ₹0.4-0.7)
    "review_worst": 1.5,           # a cut-off answer retried, then Haiku (measured ₹0.5-1.0) + spare
    "vision": 0.1,                 # Haiku reads the live site's screenshots (measured ₹0.07)
    "vision_worst": 0.2,
    "watch_per_call": 0.06,        # DeepSeek reads a team's new commits (estimated)
    "watch_calls_per_hour": 1,     # typical: commits in half of the 30-minute checks
    "watch_calls_per_hour_worst": 2,
    "watch_hours_cap": 48,         # watching is counted for at most 48 hours, however long the event
    "rank_per_team": 0.2,          # Sonnet ranking every team from the short reports
    "rank_per_team_worst": 0.3,
    "deep_typical": 25.0,          # one Sonnet deep review (measured ₹14.70-34.10 on 27 Nov; capped at ~100K tokens: about ₹29)
    "deep_worst": 35.0,            # the cap (100K tokens in) plus the longest answer we allow, with room for one retry of it
    "deep_short": 12.0,            # optional shorter deep review (Sonnet checks the first report instead of rewriting it)
    "safety": 1.2,                 # +20% on the worst case
    "margin": 0.6,                 # suggested price: the worst case is at most 60% of the price
    "floor_per_team": 40,          # never suggest less than this per team
    "min_fee": 2000,               # per event, so small hackathons still cover the deep reviews
    "border_buffer": 0.2,          # check the teams just below the cut-off too
    "flag_reserve": 5,             # teams sent to a deep review because of a warning flag
}


def top_picks(setup: dict) -> int:
    """K: how many winners Arbiter recommends at the very top (the organizer's biggest 'winners' level, else 3)."""
    return max([p["places"] for p in setup["prizes"] if p["kind"] == "winner"] or [3])


def deep_count(setup: dict, teams: int) -> int:
    """N: how many teams get the Sonnet deep review. The organizer's own number when they chose one (never shrunk to save
    money: only limited by how many teams there are), else the default worked out from their prize levels."""
    chosen = int(setup["event"].get("max_deep_reviews") or 0)
    return max(1, min(teams, chosen)) if chosen else shortlist_size(setup, teams)


def shortlist_size(setup: dict, teams: int) -> int:
    """The default N: the biggest recognition level + a border buffer + track/sponsor winners + flags."""
    prizes = setup["prizes"]
    top = max([p["places"] for p in prizes if p["kind"] in ("winner", "mention", "special")] or [3])
    track_places = sum(p["places"] for p in prizes if p["kind"] in ("track", "sponsor"))
    size = top + math.ceil(top * COSTS["border_buffer"]) + track_places + COSTS["flag_reserve"]
    return max(1, min(teams, size))


def short_deep(setup: dict) -> bool:
    return bool(setup.get("settings", {}).get("deep_short"))


def estimate(setup: dict) -> dict:
    e = setup["event"]
    teams = int(e.get("expected_teams_max") or e.get("expected_teams_min") or 50)
    hours = ev.hours_between(e.get("starts_at", ""), e.get("ends_at", ""))
    deep = deep_count(setup, teams)
    watched = min(hours, COSTS["watch_hours_cap"])
    watch_typ = COSTS["watch_per_call"] * COSTS["watch_calls_per_hour"] * watched
    watch_worst = COSTS["watch_per_call"] * COSTS["watch_calls_per_hour_worst"] * watched
    base_typ = COSTS["review_typical"] + COSTS["vision"] + watch_typ
    base_worst = COSTS["review_worst"] + COSTS["vision_worst"] + watch_worst
    short = short_deep(setup)
    deep_typ = COSTS["deep_short"] if short else COSTS["deep_typical"]
    deep_worst = COSTS["deep_short"] * 1.25 if short else COSTS["deep_worst"]
    typical = teams * (base_typ + COSTS["rank_per_team"]) + deep * deep_typ
    worst = (teams * (base_worst + COSTS["rank_per_team_worst"]) + deep * deep_worst) * COSTS["safety"]
    per_team = max(COSTS["floor_per_team"], math.ceil(worst / teams / COSTS["margin"] / 10) * 10)
    revenue = max(per_team * teams, COSTS["min_fee"])
    saving = deep * (COSTS["deep_typical"] - COSTS["deep_short"])
    return {"teams": teams, "hours": round(hours), "watched_hours": round(watched), "shortlist": deep, "deep_short": short,
            "typical": round(typical), "worst": round(worst),
            "per_team": per_team, "min_fee": COSTS["min_fee"], "revenue": round(revenue),
            "profit_worst": round(revenue - worst), "profit_typical": round(revenue - typical), "short_saving": round(saving),
            "lines": [("Every team: watching, testing and the full report", round(teams * base_worst * COSTS["safety"]),
                       f"{teams} teams × ₹{base_worst:.2f}"),
                      ("Ranking every team", round(teams * COSTS["rank_per_team_worst"] * COSTS["safety"]),
                       f"{teams} short reports read"),
                      ("Deep reviews" + (" (shorter)" if short else ""), round(deep * deep_worst * COSTS["safety"]),
                       f"{deep} teams × ₹{deep_worst:.0f}")],
            "table": cost_table(watched)}


def cost_table(watched_hours: float) -> list[tuple[str, str, str]]:
    """What each part costs us, in plain words: (what, model, rupees)."""
    c = COSTS
    return [("Reading a team's code and writing its full report", "DeepSeek (Haiku if it fails)",
             f"₹{c['review_typical']:.2f} a team (up to ₹{c['review_worst']:.2f})"),
            ("Looking at the team's live site on a computer and a phone", "Haiku", f"₹{c['vision']:.2f} a team"),
            ("Reading new commits every 30 minutes during the event", "DeepSeek",
             f"₹{c['watch_per_call']:.2f} a check; about ₹{c['watch_per_call'] * c['watch_calls_per_hour'] * watched_hours:.2f} "
             f"a team here (counted for at most {c['watch_hours_cap']} hours)"),
            ("Ranking every team from its short report", "Sonnet", f"₹{c['rank_per_team']:.2f} a team"),
            ("The deep review: a closer look at a top team, every check verified, a five-minute brief", "Sonnet",
             f"₹{c['deep_typical']:.0f} a team (measured ₹14.80-27.40)"),
            ("Optional: a shorter deep review that checks the first report instead of rewriting it", "Sonnet",
             f"₹{c['deep_short']:.0f} a team (not used unless chosen)")]
