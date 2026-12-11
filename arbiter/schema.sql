-- Arbiter database. Works on SQLite (local) and PostgreSQL (production): plain types only, ids are UUID text, times are ISO-8601
-- text in UTC, money is whole paise (INTEGER), structured extras are JSON text.
-- Every table that holds hackathon data reaches its organization through event_id -> events.org_id. Every query for an
-- organizer, judge or team filters by that, so one organization never sees another's data.

-- ---------------------------------------------------------------- people and organizations
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  google_sub TEXT UNIQUE,
  name TEXT NOT NULL DEFAULT '',
  photo_url TEXT NOT NULL DEFAULT '',
  phone TEXT NOT NULL DEFAULT '',             -- WhatsApp / mobile, so organizers can reach a team
  created_at TEXT NOT NULL,
  last_login_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS organizations (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  slug TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL DEFAULT 'college',        -- college | company | community | government | other
  website TEXT NOT NULL DEFAULT '',
  city TEXT NOT NULL DEFAULT '',
  contact_name TEXT NOT NULL DEFAULT '',
  contact_email TEXT NOT NULL DEFAULT '',
  contact_phone TEXT NOT NULL DEFAULT '',
  about TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',      -- pending | approved | suspended (founders approve)
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  approved_by TEXT NOT NULL DEFAULT '',
  approved_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS org_members (
  org_id TEXT NOT NULL REFERENCES organizations(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  role TEXT NOT NULL DEFAULT 'admin',          -- owner | admin
  added_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  PRIMARY KEY (org_id, user_id)
);

-- ---------------------------------------------------------------- one hackathon
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES organizations(id),
  name TEXT NOT NULL,
  slug TEXT NOT NULL UNIQUE,                   -- public URL part, e.g. revhack-2026
  tagline TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'draft',        -- draft | quoted | paid | live | judging | results | closed
  format TEXT NOT NULL DEFAULT 'offline',      -- online | offline | hybrid
  venue TEXT NOT NULL DEFAULT '',
  audience TEXT NOT NULL DEFAULT 'college',    -- school | college | open | company-internal | professionals
  hackathon_type TEXT NOT NULL DEFAULT 'open', -- open | problem_statements | tracks | sponsor_challenges | mixed
  project_kinds TEXT NOT NULL DEFAULT '[]',    -- JSON: web, mobile, ai_ml, hardware_iot, blockchain, game, data, cli, other
  timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
  starts_at TEXT NOT NULL DEFAULT '',
  ends_at TEXT NOT NULL DEFAULT '',
  judging_at TEXT NOT NULL DEFAULT '',
  reports_needed_by TEXT NOT NULL DEFAULT '',  -- when judges need the reports: decides whether half-price batch mode is safe
  team_min INTEGER NOT NULL DEFAULT 1,
  team_max INTEGER NOT NULL DEFAULT 4,
  expected_teams_min INTEGER NOT NULL DEFAULT 0,
  expected_teams_max INTEGER NOT NULL DEFAULT 0,
  rounds INTEGER NOT NULL DEFAULT 1,           -- 1 = one final; 2+ = preliminary rounds before finals
  pitch_minutes INTEGER NOT NULL DEFAULT 0,
  judges_count INTEGER NOT NULL DEFAULT 0,
  ai_tools_policy TEXT NOT NULL DEFAULT 'declare',   -- allowed | not_allowed | declare
  prior_code_policy TEXT NOT NULL DEFAULT 'not_allowed', -- not_allowed | allowed | declare
  templates_policy TEXT NOT NULL DEFAULT 'allowed',  -- allowed | not_allowed | declare
  repo_visibility TEXT NOT NULL DEFAULT 'either',    -- public | private | either
  rules TEXT NOT NULL DEFAULT '',
  winning_looks_like TEXT NOT NULL DEFAULT '', -- the organizer's own words: what a winning project looks like
  wants TEXT NOT NULL DEFAULT '[]',            -- JSON: ranking, cheating_checks, judge_questions, live_progress, team_feedback, sponsor_report
  payer TEXT NOT NULL DEFAULT 'organizer',     -- organizer | teams
  price_per_team_paise INTEGER NOT NULL DEFAULT 0,
  min_fee_paise INTEGER NOT NULL DEFAULT 0,
  ai_budget_paise INTEGER NOT NULL DEFAULT 0,  -- locked when the price is agreed; going past it needs a founder's approval
  ai_spent_paise INTEGER NOT NULL DEFAULT 0,
  max_deep_reviews INTEGER NOT NULL DEFAULT 0,
  join_code TEXT NOT NULL UNIQUE,              -- the code teams type (or the link they open) to join this event
  settings TEXT NOT NULL DEFAULT '{}',         -- JSON for anything new, so a new organizer question never needs a migration
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_org ON events(org_id);

-- Judges belong to the organization (its judge list). An organizer assigns them to each hackathon (event_judges).
CREATE TABLE IF NOT EXISTS org_judges (
  org_id TEXT NOT NULL REFERENCES organizations(id),
  email TEXT NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  expertise TEXT NOT NULL DEFAULT '',          -- e.g. AI/ML, web, hardware, product, design
  affiliation TEXT NOT NULL DEFAULT '',        -- company or college
  phone TEXT NOT NULL DEFAULT '',
  added_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  PRIMARY KEY (org_id, email)
);

-- Co-organizers are invited by email; the invitation turns into membership when that person signs in.
CREATE TABLE IF NOT EXISTS org_invites (
  org_id TEXT NOT NULL REFERENCES organizations(id),
  email TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'admin',
  invited_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  PRIMARY KEY (org_id, email)
);

-- Every email Arbiter sends goes here first. On a laptop nothing leaves: founders read them in the console.
CREATE TABLE IF NOT EXISTS outbox (
  id TEXT PRIMARY KEY,
  to_email TEXT NOT NULL,
  subject TEXT NOT NULL,
  body TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT '',
  org_id TEXT NOT NULL DEFAULT '',
  event_id TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'queued',       -- queued | sent | failed | local (not sent: no email service set up)
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  sent_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_outbox_status ON outbox(status, created_at);

CREATE TABLE IF NOT EXISTS event_judges (
  event_id TEXT NOT NULL REFERENCES events(id),
  email TEXT NOT NULL,                         -- invited by email; linked to a user when they first sign in
  user_id TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL DEFAULT '',
  expertise TEXT NOT NULL DEFAULT '',
  invited_by TEXT NOT NULL DEFAULT '',
  submitted_at TEXT NOT NULL DEFAULT '',       -- the judge submitted their scores: locked until an organizer reopens them
  skipped_at TEXT NOT NULL DEFAULT '',         -- the organizer continued without this judge: their scores don't count
  skipped_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  PRIMARY KEY (event_id, email)
);

CREATE TABLE IF NOT EXISTS tracks (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id),
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  sponsor TEXT NOT NULL DEFAULT '',
  position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS problem_statements (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id),
  track_id TEXT NOT NULL DEFAULT '',
  code TEXT NOT NULL DEFAULT '',               -- e.g. PS-4
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  expected_output TEXT NOT NULL DEFAULT '',
  position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS criteria (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id),
  track_id TEXT NOT NULL DEFAULT '',           -- empty = applies to every team
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  weight INTEGER NOT NULL DEFAULT 1,
  how_checked TEXT NOT NULL DEFAULT 'agent',   -- agent | judges | both
  position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS prizes (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id),
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'winner',         -- winner | mention | track | sponsor | special
  places INTEGER NOT NULL DEFAULT 1,           -- how many teams receive it (top 3 = 3, top 25 = 25)
  track_id TEXT NOT NULL DEFAULT '',
  reward TEXT NOT NULL DEFAULT '',
  position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS phases (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id),
  name TEXT NOT NULL,                          -- e.g. Build submission, Traction submission
  opens_at TEXT NOT NULL DEFAULT '',
  deadline TEXT NOT NULL DEFAULT '',
  late_allowed INTEGER NOT NULL DEFAULT 0,
  judged INTEGER NOT NULL DEFAULT 1,           -- is this round scored separately?
  position INTEGER NOT NULL DEFAULT 0
);

-- The organizer's own form: any question, any type. phase_id empty = part of the team's project profile.
CREATE TABLE IF NOT EXISTS form_fields (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id),
  phase_id TEXT NOT NULL DEFAULT '',
  key TEXT NOT NULL,
  label TEXT NOT NULL,
  help TEXT NOT NULL DEFAULT '',
  type TEXT NOT NULL,                          -- short_text | long_text | url | repo_url | live_url | video_url | number | yes_no
                                               -- | choice | multi_choice | chips | file | metrics | date
  required INTEGER NOT NULL DEFAULT 0,
  max_len INTEGER NOT NULL DEFAULT 0,
  options TEXT NOT NULL DEFAULT '[]',          -- JSON list for choice / chips
  ai_use TEXT NOT NULL DEFAULT 'context',      -- verify | context | score | none: how the agent uses the answer
  public INTEGER NOT NULL DEFAULT 0,           -- may appear on the team's public project page
  position INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_fields_event ON form_fields(event_id, phase_id, position);

-- ---------------------------------------------------------------- teams and what they submit
CREATE TABLE IF NOT EXISTS teams (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id),
  name TEXT NOT NULL,
  slug TEXT NOT NULL,                          -- public page: /<event slug>/<team slug>, permanent
  project_name TEXT NOT NULL DEFAULT '',
  tagline TEXT NOT NULL DEFAULT '',
  problem_statement_id TEXT NOT NULL DEFAULT '',
  track_id TEXT NOT NULL DEFAULT '',
  own_idea TEXT NOT NULL DEFAULT '',           -- for open themes: what they are building, in their words
  repo_url TEXT NOT NULL DEFAULT '',
  repo_private INTEGER NOT NULL DEFAULT 0,
  live_url TEXT NOT NULL DEFAULT '',
  cover_key TEXT NOT NULL DEFAULT '',
  invite_code TEXT NOT NULL UNIQUE,            -- teammates join the team with this
  gallery_visible INTEGER NOT NULL DEFAULT 1,
  paid_status TEXT NOT NULL DEFAULT 'organizer', -- organizer (covered) | unpaid | paid | waived
  status TEXT NOT NULL DEFAULT 'active',       -- active | withdrawn | disqualified
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (event_id, slug)
);
CREATE INDEX IF NOT EXISTS idx_teams_event ON teams(event_id);

CREATE TABLE IF NOT EXISTS team_members (
  team_id TEXT NOT NULL REFERENCES teams(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  github_username TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT 'member',         -- lead | member
  joined_at TEXT NOT NULL,
  PRIMARY KEY (team_id, user_id)
);

CREATE TABLE IF NOT EXISTS submissions (
  id TEXT PRIMARY KEY,
  team_id TEXT NOT NULL REFERENCES teams(id),
  phase_id TEXT NOT NULL REFERENCES phases(id),
  status TEXT NOT NULL DEFAULT 'draft',        -- draft | submitted
  submitted_at TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL,
  late INTEGER NOT NULL DEFAULT 0,
  deadline_commit_sha TEXT NOT NULL DEFAULT '', -- the code as it was at the deadline: what gets judged
  UNIQUE (team_id, phase_id)
);

CREATE TABLE IF NOT EXISTS answers (
  submission_id TEXT NOT NULL REFERENCES submissions(id),
  field_id TEXT NOT NULL REFERENCES form_fields(id),
  value TEXT NOT NULL DEFAULT '',              -- plain text, or JSON for chips / metrics / multi_choice
  updated_at TEXT NOT NULL,
  PRIMARY KEY (submission_id, field_id)
);

CREATE TABLE IF NOT EXISTS attachments (
  id TEXT PRIMARY KEY,
  team_id TEXT NOT NULL REFERENCES teams(id),
  submission_id TEXT NOT NULL DEFAULT '',
  field_id TEXT NOT NULL DEFAULT '',
  filename TEXT NOT NULL,
  mime TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  storage_key TEXT NOT NULL,                   -- the file's key in stored_files
  created_at TEXT NOT NULL
);

-- ---------------------------------------------------------------- what the agent sees and decides
CREATE TABLE IF NOT EXISTS commits (
  id TEXT PRIMARY KEY,
  team_id TEXT NOT NULL REFERENCES teams(id),
  sha TEXT NOT NULL,
  author_login TEXT NOT NULL DEFAULT '',
  author_email TEXT NOT NULL DEFAULT '',
  committed_at TEXT NOT NULL,
  additions INTEGER NOT NULL DEFAULT 0,
  deletions INTEGER NOT NULL DEFAULT 0,
  files_changed INTEGER NOT NULL DEFAULT 0,
  message TEXT NOT NULL DEFAULT '',
  before_start INTEGER NOT NULL DEFAULT 0,
  after_deadline INTEGER NOT NULL DEFAULT 0,
  UNIQUE (team_id, sha)
);

CREATE TABLE IF NOT EXISTS agent_runs (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id),
  team_id TEXT NOT NULL DEFAULT '',
  step TEXT NOT NULL,                          -- watch | build | browser | review | shortlist | deep | questions | quote
  model TEXT NOT NULL DEFAULT '',
  tokens_in INTEGER NOT NULL DEFAULT 0,
  tokens_cached INTEGER NOT NULL DEFAULT 0,
  tokens_out INTEGER NOT NULL DEFAULT 0,
  cost_paise INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'running',      -- running | ok | failed | skipped
  error TEXT NOT NULL DEFAULT '',
  started_at TEXT NOT NULL,
  finished_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_runs_event ON agent_runs(event_id, started_at);

CREATE TABLE IF NOT EXISTS reports (
  id TEXT PRIMARY KEY,
  team_id TEXT NOT NULL REFERENCES teams(id),
  phase_id TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'base',           -- base (every team) | deep (shortlist)
  version INTEGER NOT NULL DEFAULT 1,
  score INTEGER NOT NULL DEFAULT 0,            -- 0-100, the agent's recommendation score
  confidence TEXT NOT NULL DEFAULT 'medium',
  body TEXT NOT NULL DEFAULT '{}',             -- JSON: plain summary, what it is, how it is built, questions, flags
  model TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reports_team ON reports(team_id, kind, version);

CREATE TABLE IF NOT EXISTS checks (
  id TEXT PRIMARY KEY,
  report_id TEXT NOT NULL REFERENCES reports(id),
  criterion_id TEXT NOT NULL DEFAULT '',
  field_id TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  verdict TEXT NOT NULL,                       -- pass | partial | fail | na
  evidence TEXT NOT NULL DEFAULT '[]',         -- JSON: commits, files, screenshots, test output
  confidence TEXT NOT NULL DEFAULT 'medium',
  position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS shortlist (
  event_id TEXT NOT NULL REFERENCES events(id),
  team_id TEXT NOT NULL REFERENCES teams(id),
  rank INTEGER NOT NULL DEFAULT 0,
  reason TEXT NOT NULL DEFAULT '',
  picked_by TEXT NOT NULL DEFAULT 'model',     -- rule | model | judge
  created_at TEXT NOT NULL,
  PRIMARY KEY (event_id, team_id)
);

CREATE TABLE IF NOT EXISTS judge_scores (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id),
  team_id TEXT NOT NULL REFERENCES teams(id),
  judge_email TEXT NOT NULL,
  criterion_id TEXT NOT NULL DEFAULT '',
  score INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (event_id, team_id, judge_email, criterion_id)
);

-- ---------------------------------------------------------------- money, messages, feedback, history
CREATE TABLE IF NOT EXISTS quotes (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id),
  typical_paise INTEGER NOT NULL DEFAULT 0,
  worst_paise INTEGER NOT NULL DEFAULT 0,
  suggested_per_team_paise INTEGER NOT NULL DEFAULT 0,
  final_per_team_paise INTEGER NOT NULL DEFAULT 0,
  min_fee_paise INTEGER NOT NULL DEFAULT 0,
  shortlist_size INTEGER NOT NULL DEFAULT 0,
  detail TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'draft',        -- draft | sent | accepted | declined
  created_at TEXT NOT NULL,
  decided_by TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS payments (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL DEFAULT '',
  team_id TEXT NOT NULL DEFAULT '',
  org_id TEXT NOT NULL DEFAULT '',
  amount_paise INTEGER NOT NULL,
  gateway TEXT NOT NULL DEFAULT '',
  gateway_ref TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',      -- started | pending | paid | failed | review | refunded
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS announcements (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id),
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reviews (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL DEFAULT '',
  user_id TEXT NOT NULL,
  role TEXT NOT NULL,                          -- organizer | judge | student
  rating INTEGER NOT NULL,
  text TEXT NOT NULL DEFAULT '',
  can_publish INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
  id TEXT PRIMARY KEY,
  actor_email TEXT NOT NULL DEFAULT '',
  org_id TEXT NOT NULL DEFAULT '',
  event_id TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_log(created_at);

-- ---------------------------------------------------------------- the engine
-- Background work, done by the worker. dedupe stops the same job being queued twice (e.g. 'freeze:<phase>:<team>').
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,                          -- watch | freeze | facts | build | review | shortlist | deep | finish
  event_id TEXT NOT NULL DEFAULT '',
  team_id TEXT NOT NULL DEFAULT '',
  payload TEXT NOT NULL DEFAULT '{}',
  dedupe TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'queued',       -- queued | running | done | failed
  attempts INTEGER NOT NULL DEFAULT 0,
  run_at TEXT NOT NULL,
  lease_until TEXT NOT NULL DEFAULT '',
  last_error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  finished_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_jobs_due ON jobs(status, run_at);
CREATE INDEX IF NOT EXISTS idx_jobs_dedupe ON jobs(dedupe);

-- What the engine learned about a team, by kind: repo (stack, files, AI APIs), commits (timeline, contributors),
-- build (install/build/test results), browser (screenshots, errors, what Haiku saw), watch (running notes).
CREATE TABLE IF NOT EXISTS facts (
  team_id TEXT NOT NULL REFERENCES teams(id),
  kind TEXT NOT NULL,
  data TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL,
  PRIMARY KEY (team_id, kind)
);

-- Awards the organizer gives when publishing results (shown on the public project pages).
CREATE TABLE IF NOT EXISTS awards (
  event_id TEXT NOT NULL REFERENCES events(id),
  team_id TEXT NOT NULL REFERENCES teams(id),
  prize_id TEXT NOT NULL,
  label TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (event_id, team_id, prize_id)
);

-- The full ranking of every team (1 = best), made by Sonnet from all the first reports, checked against the score.
-- ai_rank is Arbiter's recommendation; human_rank (0 = not moved) is the judges' and organizers' order, which decides.
CREATE TABLE IF NOT EXISTS ranking (
  event_id TEXT NOT NULL REFERENCES events(id),
  team_id TEXT NOT NULL REFERENCES teams(id),
  ai_rank INTEGER NOT NULL DEFAULT 0,
  ai_score INTEGER NOT NULL DEFAULT 0,         -- the ranking score: the first-report score moved at most 15 points by Sonnet
  base_score INTEGER NOT NULL DEFAULT 0,
  reason TEXT NOT NULL DEFAULT '',
  deep INTEGER NOT NULL DEFAULT 0,             -- 1 = in the organizer's top N, gets the Sonnet deep review
  pick INTEGER NOT NULL DEFAULT 0,             -- 1 = one of Arbiter's top K recommended winners
  human_rank INTEGER NOT NULL DEFAULT 0,
  moved_by TEXT NOT NULL DEFAULT '',
  moved_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  PRIMARY KEY (event_id, team_id)
);

-- Every change a person made to the order: who, when, from where to where.
CREATE TABLE IF NOT EXISTS rank_moves (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id),
  team_id TEXT NOT NULL DEFAULT '',
  from_rank INTEGER NOT NULL DEFAULT 0,
  to_rank INTEGER NOT NULL DEFAULT 0,
  by_email TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT '',               -- judge | organizer
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rank_moves ON rank_moves(event_id, created_at);

-- Uploaded files and live-site screenshots. Kept in the database, because free hosts wipe their disk on every restart.
-- (BLOB becomes BYTEA on PostgreSQL.) Files are small: 2 MB at most, 10 MB a team.
CREATE TABLE IF NOT EXISTS stored_files (
  key TEXT PRIMARY KEY,                        -- {event_id}/{team_id}/...
  mime TEXT NOT NULL DEFAULT '',
  size_bytes INTEGER NOT NULL DEFAULT 0,
  data BLOB NOT NULL,
  created_at TEXT NOT NULL
);

-- 28 Nov: certificates issued to team members, each checkable by anyone at /c/<code>
CREATE TABLE IF NOT EXISTS certificates (
  code TEXT PRIMARY KEY,
  event_id TEXT NOT NULL,
  team_id TEXT NOT NULL,
  user_id TEXT NOT NULL,
  name TEXT NOT NULL,
  award TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

-- 11 Dec (audit BUG-020): rate-limit counters, shared by every web process (they were in each process's memory, so two
-- processes allowed twice the tries and every deploy reset them). One row per person, form and time window.
CREATE TABLE IF NOT EXISTS rate_hits (
  key TEXT NOT NULL,                            -- form | person (account or address)
  slot INTEGER NOT NULL,                        -- which window: unix time // window length
  n INTEGER NOT NULL DEFAULT 0,                 -- tries in that window
  expires_at INTEGER NOT NULL DEFAULT 0,        -- unix time the window ends (old rows are cleared)
  PRIMARY KEY (key, slot)
);
