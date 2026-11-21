# Weekly Ice Report Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A signed-in page at `/ice/weekly` that shows, for every Sunday-to-Saturday week of the season, how much the ice curled on all sheets and on each sheet, with likely ranges and week-over-week changes.

**Architecture:** A Python port of the browser's `iceRocks` (`service/ice_rows.py`) reads each game's untouched house rocks once, beside the thinking-time summary, and stores them on `Source.ice`. `GET /api/reports/ice/weekly` (`service/ice_weekly.py`) returns every game of the season and its rocks, columnar, from `list_sources` alone. The browser (`frontend/core/iceweekly.mjs`) does the median polish, ranges and changes; `frontend/site/IceWeekly.jsx` draws six panels.

**Tech Stack:** Python 3 / FastAPI / Firestore (MemoryRepo in tests), React 19 bundled by esbuild (`frontend/build.mjs`), pytest with Node subprocess tests.

**Spec:** `docs/superpowers/specs/2026-11-15-weekly-ice-report-design.md` (approved 2026-11-15, Sunday weeks). The spike kit it cites is `~/curling-work/ice-weekly`.

## Global Constraints

- Weeks run **Sunday to Saturday**, America/Los_Angeles. A week's key is its Sunday's ISO date (`"2026-11-01"` = Sun Nov 1 to Sat Nov 7). A game's week comes from its *local* start date (`ice_report.start_of(src)` in Seattle time).
- Two readings, exactly as `/ice`: `curl_m` (the Curl figure) and `tail_m` (last-10 m bend), metres, positive when the rock curled the way it was turned. Shown in inches (`× 100 / 2.54`).
- Signed-in members only: when `auth.enabled` and no uid, 401 with `"sign in to see the ice report"`.
- The weekly endpoint never loads a timeline. It reads `repo.list_sources(limit=EVERY_SOURCE)` through `games_listed`.
- Firestore rejects arrays directly inside arrays: everything stored on `Source.ice` is maps of flat arrays.
- No Node on the server. The JS stays the reference; the Python port must match it to 1e-6.
- `ICE_ROWS_VERSION` (in `ice_rows.py`) goes up whenever the port's output changes, so old rows read as stale.
- Minimums: a cell needs `MIN_GAMES = 3` games and `MIN_ROCKS = 8` rocks (reuse `ice.mjs`'s exports). A same-draw count needs ≥ 3 rocks for the slot in both cells. A by-night change needs ≥ 8 rocks for the slot in both weeks.
- Median polish `reading ~ cell + slot`, 6 iterations (slot effects first, then cell effects, as `ana.py`'s `polish`). Level = cell effect + the median over rocks of their slot effect. Ranges: 1000 resamples of each cell's games with replacement, slot effects fixed at the full fit, 2.5th–97.5th percentiles, seeded.
- Slot = `thinking_report.league_of(src)[0]` + format (`src.format or "fours"`) + weekday + draw index within that league's local day. A new draw starts where a game starts more than `ice_report.DRAW_GAP` (90 min) after the current draw's *first* game. Slots seen in only one week are left out and counted.
- Season: September to August. It starts on Sep 1 of the current season, or at `ice_weekly.SEASON_FLOOR` when that is set and later.
- Look: the site's tokens (`static/site.css`). The series is `#2a78d6` (`#3987e5` in dark mode); the all-sheets reference line is grey.
- Run Python tests from the worktree with the main checkout's venv: `PYTHONPATH=src /home/tcuser/src/curling_score/.venv/bin/python -m pytest <files> -q`, and check the exit code (the repo's config hides the summary). Never run the whole suite: it is OOM-killed on this box (exit 137).
- Build the frontend only with `npm run build` in `frontend/`, and commit `static/site.js` with `frontend/.buildstamp.json`.
- Ask the user before deploying or pushing. Quote times in Seattle time.

## Review Focus

- **A past week with games still processing** (a reprocess wave, or a version bump that stales the season): drawn hollow "so far", and the summary line compares the newest week with nothing pending. Test in Task 5.
- **A week with no games** (a holiday): the chart spaces weeks by date and leaves a gap. The change runs from the week before the gap to the week after and says both dates. Test in Task 5.
- **A thin sheet-week** (Sheet 1 had 7 games in the week of Oct 26; holiday weeks are thinner): no point, no change to or from it, and "too few games" in the table. The line breaks there instead of bridging the gap. Test in Task 5.
- **A game with no sheet**: it counts toward all sheets and toward no sheet panel. Tests in Tasks 4 and 5.
- **The season's first week, or no complete week yet**: no change and no summary, and the page says there is no week before to compare. It must not crash. Test in Task 5.

---

### Task 1: The checks before launch (spike kit only, no product code)

Run these first, because the camera pairs leave the workers' cache around Nov 30. Everything here lives in `~/curling-work/ice-weekly`. The results feed Task 4 (`SEASON_FLOOR`) and Task 7 (whether lines break at the cameras).

**Files:**
- Modify: `~/curling-work/ice-weekly/ana.py`, `extract.mjs`, `vernight.py`
- Create: `~/curling-work/ice-weekly/checks.md`, `~/curling-work/ice-weekly/cameras.py`
- Modify: `docs/superpowers/specs/2026-11-15-weekly-ice-report-design.md` (append "Check results")

- [ ] **Step 1: Switch the kit to Sunday weeks.** Copy `weekly.json` to `weekly-monday.json`. In `ana.py`, `week_of` returns `d - timedelta(days=(d.weekday() + 1) % 7)`, and the docstring says Sunday to Saturday. In `nightly`, the days are `["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]`. Run `python3 ana.py > ana-sunday.txt`. Expected: the weeks start on 2026-10-18, 10-25, 11-01 and 11-08, and 11-15 if any of today's games are in.

- [ ] **Step 2: Find the camera/YouTube pairs.** Gate B read Sunday Skips sheets 3 and 4 on 11/08 from the cameras and compared them with their YouTube copies. The results were appended to the camera-direct phase 3 `.results.md` (see memory `camera-direct.md`, 11/08 entries). Find the YouTube-copy timelines it compared. Download the camera games' served timelines (`https://curling.dimmit.net/g/<sid>/timeline.json`) into `cams/`, and the YouTube copies into `yt/`.

- [ ] **Step 3: Compare the pairs.** Write `cameras.py`. It runs `extract.mjs`'s rows over both folders (add a folder argument to `extract.mjs`), pairs rocks by `(end, number)`, and prints for `curl_m` and `tail_m`: the paired rock count, the median and mean paired difference (cameras − YouTube) in inches, and a bootstrap 95% range over games. **Same** means the range sits inside ±1 in. If there are fewer than 60 paired rocks, stop. Ask the user whether a worker may analyse the kept YouTube copies of the 11/09 Monday Open and 11/10 Tuesday games (memory `worker-ab-analyze.md`, `run_ab.sh`), outside league and practice hours. Then repeat.

- [ ] **Step 4: The early-season check.** Page `https://curling.dimmit.net/api/games?before=<iso>` back to Sep 27 into `page4.json`, and so on. Download any timelines of league games from Sep 27 to Oct 24 that `tl/` lacks. Add the new page files to `extract.mjs`'s list, rerun `node extract.mjs > rocks.jsonl`, then run `vernight.py` with version families that split out each early-season version. A family **passes** when, on nights that mixed it with versions ≥ 2026.10.31, its game residuals differ by less than 1 in. If a family never shares a night with a newer one, it can't be checked: say so rather than guess.

- [ ] **Step 5: Record the results.** Write `checks.md` with the numbers from Steps 3 and 4. Append a "Check results" section to the spec. It gives `CAMERAS_DIFFER` (true or false) and `SEASON_FLOOR`: `None` when every early week passes, else the Sunday of the first week that does. If a week fails, tell the user, and ask separately whether to reprocess the earlier weeks.

```bash
git add docs/superpowers/specs/2026-11-15-weekly-ice-report-design.md
git commit -m "docs: weekly ice report check results"
```

---

### Task 2: Port `iceRocks` to Python, with a parity test

**Files:**
- Create: `src/curling_score/service/ice_rows.py`
- Create: `tests/test_ice_rows.py`
- Create: `tests/fixtures/ice/<sid>.json.gz` (2–3 cut-down real timelines)

**Interfaces:**
- Produces:
  - `ICE_ROWS_VERSION: int = 1`
  - `rows_raw(doc: dict) -> list[dict]`: `{"end": int, "curl_m": float, "tail_m": float | None, "turns": float | None}` per counted rock, unrounded, in `iceRocks`' order over every game of `doc`.
  - `rows(doc: dict) -> dict`: columnar `{"end": [...], "curl_m": [...], "tail_m": [...], "turns": [...]}`. Lengths rounded to 0.001 m and turns to 0.01.
  - `summarize(doc: dict | None, run_id: str | None, play_start_s: float | None, run_source: str | None) -> dict`: `{"run_id", "play_start_s", "v": ICE_ROWS_VERSION, "version": <doc["processing_version"] before any "+", or None>, "input": "cameras" if run_source == "cameras" else "youtube", "rows": rows(doc) or all-empty lists when doc is None}`.
  - `current(src) -> dict | None`: `src.ice` when its `run_id == src.current_run_id`, its `play_start_s == src.play_start_s` and its `v == ICE_ROWS_VERSION`; else None.

**What to port** (from `frontend/core/ice.mjs`, `line.mjs`, `timeline.mjs`, `format.mjs`, `shots.mjs`). Keep JS names, in snake_case, as private functions:
- The `iceRocks` loop: skip rocks that are `missing` or have no `line`. Then `line_reason` must pass: `schema_version ≥ 6`; `shot_type != "not_thrown"`; not missing; a `target_broom`, or the format's name is `"doubles"` (by `formatOf`'s validity rule: `positions` and `throw_table` are lists and the table is non-empty integers, else fours); and a `line`.
- The curl must read `hit is False` with a number `m`. The rest must sit within `geometry.constants.IN_HOUSE_MAX_D_M`. The turn is `line["curl"]`, which must be `"left"` or `"right"`. The sign is +1 for right and −1 for left.
- Shot order per end comes from `timeline._reorder` on a shallow copy (no overrides). Then the `stones_before` chain, exactly as `buildGameView` does: the house starts as the end's `placement.house` and `placement.guard`, when present; after each shot that isn't missing and isn't `state_known: false`, it becomes that shot's `stones`, or `[]` when it has none.
- `restOf`, `lineX` (`HOG_Y = 34.747 - 6.401`, the broom line, or the tee line for a doubles rock with no broom), `struckStones`, `velocity`, `trackBreak` (its five `BREAK_*` constants), `curlEnd` (`CONTACT_M = 2 * STONE_RADIUS_M + 0.10` and `PATH_CONTACT_M = CONTACT_M + 0.10`), and `curlOf` (`linetime.CURL_MIN_M`).
- `lstsq` exactly as written, with the normal equations, Gauss–Jordan elimination with partial pivoting, and None below 1e-12. Not numpy: its numerics and failure cases differ. Also `tangentAt` (half = 2.0, ≥ 5 points, spanning ≥ 1.5 × half), `tailBend` (`TAIL_M = 10`), and `rpmOf` / `RPM_PER_TURN = 2.5`.
- JS `typeof v === "number"` means an int or a float that isn't a bool. `Number.isInteger(i)` means an int that isn't a bool.

