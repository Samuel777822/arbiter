# Redesign build: hand-over (30 Nov 2026, paused mid Phase 0)

The boss stopped this session to save usage. This file is everything the next chat needs to continue **Phase 0 (design system + shell)
and Phase 3 (judging room)**. Read `CLAUDE.md` ("Redesign: locked decisions"), `specs.md`, and
`C:\Users\navee\AppData\Local\Claude-Data\claude_pzs8sxrjxfjjc\side-session-notes\local_635325f0-4b1d-459a-afe3-b9416423df7e\redesign-handover.md` first.
Nothing is committed. Ask the boss before any commit/push/prod.

## ⚠ Current state of the working tree: HALF-MIGRATED, the site looks broken right now
- `arbiter/static/arbiter.css` was **replaced** by the new design system (67 KB, 6 cascade layers). But `templates/base.html` and the
  partials still use the OLD markup and do not link `legacy.css` yet, so every page is unstyled/odd until step 3 below is done.
- The old stylesheet is in git: `git show 3ca6b57:arbiter/static/arbiter.css` (also copied to the old session's scratchpad; don't rely on that).
- `arbiter/static/fonts/ArbiterDisplay.woff2` was **replaced** by the new custom font (draft "beam"); the old Reggae-based one is in git.
- Tests will fail until templates + tests are updated (baseline before any change: **162 passed**).

