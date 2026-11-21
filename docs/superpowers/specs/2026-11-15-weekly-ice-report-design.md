# Weekly ice report: design

2026-11-15. A second ice maker's report next to `/ice`: how much the ice curled each week of the
season, on all sheets together and on each sheet, and whether each week differs clearly from the
week before.

## Why

The club's ice maker wants to compare one week's ice with the next and see trends over the season.
The user asked for the curl across all sheets for a whole week, with a trend line for each sheet.

A throwaway report on real data (league games from Oct 19 to Nov 13) showed the method works. It is
private at https://claude.ai/artifact/5uYAEaCmmM7rgcohuZYuco, and the scripts that made it are in
`~/curling-work/ice-weekly` (`extract.mjs`, `ana.py`, `vernight.py`). The user liked it and asked for the real
page. It found:

- All sheets together read 69.8, 66.3, 61.6 and 62.8 in on the Curl figure for the weeks of
  Oct 19, Oct 26, Nov 2 and Nov 9. The spike's weeks ran Monday to Sunday; the real page's run
  Sunday to Saturday (below), so its figures for these weeks will differ somewhat.
- Mondays to Fridays curled less from Nov 2 on, and Sunday already did on Nov 1, so the change
  came between Fri Oct 30 and Sun Nov 1. Monday weeks split that Sunday from the weekdays around it.
- Week to week, a change of about 4 in on one sheet, or 2 in for the club, shows clearly.
- Each week was processed by different pipeline versions. On nights that mixed versions, newer
  versions read about 1 in more curl, not less, so the versions do not explain the trend.

## Goals

- A page for signed-in members that shows every week of the current season. For each week it
  gives one figure for all sheets together and one per sheet. Each figure carries a likely range,
  and each week's change from the week before is called clear or not.
