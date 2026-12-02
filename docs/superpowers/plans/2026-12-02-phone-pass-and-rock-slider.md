# Phone Pass and Rock Slider Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On `/hits/try`, a "how much rock" slider with ‹ › steps sets the strike point in 1 % steps on any screen. On a phone, a swipe on the sheet scrolls the page, and Throw sits in a bar pinned to the bottom.

**Architecture:**
- Three pure helpers in core/hitsim-ui.mjs convert between the strike point (`impactAngle`) and a signed rock value, and turn the strike point with the line when the weight, turn or spin changes. Unit tests cover them through node.
- HitSim.jsx gets a `RockSlider` and, on a phone, a pinned `PhoneBar`.
- HitSimSheet.jsx lets bare-ice swipes scroll (`touch-action: pan-y pinch-zoom`). A native non-passive `touchstart` cancels the scroll only for a press that starts on something it grabs.

**Tech Stack:** plain ES modules (frontend/core), React 19 JSX (frontend/site), esbuild bundles, pytest driving node, headless Chrome over scripts/cdp.mjs.

**Spec:** docs/superpowers/specs/2026-12-02-phone-pass-and-rock-slider-design.md (mockup A: https://claude.ai/artifact/4CG5oBub3ge4SReQUBfMkE)

## Global Constraints

- Never push, merge or deploy.
- Never run the whole test suite (this box OOMs). Run only named test files, one per process:
  `/home/tcuser/src/curling_score/.venv/bin/python -m pytest <file> -p no:warnings -p no:cacheprovider`
- Rebuild the bundles (`cd frontend && npm run build`: eslint, then build.mjs) and commit them with any change to bundled source. tests/test_frontend_build.py checks the stamp.
- Stage only the files this plan changes (other sessions commit in the shared checkout).
- Slider range: −99 … 99 in steps of 1. 100 − |value| is the rock %, and a negative value strikes the target's left side. ‹ and › move it by 1. Tick labels: `thin · left`, `full`, `right · thin`.
- Prompt strings, exactly:
  - `How much rock: ${pct}%, on its ${side} side.`, or `How much rock: 100% (full).` when the value is 0;
  - then `Tap around the target for a rough pick, then fine-tune with ‹ ›.`, or the existing blocked sentence `Another stone is in the way (ringed): thrown, it hits that stone first.`
- A weight, turn or spin change keeps the rock value. The strike point turns with the line.
- Phone = PHONE_QUERY, as now. Mouse behaviour on the sheet is unchanged. Draws, the engine, the fits and the checks are unchanged.

## Review Focus

1. A tap on bare ice on a phone still places a stone (or moves the draw target). The scroll handling must not eat taps.
2. A press on a stone, or on the draw target in draw mode, that then moves up or down drags the thing and never scrolls. A press on bare ice that moves up or down scrolls and never edits.
3. During a replay the whole sheet scrolls like any page (no `preventDefault`), and two-finger pinch is never cancelled.
4. A strike point on the far side ("can't reach that side") shows the slider at full. One ‹ or › press from there gives a reachable point next to full.
5. A hit opened from a game ("Try this shot") keeps its played strike point on open. Changing the weight keeps its rock % and side.

---

### Task 1: Rock ↔ strike-point helpers

**Files:**
- Modify: `frontend/core/hitsim-ui.mjs` (new exports, near the top with the other page helpers)
- Test: `tests/test_hitsim_js.py` (a new block after the `UI` tests)

**Interfaces:**
- Produces, all in `frontend/core/hitsim-ui.mjs`; `line` is `{split, turn, rpm}`:
  - `AIM_MAX = 99`.
  - `lineAngle(line, P) -> number`: radians, the direction the thrown stone travels at contact. With `h = headingAt(split, spinAt(turn, rpm, P), P)` it is `Math.atan2(-Math.cos(h), Math.sin(h))`, the same velocity direction `planThrow` uses.
  - `aimOf({impactAngle, split, turn, rpm}, P) -> {value, pct, side} | null`:
    - `c` = `impactAngle − π − lineAngle` wrapped to (−π, π];
    - `null` when `Math.cos(c) <= 0` (the far side);
    - `k = Math.round(100 * |sin c|)`, `value = c > 0 ? -k : k`, `pct = 100 - k`;
    - `side` is `"left"`, `"right"` or `null` (when `value === 0`).
  - `impactFor(value, line, P) -> number`: `lineAngle + π − sign(value) · asin(|value| / 100)`.
  - `keepCut(impactAngle, from, to, P) -> number`: `impactAngle + lineAngle(to, P) − lineAngle(from, P)`.

- [ ] **Step 1: Write the failing tests** (run through `run_js(UI, …)`, P = `SEED`):
  - `test_aim_round_trips_every_step`: for lines `{9.5,'in',10}`, `{7.5,'out',10}`, `{12.5,'in',0}` and every value −99…99, `aimOf({impactAngle: impactFor(v, line, SEED), ...line}, SEED).value === v`. Assert the mismatch count is 0.
  - `test_aim_agrees_with_plan_throw`: target `{id:'T', color:'yellow', x:0.2, y:0.3}`, line `{9.5,'in',10}`. For v in `[-99,-50,-26,-1,0,1,26,50,99]`, `planThrow` at `impactFor(v)` is valid and `Math.round(rockCovered*100) === 100 - |v|`.
  - `test_aim_sides`:
    - `impactFor(-40)` puts the contact left of the target's centre (`Math.cos(angle) < 0`), and `impactFor(40)` right;
    - `aimOf` gives side `"left"` for −40, `"right"` for 40, and `{value:0, pct:100, side:null}` for 0;
    - `AIM_MAX === 99`.
  - `test_aim_of_the_far_side_is_null`: `aimOf({impactAngle: -Math.PI/2, ...line}, SEED) === null`.
  - `test_keep_cut_keeps_rock_and_side`: from `{9.5,'in',10}` to `{12.5,'out',15}`, for v in `[-80,-26,0,26,80]`, `aimOf({impactAngle: keepCut(impactFor(v, from), from, to, SEED), ...to}, SEED).value === v`. Also, for v = −26 the angle moved by more than 0.01 rad (in-turn to out-turn flips the heading).

- [ ] **Step 2: Run them and watch them fail**
  Run: `…/python -m pytest tests/test_hitsim_js.py -k "aim or keep_cut" -p no:warnings -p no:cacheprovider`
  Expected: 5 FAIL (the exports don't exist: `impactFor is not defined`).

- [ ] **Step 3: Implement the four exports and `AIM_MAX`** in hitsim-ui.mjs, importing `headingAt` and `spinAt` from `./hitsim-throw.mjs`. Add a comment saying what the value means (left negative, 100 − |value| = rock %), and that the far side returns null.

- [ ] **Step 4: Run them and watch them pass**, then the whole file.
  Run: the Step 2 command, then `…/python -m pytest tests/test_hitsim_js.py -p no:warnings -p no:cacheprovider`
  Expected: 5 passed; then 89 passed.

- [ ] **Step 5: Commit** `frontend/core/hitsim-ui.mjs tests/test_hitsim_js.py`: "hitsim: rock value <-> strike point helpers". No rebuild yet: nothing imports them.

### Task 2: The rock slider and the side in the prompt

**Files:**
- Modify: `frontend/site/HitSim.jsx`:
  - a new `RockSlider` beside `Weight`;
  - `Prompt`;
  - the split, turn and rpm setters, and the draw `aim`;
  - the left column's layout.
- Rebuilt: `src/curling_score/service/static/site.js`, `frontend/.buildstamp.json`
- Browser check: `/tmp/claude-1000/-home-tcuser-src-curling-score/193f4057-9246-416a-a989-04881f4b6071/scratchpad/try-check/aim.mjs` (new, scratch; modelled on `hog.mjs` there)

**Interfaces:**
- Consumes: Task 1's `AIM_MAX`, `aimOf`, `impactFor`, `keepCut`.
- Produces:
  - `RockSlider({value, disabled, onChange})`: ‹ button, `<input type=range id="hs-rock">`, › button, tick labels. Each button is 44×40 px. Its `aria-valuetext` reads `74% of the rock, on its left side` (or `full`). Task 3 puts it in the phone bar.
  - `setLine(patch)` in `Simulator`: `patch` ⊂ `{split, turn, rpm}`. It updates them and turns `impactAngle` with `keepCut`.

- [ ] **Step 1: Write the browser check `aim.mjs` (desktop part).** It takes the same arguments as `hog.mjs`: `CDP_PORT=… node aim.mjs <base> <screens> desktop`. It opens `#shot=` with a yellow on the tee as the target (impact π/2, 9.5 s, in-turn 10 rpm) and checks:
  - the prompt matches `/^How much rock: \d+%(, on its (left|right) side| \(full\))\. Tap around the target for a rough pick, then fine-tune with ‹ ›\.$/`;
  - `#hs-rock` exists and isn't disabled;
  - three › clicks raise `#hs-rock`'s value by 3, and the prompt's % follows (`100 − |value|`);
  - focusing `#hs-rock` and pressing ArrowLeft twice lowers it by 2;
  - a click on the sheet just left of the target (within the tap ring) gives a negative value and `on its left side`;
  - clicking Out-turn ↺ leaves the value and the prompt's % and side unchanged;
  - Throw still plays to "Left play: …";
  - there are no console errors.

  Screenshots go to `/home/tcuser/curling-work/hitsim/screens/aim-desktop-*.png`.
- [ ] **Step 2: Run it against the current build and watch it fail.** Headless Chrome on a free CDP port, the app on http://127.0.0.1:8790 (task bopl6jjuk serves the worktree).
  Expected: FAIL on the prompt pattern and on `#hs-rock` missing.
- [ ] **Step 3: Implement.**
  - `aim = aimOf({impactAngle, split, turn, rpm}, PARAMS)` (null with no target).
  - Slider value: `aim ? Math.max(-AIM_MAX, Math.min(AIM_MAX, aim.value)) : 0`. Its `onChange(v)` → `setImpactAngle(impactFor(v, {split, turn, rpm}, PARAMS))`.
  - ‹/› call `onChange(value ∓ 1)`, clamped to ±AIM_MAX.
  - The slider is disabled with no target, and hidden in draw mode.
  - `Prompt` takes `aim` and builds the strings from Global Constraints. The invalid prompts are unchanged.
  - Weight, the turn Toggle, the rpm input and the draw `aim` (it sets the split) go through `setLine`.
  - Desktop and phone (for now) place the slider between the prompt and the sheet's wrapper.
- [ ] **Step 4: Rebuild, then rerun the check.**
  Run: `cd frontend && npm run build`, then the Step 2 command.
  Expected: all ok, no console errors. Also run the scratch `hog.mjs` desktop check. Its `the clear prompt` regex (`/^How much rock: \d+%\. Tap around/`) is the only line expected to fail, because the wording changed. Update that regex to the new wording, rerun, and ledger it.
- [ ] **Step 5: Tests.** `tests/test_hitsim_js.py`, then `tests/test_frontend_build.py` (one process each). Expected: both green.
- [ ] **Step 6: Commit** `HitSim.jsx`, `site.js`, `.buildstamp.json`: "hitsim: a rock slider for fine aim; the prompt names the side".

### Task 3: The phone pass: swipes scroll, a pinned bar

**Files:**
- Modify: `frontend/site/HitSimSheet.jsx` (touch handling; a `maxHeight` prop)
- Modify: `frontend/site/HitSim.jsx` (the phone's top row, `PhoneBar`, the bar's height, the sheet's cap and scroll margin, a bottom spacer)
- Rebuilt: `site.js`, `.buildstamp.json`
- Browser check: `aim.mjs` (phone part)

**Interfaces:**
- Consumes: `RockSlider` and `aim` from Task 2.
- Produces: `HitSimSheet` prop `maxHeight` (a CSS length string, default `"85vh"`); `PhoneBar`, local to HitSim.jsx.

- [ ] **Step 1: Add the phone part to `aim.mjs`** (`… phone`: 390×844, `mobile: true`, touch emulation on, `Input.dispatchTouchEvent` gestures). Map sheet metres to screen points through the SVG's `getScreenCTM()`. It checks:
  1. Bare ice: a 200 px upward swipe starting at sheet (−1.6, 4.5) raises `scrollY` by at least 100, and the set-up is unchanged.
  2. A stone: a press on a placed stone, moved 60 px down, leaves `scrollY` unchanged and moves the stone.
  3. A tap: a tap on bare ice adds a stone.
  4. Draw mode: a drag that starts on the draw target moves it (its `data-mark` position changes) without scrolling.
  5. The pinned bar: a `[data-bar]` element sits on the bottom edge (`bottom` = `innerHeight` ± 1). It holds Throw and the slider, and › in it steps the value by 1.
  6. Throw from the bar:
     - just after, the sheet's bottom is at or above the bar's top;
     - during the replay the bar reads `Coming in from the hog line…`;
     - once it ends, the bar reads `Left play: …`;
     - during the replay, an upward swipe on the sheet scrolls the page.
  7. No console errors.

  Screenshots go to `aim-phone-*.png`. Also check desktop: there is no `[data-bar]`.
- [ ] **Step 2: Run it against Task 2's build and watch it fail.** Expected: FAIL on 1 (the page doesn't scroll), 4 and 5. 2 and 3 should already pass. If either fails, stop and debug before going on.
- [ ] **Step 3: Implement the sheet** (HitSimSheet.jsx).
  - `touchAction: result ? "auto" : "pan-y pinch-zoom"`.
  - One `grabs(p)` check, used by `onPointerDown`'s capture and by a native `touchstart` listener. The listener is added in a `useEffect` with `{passive: false}`, since React's own touch listeners are passive. It reads the latest props through a ref and calls `preventDefault()` only when `!result`, exactly one touch is down, and `grabs` is true.
  - `grabs(p)`: in draw mode, on the draw target (`R.stone + SLOP`); otherwise on a stone within `R.stone + SLOP`.
  - `maxHeight` replaces the fixed `85vh`.
  - Update the file's header comment: swipes from bare ice scroll the page.
- [ ] **Step 4: Implement the page** (HitSim.jsx, phone only).
  - Top row: the mode switch, a spacer, Clear.
  - `PhoneBar` with `data-bar`:
    - It is fixed to the bottom, full width, on `var(--panel)`, with a top border.
    - Padding: 10 px top; 10 px plus `env(safe-area-inset-bottom)` below; `max(16px, env(safe-area-inset-left/right))` at the sides.
    - In hit set-up: a readout line, then `RockSlider` (filling the row) and Throw. The readout is `<b>74%</b> rock · left side`, `· full` at 0, plus ` · a stone is in the way` in `var(--warn)` when blocked. With no stones, no target or an invalid hit it reads `Tap the ice to place a stone.`, `Tap a stone to hit it.`, `It can't reach that side.`, `Too light to get there.` or `It would start off the sheet.`
    - In draw set-up: one line and Throw. The line reads `Too light to reach the hog line.`, `Untouched, it goes out of play.` or `Draw: ${split.toFixed(1)} s hog to hog.`
    - During a run: `Coming in from the hog line…` until `played`, then the outcome line plus GUARD_NOTE in `var(--warn)` when `note`; Replay and Back to set-up.
  - Measure the bar with a ResizeObserver into `barH`.
  - Phone sheet: `maxHeight={`calc(100svh - ${barH + 16}px)`}`, with `scrollMarginBottom: barH + 8` on the sheet's wrapper.
  - A `height: barH` spacer at the end, so the controls end above the bar.
  - Desktop is unchanged from Task 2. On a phone the slider lives only in the bar.
- [ ] **Step 5: Rebuild, rerun `aim.mjs` phone and desktop, and the scratch `hog.mjs` phone and desktop.** Expected: all ok, no console errors. `hog.mjs` looks for Throw/Replay with `main button`. If the bar sits outside `<main>`, widen its selector to `button` and ledger it.
- [ ] **Step 6: Tests.** `tests/test_hitsim_js.py`, then `tests/test_frontend_build.py`. Expected: both green.
- [ ] **Step 7: Commit** `HitSimSheet.jsx`, `HitSim.jsx`, `site.js`, `.buildstamp.json`: "hitsim: on a phone, swipes on the sheet scroll and Throw is pinned to the bottom".
