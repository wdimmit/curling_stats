# One rock, three lines on My shots: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every drawable rock on /shots a **Lines** button. It opens a one-screen view of that
rock's slide, release and final lines, with the rock among the rest of its turn group below. On a
phone, each group's two charts sit behind an At the broom | Deliveries switch.

**Architecture:**

- New pure functions go in `frontend/core/rocklines.mjs`: words, geometry, the spread and the hash.
  Small additions go to `line.mjs`, `delivery.mjs` and `myshots.mjs`, so each row carries its
  lines in the aim frame and the set's error.
- `frontend/site/RockLines.jsx` lays them out. `Shots.jsx` adds the button, the open-rock state and
  the hash. `ShotCharts.jsx` gains a selected rock and the switch.
- No server or pipeline change.

**Tech Stack:** React 19 and plain ES modules, built by esbuild through `npm run build`. Tests are
pytest files that run node on the core modules.

**Spec:** `docs/superpowers/specs/2026-12-04-rock-lines-design.md` (approved 12/04). Mockup:
https://claude.ai/artifact/JUtd5YMkFmDc1rZTcHy2Vf.

## Global Constraints

- **No arithmetic in site files.** `frontend/site/*.jsx` may not contain `Math.` or `toFixed`
  (`TestTheShotsPage.test_the_page_does_no_arithmetic_of_its_own`). Add `frontend/site/RockLines.jsx`
  to that test's list. Every number comes from core.
- **Units.**
  - `nums` are metres, + to the thrower's right.
  - Narrow and wide come from `narrowOf(v, turn)`.
  - Inches are `IN = 0.0254`.
  - A figure within `ON_M` (2 in) reads "on the broom" and counts as 0 in.
- **Colours,** scoped to `#shots`, never `:root`. `site.css`'s `:root` is kept byte-for-byte with
  `viewer/style.css`.
  - Light: `--l-slide:#257de0; --l-release:#f47230; --l-final:#00a383`.
  - Dark, under `@media (prefers-color-scheme: dark)` as `site.css` does:
    `--l-slide:#338ced; --l-release:#e76624; --l-final:#00a888`.
  - Text stays in `--ink` and `--muted`.
- **Touch and motion.**
  - Every new control is at least 44 px tall on a phone.
  - A swipe steps only when `|dx| > 50` px and `|dx| > 2·|dy|`.
  - The step animation is off under `prefers-reduced-motion`.
- **Breakpoints.**
  - Under 640 px the rock view is full-screen; from 640 px it's a panel up to 880 px wide over a
    dimmed page.
  - Under 700 px the group charts show one at a time behind the switch; from 700 px both show as
    now.
- **The bundle.** Build only with `cd frontend && npm run build`. Commit
  `src/curling_score/service/static/site.js` and `frontend/.buildstamp.json` with the sources
  (`tests/test_frontend_build.py`).
- **Tests on this box** (memory: test-suite-ooms-on-this-box).
  - Run only the files named here, one file per process:
    `.venv/bin/python -m pytest -p no:cacheprovider <file> [-k <class>]`.
  - These files run node and load no vision stack.
  - Never run the wider suite locally.
- **Shared checkout** (memory: concurrent-session-commits). Work in a worktree. Stage only your own
  files, and never `git add -A`.

## Review Focus

1. **A drawable rock with no delivery path.**
   - Expected: the picture still draws the three lines, each from the aim line (dx 0) at its start,
     with no grey path. The caption leaves out "Grey is…". Nothing reads `NaN`.
   - Test: Task 3 `test_ice_without_a_path`.
2. **A set with no `se_m`** (a document written before the set carried it).
   - Expected: the sentence and the numbers leave out the "± … in" and never print `NaN`. A
     not-shown set says "too close to the slide's to tell apart." without the bracket.
   - Test: Task 2 `test_no_error_figure`.
3. **The open rock leaves the list** (its game unticked, Starred switched on, or the rows
   reloaded).
   - Expected: the view closes and the hash clears. Nothing crashes.
   - Test: Task 2 `test_find_rock` (returns null), and Task 5's source assertion that Shots closes
     on null.
