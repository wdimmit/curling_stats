# Hit simulator: design

2026-11-30. A page where a player sets up stones in the house, calls a hit (which stone, where on
it, what weight, which turn) and watches what happens: every stone that gets hit, and where all
of them come to rest on our ice. It is tuned on the rocks our charts have already measured.

## Why

The user wants **a tool for players to try a shot without throwing it.**

It was prompted by Broomstones Curling Club's "Curling Hit Lab"
(https://claude.ai/artifact/5MXKYs1ud1uTeGe8XrQfyz, a public page by someone outside the club).
That page models one stone hitting one stationary stone, fitted to 482 hits filmed by Broomstones'
overhead cameras. It draws the stones on straight lines at constant speed after contact, and it
leaves the ice ("the slowing and the curl") to "a separate study". The user asked for ours to
**work for all hits, not just drag**: any hit, followed through to where everything stops.

The user narrowed it further: **only the house end of the sheet**. The player picks **the impact
point, the weight and the rotation** rather than a full shot from the hack.

### The Hit Lab's model, which ours extends

Equal stones, one at rest, momentum and angular momentum conserved through a ~1 ms contact:

- head-on push `Jn = ½(1 + e) · v · cos(cut)`
- slide at the contact `s = v · sin(cut) + ω · R` (the spin term adds when the shooter's edge turns
  with the cut's slide)
- sideways push `Jt = s / k`, `k = 2(1 + 1/κ)`, capped at `μ · Jn` if the contact slips
- the struck stone leaves along `Jn·n + Jt·t`; the shooter keeps `v − (Jn·n + Jt·t)`
- both stones' spin changes by `Jt / (κR)` in the same sense (the "gear effect")
- their measured values: `e` ≈ 0.90 on full hits falling to 0.78 on thin ones (near-frozen stones
  bounce less), `κ = I/mR²` 0.48–0.51, `μ` ≥ 0.3. On 50 direct hits the shooter kept 4–8% of its
  speed (median 5.8%) and stopped within 0.3–0.4 s, median 1.7 cm past contact.

These are a good starting point and a baseline to beat, not a substitute for our fit.

## What we have

Every hosted chart's `timeline.json` (schema 10). Positions are sheet metres with the origin at
the playing house's tee, `+y` up-sheet toward the delivery end, `+x` to the right facing
down-sheet. Per shot:

- `stones`: the house **after** the shot. The house before a shot is the previous shot's `stones`.
- `house_delta`: `added` (the thrown stone's rest), `removed` (stones that left play, with their
  last position) and `moved` (each with `from_x/from_y` and its new `x/y`).
  `delivered_stone_index` points at the thrown stone in `stones`, or is null if it left play.
- `track`: the thrown stone through the house panel, `[[t, x, y], ...]` at ~10 Hz.
- `long_split_s`: hog-to-hog time, the "split" players see for every shot.
- `spin.rpm`: rotation at release from the long camera (schema 9+). `line.curl` is the way it
  curled (`left`/`right`), which gives the sense of rotation.
- `shot_type` (auto-classified), `v_hog_m_s`, `t_rest_s`.

Counted on the 227 games played since 10/20 that sit in `~/curling-work/similar-throws/tl`
(about a third of the season's ~700 hosted games):

- 22,209 rocks. 8,833 moved or removed at least one stone: 6,676 struck one, 1,670 two,
  487 three or more. 4,199 only removed stones (no rest position for the struck stone).
- Nearly every hit has a track (8,786), a split (8,493) and an rpm (8,447). In 8,023 the track
  comes within 0.43 m of a struck stone's start, so the contact can be located. The track runs a
  median 1.8 s past that point (p10 0.1 s, p90 6.2 s).
- 11,130 untouched draws and guards.
- Hits split 9.0 / 11.0 / 13.8 s hog-to-hog (p10 / p50 / p90). Release rpm is 5.9 / 10.2 / 16.1
  for hits and much the same for draws.

**What we don't record** is any struck stone's path between its start and its rest. The
detection cache does: `detect/cache.py` stores every stone the overhead model saw in each panel
frame (`x_m`, `y_m` per colour) as `.npz` files keyed by a digest. Only the stand-in laptop's
caches are reachable today (`administrator@100.80.66.81`):

- `/data/wdd/standin-cache` and `/data/wdd/standin-cache-2`: 61 videos with 477 detection files
  (~1 GB), written 11/15–11/20 by the current pipeline while the laptop stood in for the Ryzen.
  These games have spin and match their hosted timelines. Panel setups are cached beside them.
- `/data/wdd/curling-cache`: the laptop's old cache from when it was the main worker. It has 62
  videos and 4,862 detection files, all from September and October: older pipeline versions,
  mostly no spin, and the test-harness games.

The Ryzen holds the rest but has not answered since about 11/16, and still didn't on 11/30.

## Goals

- A page where a player can:
  - set up red and yellow stones anywhere from the back line to the hog line, guards included
    (the user chose this, 11/30)
  - pick the stone to hit, the point on it where contact happens, the weight and the turn
  - watch the result: the shooter, every stone hit directly or in a chain, stones slowing and
    curling to rest, and stones leaving play.
- **One outcome per throw**: where the stones most likely finish.
- The ice and the contact are tuned on our own rocks.
- A written check on hits the tuning never saw. It says how far the simulated stones finish from
  the real ones, and it compares that against the Hit Lab's numbers and against a "perfect"
  collision.

## Non-goals (for now; the user may come back to each)

- **A spread of outcomes.** The user chose one outcome "but revisit later". Keep the engine
  deterministic and seedable so a spread can be added by running it many times.
- **Loading a position from a real game.** Start from a blank house. A "try a shot here" button on
  a chart's shot is a later step.
- **The full shot from the hack.** No delivery, no line of delivery, no hog-line play.
- **Sweeping.** We cannot see it. The ice is tuned on rocks swept the way people normally sweep.
- **Ice by sheet, night or week.** One set of ice numbers to start (see Design §3).
- **Fetching more video.** The user: "we can go back and get more video later if we need it."
- UI polish. The user: "Let's not focus too much on the UI yet. You can use your judgment for now
  and we'll refine later."

## Anti-goals (a failure even if it works)

- **Confidently wrong.** A smooth animation that looks authoritative but finishes stones far from
  where real ones go. The check on unseen hits must exist before the page is shown to players.
- **A model fitted to our data quirks rather than to stones.** For example, the overhead panel's
  scale collapsing up-sheet (below), or `house_delta` pairing mistakes.
- **A physics that can only replay what happened.** A model trained to map inputs straight to
  outcomes can't handle a position nobody has played, or chains of stones. It must be a
  simulation.
- **Two engines that disagree.** One physics module serves both the page and the fitting.

## Constraints

- **The overhead panel's along-sheet scale is wrong beyond the house.** `PanelCalib.to_sheet` uses
  one `px_per_m`, which is right only near the tee. Measured on `VXU9xwmugRg`: apparent 2.9 m is
  really 2.94, apparent 3.9 is 4.64, apparent 4.5 is 6.32. Track points also read 10–20 cm toward
  the centre line near the panel's far edge.
  - Treat `track` points and stone positions as trustworthy only up to an apparent `y` of about
    3 m. Hits with a contact or a struck stone beyond that are excluded from fitting and checking
    in this version.
  - That is 1,330 of 8,833 hits (15%) by starting stone, and about 20% by contact point.
  - The correction exists: branch `lens-house` (`geometry/lens.py`, a per-panel lens map from the
    button to the hog paint, not merged). Applying it offline to hosted games so guard hits can be
    tuned and checked is a follow-up, not part of this build.
  - (Memory: overhead-panel-scale-is-nonlinear, lens-house-branch.)
- **`house_delta` has known gaps.** About 16 of 135 hits checked in September had no track point
  near any disturbed stone (a small move not counted, a bad pairing, a rest stone matched to the
  wrong rock). The contact rule in `frontend/core/line.mjs` (`struckStones`, `curlEnd`) is the
  existing definition: first track sample within `2R + 0.10 m` of a disturbed stone. Hits where
  it finds no contact are excluded, not guessed.
- **Only our club's games.** Other clubs' tests (Cincinnati, DFW, Swift Current and others) have
  different ice and cameras. Use Granite league games (fours and doubles), not practice
  sessions. Schema 9+ (spin) only.
- **No VOD downloads.** The direct check uses only detection files already cached on the
  stand-in laptop. That laptop is the live stand-in worker, so work there runs outside league
  hours, at low priority, in a container with a memory cap, and never evicts anything from the
  cache.
- **Tests OOM on this dev box.** Run the test suite on the laptop in a capped container.
- **Shared checkout.** Other sessions commit here. Work in a worktree and stage only your own
  files.
- **Durable storage.** Scripts go in the repo (`scripts/hitsim/`). Pulled data and fit outputs go
  in `~/curling-work/hitsim`, never `/tmp` or a session scratchpad, which have been wiped before.
- **Fetching timelines.** `/api/games` pages give the catalogue, and each game's timeline comes
  from `/g/{sid}/timeline.json`. Fetch timelines one at a time, since parallel fetches got 503s.
  `~/curling-work/similar-throws/extract.mjs` is a working example.
- **Use our stone radius**, `STONE_RADIUS_M = 0.142`, and the sheet geometry in
  `geometry/constants.py` (`THROUGH_BACK_Y_M = -1.971`, `SIDELINE_ABS_X_M = 2.233`), not
  Broomstones' 0.1455.

## Approaches

The engine itself has one sensible form: stones as discs that slide, slow and curl on the ice and
exchange impulses when they touch, run in the browser. A model trained to predict outcomes
directly was ruled out (anti-goals). The ice part is tuned from the untouched draws and guards in
every approach. What differs is **how the contact (bounce and grip) is tuned**:

- **A. Tune to where stones finished.** Replay every real hit from its real start and adjust the
  bounce and grip until the simulated stones finish where the real ones did.
  - For: uses all ~700 games with no video work, and targets exactly what the player sees.
  - Against: indirect. A stone's finish mixes the hit with the ice afterwards, so a wrong bounce
    can hide behind a wrong ice. Sweeping after hits adds noise.
- **B. Measure the hit itself, as Broomstones did.** Follow every stone through the second after
  contact using the cached per-frame detections, and fit the contact to those speeds and angles.
  - For: separates the hit from the ice.
  - Against: only about 60 recent games are cached where we can reach them today. Detections are
    10 fps, so a 2 m/s stone
    moves 20 cm between frames. Players crowd over hits and hide stones.
- **C. A, checked with B.** Tune on all games by finish position, then measure the contact
  directly on the cached games to check it.

**The user chose C** ("we can go back and get more video later if we need it"). A gives the most
data and tunes exactly what the player sees. B catches the case where the bounce and the ice are
covering for each other.

## Design

### 1. The engine: `frontend/core/hitsim.mjs`

A pure module with no DOM and no React. It takes a house state, a throw and a parameter set, and
returns the frames to draw and the final state. It is deterministic.

- **State.** Each stone has a colour, position, velocity and spin (signed rad/s). Stones not
  moving are at rest and cost nothing.
- **The ice** acts on each moving stone between contacts:
  - slowing along its direction of travel, as a function of speed. It rises at low speed: the
    Hit Lab saw a creeping shooter stop about 3× faster than ordinary ice slowing.
  - a sideways push toward the side its spin curls it, as a function of speed and spin. The
    functional form is the builder's choice, fitted in §3. It must handle a stone with very
    little spin, as struck stones often have, without inventing a large curl.
  - spin slowing over time.
- **Contacts** use the Hit Lab equations above, applied pairwise whenever two discs overlap, with:
  - `e` a function of the cut (fitted)
  - `κ`, `μ` fitted
  - the gear-effect spin exchange.

  Chains (a stone hitting a stone that hits another) fall out naturally. Stones that are touching
  or nearly frozen must not explode or tunnel. Resolve simultaneous contacts by repeated pairwise
  impulses until none is approaching. A separate `e` for near-frozen contacts is allowed if the
  data support it.
- **Leaving play.** A stone is removed the moment it touches a side line (`|x| > 2.233`) or is
  completely across the back line (`y < −1.971`). Removed stones take no further part.
- **Stopping.** The run ends when every stone is below a small speed. The integrator is the
  builder's choice (fixed small step or event-driven contacts), as long as page and fitter share
  it and results don't change visibly when the step is halved.
- **Parameters** come from `frontend/core/hitsim-params.json`, written by the fitter (§3), never
  hand-edited. The file records the data range, the game count and the fit date.

### 2. From the player's inputs to a throw

The player chooses:

- **Target stone and impact point.** A point on the target's edge, which fixes the cut (how much
  of the rock is taken) and the side. The page shows it as "how much rock" as well.
- **Weight**, as a hog-to-hog split in seconds. That is the number every shot on the site already
  shows players. Named marks (tap, control, normal, peel, say) sit beside the scale as guides.
  Their positions are a placeholder for the user to refine; label them as approximate.
- **Turn**: in-turn or out-turn for a right-handed thrower, drawn with a clockwise or anticlockwise
  arrow so it's unambiguous. Spin rate defaults to the club's typical release rpm (~10) and has a
  slider, in the same rpm the site shows per shot.

These become the shooter's state at contact:

- **Speed at the impact point.** Fitted from real hits: the split against the track's speed where
  the stone passes that `y`. This keeps the hog-to-house part out of the trusted-zone problem.
  It's simply what our hits did. For an impact point above the trusted zone (a guard), run the
  fitted slowing law back from the nearest trusted `y`. It's the same ice, a metre or two further
  up.
- **Heading at contact.** The direction a rock of that weight and turn is travelling when it gets
  there: the curl it has picked up. Take it from the fitted ice, run from the hog line, or from
  hits' tracks near contact. The builder chooses and checks one against the other.
- **Spin at contact.** The chosen rpm times a fitted factor. We only measure spin at release; the
  factor absorbs both the slowing and any camera bias.
- **Blocked approach.** If the shooter's path from the hog line into the impact point would touch
  another stone first, the page says which stone is in the way and does not throw. A "throw
  anyway" option plays it out from the real path and hits the blocker.
  Superseded 12/01 (docs/superpowers/specs/2026-12-01-hits-from-the-hog-line-design.md): every hit
  is played from the hog line, and a blocked line plays off the stone in the way.

### 3. Tuning (offline): `scripts/hitsim/`

1. **Pull.** Fetch this season's Granite league timelines (schema 9+) into
   `~/curling-work/hitsim/tl/`. Reduce them to two files: one row per untouched draw or guard, and
   one per hit. A hit row holds:
   - the house before the shot
   - the shooter's track
   - the contact sample and the shooter's velocity just before it (fitted over the track points
     inside the trusted zone)
   - the split, rpm and curl sense
   - where each stone finished, and which left play.
2. **Hold out.** Every game played from 11/21 on is reserved for the check (§5) and never used
   in fitting. Hold out whole games, because a team's rocks share a game. None of these games is
   in a reachable detection cache, so the direct check (§4) never touches them, even if its
   fallback ends up fitting the contact. If that leaves fewer than about 1,000 held-out hits,
   extend back by whole nights, skipping any game whose detections are cached. *(My call, made
   after the reviewer asked; see the notes at the end.)*
3. **Fit the ice** on the untouched rocks: their tracks inside the trusted zone and their rests.
   Fit the slowing and sideways laws and the spin factor. One parameter set over the most recent
   ~4 weeks before the hold-out, because the ice curled about 13% less over October and the
   newest weeks are what players face now. Record the chosen window in the params file.
4. **Fit the contact** (approach A). Replay each hit:
   - Start from the house before it and the shooter's measured state just before contact.
   - Run the engine.
   - Score the finish of the shooter and of every struck stone against where they really
     finished, with a robust distance (Huber or similar).
   - A real "removed" stone scores by how far the simulated one is from leaving play, and zero if
     it left.
   - A stone the simulation moves that really stayed put costs its displacement.

   Fit `e(cut)`, `κ`, `μ` and, if needed, a low-speed ice adjustment. Start from the Hit Lab's
   values.
5. **Exclude**, with counts reported for each reason:
   - hits with no contact found
   - a contact or struck stone beyond the trusted zone (guard hits; see Constraints)
   - `house_delta` with arrivals other than the shooter
   - flagged, practice or other-club games.
6. **Write** `frontend/core/hitsim-params.json`, plus a fit report in `~/curling-work/hitsim/`:
   parameter values with resampled ranges (resample whole games), counts, and exclusions.

The fitter imports `hitsim.mjs` itself (Node), so the page and the fit cannot drift apart.

### 4. The direct check (approach B, on cached games)

On the ~60 games in the stand-in laptop's `standin-cache` and `standin-cache-2` (11/15–11/20).
October games in the old `curling-cache` may be added if they have spin and their cache keys
match. **Never run detection on the stand-in.** If a game's cache key misses (for example
because its setups had to be rebuilt from the published, rounded `calibration`), skip that game
and count it. Use the setups cached beside the detections where they exist.

