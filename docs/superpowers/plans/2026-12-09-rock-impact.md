# Rock Impact Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Score every rock of every fours game by how much it moved the expected end score (A) and the win probability (B), and write a ranked review list per game with video deep links.

**Architecture:** An offline research kit in `scripts/impact/`, numpy only. `ends.py` turns timelines into hammer-relative end records with flags. `features.py` describes a stone layout. `model.py` fits a multinomial softmax over end results. `wp.py` computes win probability by recursion over end results. `rank.py` scores rocks and writes the lists. Data lives in `~/curling-work/rock-impact/`.

**Tech Stack:** Python 3 + numpy (the repo `.venv`; no scikit-learn, as the system copy is broken and the venv has none), pytest.

**Spec:** `docs/superpowers/specs/2026-12-09-rock-impact-design.md`

## Global Constraints

- Fours only (`shots_expected == 16`); doubles games are skipped.
- Result classes: hammer-team end result clipped to −3..+4 → 8 classes, index = result + 3. Blank = 0.
- Truth: board `score` where read; `detected_score` stands in where the board is null.
- `score_mismatch`: board and stones disagree by ≥ 2 (hammer-relative). Out of training and out of the corpus list; shown marked in the game list.
- `close_count`: **only for ends with no board reading.** The final stones' scoring call comes down to < 0.127 m (5 in). Treated like `score_mismatch`.
- In-house test: `distance_to_tee <= 1.971` (`IN_HOUSE_MAX_D_M`); house edge for the 5-in check is the same 1.971.
- Coordinates: house metres, tee at (0, 0), +y toward the hog line.
- Free guard zone active while the next rock is number ≤ 5 (k ≤ 4).
- The non-hammer team throws odd rocks (1, 3, …), the hammer team even ones.
- Game length for B = the highest end number in the game; a blank keeps hammer; a tie after the last end goes to an extra end, at most 3, then 0.5.
- Deep link: `https://curling.dimmit.net/g/<sid>/#` + (`g=<i+1>&` when game index i > 0) + `e=<end>&s=<shot number>`.
- Data under `~/curling-work/rock-impact/` (never /tmp or the scratchpad).
- Run only `tests/test_impact_scripts.py` (`.venv/bin/python -m pytest tests/test_impact_scripts.py`); the full suite OOMs on this box.
- Commit only this work's files with explicit paths (`git commit -- <paths>`); main has unrelated uncommitted changes.

## Review Focus