4. **A mirrored rock** (one that curled against its group's way).
   - Expected: its words are the same as unmirrored, and its picture is flipped with the rest of the
     group.
   - Test: Task 1 `test_framed_flips_all_three_lines`, and Task 2 `test_words_survive_framing`.
5. **A line past a chart's edge.**
   - Expected: this rock's dot sits on the scatter's 6 ft edge, drawn as a dashed ring
     (`clipped: true`), and its rays are clipped to the delivery chart's plot.
   - Test: Task 3 `test_place_clamps`.

---

### Task 1: Each row carries its lines and the set's error

**Files:**
- Modify: `frontend/core/line.mjs`:
  - in `lineNumbers` (around line 358), add `set_se_m`;
  - export `atBroom` (around line 406) as `broomWords`.
- Modify: `frontend/core/delivery.mjs`: add `aimLines` after `aimFrame` (around line 313).
- Modify: `frontend/core/myshots.mjs`:
  - `playerRocks` (around line 215): `lines: aimLines(s, doc)`;
  - `framed` (around line 310): flip `slide_m`, `release_m` and the lines.
- Test: Create `tests/test_rock_lines_js.py`, with a `js(expr)` helper like
  `tests/test_practice_shots_js.py`'s, importing `line.mjs`, `delivery.mjs`, `myshots.mjs` and
  (later) `rocklines.mjs` as `L`, `D`, `M`, `R`.

**Interfaces:**
- Produces:
  - `lineNumbers(...)` gains `set_se_m: number|null`: `l.set.se_m` when it's a number, else null.
  - `broomWords(v_m, turn) -> string`: "On the broom" or "2 ft 4 in wide", the same text the row
    shows.
  - `aimLines(shot, doc) -> null | { broomYp, slide, release, final }`.
    - Each line is `null | { from: {yp, dx}, to: {yp, dx} }`, in metres, in `aimFrame`'s frame (yp
      past the throwing tee, dx + right off the rock's hack-to-broom line).
    - `to` is `{ yp: broomYp, dx: <that line's miss_m> }`.
    - `from`:
      - slide: the path's dx interpolated at `yp = SLIDE_FROM_PAST = -2.7435`;
      - release: the release point;
      - final: `{ yp: HOG_PAST, dx: off(l.at_hog.x) }`.
    - When the path or point a `from` needs is missing, it's `{ yp, dx: 0 }`.
    - A line is null when its number in `lineNumbers` is null.
    - The whole result is null without a broom or a hack to aim from.
  - Rows from `playerRocks` gain `lines`.
  - Rows from `framed` (mirrored) also flip `nums.slide_m`, `nums.release_m`, and every `dx` in
    `lines`.

- [ ] **Step 1: Write the failing tests** in `tests/test_rock_lines_js.py`:

```python
def test_set_se_m_is_passed_through():
    # shot with line.set {m: -0.1083, se_m: 0.1627, shown: False}; slide/release as in the timeline sample
    assert js(f"L.lineNumbers({SHOT}, {DOC}).set_se_m") == pytest.approx(0.1627)
    assert js(f"L.lineNumbers({SHOT_NO_SE}, {DOC}).set_se_m") is None

def test_broom_words_match_the_row():
    assert js("L.broomWords(-0.7, 'right')") == "2 ft 4 in wide"
    assert js("L.broomWords(0.04, 'right')") == "On the broom"

def test_aim_lines_end_at_their_misses():
    got = js(f"D.aimLines({SHOT}, {DOC})")
    n = js(f"L.lineNumbers({SHOT}, {DOC})")
    for k, m in (("slide", "slide_m"), ("release", "release_m"), ("final", "miss_m")):
        if n[m] is None: assert got[k] is None; continue
        assert got[k]["to"]["dx"] == pytest.approx(n[m]) and got[k]["to"]["yp"] == pytest.approx(got["broomYp"])
    assert got["slide"]["from"]["yp"] == pytest.approx(-2.7435)
    assert got["final"]["from"]["yp"] == pytest.approx(6.401)

def test_framed_flips_all_three_lines():
    # two rows in an in-turn group, one curling the other way; via M.shotGroups
    g = js(f"M.shotGroups({ROWS}).find(g => g.id === 'Draw-in-turn')")
    m = next(r for r in g["drawn"] if r.get("mirrored"))
    raw = next(r for r in g["rows"] if r["key"] == m["key"])
    assert m["nums"]["slide_m"] == -raw["nums"]["slide_m"] and m["nums"]["release_m"] == -raw["nums"]["release_m"]
    assert m["lines"]["slide"]["from"]["dx"] == -raw["lines"]["slide"]["from"]["dx"]
```

  Build `SHOT` and `DOC` as the smallest schema-10 shot that `lineNumbers` and `aimFrame` read. Take
  its `line` from a stored timeline:
  - `slide.at_broom.miss_m` 0.5881, `shown: true`;
  - `release_line.at_broom.miss_m` 0.4798, `shown: true`;
  - `set {m: -0.1083, se_m: 0.1627, shown: false}`;
  - `release [1.57, 32.52, 0.128]`;
  - `at_broom.miss_m` 0.3261, `at_hog.x` 0.3564;
  - a `target_broom` and a hack.

  `ROWS` uses the `_row` shape from `tests/test_viewer_js.py:5903`, plus `nums.slide_m`,
  `nums.release_m` and `lines`.

- [ ] **Step 2: Run them to see them fail**

  Run: `.venv/bin/python -m pytest -p no:cacheprovider tests/test_rock_lines_js.py`
  Expected: FAIL. `broomWords` and `aimLines` aren't exported, and `set_se_m` is undefined.

- [ ] **Step 3: Implement.**
  - `lineNumbers`: add `set_se_m: null` to `out`, then set it from `l.set?.se_m` beside `set_shown`.
  - `broomWords`: export the existing `atBroom`, renamed.
  - `aimLines`: reuse `aimFrame`'s `off(x, yp)`; lift it to a module-level
    `offAim(shot, x, yp)`. Interpolate the slide's start linearly between the two path points that
    straddle -2.7435.
  - `framed`: flip `slide_m` and `release_m` with the same `flip` it uses for `miss_m`, and every
    `from`/`to` `dx` in `lines`.

- [ ] **Step 4: Run the new file, then the existing classes that cover these functions**

  Run: `.venv/bin/python -m pytest -p no:cacheprovider tests/test_rock_lines_js.py`
  Then: `.venv/bin/python -m pytest -p no:cacheprovider tests/test_viewer_js.py -k "PlayerRocks or ShotGroups or MissScatter or Delivery"`
  Then: `.venv/bin/python -m pytest -p no:cacheprovider tests/test_practice_js.py`
  Expected: all pass, each with exit code 0. The repo's config hides the summary line, so check the
  exit code.

- [ ] **Step 5: Commit**

```bash
git add frontend/core/line.mjs frontend/core/delivery.mjs frontend/core/myshots.mjs tests/test_rock_lines_js.py
git commit -m "shots: each rock carries its three lines in the aim frame, and the set's error"
```

### Task 2: The rock's words, the spread, stepping and the hash

**Files:**
- Create: `frontend/core/rocklines.mjs`
- Test: `tests/test_rock_lines_js.py`

**Interfaces:**
- Consumes: `broomWords`, `narrowOf`, `feetInches` and `ON_M` from `line.mjs`. Rows (and their
  `drawn` framed twins) from Task 1.
- Produces:
  - `drawable(row) -> boolean`: numbers for `nums.slide_m`, `nums.release_m` and `nums.miss_m`, and
    `row.turn` is `"right"` or `"left"`.
  - `rockWords(row, { yours = true } = {}) -> { title, sub, sentence, three, steps, faintSet }`.
    - `sentence` is `[{ text, line? }]`, where `line` is `"slide" | "release" | "final"` for an
      underlined figure.
    - `three` is `[{ key, label, value, sub }]`.
    - `steps` is `[{ key, label, words }]`.
    - `faintSet` is `!row.nums.set_shown`.
  - `groupNoun(group) -> string`, for example "in-turn draws & guards": the turn name, then the
    group's plural, both lower case.
  - `turnSpread(drawnRows, row, which, { yours = true } = {}) -> { n, median_m, sd_m, wider, words }`.
    `which` is `"final" | "release" | "slide"`, reading `miss_m`, `release_m` or `slide_m`.
  - `stepKey(keys, key, d) -> string`: the next key, wrapping around.
  - `findRock(groups, key) -> { groupId, key } | null`: only a drawable row counts.
  - `rockHash(key) -> string`: `"#rock=" + encodeURIComponent(key)`.
  - `rockFromHash(hash) -> string | null`.
  - `sideSwipe(dx, dy) -> -1 | 0 | 1`. It's 1 (next) when `dx < -50` and `|dx| > 2·|dy|`, and -1 for
    the mirror case.

**Fixed copy.** In these lines:
- `si(v)` is 0 when `|v| <= ON_M`, else `Math.round(narrowOf(v, turn) / IN)`;
- `hand = si(release_m) - si(slide_m)` and `curl = si(miss_m) - si(release_m)`;
- `mv(d)` is `"nothing"` when `d === 0`, else `` `${feetInches(|d|·IN)} ${d > 0 ? "narrower" : "wider"}` ``;
- `fig(v)` is `broomWords(v, turn)` with a lower-case first letter;
- `err` is `feetInches(round(2·set_se_m/IN)·IN)`, or null when `set_se_m` isn't a number.

- `title`: `` `End ${row.end} · Rock ${row.number}` ``
- `sub`: `` `${row.game} · ${row.typeName}, ${row.turnName}` ``
- **The sentence:**
  1. `"The slide was aimed "`, then `fig(slide)` [slide], then `". "`.
  2. A shown set: `` `${yours ? "Your release" : "The release"} moved it ${mv(hand)}` ``, then
     `` ` (± ${err})` `` when `err` exists, then `", closer to the broom"` if
     `|si(rl)| < |si(sl)| - 2`, or `", further from the broom"` if `|si(rl)| > |si(sl)| + 2`, then
     `", to "`, then `fig(release)` [release], then `". "`.
  3. A set not shown: `"The release read "`, then `fig(release)` [release], then
     `", too close to the slide's to tell apart"`, then `` ` (the cameras' error here is ± ${err})` ``
     when `err` exists, then `". "`.
  4. `"Past the hog it read "`, then `fig(final)` [final], then
     `` `: the early curl moved it ${mv(curl)}.` ``
- **`three`:**
  - `{slide, "Slide", broomWords(slide), yours ? "where you aimed" : "where they aimed"}`
  - `{release, "Release", broomWords(release), shown ? `hand ${mv(hand)} ± ${err}` : `within ± ${err} of the slide`}`.
    With no `err`: `` `hand ${mv(hand)}` `` or `"can't tell from the slide"`.
  - `{final, "Final", broomWords(final), `curl ${mv(curl)}`}`
- **`steps`:**
  - `{slide, "Slide", `aimed ${fig(slide)}`}`
  - `{release, "Set", shown ? `hand: ${mv(hand)} ± ${err}` : `hand: within ± ${err}, can't tell`}`.
    With no `err`, leave out `± …` or `within ± …, ` respectively.
  - `{final, "After release", `curl: ${mv(curl)}`}`
- **`turnSpread.words`:**
  - With `n >= 3`:
    `` `${yours ? "Your" : "Their"} ${which} line on ${noun} sits ${fig(median)} in the middle, two-thirds within ± ${feetInches(sd)}. This rock's: ${fig(this)}. ${wider} of ${yours ? "your" : "their"} ${n} were wider.` ``
    - `wider` counts rows whose `si` is less than this rock's (wider in the turn's frame).
    - `sd` is the sample standard deviation (n − 1).
  - With `n < 3`: `"Too few rocks with this line to show a spread."`

