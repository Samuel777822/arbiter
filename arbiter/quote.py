"""The price of a hackathon, worked out from its setup. Founders see the typical and the worst case and decide the price.

The costs are MEASURED in the live tests (23 Nov, and Live Test 2 on 27 Nov) (real models on OpenRouter, in rupees, OpenRouter's fee included):
DeepSeek's report on a team ₹0.4-0.7 (Haiku's ₹0.5-1.0 when DeepSeek fails), Haiku reading the screenshots ₹0.07, Sonnet's
deep review ₹14.80-27.40. Watching commits during the event is estimated (≈ ₹0.06 a call) and counted for at most
WATCH_HOURS_CAP hours, so a long event (or a wrong date: the test's 3,201 hours once made it ₹300 a team) cannot inflate it.
Change only the numbers in COSTS."""
from __future__ import annotations

import math

from . import events as ev

COSTS = {                          # rupees. 27 Nov: re-measured in Live Test 2 (58 real calls)
    "review_typical": 0.7,         # DeepSeek's full report on one team (measured ₹0.14-2.03, most ₹0.4-0.9)
    "review_worst": 3.0,           # the biggest repository (₹2.03 measured) with room for a retry
    "vision": 0.1,                 # Haiku reads the live site's screenshots (measured ₹0.06-0.11)
    "vision_worst": 0.2,
    "watch_per_call": 0.15,        # DeepSeek reads a team's new commits (measured ₹0.07-0.23)
    "watch_per_call_worst": 0.35,  # five big diffs at the 40,000-character limit
    "watch_reads_max": 48,         # the engine reads a team's commits at most 48 times, at least an hour apart (engine.WATCH_AI_MAX)
    "watch_share_typical": 0.5,    # typical: new commits at about half of the allowed reads
    "writer_typical": 0.75,        # Haiku writes the judges' explanation for every team (measured ₹0.45-0.93)
    "writer_worst": 2.0,           # one failed attempt and a second one
    "rank_per_team": 0.2,          # Sonnet ranking every team from the short reports (measured ₹0.20)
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


def watch_reads(hours: float) -> float:
    """How many times the AI can read a team's commits: once an hour, at most watch_reads_max, however long the event."""
    return min(max(1.0, hours), COSTS["watch_reads_max"])


def watch_cost(hours: float, worst: bool) -> float:
    reads = watch_reads(hours)
    return reads * COSTS["watch_per_call_worst"] if worst else reads * COSTS["watch_share_typical"] * COSTS["watch_per_call"]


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
    watched = watch_reads(hours)
    base_typ = COSTS["review_typical"] + COSTS["vision"] + watch_cost(hours, False) + COSTS["writer_typical"]
    base_worst = COSTS["review_worst"] + COSTS["vision_worst"] + watch_cost(hours, True) + COSTS["writer_worst"]
    short = short_deep(setup)
    deep_typ = COSTS["deep_short"] if short else COSTS["deep_typical"]
    deep_worst = COSTS["deep_short"] * 1.25 if short else COSTS["deep_worst"]
    typical = teams * (base_typ + COSTS["rank_per_team"]) + deep * deep_typ
    worst = (teams * (base_worst + COSTS["rank_per_team_worst"]) + deep * deep_worst) * COSTS["safety"]
    per_team = team_plan(setup, deep=deep)["suggested"]          # 27 Nov: each team pays; worst cost per team + 20% profit
    revenue = per_team * teams
    saving = deep * (COSTS["deep_typical"] - COSTS["deep_short"])
    return {"teams": teams, "hours": round(hours), "watched_hours": round(watched), "shortlist": deep, "deep_short": short,
            "typical": round(typical), "worst": round(worst),
            "per_team": per_team, "min_fee": 0, "revenue": round(revenue),
            "profit_worst": round(revenue - worst), "profit_typical": round(revenue - typical), "short_saving": round(saving),
            "lines": [("Every team: watching, testing, the full report and the judges' explanation", round(teams * base_worst * COSTS["safety"]),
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
            ("Reading a team's new commits during the event, at most once an hour", "DeepSeek",
             f"₹{c['watch_per_call']:.2f} a read (up to ₹{c['watch_per_call_worst']:.2f}); at most {c['watch_reads_max']} reads a team, "
             f"however long the event"),
            ("Writing the explanation judges read", "Haiku", f"₹{c['writer_typical']:.2f} a team (up to ₹{c['writer_worst']:.2f})"),
            ("Ranking every team from its short report", "Sonnet", f"₹{c['rank_per_team']:.2f} a team"),
            ("The deep review: a closer look at a top team, every check verified, a five-minute brief", "Sonnet",
             f"₹{c['deep_typical']:.0f} a team (measured ₹14.70-34.10)"),
            ("Optional: a shorter deep review that checks the first report instead of rewriting it", "Sonnet",
             f"₹{c['deep_short']:.0f} a team (not used unless chosen)")]


# ---------------------------------------------------------------- 27 Nov: teams pay, the organizer pays nothing
PROFIT = 0.20                      # at least 20% profit on the worst case
ROUND_TO = 5                       # prices end in 0 or 5


def teams_range(setup: dict) -> tuple[int, int]:
    e = setup["event"]
    most = int(e.get("expected_teams_max") or e.get("expected_teams_min") or 50)
    fewest = int(e.get("expected_teams_min") or most)
    return max(1, min(fewest, most)), max(1, most)


def team_plan(setup: dict, price: int | None = None, deep: int | None = None) -> dict:
    """What ONE team costs us, part by part (typical and worst), the price with 20% profit on top, and what we collect and
    keep if the fewest, the expected or the most teams join. Each team pays when it joins; the organizer pays nothing.

    The deep reviews are a fixed cost for the whole hackathon, shared by the teams: the fewer teams join, the bigger each
    team's share. So the price is worked out at the FEWEST teams the organizer expects, in the worst case."""
    c = COSTS
    e = setup["event"]
    fewest, most = teams_range(setup)
    hours = ev.hours_between(e.get("starts_at", ""), e.get("ends_at", ""))
    watched = watch_reads(hours)
    n_deep = deep if deep is not None else deep_count(setup, most)
    short = short_deep(setup)
    deep_typ = c["deep_short"] if short else c["deep_typical"]
    deep_worst = c["deep_short"] * 1.25 if short else c["deep_worst"]
    own = [  # what each team costs by itself: (what, typical ₹, worst ₹, how)
        ("Reading its code and writing its report", c["review_typical"], c["review_worst"], "DeepSeek; Haiku if it fails"),
        ("Opening its live site on a computer and a phone", c["vision"], c["vision_worst"], "Haiku reads the screenshots"),
        ("Reading its new commits during the event", watch_cost(hours, False), watch_cost(hours, True),
         f"at most {round(watched)} reads, an hour or more apart"),
        ("Its part in ranking every team", c["rank_per_team"], c["rank_per_team_worst"], "Sonnet ranks all teams together"),
        ("The explanation its judges read", c["writer_typical"], c["writer_worst"], "Haiku writes it after the ranking"),
    ]
    own_typ = sum(x[1] for x in own)
    own_worst = sum(x[2] for x in own)

    def deep_share(teams, worst):
        n = min(n_deep, teams)
        return n * (deep_worst if worst else deep_typ) / teams

    cost_typ = own_typ + deep_share(most, False)                 # usual: the expected teams, typical costs
    cost_worst = own_worst + deep_share(fewest, True)            # careful: the fewest teams, worst costs
    exact = cost_worst * (1 + PROFIT)
    from_costs = max(ROUND_TO, math.ceil(exact / ROUND_TO) * ROUND_TO)
    suggested = max(c["floor_per_team"], from_costs)
    chosen = suggested if price is None else int(price)

    def scenario(label, teams):
        n = min(n_deep, teams)
        collect = chosen * teams
        worst = teams * own_worst + n * deep_worst
        typical = teams * own_typ + n * deep_typ
        return {"label": label, "teams": teams, "deep": n, "collect": round(collect), "cost_typ": round(typical),
                "cost_worst": round(worst), "keep_worst": round(collect - worst), "keep_typ": round(collect - typical),
                "margin_worst": round(100 * (collect - worst) / collect) if collect else 0}
    middle = round((fewest + most) / 2)
    scenarios = [scenario("Fewest expected", fewest)] + ([scenario("Halfway", middle)] if fewest < middle < most else []) + \
                [scenario("Most expected", most)]
    return {"fewest": fewest, "most": most, "hours": round(hours), "watched": round(watched), "deep": n_deep, "short": short,
            "deep_typ": deep_typ, "deep_worst": deep_worst, "own": [(w, round(t, 2), round(x, 2), how) for w, t, x, how in own],
            "own_typ": round(own_typ, 2), "own_worst": round(own_worst, 2),
            "deep_share_typ": round(deep_share(most, False), 2), "deep_share_worst": round(deep_share(fewest, True), 2),
            "cost_typ": round(cost_typ, 2), "cost_worst": round(cost_worst, 2), "exact": round(exact, 2), "from_costs": from_costs,
            "floor": c["floor_per_team"], "suggested": suggested, "price": chosen, "profit_pct": round(PROFIT * 100),
            "scenarios": scenarios}


def organizer_message(event: dict, org: dict, plan: dict, setup_url: str, signer: str = "") -> str:
    """The message to the organizer about the price: plain, complete, ready to copy or email."""
    who = (org.get("contact_name") or "").split(" ")[0] or "there"
    lines = [
        f"Hi {who},",
        "",
        f"Thank you for setting up {event['name']} on Arbiter. Here is how it works and what it costs.",
        "",
        "Your organization pays nothing.",
        f"Each team pays ₹{plan['price']} once, when it joins with your event code.",
        "",
        "For that, Arbiter:",
        "• reads every team's code and its commits during the event,",
        "• tests the app on a clean computer and opens the live site on a computer and a phone,",
        "• writes a short, plain report on every team with a score on your own criteria,",
        f"• ranks all the teams and takes a closer look at the top {plan['deep']}, with questions for your judges.",
        "Your judges get a judging room with everything ready after the deadline. Your judges' scores decide; Arbiter only recommends.",
        "",
        f"This is based on what you told us: {plan['fewest']}{'–' + str(plan['most']) if plan['most'] != plan['fewest'] else ''} teams, "
        f"a closer look at the top {plan['deep']}"
        + (f", from {event['starts_at'].replace('T', ' ')} to {event['ends_at'].replace('T', ' ')}" if event.get("starts_at") and event.get("ends_at") else "")
        + ".",
        "",
        f"To accept and open the hackathon to teams: {setup_url}",
        "",
        f"— {signer or 'The Arbiter team'}, Arbiter by Agent Daemon",
    ]
    return "\n".join(lines)
