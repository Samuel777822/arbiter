# Arbiter

An AI judging assistant for hackathons, by Agent Daemon. Arbiter watches every team's work through the event, builds and
tests what they made, and gives judges a calm, simple report on each team, with a recommended shortlist and the questions
worth asking. It recommends; the judges decide.

Lives at **arbiter.agentdaemon.xyz**.

## Run it on your laptop

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt      # macOS/Linux: .venv/bin/python
set ARBITER_DEV_LOGIN=1 & set FOUNDER_EMAILS=you@example.com      # PowerShell: $env:ARBITER_DEV_LOGIN="1"
.venv/Scripts/python wsgi.py                                      # http://localhost:8800
```

Locally it uses SQLite (`arbiter.db`) and a **test sign-in** on the login page, so every role can be tried without Google.
The test sign-in is refused in production and from anything but localhost.

## Tests

```bash
.venv/Scripts/python -m pytest -q
```

## Who sees what

| Role | How you get it | Lands on |
| --- | --- | --- |
| Founder | your email is in `FOUNDER_EMAILS` | `/founders`: every organization, approvals, spending |
| Organizer | ask on `/welcome`; a founder approves | `/org/<slug>`: your hackathons, teams, judges |
| Judge | an organizer adds your email | `/judge/<event>`: the judging room |
| Student | join with the event code | `/e/<event>/team`: your project and submissions |

One Google account can hold several roles; Arbiter asks where to go. Every page reaches data only through the signed-in
person's own memberships, so one organization never sees another's teams, judges or reports.
