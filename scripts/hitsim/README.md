# Hit simulator: fitting and checking

The hit simulator page (`/hits/try`) runs `frontend/core/hitsim*.mjs` with the values in
`frontend/core/hitsim-params.mjs`. The scripts here fit those values on league games and check
them on games the fits never saw. They write the params file through `write_params.mjs`, never
by hand, and their reports beside the data (`~/curling-work/hitsim/` below).

## Rerunning a fit

Run the steps in this order. Each one reads what the one before it wrote.

```sh
D=~/curling-work/hitsim
python scripts/hitsim/pull.py --out $D --exclude $D/exclude.txt                     # 1. timelines -> $D/tl/
node scripts/hitsim/reduce.mjs $D/catalogue.json $D/tl $D                            # 2. ice, hits, throws .jsonl
node scripts/hitsim/fit_ice.mjs $D --from 2026-10-24 --to 2026-11-20                 # 3. ice + both heading maps
node scripts/hitsim/fit_weight.mjs $D --from 2026-10-24 --to 2026-11-20              # 4. weight map
# 5. the measured hits: copy each game video's detection caches from the store, then measure
#    (for every video id of $D/tl/*.json under gs://<bucket>/detcache/)
#    gcloud storage cp -n "gs://<bucket>/detcache/<video>/*.npz" $D/detcache-gcs/<video>/
python scripts/hitsim/direct_gcs.py --hits $D/hits.jsonl --tl $D/tl --caches $D/detcache-gcs --out $D/direct-gcs.jsonl
node scripts/hitsim/fit_direct.mjs $D --direct $D/direct-gcs.jsonl --to 2026-11-20 --fade   # 6. struck ice + contact
node scripts/hitsim/check.mjs $D --from 2026-11-21                                   # 7. check on unseen hits
(cd frontend && npm run build)                                                      # 8. rebuild the site
git add frontend/core/hitsim-params.mjs src/curling_score/service/static/site.js frontend/.buildstamp.json
```

Step 9 is the commit: the params file, `site.js` and `.buildstamp.json` together.

- **The fit window and the hold-out.** The fit window is `--from .. --to` in steps 3 and 4 and
  `--to` in step 6 (the periods are named in `reduce.mjs`, `FIT` and `HOLDOUT_FROM`). Step 7's
  `--from` must come after the fits' window (`PARAMS.data.to`). check.mjs refuses one on or before it.