- [ ] **Step 1: Write the failing tests.** `tests/test_ice_rows.py` imports `draw`, `doc` and `curved` from `tests.test_ice_js`.

```python
class TestWhichRocks:          # Python only, no node
    def test_an_untouched_house_draw_is_read(self):
        (r,) = ice_rows.rows_raw(doc([draw(rest=(0.4, 0.3), curl="right")]))
        assert r["end"] == 1 and r["curl_m"] > 0
    def test_a_left_curl_reads_positive_too(self): ...      # curl="left", sheet_x0 mirrored -> curl_m > 0
    def test_a_guard_a_rock_through_and_a_hit_are_not(self): ...   # rest (0, 4.0); rest (0, -2.5); house_delta removed at the path -> []
    def test_no_turn_and_missing_are_not(self): ...         # line.curl None; missing True -> []
    def test_a_chart_before_line_schema_is_not(self): ...   # schema_version 5 -> []
    def test_the_house_edge(self): ...                      # rest 1.970 m from the tee -> read; 1.972 m -> []
    def test_a_doubles_rock_with_no_broom_reads_from_the_tee_line(self): ...  # format doubles, target_broom None, line.at_tee set -> read
    def test_a_track_break_beside_a_stone_already_there_is_a_hit(self): ...
        # rock 1 leaves a stone at (0.3, 0.5); rock 2's house_delta moves a stone elsewhere, out of reach,
        # and its track slows by more than half beside (0.3, 0.5) -> rock 2 not read (the stones_before chain)
class TestTurnsAndTail:
    def test_turns_are_rpm_over_two_and_a_half_and_a_range_its_middle(self): ...  # {"rpm": 10} -> 4.0; {"rpm_range": [8, 12]} -> 4.0; None -> None
    def test_a_path_that_stops_short_has_no_tail(self): ...  # path only above y=14 -> tail_m None
class TestStored:
    def test_rows_are_columnar_and_rounded(self): ...       # rows() keys, equal lengths, 3 dp / 2 dp
    def test_summarize_names_its_input_and_version(self): ...  # run_source "cameras" -> "cameras", None -> "youtube"; "2026.11.10.1+abc" -> "2026.11.10.1"
    def test_current_goes_stale_on_run_start_or_version(self): ...
class TestParity:              # skipped without node
    def test_synthetic_rocks_match_ice_mjs(self): ...       # every doc built in TestWhichRocks/TestTurnsAndTail, through both
    def test_real_timelines_match_ice_mjs(self): ...        # each tests/fixtures/ice/*.json.gz
```

  For parity, Node runs `iceRocks(doc)` and maps rows to `{end, curl_m, tail_m, turns}`. Python runs `rows_raw(doc)`. Same length, same order, each value within 1e-6, None ↔ null. The assertion message says: "ice.mjs and ice_rows.py disagree: fix the port and bump ICE_ROWS_VERSION".

