# Arbiter redesign — spec

Status: **design approved 30 Nov (demo v2), Phase 0 + Phase 3 ready to build.** The approved look and every locked choice are in
`CLAUDE.md` → "Redesign: locked decisions" and in the demo `redesign/demo/` (screenshots in `redesign/demo/shots/`). Where this
spec and that section differ, **the locked decisions win** (dark default, Crimson, Space Grotesk + Newsreader, mark B, custom
Arbiter typeface, drag-only ranking). After Phase 0 + 3 the boss picks the next phase; never start one without his command.
Read `CLAUDE.md` first (architecture, rules, how to run). Screenshots of today's site: `redesign/current/` (65 pages).
References: `redesign/inspo-light/` (chosen light award winners, measured) and `redesign/inspo/` (heavy winners, for contrast).

## Decisions (from the boss, 30 Nov 2026)
| Topic | Decision |
|---|---|
| Brand | **Redesign the custom Arbiter identity so it looks better**: the emblem, the "Arbiter" wordmark and the Arbiter Display lettering. **Keep the TechGates brand as it is** (TechGates wordmark, mark and lockup are not to be touched). |
| Scope | **All 65 pages, in phases** (below). **The boss decides which phase runs first**; never start a phase without his command. |
| Theme | **Light and dark, with a toggle.** Both themes are first-class: same tokens, tested on every page. **Dark is the default** (boss, 30 Nov; not the system setting); the toggle choice is remembered (localStorage, no flash on load). |
| Motion | **Subtle but polished, CSS-only**: hover/press states, reveal-on-scroll (IntersectionObserver, a few lines), smooth theme switch, View Transitions where supported. Respect `prefers-reduced-motion`. **No WebGL/3D, no animation libraries.** |
| Weight | **Light, award-winning style** (boss: "go for lighter websites but award winning"). Pages must stay fast: speed is a launch priority. |

## Design direction (chosen 30 Nov)
**Mood: precise & premium.** Calm, sharp, trustworthy: judges must trust a tool that looks exact.
**Main references: A — Linear and C — Vercel** (see `redesign/shortlist.png`, screenshots in `redesign/inspo/`).
| Reference | What we take |
|---|---|
| **Linear** (linear.app, 3.1 MB) | App shell: slim left sidebar with icons + counts, keyboard-first (⌘K / `j` `k` to move between teams), dense but quiet lists, one accent colour, subtle borders instead of heavy cards, crisp small type, status pills. The model for the **judging room**. |
| **Vercel** (vercel.com, 1.9 MB) | Mono black/white palette with one accent, Geist-like grotesk type, generous whitespace, **its light/dark toggle** (both themes equal), hairline grids, very fast pages. The model for the **design tokens and the public site**. |
Not chosen, kept for reference only: Stripe, Raycast, Resend, and the Awwwards winners (most of those are 5–58 MB with WebGL, which is too heavy for Arbiter).

## #1 priority: the judging room (the boss's words, 30 Nov)
> "The judging room is the most important phase. If we can't make the judges' life easier, we failed. Right now it's too
> complex; even I fail to figure out where to go sometimes. There is a lot of text — of course it is important, but it must
> be attractive and easy on the eyes. Judges must find the navigation easy and very attractive."

Requirements for Phase 3 (judging room), which runs **right after Phase 0**:
1. **Navigation a first-time judge gets in 5 seconds.** One obvious "next team to score" path; a persistent team switcher
   (prev / next, `j`/`k`, ⌘K search); a clear progress indicator ("4 of 12 scored"). No dead ends; never more than 1 click back.
2. **Less wall-of-text, same information.** The report keeps all its content but is layered: a verdict strip first
   (score, 6 one-line verdicts as status pills), then expandable sections, then "Full findings". Readable column
   (~68ch), clear hierarchy, comfortable type in both themes.
3. **Drag-and-drop ranking — the only way to reorder (boss, 30 Nov: no arrow buttons).** Judges (and organizers) drag
   teams to reorder the shared ranking; touch drags by the handle; keyboard users focus the handle (Space, ↑↓, Space).
   Make it obvious that the order can be changed (coach strip, first-visit lift animation, handle tooltip, grab cursor). Save each drop via a POST
   (CSRF token in the `X-CSRF-Token` header, which `__init__.py` already accepts) and show an optimistic UI with undo.
   Plain JS (HTML5 drag events + pointer events for touch); **no library**, keep it under ~5 KB.
4. **Track every change against the AI recommendation.** `ranking.py` already stores `ai_rank`, `human_rank` and a
   `rank_moves` history (who, role, from → to, when). Show it: each team row shows "Arbiter: #3 → now #1 (moved by Judge One)",
   a "Changes vs Arbiter" panel/timeline, and a clear "Back to Arbiter's order" reset. Organizers see the same history.
