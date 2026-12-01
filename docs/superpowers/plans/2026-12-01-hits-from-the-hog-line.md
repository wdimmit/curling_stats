# Hits Thrown From the Hog Line Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every hit on the hit simulator page plays the thrown rock from the hog line in, not from the contact.

**Architecture:** `planThrow` already runs the planned contact state backwards to the hog line (`plan.start`, the dashed approach). `throwAndRun` starts the thrown stone there always, and its `anyway` option goes; the page drops "Throw anyway" and enables Throw on a blocked line, whose prompt says the rock hits the ringed stone first.

**Tech Stack:** plain ES modules (frontend/core), React JSX (frontend/site), esbuild bundles, pytest driving node.

**Spec:** docs/superpowers/specs/2026-12-01-hits-from-the-hog-line-design.md

## Global Constraints

- Never push, merge or deploy.
- Never run the whole test suite (this box OOMs). Run only named test files:
  `/home/tcuser/src/curling_score/.venv/bin/python -m pytest <files> -q -p no:warnings`
- Rebuild the bundles (`cd frontend && npm run build`, eslint then build.mjs) and commit them with any bundled-source change; tests/test_frontend_build.py checks the stamp.
- Stage only the files this plan changes (other sessions commit in the shared checkout).
- The blocked-line prompt is exactly: `How much rock: ${N}%. Another stone is in the way (ringed): thrown, it hits that stone first.`
- Draws, aiming, the fits and the checks are unchanged.

## Review Focus

1. A thin hit (impact 12° off the target's side) played from the hog line still touches the target where planned: the target finishes within 5 mm of a run from the contact (the probe's worst was 2.6 mm).
2. A target so far up that the contact is above the hog line (target at y = 6.2): there is no approach, and the throw plays from the contact as before.
3. A blocked line plays off the blocker: the ringed stone moves before the target does.
4. The "not yet checked" note (needsNote) still keys off the contact, not the hog-line start: a full hit on the tee shows no note.
5. On a phone, the row of buttons with Throw alone (no Throw anyway) still fits, and Replay plays the whole approach.

---

### Task 1: Hits from the hog line

**Files:**
- Modify: `frontend/core/hitsim-throw.mjs:159-167` (throwAndRun)
- Modify: `frontend/site/HitSim.jsx:105-121` (Prompt), `:196-201` (fire), `:209-231` (Throw / Throw anyway)
- Modify: `docs/superpowers/specs/2026-11-30-hit-simulator-design.md` (its "Blocked approach" bullet: add one line saying the 12/01 design supersedes it)
- Test: `tests/test_hitsim_js.py`
- Rebuilt: `src/curling_score/service/static/site.js`, `frontend/.buildstamp.json`

