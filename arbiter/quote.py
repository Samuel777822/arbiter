"""The price of a hackathon, worked out from its setup. Founders see the typical and the worst case and decide the price.

Per-team costs come from the model research of 22 Nov 2026 (OpenRouter prices: DeepSeek V4.1 Flash for watching and reviewing,
Haiku 5.5 for screenshots, Sonnet 5.5 for the shortlist choice and deep reviews), in rupees, OpenRouter's fee included.
Re-measure after the first real event and change only the numbers in COSTS."""
from __future__ import annotations

import math

from . import events as ev

COSTS = {                         # rupees
    "base_typical": 2.6,          # per team: watching, full review, app check (24 h event)
    "base_worst": 13.9,           # per team, worst case (48 h, huge repo, retries)
    "watch_per_hour_worst": 0.09, # extra watching per hour beyond 24 h, worst case
    "deep_typical": 27.0,         # one Sonnet deep review
    "deep_worst": 47.0,
    "select_per_team_typical": 0.45,  # Sonnet reading every team's short report to pick the shortlist
    "select_per_team_worst": 0.75,
    "safety": 1.2,                # +20% on the worst case
    "margin": 0.6,                # suggested price: the worst case is at most 60% of the price
    "floor_per_team": 40,         # never suggest less than this per team
    "min_fee": 2000,              # per event, so small hackathons still cover the deep reviews
    "border_buffer": 0.2,         # check the teams just below the cut-off too
    "flag_reserve": 5,            # teams sent to a deep review because of a warning flag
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


def estimate(setup: dict) -> dict:
    e = setup["event"]
    teams = int(e.get("expected_teams_max") or e.get("expected_teams_min") or 50)
    hours = ev.hours_between(e.get("starts_at", ""), e.get("ends_at", ""))
    deep = deep_count(setup, teams)
    extra_hours = max(0.0, hours - 24)
    base_typ = COSTS["base_typical"] * max(1.0, hours / 24) ** 0.5
    base_worst = COSTS["base_worst"] + COSTS["watch_per_hour_worst"] * extra_hours
    typical = teams * (base_typ + COSTS["select_per_team_typical"]) + deep * COSTS["deep_typical"]
    worst = (teams * (base_worst + COSTS["select_per_team_worst"]) + deep * COSTS["deep_worst"]) * COSTS["safety"]
    per_team = max(COSTS["floor_per_team"], math.ceil(worst / teams / COSTS["margin"] / 10) * 10)
    revenue = max(per_team * teams, COSTS["min_fee"])
    return {"teams": teams, "hours": round(hours), "shortlist": deep,
            "typical": round(typical), "worst": round(worst),
            "per_team": per_team, "min_fee": COSTS["min_fee"], "revenue": round(revenue),
            "profit_worst": round(revenue - worst), "profit_typical": round(revenue - typical),
            "lines": [("Every team: watching, testing and the full report", round(teams * base_worst * COSTS["safety"]),
                       f"{teams} teams × ₹{base_worst:.1f}"),
                      ("Choosing the shortlist", round(teams * COSTS["select_per_team_worst"] * COSTS["safety"]),
                       f"{teams} short reports read"),
                      ("Deep reviews", round(deep * COSTS["deep_worst"] * COSTS["safety"]), f"{deep} teams × ₹{COSTS['deep_worst']:.0f}")]}
