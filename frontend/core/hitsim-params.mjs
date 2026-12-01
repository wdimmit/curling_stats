// The hit simulator's parameters. Written by scripts/hitsim/write_params.mjs;
// the values below are the seed (Hit Lab's published numbers and our own
// first guesses) until a fit replaces them. Every other hitsim module reads
// these names.
//
// Sheet frame: metres, origin at the playing house's tee, +y up-sheet toward
// the thrower, +x the thrower's right facing down-sheet. Spin w is rad/s about
// the frame's z axis; w > 0 is clockwise seen from above (an in-turn for a
// right-hander, curling toward +x).
export const PARAMS = {
  version: "2026-12-01",
  fitted: true,
  data: { from: "2026-10-24", to: "2026-11-20", games: 123, hits: 902, rocks: 4759, weightRows: 2422 },   // {from, to, games, hits, rocks, weightRows} once fitted
  stone: { R: 0.142 },
  ice: { c0: 0.106697, c1: 0.00521024, v1: 0.05, k1: 0.00692338, v2: 0.15, wSat: 0.5, spinDecay: 0, struck: 1.54059 },
  contact: { eFull: 0.867347, eThin: 0.926736, kappa: 0.7, mu: 1 },
  throw: { spinFactor: 1, weight: { c0: -1.59955, c1: 1.48358, c2: 0 }, heading: { h0: -10.8875, h1: 1.27084 } },
  check: { median_m: 0.0788906, p90_m: 0.552703, n: 468, date: "2026-12-01", beatsBaselines: true, inPlay: { median_m: 0.143966, p90_m: 0.544629, n: 767 }, leftPlay: { agree: 256, really: 311, sim: 304 } },   // {median_m, p90_m, n, date, beatsBaselines, inPlay, leftPlay}, or null until check.mjs runs
};