- [ ] **Step 1: Write the failing tests.** Use rows built with the Task 1 helpers, in a right-turning
  group.

```python
def test_words_for_a_shown_set():      # slide -1.372 m wide (4 ft 6 in), release -0.711, final -0.279, set_shown, set_se_m 0.0889
    w = js(f"R.rockWords({ROW_SHOWN})")
    assert "".join(s["text"] for s in w["sentence"]) == (
        "The slide was aimed 4 ft 6 in wide. Your release moved it 2 ft 2 in narrower (± 7 in), "
        "closer to the broom, to 2 ft 4 in wide. Past the hog it read 11 in wide: the early curl moved it 1 ft 5 in narrower.")
    assert [s.get("line") for s in w["sentence"] if s.get("line")] == ["slide", "release", "final"]
    assert [t["sub"] for t in w["three"]] == ["where you aimed", "hand 2 ft 2 in narrower ± 7 in", "curl 1 ft 5 in narrower"]

def test_words_for_a_set_not_shown():   # slide 14 in wide, release 9 in wide, final 4 in wide, set_se_m 0.0889, not shown
    w = js(f"R.rockWords({ROW_UNSHOWN})")
    assert "too close to the slide's to tell apart (the cameras' error here is ± 7 in). " in "".join(s["text"] for s in w["sentence"])
    assert w["steps"][1]["words"] == "hand: within ± 7 in, can't tell" and w["faintSet"] is True

def test_the_amounts_add_up_from_the_shown_figures(): ...   # for 50 random (sl, rl, fi): si(sl) + hand == si(rl) and si(rl) + curl == si(fi)
def test_on_the_broom_counts_as_zero(): ...                 # slide 0.04 m -> "on the broom"; hand is si(rl) - 0
def test_no_error_figure(): ...                             # set_se_m None: no "±", no "NaN", "too close to the slide's to tell apart. "
def test_a_teammates_words(): ...                           # yours=False: "The release moved it", "where they aimed", spread starts "Their"
def test_words_survive_framing(): ...                       # rockWords(raw) == rockWords(framed twin)
def test_turn_spread(): ...                                 # 5 rows: n, median, sd, wider and words exact; 2 rows -> "Too few..."
def test_step_key_wraps(): ...                              # stepKey(["a","b","c"], "c", 1) == "a"; ("a", -1) == "c"
def test_find_rock(): ...                                   # drawable key -> {groupId, key}; undrawable or absent -> None
def test_hash_round_trip(): ...                             # rockFromHash(rockHash("s_x.2.13")) == "s_x.2.13"; "#e=1&s=2" -> None
def test_side_swipe(): ...                                  # (-60, 10) -> 1; (60, 10) -> -1; (-60, 40) -> 0; (-40, 0) -> 0
```