- [ ] **Step 2: Run them and see them fail.** Run `PYTHONPATH=src /home/tcuser/src/curling_score/.venv/bin/python -m pytest tests/test_ice_rows.py -q`. Expected: an ImportError for `ice_rows`.

- [ ] **Step 3: Implement `ice_rows.py`** to the interface and porting notes above. The module docstring says it is a port of `iceRocks`, kept in step by the parity test.

- [ ] **Step 4: Check the port over the whole kit, then pick fixtures.** In the kit, write `parity.py`. It runs `rows_raw` over every `tl/*.json` and compares the results with `rocks.jsonl`'s curl rows (rerun `extract.mjs` first if Task 1 changed it), matched by sid and order. Expected: 0 mismatches over about 280 games. Count which branches fire per game (track hit, `trackBreak` hit, `PATH_CONTACT_M` hit, broomless doubles rock, `before` move). Pick 2–3 games that cover all of them; if no kit timeline has a `before` move, add a synthetic parity doc with one. Cut them down with `slim.mjs`'s field cut, gzip them into `tests/fixtures/ice/`, and keep the total under 600 KB.

- [ ] **Step 5: Run the tests and see them pass.** Run the same command as Step 2. Expected: exit 0.

- [ ] **Step 6: Commit**

```bash
git add src/curling_score/service/ice_rows.py tests/test_ice_rows.py tests/fixtures/ice
git commit -m "ice rows: a Python port of iceRocks, held to the browser's by a parity test"
```

