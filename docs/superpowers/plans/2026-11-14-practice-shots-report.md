# Practice Shots Report Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "Practice shots" report at `/practice/shots`: a person's practice throws from their solo sessions, grouped by in-turn and out-turn, each group summarised and drawn as slide and release lines on the ice (chart C), readable by teammates when the owner shares My shots.

**Architecture:** The API cuts each of the person's sessions down to their own throws (`service/practice_shots.py`), numbered as each session's page numbers them, and trimmed of what the report never reads. The page groups, summarises and lays out chart C with pure functions in `frontend/core/practiceshots.mjs`, tested under node, and draws them with React/SVG in `frontend/site/PracticeShots.jsx` and `frontend/site/SpreadChart.jsx`. No worker or pipeline change.

**Tech Stack:** Python 3 / FastAPI / pytest (service); React 19 + esbuild via `npm run build` (site); node for core module tests.

**Spec:** `docs/superpowers/specs/2026-11-14-team-practice-and-practice-shots-design.md`. This plan is **Part 1** only. Part 2 (team sessions, sheet-wide sensor timings, `PUT /api/me/hand`) is a later plan; leave hooks for it but build none of it.

## Global Constraints

- Practice and game rocks each have their own report: `/shots` changes only in its header link and the sharing switch's wording.
- No change to the worker, the pipeline, practice.json, or any Firestore index.
- "On the broom" is within `ON_M` (2 in, `frontend/core/line.mjs`). Inches are whole, with inch marks: `9"`, `−4"`.
- Slide is navy `DELIVERY_COLORS.before` (`#2d1e6b`), release is gold `DELIVERY_COLORS.after` (`#a07a00`) (`frontend/core/constants.mjs`).
- Someone else's report, session or clip is a 404, never a 403. Every new route calls `practice_on()` first (404 when practice is off).
- A teammate reads a report only through `shares_shots_with` / `require_reader` (the owner's `User.share_shots` plus a shared team), checked on every request.
- `privacy.html` changes in the same change as what it describes (Task 6).
- Build the site only with `cd frontend && npm run build`; commit `src/curling_score/service/static/site.js` and `frontend/.buildstamp.json` with the source change.
- Work in the worktree `.claude/worktrees/practice-shots` (branch `practice-shots`). Never write under `/home/tcuser/src/curling_score` outside the worktree; another session shares that checkout.
- The full pytest suite is OOM-killed on this box (exit 137): run the test files named in each task.

## Review Focus

1. **Sessions from before 2026-10-31** have throws whose `line` has no `slide`/`release_line` keys: the page must still list them, count them as "no slide read", and draw nothing for them, not crash. (Task 3 `test_a_throw_from_before_the_slide_lines`, Task 4 `test_throws_with_no_line_of_that_kind_are_counted_not_drawn`.)
2. **A throw with no line at all** (`line: null`: no broom, hogged without a fit): it belongs in "Turn not known" when its curl is null, shows "–" figures, and draws in neither panel. (Task 3 `test_turn_groups`, Task 4 same test.)
3. **A session whose watch never published** (`practice_doc` → None) or whose session is still running: the report skips the first and includes the second's throws so far, without error. (Task 1 `test_a_session_without_a_document_yet_is_left_out`.)
4. **A teammate who stops sharing, or leaves the team, while the report is open:** the next request is a 404, for the report and its clips. (Task 2 `test_a_teammates_report_needs_sharing_and_a_shared_team`.)
5. **A crafted throw id in a clip URL** (`..%2Fpractice.json`, a throw outside the window, a hidden throw): 404. (Task 2 `test_report_clips`.)

---

### Task 1: Which practice throws are a person's

**Files:**
- Create: `src/curling_score/service/practice_shots.py`
- Test: `tests/test_practice_shots.py`

**Interfaces:**
- Consumes: `practice.in_window`, `practice.placed`, `practice.hidden`, `practice.other_color`, `practice.settle` (`service/practice.py`); `repo.sessions_for_user`, `repo.get_session`, `repo.get_watch`.
- Produces:
  - `numbered(doc: dict | None, session: PracticeSession, now: datetime) -> list[tuple[int, dict, datetime]]`
  - `is_players(session: PracticeSession, th: dict) -> bool`
  - `report_throw(th: dict, *, session_id: str, n: int, at: datetime, hand: str) -> dict`
  - `player_report(repo, user_id: str, now: datetime, doc_for: Callable[[PracticeWatch | None], dict | None]) -> dict`
  - `report_throw_for_clip(repo, user_id: str, session_id: str, throw_id: str, now: datetime, doc_for) -> dict | None`

  `player_report` returns
  `{"sessions": [{"id", "sheet", "started_at", "ended_at", "team": None, "mine": int, "total": int}], "throws": [report_throw(...)]}`,
  sessions newest first (the order `sessions_for_user` gives), only those with at least one of the person's throws; throws grouped by session in that order, each session's by `n`. `report_throw` returns the throw record minus top-level `track` and `overlay` and minus `line.delivery` and `line.start`, plus `session_id`, `n`, `released_at` (ISO) and `hand`. Part 2 will widen `is_players` and `player_report` to team sessions; keep the solo rule in `is_players` alone.

- [ ] **Step 1: Write the failing tests**

```python
"""Which practice throws are a person's, for the Practice shots report
(service/practice_shots.py)."""
from datetime import timedelta

from curling_score.service import practice_shots as ps
from curling_score.service.records import PracticeSession, PracticeWatch
from curling_score.service.repo import MemoryRepo
from tests.test_practice_api import doc, throw
from tests.test_service_api import T0

LINE = {"miss_m": 0.1, "side": "wide", "delivery": [[0.0, 38.0, 0.1]],
        "start": {"x": 0.1, "y": 38.2}, "slide": None, "release_line": None, "set": None}


def world(throws, sessions):
    repo = MemoryRepo()
    repo.put_watch(PracticeWatch(id="pw_1", sheet=3, video_id="cams3-x", run_id="r_1",
                                 job_id="j_1", created_at=T0, revised_at=T0))
    for s in sessions:
        repo.put_session(s)
    d = doc(throws, T0.timestamp())
    return repo, (lambda watch: d if watch is not None else None)


def session(sid="ps_a", start=60, end=400, **kw):
    return PracticeSession(id=sid, user_id="uid-sarah", sheet=3, watch_id="pw_1",
                           started_at=T0 + timedelta(seconds=start),
                           ended_at=T0 + timedelta(seconds=end), end_reason="stop", **kw)


THROWS = [throw(30.0), throw(120.0), {**throw(180.0), "release_source": None},
          throw(240.0), {**throw(300.0), "color": "yellow"},
          {**throw(360.0), "overlay": [{"t0": 0}], "line": LINE}]


def test_a_solo_sessions_throws_are_the_ones_its_page_counts():
    # 30 is before Start; 180 was placed by hand; 240 is "Not my throw";
    # 300 is the partner's colour. The page numbers 120, 240, 360 as 1, 2, 3.
    repo, doc_for = world(THROWS, [session(hand="left", color="red", hidden=["t_240.0"])])
    got = ps.player_report(repo, "uid-sarah", T0 + timedelta(seconds=500), doc_for)
    assert [(t["id"], t["n"]) for t in got["throws"]] == [("t_120.0", 1), ("t_360.0", 3)]
    assert got["sessions"] == [{"id": "ps_a", "sheet": 3, "started_at": (T0 + timedelta(seconds=60)).isoformat(),
                                "ended_at": (T0 + timedelta(seconds=400)).isoformat(),
                                "team": None, "mine": 2, "total": 3}]


def test_the_record_is_cut_down_to_what_the_report_reads():
    repo, doc_for = world(THROWS, [session(hand="left")])
    t = ps.player_report(repo, "uid-sarah", T0 + timedelta(seconds=500), doc_for)["throws"][-1]
    assert "track" not in t and "overlay" not in t
    assert "delivery" not in t["line"] and "start" not in t["line"]
    assert t["line"]["miss_m"] == 0.1
    assert (t["session_id"], t["hand"]) == ("ps_a", "left")
    assert t["released_at"] == (T0 + timedelta(seconds=360)).isoformat()


def test_a_session_without_a_document_yet_is_left_out():
    repo, _ = world(THROWS, [session()])
    assert ps.player_report(repo, "uid-sarah", T0 + timedelta(seconds=500),
                            lambda watch: None) == {"sessions": [], "throws": []}


def test_a_throw_two_of_my_sessions_saw_counts_once():
    repo, doc_for = world(THROWS, [session("ps_a", 60, 400), session("ps_b", 100, 500)])
    ids = [t["id"] for t in ps.player_report(repo, "uid-sarah", T0 + timedelta(seconds=600),
                                             doc_for)["throws"]]
    assert sorted(ids) == sorted(set(ids))


def test_the_clip_lookup_finds_only_the_persons_own_throws():
    repo, doc_for = world(THROWS, [session(hidden=["t_240.0"])])
    now = T0 + timedelta(seconds=500)
    assert ps.report_throw_for_clip(repo, "uid-sarah", "ps_a", "t_120.0", now, doc_for)["id"] == "t_120.0"
    assert ps.report_throw_for_clip(repo, "uid-sarah", "ps_a", "t_240.0", now, doc_for) is None
    assert ps.report_throw_for_clip(repo, "uid-sarah", "ps_a", "t_30.0", now, doc_for) is None
    assert ps.report_throw_for_clip(repo, "uid-alex", "ps_a", "t_120.0", now, doc_for) is None
    assert ps.report_throw_for_clip(repo, "uid-sarah", "ps_nope", "t_120.0", now, doc_for) is None
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_practice_shots.py -q`
Expected: FAIL, `ImportError: cannot import name 'practice_shots'`.

- [ ] **Step 3: Implement the five functions in `src/curling_score/service/practice_shots.py`**

`numbered` is the session page's rows (core/practice.mjs `shown` then `listed`): the throws `practice.in_window` yields, leaving out `placed` ones and ones that are both `other_color` and `hidden`, numbered from 1 in document order. `is_players` (solo): `not practice.hidden(session, th)`. `player_report` calls `practice.settle` on each session, reads each watch's document once (cache by `watch_id`), deduplicates on `(watch_id, throw id)` keeping the first seen, and uses `session.hand` as each throw's `hand`. `report_throw_for_clip` returns the trimmed record only when the session is the person's and the throw is in `numbered` and `is_players`.

- [ ] **Step 4: Run them to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_practice_shots.py tests/test_practice.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/curling_score/service/practice_shots.py tests/test_practice_shots.py
git commit -m "practice shots: which throws are a person's, cut down for the report"
```

---

### Task 2: The report's API, its clips, the page route, and the hand on the account

**Files:**
- Modify: `src/curling_score/service/records.py` (`User`)
- Modify: `src/curling_score/service/api.py` (`practice_page`, `practice_start`, new routes beside `practice_clip`)
- Test: `tests/test_practice_shots_api.py`; `tests/test_practice_api.py` (`TestThePages`)

**Interfaces:**
- Consumes: Task 1's `player_report`, `report_throw_for_clip`; api.py's `practice_on`, `practice_doc`, `require_user`, `require_reader`, `json_revalidated`, `PRACTICE_THROW_ID`, `clip_key`, `store.presign_get`, `CLIP_URL_S`.
- Produces:
  - `User.hand: str | None = None` ("right" | "left"), saved by every solo Start.
  - `GET /api/me/practice/throws` and `GET /api/players/{user_id}/practice/throws` → Task 1's body.
  - `GET /api/me/practice/throws/{session_id}/{throw_id}/clip` and `GET /api/players/{user_id}/practice/throws/{session_id}/{throw_id}/clip` → `{"url": <1 h signed link>}`.
  - `GET /practice/shots` serves `practice.html`.

- [ ] **Step 1: Write the failing tests** in `tests/test_practice_shots_api.py`

```python
"""Practice shots through the API: a person's report, a teammate's, and their clips."""
import pytest

from curling_score.service.records import Team
from curling_score.service.store import clip_key
from tests.test_practice_api import (ALEX, SARAH, _world, claim, doc, publish, start, throw,
                                     validate)
from tests.test_service_api import T0


@pytest.fixture
def w():
    world = _world()
    validate(world, "uid-sarah")
    world["client"].get("/api/me", headers=ALEX)
    return world


def sarahs_session(w, hand="right"):
    sid = start(w, hand=hand).json()["id"]
    job = claim(w)
    publish(w, job, doc([{**throw(30.0), "clip": True}, {**throw(120.0), "clip": False},
                         {**throw(180.0), "clip": True}], T0.timestamp()))
    w["clock"].advance(240)
    return sid, job


def report(w, who=SARAH, player=None):
    path = f"/api/players/{player}/practice/throws" if player else "/api/me/practice/throws"
    return w["client"].get(path, headers=who)


def team(w):
    w["repo"].put_team(Team(id="t_1", name="Super", owner_user_id="uid-sarah", created_at=T0,
                            member_ids=["uid-sarah", "uid-alex"]))


def test_my_report_lists_my_throws(w):
    sid, _ = sarahs_session(w)
    body = report(w).json()
    assert [s["id"] for s in body["sessions"]] == [sid]
    assert [t["id"] for t in body["throws"]] == ["t_30.0", "t_120.0", "t_180.0"]


def test_a_start_saves_the_hand_on_the_account(w):
    sarahs_session(w, hand="left")
    assert w["repo"].get_user("uid-sarah").hand == "left"


def test_a_teammates_report_needs_sharing_and_a_shared_team(w):
    sarahs_session(w)
    assert report(w, ALEX, "uid-sarah").status_code == 404
    team(w)
    assert report(w, ALEX, "uid-sarah").status_code == 404          # not sharing yet
    w["repo"].update_user("uid-sarah", share_shots=True)
    assert report(w, ALEX, "uid-sarah").json() == report(w).json()
    w["repo"].remove_member("t_1", "uid-alex")
    assert report(w, ALEX, "uid-sarah").status_code == 404


def test_report_clips(w):
    sid, job = sarahs_session(w)
    run = w["repo"].get_run(job["run_id"])
    me = lambda tid, who=SARAH: w["client"].get(
        f"/api/me/practice/throws/{sid}/{tid}/clip", headers=who)
    theirs = lambda tid: w["client"].get(
        f"/api/players/uid-sarah/practice/throws/{sid}/{tid}/clip", headers=ALEX)
    assert me("t_180.0").json() == {"url": "memory://" + clip_key(run.video_id, run.id, "t_180.0")}
    assert me("t_120.0").status_code == 404                         # no clip yet
    assert me("..%2Fpractice.json").status_code == 404
    assert me("t_180.0", who=ALEX).status_code == 404               # not Alex's session
    assert theirs("t_180.0").status_code == 404
    team(w)
    w["repo"].update_user("uid-sarah", share_shots=True)
    assert theirs("t_180.0").status_code == 200
    w["client"].patch(f"/api/practice/sessions/{sid}/throws/t_180.0", headers=SARAH,
                      json={"hidden": True})
    assert me("t_180.0").status_code == 404                         # "Not my throw"


def test_signed_out_and_switched_off(w):
    assert report(w, who={}).status_code == 401
    off = _world(practice=False)
    assert off["client"].get("/api/me/practice/throws", headers=SARAH).status_code == 404
```

In `tests/test_practice_api.py` `TestThePages`, add `"/practice/shots"` to both path tuples (`test_the_pages` and `test_the_pages_are_not_there_when_switched_off`).

Note: `sarahs_session` makes the watch at Sarah's Start, so `t_30.0` is inside her window (the clock starts at `T0`).

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_practice_shots_api.py tests/test_practice_api.py::TestThePages -q`
Expected: FAIL (404 on the new routes; `User` has no `hand`).

- [ ] **Step 3: Implement**
  - `records.User.hand: str | None = None`, docstring: the hand they throw with, saved by their practice Start; Part 2 reads it for team sessions.
  - `practice_start`: after `practice.start(...)`, when `me.hand != s.hand`, `repo.update_user(me.id, hand=s.hand)`.
  - `practice_page`: add `@app.get("/practice/shots", response_class=HTMLResponse)`.
  - Routes as in Interfaces. Report routes return `json_revalidated(request, body, "private")` like `practice_read`. The clip routes share one helper `practice_report_clip(user_id, session_id, throw_id)`: a throw id not matching `PRACTICE_THROW_ID` → 404 "no such throw"; `report_throw_for_clip` None or no `clip` → 404 "no clip for that throw"; else presign as `practice_clip` does (`clip_key(run.video_id, run.id, throw_id)`, `CLIP_URL_S`). The `players` twins call `require_reader(authorization, user_id)` first.

- [ ] **Step 4: Run them to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_practice_shots_api.py tests/test_practice_api.py tests/test_practice_shots.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/curling_score/service/records.py src/curling_score/service/api.py \
        tests/test_practice_shots_api.py tests/test_practice_api.py
git commit -m "practice shots: report and clip routes, a teammate's twin, the hand saved at Start"
```

---

### Task 3: Groups, summaries and their words (core)

**Files:**
- Create: `frontend/core/practiceshots.mjs`
- Modify: `frontend/core/practice.mjs` (export `setParts`)
- Test: `tests/test_practice_shots_js.py`

**Interfaces:**
- Consumes: `turnText`, `rpmText`, `setParts` (`core/practice.mjs`); `ON_M`, `median` (`core/line.mjs`).
- Produces:
  - `acrossAt(aim) -> number | null`: metres at the broom, + wide / − narrow when `aim.side` is "wide"/"narrow", else `aim.at_broom.miss_m` (+ right); null when `!aim?.shown` or no `at_broom`.
  - `turnGroups(throws) -> [{id: "in-turn" | "out-turn" | "unknown", label: "In-turn" | "Out-turn" | "Turn not known", sides: "turn" | "hand", throws}]`, in that order, empty groups left out. Turn is `turnText(t.curl, t.hand)`.
  - `spread(values) -> {median, lo, hi} | null`: lo/hi the quartiles, linear between ranks at p·(n−1).
  - `groupSummary(throws) -> {count, weight, slide, release, set, rpm, noSlide}`: `weight` = `{median, lo: min, hi: max}` of `split_s`; `slide`/`release` = `spread` of `acrossAt(line.slide)` / `acrossAt(line.release_line)`; `set` = `{median, lo: min, hi: max}` of `line.set.m` where `line.set.shown`; `rpm` = median `spin.rpm`; `noSlide` = throws with no slide figure. Missing parts are null.
  - `summaryWords(sum, sides) -> {count, weight, slide, release, set, rotation}` and `halfWords(sp, sides) -> string`.

- [ ] **Step 1: Write the failing tests**

Node harness as `tests/test_practice_js.py`'s `js()` (MODULE = `frontend/core/practiceshots.mjs`, imported as `P`).

```python
IN = 0.0254
SLIDE = [9, 4, 12, 6, -2, 8, 15, 5, 3, 10, 6, -5, 11, 6, 2, 8]
RELEASE = [5, -1, 6, 3, -4, 2, 8, 4, 1, 4, 3, -6, 7, 2, -2, 5]


def aim(v):
    return {"at_broom": {"x": 0.0, "miss_m": abs(v) * IN}, "shown": True,
            "side": "wide" if v > 0 else "narrow", "fit": {"n": 30, "n_eff": 9.0}}


def throw(slide, release, curl="right", hand="right", split=13.8, rpm=8.0):
    return {"id": "t", "curl": curl, "hand": hand, "split_s": split, "spin": {"rpm": rpm},
            "line": {"slide": aim(slide), "release_line": aim(release),
                     "set": {"m": (release - slide) * IN, "shown": True}}}


def test_turn_groups():
    ts = [throw(1, 1), throw(1, 1, curl="right", hand="left"), {**throw(1, 1), "curl": None},
          {"id": "x", "curl": None, "hand": "right", "line": None}]
    got = js(f"P.turnGroups({json.dumps(ts)}).map(g => [g.id, g.label, g.sides, g.throws.length])")
    assert got == [["in-turn", "In-turn", "turn", 1], ["out-turn", "Out-turn", "turn", 1],
                   ["unknown", "Turn not known", "hand", 2]]


def test_across_at_the_broom():
    assert js(f"P.acrossAt({json.dumps(aim(6))})") == pytest.approx(6 * IN)
    assert js(f"P.acrossAt({json.dumps(aim(-6))})") == pytest.approx(-6 * IN)
    assert js(f"P.acrossAt({json.dumps({**aim(6), 'shown': False})})") is None
    assert js("P.acrossAt({at_broom: {miss_m: -0.1}, side: null, shown: true})") == -0.1


def test_a_groups_summary_in_words():
    ts = [throw(s, r, split=round(13.5 + i * 0.05, 2), rpm=7 + i % 3)
          for i, (s, r) in enumerate(zip(SLIDE, RELEASE))]
    words = js(f"P.summaryWords(P.groupSummary({json.dumps(ts)}), 'turn')")
    assert words == {"count": "16 throws", "weight": "13.9 s (13.5–14.3)", "slide": '6" wide',
                     "release": '3" wide', "set": '−4"', "rotation": "8 rpm"}
    sp = js(f"P.groupSummary({json.dumps(ts)}).slide")
    assert js(f"P.halfWords({json.dumps(sp)}, 'turn')") == 'half 4"–9" wide'


def test_half_words_across_the_broom():
    assert js(f"P.halfWords({{median: 0, lo: {-3 * IN}, hi: {5 * IN}}}, 'turn')") == 'half 3" narrow to 5" wide'
    assert js(f"P.halfWords({{median: 0, lo: {-1 * IN}, hi: {5 * IN}}}, 'turn')") == 'half the broom to 5" wide'
    assert js(f"P.halfWords({{median: 0, lo: {2.5 * IN}, hi: {6 * IN}}}, 'hand')") == 'half 3"–6" right'


def test_a_throw_from_before_the_slide_lines():
    old = {"id": "o", "curl": "right", "hand": "right", "split_s": 14.0,
           "line": {"miss_m": 0.05, "side": "wide"}}
    s = js(f"P.groupSummary({json.dumps([old, throw(6, 3)])})")
    assert (s["count"], s["noSlide"]) == (2, 1)
    assert js("P.summaryWords(P.groupSummary([]), 'turn').slide") == "–"
```

(`median` weight: the 16 splits 13.50…14.25 have median 13.875 → "13.9 s"; max 14.25 → "14.3".)

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_practice_shots_js.py -q`
Expected: FAIL (module not found).

- [ ] **Step 3: Implement** the Interfaces in `frontend/core/practiceshots.mjs`, and add `export` to `setParts` in `core/practice.mjs`.
  Words: "On the broom" when |v| ≤ `ON_M`, else `${whole inches}" ${side}` where side is wide/narrow for `"turn"`, right/left for `"hand"`; "–" for a null part; `set` via `setParts(median, sides === "turn" ? "right" : null).value`; `weight` `"13.9 s (13.5–14.3)"` (one decimal, range dropped when lo = hi); `rotation` `"8 rpm"` (whole); `count` `"N throw(s)"`. `halfWords`: both ends on one side → `half 4"–9" wide`; otherwise `half <end> to <end>`, an end within `ON_M` reading "the broom".

- [ ] **Step 4: Run them to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_practice_shots_js.py tests/test_practice_js.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/core/practiceshots.mjs frontend/core/practice.mjs tests/test_practice_shots_js.py
git commit -m "practice shots: groups by turn, summaries and their words"
```

---

### Task 4: Chart C's geometry (core)

**Files:**
- Modify: `frontend/core/practiceshots.mjs`
- Test: `tests/test_practice_shots_js.py`

**Interfaces:**
- Consumes: `acrossAt`, `spread` (Task 3); `HACK_Y`, `HOG_Y` (`core/line.mjs`).
- Produces:
  - `SPREADBOX = { w: 156, h: 440, pad: 6, top: 30, bottom: 420, reachIn: 18 }`
  - `RELEASE_Y_TYPICAL = HOG_Y + 1.8` (house metres; a release ~1.8 m before the throwing hog line)
  - `spreadPanel(throws, kind: "slide" | "release", box = SPREADBOX) -> { kind, w, h, cx, lines: [{key, x1, y1, x2, y2, clipped}], leads: [{key, x1, y1, x2, y2}], median: {x1, y1, x2, y2} | null, hogs: [y, y], ticks: [{x, label}], stretch, missing, half: spread | null }`

  Geometry: `cx = w / 2`; across scale `k = (w/2 − pad) / (reachIn · 0.0254)` px per metre, an across value clamped to ±`reachIn` (marked `clipped`); depth normalised per throw, hack at `bottom`, the throw's broom at `top`. Slide line: (cx, bottom) → (cx + slide·k, top). Release line starts at depth fraction `f = (HACK_Y − yRel) / (HACK_Y − broom.y)`, `yRel = line.release?.[1] ?? RELEASE_Y_TYPICAL`, at x = cx + slide·k·f (cx when the throw has no slide), y = bottom − f·(bottom − top), and runs to (cx + release·k, top); `leads` are the faint slide segments (cx, bottom) → that start, only for throws with a slide. `median` is the same construction from the medians. `hogs` are the depths of `HOG_Y` and the far hog line (6.401) with the median broom y of the drawn throws (0 with none). `ticks` at ±12 in labelled `12"`. `stretch = Math.round(k / ((bottom − top) / (HACK_Y − broomY)))`. `missing` counts throws with no line of that kind. Coordinates rounded to 0.1 px.

- [ ] **Step 1: Write the failing tests** (reuse Task 3's `throw`, `aim`, `IN`)

```python
K = 72 / (18 * IN)


def panel(ts, kind):
    return js(f"P.spreadPanel({json.dumps(ts)}, {kind!r})")


def test_slide_lines_from_the_hack_to_their_miss_at_the_broom():
    g = panel([throw(0, 0), throw(6, 3), throw(24, 3)], "slide")
    straight, wide, far = g["lines"]
    assert (straight["x1"], straight["y1"], straight["x2"], straight["y2"]) == (78, 420, 78, 30)
    assert wide["x2"] == pytest.approx(78 + 6 * IN * K, abs=0.1)
    assert (far["x2"], far["clipped"]) == (150, True)
    assert g["median"]["x2"] == pytest.approx(wide["x2"], abs=0.1)


def test_a_release_line_starts_on_its_slide_line_at_the_release():
    t = throw(6, 3)
    t["broom"] = {"x": 0.0, "y": 0.0}
    t["line"]["release"] = [1.0, 34.747 - 6.401 + 2.0, 0.0]
    f = (38.405 - (34.747 - 6.401 + 2.0)) / 38.405
    g = panel([t], "release")
    (line,), (lead,) = g["lines"], g["leads"]
    assert line["x1"] == pytest.approx(78 + 6 * IN * K * f, abs=0.1)
    assert line["y1"] == pytest.approx(420 - f * 390, abs=0.1)
    assert line["x2"] == pytest.approx(78 + 3 * IN * K, abs=0.1)
    assert (lead["x2"], lead["y2"]) == (line["x1"], line["y1"])


def test_throws_with_no_line_of_that_kind_are_counted_not_drawn():
    no_slide = throw(6, 3)
    del no_slide["line"]["slide"]
    ts = [no_slide, {"id": "n", "curl": None, "hand": "right", "line": None}, throw(2, 1)]
    assert (len(panel(ts, "slide")["lines"]), panel(ts, "slide")["missing"]) == (1, 2)
    rel = panel(ts, "release")
    assert (len(rel["lines"]), rel["missing"], len(rel["leads"])) == (2, 1, 1)


def test_the_stretch_says_how_much_across_is_widened():
    assert panel([throw(1, 1)], "slide")["stretch"] == round(K / (390 / 38.405))
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_practice_shots_js.py -q`
Expected: FAIL (`P.spreadPanel is not a function`).

- [ ] **Step 3: Implement `SPREADBOX`, `RELEASE_Y_TYPICAL` and `spreadPanel`** in `frontend/core/practiceshots.mjs` as described. A throw with no `broom` uses broom y 0 (the tee).

- [ ] **Step 4: Run them to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_practice_shots_js.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/core/practiceshots.mjs tests/test_practice_shots_js.py
git commit -m "practice shots: chart C geometry, slide and release lines on the ice"
```

---

### Task 5: The Practice shots page

**Files:**
- Create: `frontend/site/PracticeShots.jsx`, `frontend/site/SpreadChart.jsx`
- Modify: `frontend/site/Practice.jsx` (`route`, `Practice`, header links; move `dayText`/`timeText` to `fmt.js`)
- Modify: `frontend/site/fmt.js` (export `dayText`, `timeText`, moved unchanged)
- Modify: `frontend/site/Shots.jsx` (header link)
- Modify: `src/curling_score/service/static/site.css`
- Build: `src/curling_score/service/static/site.js`, `frontend/.buildstamp.json`
- Test: `tests/test_practice_js.py` (a source check, below)

**Interfaces:**
- Consumes: Task 2's routes; Task 3/4's `turnGroups`, `groupSummary`, `summaryWords`, `halfWords`, `spreadPanel`; `aimFigures`, `figureWords`, `weightText`, `rpmText` (`core/practice.mjs`); `ClipPlayer` (`site/clip.jsx`); `useResource` (`site/useAuth.js`); `/api/me/shots-sharing`.
- Produces: `PracticeShots({ player })` and `SpreadChart({ throws, sides })`.

- [ ] **Step 1: Write the failing source check** in `tests/test_practice_js.py`

```python
SITE = Path(__file__).resolve().parents[1] / "frontend/site"


def test_practice_shots_has_a_route_and_a_link():
    practice = (SITE / "Practice.jsx").read_text()
    assert "/practice/shots" in practice and "Practice shots" in practice
    assert '["/practice/shots", "Practice shots"]' in (SITE / "Shots.jsx").read_text()
    page = (SITE / "PracticeShots.jsx").read_text()
    for api in ("/api/me/practice/throws", "/practice/throws/", "curlchart:practice-off"):
        assert api in page, api
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_practice_js.py::test_practice_shots_has_a_route_and_a_link -q`
Expected: FAIL.

- [ ] **Step 3: Build the page**
  - `route()`: `/practice/shots` → `{ shots: true, player: new URLSearchParams(location.search).get("player") }`. `Practice()` renders `<main id="shots" className="practice-shots"><PracticeShots key={user.uid} player={where.player} /></main>` for it (`id="shots"` reuses My shots' card, group, table and `.whose` styles); signed out, `SignIn` with "Sign in to see your practice shots." Header links on every practice page gain `["/practice/shots", "Practice shots", where.shots]`, and "My practice" is "here" only on `/practice`.
  - `Shots.jsx`: insert `["/practice/shots", "Practice shots"]` after the My shots link.
  - `PracticeShots`: as the canvas board "Practice shots page", with chart C in the box.
    - Data: `useResource` of `/api/me/practice/throws` or `/api/players/<player>/practice/throws`; `/api/me/shots-sharing` for the Whose picker (`nav.whose`: "Me" → `/practice/shots`, each sharing teammate → `/practice/shots?player=<id>`), shown only when someone shares.
    - Heading "Practice shots" (or "<Name>'s practice shots"); intro "Your throws from practice. Game rocks are on My shots."; empty state "No practice throws yet. Start a session from My practice." with a link.
    - Sessions card: one checkbox per session, "Sat, Nov 14, 9:12 AM · Sheet 3 · 17 throws" (`dayText`, `timeText`, `mine`), heading "Sessions" with "N of M in the report". Unticked session ids are a JSON list in localStorage `curlchart:practice-off` (own) or `curlchart:practice-off:<uid>` (a teammate's), every access in try/catch.
    - Per `turnGroups(throws in ticked sessions)`: `section.card.shotgrp` with `h3` label + muted count; `dl.shotsum` of `summaryWords` (Weight, Slide, Release, Set, Rotation; dt colours slide navy, release gold); `SpreadChart`; `details` "Every throw (N)", open when N ≤ 12, a `table.rocks` with Throw (`<short day> · <n>`), Slide, Release, Final (from `aimFigures` + `figureWords`, "–" when null), Weight (`weightText`), Rotation (`rpmText`), and a "▶ Clip" button when `t.clip` that opens a `ClipPlayer` row with `src` = `/api/me/practice/throws/<sid>/<tid>/clip` (or the players twin).
    - Footer (own report): sharing on → "Members of <teams> can see this page too. Sharing is set on My shots."; off → "Only you can see this page. Sharing is set on My shots." (`/shots` linked).
  - `SpreadChart`: `figure.spread` with two SVG panels from `spreadPanel(throws, "slide")` and `(…, "release")`, side by side at every width. Each panel: title + typical (`summaryWords`) above, "← Narrow · Wide →" (or "← Left · Right →" when `sides === "hand"`), the ice (`PAINT.ice`, `PAINT.iceLine`), both hog lines faint red, the dashed hack-to-broom line, the green ±2 in patch at the broom, a broom ring, lines at stroke-opacity 0.45 (slide) / 0.5 (release), `leads` navy at 0.25, `median` at full opacity and width 3, `ticks`; under each, `halfWords(half)`. Caption: "Every throw's line, hack at the bottom, its own broom at the top. Across is stretched ×<stretch>. The bold line is the middle throw." plus "<missing> with no slide read." when any. `role="img"` with an `aria-label` naming both panels' typical.
  - `site.css`: `.spread { display:grid; grid-template-columns:repeat(2, minmax(0,1fr)); gap:12px; margin:0 0 12px; }`, `.spread svg { width:100%; height:auto; }`, `.spread figcaption { grid-column:1 / -1; font-size:13px; color:var(--muted); }`; the panel words reuse `.shotsum` dt styles.

- [ ] **Step 4: Build and run the checks**

Run: `cd frontend && npm run build && cd .. && .venv/bin/python -m pytest tests/test_practice_js.py tests/test_frontend_build.py tests/test_practice_shots_js.py -q`
Expected: build OK (eslint clean), PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/site/PracticeShots.jsx frontend/site/SpreadChart.jsx frontend/site/Practice.jsx \
        frontend/site/fmt.js frontend/site/Shots.jsx src/curling_score/service/static/site.css \
        src/curling_score/service/static/site.js frontend/.buildstamp.json tests/test_practice_js.py
git commit -m "practice shots: the page, chart C, session checklist and clips"
```

---

### Task 6: The sharing switch's words and the privacy page

**Files:**
- Modify: `frontend/core/myshots.mjs` (`sharingText`)
- Modify: `src/curling_score/service/static/privacy.html`
- Build: `site.js`, `.buildstamp.json`
- Test: `tests/test_viewer_js.py` (`test_the_switch_and_the_footer_say_who_can_see_it`); `tests/test_practice_api.py` (`TestThePrivacyPage`)

**Interfaces:**
- Consumes: nothing new.
- Produces: the copy below, exactly.

- [ ] **Step 1: Change the tests to the new copy**

In `test_the_switch_and_the_footer_say_who_can_see_it`:

```python
assert got[1]["label"] == "Let my teammates see my shots, in games and practice"
assert got[1]["note"] == ("Members of Thistles would see your games and rocks here, and your"
                          " practice throws on Practice shots, but not change them.")
assert got[2]["note"] == ("Members of Thistles, Brooms and Hogs can see your games and rocks here,"
                          " and your practice throws on Practice shots.")
```
(footers unchanged.)

In `TestThePrivacyPage`, add:

```python
def test_privacy_page_says_who_sees_practice_shots(self, w):
    text = " ".join(w["client"].get("/privacy").text.split())
    assert "your practice throws on Practice shots" in text
    assert "the hand you say you throw with" in text
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_viewer_js.py -k switch_and_the_footer tests/test_practice_api.py::TestThePrivacyPage -q`
Expected: FAIL.

- [ ] **Step 3: Change the copy**
  - `sharingText`: `label` and both `note`s as the test says.
  - `privacy.html`, "Your shots" item: "<strong>Your shots:</strong> which rocks you say you threw, and clips of them. You see these on My shots, and your practice throws on Practice shots. Your teammates on the site see both too if you turn sharing on."
  - `privacy.html`, practice item: "<strong>Practice sessions</strong> you start, clips of their throws, and the hand you say you throw with."

- [ ] **Step 4: Build and run the checks**

Run: `cd frontend && npm run build && cd .. && .venv/bin/python -m pytest tests/test_viewer_js.py -k "sharing or switch" tests/test_practice_api.py::TestThePrivacyPage tests/test_frontend_build.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/core/myshots.mjs src/curling_score/service/static/privacy.html \
        src/curling_score/service/static/site.js frontend/.buildstamp.json \
        tests/test_viewer_js.py tests/test_practice_api.py
git commit -m "practice shots: the sharing switch and the privacy page say practice is shared too"
```

---

### Task 7: Check it in a phone browser, signed in

**Files:**
- Scratch only: `~/curling-work/practice-shots-report/` (not committed). Fix anything found in the task that owns it, with a test, and commit there.

- [ ] **Step 1: Serve the worktree's app with staged data.** Adapt `~/curling-work/practice-shots/serve.py` (real app on in-memory fakes, practice on, FakeVerifier) to seed two accounts on one team, Sarah sharing, and two ended solo sessions of Sarah's on one watch with a published practice.json of ~20 throws: in-turn and out-turn, slide/release/set filled from Task 3's `SLIDE`/`RELEASE` lists, two throws with no slide, one with `line: null`, clips on some. Staged data only; no member's session (the repo is public).
- [ ] **Step 2: Drive it** with `scripts/cdp.mjs` in headless Chrome at 390×844 (mobile, touch on) and at 1280×900, faking the Firebase SDK through CDP Fetch as in [signed-in-browser-check]: `/practice/shots` as Sarah, then `/practice/shots?player=uid-sarah` as Alex. Check: both panels draw side by side without overflow at 390 px; group words match Task 3; unticking a session removes its throws and survives a reload; a clip plays; the teammate view has no checklist footer about sharing; "Practice shots" link on /practice and /shots.
- [ ] **Step 3: Screenshots** to the scratch folder; send the 390 px ones to the user with the hand-off.