- **Follow the stones.** For each hit with a located contact, follow every moving stone through
  the detection frames for about a second after contact.
- **Estimate.** Work out the speeds and directions just after contact. Report:
  - the shooter's leftover speed on near-full hits (Broomstones: 4–8%)
  - the struck stone's direction relative to the line of centres (the drag)
  - the angle between the two stones' paths
  - each by cut.
- **Compare** these with what the fitted engine predicts for the same incoming state.
- **Plumbing.** Map a game's video to its detection files with the same key logic `replay_end.py`
  uses, and rebuild the panel setups from the timeline's `calibration` block, as that script
  does.

If the direct measurements disagree clearly with the fitted contact, the A fit is trading bounce
against ice. In that case fit the contact from the direct measurements and use finishes only for
the ice. Bring that result back to the user before shipping. If more video is needed, ask the user
first; that is "later" in their words.

### 5. The check on unseen hits

On the held-out games, replay every hit as in §3 step 4 with the final parameters, and report:

- median and 90th-percentile distance between simulated and real finish, for the shooter and the
  struck stones
- whether each struck stone that really left play also left in the simulation, and the reverse
- the same broken down by kind of hit: single takeout, two or more stones moved, hits on a stone
  touching another, thin vs full.

Compare against two baselines on the same hits, both using our fitted ice: (i) the Hit Lab's
published contact numbers, and (ii) a perfect collision (`e = 1`, no grip).