- [ ] **Step 2: Run them to see them fail.**
  `.venv/bin/python -m pytest -p no:cacheprovider tests/test_rock_lines_js.py`
  Expected: FAIL, because `rocklines.mjs` doesn't exist yet.
- [ ] **Step 3: Implement `frontend/core/rocklines.mjs`** with the interfaces and copy above.
- [ ] **Step 4: Run the file until it passes** (exit code 0).
- [ ] **Step 5: Commit**

```bash
git add frontend/core/rocklines.mjs tests/test_rock_lines_js.py
git commit -m "shots: a rock's three lines in words, its turn's spread, stepping and the hash"
```

### Task 3: The geometry: from above, step by step, and placing a rock on today's charts

**Files:**
- Modify: `frontend/core/rocklines.mjs`
- Modify: `frontend/core/myshots.mjs`, `missScatter` (around line 355): add a `key` parameter and a
  `place` output.
- Modify: `frontend/core/delivery.mjs`, `deliveryOverlay` (around line 325): add a `place` output.
- Test: `tests/test_rock_lines_js.py`, plus the existing `TestMissScatter` in `tests/test_viewer_js.py`
  must still pass.

**Interfaces:**
- Consumes: `row.lines`, `row.path` (Task 1), and `rockWords(row).steps` (Task 2).
- Produces:
  - `ICE = { w: 358, h: 300 }` and `STEPS = { w: 358, h: 220 }`: fixed viewBoxes, so the drawing
    never sizes its box.
  - `iceGeometry(row, box = ICE)` returns:
    - `stretch`;
    - `rungs: [{label, y}]` for hack, tee, hog and far hog;
    - `aim: {x1, y1, x2, y2}` and `broom: {x, y}`;
    - `path: string | null`;
    - `lines: [{key, x1, y1, x2, y2}]`;
    - `release: {x, y} | null`;
    - `labels: [{key, text, x, y}]`, with `key` one of `"slide" | "release" | "final" | "broom"`;
    - `sides: [leftWord, rightWord]`;
    - `caption`.
  - `stepsGeometry(row, box = STEPS)` returns:
    - `ticks: [{x, label}]`;
    - `bars: [{key, x1, x2, y, end, faint, label, words, anchor, tx}]`;
    - `band: {x1, x2, y} | null` (± err around the release end of the set bar);
    - `sides`.
  - `missScatter(rows, turn, box = SCATTERBOX, key = "miss_m")` reads `r.nums[key]` and returns as
    now, plus `place(m, split) -> {x, y, clipped}`.
  - `deliveryOverlay(paths, turn, box)` returns as now, plus `place(dx, yp) -> {x, y}` (not clamped;
    the component clips to `plot`).
  - `lineGlyph(row) -> { w: 46, h: 14, c, x1, x2, dots: [{key, x}] }`, for the Lines button. It's in
    the thrower's frame at 0.55 px per inch, clamped to [4, 42].