- **Weeks run Sunday to Saturday**, Seattle time (the user's choice). A week is named by its
  Sunday: "week of Nov 1" is Sun Nov 1 to Sat Nov 7. A week's Sunday games are read with the
  weekdays that follow them, which keeps the Oct 30 – Nov 1 change at a single week boundary.
- It reads the same rocks and the same two figures as `/ice`:
  - rocks that came to rest in the house without touching a stone;
  - the **Curl figure**, sideways at rest from the thrown line;
  - the **last-10 m bend**, which does not depend on weight.
- Weeks are fair to compare. Every league draw is set against itself in other weeks, so a week
  changes because the ice changed. A different mix of leagues on a sheet does not move it.
- The page costs one small request, whatever the length of the season, and works on a phone.

## Non-goals

- Ice speed. The user asked for curl only.
- The side-of-sheet and turns breakdowns. `/ice` keeps those.
- Notes on what the ice maker did and when. Possible later, not now.
- Any change to `/ice` itself, apart from a link between the two pages.

## Anti-goals (a failure even if it works)

- A weekly figure that moves because of a software version or a league mix, not the ice.
- A second definition of curl that disagrees with what the charts and `/ice` show.
- Stating a change without its likely range, or calling a change clear when its range crosses
  zero.

## Constraints

- **The API's limits.** It runs on Cloud Run with 512 MiB, 1 vCPU and CPU throttling, and it has
  run out of memory before (`load_doc` holding parsed docs). Requests must not load timelines in
  bulk.
- **No Node on the server.** Neither `Dockerfile.api` nor `Dockerfile.worker` has Node.
- **The curl code is JavaScript only.** The Curl figure and the last-10 m bend exist only in
  `frontend/core/ice.mjs`, through `line.mjs` (`curlEnd`, `lineNumbers`) and `timeline.mjs`
  (`buildGameView`).
- **Timelines are large.** One game's timeline is 0.3 to 1 MB. A league week is about 75 games.
- **Sign-in.** Signed-in members only, as on `/ice` and Thinking time.
- **Time zone.** Times and weeks follow America/Los_Angeles. A week starts at local midnight
  between Saturday and Sunday, and a late Saturday draw is Sunday in UTC, so a game's week must
  come from its local date. Daylight saving ended at 2 am on Sun Nov 1, 2026, a few hours into
  the week of Nov 1, so that week is an hour longer.
- **The video input changed in November.** League games were read from YouTube until camera-direct
  took over:
  - Sunday Skips sheets 3 and 4 on 11/08;
  - Monday Open on all sheets from 11/09, and Tuesday Supper and Super from 11/10;
  - every league from 11/14 (cameras by default, with no YouTube copy kept).

  The input isn't part of the processing version. `Run.source` records it, but the Source doesn't
  carry it. A step in curl at the switch would look exactly like an ice change.
  - The spike hints at one. In its (Monday) week of Nov 9, the camera nights changed by +5.0 in (Monday) and
    +2.2 in (Tuesday) against the week before, while the YouTube nights changed by −1.1 to +2.3 in.
    That's two or three draws a night, too few to say.
  - The YouTube copies of the camera games from 11/08 to 11/13 stay in the workers' recording cache
    for 21 days, so a same-game comparison is possible only until about Nov 30.
- **The early season ran on older pipelines.** Games from Sep 27 to Oct 18 were processed by
  versions older than any the spike checked (some were reprocessed later).

## Approaches

1. **Port the curl reading to Python and store each game's rocks on the game (chosen).**
   - Python reads each game's untouched house rocks once, when the game's thinking-time summary
     is refreshed.
   - The rows are stored on the Source the way `thinking` is.
   - A test runs the JavaScript and the Python on the same real timelines and fails on any
     difference, so the two can't drift apart.
   - It needs no new runtime and costs little per game, and it reuses an existing pattern.
   - The cost is a second copy of about 250 lines, kept in step by that test.
2. **Put Node in the API image and run the viewer's own code.** This keeps one copy of the code.
   But the image grows by about 100 MB, and every summary starts a Node process inside a 512 MiB
   service that has already run out of memory. A separate Node service avoids the memory problem
   but adds a service to build, deploy and secure.
3. **Send the browser cut-down timelines.** Tested on 60 games, a timeline cut to the fields
   `iceRocks` reads gives identical rows. It is still 75 KB per game compressed, about 5.6 MB per
   week, so a season-long trend can't load on a phone.

Approach 1 was chosen. The user handed over the how ("let's go ahead and build it"), so this is
Claude's call, recorded here for the user's approval.

## Design

### 1. Each game's ice rocks (server)

**Module.** `src/curling_score/service/ice_rows.py` holds `rows(doc, game_index) -> list[row]`, a
faithful port of `iceRocks` for one game of a served game doc, with no overrides. A rock is
counted when all of these hold:

- it is not missing;
- `lineReason` passes. That checks the schema version, that the rock was thrown and seen, a broom
  (or the doubles exception), and a line.
- the `curlEnd` it reads says no hit, and it has a Curl figure;
- it is at rest inside the house (`R.inHouse` from `constants.mjs`);
- its turn is left or right.

What the port must reproduce:

- the order shots are laid out in, including `before` moves when there are no overrides;
- the `stones_before` chain;
- `struckStones`, the track and path reach tests, `trackBreak`, and the `PATH_CONTACT_M` fallback;
- `lineX`, `CURL_MIN_M`, `turnOf`, `tailBend` (`tangentAt`, `lstsq`), `sideOf` and `rpmOf`.

**What a row holds.** `[end, curl_m, tail_m | null, turns | null]`. `curl_m` and `tail_m` are
positive when the rock curled the way it was turned; `turns` is rpm ÷ 2.5. Lengths are rounded to
the millimetre and turns to 0.01. Side is left out, because the weekly page doesn't bin by it.

**Storage.** A new `Source.ice` field holds
`{"run_id", "play_start_s", "v": ICE_ROWS_VERSION, "input": "youtube" | "cameras", "rows": [...]}`.
`input` comes from the run's `source`. That's about 1 KB per game.
`current_ice(src)` returns it only when `run_id`, `play_start_s` and `v` all still match, the way
`thinking_report.current` works.

**Version.** `ICE_ROWS_VERSION` is a constant in `ice_rows.py`. It goes up whenever the curl logic
changes in `ice.mjs`, `line.mjs` or `timeline.mjs`, which the parity test forces, so old rows read
as stale.

**Refresh.** Rows are computed beside the thinking summary, from the same loaded doc, in
`refresh_thinking` / `keep_thinking_current` (generalised to refresh both). That covers run
completion and stale games. A new admin route, `POST /api/admin/backfill-ice?limit=`, mirrors
`backfill-thinking`: it is idempotent and bounded, takes a run's games together so its timeline
loads once, and returns `remaining`.

### 2. The weekly endpoint

`GET /api/reports/ice/weekly`, for signed-in members only (401 otherwise, like `/api/reports/ice`).
It is built from `repo.list_sources` alone and never loads a timeline.

- **Season.** Games that `games_listed` returns, starting at or after Sep 1 of the current season
  (a season runs Sep to Aug), Seattle time.
- **Season start.** It can be set later than Sep 1 (a constant). See the early-season check under
  Rollout.
- **Each game:** `sid`, `sheet`, `start` (ISO), `week` (the Sunday's date, Seattle), `slot`, the
  processing version's short form (`2026.11.10.1`), the input (`youtube` / `cameras`), and either
  its rows or `"pending"` when its `ice` is missing or stale.
- **Which games count.** Only slots played in at least two weeks of the season count. A one-off
  event, such as a bonspiel or a playoff, forms a slot seen in one week only. Its rocks say nothing
  about week-to-week change, and with slot effects held fixed they would narrow the ranges falsely.
  The page notes how many games were left out this way.
- **Slot.** League (`thinking_report.league_of`), format, weekday, and the draw's index within the
  day. Draws split where a game starts more than 90 minutes after the draw before it began, using
  the `ice_report.draws` grouping. The draw's rounded start time (`7:00 pm`) labels it.
- **Shape.** Columnar arrays to keep it small. A full season is about 45,000 rocks, roughly 600 KB
  of JSON or 150 KB compressed. Served with `json_revalidated(..., "private")`.

### 3. The weekly arithmetic (browser)

A new `frontend/core/iceweekly.mjs` does this, tested in Node like `ice.mjs`.

- **Readings.** Curl figure (`curl_m`) and last 10 m (`tail_m`), switched by a toggle. Figures are
  shown in inches.
- **Adjusted level.** A two-way median polish over the whole season, `reading ~ cell + slot`, with
  6 iterations.
  - For the per-sheet panels, cell = sheet × week. For the all-sheets panel, cell = week.
  - A cell's level is its effect plus the median slot effect over all rocks, so levels sit on the
    usual scale.
- **Likely range (95%).** Resample a cell's games with replacement 1,000 times. The slot effects
  stay fixed at the full fit. The spike refit them on every draw, which is too slow for a season
  in a phone's browser; the plan must check that the fixed version lands within a few tenths of
  an inch of the spike's ranges.
- **Week-over-week change.** The difference of the two cells' resamples, called clear when its
  range excludes zero.
- **Same-draw count.** For each slot played in both weeks, with at least 3 rocks in each (on that
  sheet, for a sheet panel), say whether its median went down or up. Shown as "lower in 14 of 17
  draws".
- **Minimums.** A cell needs 3 games and 8 rocks for a figure. A change needs both cells.
- **By night.** For the newest three week pairs, and for each weekday: the median of that night's
  slot changes, all sheets pooled, and how many draws were lower.

### 4. The page

The page is at `/ice/weekly` (`data-page="iceweekly"`, `frontend/site/IceWeekly.jsx`). `/ice` and
`/ice/weekly` get a two-way switch, "Week by week · Draw against draw", so each reaches the other.
The header links are unchanged.

The layout follows the spike:

- **Summary line.** The newest complete week against the week before, all sheets: the change,
  its range, and the same-draw count.
- **Six panels:** all sheets, then sheets 1 to 5.
  - All panels share one y axis.
  - Each sheet panel draws its own line with range whiskers, plus a grey all-sheets line.
  - The newest point is labelled.
  - Under each panel, each week's change from the week before, newest first, showing the latest
    four.
- **Current week.** A week whose games aren't all played and processed is drawn as a hollow point
  labelled "so far". The panels say how many games are still processing.
- **When did it change?** The by-night table.
- **Every number.** A table of each panel and week: figure, likely range, median rock, rocks,
  games, mean turns, and the versions that processed it.
- **How it's worked out.** The method, in the spike's words.
- **Interaction.** Hover and keyboard focus show a tooltip per week. The tables carry every value,
  so nothing depends on the tooltip.
- **Look.** The site's colours and fonts. The series is blue (#2a78d6, #3987e5 in dark mode) and
  the all-sheets reference line is grey.
- **Signed out.** A sign-in card, as on `/ice`.

Versions are listed per week in the table but not marked on the chart. They change nearly every
week, and the spike found they don't drive the trend. This is Claude's call; the spike page said
the real page should mark them.

**The switch to cameras.** The input changes once, so it is marked on the chart: a thin vertical
line at the first week read mostly from the cameras, labelled "Cameras from here". The table also
shows each week's mix of inputs. What else the page does at the switch depends on the camera
check under Rollout:

- if the cameras read the same as YouTube, the lines run straight through;
- if they read differently, the lines break at the switch, and the change across it is not called
  clear or not.

### 5. Testing

- `tests/test_ice_rows.py`: Python cases mirroring `test_ice_js.py`'s synthetic rocks, covering
  untouched against hit, the house edge, turns, the tail bend, `stones_before`, the track break
  and doubles without a broom.
- **Parity test** (skipped without Node). Node runs `iceRocks` and Python runs `ice_rows.rows` on
  real fixture timelines, and every row must match to 1e-6. Add 2 or 3 cut-down real timelines as
  fixtures: a fours game with hits, a doubles game, and a game with `before` moves if one exists.
  Cutting a timeline down is proven to leave `iceRocks`' output unchanged (`slim.mjs` in the kit).
- `tests/test_ice_weekly_js.py` (Node), for `iceweekly.mjs`:
  - the polish recovers week effects built into made-up data;
  - the changes, same-draw counts, minimums, the partial week and the by-night table.
- **API tests.** Sign-in, the payload's shape, pending games, the season's start, and week keys:
  a 9 pm Saturday draw (Sunday in UTC) stays in its Saturday's week, a Sunday game starts a new
  week, and Sun Nov 1 with its change from daylight saving lands in the week of Nov 1.
- **A check during the build, not a test.** Switch the kit's `ana.py` to Sunday weeks (its
  `week_of`), rerun it, and compare the finished arithmetic's output on the spike's rows with that
  `weekly.json`. The kit has no games from Sun Oct 18, so its first Sunday week is short a day.
- **Phone check.** The page renders at 390 px using `devserve` and `cdp.mjs`, and
  `test_frontend_build.py` passes.

### 6. Checks before launch

Do both early in the build, because the camera pairs expire.

**Cameras against YouTube, game by game.**
- Read the same games from both inputs and compare their rows with the kit's method (`vernight.py`'s
  game-level residuals, or straight per-rock pairs matched by end and rock).