- **The draws check.** Step 7 also replays the held-out `ice.jsonl` rows (untouched draws that
  stopped in play, dated `--from` or later) as the page's draw plan (`planDraw`): from the row's
  `hog.x` (the long camera's x at the far hog line), its split, turn and rpm, on the fitted ice and
  maps with spinFactor 1. The distance is from the plan's target to the real rest. It writes
  `check.draws` (`median_m`, `p90_m`, `n`) and a "Draws" section in `check.md`, which also counts the
  rows left out (no hog crossing, no split/curl/rpm, a plan the weight map calls too light). The
  page quotes it after the hits sentence. It needs the `hog` field, so `ice.jsonl` must come from
  a `reduce.mjs` that writes it (step 2).
- **The check is cleared by every refit.** fit_ice, fit_weight and fit_direct write `check: null`,
  so until step 7 runs, the page says "Not yet checked against real hits." instead of quoting the
  old check.
- **Who writes the counts.** fit_ice writes `data.from`, `to`, `games` and `rocks`; fit_weight
  `weightRows`; fit_direct `data.games` and `hits`, the games and measured hits the contact was
  fitted on. So fit_direct goes after a full fit_ice.
- **The weight map (`throw.weight`, `restY`).** It says where an untouched stone thrown at a split
  would stop, `A - B (21.945/T - C T)^2`, and `speedAt` runs the ice backwards from that rest: a
  stone the map stops short of a point is too light for it. fit_weight fits it on every delivery
  with a split (`throws.jsonl`: a stone that stopped untouched by its rest, any other by its speed
  where it came into the speed zone, run on to rest), by least absolute deviations. A fit on one
  kind of outcome is biased by the selection: at the same split, hits came in 25-40% faster than
  draws, because a hit at a light split is one that got there and a draw at a heavy split one
  that stopped. The map it replaced (12-01) was the speed at 1 m, linear in 1/split, fitted on hits
  alone: on the later deliveries it put the rest a median 2.14 m off, this one 0.68 m.
- **Struck stones (`ice.struck`, `ice.struckTau`).** A stone a hit sets moving from rest slows
  along its path by a factor on the ice law (`iceStep`; `simulate` marks it and counts its age
  since the hit). The law is fitted on thrown stones, which are swept; a struck stone run on it
  from its measured state just after the hit travels about 1.6 times as far as it really does,
  and the tracks show it braking hardest over its first second (about 2.4 times the law). With
  `--fade` the factor starts at `ice.struck` and fades to 1 over `ice.struckTau` seconds; without,
  it is `ice.struck` throughout and `struckTau` is 0. fit_direct fits it on where struck stones
  came to rest, then the contact on the measured velocities with it in place. On the hold-out
  (12-01) the fading factor beat the constant one on every kind of hit's median and on the
  headline, at 2-5 cm on the worst tenth of thin and multi-stone hits, so the rerun uses `--fade`.
- **The finishes-only contact fit.** `fit_contact.mjs` fits the contact on where stones finished
  instead of on measured velocities. It is no longer a step: run after fit_direct, it would replace
  the contact fit_direct wrote.
- **The bundle carries the params.** `site.js` is built from `hitsim-params.mjs`, and
  `.buildstamp.json` hashes it. A refit without step 8 fails `tests/test_frontend_build.py`.
  Run that test on the laptop, not on this box.
- **The heading maps (`throw.heading`, `throw.hogHeading`).** fit_ice fits both. `heading` is the
  hits' start heading on split; `hogHeading` is the long camera's heading at the far hog line
  (atan of the path's sideways slope, an ice row's `hog` from reduce.mjs, toward the curl) on
  split, and draws start from it (`hitsim-draw.mjs`). The hog rows exist only in an `ice.jsonl`
  written by this version of reduce.mjs: rerun step 2 first.
- **The heading maps alone.** `fit_ice.mjs ... --maps-only` refits both `throw.heading` and
  `throw.hogHeading`, on the ice the params file already holds. It doesn't refit or rewrite the
  ice, and it replaces only the `## Throw maps` section of `ice-fit.md`. Then run steps 7–9.
- **Dry runs.** `--no-write` on steps 3, 4, 6 and 7 leaves the params file alone. `--report PATH`
  on steps 3, 4 and 6 writes the report somewhere else.

## Try this shot

On a game page, ⋯ -> "Try this shot" opens `/hits/try#shot=...` in a new tab: the house the thrower
faced, the played rock queued (a hit on the stone it struck, or a draw on its line), and the stones
as they really stopped shown faintly. Nothing is fetched: the game page puts everything in the
address (design: `docs/superpowers/specs/2026-12-01-try-this-shot-design.md`).

- **Where it lives.** `frontend/core/tryshot.mjs` builds and reads the hand-over (`shotToTry`,
  `encodeTry`, `decodeTry`, `tryFromUrl`); it is pure and goes into the game viewer's bundle, so it
  must not import `hitsim*.mjs`. The menu item is in `frontend/viewer/App.jsx`, offered for a rock
  that was seen and not hogged. The page reads the hash in `frontend/site/HitSim.jsx` (again when a
  new `#shot=` is pasted into an open tab) and `setupFromTry` (`hitsim-ui.mjs`) turns it into the
  page's set-up, with the house put in through `editHouse`.
- **The format.** `#shot=` and the base64url (no padding) of UTF-8 JSON, `{v: 1, from, house, shot,
  after, notes}`. `from` is `{url, label}`, or null when there is no way back (see below). `house`
  and `after` are rows `["r"|"y", x, y]` in the sheet frame (metres, tee origin, +y up-sheet, +x the
  thrower's right): `house` is `stones_before`, `after` the rock's result. `shot` is `{color, split,
  turn, rpm}`, each null where not recorded, plus `played` ("in-turn" / "out-turn": the turn as the
  game page names it, from the thrower's hack; absent when it can't say), plus `kind: "hit"` with
  `target` (an index into `house`) and `impact`, or `kind: "draw"` with `lineX` (x at the far hog
  line, from the line's hog crossing) or else `through` (the first track point at y <= 3 m). `turn`
  is always a right-hander's (in-turn curls right): a left-hander's rock has `played` the other way,
  and the page opens it on the right-hander's turn that curls the same way, with a note.
  `notes` are what the sender couldn't say, one per field: "Turn not recorded: in-turn.", "Spin rate
  not recorded: 10 rpm.", "Split not recorded: Hack weight." (a draw) or "...: Normal weight." (a
  hit), "The house before this rock isn't known.", "The stone this rock hit isn't in the house before
  it: ...", "Line not recorded." (`tryshot.mjs` exports them). With no split a draw opens at Hack
  (12.5 s) and a hit at Normal (9.5 s), the user's call of 12-01; the page adds the split note for
  the mode it opens in, so a hit whose target is left out (a draw) gets the Hack one.
  `decodeTry` takes only `v: 1` with a `house` array and a `shot` object; unknown fields are ignored,
  and a payload it can't read (bad, or another version) opens the page empty, as `/hits/try` does
  without a hash. Change the shape, and `v`, together.
- **What the page accepts.** The link can be written by anyone, so `setupFromTry` bounds it: a split
  outside 5-25 s is taken as not recorded (the default for the mode, and its note), rpm is clamped to
  0-30 and `lineX` to +-2.4 m, a `through` point with |x| > 2.4 m is taken as no line ("Line not
  recorded."), and only the first 16 rows of `house` and of `after` are used. A row of `house` it
  can't read, a stone outside the area that can be set up, or one `editHouse` would move more than
  15 cm (a frozen pair read too close is nudged to touching) is left out with a note, and the rest
  of the house is set up; a hit on a stone left out becomes a draw. Only the notes above are shown,
  each once (any other text is dropped), and the back link's label is cut to 80 characters.
- **The back link.** `from.url` is where "Back to the game" goes. On `/c/` (the edit address) the
  link would carry edit access to whoever it is sent, so `tryFromUrl` returns the chart's view-only
  `share_url` path with the rock's hash (null if the chart has none); `/g/` and `/s/` go back to
  themselves. Always a site path: the server's public base URL can differ from the origin the page
  was served on. The page (`backLink`) keeps a back link only if it is a path starting with one `/`
  or an http(s) address on its own origin, and drops anything else (another site, `//host`,
  `javascript:`, control characters), since the hand-over is in a link anyone can be sent.
- **Draws and the fits.** A draw starts at the far hog line (`hitsim-draw.mjs`) on a heading from
  `throw.hogHeading`, not `throw.heading`: the hits' `heading` is the heading near contact, the
  draws' is the long camera's at the hog line. fit_ice fits both (step 3, or `--maps-only`).
- **The draws check.** check.mjs (step 7) writes `check.draws`, which the page quotes: held-out
  untouched draws replayed the page's way, from the long camera's line at the hog line, with the
  row's split, turn and rpm. On the 12-01 refit (draws dated 11-21 or later): 1771 scored of 1974
  (196 with no hog crossing, 7 without split/curl/rpm), the plan's target 68 cm median and 170 cm
  p90 from where the stone really stopped.

## The direct measurements

`direct_track.py` measures each hit's velocities just after the touch from detection caches;
`direct_gcs.py` runs it per video over the store's copies (a worker uploads the caches of every
VOD it analyses; live runs upload none, so live games are not measured). `direct_compare.mjs`
compares the measurements with `collide` (`direct.md`). Detection at 60 fps over a window about
each contact agreed with the 10 fps caches to under 0.25% of the incoming speed (median, 273 hits),
so the caches' rate is not a limit.
