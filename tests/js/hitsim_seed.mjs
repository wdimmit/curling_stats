// A frozen copy of the hit simulator's seed parameters. frontend/core/hitsim-params.mjs is
// rewritten by every fit, so a test that pins a value derived from the parameters reads
// this instead.
const freeze = o => Object.freeze(Object.fromEntries(
  Object.entries(o).map(([k, v]) => [k, v !== null && typeof v === "object" ? freeze(v) : v])));

export const SEED = freeze({
  version: "seed", fitted: false, data: null,
  stone: { R: 0.142 },
  ice: { c0: 0.075, c1: 0.012, v1: 0.05, k1: 0.004, v2: 0.15, wSat: 0.5, spinDecay: 0 },
  contact: { eFull: 0.90, eThin: 0.78, kappa: 0.5, mu: 0.3 },
  throw: { spinFactor: 1.0, weight: { A: 5.8, B: 5.5, C: 0.042 }, heading: { h0: 1.5, h1: 0 },
    hogHeading: { h0: -1.0, h1: 0.3 } },
  check: null,
});
