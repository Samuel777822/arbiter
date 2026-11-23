# Arbiter

An AI judging assistant for hackathons, by Agent Daemon (**arbiter.agentdaemon.xyz**). Arbiter watches every team's work
during the event, freezes each team's code at the deadline, builds, tests and opens every app, and gives judges a calm,
simple report on each team: what it is, whether it works (with evidence), how it is built, what to ask. It recommends a
shortlist; **the judges decide**.

## Try it on your laptop

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python run_local.py            # http://localhost:8800 (web + worker in one)
.venv/Scripts/python seed_demo.py            # a complete judged demo hackathon from real public repos
```

Put your settings in `.env` (see `.env.example`; never commit it). On a laptop:
- the **test sign-in** on the login page lets you be anyone (refused in production and from anything but localhost);
- with no `OPENROUTER_API_KEY`, **demo mode** writes reports from the measured facts, free;
- emails are kept in the founders' console ("Emails sent") instead of being sent.

Tests: `.venv/Scripts/python -m pytest -q`

A full rehearsal through the real pages (organizer with 3 judges, founder, two teams from real repositories, "end it now",
the engine with the real GitHub runner) on its own database: `.venv/Scripts/python rehearse.py` (`--report` reprints the last
one). On the laptop, founders also get an **End it now (test)** button on each open hackathon; it never exists on the real site.

## How a hackathon flows

1. An organizer asks to join; a founder approves. The organization keeps its own **judge list** and **co-organizers**.
2. The organizer sets up the hackathon in ten sections (any kind: open theme, problem statements, tracks, sponsor
   challenges, a mix, startup-style), asks for a price; founders price it; the organizer accepts.
3. Teams join with the event code, create or join a team, give their GitHub repo and live link, and submit each round.
4. **The engine** (`arbiter/engine.py`, run by `worker.py`):
   - live: every 30 minutes each team's new commits are read (DeepSeek keeps notes);
   - each deadline: every team's code is **frozen at its deadline commit** (later commits are shown, not judged);
   - after the last deadline: facts (commits, who built what, code written before the start, stack, AI services really
     used, committed keys), a build/test/screenshot check on GitHub Actions, Haiku reads the screenshots, DeepSeek writes
     every team's report, Sonnet reads all reports in groups of 25 to pick the shortlist, and deep-reviews it.
5. Judges get the recommended teams first, a five-minute brief and three questions per team, and score each criterion.
6. Organizers see the judges' scores beside Arbiter's, give prizes, publish; every project gets a permanent public page.

## The models (OpenRouter)

| Job | Model | Setting |
| --- | --- | --- |
| Watching commits, every team's report | DeepSeek V4.1 Flash (fallback Haiku 5.5) | `ARBITER_MODEL_WATCH`, `ARBITER_MODEL_REVIEW` |
| Reading the live site's screenshots | Haiku 5.5 | `ARBITER_MODEL_VISION` |
| Choosing the shortlist, deep reviews | Sonnet 5.5 | `ARBITER_MODEL_SELECT`, `ARBITER_MODEL_DEEP` |

Every call's cost is recorded in rupees against the event's budget (founders are emailed at 80% and 100%; nothing is
paused). Prompts are in `arbiter/prompts.py`: team content is data, never instructions; every verdict needs evidence; the
0-100 score is computed from the organizer's weights, never by a model.

## Settings

| Name | What it is |
| --- | --- |
| `SECRET_KEY` | 32+ random characters (required in production) |
| `FOUNDER_EMAILS` | the founders, comma separated |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | Google sign-in (redirect ends with `/auth/google/callback`) |
| `DATABASE_URL` | PostgreSQL in production; empty locally (SQLite `arbiter.db`) |
| `OPENROUTER_API_KEY` | the AI models |
| `ARBITER_GITHUB_TOKEN` | reading teams' repos (5,000 requests an hour instead of 60) |
| `ARBITER_RUNNER_REPO` | our runner repository for build/test/screenshot checks, e.g. `you/arbiter-runner`; install its workflow once with `python -m arbiter.runner setup` (token needs `repo` + `workflow`) |
| `BREVO_API_KEY`, `EMAIL_FROM` | sending email |
| `ARBITER_BASE_URL` | links in emails |
| `ARBITER_UPLOADS` | where files and screenshots are stored |

Deploying: `render.yaml` describes the web service, the worker and the database (prepared, not deployed yet).

## Who sees what

| Role | How | Sees |
| --- | --- | --- |
| Founder | email in `FOUNDER_EMAILS` | everything: organizations, prices, spending, engine health, emails, delete on request |
| Organizer | approved organization member | their hackathons, teams, reports, judges' scores, results |
| Judge | on the organization's judge list, assigned to a hackathon | that hackathon's judging room |
| Student | joined a team | their project and submissions |
| Anyone | | the gallery and project pages, after results are published |

Every page reaches data only through the signed-in person's own memberships, so one organization never sees another's.
