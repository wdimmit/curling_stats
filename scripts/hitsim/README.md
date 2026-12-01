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
node scripts/hitsim/fit_contact.mjs $D --from 2026-10-24 --to 2026-11-20             # 4. contact
node scripts/hitsim/check.mjs $D --from 2026-11-21                                   # 5. check on unseen hits
(cd frontend && npm run build)                                                      # 6. rebuild the site
git add frontend/core/hitsim-params.mjs src/curling_score/service/static/site.js frontend/.buildstamp.json
```

Step 7 is the commit: the params file, `site.js` and `.buildstamp.json` together.

- **The fit window and the hold-out.** The fit window is `--from .. --to` in steps 3 and 4 (the
  periods are named in `reduce.mjs`, `FIT` and `HOLDOUT_FROM`). Step 5's `--from` must come after
  the fits' window (`PARAMS.data.to`). check.mjs refuses one on or before it.
- **The check is cleared by every refit.** fit_ice and fit_contact write `check: null`, so until
  step 5 runs, the page says "Not yet checked against real hits." instead of quoting the old check.
- **Who writes the counts.** fit_ice writes `data.from`, `to`, `games`, `rocks` and `weightRows`
  (`--maps-only`: `weightRows` alone). fit_contact then writes `data.games` and `hits`, the games and
  hit rows the contact was fitted on (R17). So fit_contact goes after a full fit_ice.
- **The bundle carries the params.** `site.js` is built from `hitsim-params.mjs`, and
  `.buildstamp.json` hashes it. A refit without step 6 fails `tests/test_frontend_build.py`.
  Run that test on the laptop, not on this box.
- **The throw maps alone.** `fit_ice.mjs ... --maps-only` refits only `throw.weight` and
  `throw.heading`, on the ice the params file already holds. It doesn't refit or rewrite the ice,
  and it replaces only the `## Throw maps` section of `ice-fit.md`. Then run steps 5–7. The contact
  fit replays measured starts, so the maps don't enter it.
- **Dry runs.** `--no-write` on steps 3–5 leaves the params file alone. `--report PATH` on steps 3
  and 4 writes the report somewhere else.

## The direct check (optional)

`direct_track.py` (run on the laptop, against the detection caches) and `direct_compare.mjs`
measure the contact straight from tracks near the touch. See `direct.md` beside the data. They
write no params.