**Pinned values (`iceGeometry`):**
- Along runs from yp -3.8 at the bottom (`h - 14`) to `lines.broomYp` at the top (y 50).
- Across is `(w/2 - 18) / reach` px per metre, where `reach = max(12·IN, |every line dx|, |every path dx|)`.
- `stretch = round(acrossPxPerM / alongPxPerM)`.
- Labels sit at `broom.y - 12`, at least 46 px apart and within [24, w - 24].
- `sides` comes from `sideNames(row.turn)`.
- `caption` is
  `` `From above, as you see it from the hack: hack at the foot, broom at the top. Across is stretched ${stretch}×${path ? " so the lines show apart. Grey is the rock's tracked path." : " so the lines show apart."}` ``

- [ ] **Step 1: Write the failing tests:**

```python
def test_ice_lines_end_on_the_broom_row(): ...   # each line's y2 == broom.y and x2 == cx + to.dx * k; stretch matches
def test_ice_labels_never_touch(): ...           # three line ends within 10 px of each other: sorted label xs >= 46 apart, all in [24, 334]
def test_ice_without_a_path(): ...               # row.path None: path is None, lines start at dx 0, caption without "Grey", no NaN in JSON
def test_ice_sides_follow_the_turn(): ...        # turn "left" -> sides ["narrow", "wide"]
def test_steps_bars_chain(): ...                 # slide bar 0->sl, set sl->rl, after rl->fi; faint matches faintSet; band spans rl ± 2·se
def test_scatter_by_key_and_place(): ...         # missScatter(rows, 'right', undefined, 'slide_m') plots slide; place(p.m, p.split) == the point
def test_place_clamps(): ...                     # place(3.0, 14) on a 6 ft chart: x on the edge, clipped True
def test_overlay_place(): ...                    # place(0, from) == (aim.x1, aim.y1)
def test_line_glyph(): ...                       # three dots in order of the thrower's frame, all within [4, 42]
```

- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.** Use the mockup's drawing code as the reference for `drawIce` and
  `drawSteps` (in the artifact source). Make the shapes pure: no DOM, no `css()`.
- [ ] **Step 4: Run the tests.**
  `tests/test_rock_lines_js.py`, then `tests/test_viewer_js.py -k "MissScatter or Delivery"`. Each
  should exit 0.
- [ ] **Step 5: Commit**

```bash
git add frontend/core/rocklines.mjs frontend/core/myshots.mjs frontend/core/delivery.mjs tests/test_rock_lines_js.py
git commit -m "shots: geometry for a rock's three lines, and placing one rock on the turn's charts"
```

### Task 4: The turn charts take a selected rock and share a switch

**Files:**
- Modify: `frontend/site/ShotCharts.jsx`
- Modify: `frontend/site/Shots.jsx`, `Group` (around line 291) and `Shots` (state).
- Modify: `src/curling_score/service/static/site.css`, near `.shotgrp-charts` (around line 565).
- Test: `tests/test_viewer_js.py`, class `TestTheShotsPage`.

**Interfaces:**
- Consumes: `missScatter(..., key).place` and `deliveryOverlay(...).place` (Task 3).
- Produces:
  - `MissScatter({ rows, turn, which = "miss_m", sel = null })`. `sel` is a drawn row.
    - With `sel`, the other dots are drawn at opacity 0.28.
    - `sel` itself is three dots (slide, release, final), r 6, filled with `--l-*`, on its split's
      row, joined by a 1.5 px ink line (dashed from release to final).
    - The dot for `which` is r 7.5 with an ink ring.
    - With `sel === null`, the chart is exactly as today.
  - `DeliveryOverlay({ rows, turn, sel = null })`.
    - With `sel`, the other paths are drawn at opacity 0.18, and `sel`'s path is ink at 3 px.
    - Its release is a `--l-release` dot, r 5.
    - Its three `lines` are 2 px rays, clipped to the plot.
  - `ChartSwitch({ value, onChange, options: [[value, label]], label })`: a button pair with
    `aria-pressed`, at least 44 px tall.
  - In `Shots`: `const [chartShow, setChartShow] = useState("dots")`, passed to every `Group`.
- **Group:**
  - `<ChartSwitch value={chartShow} options={[["dots","At the broom"],["lines","Deliveries"]]} label="Chart" />`
    goes above `<div className="shotgrp-charts" data-show={chartShow}>`.
  - CSS under 700 px hides the child not chosen: `[data-show="dots"] > :nth-child(2)` and
    `[data-show="lines"] > :nth-child(1)`.
  - CSS from 700 px hides `.shotgrp .chart-switch`.

- [ ] **Step 1: Write the failing source tests** in `TestTheShotsPage`:

