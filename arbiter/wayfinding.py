"""Where am I, and how do I get back? For every page: its sketch, whose view it is, and the page one step up.

Every page shows one of the six sketches (never none), a 'Back to …' link to its parent page and a plain label saying whose
view this is (organizer, judge, team, founder), so nobody wonders whether a page is meant for them."""
from __future__ import annotations

# working pages (forms, tables, the judging room): the drawing is fainter there, so it never competes with the work
QUIET = {"judge_home", "judge_team", "judge_teams", "judge_flags", "setup_page", "org_teams", "org_team", "org_results",
         "progress_page", "founders", "founders_events", "founders_quote", "founders_health", "founders_outbox", "team_round"}

ARTS = ("arbiter", "emblem", "seal", "wing")    # 28 Nov: the Arbiter in the waves on first-look pages; elsewhere one white drawing

ROLE_LABEL = {"organizer": "Organizer view", "judge": "Judge view", "team": "Team view", "founder": "Founder console",
              "public": "Public page"}

# endpoint -> (sketch, role, back label, back url pattern). The url pattern is filled from the page's own URL parts.
PLACES = {
    "portal": ("arbiter", None, None, None),
    "landing": ("arbiter", None, None, None),
    "how_it_works": ("arbiter", None, None, None),
    "design_page": ("arbiter", None, None, None),
    "pricing": ("arbiter", None, None, None),
    "about": ("arbiter", None, None, None),
    "contact": ("arbiter", None, None, None),
    "contact_send": ("arbiter", None, None, None),
    "faq": ("arbiter", None, None, None),
    "privacy": ("arbiter", None, None, None),
    "terms": ("arbiter", None, None, None),
    "demo": ("arbiter", None, None, None),
    "login": ("arbiter", None, "Home", "/arbiter"),
    "welcome": ("arbiter", None, "Home", "/arbiter"),
    "organize": ("arbiter", None, "Back", "/welcome"),
    "choose": ("arbiter", None, "Home", "/arbiter"),
    "founders": ("seal", "founder", "Your roles", "/choose"),
    "founders_events": ("seal", "founder", "Founders' console", "/founders"),
    "founders_outbox": ("wing", "founder", "Founders' console", "/founders"),
    "founders_health": ("seal", "founder", "Founders' console", "/founders"),
    "founders_story": ("emblem", "founder", "Hackathons", "/founders/events"),
    "founders_run_report": ("seal", "founder", "Hackathons", "/founders/events"),
    "founders_quote": ("seal", "founder", "Founders' console", "/founders"),
    "org_home": ("emblem", "organizer", "Your roles", "/choose"),
    "org_judges": ("seal", "organizer", "Your hackathons", "/org/{slug}"),
    "org_people": ("wing", "organizer", "Your hackathons", "/org/{slug}"),
    "setup_page": ("wing", "organizer", "Your hackathons", "/org/{slug}"),
    "org_teams": ("seal", "organizer", "Your hackathons", "/org/{slug}"),
    "org_team": ("seal", "organizer", "All teams", "/org/{slug}/e/{event_slug}/teams"),
    "org_results": ("emblem", "organizer", "All teams", "/org/{slug}/e/{event_slug}/teams"),
    "judge_home": ("emblem", "judge", "Your roles", "/choose"),
    "judge_teams": ("wing", "judge", "The ranking", "/judge/{slug}"),
    "judge_flags": ("seal", "judge", "The ranking", "/judge/{slug}"),
    "judge_team": ("seal", "judge", "The ranking", "/judge/{slug}#team-{team_slug}"),
    "event_public": ("arbiter", None, None, None),
    "team_join_page": ("wing", "team", "The hackathon", "/e/{slug}"),
    "team_home": ("emblem", "team", "The hackathon", "/e/{slug}"),
    "team_round": ("wing", "team", "Your team", "/e/{slug}/team"),
    "team_project": ("wing", "team", "Overview", "/e/{slug}/team"),
    "team_members": ("seal", "team", "Overview", "/e/{slug}/team"),
    "team_share": ("emblem", "team", "Overview", "/e/{slug}/team"),
    "team_results": ("emblem", "team", "Overview", "/e/{slug}/team"),
    "certificate_check": ("arbiter", "public", None, None),
    "event_leaderboard": ("emblem", None, "The hackathon", "/e/{slug}"),
    "org_leaderboard": ("emblem", "organizer", "Results", "/org/{slug}/e/{event_slug}/results"),
    "org_certificates": ("seal", "organizer", "Results", "/org/{slug}/e/{event_slug}/results"),
    "gallery": ("arbiter", "public", None, None),
    "project_page": ("seal", "public", "All projects", "/g/{slug}"),
    "progress_page": ("seal", None, "Home", "/home"),          # the page passes its own back link and label (it serves three roles)
}
SETUP_ART = ("emblem", "wing", "seal", "emblem", "wing", "seal", "emblem", "wing", "seal", "emblem", "wing")


def place(endpoint: str | None, args: dict | None) -> dict:
    args = dict(args or {})
    art, role, label, pattern = PLACES.get(endpoint or "", ("emblem", None, "Home", "/home"))
    art = art if art in ARTS else "emblem"
    big = art == "arbiter"                       # 29 Nov: no angel; first-look pages show the Arbiter emblem, large
    art = {"arbiter": "emblem", "wing": "seal"}.get(art, art)
    if endpoint == "setup_page" and args.get("section"):
        from . import events as ev
        keys = list(ev.SECTION_KEYS)
        index = keys.index(args["section"]) + 1 if args["section"] in keys else 0
        art = {"wing": "seal"}.get(SETUP_ART[index % len(SETUP_ART)], SETUP_ART[index % len(SETUP_ART)])
        label, pattern = "Setup overview", "/org/{slug}/e/{event_slug}/setup"
    back = None
    if label and pattern:
        try:
            back = {"label": label, "url": pattern.format(**args)}
        except KeyError:
            back = {"label": "Home", "url": "/home"}
    return {"art": art, "role": role, "role_label": ROLE_LABEL.get(role or "", ""), "back": back,
            "quiet": (endpoint or "") in QUIET, "big": big}
