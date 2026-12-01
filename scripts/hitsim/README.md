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

## The direct measurements

`direct_track.py` measures each hit's velocities just after the touch from detection caches;
`direct_gcs.py` runs it per video over the store's copies (a worker uploads the caches of every
VOD it analyses; live runs upload none, so live games are not measured). `direct_compare.mjs`
compares the measurements with `collide` (`direct.md`). Detection at 60 fps over a window about
each contact agreed with the 10 fps caches to under 0.25% of the incoming speed (median, 273 hits),
so the caches' rate is not a limit.