```python
def test_the_group_charts_share_a_switch(self):
    page = self.src("frontend/site/Shots.jsx")
    assert 'data-show={chartShow}' in page and '["lines", "Deliveries"]' in page
    css = self.src("src/curling_score/service/static/site.css")
    assert '.shotgrp-charts[data-show="dots"] > :nth-child(2) { display:none; }' in css
    assert "@media (min-width: 700px)" in css and ".shotgrp .chart-switch { display:none; }" in css

def test_the_charts_take_a_selected_rock(self):
    charts = self.src("frontend/site/ShotCharts.jsx")
    assert "export function MissScatter({ rows, turn, which = \"miss_m\", sel = null })" in charts
    assert "export function DeliveryOverlay({ rows, turn, sel = null })" in charts
```

  Also add `"frontend/site/RockLines.jsx"` to `test_the_page_does_no_arithmetic_of_its_own`'s list.
  It passes vacuously until Task 5 creates the file, so guard it with `if (self.ROOT / rel).exists()`
  for now. Task 5 removes the guard.
- [ ] **Step 2: Run** `tests/test_viewer_js.py -k TheShotsPage`. Expected: FAIL.
- [ ] **Step 3: Implement.** Add the CSS tokens from Global Constraints to `#shots` and its dark
  block.
- [ ] **Step 4: Run** `tests/test_viewer_js.py -k "TheShotsPage or MissScatter or Delivery"`.
  Expected: exit 0.
- [ ] **Step 5: Commit**

```bash
git add frontend/site/ShotCharts.jsx frontend/site/Shots.jsx src/curling_score/service/static/site.css tests/test_viewer_js.py
git commit -m "shots: the turn charts can mark one rock, and share an At the broom / Deliveries switch on a phone"
```

### Task 5: The rock view, the Lines button and the hash

**Files:**
- Create: `frontend/site/RockLines.jsx`
- Modify: `frontend/site/Shots.jsx`: `RockTable` (around line 239) and `Shots`.
- Modify: `src/curling_score/service/static/site.css`: the `.rockview` rules and a `.lines` button
  in `td.actions`.
- Test: `tests/test_viewer_js.py`, class `TestTheShotsPage`.

**Interfaces:**
- Consumes: everything from Tasks 2–4, `rockClip` (`myshots.mjs`), `ClipPlayer` (`site/clip.jsx`)
  and `reportUrl` (`runtime/plays.mjs`).
- Produces:
  - `RockView({ group, rowKey, onStep, onClose, clips, player })`.
    - `group` is the `shotGroups` entry. The view draws from `group.drawn` (framed) and takes the
      list order from `group.rows`, filtered by `drawable`.
    - `yours` is `!player`.
  - `LinesButton({ row, onOpen })`: `lineGlyph(row)` as an SVG, then the word "Lines".
  - `RockTable` gains `onLines(rowKey)`. The button shows only when `drawable(row)`, before ▶ Clip.
  - In `Shots`: `const [openRock, setOpenRock] = useState(null)`, holding `{ groupId, key }`.

**Behaviour:**

- **The view, top to bottom:**
  1. The bar: `‹ My shots` (close), then `‹ {i+1} of {n} ›`.
  2. `h2` is the title; `p.sub` is the sub-line.
  3. The sentence. Each `line` segment is a `<span className={`k ${line}`}>`, underlined in
     `--l-{line}`.
  4. The three numbers are buttons with `aria-pressed`. Tapping one sets `hi`, which fades the other
     lines to 0.18; tapping it again clears it.
  5. Under 640 px, a `ChartSwitch` with `[["ice","From above"],["steps","Step by step"]]`. From
     640 px both panels show side by side and the switch hides.
  6. The panel caption.
  7. `▶ Clip` (when `rockClip(row, clips[row.sourceId])`; it toggles a `ClipPlayer` under the panels)
     and `Watch ↗` (`row.href`), pinned to the foot under 640 px.
  8. `<section>` with an `h3` reading `` `Among ${yours ? "your" : "their"} ${groupNoun(group)}` ``.
     Under it:
     - `ChartSwitch [["dots","At the broom"],["lines","Deliveries"]]`;
     - `ChartSwitch [["final","Final"],["release","Release"],["slide","Slide"]]`, hidden on
       Deliveries;
     - `turnSpread(...).words`, on At the broom only;
     - `MissScatter which={...} sel={drawnRow}` or `DeliveryOverlay sel={drawnRow}`.
