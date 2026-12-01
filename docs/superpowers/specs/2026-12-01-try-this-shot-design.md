# Try this shot: open the simulator on a played rock

Date: 2026-12-01. Builds on the hit simulator (`docs/superpowers/specs/2026-11-30-hit-simulator-design.md`,
branch `hit-sim`, not merged or deployed).

## Intent

A review tool. Someone looking at a game on the site picks a rock and opens the simulator on the
house the thrower faced, with the shot actually played queued up: same target or line, same weight,
same turn. They throw it to see what the simulator makes of it beside what really happened, then
change it -- a different weight, line, turn or target -- to see what else was on.

Because 60% of rocks moved no stone (draws, guards, stones through the house; 40% of 49,647 rocks
moved one), the simulator must play draws as well as hits, or most played shots could not be
replayed. The user chose that over a hits-only first version.

## Goals

1. **An entry on the game page.** "Try this shot" in the ⋯ menu acts on the rock on screen, on every
   hosted game surface (`/c/`, `/s/`, `/g/`). It opens the simulator in a new tab.
2. **The house the thrower faced.** The simulator opens with the stones that were in play just
   before that rock (`stones_before`, as `buildGameView` gives it), as the game page shows them
   (with the chart's own corrections applied).
3. **The played shot, queued.** Its colour, its split, its turn and spin rate, and:
   - if it moved a stone: hit mode, the first stone it struck as the target, the impact point where
     it really touched;
   - otherwise: draw mode, the line it really came in on.
   Pressing Throw replays it as the page plays any throw.
4. **What really happened, alongside.** The house after the rock drawn faintly over the result
   ("where they really stopped"), so the replay compares at a glance.
5. **Draws in the simulator,** for anyone, not only from a game: a draw mode beside hit mode.
6. **A way back.** A link to the game at that rock.
7. **Draws checked like hits.** check.mjs replays held-out draws the way the page would and reports
   how far their rests are from the real ones; the page's accuracy note quotes draws too.

## Non-goals

- The delivery: the simulator still starts at the far hog line. No release, no hack.
- Sweeping as a control, and a spread of outcomes (both deferred earlier).
- Throwing the next rock from the result ("play on"), and sequences of shots.
- Other entry points: the Whole end dialog, the My shots list, the Watch page. Later, if wanted.
- Changing the game's chart from the simulator.

## Anti-goals

- No new server route or API, and no change to what any page reveals: everything handed over is
  already on the game page the person is looking at.
- The existing `/hits/try` (open empty, set up by hand) keeps working as it does.

## What the person sees

On the game page, ⋯ → **Try this shot**. A new tab opens:

```
 curling.dimmit.net   All games   Try a shot
 ← Back to the game: End 4 · Rock 7 (red)
 The shot as played: red, 12.5 s, in-turn 11 rpm.  Faded stones: where they really stopped.
 [Throw]   [ Hit | Draw ]                                      [Clear]
 ┌──────────────── sheet (house end) ────────────────┐
 │   stones as before the rock;  draw target / hit target and impact point;   │
 │   the approach from the hog line, dashed                                   │
 └────────────────────────────────────────────────────┘
 Colour  [Red] [Yellow]
 Weight  12.5 s hog to hog   [slider with the named weights]
 Turn    [In-turn ↻] [Out-turn ↺]     Spin 11 rpm
```

After Throw, the run plays as now (handles turning), with the real "after" house in faint outline.
Replay, Back to set-up and Clear behave as now. Clear also drops the queued shot and the ghosts.

## Approaches (the user picked A)

- **A. The game page hands the shot over in the link.** The game page already holds the whole game,
  so it works out the house and the shot and opens `/hits/try#…` with them in the address. Works on
  every game surface including private and view-only charts, links can be shared, no server change;
  long addresses (a few hundred characters).
- B. The simulator loads the game itself (`/hits/try?game=…&end=…&rock=…`): short links, but the
  simulator fetches and reads whole timelines, and private charts need their own access rule.
- C. The simulator inside the game page as a tab or dialog: never leave the game, but the
  simulator's controls would have to live in the game page's bundle too, and a phone has little room.

## Design

### A shot is a line, a weight and a turn

A throw is a stone at the far hog line (y = `HOG_Y`) with a position, a heading and a speed. Two ways
to set it:

- **Hit** (as now, unchanged): a target stone and an impact point. `planThrow` solves the line that
  reaches that contact, and the run starts at the contact (`plan.shooter`), so the hit lands exactly
  where it was aimed; a stone in the way is the "blocked" warning, and "Throw anyway" runs it from the
  hog line, as today. (Starting every hit at the hog line was considered and dropped: the approach is
  found by running the ice backwards, which does not retrace exactly, and a thin hit could miss.)
  Superseded 12/01 (docs/superpowers/specs/2026-12-01-hits-from-the-hog-line-design.md): every hit
  is now played from the hog line. Measured, the run lands within 5 mm of one from the contact and
  no thin cut misses; a blocked line plays off the stone in the way; a hit whose path from the hog
  line would cross the side line is "off-sheet".
- **Draw** (new): a line and a weight, run in `simulate` from the hog line, so whatever it meets on
  the way, it meets. The line is the stone's x at the far hog line, `lineX`. The heading there comes
  from a new **hog-line heading map**, `throw.hogHeading` (below), the speed from the weight map
  (`speedAt(split, HOG_Y)`). (The existing `throw.heading` is the heading near contact, fitted at
  y <= 1 m: at the hog line it gives 4.4–9.4° toward the curl where real draws come in at 2.1–4.0°,
  and runs drift 15–25 cm too far sideways. Measured by the builder check on ~6,000 untouched
  draws, 12-01.) The ice is the same everywhere across the sheet, so an untouched run's
  shape doesn't depend on x: its rest is `(lineX + dx, HOG_Y + dy)` for a path offset `(dx, dy)` that
  depends only on split, turn and rpm.
  - **The target marker** is that untouched rest: where this draw would stop if nothing were in the
    way. Dragging it sets `lineX` (from its x) and the split (from its y, solving the offset's dy:
    monotone in the split; `restY` gives a first guess). The weight slider changes the split with
    `lineX` kept, so the target slides along its line. Turn and spin changes keep `lineX`.
  - The approach (dashed) is drawn from the hog line to the target.
  - A draw the weight map stops before the hog line can't be thrown; the slider's light end must
    reach a guard's weight (rests up to about 3.3 m need splits to about 16.5 s; the slider is 7–15 s
    today).