---

### Task 3: Store each game's ice rows and keep them current

**Files:**
- Modify: `src/curling_score/service/records.py` (Source, after `thinking`)
- Modify: `src/curling_score/service/api.py` (`refresh_thinking` ~681, `keep_thinking_current` ~710, their callers, `admin_backfill_thinking` ~1287, the retry route ~3842)
- Create: `tests/test_ice_rows_api.py`
- Modify: `tests/test_repo_contract.py` (`test_the_report_fields_round_trip`)

**Interfaces:**
- Consumes: `ice_rows.summarize`, `ice_rows.current` (Task 2).
- Produces: `Source.ice: dict | None = None`, kept current on run completion, play-start changes and stale reads. Also `POST /api/admin/backfill-ice?limit=` (default 25, 1–200), which returns `{"ok": True, "refreshed", "skipped", "remaining"}`.

- [ ] **Step 1: Write the failing tests.** Docs with an untouched house rock start from `sample_doc(1)`. Put one `tests.test_ice_js.draw()` rock in its first end and set `schema_version` to 9.

```python
def test_a_finished_game_gets_its_ice_rows(world): ...       # source.ice["rows"]["curl_m"] has 1 value; input "youtube"; v == ICE_ROWS_VERSION
def test_a_new_play_start_refreshes_them(world): ...         # admin play-start -> ice["play_start_s"] follows
def test_backfill_fills_stale_games_and_counts_down(world): ... # ice=None on the source; limit=1 -> refreshed 1, remaining 0; again -> refreshed 0
def test_backfill_is_for_admins(w): ...                      # SARAH -> 403
def test_a_retried_run_drops_them(world): ...                # retry -> ice None (and thinking None, as now)
def test_a_version_bump_makes_them_stale(world, monkeypatch): ...  # ICE_ROWS_VERSION + 1 -> ice_rows.current(src) is None
```

  In `test_the_report_fields_round_trip`, also store and read back `ice={"run_id": "r_1", "play_start_s": None, "v": 1, "version": "2026.11.10.1", "input": "cameras", "rows": {"end": [1, 2], "curl_m": [0.912, 1.1], "tail_m": [0.3, None], "turns": [4.2, None]}}`.

- [ ] **Step 2: Run them and see them fail.** Run `PYTHONPATH=src /home/tcuser/src/curling_score/.venv/bin/python -m pytest tests/test_ice_rows_api.py tests/test_repo_contract.py -q`. Expected: FAIL (no `ice` field).

- [ ] **Step 3: Implement.**
  - Add `ice: dict | None = None` to `Source`. Its comment says what it holds and why: no timeline per game for the weekly report.
  - Rename `refresh_thinking` to `refresh_summaries(src, run=None) -> Source`, updating every caller. It calls `game_doc(run, src.game_index, None, src.play_start_s)` once and computes both `thinking_report.summarize(game, ...)` and `ice_rows.summarize(doc, src.current_run_id, src.play_start_s, run.source if run else None)`. It writes whichever changed in one `repo.update_source`.
  - The rows come from the same `src=None` doc as thinking. Entered scores, short-handed credit, switched ends, team names and stream links don't move a rock's curl, so the rows equal what `/g/` serves.
  - Rename `keep_thinking_current` to `keep_summaries_current`. It refreshes when either `thinking_report.current(src)` or `ice_rows.current(src)` is None.
  - Add `admin_backfill_ice`, mirroring `admin_backfill_thinking` but selecting with `ice_rows.current(s) is None`. In the retry route, clear `ice` beside `thinking`.

- [ ] **Step 4: Run the tests and see them pass,** including the thinking suites that use the renamed functions. Run `PYTHONPATH=src /home/tcuser/src/curling_score/.venv/bin/python -m pytest tests/test_ice_rows_api.py tests/test_thinking_api.py tests/test_thinking_report.py tests/test_service_api.py -q`. Expected: exit 0.

