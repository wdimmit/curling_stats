# Board Handicap ("H") Cards Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Read Friday's "H" handicap card as a team's starting score, so handicapped boards stop being rejected, and show the handicap on the chart.

**Architecture:**
- The card model gets a tenth class: H, value 0.
- `per_end_from_cards` treats the H as the row's starting total.
- `timeline.build_game` starts the running score at that handicap.
- The viewer's score table shows an H column.

**Tech Stack:** Python (numpy, opencv), torch for training on the local A2000, React viewer (`frontend/`, built by `frontend/build.mjs`).

**Spec:** `docs/superpowers/specs/2026-12-12-board-handicap-design.md`

## Global Constraints

- Run only the test files named here. The full suite OOMs on this box.
- `MIN_CONFIDENCE` stays 0.9999. The H must clear it like any digit.
- No deploy, version bump, or reprocess on this branch. Those come after the user sees the gate.
- Generated bundles (`src/curling_score/viewer/app.js`, `service/static/site.js`) are rebuilt with `node frontend/build.mjs` and committed with the change, as usual.

## Review Focus

- A board with only an H card (start of game) must give a handicap with every end unread, not an error.
- An H that isn't a row's lowest card, or two H cards on one row, must raise `ScoreboardError`. It must not be silently scored.
- A chart with no handicap must come out byte-identical apart from the new `handicap: null` keys.
- `trim_to_start` and `apply_entered_scores` must keep the handicap in their rebuilt running totals.
- Board-vs-detection agreement must not flip to "disagrees" just because the board final includes a handicap.

---

### Task 1: The H in the model's label space and the board arithmetic

**Files:**
- Modify: `src/curling_score/game/digits.py`
- Modify: `src/curling_score/game/scoreboard.py`
- Modify: `scripts/gate_digits.py` (`load_cards`: "H" → 0)
- Test: `tests/test_scoreboard.py`, `tests/test_digits.py`

**Interfaces:**
- Produces:
  - `digits.HANDICAP == 0`;
  - `digits.LABELS == (1, ..., 9, 0)`;
  - `scoreboard.HANDICAP` (re-export);
  - `BoardScores.handicap: dict` (red/yellow ints, default zeros).

- [ ] Tests:
  - `per_end_from_cards` with a red H at 3 and red end 1 at 4 → `per_end[1] == {red: 1, yellow: 0}`, `handicap == {red: 3, yellow: 0}`, final red 4;
  - H only → handicap set, all ends unread;
  - H above a row's lowest card → `ScoreboardError`;
  - two H on one row → `ScoreboardError`;
  - no H → handicap zeros, as before;
  - `load_cards` maps "H" to 0, not to a phantom.
- [ ] Watch them fail, implement, watch them pass: `pytest tests/test_scoreboard.py tests/test_digits.py`.
- [ ] Commit.

### Task 2: Handicap through analyze, the timeline, trim and entered scores

**Files:**
- Modify: `src/curling_score/analyze.py` (`board_block` adds `"handicap"`; the game build passes it)
- Modify: `src/curling_score/timeline.py` (`build_game(..., handicap=None)`; `board_handicap(block)`; agreement helper; `trim_to_start` and `apply_entered_scores` pass it)
- Test: `tests/test_timeline.py`

- [ ] Tests:
  - `build_game` with `handicap={red: 3, yellow: 0}` puts `running` on end 1 at red 3 + its score;
  - `game["handicap"]` is the dict;
  - without one, `game["handicap"] is None` and the rest is unchanged;
  - `trim_to_start` and `apply_entered_scores` keep the handicap;
  - agreement ignores the handicap.
- [ ] Watch them fail, implement, pass: `pytest tests/test_timeline.py tests/test_scoreboard.py`.
- [ ] Commit.

### Task 3: The H column on the chart's score table

**Files:**
- Modify: `frontend/viewer/ChartPanel.jsx` (`Scoreboard`)
- Modify: the viewer stylesheet only if needed
- Test: `tests/test_viewer_js.py` (the existing render harness), else a headless check

- [ ] When `game.handicap` has a nonzero value:
  - an "H" header comes before end 1;
  - each team's cell shows its handicap, blank for 0;
  - the key reads "H handicap".
- [ ] Rebuild the bundles, check headless at 390 px and desktop, commit.

### Task 4: Training data, retrain, gate

**Files:**
- Modify: `scripts/cards2627/label.py` (export the "H" label)
- Create: `datasets/board-cards-friday/` (`manifest.json`, `cards.npz`, `edits/`)
- Create: `scripts/cards2627/gate_h.py`, the H gate:
  - shipped vs retrained, per-frame digit accuracy and wrong reads at 0.9999 on the existing sets by night fold;
  - H recall on the held-out 11/20 clips;
  - H false positives on every non-H window.
- Modify: `src/curling_score/game/digit_weights.npz` (only if the gate passes)

- [ ] Harvest (done on the laptop), `label.py build`, mark H cards from a contact sheet, export.
- [ ] Train with all card sets, then gate. Commit the weights only if:
  - digit accuracy is at least the shipped model's;
  - wrong reads are no more than shipped;
  - the held-out H reads at 0.9999;
  - no non-H window becomes H.
- [ ] Replay the harvested Friday boards through `read_game_board` with the new weights, and compare to the stones.

### Task 5: Rock impact (branch `rock-impact`)

- [ ] `ends.load_games` reads `game["handicap"]` and starts the score difference from it.
- [ ] Add a test, run `tests/test_impact_scripts.py`, commit on `rock-impact`.