### The hog-line heading map (`throw.hogHeading`)

The heading at the far hog line, degrees toward the curl, against the split: `h0 + h1 * split`, like
`throw.heading`, fitted by least squares on untouched draws (reduce.mjs's draw rows, or rows it gains
for this) whose long-camera path (`shot.line.path`, `[y, x]` pairs in the house end's frame) crosses
the far hog line: each one's heading is the path's direction there, signed toward its curl. Fitted in
fit_ice's maps step beside `throw.heading` (so `--maps-only` refits both), with a game bootstrap, and
reported in ice-fit.md's maps section. The draw planner uses it; hits keep `throw.heading`.

Whether the house-fitted ice also curls a stone right from the hog line is not refitted here: run
from the hog with a heading of 0 it moves 0.12–0.24 m sideways to rest, real draws 0.53–0.78 m, and
the real hog-line headings may make up the difference. check.draws measures the result; a curl refit
over the whole path is a later step if it shows a gap.

### The played shot, from a rock (a pure core module, used by the game page)

From the rock's view shot (`frontend/core`, no DOM, tested under node):

- **house**: `stones_before` (colour, x, y).
- **colour, split, turn, rpm**: `shot.color`, `shot.long_split_s`, `turnOf(shot)` (line.mjs),
  `shot.spin.rpm`.
- **hit** when `struckStones(shot)` is non-empty and `curlEnd(shot)` places a hit: target = the
  stone of `stones_before` nearest the first struck stone's place before the throw (its colour,
  within 0.10 m, as reduce.mjs matches them); impact angle = the direction from that stone's centre to
  the shooter at contact (`curlEnd`'s point).
- **draw** otherwise: `lineX` is where the long camera's path (`shot.line.path`) crosses the far hog
  line (interpolated; it does on 84% of thrown rocks). Without one, the first overhead track sample
  inside the trusted zone (y <= `TRUSTED_Y`, 3.0 m), with the page's own path shape run back to the
  hog line: `lineX = x1 - dx(hog→y1)` for the split, turn and rpm, by the same translation argument.
  Not the overhead's first sample: it sits at an apparent 4.5–4.8 m, where the panel's scale has
  collapsed (an apparent 4.5 m is about 6.3 m on the sheet).
- **after**: `shot.stones`, the house after the rock, for the ghosts.
- **from**: the address of the game at this rock (its `#e=&s=` hash), and a label ("End 4 · Rock 7
  (red)", as the flag dialog and the house image name it). On the editable surface (`/c/`) that is
  the chart's view-only address (`doc.chart.share_url`, as the "View-only link" item builds it), so a
  shared simulator link never carries edit access; `/s/` and `/g/` use their own address. A `/c/`
  chart with no share address gets no back link.

### The hand-over link

`/hits/try#shot=<base64url of JSON>`, JSON like

```
{ "v": 1,
  "from": { "url": "/g/s_…/#e=3&s=6", "label": "End 4 · Rock 7 (red)" },
  "house": [["r", 0.12, -0.31], ["y", -0.84, 1.02], …],          // metres, to the cm
  "shot": { "color": "red", "split": 12.54, "turn": "in", "rpm": 11.4,
            "kind": "hit", "target": 2, "impact": 1.274 },        // or "kind": "draw", "lineX": 0.31
  "after": [["r", …], …],
  "notes": ["spin not recorded"] }
```

Unknown fields are ignored; a malformed or missing hash opens the page empty, as now. The page keeps
the queued shot in its own state; editing the set-up doesn't rewrite the address.

### The game page entry

`Try this shot` sits in the ⋯ menu beside Save house image, shown for a rock that was thrown
(`!missing`), on hosted surfaces only (the local file viewer has no `/hits/try`). It opens a new tab.

### The simulator page

- Title "Try a shot" (route `/hits/try` unchanged). Header links as now.
- A Hit | Draw switch. Hit mode works as now; draw mode as above. A queued shot sets the mode.
- The back link, the "as played" line, the ghosts and any notes show only for a page opened from a
  game.
- Members only, as now. A person signed out sees the sign-in card; the queued shot must survive
  signing in (the hash must still be there after the sign-in flow returns).

### Edge cases

- **No spin recorded** (old games, schema < 9, or no rpm): in-turn, 10 rpm, and a note.
- **No split:** a draw opens at Hack weight (12.5 s) and a hit at Normal (9.5 s), with a note that
  says which (user decision, 12/01). A hit that opens as a draw (its target left out) gets Hack.
- **House not known** (`state_known === false`, a joined-late first end): open with what there is
  and a note.
- **A stone outside the placeable area:** dropped, with a note (the set-up's existing limits).
- **The hit's target not found** (the struck stone isn't in `stones_before`): open as a draw along
  the track's line, with a note.
- **No line** (no long-camera path across the hog and no overhead sample inside 3 m): draw mode,
  `lineX` 0, and a note.
- **The page's replay of a hit is invalid** ("behind", "too light"): show the page's message as now;
  the ghosts still show.

### Checking it works

- The core module: unit tests on fixture rocks (a hit, a draw, a guard, a through, a rock with no
  spin, an unknown house), including the round trip through the link encoding.
- The draw planner: an untouched draw stops at its target; `lineX` is kept across weight and turn
  changes; a played draw's replay starts at the long camera's hog-line x.
- The hog-line heading fit recovers known values on synthetic paths.
- check.mjs: held-out untouched draws replayed the page's way (split, `lineX` as above, turn, rpm),
  their rests against the real ones (median, p90, n); written to `check.draws`; the accuracy note
  quotes them. There is no bar draws must clear to be offered: the user asked for draws, and the
  note says how close they come.
- In a browser at phone and desktop size: from a game page, Try this shot opens the page with the
  house and the queued shot, Throw replays it, Back returns to the rock.

## Left to the builder

- The link's exact field names and rounding, within the shape above.
- The draw target's look, and how a tap on the ice behaves in draw mode (move the target) versus hit
  mode (place a stone).
- The slider's new light end and how the named weights sit on it.
- The accuracy note's wording for draws.