- [ ] **Step 5: Run the Firestore half of the contract test** on the emulator (memory `firestore-emulator.md`: start it on port 8399 with Java 21, then run `FIRESTORE_EMULATOR_HOST=127.0.0.1:8399 PYTHONPATH=src /home/tcuser/src/curling_score/.venv/bin/python -m pytest tests/test_repo_contract.py -o addopts="" -q`). Stop the JVM by its own PID afterwards. Expected: exit 0, with the round trip passing on Firestore.

- [ ] **Step 6: Commit**

```bash
git add src/curling_score/service/records.py src/curling_score/service/api.py tests/test_ice_rows_api.py tests/test_repo_contract.py
git commit -m "ice rows: each game keeps its own, refreshed with its thinking time; backfill-ice"
```

---

### Task 4: The weekly endpoint

**Files:**
- Create: `src/curling_score/service/ice_weekly.py`
- Modify: `src/curling_score/service/api.py` (a route beside `api_ice_report` ~1276)
- Create: `tests/test_ice_weekly.py`

**Interfaces:**
- Consumes: `ice_rows.current` (Task 2), `ice_report.start_of`, `ice_report.DRAW_GAP`, `thinking_report.league_of`, and `SEASON_FLOOR` from Task 1.
- Produces:
  - `SEASON_FLOOR: date | None` (Task 1's value).
  - `week_of(at: datetime) -> date`: the Sunday on or before `at`'s Seattle date.
  - `season_start(today: date) -> date`: the Sunday of the week holding Sep 1 of `today`'s season, or of `SEASON_FLOOR` when that is later.
  - `build(sources, now: datetime) -> dict`: the payload below.
  - `GET /api/reports/ice/weekly`: `json_revalidated(request, ice_weekly.build(games_listed(repo.list_sources(limit=EVERY_SOURCE)), now()), "private")`, with the 401 from Global Constraints.

```
{"today_week": "2026-11-15", "season_start": "2026-08-30",
 "slots": [{"league": str, "format": str, "day": "Tue", "name": "Super 7:00 pm"}],
 "games": {"sid": [], "sheet": [int|null], "week": [], "slot": [int], "version": [str|null],
           "input": ["youtube"|"cameras"|null], "pending": [bool]},
 "rocks": {"game": [int], "curl_m": [], "tail_m": [float|null], "turns": [float|null]},
 "left_out": int}
```

  The spec's per-game `start` is left out, because nothing on the page reads it. Rocks index into `games`. A pending game (`ice_rows.current` is None) has no rocks, and null version and input. Slots are sorted by league, format, weekday (Sunday first) and index. `name` shortens the league the way `ana.py` does (drops " 2026-2027" and " League", adds " · doubles" for a non-fours format). The time is the draw's first start rounded to the half hour, with :45 and later going to the next hour. Games with no date, or before `season_start`, are left out.

- [ ] **Step 1: Write the failing tests.**

```python
class TestWeeks:
    def test_a_late_saturday_draw_stays_in_its_week(self): ...  # Sat 2026-11-07 21:00 PST (Sun 05:00 UTC) -> date(2026, 11, 1)
    def test_sunday_starts_a_week(self): ...                    # Sun 2026-11-08 00:00 PST -> date(2026, 11, 8)
    def test_the_daylight_saving_sunday_is_its_own_weeks_first_day(self): ...  # 2026-11-01 01:30 PDT and 01:30 PST -> date(2026, 11, 1)
    def test_the_season_starts_the_week_of_sep_1(self): ...     # today 2026-11-15 and 2027-03-01 -> 2026-08-30; 2027-09-05 -> 2027-08-29
    def test_a_later_floor_moves_it(self, monkeypatch): ...     # SEASON_FLOOR 2026-10-18 -> 2026-10-18
class TestSlots:
    def test_an_evenings_two_draws_are_two_slots(self): ...     # 7:00 and 9:05 pm -> indices 0, 1; names "... 7:00 pm", "... 9:00 pm"
    def test_a_game_a_few_minutes_late_is_in_its_draw(self): ...
    def test_doubles_and_another_weekday_are_their_own_slots(self): ...
    def test_a_slot_seen_in_one_week_is_left_out_and_counted(self): ...  # games absent; left_out == 2
class TestPayload:
    def test_rows_come_from_the_stored_ice_columnar(self): ...  # rocks arrays equal length; rocks.game points at the right sid
    def test_a_missing_or_stale_ice_is_pending(self): ...       # ice None, and run_id moved -> pending True, no rocks
    def test_a_game_with_no_sheet_is_listed_with_none(self): ...  # Review Focus 4
    def test_games_before_the_season_or_undated_are_left_out(self): ...
class TestRoute:
    def test_signed_out_is_told_to_sign_in(self, w): ...        # 401
    def test_anyone_signed_in_sees_it(self, w): ...             # SARAH -> 200, keys as above
```

  Build `Source` objects directly with `ice` set from `ice_rows.summarize`-shaped dicts. No timelines are needed.

- [ ] **Step 2: Run them and see them fail.** Run `PYTHONPATH=src /home/tcuser/src/curling_score/.venv/bin/python -m pytest tests/test_ice_weekly.py -q`. Expected: an ImportError.

- [ ] **Step 3: Implement `ice_weekly.py` and the route.** Group a league's games per local day for slots, as `ana.py` does. Whether this shares a helper with `ice_report.draws` is the implementer's call.

- [ ] **Step 4: Run the tests and see them pass.** Run the Step 2 command, plus `tests/test_ice_report.py`. Expected: exit 0.

- [ ] **Step 5: Commit**

```bash
git add src/curling_score/service/ice_weekly.py src/curling_score/service/api.py tests/test_ice_weekly.py
git commit -m "ice weekly: every game of the season and its rocks, by Sunday week and draw"
```

---

### Task 5: The weekly arithmetic in the browser

**Files:**
- Create: `frontend/core/iceweekly.mjs`
- Modify: `frontend/core/ice.mjs` (export `rng` and `quantile`; no behaviour change)
- Create: `tests/test_ice_weekly_js.py`
- Create: `~/curling-work/ice-weekly/topayload.py`, `~/curling-work/ice-weekly/checkweekly.mjs` (build checks, not committed)

**Interfaces:**
- Consumes: the Task 4 payload; `rng`, `quantile`, `MIN_GAMES` and `MIN_ROCKS` from `ice.mjs`.
- Produces:
  - `polish(y, cell, slot, ncell, nslot, iters = 6) -> { level, slotEffect, offset }`.
  - `weekly(payload, key /* "curl_m" | "tail_m" */, { reps = 1000, seed = 7 } = {})` returns:

```
{ weeks: [{week, soFar, pending, games, versions: {v: n}, inputs: {youtube: n, cameras: n}, input}],
  panels: [{sheet: null | 1..5,                       // [0] = all sheets, then 1..5
            cells: [{week, level, lo, hi, median, rocks, games, turns, soFar}],  // one per weeks[]; level/lo/hi null below minimums
            changes: [{from, to, diff, lo, hi, clear, lower, higher, of, soFar}]}],  // one per adjacent weeks[] pair; diff null if either cell is short
  summary: {from, to, diff, lo, hi, clear, lower, of} | null,  // newest week that isn't so far, against the week before it, all sheets
  nights: [{day, changes: [{from, to, median, lower, of}]}],   // the newest three pairs; days Sun..Sat that have slots
  leftOut: n }
```

  - Values are inches. `weeks` holds only weeks with at least one game, in date order.
  - A week is `soFar` when it is `today_week` or has a pending game.
  - `turns` is the cell's mean of non-null turns.
  - A week's `input` is `"cameras"` when every non-pending game with a known input was read from the cameras, `"mixed"` when some were, and `"youtube"` otherwise. Ruling, 11/21 (spec "Check results"): the input went YouTube → cameras (part of the week of Nov 8) → YouTube while the Ryzen is offline, so there's no single switch.
  - A change's `clear` means its range excludes zero. `lower` / `higher` / `of` count the slots with ≥ 3 rocks in both cells, by whether their median went down or up.
  - The bootstrap: the full fit gives slot effects and an offset; each resample of a cell's games gives level = median(y − slotEffect) + offset. A change is the difference of the two cells' resamples, matched by rep.

- [ ] **Step 1: Write the failing tests.** These are made-up payloads, built in Python, using `test_ice_js.py`'s `run_js` pattern.

```python
def test_the_polish_recovers_built_in_week_effects(): ...   # slots +0/+5/-5 in; weeks 60, 55, 57 in -> levels within 0.5
def test_a_change_in_slot_mix_does_not_move_a_week(): ...   # week 2 only the +5 slot -> level still ~55
def test_a_clear_drop_has_a_range_below_zero_and_repeats(): ...  # same seed -> identical numbers
def test_a_thin_cell_has_no_figure_and_no_change(): ...     # Review Focus 3: 2 games on sheet 1 -> level null, both changes diff null
def test_the_same_draw_count_needs_three_rocks_each(): ...
def test_the_current_week_is_so_far(): ...
def test_a_past_week_still_processing_is_so_far_and_skipped_by_the_summary(): ...  # Review Focus 1
def test_a_week_with_no_games_is_spanned(): ...             # Review Focus 2: weeks [11-01, 11-15]; change from 11-01 to 11-15
def test_a_game_with_no_sheet_counts_only_for_all_sheets(): ...  # Review Focus 4
def test_one_week_has_no_change_and_no_summary(): ...       # Review Focus 5
def test_nights_are_the_newest_three_pairs_with_eight_rocks_a_slot(): ...
def test_each_week_says_its_input(): ...                    # all youtube / some cameras -> "mixed" / all cameras; pending games ignored
def test_the_tail_reading_leaves_out_rocks_without_one(): ...
```

- [ ] **Step 2: Run them and see them fail.** Run `PYTHONPATH=src /home/tcuser/src/curling_score/.venv/bin/python -m pytest tests/test_ice_weekly_js.py -q`. Expected: FAIL (module not found).

- [ ] **Step 3: Implement `iceweekly.mjs`** to the interface. Use typed arrays and a selection-based median, because a full season is about 45,000 rocks × 2 panels × 1000 reps.

- [ ] **Step 4: Run the tests and see them pass.** Run the Step 2 command, plus `tests/test_ice_js.py`. Expected: exit 0.

- [ ] **Step 5: Check against the spike.**
  - `topayload.py` turns the kit's `rocks.jsonl` into a Task 4 payload: Sunday weeks, `ana.py`'s slots, and every slot kept, as `ana.py` keeps them.
  - `checkweekly.mjs` runs `weekly()` on it and compares with Task 1's Sunday `weekly.json`. Expected: every level within 0.05 in of `adj`, every range end within 0.3 in of the spike's refit range, and the same `lower`/`of` counts. If the ranges miss, report it and stop: the fixed-slot shortcut is the spec's assumption.
  - Also time `weekly()` on a made-up 26-week season of 45,000 rocks. Expected: under 2 s for one reading on this box. If it's slower, speed up the median before going on.

- [ ] **Step 6: Commit**

```bash
git add frontend/core/iceweekly.mjs frontend/core/ice.mjs tests/test_ice_weekly_js.py
git commit -m "ice weekly: the season's polish, ranges and changes, in the browser"
```

---

### Task 6: The page

Load the `dataviz` skill before writing the chart. The spike page `~/curling-work/ice-weekly/weekly-ice.src.html` is the reference for layout, chart drawing and copy.

**Files:**
- Create: `src/curling_score/service/static/iceweekly.html` (a copy of `ice.html` with `data-page="iceweekly"` and the title "Ice week by week · curling.dimmit.net")
- Modify: `src/curling_score/service/api.py` (`@app.get("/ice/weekly")` beside `ice_page` ~1016)
- Create: `frontend/site/IceWeekly.jsx`, `frontend/site/IceWeekChart.jsx`
- Modify: `frontend/site/main.jsx` (`iceweekly: IceWeekly`), `frontend/site/Ice.jsx` (the switch, and export `READINGS`)
- Regenerate: `src/curling_score/service/static/site.js`, `frontend/.buildstamp.json`
- Modify: `tests/test_ice_weekly.py` (the page route)

**Interfaces:**
- Consumes: `GET /api/reports/ice/weekly` (Task 4), `weekly()` (Task 5), `Card` and `Header` from `ui.jsx`, `useAuthUser` and `useResource` from `useAuth.js`.
- Produces: `IceSwitch({ on: "weekly" | "draws" })`, exported from `IceWeekly.jsx` and used by both pages. Its labels are "Week by week" (`/ice/weekly`) and "Draw against draw" (`/ice`).

- [ ] **Step 1: Write the failing test.** `test_the_page_is_served(world)`: `GET /ice/weekly` returns 200 and contains `data-page="iceweekly"`.

- [ ] **Step 2: Run it and see it fail.** Run `PYTHONPATH=src /home/tcuser/src/curling_score/.venv/bin/python -m pytest tests/test_ice_weekly.py -q -k page`. Expected: 404.

- [ ] **Step 3: Build the page.**
  - **Header and switch.** The header is `["/", "All games"], ["/thinking", "Thinking time"], ["/ice", "Ice report", true]`, with `IceSwitch` under it. Signed out gets the `/ice` sign-in card, worded for this page.
  - **Reading.** The tabs come from `READINGS`. Compute `weekly(payload, reading.field)` only for the reading shown, memoised per reading. Show "Working out the ranges…" until it is ready.
  - **Summary line**, from `summary`: "Week of Nov 8 against the week before, all sheets: −1.2 in (likely −2.9 to +0.5), lower in 7 of 15 draws. No clear difference." With no summary: "There's no complete week before this one to compare with yet."
  - **Six panels** (`IceWeekChart`): all sheets, then sheets 1–5, sharing one y axis.
    - x is placed by week date, so a missing week leaves a gap.
    - Each sheet panel has a blue line with range whiskers and a grey all-sheets line. The line breaks at a null cell.
    - A `soFar` point is hollow and labelled "so far". The newest point carries its value.
    - A week whose `input` is `"cameras"` or `"mixed"` gets a light band behind it, labelled "cameras" or "part cameras" on the x axis. A note under the panels says why: the club's cameras and YouTube may read curl differently, and that's still being checked.
    - Below each panel, its last four changes, newest first. A change marked `soFar` says so.
    - Under the panels: how many games are still processing, and `leftOut` ("12 games from one-off events aren't counted").
  - **Tooltips.** Hover and keyboard focus show a tooltip per week.
  - **Tables.**
    - "When did it change?" is `nights` as a table.
    - "Every number" has a row per panel and week: figure, likely range, median rock, rocks, games, mean turns, versions, and the input mix.
    - "How it's worked out" uses the spike's words, saying Sunday to Saturday.
  - **Phone width.** At 390 px the panels stack in one column, and the wide tables scroll inside their own box.
  - **Build.** In `frontend/`, link `node_modules` from the main checkout (`ln -s /home/tcuser/src/curling_score/frontend/node_modules frontend/node_modules`; it is gitignored) and run `npm run build`.

- [ ] **Step 4: Run the tests and see them pass.** Run `PYTHONPATH=src /home/tcuser/src/curling_score/.venv/bin/python -m pytest tests/test_ice_weekly.py tests/test_ice_report.py tests/test_frontend_build.py -q`. Expected: exit 0.

- [ ] **Step 5: The phone check.**
  - Serve with `scripts/devserve.py` (memory `headless-phone-check.md`). Drive headless Chrome with `scripts/cdp.mjs` at 390×844 with touch.
  - Answer `/api/reports/ice/weekly` through CDP `Fetch.requestPaused` with Task 5's `topayload.py` output, set to the server's shape with `today_week` = `"2026-11-15"`.
  - Screenshot `/ice/weekly` in light and dark mode, at 390 px and at 1280 px.
  - Look for label collisions, overflow and horizontal page scroll; there must be none. Fix any and rebuild.
  - Open `/ice` too and check its switch.
  - Expected: no horizontal scroll at 390 px; six panels; "so far" on the week of Nov 15 if it has games; the switch works both ways.

- [ ] **Step 6: Commit**

```bash
git add src/curling_score/service/static/iceweekly.html src/curling_score/service/api.py frontend/site/IceWeekly.jsx frontend/site/IceWeekChart.jsx frontend/site/main.jsx frontend/site/Ice.jsx src/curling_score/service/static/site.js frontend/.buildstamp.json tests/test_ice_weekly.py
git commit -m "ice weekly: the page, week by week on every sheet"
```

---

### Task 7: Break the lines at the cameras (only if Task 1 found `CAMERAS_DIFFER`)

Skip this task when Task 1 recorded `CAMERAS_DIFFER = false`: the marker from Task 6 is all the spec asks for.

**Files:** Modify `frontend/core/iceweekly.mjs`, `frontend/site/IceWeekChart.jsx`, `tests/test_ice_weekly_js.py`; rebuild the bundle.

- [ ] **Step 1: Write the failing test.** In `test_a_change_across_an_input_change_is_not_called(...)`, a change between two weeks whose `input` differs has `diff: null` and `inputChanged: true` when `weekly(..., { breakAtInput: true })`. The user decides first how cameras are handled (spec "Check results"); this task follows their answer.
- [ ] **Step 2: Run it and see it fail.** Run the Task 5 command. Expected: FAIL.
- [ ] **Step 3: Implement.** Add the `breakAtInput` option, and a constant `BREAK_AT_INPUT = true` that the page passes. The chart breaks every line where the input changes. The change list reads "Input changed: not compared".
- [ ] **Step 4: Run the tests and see them pass, then rebuild.** Run the Task 5 and Task 6 test commands, then `npm run build`. Expected: exit 0.
- [ ] **Step 5: Commit.** `git commit -m "ice weekly: lines break where the cameras took over"`

---

### Task 8: Review, deploy and backfill

- [ ] **Step 1: Review the whole branch** with a fresh reviewer against the spec and this plan's Review Focus. Fix what it confirms.
- [ ] **Step 2: Merge to main** (`superpowers:finishing-a-development-branch`). Rebuild the bundle on main if main's `frontend/` moved since Task 6, and commit only this work's hunks (memory `concurrent-session-commits.md`).
- [ ] **Step 3: Ask the user to deploy the API.** Only the API changes: run completion and the page are both in it. With their explicit "deploy", run `deploy/deploy-api.sh` from a clean checkout (memory `deploying-curling-chart.md`). Expected: a new revision serving `/ice/weekly`.
- [ ] **Step 4: Backfill.** Call `POST /api/admin/backfill-ice?limit=25` as admin until `remaining` is 0 (about 650 games, so about 26 calls). Expected: `remaining` 0 and `skipped` only for runs that are processing.
- [ ] **Step 5: Check it live.** Open `/ice/weekly` signed in (memory `signed-in-browser-check.md`) at 390 px and 1280 px. Expected: every week of the season is drawn, Task 1's numbers are in the same ballpark, and nothing is pending except games still processing.
- [ ] **Step 6: Update memory** `weekly-ice-report.md`: what shipped, the revision, the backfill, and `CAMERAS_DIFFER` / `SEASON_FLOOR`.