- Start with the paired charts Gate B already made: Sunday Skips sheets 3 and 4 on 11/08, against
  their YouTube copies.
- If that's too few games, analyse the kept YouTube copies of the 11/09 and 11/10 camera games on a
  worker. Ask the user before using worker time, and keep clear of league and practice hours.
- The answer sets how the page treats the switch (above). A difference under about 1 in is the
  same.

**The early season.**
- Extend the same-night, mixed-version comparison (`vernight.py`) back to Sep 27.
- If the older versions read the same, the season starts with the first league week.
- If they don't, set the season start to the first week that passes, and ask the user separately
  whether to reprocess the earlier weeks. That's days of worker time.

### 7. Rollout

- Build on branch `ice-weekly` in `.claude/worktrees/ice-weekly`.
- Ask the user before deploying (`deploy/deploy-api.sh`) or pushing.
- After the deploy, call `backfill-ice` in batches of about 25 until `remaining` is 0. The season
  is about 650 games.
- The Measurements page needs no change, because no rock's figure changes.

## Left to the builder

- The exact JSON field names and rounding.
- Whether `ice_report.draws` and the slot grouping share one helper.
- The chart's drawing details, within the spike's look.
- How refreshing thinking time and refreshing ice rows are factored together.

## Check results (2026-11-21)