**Interfaces:**
- Produces: `throwAndRun(input, stones, P) -> {plan, result}`; no options argument. `result.frames[0]` has the shooter at `plan.start` (y = HOG_Y 6.401, or the contact when the contact is above the hog line). `plan` is unchanged (`shooter` stays the contact state; needsNote and the page's dashed approach read it).

- [ ] **Step 1: Write the failing tests** in `tests/test_hitsim_js.py`. Replace `test_throw_and_run_anyway_starts_at_the_hog_line` with:

```python
def test_throw_and_run_starts_at_the_hog_line():
    """Spec 2026-12-01: every hit is played from the hog line, blocked or not."""
    out = run_js(THROW, STRAIGHT + """
      const inp = {color:'r', targetId:'T', impactAngle: Math.PI/2, split: 10, turn:'in', rpm: 0};
      const clear = throwAndRun(inp, [{id:'T', color:'y', x:0, y:0}], P0);
      const st = [{id:'T', color:'y', x:0, y:0}, {id:'g', color:'y', x:0, y:2.5}];
      const blocked = throwAndRun(inp, st, P0);
      const first = (r, id) => r.result.frames.findIndex(f => {
        const s = f.stones.find(s => s.id === id), s0 = r.result.frames[0].stones.find(s => s.id === id);
        return !s || Math.hypot(s.x - s0.x, s.y - s0.y) > 0.001; });
      const bad = throwAndRun({...inp, split: 60}, st, P0);
      out({c0: clear.result.frames[0].stones.find(s => s.id === 'shooter').y,
           b0: blocked.result.frames[0].stones.find(s => s.id === 'shooter').y,
           by: blocked.plan.blockedBy, gFirst: first(blocked, 'g'), tFirst: first(blocked, 'T'), bad});""")
    assert out["c0"] == pytest.approx(6.401, abs=1e-3) and out["b0"] == pytest.approx(6.401, abs=1e-3)
    assert out["by"] == "g"
    assert out["gFirst"] >= 0 and (out["tFirst"] == -1 or out["gFirst"] < out["tFirst"])
    assert out["bad"] == {"plan": {"invalid": "too-light"}, "result": None}


def test_a_hit_from_the_hog_line_ends_as_one_from_the_contact():
    """The approach is the contact state run backwards, so playing it forwards lands on the planned
    contact: full to thin, both sides, both turns, the target within 5 mm of a run from the contact."""
    out = run_js(THROW, """
      const d = [];
      for (const turn of ['in', 'out']) for (const deg of [90, 45, 20, 12, 168, 160, 135]) {
        const st = [{id:'T', color:'y', x:0.3, y:0.2}];
        const inp = {color:'r', targetId:'T', impactAngle: deg * Math.PI / 180, split: 9.5, turn, rpm: 10};
        const r = throwAndRun(inp, st, SEED);
        if (!r.result) continue;
        const ref = simulate([...st, r.plan.shooter], SEED);
        const end = x => [...x.final, ...x.removed].find(s => s.id === 'T');
        d.push(Math.hypot(end(r.result).x - end(ref).x, end(r.result).y - end(ref).y));
      }
      out(d);""")
    assert len(out) >= 12 and max(out) < 0.005


def test_a_contact_above_the_hog_line_plays_from_the_contact():
    out = run_js(THROW, STRAIGHT + """
      const r = throwAndRun({color:'r', targetId:'T', impactAngle: Math.PI/2, split: 10, turn:'in', rpm: 0},
                            [{id:'T', color:'y', x:0, y:6.2}], P0);
      out(r.result.frames[0].stones.find(s => s.id === 'shooter').y);""")
    assert out == pytest.approx(6.2 + 0.284, abs=1e-3)
```

(`test_needs_note_where_the_check_stops` already pins Review Focus 4 through `throwAndRun`; it must keep passing unchanged.)

- [ ] **Step 2: Run them to verify they fail**

Run: `/home/tcuser/src/curling_score/.venv/bin/python -m pytest tests/test_hitsim_js.py -q -p no:warnings -k "hog_line or from_the_contact"`
Expected: `test_throw_and_run_starts_at_the_hog_line` FAILS (the clear run's first frame is at the contact, 0.284); the other two may pass already.

- [ ] **Step 3: Change `throwAndRun(input, stones, P)`** in `frontend/core/hitsim-throw.mjs` to add the thrown stone at `plan.start` always (drop the `{anyway}` option), and rewrite its comment to say so and why (the approach is the contact run backwards, so the contact is the planned one).

- [ ] **Step 4: Change the page** in `frontend/site/HitSim.jsx`:
  - `fire()` takes no argument and calls `throwAndRun(..., stones, PARAMS)`.
  - The "Throw anyway" button and the `blocked` gate on Throw go: Throw is disabled only when `!ready`.
  - `Prompt`'s blocked line becomes exactly the Global Constraints string.
  - Fix the comment above the button row that mentions "Throw anyway".

- [ ] **Step 5: Note in the 11-30 spec** under its "Blocked approach" bullet: "Superseded 12/01 (docs/superpowers/specs/2026-12-01-hits-from-the-hog-line-design.md): every hit is played from the hog line, and a blocked line plays off the stone in the way."

- [ ] **Step 6: Rebuild and run the tests**

Run: `cd frontend && npm run build` (eslint clean), then
`/home/tcuser/src/curling_score/.venv/bin/python -m pytest tests/test_hitsim_js.py tests/test_frontend_build.py -q -p no:warnings` and, separately, `tests/test_viewer_js.py`.
Expected: all pass.

- [ ] **Step 7: Browser check** (headless Chrome via scripts/cdp.mjs, touch at 390×844 and mouse at 1280×900, against the worktree's app on http://127.0.0.1:8790 which serves the rebuilt bundle): place a target on the tee and throw: a frame early in the replay shows the thrown rock near the top of the sheet (the hog line); put a guard on the line: the prompt shows the blocked string, there is no Throw anyway button, Throw plays the rock into the guard. Screenshots to `/home/tcuser/curling-work/hitsim/screens/hog-*.png`.

- [ ] **Step 8: Commit**

```bash
git add frontend/core/hitsim-throw.mjs frontend/site/HitSim.jsx tests/test_hitsim_js.py \
  docs/superpowers/specs/2026-11-30-hit-simulator-design.md \
  src/curling_score/service/static/site.js frontend/.buildstamp.json
git commit -m "hitsim: every hit thrown from the hog line"
```
