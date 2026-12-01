# Try this shot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Open the hit simulator from any rock of a game on the house the thrower faced, with the played shot queued (hits and, new, draws), and show what really happened beside the replay.

**Architecture:** A pure core module turns a rock of the game view into a hand-over state that the game page puts in `/hits/try#shot=…` (base64url JSON). The simulator page decodes it into its set-up. The engine gains draws: a stone at the far hog line with a line (`lineX`), the weight map's speed and a new hog-line heading map, run in `simulate` from there. The heading map is fitted in fit_ice on the long camera's path at the hog line; check.mjs gains a draws check that the page's accuracy note quotes.

**Tech Stack:** Plain ES modules in `frontend/core` (no DOM, tested under node from pytest), React in `frontend/site` and `frontend/viewer` (built by `cd frontend && npm run build` into committed bundles), node scripts in `scripts/hitsim`.

**Spec:** `docs/superpowers/specs/2026-12-01-try-this-shot-design.md` (approved 12-01). The simulator it builds on: `docs/superpowers/specs/2026-11-30-hit-simulator-design.md`, `scripts/hitsim/README.md`.

## Global Constraints

- Branch `hit-sim` in the worktree `/home/tcuser/src/curling_score/.claude/worktrees/hit-sim`. Never push, merge or deploy.
- Never run the whole test suite on this box (it runs out of memory): run only the test files a task names.
- Python: `/home/tcuser/src/curling_score/.venv/bin/python -m pytest <files> -q -p no:warnings`.
- No new server route or API, and nothing revealed that the game page on screen doesn't already show.
- `/hits/try` with no `#shot=` (or a malformed one) opens empty and works as today.
- Hits are unchanged: `planThrow`/`throwAndRun` run from the contact; "Throw anyway" from the hog line.
- Draws start at the far hog line, `HOG_Y` (6.401), and run in `simulate` from there.
- The hand-over is `/hits/try#shot=<base64url of JSON>`, version `v: 1`; unknown fields are ignored.
- On `/c/` the back link is the chart's view-only address (`doc.chart.share_url` with the rock's hash); a `/c/` chart without one gets no back link. `/s/` and `/g/` use their own address.
- A draw's line: the long camera's path (`shot.line.path`, `[y, x]` pairs) at the far hog line; else the first overhead track sample with `y <= TRUSTED_Y` (3.0); else none.
- The hit target: the `stones_before` stone of the struck stone's colour nearest its place before the throw, within 0.10 m.
- Page title text "Try a shot"; the route stays `/hits/try`; the simulator stays members-only.
- The weight slider runs 7 to 17 s.
- Any change to `frontend/core/hitsim-params.mjs` or to a bundled source is followed by `cd frontend && npm run build`, and `src/curling_score/service/static/site.js`, `src/curling_score/viewer/app.js` and `frontend/.buildstamp.json` are committed with it.
- The params file is written only through `scripts/hitsim/write_params.mjs`.

## Review Focus