The report goes to the user before the page is shown to players. The page carries a short,
plain note of how close it typically gets, taken from that report.

**When to stop fitting and report** *(my call; there is no accuracy bar from the user yet)*. The
first report goes to the user as soon as the fit beats both baselines on the unseen hits. Don't add
model terms (more ice terms, a separate bounce for frozen stones, a contact fit from the direct
check) before that checkpoint unless they're needed to beat the Hit Lab baseline. If the fit
can't beat it, report that rather than iterating without end. The user decides from the report
whether it's good enough to show players.

### 6. The page

UI calls are the builder's for now; the user will refine them.

- **Where and who.** A page on the site at `/hits/try` (name is the builder's call), for signed-in
  members like the other club tools. It reuses the viewer's house drawing (`frontend/core/house.mjs`,
  `viewer/House.jsx`).
- **Set up.** Tap to add a red or yellow stone, drag to move it, drag it off the sheet to remove
  it. A clear-house button. The view runs from the back line to the hog line, so guards can be
  placed and hit.
- **Guards are simulated but not yet checked** (the user's choice, 11/30). Any throw whose target,
  impact point or any moved stone is above an apparent 3 m from the tee shows a small, plain note:
  hits up there aren't checked against real ones yet. The physics is the same everywhere on the
  ice; only the check is missing.
- **Pick the hit.** Tap a stone to make it the target, then tap a point on its edge for the
  impact point. Show the approach line into it and a small "how much rock" readout. Controls for
  weight, turn and rpm.
- **Throw.** Animated in real time, with a replay button. Final positions stay drawn. Stones that
  left play are listed as gone. A "back to set-up" restores the house from before the throw.
- **Devices.** Phone and desktop. The user's phone is Firefox for Android, so check touch on it.
  Use the site's phone query (`PHONE_QUERY`) for layout. A headless phone check at 390×844 is the
  usual way to see it.

### 7. Testing

`hitsim.mjs` gets Node tests, run through the existing JS test route (as `tests/test_viewer_js.py`
does):

- a head-on hit at `e`, where the shooter keeps `(1 − e)/2` of its speed
- momentum conserved through every contact
- spin exchange as the formula gives
- a stone stops, and a stone on a curling path curls toward its spin side
- a stone leaving at the side line and through the back line
- a three-stone chain
- touching stones hit together don't tunnel or gain energy
- the result unchanged at half the step.

The fitter's reduction gets tests on a small fixed timeline. Tests run on the laptop (Constraints).

## Left to the builder

- The functional forms of the ice slowing, sideways push and spin slowing, and the integrator.
- How heading at contact is computed (§2), as long as it's checked against real tracks.
- The optimiser, the robust loss and its scale.
- The page's layout, names and styling, and the weight marks' placeholder positions.
- The route name.

## To revisit with the user later

- Tuning and checking guard hits: apply the `lens-house` lens map to hosted games, then drop the
  page's "not yet checked" note once guard hits pass the same check.
- A spread of outcomes instead of one.
- "Try a shot here" from a real game's position.
- Ice by sheet or by week ("tonight's ice").
- More video, if the direct check says the finish-based fit can't be trusted.
- Where the named weight marks belong.
