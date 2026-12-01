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
  data: { from: "2026-10-24", to: "2026-11-20", games: 123, hits: 902, rocks: 4759, weightRows: 17124 },   // {from, to, games, hits, rocks, weightRows} once fitted
  stone: { R: 0.142 },
  ice: { c0: 0.106697, c1: 0.00521024, v1: 0.05, k1: 0.00692338, v2: 0.15, wSat: 0.5, spinDecay: 0, struck: 2.3932, struckTau: 1.33524 },
  contact: { eFull: 0.885784, eThin: 0.962802, kappa: 0.7, mu: 1 },
  throw: { spinFactor: 1, weight: { A: 5.80401, B: 5.48036, C: 0.0420853 }, heading: { h0: -10.8875, h1: 1.27084 }, hogHeading: { h0: -4.51703, h1: 0.56837 } },
  check: { median_m: 0.0671455, p90_m: 0.548012, n: 468, date: "2026-12-01", beatsBaselines: true, inPlay: { median_m: 0.128678, p90_m: 0.530826, n: 767 }, leftPlay: { agree: 259, really: 311, sim: 302 }, draws: { median_m: 0.680616, p90_m: 1.6971, n: 1771 } },   // {median_m, p90_m, n, date, beatsBaselines, inPlay, leftPlay, draws}, or null until check.mjs runs
};
