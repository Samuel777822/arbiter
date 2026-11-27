"""Where am I, and how do I get back? For every page: its sketch, whose view it is, and the page one step up.

Every page shows one of the six sketches (never none), a 'Back to …' link to its parent page and a plain label saying whose
view this is (organizer, judge, team, founder), so nobody wonders whether a page is meant for them."""
from __future__ import annotations

# working pages (forms, tables, the judging room): the drawing is fainter there, so it never competes with the work
QUIET = {"judge_home", "judge_team", "judge_teams", "judge_flags", "setup_page", "org_teams", "org_team", "org_results",
         "progress_page", "founders", "founders_events", "founders_quote", "founders_health", "founders_outbox", "team_round"}

ARTS = ("angel-relief", "guardian", "wing", "seal", "emblem")      # the woman angel is the main one, on most pages

ROLE_LABEL = {"organizer": "Organizer view", "judge": "Judge view", "team": "Team view", "founder": "Founder console",
              "public": "Public page"}

# endpoint -> (sketch, role, back label, back url pattern). The url pattern is filled from the page's own URL parts.
PLACES = {
    "landing": ("angel-relief", None, None, None),
    "how_it_works": ("angel-relief", None, None, None),
    "pricing": ("guardian", None, None, None),
    "about": ("guardian", None, None, None),
    "contact": ("angel-relief", None, None, None),
    "contact_send": ("angel-relief", None, None, None),
    "faq": ("guardian", None, None, None),
    "privacy": ("seal", None, None, None),
    "terms": ("seal", None, None, None),
    "demo": ("angel-relief", None, None, None),
    "login": ("angel-relief", None, "Home", "/"),
    "welcome": ("angel-relief", None, "Home", "/"),
    "organize": ("angel-relief", None, "Back", "/welcome"),
    "choose": ("angel-relief", None, "Home", "/"),
    "founders": ("seal", "founder", "Your roles", "/choose"),
    "founders_events": ("seal", "founder", "Founders' console", "/founders"),
    "founders_outbox": ("wing", "founder", "Founders' console", "/founders"),
    "founders_health": ("guardian", "founder", "Founders' console", "/founders"),
    "founders_story": ("angel-relief", "founder", "Hackathons", "/founders/events"),
    "founders_run_report": ("seal", "founder", "Hackathons", "/founders/events"),
    "founders_quote": ("seal", "founder", "Founders' console", "/founders"),
    "org_home": ("angel-relief", "organizer", "Your roles", "/choose"),
    "org_judges": ("guardian", "organizer", "Your hackathons", "/org/{slug}"),
    "org_people": ("wing", "organizer", "Your hackathons", "/org/{slug}"),
    "setup_page": ("wing", "organizer", "Your hackathons", "/org/{slug}"),
    "org_teams": ("seal", "organizer", "Your hackathons", "/org/{slug}"),
    "org_team": ("guardian", "organizer", "All teams", "/org/{slug}/e/{event_slug}/teams"),
    "org_results": ("angel-relief", "organizer", "All teams", "/org/{slug}/e/{event_slug}/teams"),
    "judge_home": ("angel-relief", "judge", "Your roles", "/choose"),
    "judge_teams": ("wing", "judge", "The ranking", "/judge/{slug}"),
    "judge_flags": ("seal", "judge", "The ranking", "/judge/{slug}"),
    "judge_team": ("guardian", "judge", "The ranking", "/judge/{slug}#team-{team_slug}"),
    "event_public": ("angel-relief", None, None, None),
    "team_join_page": ("wing", "team", "The hackathon", "/e/{slug}"),
    "team_home": ("angel-relief", "team", "The hackathon", "/e/{slug}"),
    "team_round": ("wing", "team", "Your team", "/e/{slug}/team"),
    "gallery": ("angel-relief", "public", None, None),
    "project_page": ("guardian", "public", "All projects", "/g/{slug}"),
    "progress_page": ("seal", None, "Home", "/home"),          # the page passes its own back link and label (it serves three roles)
}
SETUP_ART = ("angel-relief", "wing", "seal", "guardian", "angel-relief", "wing", "seal", "guardian", "guardian", "angel-relief", "seal")


def place(endpoint: str | None, args: dict | None) -> dict:
    args = dict(args or {})
    art, role, label, pattern = PLACES.get(endpoint or "", ("emblem", None, "Home", "/home"))
    if endpoint == "setup_page" and args.get("section"):
        from . import events as ev
        keys = list(ev.SECTION_KEYS)
        index = keys.index(args["section"]) + 1 if args["section"] in keys else 0
        art = SETUP_ART[index % len(SETUP_ART)]
        label, pattern = "Setup overview", "/org/{slug}/e/{event_slug}/setup"
    back = None
    if label and pattern:
        try:
            back = {"label": label, "url": pattern.format(**args)}
        except KeyError:
            back = {"label": "Home", "url": "/home"}
    return {"art": art, "role": role, "role_label": ROLE_LABEL.get(role or "", ""), "back": back,
            "quiet": (endpoint or "") in QUIET}