- **Open, step and close:**
  - Lines sets `openRock` and `history.pushState(null, "", rockHash(key))`.
  - A step (‹ ›, `sideSwipe` on the view's body via `pointerdown`/`pointerup`, or ←/→) calls
    `stepKey` and `history.replaceState`.
  - Close (‹ My shots or Esc) calls `history.back()` when this page pushed the entry, else
    `replaceState` without the hash.
  - `popstate` and `hashchange` re-read `rockFromHash(location.hash)`.
  - Once groups exist, an initial `#rock=` opens the rock via `findRock(groups, key)`.
  - When `findRock` returns null for the open key after `groups` changes, the view closes.
- **Focus:** opening moves focus to the close button; closing returns it to the Lines button that
  opened it. While open, the page behind is `inert`.

- [ ] **Step 1: Write the failing source tests:**

```python
def test_the_rock_view_uses_core_for_every_word(self):
    view = self.src("frontend/site/RockLines.jsx")
    for name in ("rockWords(", "iceGeometry(", "stepsGeometry(", "turnSpread(", "groupNoun(", "sideSwipe(", "stepKey("):
        assert name in view

def test_the_rock_opens_and_closes_through_the_hash(self):
    page = self.src("frontend/site/Shots.jsx")
    assert 'history.pushState(null, "", rockHash(' in page and "history.replaceState(" in page
    assert "rockFromHash(location.hash)" in page and 'addEventListener("popstate"' in page
    assert "findRock(groups, " in page

def test_only_drawable_rocks_get_lines(self):
    page = self.src("frontend/site/Shots.jsx")
    assert "{drawable(r) && <LinesButton row={r} onOpen={onLines} />}" in page
```

  Remove the Task 4 guard in `test_the_page_does_no_arithmetic_of_its_own`.
- [ ] **Step 2: Run** `tests/test_viewer_js.py -k TheShotsPage`. Expected: FAIL.
- [ ] **Step 3: Implement** `RockLines.jsx`, the `Shots.jsx` wiring and the CSS:
  - `.rockview` is fixed at `inset:0` under 640 px, padded by the safe-area insets.
  - From 640 px it's a centred panel, `max-width:880px`, with a `rgba(0,0,0,.4)` backdrop and two
    panel columns.
  - The step animation is `@keyframes` (translateX 24 px, 0.18 s), off under
    `prefers-reduced-motion`.
- [ ] **Step 4: Run** `tests/test_viewer_js.py -k TheShotsPage`, then `tests/test_rock_lines_js.py`.
  Expected: exit 0.
- [ ] **Step 5: Commit**

```bash
git add frontend/site/RockLines.jsx frontend/site/Shots.jsx src/curling_score/service/static/site.css tests/test_viewer_js.py
git commit -m "shots: a Lines button opens one rock's slide, release and final, among its turn"
```

### Task 6: Build, check it on a phone and a desktop, and commit the bundle

**Files:**
- Modify (generated): `src/curling_score/service/static/site.js`, `frontend/.buildstamp.json`

- [ ] **Step 1: Build.** `cd frontend && npm run build`. Expected: eslint is clean and the build
  writes `site.js`.
- [ ] **Step 2: Bundle test.** `.venv/bin/python -m pytest -p no:cacheprovider tests/test_frontend_build.py`.
  Expected: exit 0.
- [ ] **Step 3: Phone check** at 390×844 with touch (memory: headless-phone-check). Use
  `scripts/cdp.mjs` with `Emulation.setDeviceMetricsOverride` (`mobile: true`) and
  `Emulation.setTouchEmulationEnabled`. Serve /shots with signed-in rows, using the fake Firebase SDK
  (memory: signed-in-browser-check), on the user's own plays, or on a fixture of schema-10 games.
  Check, with a screenshot of each:
  - each group shows one chart and the switch flips it;
  - Lines opens the view, and the first 844 px hold the title, the sentence, the three numbers and
    the From above panel;
  - a touch swipe of dx -80 steps to "2 of n";
  - Back closes the view, and reloading with the hash reopens it;
  - Deliveries under the rock draws the rock in black;
  - `document.documentElement.scrollWidth <= 390` throughout.
- [ ] **Step 4: Desktop check** at 1280×900:
  - the panel opens with both views side by side;
  - ← and → step, and Esc closes and returns focus to the Lines button;
  - the two group charts sit side by side with no switch.
- [ ] **Step 5: Commit the bundle**

```bash
git add src/curling_score/service/static/site.js frontend/.buildstamp.json
git commit -m "shots: build the rock view"
```