1. A shared simulator link opened by someone signed out must keep its `#shot=` through sign-in (the emailed-link flow stores `pathname + search + hash` via `safeNext`). Test: Task 5.
2. A malformed, truncated or future-version `#shot=` must open the page empty, not break it. Test: Task 3.
3. A rock whose house holds stones outside the set-up's area, or overlapping, must open with the rest and a note. Test: Task 5.
4. The first rock of an end (an empty house, or doubles' placed stones) must open like any other. Test: Task 3.
5. A draw target dragged beyond the slider's range must clamp to the nearest reachable weight, not fail. Test: Task 1.

---

### Task 1: Draws in the engine

**Files:**
- Create: `frontend/core/hitsim-draw.mjs`
- Modify: `frontend/core/line.mjs` (add `hogCrossing`)
- Modify: `tests/js/hitsim_seed.mjs` (add `throw.hogHeading: { h0: -1.0, h1: 0.3 }`)
- Test: `tests/test_hitsim_js.py`

**Interfaces:**
- Consumes: `simulate`, `outOfPlay` (hitsim.mjs); `speedAt`, `spinAt`, `HOG_Y`, `TRUSTED_Y` (hitsim-throw.mjs).
- Produces (all exported):
  - `hogCrossing(path, y = 6.401) -> {x, slope} | null` in `line.mjs`: `path` is `[[y, x], …]` (shot.line.path's order). Linear interpolation between the two points straddling `y`; `slope` is that segment's x change per metre down-sheet, `(x2 - x1) / (y1 - y2)`. Null when no segment straddles `y`.
  - `hogHeadingAt(split, w, P) -> radians`: `(P.throw.hogHeading.h0 + h1 * split)` degrees, signed and scaled by spin exactly as `headingAt` is (`Math.sign(w) * Math.min(1, |w| / P.ice.wSat)`).
  - `drawRun(split, turn, rpm, P) -> {dx, dy, path: [[x, y], …], out}`: a stone alone from `(0, HOG_Y)` at `speedAt(split, HOG_Y, P)`, heading `hogHeadingAt`, spin `spinAt(turn, rpm, P)`, run with `simulate` to rest or out of play; `(dx, dy)` its offset from the start at the end, `path` its positions (at least every 0.1 m), `out` whether it left play.
  - `planDraw({color, lineX, split, turn, rpm}, P) -> {shooter, target: {x, y}, approach: [[x, y], …], out} | {invalid: "too-light"}`: `shooter` is `{id: "shooter", color, x: lineX, y: HOG_Y, vx, vy, w}` (velocity as planThrow builds it: `vx = v sin h`, `vy = -v cos h`); `target` and `approach` are drawRun's end and path moved by `lineX`. Invalid when `speedAt(split, HOG_Y, P) <= 0.05`.
  - `drawFromTarget({x, y}, turn, rpm, P, [lo, hi] = [7, 17]) -> {lineX, split}`: the split in `[lo, hi]` whose untouched run stops at `y` (bisection on `HOG_Y + dy`, which rises with the split), clamped to `lo` or `hi` when `y` is beyond reach; `lineX = x - dx` at that split.
  - `lineXFrom({x, y}, split, turn, rpm, P) -> number | null`: the `lineX` whose untouched path passes `x` at `y` (the path's x offset interpolated at `y`); null when the run never reaches `y`.
  - `throwDraw(input, stones, P) -> {plan, result}`: `planDraw`, then `simulate([...stones, plan.shooter], P)`; `result` null when the plan is invalid.

- [ ] **Step 1: Write the failing tests** in `tests/test_hitsim_js.py` (a `DRAW = ["hitsim.mjs", "hitsim-throw.mjs", "hitsim-draw.mjs"]` module list; `hogCrossing` reached by importing `line.mjs`):
  - `test_hog_crossing_interpolates`: `hogCrossing([[8, 0.10], [6, 0.20], [4, 0.40]])` → `x ≈ 0.10 + (8 - 6.401) / 2 * 0.10`, `slope ≈ 0.05`; a path entirely above or below 6.401 → `null`.
  - `test_hog_heading_follows_the_spin`: with SEED, `hogHeadingAt(14, +w)` = `-hogHeadingAt(14, -w)` and equals `(-1.0 + 0.3 * 14)` degrees in radians for `|w| >= wSat`; `0` for `w = 0`.
  - `test_untouched_draw_stops_near_the_weight_maps_rest`: `planDraw({color:'r', lineX: 0.2, split: 14, turn:'in', rpm: 10}, SEED)` has `shooter.y == 6.401`, `shooter.x == 0.2`, `|target.y - restY(14, SEED)| < 0.15`, and `target.x > 0.2` (an in-turn curls toward +x).
  - `test_draw_from_target_round_trips`: from that plan's target, `drawFromTarget(target, 'in', 10, SEED)` gives `split ≈ 14` (abs 0.01) and `lineX ≈ 0.2` (abs 0.005).
  - `test_draw_target_beyond_reach_clamps` (Review Focus 5): a target at `y = -20` gives `split == 7`; one at `y = 6.0` gives `split == 17`.
  - `test_line_x_from_a_point_puts_the_path_through_it`: `lineXFrom({x: 0.5, y: 3.0}, 14, 'out', 12, SEED)`, then `planDraw` with it has an approach point within 0.01 m of `(0.5, 3.0)`; `lineXFrom` at `y = -10` (beyond the run) is `null`.
  - `test_a_draw_meets_a_stone_in_its_way`: `throwDraw` with a stone placed on the untouched path at `y = 1.0` has `result.contacts.length >= 1`; with no stones, `result.final[0]` is within 0.01 m of `plan.target`.
  - `test_too_light_draw_is_invalid`: with `throw.weight` `{A: 7, B: 5.5, C: 0.042}`, split 25 is `{invalid: "too-light"}`.

- [ ] **Step 2: Run them to see them fail**
  Run: `/home/tcuser/src/curling_score/.venv/bin/python -m pytest tests/test_hitsim_js.py -q -p no:warnings -k "hog_crossing or hog_heading or draw"`
  Expected: FAIL (module `hitsim-draw.mjs` not found).

- [ ] **Step 3: Implement** `hogCrossing` in `line.mjs` and `hitsim-draw.mjs` with the interfaces above, and add `hogHeading: { h0: -1.0, h1: 0.3 }` to SEED's `throw`. drawRun memoizes nothing; it is called once per change.

- [ ] **Step 4: Run them to see them pass**, then the whole file: `… -m pytest tests/test_hitsim_js.py -q -p no:warnings`. Expected: PASS, except `test_live_params_have_the_right_shape` may not yet require `hogHeading` (Task 2 adds it).

- [ ] **Step 5: Commit** `frontend/core/hitsim-draw.mjs frontend/core/line.mjs tests/js/hitsim_seed.mjs tests/test_hitsim_js.py` — "hitsim: draws in the engine (planDraw, drawFromTarget, lineXFrom)".

### Task 2: The hog-line heading map

**Files:**
- Modify: `scripts/hitsim/reduce.mjs` (ice rows gain `hog`)
- Modify: `scripts/hitsim/fit_ice.mjs` (fit, patch and report `throw.hogHeading`)
- Modify: `scripts/hitsim/README.md`
- Modify: `frontend/core/hitsim-params.mjs` (through fit_ice only), and the bundles after a build
- Test: `tests/test_hitsim_scripts.py`, `tests/test_hitsim_js.py` (shape test)

**Interfaces:**
- Consumes: `hogCrossing` (line.mjs).
- Produces:
  - Each ice row gains `hog: {x, slope} | null` (`hogCrossing(shot.line?.path)`).
  - `fitHogHeading(iceRows) -> {h0, h1, n}` exported from fit_ice.mjs: least squares of `deg` on `[1, split]` over rows with `hog`, a split and a curl, where `deg = atan(hog.slope) * 180 / π`, negated for an out-turn (`curl` "left"), so it is toward the curl.
  - `fitPatch({date, heading, hogHeading, ice, window})`: `throw` carries `hogHeading: {h0, h1}` beside `heading`.
  - Live params: `throw.hogHeading {h0, h1}`.

- [ ] **Step 1: Write the failing tests**
  - `test_ice_rows_carry_the_hog_crossing` (scripts): on the fixture game, every ice row has a `hog` key; those not null have `x` within the sheet (`|x| < 2.4`) and agree with `hogCrossing` of their shot's path.
  - `test_hog_heading_fit_recovers_known_values` (scripts): synthetic rows with `deg = -1.5 + 0.35 * split` (slope `tan(deg)`, sign flipped for "left"), splits 12–16, recover `h0 ≈ -1.5` (abs 0.01), `h1 ≈ 0.35` (abs 0.001).
  - `test_fit_ice_patches_carry_the_heading_and_no_weight` (scripts, existing): add `hogHeading` to the input and expect `throw: {heading: …, hogHeading: …}`.
  - `test_live_params_have_the_right_shape` (js): `set(t) == {"spinFactor", "weight", "heading", "hogHeading"}`, `hogHeading` keys `{"h0", "h1"}`.

- [ ] **Step 2: Run them to see them fail.** `… -m pytest tests/test_hitsim_scripts.py tests/test_hitsim_js.py -q -p no:warnings -k "hog or fit_ice_patches or right_shape"`

- [ ] **Step 3: Implement.** reduce.mjs sets `hog` on ice rows. fit_ice's maps step reads the window's ice rows too, fits `hogHeading` beside `heading` (both in `--maps-only`), bootstraps it like `heading`, and adds a line and a table row to the maps report ("throw.hogHeading: the long camera's heading at the far hog line, toward the curl, on split; draws only"). README: fit_ice fits both heading maps; `--maps-only` refits both.

- [ ] **Step 4: Regenerate and write.** Back up `~/curling-work/hitsim/{ice,hits,throws}.jsonl` to `~/curling-work/hitsim/pre-draws/`, run `node scripts/hitsim/reduce.mjs ~/curling-work/hitsim/catalogue.json ~/curling-work/hitsim/tl ~/curling-work/hitsim`; `hits.jsonl` and `throws.jsonl` must be byte-identical to the backups (`cmp`). Then `node scripts/hitsim/fit_ice.mjs ~/curling-work/hitsim --from 2026-10-24 --to 2026-11-20 --maps-only`. Expected: `throw.hogHeading` written; the fitted heading at 12–16 s lands in 2–4.5° (the spec's measured 2.1–4.0°).

- [ ] **Step 5: Run the tests to see them pass**, then build (`cd frontend && npm run build`) and run `tests/test_hitsim_js.py tests/test_hitsim_scripts.py tests/test_frontend_build.py`. Expected: PASS.

- [ ] **Step 6: Commit** the scripts, README, params, bundles, buildstamp and tests — "hitsim: hog-line heading map for draws, fitted on the long camera's path".

### Task 3: The hand-over state (core)

**Files:**
- Create: `frontend/core/tryshot.mjs`
- Test: `tests/test_hitsim_js.py`

**Interfaces:**
- Consumes: `struckStones`, `curlEnd`, `turnOf`, `hogCrossing` (line.mjs); `buildGameView` (timeline.mjs) in tests only. Must not import the engine (it goes into the viewer bundle).
- Produces:
  - `shotToTry(shot, {fromUrl, label, houseKnown}) -> state | null` (null for a missing rock), the spec's JSON shape:
    `{v: 1, from: {url, label} | null, house: [["r"|"y", x, y], …], shot, after: [[…]], notes: [string]}`, metres rounded to 0.01, angles to 0.001 rad. `shot` is `{color: "red"|"yellow", split: number|null, turn: "in"|"out"|null, rpm: number|null, kind: "hit", target: index into house, impact: radians}` or `{…, kind: "draw", lineX}` (long camera at the hog) or `{…, kind: "draw", through: [x, y]}` (first overhead sample at `y <= 3.0`) or `{…, kind: "draw"}` (no line). `turn` from `turnOf(shot)`: "right" → "in", "left" → "out".
  - Notes, exact copy: `"Spin not recorded: in-turn, 10 rpm."` (no rpm or no turn), `"Split not recorded: Normal weight."`, `"The house before this rock isn't known."` (`houseKnown` false), `"The stone this rock hit isn't in the house before it: shown as a draw along its line."`, `"Line not recorded."`.
  - `encodeTry(state) -> string` (base64url of the UTF-8 JSON, no padding) and `decodeTry(hashOrString) -> state | null`: accepts `"#shot=…"`, `"shot=…"` or the bare payload; null for anything that isn't valid base64url JSON with `v === 1`, a `house` array and a `shot` object.

- [ ] **Step 1: Write the failing tests** (fixture: `tests/fixtures/hitsim/s_06Qlhcjg3LYXwnvF5.json.gz`, a doubles game, through `buildGameView(doc, 0, {})`):
  - `test_try_state_for_a_hit`: the first rock of the fixture whose `struckStones` is non-empty: `kind == "hit"`; `house[target]` has the struck stone's colour and lies within 0.10 m of its place before; `impact` points from that stone to curlEnd's point (`atan2`); `after` equals the rock's `stones` (rounded).
  - `test_try_state_for_a_draw`: a rock with no struck stone and a long-camera path across the hog: `kind == "draw"`, `lineX == round(hogCrossing(path).x, 2)`.
  - `test_try_state_falls_back_to_the_track`: the same rock with `line` removed: `through` is its first track sample with `y <= 3.0`; with `track` removed too: no line, and the note `"Line not recorded."`.
  - `test_try_state_for_the_first_rock` (Review Focus 4): rock 1 of an end gives `house` equal to doubles' placed stones (or `[]`) and no house note.
  - `test_try_state_notes`: a rock with `spin` removed and `long_split_s` null carries both notes; `houseKnown: false` adds the house note.
  - `test_try_link_round_trips_and_refuses_junk` (Review Focus 2): `decodeTry("#shot=" + encodeTry(s))` deep-equals `s`; `decodeTry` of `"#shot=%%%"`, `"#shot="`, a valid payload with `v: 2`, and `""` are all `null`.

- [ ] **Step 2: Run them to see them fail.** `… -m pytest tests/test_hitsim_js.py -q -p no:warnings -k try_`

- [ ] **Step 3: Implement `frontend/core/tryshot.mjs`.** base64url via `TextEncoder`/`btoa` and `atob`/`TextDecoder` (globals in browsers and node). The hit's struck stone is `struckStones(shot)`'s one nearest curlEnd's point.

- [ ] **Step 4: Run them to see them pass.**

- [ ] **Step 5: Commit** — "hitsim: the hand-over state from a played rock (tryshot.mjs)".

### Task 4: Draws in the check and the accuracy note

**Files:**
- Modify: `scripts/hitsim/check.mjs`
- Modify: `frontend/core/hitsim-ui.mjs` (`accuracyNote`)
- Modify: `scripts/hitsim/README.md`
- Modify: params (through check.mjs), bundles after a build
- Test: `tests/test_hitsim_scripts.py`, `tests/test_hitsim_js.py`

**Interfaces:**
- Consumes: `planDraw` (Task 1); ice rows' `hog` (Task 2); `turnOf` (replay.mjs).
- Produces:
  - `drawCheck(iceRows, P) -> {median_m, p90_m, n}` exported from check.mjs: each held-out ice row with `hog`, a split and a curl replayed as `planDraw({color: "red", lineX: hog.x, split, turn: turnOf(curl), rpm}, P)`; its distance is `|plan.target - row.rest|`; invalid plans are skipped and counted in the report.
  - `check.draws: {median_m, p90_m, n}` written beside the existing check fields; a "## Draws" section in check.md.
  - `accuracyNote(P)`: when `check.draws` is there, appends `` ` Draws: an untouched draw typically stops within ${cm(median)} cm of where the real one did (9 in 10 within ${cm(p90)} cm).` ``

- [ ] **Step 1: Write the failing tests**
  - `test_draw_check_summarises_target_distances` (scripts): rows built from `planDraw` under SEED with their real rests moved by known distances (0, 0.1, 0.2, 0.3, 0.4 m) give `median_m ≈ 0.2`, `n == 5`; a row without `hog` is left out.
  - `test_accuracy_note_quotes_draws` (js): with `check.draws = {median_m: 0.42, p90_m: 1.3, n: 900}` the note ends with `"Draws: an untouched draw typically stops within 42 cm of where the real one did (9 in 10 within 130 cm)."`; without it, the note is as today.
  - `test_live_params_have_the_right_shape` (js): `check` keys gain `"draws"` with `{"median_m", "p90_m", "n"}`.

- [ ] **Step 2: Run them to see them fail.**

- [ ] **Step 3: Implement**, then run `node scripts/hitsim/check.mjs ~/curling-work/hitsim --from 2026-11-21`. Expected: `check.draws` written; the log and check.md give its median and p90.

- [ ] **Step 4: Build, run** `tests/test_hitsim_js.py tests/test_hitsim_scripts.py tests/test_frontend_build.py`. Expected: PASS.

- [ ] **Step 5: Commit** — "hitsim: the draws check and its line in the accuracy note".

### Task 5: The simulator page: draws, the hand-over and the replay

**Files:**
- Modify: `frontend/core/hitsim-ui.mjs` (`setupFromTry`, `asPlayedLine`)
- Modify: `frontend/site/HitSim.jsx`, `frontend/site/HitSimSheet.jsx`
- Modify: `src/curling_score/service/static/hitsim.html` (`<title>`)
- Test: `tests/test_hitsim_js.py`, `tests/test_service_api.py -k hits_try` (the shell still serves), a browser check

**Interfaces:**
- Consumes: `decodeTry` (Task 3); `planDraw`, `drawFromTarget`, `lineXFrom`, `throwDraw` (Task 1); `editHouse` (hitsim-ui.mjs).
- Produces:
  - `setupFromTry(state, P) -> {stones: [{id, color, x, y}], color, split, turn, rpm, mode: "hit"|"draw", targetId, impactAngle, lineX, ghosts: [{color, x, y}], from, asPlayed, notes}`: stones added one by one through `editHouse` (a stone it refuses is left out, and the note `"A stone outside the area that can be set up was left out."` added once); a hit whose target was left out becomes a draw along the long-camera line if any; unknown split → 9.5 (Normal), turn → "in", rpm → 10; `through` resolved with `lineXFrom` (falling back to its x).
  - `asPlayedLine(shot) -> string`: `"The shot as played: red, 12.5 s, in-turn 11 rpm."`, leaving out the parts not recorded.

- [ ] **Step 1: Write the failing tests** (js):
  - `test_setup_from_try_for_a_hit`: a state with three stones and a hit on index 1 → `mode "hit"`, `targetId` the second stone's id, `impactAngle` the state's, `ghosts` the `after` stones.
  - `test_setup_from_try_drops_what_cannot_be_set_up` (Review Focus 3): a house with a stone at `y = 7` (past the hog) and two stones 0.1 m apart keeps one of the pair, drops the other and the far one, and has the note once.
  - `test_setup_from_try_resolves_a_through_point`: `through: [0.5, 3.0]` gives `lineX == lineXFrom({x: 0.5, y: 3.0}, …)`.
  - `test_as_played_line`: the full sentence above, and `"The shot as played: yellow."` with split, turn and rpm all null.
  - `test_sign_in_keeps_the_shot` (Review Focus 1): `safeNext("/hits/try#shot=abc_-")` returns it unchanged (frontend/site/signinState.mjs, run under node).

- [ ] **Step 2: Run them to see them fail.**

- [ ] **Step 3: Implement the helpers, then the page.**
  - HitSim.jsx: on mount, `decodeTry(location.hash)` → `setupFromTry` → initial state (none: empty, as today). A Hit | Draw switch. Draw mode: the plan is `planDraw({color, lineX, split, turn, rpm})`; Throw runs `throwDraw`; the weight slider keeps `lineX`; the prompt says what a tap does. The back link (`← Back to the game: <label>`, `from.url`, opened in the same tab), the as-played line and notes show only for a page opened from a game. Clear drops the queued shot, the ghosts, the back link and the notes. Title text "Try a shot" (the header link too); the slider runs 7–17 s.
  - HitSimSheet.jsx: a `ghosts` prop drawn as faint outlines over everything, in set-up and during the run; in draw mode a target marker at `plan.target` and the approach from the hog line (as hits draw theirs); a tap or drag on the ice in draw mode calls `onDrawTarget({x, y})` (HitSim turns it into `lineX` and `split` with `drawFromTarget`), while dragging a stone still moves it.
  - hitsim.html: `<title>Try a shot · curling.dimmit.net</title>`.

- [ ] **Step 4: Build, run the tests** (`tests/test_hitsim_js.py tests/test_frontend_build.py`, and `tests/test_service_api.py -k hits_try`). Expected: PASS.

- [ ] **Step 5: Browser check** (headless Chrome through `scripts/cdp.mjs` at 390×844 with touch, and 1280×900; the local server `python <scratch>/serve.py 8790` serves the worktree's app with accounts off): open `/hits/try#shot=<a hit state>` and `#shot=<a draw state>` built with `encodeTry`; each opens with the house, the queued shot and the ghosts; Throw plays; a draw target dragged moves the target and the split label; `/hits/try` with no hash opens empty; `#shot=junk` opens empty; no console errors. Screenshots to `~/curling-work/hitsim/screens/try-*.png`.

- [ ] **Step 6: Commit** — "hitsim: draws on the page, opened from a game's hand-over, with the real result beside it".

### Task 6: "Try this shot" on the game page

**Files:**
- Modify: `frontend/core/tryshot.mjs` (add `tryFromUrl`)
- Modify: `frontend/viewer/App.jsx`
- Test: `tests/test_hitsim_js.py` (the back-link rule), a browser check

**Interfaces:**
- Consumes: `shotToTry`, `encodeTry` (Task 3); `withHash` (frontend/core/line.mjs); the viewer's `view`, `ui.ei`, `ui.si`, `flagPlace`, `doc.chart.share_url`, `config.hosted`.
- Produces:
  - `tryFromUrl(pathname, hash, chart) -> string | null` in `frontend/core/tryshot.mjs`: `/c/…` → `withHash(chart.share_url, hash)` when `chart?.share_url`, else null; anything else → `pathname + hash`.
  - A ⋯ menu item `Try this shot` beside "Save house image", hosted surfaces only, shown for a rock that isn't `missing`; it opens `/hits/try#shot=<encodeTry(shotToTry(shot, {fromUrl, label, houseKnown}))>` with `window.open(…, "_blank", "noopener")`. `label` is `flagPlace(view, ui.ei, ui.si, view.format).text`; `houseKnown` is true for the end's first rock, else the previous rock is neither `missing` nor `state_known === false`.

- [ ] **Step 1: Write the failing test** `test_try_back_link_never_carries_edit_access` (`tests/test_hitsim_js.py`): `tryFromUrl("/c/abc/", "#e=3&s=6", {share_url: "https://x/s/def/"})` → `"https://x/s/def/#e=3&s=6"`; with no `share_url` → `null`; `tryFromUrl("/g/s_1/", "#e=3&s=6", {})` → `"/g/s_1/#e=3&s=6"`.

- [ ] **Step 2: Run it to see it fail, implement `tryFromUrl` and the menu item, run it to see it pass.**

- [ ] **Step 3: Build, run** `tests/test_viewer_js.py tests/test_hitsim_js.py tests/test_frontend_build.py`. Expected: PASS.

- [ ] **Step 4: Browser check end to end** with `scripts/devserve.py` on a cached timeline (`PYTHONPATH=src .venv/bin/python scripts/devserve.py <timeline.json>`, from the main checkout's venv; it serves `/c/`, `/s/`, `/g/` and `/hits/try` from one app): on `/g/…`, pick a rock that hit and one that drew, ⋯ → Try this shot; the new tab opens with that rock's house before it, the shot queued and the real result as ghosts; Back returns to that rock; on `/c/…` the back link is the `/s/` address. Phone and desktop. Screenshots to `~/curling-work/hitsim/screens/try-game-*.png`.

- [ ] **Step 5: Commit** — "viewer: Try this shot, opening the simulator on the rock on screen".

### Task 7: Hand-off notes

**Files:**
- Modify: `scripts/hitsim/README.md`

- [ ] **Step 1:** Add a "Try this shot" section: where the hand-over is built (`tryshot.mjs`), its format and version, the back-link rule, and that the draws check (`check.draws`) is written by check.mjs. Confirm the rerun order still reads correctly (fit_ice fits `heading` and `hogHeading`).

- [ ] **Step 2: Commit** — "hitsim: README for Try this shot".