## Done
1. **Move bug: root cause confirmed (not `.tier{overflow:hidden}`; the room no longer uses `.tier`).** In the old CSS every
   `.jrow` has `position:relative; z-index:1` → each row is its own stacking context, so the `details.jr-move` popover
   (z-index 20 inside its row) is painted UNDER the next row. `elementFromPoint` on the popover's input and Move button
   returned the next row (`team-spoon-crew`). Only the last row works → why the 1-team local event "worked".
   Server side is fine: a real POST to `/judge/<ev>/move` moved #1→#3; organizer `org/results.html` move (form="mv-…") works
   with a real click (#3→#1). Fix = the new drag-and-drop UI (no popover). Still TODO: regression test in `tests/test_ranking.py`.
2. **Seeded local demo** (free mode): `OPENROUTER_API_KEY= ARBITER_RUNNER_REPO= .venv/Scripts/python seed_demo.py` (blank vars so no
   AI spend and no GitHub Actions). Event `demo-hackathon-30-nov-14-28`, org `demo-college`, 3 ranked teams. Its order was moved
   during testing (currently Agent Daemon #1 by a human move). Founder email from `.env` is a judge + org admin of it.
3. **Fonts self-hosted** (from Google Fonts, OFL, trimmed with fontTools instancer) in `arbiter/static/fonts/`:
   `SpaceGrotesk.woff2` (400–700, 22 KB), `Newsreader-Italic.woff2` (400, opsz 36, 24.5 KB), `GeistMono.woff2` (400–500, 15.5 KB).
   `fonts/README.txt` updated.
4. **Custom typeface** `tools/make_arbiter_font.py` (procedural: stroke skeletons → outlines, non-zero winding, kerning, small caps for
   lowercase, lining digits). Three drafts in `arbiter/static/fonts/drafts/ArbiterDisplay-{beam,verdict,ledger}.woff2` (~6 KB each):
   **beam** = monoline geometric, A's crossbar overhangs like mark B's beam; **verdict** = high contrast (pairs with Newsreader);
   **ledger** = squircle rounds (pairs with Geist Mono). `CHOSEN = "beam"` (provisional) → `ArbiterDisplay.woff2` +
   `static/art/arbiter-word.svg`, `arbiter-word-caps.svg` (wordmark as SVG paths, currentColor). Specimens checked visually (2 and M fixed).
   **Boss must pick the draft on /design** (show all 3 side by side, real UI, both themes) → set CHOSEN, rerun.
5. **New `arbiter/static/arbiter.css`**: `@layer tokens, base, components, shell, legacy, pages, responsive;`
   - tokens: @font-face (Space Grotesk, Newsreader italic, Geist Mono, Arbiter Display `?v=3`, TechGates Display), dark default
     (`:root,[data-theme=dark]`), light, Crimson (`--b1 #ff2d4a --b2 #ffb35c --b3 #5c0a1c`, `--a` #ff4d63 dark / #9b1b30 light),
     `--fg-3` bumped to #8a8790 (dark) for AA; legacy variable aliases (--ink, --card, --accent… → new tokens).
   - components: `.btn` (+ .quiet .ghost .glass .link .danger .big .sm .wide; plain .btn = lit primary), `.panel`, `.spot`
     (cursor spotlight; JS sets --mx/--my), `.field`, `.chip`/`.pill` (.ok .warn/.wait .bad/.off .a), `.delta(.up/.down)`, `.flash`,
     `.empty`, `table.plain`, `.sechead`, `.stage` + `.beams i` + `.grid-lines`, `.segs`, `.arc` (needs `<linearGradient id="gr">` in the sprite),
     `.toast(.on .can-undo)`, `.pal` (⌘K), `.mark/.wordmark`, `.tg-word`.
   - shell: `.app` (rail + `.mainc`), `.rail`, `.rail-logo`, `.rail-nav`, `a.ri/button.ri` + `.tip` + `.badge`, `.rail-sp` (spacer),
     `.topbar`, `.back`, `.crumbs`, `.topbar-r`, `.find`, `.viewer`, `.icon-btn`, `.tt-dark/.tt-light` (theme icons), `.acct` menu,
     `.page`, phone `.pbar` + bottom `.tabnav` (body.has-tabnav), `.site-head/.site-brand/.site-nav/.drop/.site-actions/.site-menu`,
     `.site-main`, `.site-foot/.foot-grid/.foot-word/.foot-note/.made-by/.foot-out`, `[data-theme=dark] .tg-ink` (white TechGates logos).
   - pages (prefixed): room `room-hero upnext ticker room-grid coach rk-list rk-row(.feat .dragging .landed .lifted .nudge .kf) rk-grip rk-gtip
     rk-num rk-tm rk-n rk-l rk-tags rk-by rk-st rk-tier chg slope tl my-scores arbiter-did tlist tl-search page-hero cmp-pick cmp-grid`;
     team `tm-hero gauge warnband tm-nav tm-grid howto vgrid vt secs sec(.no .pm) sec-body prose lead two shots steps-n checks claim gh-aside
     timeline bd-* qf qs(.ask .why .ans2 .pick) sub-dl sub-round findings`; score panel `sp sp-head radar legend crit crit-h dots(label>input+span)
     sp-tot sp-actions sp-done sp-ro`; /design `ds-*`.
   - responsive: reduced-motion (in the LAST layer so it beats animations without !important), 1100 / 860 / 760 px breakpoints.
   - Demo phone bugs to avoid (seen in demo shot): `01` numeral clipped and delta chip overlapping the numeral on phones (handled in CSS, verify).
6. **`tools/port_legacy_css.py`** → `arbiter/static/legacy.css` (111 KB raw, 1269 rules, in `@layer legacy`): reads the old CSS from git
   3ca6b57, drops :root/@font-face/zoom/!important/palette overrides, drops 557 selectors the new system owns and 288 judge-only ones,
   maps colours to tokens, makes "white logo" filter rules dark-theme only. Re-runnable.
   Still to check: class names in both new shell/components and legacy: `bad big btn chip done err field hint link menu mono muted next ok on
   org panel pill plain quiet tg-word wait warn` (legacy layer sits ABOVE shell/components, so legacy rules on those names win on legacy
   pages; mostly intended, but check `.menu`, `.big`, `.on`, `.link`, `.mono` don't break the shell's account menu / rail). Unmapped colours
   list printed by the script (cream/peach tints like #FFF6E6, #FDF1E4…): add them to the maps if they look wrong in dark mode.
   Pyright warning at port_legacy_css.py line ~345 (`r.search` on OWNED list re-typed) is harmless; can rename the compiled list.

7. **Step 1 done (sprite + favicon).** `templates/_sprite.html`: defs `#gr` (b2→b1), `#gm` (b1→b3), `#gb` (b1→b2→b1, horizontal, in
   `userSpaceOnUse`: a flat line has a zero-height bbox so a bbox gradient paints nothing; that bug was caught in the preview). Marks:
   `m-b` (demo), `m-b1` refined line (pivot ring + pans hung on cords), `m-b2` solid lit tile monogram (for 16 px), `m-b3` thin A with
   lit gradient beam + pans. Icons (20x20, currentColor): rank team search cmp flag pulse home users sliders trophy cert gallery calendar
   mail code share plus grip sun moon dot scale ds + shell helpers back x menu undo out ext check. Gradient stops use `var(--b1..3)`, so
   the sprite only colours correctly when those vars are on `:root` (they are in arbiter.css). Favicon `static/art/mark.svg` = b2 with
   fixed Crimson colours. Verified with a Playwright render of all symbols at 96/32/20/16 px, dark + light (scratchpad preview
   script, not in the repo). Notes: b3 is weak at 16–20 px (a big-size-only mark); b1/b2 hold at 16 px. Not wired into base.html yet (step 3).

8. **Scope change (boss, 30 Nov): "every single thing redesigned" = all 65 pages, not only Phase 0 + 3.**
8b. **Phase 8 done**: cards.py share card + certificate in v2 (stage_background, draw_mark, wordmark, Space Grotesk / Newsreader / Geist
   Mono TTFs in cardkit/), mail.html_of → Brevo htmlContent (branded, escaped), old wine assets removed.
9. **Step 2 done**: `arbiter/railnav.py` + Jinja filter `railnav` (icon by href pattern, `class="on"` → aria-current, `<small>` → badge,
   "3. Rounds" → numbered chip, ↗ → external); `tests/test_railnav.py` (4 tests).
10. **Step 3 done**: new `base.html` (theme script before paint, 1 preload, `arbiter.css?v=200`, legacy.css unless `{% block look %}new`,
   rail + topbar + crumbs/find_label/ticker blocks, bare `<main>` with `.page` inside (tests split on `<main>`), tabnav, palette, toast,
   `static/js/shell.js`). `_brand.html` macros `mark()` (MARK = "m-b1" until the boss picks), `wordmark()` (sprite symbol `w-arbiter`
   built from arbiter-word.svg by the `svg_symbol` Jinja global), `tg_word()`. `_site_header/_footer/_account` rewritten.
   Portal and leaderboard/screen.html (standalone) got the theme script, new CSS, sprite, mark B; Google Fonts removed everywhere.
   Inline art-era `min-height` removed from 4 heroes. `redesign/build/shots.py` (Playwright shots, both themes, 1440 + 390) and
   `sheet.py` (contact sheets).
11. **New `kit` cascade layer** (between legacy and pages) restyles the shared vocabulary of every template in v2: `.hero`/`.page-head` =
   compact stage with CSS-only beams, `.over` = mono § label, panels, lists/rows, `ol.steps` with lit numbers, tables, `.cta-band`, pills.
   `tools/port_legacy_css.py` now: drops rules made only of KIT classes, infers a rule's background from its selector prefix
   (CONTEXT), maps gradient text as text, ink/slate backgrounds → `--panel-2`, guesses unknown colours by lightness/hue, opaque
   padding-box fills, PATCHES block. legacy.css is now ~93 KB, page-specific layout only.
12. **Phase 3 backend done**: `move_team` answers JSON when the X-CSRF-Token header / Accept json is sent (`ranking_state`:
   order with ai_rank, recent moves with names in ONE query, from/to, reset); judge_score `go=next`; flash text "Your scores for this
   team are saved."; organizer moving from the judge room is now logged as "organizer" (was "judge": bug). Regression test
   `test_drag_and_drop_moves_save_as_json_for_judges_and_organizers` (judge part passes; needs org/results drag list).
13. **Judging room built** (`judge/home.html` + `judge/_parts.html` arc/delta/slope/timeline macros + `static/js/room.js`): stage hero,
   up-next card with segments, ticker, coach strip, drag list (big serif 01–03), FIG 2.1 slope + timeline + reset, my scores, ⌘K
   pal-data. Verified in Playwright: mouse drag saves + survives reload, keyboard Space/↑/Space, Undo, reset, click opens team, 0 JS
   errors. Gotcha: the name is a link → block native `dragstart` or the browser cancels pointer events.
   Known perf debt: `ranking.order()` calls `engine.latest_report` per team (N+1); fix with one query.

14. **Judging room complete (Phase 3)**: `judge/team.html` (stage hero + gauge, warnband, how-to, 6 verdict tiles, 10 numbered
   `<details class="tm-sec">` sections, sticky score panel `.sp` with server-drawn radar (cos/sin Jinja globals, `keyword` filter),
   `.dots` radios, Save / Save & next (`go=next`)), `static/js/team.js` (live radar/total like judge_totals, question filters + My list,
   hash opens a section); `judge/teams.html` (all + flags), `judge/compare.html` (`.cmp-grid`, `.cmp-sec`); `org/results.html` on
   the same drag list (`.rs-*`: judges/balanced figures, prize toggles, slope + history + order-by buttons). Team page computes the
   ranking once (team_view(order=…)). Verified in Playwright: scoring, radar, total, save & next, #questions.
15. **Aurora canvas (boss: "aurora seems good… judges must find it easy and beautiful to read")**: `body::before` drifting Crimson/
   amber glow + 64px grid on `html` (`--grid-c`, `--aur-*` per theme), report prose 17px/1.78, 66ch, serif lead, lit h3 marks.
16. **Black-hole portal (boss: both pages, "use the crimson stripe background for the home page")**: component `.bh` in
   components layer + `_blackhole.html` macro + `static/js/blackhole.js` (`a[data-fall]` grows the dark over the screen, then
   navigates). `/` portal gates = black holes (arbiter Crimson, daemon violet, gatehub gold). `/arbiter` landing rewritten (new
   look): black hole in a field of Crimson `.beams`, figures strip, steps, judging-room preview, who/fair, closing band (`.lp-*`).
17. **Tests: 167 passed** (old design assertions rewritten to the new identity: rail, mark B, sprite wordmark, Space Grotesk +
   Newsreader, Crimson, no !important rules, no Google Fonts).
18. **Proof + push round (boss, 30 Nov)**: `redesign/build/proof.py` re-shoots all 65 pages of `redesign/current/pages.json`
   (before | dark | light | phone) into `redesign/after/` (index.html + sheet-<role>.png; gitignored). Merged origin/main (Pranav's
   AgentDaemon support widget + analytics beacon: kept in base.html + portal.html, CSP + `support_api_base` context).
   Hand polish: two-tone serif headline on 34 pages + setup ("step N of 10"), how-it-works steps, FAQ, gallery cards, project pitch,
   founders blocks (`.block-title`, stat row, org cards), black hole tilted (`--tilt:-14deg`), aurora everywhere (`html::after`
   bottom glow + scroll-driven hue turn). Port script: ink-filled blocks → accent with white text (`inkvar`), dead-CSS drop by usage
   (legacy.css 78 KB). Boss records the demo video himself. Generated images (share card, certificate) still old look = Phase 8.
**Still to do**: /design page (typeface + mark pick), hand-polish login/welcome/choose/organize, participant pages, gallery/
project/leaderboard/progress, organizer pages + setup, founders; sweep all 65 pages (both themes, 1440 + 390); perf numbers;
fix ranking.order() N+1; ask the boss to pick typeface + mark.

19. **1 Dec round (boss: speed, arrows, black hole, portal, report)**: speed fixes (grid on a fixed GPU layer, static aurora without blur,
   no backdrop-filter / blend modes, beams drift as one layer, spotlight once per frame, `engine.latest_reports` one-query ranking);
   measured locally 50–60 fps scrolling, 7–25 ms server time. ▲ ▼ arrows replace drag (room.js rewritten, saves queued). Black hole rebuilt
   after studying the Interstellar/EHT renders (lensed halo over and under, Doppler-bright side, thin streaked disk, photon ring, flare).
   Portal `/` hand-designed on the pre-rendered Crimson stripe art (`art/stage-wide.webp`, `stage-tall.webp`), no legacy.css. Team report
   sections hand-designed (verdict card, device frames, counted strengths/weigh tiles, lit journey, claim rows, commit timeline, equaliser).
   Live first-visit TTFB ~3.3 s vs 0.35 s warm = Render/Neon waking up (server, not front end).

20. **1 Dec, second round**: new-judge audit of the judging room (rail labels, "Your job here, in four steps", list column labels,
   plain FIG sentences, score-panel instruction, "counts 25% · Arbiter 4/10", phone "Score this team ↓", what happens after the last
   team); architecture diagram SCRAPPED (boss) → "Built with" chips (`reports.arch_stack`); black hole SCRAPPED (boss) → the
   **armillary** (`_armillary.html`, CSS 3D after agentdaemon.xyz's WebGL hero; no library); **question sheet** `/judge/<ev>/t/<team>/questions` (renamed from "demo sheet": boss, judges would not know "demo")
   (summary + only the picked questions + "Asked" ticks, printable); capacity: `ARBITER_WORKERS` default 20, `engine.max_builds()` 18
   in flight at GitHub (Free = 20 for the whole account) with our own queue, poll timeout counts GitHub run time only (queue limit 45 min);
   countdown says why it grew (`progress.estimate()["why"]`).

## Decisions (boss)
- **Mark: B1, the refined line (boss, 30 Nov, final).** Used everywhere (rail, header, footer, cards via cards.draw_mark). The favicon
  stays the B2 Crimson tile (reads best at 16 px). Typeface: **Beam** (boss, 30 Nov, final; CHOSEN = "beam" in tools/make_arbiter_font.py).
- **Home page signature (boss, 30 Nov): "something extraordinarily cool… black holes like portal, very attractive".** CSS-only (no WebGL):
  event horizon, spinning Crimson/amber accretion disk (conic-gradient), lensed photon ring, particles spiralling in; "Enter Arbiter" goes through it.
  Do it on the home page after the judging room; show the boss before rolling out.
- **Page sketches (emblem/seal/wing art) are DROPPED** in the new design (boss chose "Drop them"). Back links + role label stay.
  Update `tests/test_wayfinding.py` and `tests/test_site_pages.py` (they assert `page-art`, `art/emblem.webp`, Plus Jakarta Sans,
  `--accent:#7A1E2C`, `h1{font-family:var(--display)` …) to the new design; keep their behavioural intent (site-head/foot, acct + Sign out
  in the topbar, back link labels, "Organizer view"/"Judge view", no `class="side"` on public pages, TechGates by-line).
- One CSS file for the system + `legacy.css` loaded only on not-yet-redesigned pages (redesigned pages: judging room + /design).
- Logo: show 2–3 refined mark-B drafts on /design (ideas: b1 refined line A with pivot ring + hung pans; b2 solid monogram for 16px;
  b3 thin A with a lit gradient beam). Also an SVG favicon. Ask the boss with AskUserQuestion at the end (typeface + mark).

## Next steps (in order; stop after each step, the boss wants step-by-step)
1. ✅ DONE (see Done #7). `templates/_sprite.html`: SVG `<defs>` (`#gr` gradient b2→b1), mark drafts as `<symbol>`s, icons (rank, team, search, cmp, flag, pulse,
   home, users, sliders, trophy, cert, gallery, calendar, mail, code, share, plus, grip, sun, moon, dot, scale). Favicon `static/art/mark.svg`.
2. Jinja filter `railnav` in `arbiter/__init__.py`: turns the `{% block nav %}` `<a>` links (all roles' `_nav.html` + one-off nav blocks)
   into `<a class="ri" href aria-current><svg><use href="#i-…"></svg><span class="tip">label</span><span class="badge">n</span></a>`,
   icon chosen by href pattern; `phone=True` variant for `.tabnav`. Rename rail spacer class already `.rail-sp`.
3. **`templates/base.html`** new shell: `<html data-theme="dark">` + inline head script (`localStorage arb-theme`, default dark, before paint),
   preload only `SpaceGrotesk.woff2` (≤3 preloads), drop Google Fonts link, `arbiter.css?v=200`, `{% if not new_look %}legacy.css?v=200{% endif %}`
   (block/variable set by redesigned templates), rail (logo → /home, nav, spacer, theme button), topbar (back, `{% block crumbs %}`, ⌘K find,
   viewer label, theme, `_account.html` — must contain the logout form INSIDE `class="topbar"`), `{% block ticker %}`, `<main class="page">`
   flashes + content, phone `.pbar` + `.tabnav`, footer, palette + toast markup, `static/js/shell.js` (theme toggle with View Transitions,
   menus close on outside click/Escape, ⌘K palette collecting rail links + `#pal-data` JSON, spotlight --mx/--my, j/k hooks). Remove page-art.
   Update `_site_header.html`, `_footer.html`, `_account.html`, `_site_nav.html` to new markup (mark + `arbiter-word.svg` wordmark; TechGates
   lockup/word unchanged, `tg-ink` class for dark theme). Bump `?v=`.
4. `/design` page (localhost only, like `auth.dev_login_allowed()`): stage cover with ARBITER in the font, the 3 typeface drafts side by side
   (load drafts via @font-face in the page), mark drafts at 96/32/20/16 px dark+light, colours, type scale, components, both themes.
5. **Phase 3 backend**: `move_team` JSON branch (when `X-CSRF-Token` header / `Accept: application/json`): returns `{ok, order:[ids],
   from, to, moves:[…]}`; undo = another move back (history honest); reset = `do=reset`; organizer route `/org/<o>/e/<ev>/move` same.
   `judge_score`: `go=next` → redirect to next unscored team. Regression test in `tests/test_ranking.py`: 3+ teams, judge AND organizer move
   via JSON with the header (no csrf form field), order persisted, response JSON, room HTML has the drag list (`data-move-url`, a handle per
   team) and no `details.jr-move` popover. Optimistic concurrency: server returns its order, client reconciles.
6. **Phase 3 templates** (`judge/home.html, teams.html, compare.html, team.html`, + `org/results.html` drag + changes panel): look like
   `redesign/demo/` (#room, #team). Keep test-visible behaviour/strings where natural: "Start with X", "Next: X", "<b>0</b> of 3 scored",
   "Scored", "What Arbiter did before you arrived", "Changes the shared order that every judge and organizer sees" (in coach strip),
   flag labels like "A secret key in the code", "Your scores so far" + "<b>80</b>", "Ask about this first:</b> …", "Your scores for this
   team are saved.", "How to use this page", organizer: "exactly what your judges", "Judges' scores", "teams ranked", all report sections
   (story + `report/_report.html` full findings). Keep `id="team-<slug>"` anchors. Score form stays a real POST form (radio `s_<id>`
   0–10 + `n_<id>` notes) styled as `.dots`; radar updates live. `static/js/room.js` (≤ ~6 KB): drag (mouse: grab row, 6px threshold, click on
   name opens team; touch: handle only; keyboard: Space/↑↓/Space on handle), POST with `X-CSRF-Token`, optimistic UI, undo toast,
   "Arbiter #5 → #1" deltas, slope chart + timeline update, coach strip (localStorage `arb-coach`), one-time lift nudge on row 2, j/k/↵.
   Gotchas: listen to pointermove/up on window (insertBefore drops capture); `minmax(0,1fr)`; pad gradient numerals.
7. Update the old tests' copy assertions (test_judges, test_wayfinding, test_site_pages, test_writer, test_organize) → `pytest -q` green.
8. Proof: Playwright screenshots (`.venv` has playwright) of every Phase 0 + 3 page, dark+light, 1440 + 390; freeze `.rv`; page weight
   (CSS ≤ 60 KB gz, JS ≤ 20 KB, ≤ 3 preloaded fonts); before/after; SendUserFile; AskUserQuestion for typeface + mark; list next phases
   (1 Front door, 2 Public site, 4 Organizer, 5 Participant, 6 Public results, 7 Founders, 8 Images & email) and WAIT.

## Environment notes
- `python` is not on PATH: use `.venv/Scripts/python`. Bash tool works (Git Bash).
- Port 8800 was taken by another process; the `arbiter` preview started on **8801**. Local test sign-in on /login.
- Don't spawn subagents unless the boss asks (usage).