5. **The move button is broken — confirmed by the boss (30 Nov):** on a real event with **several ranked projects
   (GateHub among them) he could not move any team.** Locally the `Move` popover (`judge/home.html`, `details.jr-move`)
   did submit, but the only local judging event (`critic-test-hackathon`) has just 1 team, so it proved nothing; the popover
   also opens below the fold. **First reproduce with 3+ ranked teams** (`seed_demo.py` builds a judged demo from real repos;
   also try as organizer on `org/results.html`, whose move inputs use `form="mv-<id>"`), check production behaviour if
   needed (ask before touching prod), find the real cause (route, CSRF, `ranking.move`, status check, HTML `min/max`, or the
   UI), **fix it with a regression test in `tests/test_ranking.py`**, then build drag-and-drop on top (point 3).
6. Scoring stays on the team page (0–10 per criterion + note), but it's sticky/reachable without scrolling past the whole report.

## Hard constraints
- "Participant", never "student", in all visible text. Domain is `arbiter.agentdaemon.xyz`, never the Render URL.
- CSP: only self-hosted scripts/styles + Google Fonts (`__init__.py: CSP`). No CDNs. Self-host any new font as woff2.
- Server-rendered Jinja stays; no frontend framework or build step. Inline JS stays small.
- **Replace `arbiter/static/arbiter.css` with one clean design system** (tokens → base → components → pages). Do not add
  another dated override layer. Remove the `html{zoom:.88}` hack, the duplicate `:root` blocks and the `!important`s.
- Performance budget per page: CSS ≤ 60 KB gz, JS ≤ 20 KB, fonts ≤ 3 files preloaded, no layout shift on theme load, LCP < 1.5 s on localhost.
- Accessibility: WCAG AA contrast in **both** themes, visible focus, keyboard-usable menus, 44px tap targets on phones.
- Every page works at 390px (phone) and 1440px. Keep `tests/test_site_pages.py` and `tests/test_wayfinding.py` green.
- Verify each phase: screenshots of every page in both themes + phone (reuse the script that made `redesign/current/`), `pytest -q`.

## Phases (65 pages)
Phase 0 must come first, because every other phase builds on it. **Phase 3 (judging room) is next — the boss's top
priority.** After that the boss picks the order. Never start a phase without his command.

| Phase | Pages | Count |
|---|---|---|
| **0. Foundation** | New Arbiter mark + wordmark; design tokens (light + dark); type scale; components (buttons, cards, forms, tables, tabs, badges, empty states, flash); app shell (`base.html`: sidebar, topbar, "Back to…", account menu); site header/footer; theme toggle. A style-guide page at `/design` (localhost only). | shell |
| **1. Front door** | `/` TechGates portal · `/arbiter` landing · `/login` · `/welcome` · `/home` · `/choose` · `/organize` | 7 |
| **2. Public site** | `/how-it-works` · `/pricing` · `/about` · `/faq` · `/demo` · `/contact` · `/privacy` · `/terms` | 8 |
| **3. Judging room** | `/judge/<ev>` · `/teams` · `/compare` · `/flags` · `/t/<team>` (report + scoring) | 5 |
| **4. Organizer** | `/org/<org>` · `/judges` · `/people` · event overview · 10 setup sections · teams · team · results · certificates · leaderboard | 20 |
| **5. Participant** | `/e/<ev>` · join · team · project · members · share · round · results | 8 |
| **6. Public results** | `/g/<ev>` gallery · `/p/<ev>/<team>` project · `/e/<ev>/leaderboard` (+ big-screen view) · `/progress/<ev>` | 5 |
| **7. Founders console** | `/founders` · events · report · quote · team story · outbox · health | 7 |
| **8. Images & email** (optional) | Share card, certificates (`cards.py`, Pillow), email templates, so they match the new brand | — |

The phone screenshots of `/`, `/login`, `/pricing` and `/g/<ev>` are extra views of pages already counted above.

## Answered questions (30 Nov, from the demo)
- Mark: **B, the balance A** (chosen from A wings / B balance A / C verdict tile).
- Fonts: **Space Grotesk + Newsreader** (chosen over Geist + Instrument Serif and Inter Tight + Fraunces), plus a **custom
  Arbiter display typeface** to be designed.
- Accent: **Crimson** (chosen over Ember, Ultraviolet, Heritage gold, Mono). **Dark mode is the default.**
- Ranking: **drag-and-drop only, no arrow buttons**, with clear cues that the order can be rearranged (see CLAUDE.md).
- Still open: after Phase 0 + Phase 3, which phase next (the boss decides).