From 664 league games (Sep 26 - Nov 21), details in `~/curling-work/ice-weekly/checks.md`.

- **The season so far**, all sheets, Curl figure: 78.8, 74.0, 69.7, 69.8, 67.8, 61.8, 63.0
  and 61.0 in for the weeks of Sep 27 to Nov 15. With Sunday weeks, Oct 25 -> Nov 1 is one
  step: -6.0 in, lower in 15 of 16 draws.
- **The input switches back and forth.** Only 28 games were read from the cameras, almost
  all in the week of Nov 8 (Sunday Skips sheets 3-4, Monday Open, Tuesday Supper and Super).
  The worker box with the camera link (the Ryzen) has been offline since about Nov 16, and
  every game since is read from YouTube. Cameras come back when it does.
  - So the page marks each week by its input ("cameras", "part cameras"), instead of one
    "Cameras from here" line (a ruling during the build).
- **Cameras against YouTube.** The same-game comparison can't be done now: the Gate B
  YouTube copies and the kept recordings are on the offline Ryzen. Doing it another way means
  analysing the camera games' YouTube videos on the laptop, which is the user's call.
  - Estimate from public data: Mon/Tue went YouTube -> cameras -> YouTube while the other
    nights stayed on YouTube. Cameras read +4.1 in [+1.6, +6.9] more on the Curl figure and
    +1.4 in [+0.3, +2.6] on the last 10 m. Weeks with no switch gave +2.6 and -0.8 by chance.
  - So cameras probably read more curl, but it isn't proven. Task 7 waits for the user.
- **The early season.** Version families before Oct 31 read the last 10 m within about 1 in
  of the newest versions. On the Curl figure they read 2-4.5 in *less*, but every range
  crosses zero.
  - The decline is not a software artifact, but early weeks can't be called comparable to
    within 1 in. The rule ("start at the first week that passes") would start the page at
    Nov 1.
  - Built with `SEASON_FLOOR = None` (the whole season) until the user decides.