1. **A short or partly unseen end** (fewer than 16 shots, a `missing` rock, `state_known: false`): it must not crash, and must not rank as a big swing. Test `test_short_end_flagged_and_skipped` (Task 1), `test_untrusted_rock_flags` (Task 1).
2. **A game whose first hammer is null, or with an end that has no score at all**: B goes None from that end on (`no_running`); A still scores ends it can. Test `test_running_score_unknown_after_unscored_end` (Task 1).
3. **A stone of the non-throwing colour that appears after a rock** (a phantom): the rock is flagged `untrusted`. Test inside `test_untrusted_rock_flags` (Task 1).
4. **A game timeline holding more than one game**, or a link for game index > 0: the link carries `g=`. Test `test_link_for_second_game` (Task 4).
5. **An empty house at k = 16** (a blank's final state) in the close-count check: margin is the distance of the nearest stone to the edge, or None when no stone is near; it must not crash. Test `test_close_margin_empty_and_edge` (Task 1).

---

### Task 1: Corpus pull and end records

**Files:**
- Create: `scripts/impact/__init__.py` (empty), `scripts/impact/ends.py`, `scripts/impact/README.md` (usage: the commands from each task)
- Create: `tests/test_impact_scripts.py`, `tests/fixtures/impact/<sid>.json.gz` (one fresh fours timeline with at least one board-scored end and one null-board end)

**Interfaces:**
- Consumes: `scripts/hitsim/pull.py` `pull(out, exclude=())`, unchanged. It fetches every 2026-2027 league game into `<out>/tl/`.
- Produces:
  - `END_RESULT_MIN = -3`, `END_RESULT_MAX = 4`, `CLOSE_M = 0.127`, `IN_HOUSE_M = 1.971`
  - `@dataclass EndRec`: `source_id: str, game_index: int, end: int, hammer: str, result: int | None` (hammer-relative, unclipped), `score_source: str | None` (`"board"|"stones"|None`), `flags: set[str]`, `states: list[list[dict]]` (17 entries: state 0 = `[]`, state k = `shots[k-1]["stones"]`), `shots: list[dict]`, `rock_flags: list[set[str]]` (16 entries)
  - `@dataclass GameRec`: `source_id: str, game_index: int, title: str, n_ends: int, ends: list[EndRec]`, `running: list[tuple[int,int] | None]` (red, yellow before each end; None once unknown)
  - `load_games(path: Path) -> list[GameRec]` (one timeline file; [] for doubles/non-fours)
  - `close_margin(stones: list[dict]) -> float | None`
  - `rel(score: dict | None, hammer: str) -> int | None`

- [ ] **Step 1: Pull the corpus**

Run: `.venv/bin/python scripts/hitsim/pull.py --out ~/curling-work/rock-impact`
Expected: `fetched` ≈ `wanted`, few or no `failed`. Copy one fours timeline that has both a board-scored end and a null-board end to `tests/fixtures/impact/<sid>.json.gz` (gzip).

- [ ] **Step 2: Write the failing tests** (load the module with `importlib.util.spec_from_file_location`, as `tests/test_hitsim_scripts.py` does)

```python
def stone(c, x, y, conf=0.9):
    d = math.hypot(x, y); return {"color": c, "x": x, "y": y, "distance_to_tee": d,
                                  "in_house": d <= 1.971, "confidence": conf}

def test_rel_hammer_relative():
    assert ends.rel({"red": 2, "yellow": 0}, "red") == 2
    assert ends.rel({"red": 0, "yellow": 1}, "red") == -1
    assert ends.rel(None, "red") is None

def test_close_margin_counting_vs_opponent():
    # red counts one at 0.30; yellow's best at 0.40 -> 0.10 m
    s = [stone("red", 0, 0.30), stone("yellow", 0, 0.40)]
    assert ends.close_margin(s) == pytest.approx(0.10)

def test_close_margin_empty_and_edge():
    assert ends.close_margin([]) is None
    # lone red at 1.90: 0.071 from the edge, nothing to compare -> edge margin
    assert ends.close_margin([stone("red", 0, 1.90)]) == pytest.approx(0.071)
    # stone just outside the house within 5 in of the edge counts too
    assert ends.close_margin([stone("red", 0, 0.2), stone("yellow", 0, 2.05)]) == pytest.approx(0.079)

def test_flags_from_scores(tmp_path):
    # build a minimal timeline: end 1 board {red 1} detected {red 1};
    # end 2 board {yellow 3} detected {red 1}  -> score_mismatch;
    # end 3 board None, detected {red 1}, final red 0.05 m closer than yellow -> stones_score + close_count
    ...
    g = ends.load_games(p)[0]
    assert g.ends[0].flags == set() and g.ends[0].score_source == "board"
    assert "score_mismatch" in g.ends[1].flags
    assert {"stones_score", "close_count"} <= g.ends[2].flags
    # a close count with a board reading is NOT flagged
    assert "close_count" not in g.ends[0].flags

def test_short_end_flagged_and_skipped(tmp_path):
    # an end with 14 shots -> flag "short_end"
    ...

def test_untrusted_rock_flags(tmp_path):
    # rock 3 missing -> rock_flags[2] has "untrusted"; rock 5 is red's but a new
    # yellow stone appears after it -> "untrusted"; a 0.3-confidence stone in house -> "untrusted"
    ...

def test_running_score_unknown_after_unscored_end(tmp_path):
    # end 2 has neither board nor detected score -> running[0], running[1] known, running[2:] None
    ...

def test_fixture_loads():
    g = ends.load_games(FIX / "<sid>.json.gz")[0]
    assert g.n_ends == max(e.end for e in g.ends)
    assert all(len(e.states) == 17 for e in g.ends if "short_end" not in e.flags)
```

The builder writes each `...` timeline in a small `make_timeline(ends: list[dict]) -> dict` helper in the test file. Shape: `{"schema_version": 10, "games": [{"index": 0, "ends": [{"number", "hammer", "score", "detected_score", "shots_expected": 16, "shots": [{"number", "color", "missing", "state_known", "stones"}]}]}]}`.

- [ ] **Step 3: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_impact_scripts.py`
Expected: FAIL (module not found)

- [ ] **Step 4: Implement `scripts/impact/ends.py`**

- `load_games` reads `.json` or `.json.gz`. It keeps games whose ends all have `shots_expected == 16`. The title comes from the timeline's `source` block or is empty.
- An end with `hammer` null is skipped entirely, and the running score goes None from it.
- `result` / `score_source`:
  - board → `"board"`;
  - else `detected_score` → `"stones"` plus flag `stones_score`;
  - else None plus flag `no_score`.
- `score_mismatch` when both exist and `abs(rel(board) - rel(detected)) >= 2`.
- `close_count` only when `score_source == "stones"` and `close_margin(states[16])` is not None and < `CLOSE_M`.
- `close_margin`:
  - sort in-house stones by distance; the counting team is the colour of the nearest one; the farthest counting stone is the last of its leading run;
  - margins considered:
    - (a) opponent's nearest in-house stone distance − farthest counting distance;
    - (b) when the opponent has no stone in the house, `IN_HOUSE_M` − farthest counting distance;
    - (c) for every stone with `abs(distance_to_tee - IN_HOUSE_M) < CLOSE_M`, that absolute gap;
  - return the min of those present; None if none.
- `rock_flags[k]` gets `"untrusted"` when any of these holds:
  - the shot is `missing` or `state_known` is False;
  - the count of the non-throwing colour in `states[k+1]` exceeds its count in `states[k]`;
  - any in-house stone in either state has `confidence < 0.5`.
- `running`: cumulative (red, yellow) before each end, from `result` mapped back to colours. It is None from the first end with `result` None (or skipped).

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_impact_scripts.py`
Expected: PASS

- [ ] **Step 6: Check blanks on the real corpus**

Run a one-off count over `~/curling-work/rock-impact/tl/` of ends by (score_source, rel result). Expected: blanks (result 0) show up among `stones` ends, not just 3. If blanks still barely appear, stop and report to the owner before Task 3, because the label would be missing a real outcome.

- [ ] **Step 7: Commit**

```bash
git add scripts/impact/__init__.py scripts/impact/ends.py scripts/impact/README.md tests/test_impact_scripts.py tests/fixtures/impact/
git commit -m "impact: end records, score truth and flags" -- scripts/impact tests/test_impact_scripts.py tests/fixtures/impact
```

---

### Task 2: Features

**Files:**
- Create: `scripts/impact/features.py`
- Test: `tests/test_impact_scripts.py`

**Interfaces:**
- Consumes: stone dicts as in Task 1.
- Produces: `FEATURE_NAMES: list[str]`, `features(stones: list[dict], k: int, hammer: str) -> np.ndarray` (float, `len(FEATURE_NAMES)`), `describe(stones, k, hammer) -> str` (one human line, e.g. `"rock 7 · hammer counts 2 · shot 0.41 m · guards C1/0 K0/1 · FGZ off"`).

- [ ] **Step 1: Write the failing tests**

```python
def test_features_counting_and_rocks():
    s = [stone("red", 0, 0.2), stone("red", 0.3, 0.5), stone("yellow", 0, 0.9)]
    f = dict(zip(features.FEATURE_NAMES, features.features(s, 6, "red")))
    assert f["counting"] == 2 and f["rocks_thrown"] == 6
    assert f["shot_dist"] == pytest.approx(0.2)
    assert f["fgz_active"] == 0 and f["next_is_hammer"] == 0   # rock 7 is odd -> non-hammer
    f2 = dict(zip(features.FEATURE_NAMES, features.features(s, 6, "yellow")))
    assert f2["counting"] == -2

def test_features_guards_and_empty():
    s = [stone("yellow", 0.1, 3.0), stone("yellow", 1.2, 3.5)]   # centre + corner guard
    f = dict(zip(features.FEATURE_NAMES, features.features(s, 2, "red")))
    assert f["opp_centre_guards"] == 1 and f["opp_corner_guards"] == 1
    assert f["fgz_active"] == 1 and f["counting"] == 0 and f["has_shot"] == 0
    assert f["shot_dist"] == pytest.approx(2.0)                   # sentinel when no stone in house
```

- [ ] **Step 2: Run to verify they fail** — `.venv/bin/python -m pytest tests/test_impact_scripts.py -k features`, Expected: FAIL

- [ ] **Step 3: Implement `features.py`**

`FEATURE_NAMES` must include, in this order:
- `rocks_thrown`, `rocks_left_hammer`, `rocks_left_other`, `next_is_hammer`, `fgz_active`;
- `counting` (signed for hammer, capped ±4), `has_shot`, `shot_dist` (2.0 sentinel);
- `ham_in_house`, `opp_in_house`;
- `ham_centre_guards`, `ham_corner_guards`, `opp_centre_guards`, `opp_corner_guards`. A guard is a stone with `1.971 < y < 6.259`; centre means `|x| <= 0.61`.

The builder may append features (each must be something a curler would name).

- [ ] **Step 4: Run tests** — Expected: PASS

- [ ] **Step 5: Commit** — `git add scripts/impact/features.py tests/test_impact_scripts.py && git commit -m "impact: state features" -- scripts/impact/features.py tests/test_impact_scripts.py`

---

### Task 3: Model A (expected end score) and its check

**Files:**
- Create: `scripts/impact/model.py`, `scripts/impact/train.py`
- Test: `tests/test_impact_scripts.py`

**Interfaces:**
- Consumes: `ends.load_games`, `features.features`, `FEATURE_NAMES`.
- Produces:
  - `N_CLASSES = 8`, `CLASS_VALUES = np.arange(-3, 5)`
  - `design(F: np.ndarray, k: np.ndarray) -> np.ndarray`: the expanded matrix the model fits (standardised features, one-hot of k, and feature × rocks-left interactions; the builder picks which interactions by CV)
  - `fit_softmax(X, y, l2: float) -> dict` (`{"W": ..., "b": ..., "mean": ..., "std": ..., "l2": ...}`; numpy, L-BFGS-free: plain gradient descent or Newton is fine)
  - `predict_proba(model: dict, F: np.ndarray, k: np.ndarray) -> np.ndarray` (rows sum to 1)
  - `expected(p: np.ndarray) -> np.ndarray` (= `p @ CLASS_VALUES`)
  - `save(model, path)` / `load(path) -> dict` (JSON)
  - `train.py` CLI: `train.py --data ~/curling-work/rock-impact --out ~/curling-work/rock-impact/model_a.json`

- [ ] **Step 1: Write the failing tests**

```python
def test_softmax_recovers_separable_classes():
    rng = np.random.default_rng(0); F = rng.normal(size=(600, 3)); k = np.zeros(600, int)
    y = (F[:, 0] > 0).astype(int) + 3                      # classes 3 and 4 only
    m = model.fit_softmax(model.design(F, k), y, l2=1e-3)
    p = model.predict_proba(m, F, k)
    assert np.allclose(p.sum(1), 1) and (p.argmax(1) == y).mean() > 0.95

def test_expected_values():
    p = np.zeros((1, 8)); p[0, 3 + 2] = 1
    assert model.expected(p)[0] == 2

def test_save_load_roundtrip(tmp_path):
    ...  # fit tiny model, save, load, same predict_proba
```

- [ ] **Step 2: Run to verify they fail** — Expected: FAIL

- [ ] **Step 3: Implement `model.py` and `train.py`**

What `train.py` does:
- **Training rows:** every end with `result` not None and no `score_mismatch`/`close_count`/`short_end`, states k = 0..15. Label = `clip(result, -3, 4) + 3`.
- **Cross-validation:** 5-fold, grouped by `source_id`. Choose `l2` and the interaction set by mean held-out log-loss.
- **Report:** the model's held-out log-loss beside a baseline that uses only one-hot k. Then a calibration table: mean predicted E against mean actual, in E buckets of width 0.5. Write it to `<out dir>/a_report.md`.
- **Fit:** refit on all rows and save.

- [ ] **Step 4: Run tests** — Expected: PASS

- [ ] **Step 5: Train on the corpus**

Run: `.venv/bin/python scripts/impact/train.py --data ~/curling-work/rock-impact --out ~/curling-work/rock-impact/model_a.json`
Expected:
- the model's held-out log-loss is below the baseline's;
- calibration buckets sit within ±0.3 of actual where n ≥ 50;
- E at k = 0 is roughly the hammer's average result.

- [ ] **Step 6: Owner check (gate before B)**

Print 3 ends shot by shot. For each rock show `describe()`, E before, E after and ΔE, plus that end's deep link. Show them to the owner and wait for an OK before Task 4's B parts. If the values read wrong to a curler, fix features or the model first.

- [ ] **Step 7: Commit** — `git add scripts/impact/model.py scripts/impact/train.py && git commit -m "impact: model A, expected end score" -- scripts/impact/model.py scripts/impact/train.py tests/test_impact_scripts.py`

---

### Task 4: Win probability (B), rock scoring and the review list

**Files:**
- Create: `scripts/impact/wp.py`, `scripts/impact/rank.py`
- Test: `tests/test_impact_scripts.py`

**Interfaces:**
- Consumes: `ends.GameRec/EndRec`, `features.features/describe`, `model.load/predict_proba/expected`.
- Produces:
  - `wp.end_table(results: list[int]) -> np.ndarray`: the 8-class frequencies of clipped hammer results, from training ends.
  - `wp.WinProb(table, max_extras=3)`:
    - `.before_end(diff: int, ends_left: int) -> float`: P(hammer team wins), where `diff` = hammer score − other and `ends_left` counts this end;
    - `.mid_end(p: np.ndarray, diff: int, ends_after: int) -> float`: P(hammer team wins) given this end's result distribution `p`.
  - `rank.score_game(g: GameRec, m: dict, W: WinProb) -> list[dict]`: one row per rock with `source_id, game_index, end, shot, color, position, shot_type, dE, dWP, e_before, e_after, wp_before, wp_after, score_before, flags, link, why_before, why_after`. A rock's flags are its `rock_flags`, plus its end's flags, plus `stand_in_running` when any earlier end's `score_source` is `"stones"`, plus `no_running` when `running` is None.
  - `rank.link(sid: str, game_index: int, end: int, shot: int) -> str`
  - `rank.py` CLI: `rank.py --data ~/curling-work/rock-impact --model ~/curling-work/rock-impact/model_a.json [--game <sid>] [--top 5] [--corpus-top 50]` writes `out/<sid>.md` per game, `out/corpus.md` and `out/rocks.json`.

- [ ] **Step 1: Write the failing tests**

```python
def test_wp_terminal_and_symmetry():
    t = np.full(8, 1 / 8); W = wp.WinProb(t)
    assert W.before_end(1, 0) == 1 and W.before_end(-1, 0) == 0
    assert 0 < W.before_end(0, 1) < 1
    assert W.before_end(3, 1) > W.before_end(1, 1) > W.before_end(-1, 1)

def test_wp_blank_keeps_hammer():
    t = np.zeros(8); t[3] = 1                    # every end blanks
    W = wp.WinProb(t)
    assert W.before_end(0, 2) == pytest.approx(0.5)   # extras exhausted -> 0.5
    assert W.before_end(1, 2) == 1

def test_mid_end_onehot_matches_before_end():
    t = np.full(8, 1 / 8); W = wp.WinProb(t); p = np.zeros(8); p[3 + 2] = 1
    # hammer scores 2 from 0, 1 end after; then the other team has hammer down 2
    assert W.mid_end(p, 0, 1) == pytest.approx(1 - W.before_end(-2, 1))

def test_last_rock_dE_is_result_minus_prediction():
    ...  # synthetic GameRec with a stub model returning a fixed p; row for shot 16 has dE == ±(result - expected(p))

def test_dE_sign_from_thrower():
    ...  # a hammer-team rock that raises E has dE > 0; a non-hammer rock that raises E has dE < 0

def test_link_for_second_game():
    assert rank.link("s_x", 0, 3, 7) == "https://curling.dimmit.net/g/s_x/#e=3&s=7"
    assert rank.link("s_x", 1, 3, 7) == "https://curling.dimmit.net/g/s_x/#g=2&e=3&s=7"
```

- [ ] **Step 2: Run to verify they fail** — Expected: FAIL

- [ ] **Step 3: Implement `wp.py`**

Recursion from the hammer team's view, memoised over `diff` clipped to ±15:

```text
V(d, n, x):                      # hammer team leads by d, n ends left incl. this one, x extras used
  if n == 0: d>0 -> 1; d<0 -> 0; d==0 -> (V(0, 1, x+1) if x < max_extras else 0.5)
  sum over r in -3..4 of table[r+3] * after(d, r, n-1, x)
after(d, r, n, x):
  r > 0: 1 - V(-(d + r), n, x)   # hammer passes to the other team
  r < 0: V(d + r, n, x)          # steal: hammer stays
  r == 0: V(d, n, x)             # blank: hammer stays
```

`mid_end(p, d, ends_after) = Σ p[r+3] * after(d, r, ends_after, 0)`.

- [ ] **Step 4: Implement `rank.py`**

**Per end:**
- `E_k = expected(predict_proba(features(states[k], k, hammer)))` for k = 0..15.
- `E_16` = `result` (terminal), or None when `result` is None.
- `p_16` = one-hot of the clipped result.
- `dE` for rock k+1 = ±(E_{k+1} − E_k), + when `shots[k]["color"] == hammer`.

**WP when `running` is known:**
- `diff` = hammer team − other before the end; `ends_after = n_ends − end`.
- `WP_k = mid_end(p_k, diff, ends_after)`.
- `dWP` is signed for the thrower, with the hammer/other flip.

**Output:**
- Each game file:
  - a header (title, final score, flags summary);
  - the top `--top` by |dWP|, then the top `--top` by |dE|. Each row shows end, shot, colour, position, shot type, dE, dWP, score before, flags, and the link, with `why_before → why_after` from `describe()` beneath.
- `corpus.md`: the top `--corpus-top` by |dWP|, excluding rows with any of `{"untrusted", "score_mismatch", "close_count", "no_score", "short_end", "no_running"}`.

- [ ] **Step 5: Run tests** — Expected: PASS

- [ ] **Step 6: Run on the corpus**

Run: `.venv/bin/python scripts/impact/rank.py --data ~/curling-work/rock-impact --model ~/curling-work/rock-impact/model_a.json`
Expected: `out/corpus.md` and one file per game. Open 3 game files and the corpus list, then follow 5 links to the corpus list's top rocks in the video. They should be real swings, not misreads. If misreads lead, tighten the `untrusted` rule in `ends.py`, with a test, and rerun.

- [ ] **Step 7: Commit** — `git add scripts/impact/wp.py scripts/impact/rank.py && git commit -m "impact: win probability and review lists" -- scripts/impact/wp.py scripts/impact/rank.py scripts/impact/README.md tests/test_impact_scripts.py`
