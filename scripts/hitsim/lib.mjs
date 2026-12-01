// Shared helpers for the hit simulator's fitting scripts: reading the reduced rows,
// date windows, a derivative-free minimiser, the Huber loss and a game bootstrap.
import fs from "fs";

// One JSON value per line; blank lines skipped.
export function readJsonl(path) {
  return fs.readFileSync(path, "utf8").split("\n").filter(l => l.trim()).map(l => JSON.parse(l));
}

// A row's Seattle date (YYYY-MM-DD) within [from, to], both inclusive.
export function inWindow(row, from, to) {
  return row.date >= from && row.date <= to;
}

// Nelder-Mead on f: R^n -> R from x0, with `steps` the initial simplex's offset along
// each axis. Stops after maxIter iterations, or when the simplex's f spread and its
// largest extent both fall under tol. Returns {x, f} of the best vertex.
export function nelderMead(f, x0, steps, { maxIter = 400, tol = 1e-6 } = {}) {
  const n = x0.length;
  let simplex = [x0.slice(), ...x0.map((_, i) => x0.map((v, j) => (j === i ? v + steps[i] : v)))]
    .map(x => ({ x, f: f(x) }));
  const byF = (a, b) => a.f - b.f;
  const centroid = (pts) => x0.map((_, j) => pts.reduce((s, p) => s + p.x[j], 0) / pts.length);
  const along = (c, p, k) => c.map((v, j) => v + k * (p[j] - v));
  for (let iter = 0; iter < maxIter; iter++) {
    simplex.sort(byF);
    const best = simplex[0], worst = simplex[n];
    let extent = 0;
    for (const p of simplex) for (let j = 0; j < n; j++) extent = Math.max(extent, Math.abs(p.x[j] - best.x[j]));
    if (worst.f - best.f < tol && extent < tol) break;
    const c = centroid(simplex.slice(0, n));
    const xr = along(c, worst.x, -1), fr = f(xr);
    if (fr < best.f) {
      const xe = along(c, worst.x, -2), fe = f(xe);
      simplex[n] = fe < fr ? { x: xe, f: fe } : { x: xr, f: fr };
    } else if (fr < simplex[n - 1].f) {
      simplex[n] = { x: xr, f: fr };
    } else {
      const outside = fr < worst.f;
      const xc = along(c, worst.x, outside ? -0.5 : 0.5), fc = f(xc);
      if (fc < (outside ? fr : worst.f)) {
        simplex[n] = { x: xc, f: fc };
      } else {
        simplex = simplex.map((p, i) => {
          if (i === 0) return p;
          const x = along(best.x, p.x, 0.5);
          return { x, f: f(x) };
        });
      }
    }
  }
  simplex.sort(byF);
  return { x: simplex[0].x, f: simplex[0].f };
}

// The Huber loss of an error d: quadratic inside delta, linear outside.
export function huber(d, delta) {
  const a = Math.abs(d);
  return a <= delta ? 0.5 * d * d : delta * (a - 0.5 * delta);
}

// A small seeded PRNG (mulberry32): the same seed gives the same draws.
export function prng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// `reps` bootstrap resamples of whole games: the `sid`s are drawn with replacement, and
// a drawn game brings all its rows (the same row objects, so fn can count copies by
// identity). Returns [fn(sample)] per rep, in order.
export function bootstrapGames(rows, fn, reps, seed) {
  const games = new Map();
  for (const r of rows) {
    if (!games.has(r.sid)) games.set(r.sid, []);
    games.get(r.sid).push(r);
  }
  const groups = [...games.values()];
  const rnd = prng(seed);
  const out = [];
  for (let k = 0; k < reps; k++) {
    const sample = [];
    for (let i = 0; i < groups.length; i++) sample.push(...groups[Math.floor(rnd() * groups.length)]);
    out.push(fn(sample));
  }
  return out;
}

// The q-quantile (0..1) of a list, by linear interpolation between order statistics.
export function quantile(values, q) {
  const a = values.filter(Number.isFinite).sort((x, y) => x - y);
  if (!a.length) return NaN;
  const pos = q * (a.length - 1), lo = Math.floor(pos), hi = Math.ceil(pos);
  return a[lo] + (a[hi] - a[lo]) * (pos - lo);
}

export const median = values => quantile(values, 0.5);
