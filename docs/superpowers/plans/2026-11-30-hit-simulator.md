# Hit Simulator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A page where a player sets up stones, picks a target, an impact point, a weight and a turn, and watches every stone the hit moves slow and curl to rest on our ice, with the ice and the contact tuned on our own tracked rocks.

**Architecture:** One pure-JS physics engine (`frontend/core/hitsim*.mjs`) serves both the page and the offline fitters (Node scripts in `scripts/hitsim/`). The fitters read hosted timelines pulled to `~/curling-work/hitsim` and write the parameter module the engine imports. A held-out check and a direct check on cached detections report how well it does before players see it.

**Tech Stack:** Plain ES modules (no DOM) under Node 22 for the engine and fitters; React 19 site bundle via `npm run build` (esbuild); Python 3 (`.venv`) for the pull script, the direct check and pytest wrappers around Node.

**Spec:** `docs/superpowers/specs/2026-11-30-hit-simulator-design.md`

## Global Constraints

- Work in worktree `.claude/worktrees/hit-sim` on branch `hit-sim` off `main`. Other sessions commit in the shared checkout: stage only this plan's files. Do not push, merge or deploy; that waits for the user.
- Stone radius `0.142` m (`STONE_RADIUS_M`; `R.stone` in `frontend/core/constants.mjs`). Never Broomstones' 0.1455.
- Out of play: a stone is removed the moment `|x| > 2.233` (`SIDELINE_ABS_X_M`) or `y < -1.971` (`THROUGH_BACK_Y_M`).
- Sheet frame: metres, origin at the playing house's tee, `+y` up-sheet toward the thrower, `+x` the thrower's right facing down-sheet.
- **Spin sign:** `w` is rad/s about the sheet frame's z axis (`x·vy − y·vx` sense). `w > 0` is clockwise seen from above, an in-turn for a right-hander, and curls toward `+x`.
- Trusted zone: track points and stone positions with apparent `y ≤ 3.0` m (`TRUSTED_Y`). Hits with a contact or struck stone beyond it are excluded from fitting and checking.
- Data: leagues whose name ends in `2026-2027`, format `fours` or `doubles`, status `ready`, `schema_version ≥ 9`.
- Fit window: games played 2026-10-24 to 2026-11-20 (dates in America/Los_Angeles). Hold-out: every game from 2026-11-21 on, never used in any fit.
- Seed contact values (the Hit Lab's): `eFull 0.90`, `eThin 0.78`, `kappa 0.5`, `mu 0.3`.
- Pulled data and reports go in `~/curling-work/hitsim/`, never `/tmp` or a scratchpad. Scripts go in `scripts/hitsim/`.
- The spec names `frontend/core/hitsim-params.json`. This plan makes it `frontend/core/hitsim-params.mjs` (`export const PARAMS`), so bare Node and esbuild import it the same way, with no JSON import attributes. The fitters write it; nobody hand-edits it.
- **Tests: never run the suite on this box** (it OOMs). `tests/test_hitsim_js.py` and `tests/test_hitsim_scripts.py` only start Node on pure modules. Run each one alone locally with `.venv/bin/python -m pytest -p no:cacheprovider <file>`, never batched with other files. Anything touching `src/curling_score/service/` runs on the laptop: rsync `src tests pyproject.toml` to `/tmp/mrg/wt` on `administrator@100.80.66.81`, then `docker run --rm --memory 12g --memory-swap 12g --cpus 8 -v /tmp/mrg/wt:/wt -w /wt -e PYTHONPATH=/wt/src --entrypoint python curling-test:mrg -m pytest -p no:cacheprovider tests/<file>.py`, one file per process and not during a live league. That image has no Node, so JS test files skip there.
- **Stand-in laptop:** it is the live worker. Never run the detector there. Run work outside league hours, at low priority, in a container with a memory cap, with the caches mounted read-only. Never evict anything.
- Quote times to the user in Seattle time.

## Review Focus

1. **A stone dropped overlapping another in the set-up.** It should be nudged apart, not explode at the throw. Tests: Task 3 `test_overlapping_start_is_separated_without_motion`, Task 9 `test_edit_house_refuses_overlap`.
2. **An impact point on the far side of the target**, where the shooter would come from behind. The page should refuse it, not throw backwards. Test: Task 4 `test_impact_behind_target_is_invalid`.
3. **A weight too light to reach the impact point.** It should say so, not produce a zero-speed "hit". Test: Task 4 `test_too_light_is_invalid`.
4. **A throw with no spin (rpm 0).** It should travel and hit straight, with no NaN from a zero spin. Test: Task 4 `test_no_spin_goes_straight`.
5. **A real hit whose track ends right at contact** (10% of hits have under 0.1 s of track after it). The reduction must still produce a row from the samples before contact. Test: Task 5 `test_track_ending_at_contact_still_reduces`.

---

### Task 1: Parameters and the contact model

**Files:**
- Create: `frontend/core/hitsim-params.mjs`, `frontend/core/hitsim-contact.mjs`
- Test: `tests/test_hitsim_js.py`

**Interfaces:**
- Produces: `PARAMS`, shaped exactly as below; every later task reads these names.

```js
export const PARAMS = {
  version: "seed", fitted: false, data: null,   // data: {from, to, games, hits, rocks} once fitted
  stone: { R: 0.142 },
  ice: { c0: 0.075, c1: 0.012, v1: 0.05, k1: 0.004, v2: 0.15, wSat: 0.5, spinDecay: 0 },
  contact: { eFull: 0.90, eThin: 0.78, kappa: 0.5, mu: 0.3 },
  throw: { spinFactor: 1.0, weight: { c0: -0.45, c1: 1.0, c2: 0.04 }, heading: { h0: 1.5, h1: 0 } },
  check: null,                                  // {median_m, p90_m, n, date, beatsBaselines}
};
```

- Produces: `eFor(cutRad, contact) -> number`, which is `eFull + (eThin − eFull)·|sin cut|`.
- Produces: `collide(a, b, P) -> {Jn, Jt, slipped}`. It mutates `a` and `b` (`{x, y, vx, vy, w}`), equal masses, and implements the spec's Hit Lab equations:
  - `n` points from `a` to `b`
  - `k = 2(1 + 1/κ)`
  - the slide at contact is computed from the tangential relative velocity of the two contact points, spin included, so the signs follow the frame
  - `Jt` is capped at `μ·Jn`
  - both stones' `w` change by the same `Jt/(κR)` in the same sense
  - it is a no-op returning `null` when the stones are not approaching.

- [ ] **Step 1: Write the failing tests.** `tests/test_hitsim_js.py` gets a `run_js(modules, body)` helper modelled on `tests/test_ice_weekly_js.py`'s. It imports each named `frontend/core` module onto `globalThis`.

```python
def test_e_for_cut():
    out = run_js(["hitsim-params.mjs", "hitsim-contact.mjs"],
                 "out([0, Math.PI/6, Math.PI/2].map(c => eFor(c, PARAMS.contact)))")
    assert out == pytest.approx([0.90, 0.84, 0.78])

def test_head_on_shooter_keeps_one_minus_e_over_two():
    out = run_js(..., """const a={x:0,y:0.284,vx:0,vy:-2,w:0}, b={x:0,y:0,vx:0,vy:0,w:0};
                         collide(a,b,PARAMS); out({a,b});""")
    assert out["a"]["vy"] == pytest.approx(-0.1)      # -2·(1−0.9)/2
    assert out["b"]["vy"] == pytest.approx(-1.9)

def test_momentum_and_angular_momentum_conserved():
    # 20 seeded oblique hits with spin on both: Σv and Σ(x·vy − y·vx) + κR²Σw unchanged to 1e-9

def test_gear_effect_full_hit_in_turn():
    # shooter w=+1.0 straight onto b at full: b.vx > 0, Δw_a == Δw_b < 0, |Δw| == Jt/(κR)

def test_slip_caps_at_mu_jn():
    # shooter w=+50: result.slipped is true and |Jt| == pytest.approx(0.3*Jn)

def test_separating_stones_do_not_collide():
    # b moving away faster than a: collide returns null and nothing changes
```

- [ ] **Step 2:** Run `.venv/bin/python -m pytest -p no:cacheprovider tests/test_hitsim_js.py`. Expected: FAIL, because the modules don't exist yet.
- [ ] **Step 3:** Implement `frontend/core/hitsim-params.mjs` (above, with a header comment saying it's written by `scripts/hitsim/write_params.mjs`) and `frontend/core/hitsim-contact.mjs`.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit: `git add frontend/core/hitsim-params.mjs frontend/core/hitsim-contact.mjs tests/test_hitsim_js.py && git commit -m "hitsim: the contact model and seed parameters"`

### Task 2: The ice

**Files:**
- Create: `frontend/core/hitsim-ice.mjs`
- Test: `tests/test_hitsim_js.py`

**Interfaces:**
- Produces: `iceStep(s, dt, ice) -> void`. It mutates a moving stone `{x, y, vx, vy, w}`. Writing `v` for the speed and `u` for the unit velocity:
  - **Along:** `dv/dt = −(c0 + c1/(v + v1))`.
  - **Sideways:** `a_lat = sign(w)·min(1, |w|/wSat)·k1/(v + v2)`, applied along `u` rotated a quarter turn toward the curl. With `w > 0`, a stone travelling `−y` gains `+x`.
  - **Spin:** `w *= exp(−spinDecay·dt)`.
  - **Stop:** when `v < V_STOP`, set `vx = vy = w = 0`.
- Produces: `V_STOP = 0.005` (m/s).

- [ ] **Step 1: Write the failing tests** (integrate with `iceStep` at `dt = 0.002` in a loop inside `run_js`):

```python
def test_no_spin_runs_straight_and_stops_where_the_law_says():
    # from (0,0) at vy=-2, w=0: |x| < 1e-9, and the stopping distance is within 0.01 m of
    # ∫ v/(c0 + c1/(v+v1)) dv from 0 to 2, computed in Python with numpy.trapz on 20001 points

def test_curls_toward_its_spin_and_mirrors():
    # w=+1 ends with x > 0.05; w=-1 ends at exactly minus that x (to 1e-9)

def test_low_spin_curls_in_proportion():
    # w=0.05 curls 0.1 ± 0.02 of w=1.0's lateral distance (wSat 0.5)

def test_stopped_stone_has_no_spin():
    # once v < V_STOP: vx == vy == w == 0
```

- [ ] **Step 2:** Run `tests/test_hitsim_js.py`. Expected: the four new tests FAIL.
- [ ] **Step 3:** Implement `frontend/core/hitsim-ice.mjs`.
- [ ] **Step 4:** Run `tests/test_hitsim_js.py`. Expected: PASS.
- [ ] **Step 5:** Commit: `git commit -m "hitsim: the ice's slowing, curl and spin"` (stage only the two files).

### Task 3: The engine

**Files:**
- Create: `frontend/core/hitsim.mjs` (it also re-exports `hitsim-contact.mjs`, `hitsim-ice.mjs` and `hitsim-params.mjs`)
- Test: `tests/test_hitsim_js.py`

**Interfaces:**
- Consumes: `collide`, `iceStep`, `V_STOP`, `PARAMS`.
- Produces: `simulate(stones, P, opts = {}) -> {frames, final, removed, contacts, t}`.
  - `stones`: `[{id, color, x, y, vx = 0, vy = 0, w = 0}]`. Inputs are never mutated.
  - `opts`: `{dt = 0.002, frameEvery = 1/30, tMax = 40}`.
  - `frames`: `[{t, stones: [{id, x, y}]}]`.
  - `final`: the in-play stones at rest, `{id, color, x, y}`.
  - `removed`: `[{id, color, x, y, t}]`.
  - `contacts`: `[{t, a, b, Jn, Jt}]` in time order.
- Produces: `outOfPlay({x, y}) -> boolean`, using the Global Constraints numbers.
- Produces: `distToOut({x, y}) -> number`, which is `max(0, min(2.233 − |x|, y + 1.971))`.

Each step does this, in order:
1. `iceStep` every moving stone.
2. Remove out-of-play stones.
3. Resolve contacts by repeated pairwise passes, at most 20, `collide`-ing every overlapping (`d < 2R`) approaching pair until none is approaching.
4. Push any still-overlapping pair apart equally along their normal, without touching their velocities.

The run ends when no stone is moving or at `tMax`. The step is deterministic, so identical inputs give identical outputs.

- [ ] **Step 1: Write the failing tests:**

```python
def test_three_stone_chain():
    # A (0,1.0) vy=-2 onto B (0,0) onto C (0,-0.5): contacts in the order A-B then B-C,
    # and C.y < -0.8 at rest

def test_frozen_pair_hit_together_gains_no_energy():
    # B (0,0), C (0,-0.284) touching, A at vy=-2: kinetic energy one frame after
    # contact ≤ before, and no pair overlaps by more than 0.001 in any frame

def test_leaving_play():
    # (2.0,0) at vx=+1 → removed; (0,-1.5) at vy=-1 → removed through the back;
    # a stone stopping with centre at y=-1.95 stays in final

def test_halving_the_step_changes_little():
    # an oblique hit with spin: final positions at dt=0.002 vs 0.001 within 0.01 m

def test_overlapping_start_is_separated_without_motion():   # Review Focus 1
    # two stones at rest 0.20 m apart: final distance ≥ 0.284, both speeds 0, no contacts

def test_inputs_not_mutated_and_deterministic():
    # simulate twice on the same input: identical JSON results, input unchanged
```

- [ ] **Step 2:** Run `tests/test_hitsim_js.py`. Expected: the six new tests FAIL.
- [ ] **Step 3:** Implement `frontend/core/hitsim.mjs`.
- [ ] **Step 4:** Run `tests/test_hitsim_js.py`. Expected: PASS.
- [ ] **Step 5:** Commit: `git commit -m "hitsim: the engine, chains and stones leaving play"`

### Task 4: From the player's inputs to a throw

**Files:**
- Create: `frontend/core/hitsim-throw.mjs`
- Test: `tests/test_hitsim_js.py`

**Interfaces:**
- Consumes: `simulate`, `iceStep`, `PARAMS`.
- Produces:
  - `rockCovered(cutRad) -> number`: `1 − |sin cut|`.
  - `speedAt(split, y, P) -> number`: the speed at sheet `y` for a hog-to-hog `split`.
    - Within the trusted zone (`y ≤ 3.0`): `c0 + c1·(21.945/split) + c2·y`, using `P.throw.weight`.
    - Above it: start from the speed at `y = 3.0` and run the ice's along-law backwards up the extra distance.
  - `spinAt(turn, rpm, P) -> rad/s`: `(turn === "in" ? 1 : −1)·rpm·2π/60·spinFactor`.
  - `headingAt(split, w, P) -> radians`: the angle off straight down-sheet toward the curl side, `(h0 + h1·split)` in degrees converted, times `sign(w)·min(1, |w|/wSat)`.
  - `planThrow(input, stones, P)`. `input` is `{color, targetId, impactAngle, split, turn, rpm}`, where `impactAngle` is `atan2` from the target's centre to the contact point. It returns one of:
    - `{invalid: "behind" | "too-light"}`
    - `{shooter, cut, rockCovered, approach, start, blockedBy}`. Here `shooter` is the stone touching the target at contact, with velocity and `w`; `approach` is `[[x, y], ...]` from the hog line (`y = 6.401`) to contact, every 0.1 m, got by running the ice backwards from contact; `start` is the shooter state at the approach's first point; `blockedBy` is the id of the first stone the approach comes within `2R` of, or `null`.
    - It is "behind" when the contact normal faces away from the incoming velocity by less than `cos > 0.05`. It is "too-light" when `speedAt ≤ 0.05`.
  - `throwAndRun(input, stones, P, {anyway = false} = {}) -> {plan, result}`. It runs `simulate` with the shooter added at contact, or at `start` when `anyway` and blocked. The shooter's id is `"shooter"`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_rock_covered(): # [0, π/6, π/2] → [1, 0.5, 0]

def test_full_hit_geometry():
    # heading forced to 0 (params copy with h0=h1=0), target (0,0), impactAngle π/2:
    # shooter at (0, 0.284), cut ≈ 0, rockCovered ≈ 1, vx ≈ 0, vy == -speedAt(10, 0.284)

def test_faster_for_shorter_split_and_higher_up():
    # speedAt(9,0) > speedAt(11,0); speedAt(10, 4.0) > speedAt(10, 3.0)

def test_guard_blocks_the_approach():
    # target (0,0) full; guard id "g" at (0,2.5) → blockedBy "g";
    # move the target to (1.0,0) → blockedBy null

def test_impact_behind_target_is_invalid():   # Review Focus 2
    # impactAngle -π/2 on a target at (0,0) → {invalid: "behind"}

def test_too_light_is_invalid():              # Review Focus 3
    # split 30 → {invalid: "too-light"}

def test_no_spin_goes_straight():             # Review Focus 4
    # rpm 0: shooter.w == 0, headingAt == 0, every approach point has the contact's x, no NaN

def test_full_hit_runs_the_target_out():
    # throwAndRun at split 10 full on (0,0): the target ends > 1 m below (or removed),
    # and the shooter ends within 0.15 m of its contact point
```

- [ ] **Step 2:** Run `tests/test_hitsim_js.py`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement `frontend/core/hitsim-throw.mjs`.
- [ ] **Step 4:** Run `tests/test_hitsim_js.py`. Expected: PASS.
- [ ] **Step 5:** Commit: `git commit -m "hitsim: impact point, weight and turn to a throw"`

### Task 5: Pull and reduce the season's rocks

**Files:**
- Create: `scripts/hitsim/pull.py`, `scripts/hitsim/reduce.mjs`
- Test: `tests/test_hitsim_scripts.py`, using the fixture `tests/fixtures/ice/s_0lzbHbmROmb4mCZBQ.json.gz` (a real schema-10 game)

**Interfaces:**
- **`pull.py`**
  - Usage: `python scripts/hitsim/pull.py --out ~/curling-work/hitsim [--exclude ids.txt]`.
  - Paging: it pages `GET https://curling.dimmit.net/api/games?before=<older>` until `played_at` is before 2026-08-01, and writes `catalogue.json`.
  - Fetching: it fetches each wanted game's `/g/{sid}/timeline.json` to `tl/{sid}.json`, one at a time, 1 s apart, retrying a 503 three times with 5 s waits. Games already on disk are skipped.
  - `wanted(row) -> bool` is a pure function implementing the Data line of the Global Constraints, minus the schema test. The schema test is applied when reducing.
  - `--exclude` takes source ids, one per line, built by the operator from `ADMIN_TOKEN=… python scripts/flags.py list --status open --json`.
- **`reduce.mjs`**
  - Usage: `node scripts/hitsim/reduce.mjs <catalogue.json> <tl dir> <out dir>`. It writes `ice.jsonl`, `hits.jsonl` and `excluded.json` (counts by reason).
  - It exports `reduceGame(doc, row) -> {ice: [...], hits: [...], skips: {reason: n}}` for tests.
  - Each rock is read from `core.buildGameView(doc, gi, {})`, which gives `stones_before`, together with `curlEnd`, `struckStones` and `turnOf` from `frontend/core/line.mjs`.
- **Ice row:** `{sid, date, sheet, track, rest, split, rpm, curl}`, where `track` is only the trusted-zone samples. A rock qualifies when it struck nothing, `house_delta.added` is only itself, and it has at least 10 trusted samples.
- **Hit row:** `{sid, date, sheet, end, rock, color, before, start, split, rpm, curl, finish, still}`.
  - `before`: `[{id, color, x, y}]`.
  - `start`: `{x, y, vx, vy, t}`, the last track sample before contact, with velocity by least squares over the samples within 0.5 s before it (at least 3 samples, all with `y ≤ 3.0`).
  - `finish`: `{shooter: {x, y} | null, struck: [{id, to: {x, y} | null}]}`.
  - `still`: the ids of the stones that didn't move.
  - Contact comes from `curlEnd(shot)` returning `hit` with an `x`.
  - `date` is the America/Los_Angeles date of `played_at`.
- **Skip reasons**, exactly these strings: `old-schema`, `no-contact`, `beyond-trusted`, `no-velocity`, `arrivals`, `no-spin`, `no-before`, `missing`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_wanted_rows():
    # ("Tuesday Super League 2026-2027","fours","ready") yes; a 2025-2026 league no;
    # "Knock the Dust Off Spiel 2026" no; format "practice" no; status "running" no

def test_reduce_fixture_accounts_for_every_rock():
    # len(ice) + len(hits) + Σ skips == the fixture's non-missing rocks; the per-reason counts
    # are pinned to the values the first correct run prints (record them in the test)

def test_hit_rows_are_inside_the_trusted_zone_and_heading_down():
    # every hit: start.y <= 3.0, start.vy < 0, every struck id is in before, color == shot colour

def test_track_ending_at_contact_still_reduces():   # Review Focus 5
    # cut a reduced hit's shot track at its contact sample and re-reduce:
    # still a hit row, with the same start within 1e-9
```

  The Python test runs `reduce.mjs`'s `reduceGame` through Node and imports `pull.py` by path, like `tests/test_player_mine_script.py` does.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest -p no:cacheprovider tests/test_hitsim_scripts.py`. Expected: FAIL.
- [ ] **Step 3:** Implement both scripts.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5: Run the pull for real.**
  1. Build the exclude list.
  2. Run `pull.py` to fill `~/curling-work/hitsim`.
  3. Run `reduce.mjs`.
  4. Write the counts by reason and by date range to `~/curling-work/hitsim/reduce.md`.

  Expected: hit rows in the fit window number in the thousands. If they number under 2,000, stop and report.
- [ ] **Step 6:** Commit the scripts and the test: `git commit -m "hitsim: pull and reduce the season's hits and draws"`

### Task 6: Fit the ice and the throw mapping

**Files:**
- Create: `scripts/hitsim/lib.mjs`, `scripts/hitsim/write_params.mjs`, `scripts/hitsim/fit_ice.mjs`
- Modify: `frontend/core/hitsim-params.mjs` (written by the script, never by hand)
- Test: `tests/test_hitsim_scripts.py`

**Interfaces:**
- **`lib.mjs`** exports:
  - `readJsonl(path)`
  - `inWindow(row, from, to)`
  - `nelderMead(f, x0, steps, {maxIter = 400, tol = 1e-6}) -> {x, f}`
  - `huber(d, delta)`
  - `bootstrapGames(rows, fn, reps, seed) -> [result]`, which resamples whole `sid`s with a seeded PRNG.
- **`write_params.mjs`** exports `writeParams(patch, file = "frontend/core/hitsim-params.mjs")`. It deep-merges `patch` into the current `PARAMS` and rewrites the module, keeping its header comment.
- **`fit_ice.mjs <dir> --from 2026-10-24 --to 2026-11-20`** fits:
  - `ice.{c0, c1, v1, k1, v2}`: start each ice row at its first trusted sample, with velocity from its first 0.5 s and spin `spinAt(turn, rpm, P)`. Wherever a row's `curl` stands in for the turn, `turn = curl === "right" ? "in" : "out"`; that applies in Task 7 too. Simulate it alone and minimise the Huber (δ 0.05 m) error between the simulated and real positions at the track's times, plus the rest.
  - `throw.weight`: least squares of the hit rows' `start` speed on `21.945/split` and `start.y`.
  - `throw.heading`: least squares of the hit rows' heading off `−y`, signed toward `curl`, on `split`.
  - It writes those through `writeParams` with `version` (today's date), `fitted: true` and `data`. It also writes `~/curling-work/hitsim/ice-fit.md`, containing:
    - each value with a 200-rep game bootstrap 95% range
    - the row counts
    - a cross-check of the fitted heading against the ice run forward from the hog line, as the median difference in degrees.

- [ ] **Step 1: Write the failing tests:**

```python
def test_nelder_mead_finds_a_quadratic_minimum():   # (x-1)^2+(y+2)^2 → [1,-2] within 1e-4
def test_bootstrap_resamples_whole_games():          # every resample is a multiset of whole sids
def test_write_params_round_trips():                 # patch a temp copy; import it; merged values; untouched keys kept
def test_ice_fit_recovers_known_values():
    # rows simulated from known ice values (c0 0.08, k1 0.005) plus 1 cm noise
    # are fitted back within 10%
```

- [ ] **Step 2:** Run `tests/test_hitsim_scripts.py`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement the three scripts.
- [ ] **Step 4:** Run `tests/test_hitsim_scripts.py`. Expected: PASS.
- [ ] **Step 5:** Run `node scripts/hitsim/fit_ice.mjs ~/curling-work/hitsim --from 2026-10-24 --to 2026-11-20`. Expected: `ice-fit.md` written, and the heading cross-check differs by under 1°. If it differs by more, note it at the top of `ice-fit.md`.
- [ ] **Step 6:** Commit the scripts, the test and the regenerated params: `git commit -m "hitsim: ice and weight fitted on 10/24-11/20"`

### Task 7: Fit the contact

**Files:**
- Create: `scripts/hitsim/replay.mjs`, `scripts/hitsim/fit_contact.mjs`
- Modify: `frontend/core/hitsim-params.mjs` (by script)
- Test: `tests/test_hitsim_scripts.py`

**Interfaces:**
- **`replay.mjs`** exports:
  - `replayHit(row, P) -> result`: `simulate` from `before` plus the shooter at `start`, with spin `spinAt(turn, rpm, P)`.
  - `hitLoss(row, result, delta = 0.15) -> {total, shooter, struck, still}`, with Huber terms:
    - a stone that really left play scores `distToOut` of its simulated finish (0 if it also left)
    - a stone the simulation removes but which really stayed scores `distToOut` of its real finish
    - otherwise the distance between the simulated and real finish
    - stones in `still` that the simulation moved more than 0.05 m score that move.
- **`fit_contact.mjs <dir> --from 2026-10-24 --to 2026-11-20`** fits `contact.{eFull, eThin, kappa, mu}` and `throw.spinFactor`:
  - It uses Nelder–Mead from the seed values, with the parameters clamped: `e` in [0.5, 1], `kappa` in [0.3, 0.7], `mu` in [0, 1], `spinFactor` in [0, 2].
  - It writes the result through `writeParams`.
  - It writes `~/curling-work/hitsim/contact-fit.md`: each value with a 50-rep game bootstrap range, and the loss split by term.

- [ ] **Step 1: Write the failing tests:**

```python
def test_loss_zero_when_simulation_matches():      # a row built from replayHit's own result scores 0
def test_left_play_scored_by_distance_to_out():    # real removed, sim at rest 0.3 m inside → 0.3 (Huber)
def test_contact_fit_recovers_known_values():      # rows from eFull 0.85, mu 0.2 → back within 0.03
```

- [ ] **Step 2:** Run `tests/test_hitsim_scripts.py`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement both scripts.
- [ ] **Step 4:** Run `tests/test_hitsim_scripts.py`. Expected: PASS.
- [ ] **Step 5:** Run `node scripts/hitsim/fit_contact.mjs ~/curling-work/hitsim --from 2026-10-24 --to 2026-11-20`. Expected: `contact-fit.md` written. Values outside physical sense (`e` above 0.98, `kappa` at a clamp) go at the top of the report as a warning.
- [ ] **Step 6:** Commit: `git commit -m "hitsim: contact fitted to where stones finished"`

### Task 8: The check on unseen hits — then stop and report

**Files:**
- Create: `scripts/hitsim/check.mjs`
- Modify: `frontend/core/hitsim-params.mjs` (by script; it sets `check`)
- Test: `tests/test_hitsim_scripts.py`

**Interfaces:**
- **`check.mjs <dir> --from 2026-11-21`** replays every held-out hit row with the fitted parameters, and again with two baselines on the same fitted ice:
  - the Hit Lab's contact: `eFull 0.90`, `eThin 0.78`, `kappa 0.5`, `mu 0.3`
  - a perfect collision: `e = 1`, `mu = 0`.
- It writes `~/curling-work/hitsim/check.md` with:
  - the median and p90 finish distance, for the shooter and for the struck stones
  - whether each struck stone that really left play also left in the simulation, and the reverse
  - the same broken down by single takeout, two or more moved, a hit on a stone touching another, and thin (`rockCovered < 0.5`) vs full.
- It exports `summarise(rows, results) -> {median_m, p90_m, n}` for tests.
- It writes `check: {median_m, p90_m, n, date, beatsBaselines}` through `writeParams`.

- [ ] **Step 1: Write the failing test:** `test_summarise_medians` — for known distances `[0.1, 0.2, 0.3, 0.4]`, the median is 0.25.
- [ ] **Step 2:** Run `tests/test_hitsim_scripts.py`. Expected: FAIL.
- [ ] **Step 3:** Implement `scripts/hitsim/check.mjs`.
- [ ] **Step 4:** Run `tests/test_hitsim_scripts.py`. Expected: PASS.
- [ ] **Step 5:** Run `node scripts/hitsim/check.mjs ~/curling-work/hitsim --from 2026-11-21`. Expected: `check.md` written.
- [ ] **Step 6:** Commit the script and the params: `git commit -m "hitsim: the check on hits from 11/21 on"`
- [ ] **Step 7: Stop and report to the user (the spec's stopping rule).**
  - If the fit beats both baselines, bring the user the `check.md` headline numbers before the page goes to players. Tasks 9 and 10 may proceed meanwhile.
  - If it doesn't beat the Hit Lab baseline, report that instead and don't iterate further without the user.

### Task 9: The page

**Files:**
- Create: `frontend/core/hitsim-ui.mjs`, `frontend/site/HitSim.jsx`, `frontend/site/HitSimSheet.jsx`, `src/curling_score/service/static/hitsim.html`
- Modify: `frontend/site/main.jsx` (`PAGES.hitsim`), `src/curling_score/service/api.py` (route `@app.get("/hits/try")` returning `page("hitsim.html")`, beside `/ice/weekly`), and the built `src/curling_score/service/static/site.js` (via `npm run build`)
- Test: `tests/test_hitsim_js.py` (the UI logic), `tests/test_service_api.py` (the route; run on the laptop)

**Interfaces:**
- **`hitsim-ui.mjs`** (pure) exports:
  - `TRUSTED_Y = 3.0`
  - `WEIGHT_MARKS = [{name: "Peel", split: 8.5}, {name: "Normal", split: 10.0}, {name: "Control", split: 11.5}, {name: "Tap", split: 13.5}]`, labelled approximate placeholders
  - `editHouse(stones, action) -> stones`. `action` is one of `{add, color, x, y}`, `{move, id, x, y}`, `{remove, id}` or `{clear}`. A stone dropped overlapping another is nudged to touching along their line of centres. One dragged off the sheet is removed. Positions are clamped to `LIMIT` from `constants.mjs`, with `yHi` raised to `6.259` (`HOGGED_Y_M`) so guards out to the hog line can be placed.
  - `needsNote(plan, result, before) -> boolean`: true when the target, the contact point, or any stone that moved more than 0.01 m started or ended above `TRUSTED_Y`.
  - `accuracyNote(P) -> string | null`: plain copy from `P.check`, for example "Checked on 2,341 real hits: stones typically finish within 14 cm of where the real ones did (9 in 10 within 41 cm)." It returns `null` when `P.check` is null.
- **`HitSim.jsx`**:
  - signed-in gate copied from `IceWeekly.jsx` ("The hit simulator is for signed-in members.")
  - a weight slider in split seconds, 8 to 15 s, with the marks
  - an in-turn/out-turn toggle with a clockwise or anticlockwise arrow
  - an rpm slider, 0 to 20, default 10
  - buttons: Throw, Throw anyway (shown only when `blockedBy`), Replay, Back to set-up, Clear
  - the guard note, the accuracy note, and a "how much rock" readout.
- **`HitSimSheet.jsx`**: an SVG in metres (viewBox from the back boards to just past the hog, `−2.6 −2.6 5.2 9.2`), painted with `PAINT` and `R`. The spec asks to reuse the viewer's house, but `viewer/House.jsx` is bound to the viewer's drag store and body state. So the sheet is redrawn from the same `PAINT`, `R` and ring geometry rather than imported, and should look the same. It draws the stones, the approach line and the chosen impact point, animates `result.frames` with `requestAnimationFrame` in real time, and takes pointer events (`sheetPoint` as in `viewer/House.jsx`).

- [ ] **Step 1: Write the failing tests:**

```python
def test_edit_house_refuses_overlap():          # Review Focus 1: a drop 0.1 m from a stone ends 0.284 from it
def test_edit_house_removes_dragged_off():      # move to x=3.0 → gone
def test_needs_note_for_guards():               # target at y=4.0 → true; full hit at (0,0) moving nothing above 3 → false
def test_accuracy_note_copy():                  # P.check {median_m: .14, p90_m: .41, n: 2341} → the sentence above
```

  In `tests/test_service_api.py`, add `test_hits_try_serves_its_shell`: `GET /hits/try` returns 200 and contains `data-page="hitsim"`.
- [ ] **Step 2:** Run `tests/test_hitsim_js.py` locally; it FAILs. Run `tests/test_service_api.py` on the laptop container; it FAILs.
- [ ] **Step 3:** Implement the files and the route. Copy the shell from `iceweekly.html`, changing the title to "Hit simulator" and the body to `data-page="hitsim"`. Then run `cd frontend && npm run build`.
- [ ] **Step 4:** Run both test files as in Step 2, plus `tests/test_frontend_build.py` on the laptop. Expected: PASS.
- [ ] **Step 5: Phone and desktop check.**
  1. Serve with `PYTHONPATH=src .venv/bin/python scripts/devserve.py <a timeline>` (or the local API).
  2. Drive `/hits/try` with `scripts/cdp.mjs` at 390×844, `mobile: true`, with touch emulation on and taps sent as `Input.dispatchTouchEvent` start/end pairs.
  3. Place three stones, pick a target and an impact point, throw, replay, then go back to set-up.
  4. Repeat at desktop width.

  Save screenshots to `~/curling-work/hitsim/screens/`. Expected: every step works and no console errors.
- [ ] **Step 6:** Commit the sources, the shell, the route, the test changes and the built `site.js`: `git commit -m "hitsim: the /hits/try page"`

### Task 10: The direct check on cached detections

**Files:**
- Create: `scripts/hitsim/direct_track.py`, `scripts/hitsim/direct_compare.mjs`
- Test: `tests/test_hitsim_scripts.py`

**Interfaces:**
- **`direct_track.py --hits hits.jsonl --tl <tl dir> --caches /c1 /c2 --out direct.jsonl`**
  - It runs in `curling-worker:standin` on the laptop with both stand-in caches mounted read-only, the scripts and `src` rsynced to `/tmp/hitsim`:

    ```
    docker run --rm --memory 6g --memory-swap 6g --cpus 4 --cpu-shares 128 \
      -v /data/wdd/standin-cache/detections:/c1:ro -v /data/wdd/standin-cache-2/detections:/c2:ro \
      -v /tmp/hitsim:/w -w /w -e PYTHONPATH=/w/src --entrypoint python curling-worker:standin \
      scripts/hitsim/direct_track.py --hits hits.jsonl --tl tl --caches /c1 /c2 --out direct.jsonl
    ```
  - It reads `.npz` files with `curling_score.detect.cache`'s format, the `ts`, `counts`, `color`, `x_m` and `y_m` arrays, directly. It never calls `detect_span` and never loads a model.
  - **Matching a hit to its file:** take the hit's track times on the video clock, mapped back to the recording with `timeline.clock_offset_for(doc["source"]["clock"], t)` when the document has a `clock`. The match is the `.npz` in which at least 80% of the track's samples have a same-colour detection within 0.02 m at the nearest frame time (within 0.06 s). Games that match nothing are counted and skipped.
  - **Measuring:** follow every stone within 1.5 m of the contact for 1.2 s after it, by nearest-neighbour linking at 0.25 m. For each stone, fit the velocity by least squares over the window from 0.1 to 0.6 s after contact.
  - It writes one row per hit: `{sid, end, rock, contact_t, shooter_v_after, struck: [{id, v_after}]}`.
- **`direct_compare.mjs <dir>`** compares those measured velocities with `collide` run on the same incoming state, using the fitted params. It writes `~/curling-work/hitsim/direct.md` with:
  - the shooter's leftover fraction on hits with a cut under 5° (Broomstones: 4–8%)
  - the struck stone's angle off the line of centres (the drag)
  - the split angle
  - each by cut band, as measured against predicted, with game-bootstrap ranges.

- [ ] **Step 1: Write the failing tests:**

```python
def test_match_by_track():
    # synthetic npz frames containing the track at 0.01 m offsets: matched;
    # shifted 0.5 m: not matched

def test_velocity_after_contact():
    # synthetic straight-line detections at 1.2 m/s with 1 cm noise: 1.2 ± 0.05
```

- [ ] **Step 2:** Run `tests/test_hitsim_scripts.py` locally. These tests use only numpy and synthetic arrays, so they're light. Expected: FAIL.
- [ ] **Step 3:** Implement both scripts.
- [ ] **Step 4:** Run `tests/test_hitsim_scripts.py`. Expected: PASS.
- [ ] **Step 5: Run it on the laptop.**
  1. Rsync the scripts, `hits.jsonl` and the stand-in games' timelines over.
  2. Run the container outside league hours.
  3. Rsync `direct.jsonl` back.
  4. Run `direct_compare.mjs`.

  Expected: `direct.md` written, with matched and skipped counts.
- [ ] **Step 6:** Commit the scripts and the test: `git commit -m "hitsim: the direct check on cached detections"`
- [ ] **Step 7: Report `direct.md` to the user.** If the measured leftover fraction or drag clearly disagrees with the fitted contact (outside its bootstrap range), say so. The spec's fallback is to fit the contact from these measurements and use finishes only for the ice. That fallback, and any request for more video, waits for the user.

---

Hand-off once Tasks 1–10 are done: the branch, `check.md`, `direct.md` and the phone screenshots go to the user. Merging and deploying wait for their word.
