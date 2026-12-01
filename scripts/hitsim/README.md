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
node scripts/hitsim/reduce.mjs $D/catalogue.json $D/tl $D                            # 2. ice.jsonl, hits.jsonl
node scripts/hitsim/fit_ice.mjs $D --from 2026-10-24 --to 2026-11-20                 # 3. ice + throw maps
# 4. the measured hits: copy each game video's detection caches from the store, then measure
#    (for every video id of $D/tl/*.json under gs://<bucket>/detcache/)
#    gcloud storage cp -n "gs://<bucket>/detcache/<video>/*.npz" $D/detcache-gcs/<video>/
python scripts/hitsim/direct_gcs.py --hits $D/hits.jsonl --tl $D/tl --caches $D/detcache-gcs --out $D/direct-gcs.jsonl
node scripts/hitsim/fit_direct.mjs $D --direct $D/direct-gcs.jsonl --to 2026-11-20  # 5. struck ice + contact
node scripts/hitsim/check.mjs $D --from 2026-11-21                                   # 6. check on unseen hits
(cd frontend && npm run build)                                                      # 7. rebuild the site
git add frontend/core/hitsim-params.mjs src/curling_score/service/static/site.js frontend/.buildstamp.json
```

Step 8 is the commit: the params file, `site.js` and `.buildstamp.json` together.

- **The fit window and the hold-out.** The fit window is `--from .. --to` in step 3 and `--to` in
  step 5 (the periods are named in `reduce.mjs`, `FIT` and `HOLDOUT_FROM`). Step 6's `--from` must
  come after the fits' window (`PARAMS.data.to`). check.mjs refuses one on or before it.
- **The check is cleared by every refit.** fit_ice and fit_direct write `check: null`, so until
  step 6 runs, the page says "Not yet checked against real hits." instead of quoting the old check.
- **Who writes the counts.** fit_ice writes `data.from`, `to`, `games`, `rocks` and `weightRows`
  (`--maps-only`: `weightRows` alone). fit_direct then writes `data.games` and `hits`, the games and
  measured hits the contact was fitted on. So fit_direct goes after a full fit_ice.
- **Struck stones (`ice.struck`).** A stone a hit sets moving from rest slows along its path by
  `ice.struck` times the ice law (`iceStep`; `simulate` marks it). The law is fitted on thrown
  stones, which are swept; a struck stone run on it from its measured state just after the hit
  travels about 1.6 times as far as it really does. fit_direct fits the factor on where struck
  stones came to rest, then the contact on the measured velocities with that factor in place.
  Over the first second after a hit the tracks show more still (about 2.3 times): a factor that
  fades over ~1.5 s fits the finishes about 2% better than one constant factor, which was kept.
- **The finishes-only contact fit.** `fit_contact.mjs` fits the contact on where stones finished
  instead of on measured velocities. It is no longer a step: run after fit_direct, it would replace
  the contact fit_direct wrote.
- **The bundle carries the params.** `site.js` is built from `hitsim-params.mjs`, and
  `.buildstamp.json` hashes it. A refit without step 7 fails `tests/test_frontend_build.py`.
  Run that test on the laptop, not on this box.
- **The throw maps alone.** `fit_ice.mjs ... --maps-only` refits only `throw.weight` and
  `throw.heading`, on the ice the params file already holds. It doesn't refit or rewrite the ice,
  and it replaces only the `## Throw maps` section of `ice-fit.md`. Then run steps 6–8.
- **Dry runs.** `--no-write` on steps 3, 5 and 6 leaves the params file alone. `--report PATH` on
  steps 3 and 5 writes the report somewhere else.

## The direct measurements

`direct_track.py` measures each hit's velocities just after the touch from detection caches;
`direct_gcs.py` runs it per video over the store's copies (a worker uploads the caches of every
VOD it analyses; live runs upload none, so live games are not measured). `direct_compare.mjs`
compares the measurements with `collide` (`direct.md`). Detection at 60 fps over a window about
each contact agreed with the 10 fps caches to under 0.25% of the incoming speed (median, 273 hits),
so the caches' rate is not a limit.
