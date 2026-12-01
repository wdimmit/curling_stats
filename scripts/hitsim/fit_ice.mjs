// Fit the hit simulator's ice and its throw mapping on the reduced rows, write them into
// frontend/core/hitsim-params.mjs (through writeParams) and a report beside the data.
//
//   node scripts/hitsim/fit_ice.mjs <dir> --from 2026-10-24 --to 2026-11-20 [--reps 30] [--seed 1] [--start mid|first] [--report PATH] [--no-write] [--maps-only]
//
// <dir> holds ice.jsonl and hits.jsonl (scripts/hitsim/reduce.mjs); the report goes to
// <dir>/ice-fit.md. Sheet frame: metres, +y up-sheet, stones travel -y.
//
// --maps-only refits the throw maps alone, on PARAMS.ice as fitted (the ice is neither refitted
// nor rewritten), and replaces only the report's "## Throw maps" section.
// It writes data.weightRows (never data.hits: that is the contact fit's count, R17) and check:
// null (R25): run fit_contact.mjs and check.mjs next, then rebuild the site (scripts/hitsim/README.md).
//
// Track speeds read low above y = SPEED_Y (1.0 m: 7-20% by y = 2.5, see ice-fit.md), so speeds
// are used only there; positions keep the reduced tracks' y <= 3.0.
//
//   ice.{c0, c1, k1}  each ice row is started alone at its first track sample with y <= SPEED_Y,
//       with the velocity fitted over the following 0.5 s and spin spinAt(turn, rpm), and run
//       through the engine's own iceStep. The loss is the mean over the row's later track
//       samples of Huber(distance to the real position, 0.05 m), plus Huber(distance to the
//       real rest); the rows' losses are averaged. Parameters are fitted as logs. v1 and v2 are
//       held at the seed (0.05, 0.15): the data does not pin them. The report gives the loss
//       with all five free beside it.
//   throw.weight   the speed at y = SPEED_Y, least squares on [1, 21.945/split] (c2 held at 0,
//       R24), over the hits that start at y <= SPEED_Y: each one's measured start speed carried
//       back through the fitted ice to SPEED_Y by speedAt's own law (speedAfter over the y
//       distance), so that speedAt, which runs the ice forwards from there, gives it back.
//   throw.heading  least squares of such a hit's heading off -y, signed toward its curl, on split.
//   Bootstrap: whole games (sids) resampled; 200 reps for the two linear fits (the ice held at its
//       fit), --reps (30) warm-started Nelder-Mead runs of at most 80 iterations for the ice.
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { PARAMS } from "../../frontend/core/hitsim-params.mjs";
import { iceStep } from "../../frontend/core/hitsim-ice.mjs";
import { spinAt, speedAt, speedAfter, headingAt, HOG_Y, SPEED_Y } from "../../frontend/core/hitsim-throw.mjs";
import { readJsonl, inWindow, nelderMead, huber, bootstrapGames, prng, quantile, median } from "./lib.mjs";
import { writeParams } from "./write_params.mjs";

export const DT = 0.02;               // s, the fit's integration step
const HUBER_DELTA = 0.05;             // m
const VEL_WINDOW = 0.5;               // s of track the start velocity is fitted over
const T_MAX = 60;                     // s, a run is cut here
const ICE_KEYS = ["c0", "c1", "v1", "k1", "v2"];
// The ice the fit starts from and compares with, and the two speed scales it holds (the data
// does not pin them; the free fit's loss is within 0.5% of the held one).
const SEED_ICE = { c0: 0.075, c1: 0.012, v1: 0.05, k1: 0.004, v2: 0.15, wSat: 0.5, spinDecay: 0 };
const SEED_THROW = { weight: { c0: -0.45, c1: 1, c2: 0.04 }, heading: { h0: 1.5, h1: 0 } };
const HOLD = { v1: SEED_ICE.v1, v2: SEED_ICE.v2 };
const FREE_KEYS = ICE_KEYS.filter(k => !(k in HOLD));
const HOG_TO_HOG = 21.945;
const SUBSAMPLE_ROWS = 3000;          // R5b: if one loss evaluation takes over 2 s
const SLOW_EVAL_S = 2;
const turnOf = curl => (curl === "right" ? "in" : "out");

export { spinAt as spinFor };

// Run one stone {x, y, vx, vy, w} alone through the ice; returns the positions [[x, y]]
// at each of `times` (s from the start; a stopped stone stays where it stopped), the
// rest [x, y] and the time it stopped.
export function runRow(s0, times, ice, dt = DT) {
  const s = { x: s0.x, y: s0.y, vx: s0.vx, vy: s0.vy, w: s0.w };
  const pos = new Array(times.length);
  let t = 0, k = 0;
  while (k < times.length && times[k] <= 0) pos[k++] = [s.x, s.y];
  while ((s.vx !== 0 || s.vy !== 0) && t < T_MAX) {
    const px = s.x, py = s.y;
    iceStep(s, dt, ice);
    const t1 = t + dt;
    while (k < times.length && times[k] <= t1) {
      const f = (times[k] - t) / dt;
      pos[k++] = [px + f * (s.x - px), py + f * (s.y - py)];
    }
    t = t1;
  }
  for (; k < times.length; k++) pos[k] = [s.x, s.y];
  return { pos, rest: [s.x, s.y], tStop: t };
}

// Least-squares line v = a + b t: [a, b].
function line(ts, vs) {
  const n = ts.length, mt = ts.reduce((a, b) => a + b, 0) / n, mv = vs.reduce((a, b) => a + b, 0) / n;
  let num = 0, den = 0;
  for (let i = 0; i < n; i++) { num += (ts[i] - mt) * (vs[i] - mv); den += (ts[i] - mt) ** 2; }
  const b = den > 0 ? num / den : NaN;
  return [mv - b * mt, b];
}

// An ice row as the fit runs it: start state, times from the start, the real positions
// and rest. Speeds read low above y = SPEED_Y, so the run starts inside the speed zone: at
// the row's first sample with y <= SPEED_Y, and its velocity is fitted over the VEL_WINDOW s
// from there (all of them inside the zone). Two ways to start the run from that window:
//   "mid"   (default) at the fitted line's position at the window's middle, with the fitted
//           slope: a slowing stone's slope is its velocity at the middle, so this is unbiased;
//   "first" at the first sample itself, as the plan says, which starts the stone with the
//           window's mean velocity, 0.25 s too slow (about 2-5% of a draw's speed).
// Positions after the start, and the rest, are what the run is compared with. null when the
// row cannot be run; `why` (if given) counts the reason: no-curl (no sense of curl or no
// rpm), no-speed-zone (fewer than 3 samples in the speed zone's first 0.5 s), not-down-sheet.
export function prepRow(row, P, why = {}, start = "mid") {
  const no = reason => { why[reason] = (why[reason] ?? 0) + 1; return null; };
  if (!row.curl || row.rpm == null || !row.rest || !row.track) return no("no-curl");
  const i0 = row.track.findIndex(p => p[2] <= SPEED_Y);
  if (i0 < 0) return no("no-speed-zone");
  const track = row.track.slice(i0);
  const t0 = track[0][0];
  const early = track.filter(p => p[0] - t0 <= VEL_WINDOW + 1e-9);
  if (early.length < 3) return no("no-speed-zone");
  const ts = early.map(p => p[0] - t0);
  const [ax, vx] = line(ts, early.map(p => p[1])), [ay, vy] = line(ts, early.map(p => p[2]));
  if (!(vy < 0) || !Number.isFinite(vx)) return no("not-down-sheet");
  const tb = start === "first" ? 0 : ts.reduce((a, b) => a + b, 0) / ts.length;
  const [x0, y0] = start === "first" ? [track[0][1], track[0][2]] : [ax + vx * tb, ay + vy * tb];
  const later = track.filter(p => p[0] - t0 > tb + 1e-9);
  const w = spinAt(turnOf(row.curl), row.rpm, P);
  return {
    sid: row.sid, row, start: { x: x0, y: y0, vx, vy, w },
    times: later.map(p => p[0] - t0 - tb), xs: later.map(p => [p[1], p[2]]),
    rest: [row.rest.x, row.rest.y],
  };
}

// The row's loss under `ice`, and its error terms (for the report).
export function rowLoss(r, ice) {
  const run = runRow(r.start, r.times, ice);
  let sum = 0;
  for (let k = 0; k < r.times.length; k++) {
    sum += huber(Math.hypot(run.pos[k][0] - r.xs[k][0], run.pos[k][1] - r.xs[k][1]), HUBER_DELTA);
  }
  const restErr = Math.hypot(run.rest[0] - r.rest[0], run.rest[1] - r.rest[1]);
  const track = r.times.length ? sum / r.times.length : 0;
  const loss = track + huber(restErr, HUBER_DELTA);
  return Number.isFinite(loss) ? { loss, restErr, run } : { loss: 1e3, restErr: 1e3, run };
}

// The box for the free fit of all five (the flatness check). The data barely constrains
// the speed scales v1 and v2 (the loss moves by under 1% from v2 = 0.15 to v2 -> infinity),
// and unbounded they run off to 1e-7 and 1e3; the real fit holds them at the seed instead.
export const BOUNDS = { c0: [0.005, 0.5], c1: [1e-4, 0.1], v1: [0.01, 1], k1: [1e-4, 50], v2: [0.05, 5] };
const clampTo = (k, v) => Math.min(BOUNDS[k][1], Math.max(BOUNDS[k][0], v));

// The ice for a log-space vector x over the free keys (those not in `fixed`).
function iceOf(x, base, fixed = {}) {
  const ice = { ...base, ...fixed };
  ICE_KEYS.filter(k => !(k in fixed)).forEach((k, i) => { ice[k] = clampTo(k, Math.exp(x[i])); });
  return ice;
}

function makeLoss(rows, weights, base, fixed = {}) {
  const wsum = weights.reduce((a, b) => a + b, 0);
  return x => {
    const ice = iceOf(x, base, fixed);
    let s = 0;
    for (let i = 0; i < rows.length; i++) s += weights[i] * rowLoss(rows[i], ice).loss;
    return s / wsum;
  };
}

// x (log of the clamped values) is what a warm start takes back.
function fitPrepared(rows, weights, P, { x0, steps, maxIter = 400, tol = 1e-8, fixed = {} } = {}) {
  const free = ICE_KEYS.filter(k => !(k in fixed));
  const start = x0 ?? free.map(k => Math.log(clampTo(k, P.ice[k])));
  const f = makeLoss(rows, weights, P.ice, fixed);
  let evals = 0;
  const counted = x => { evals++; return f(x); };
  const r = nelderMead(counted, start, steps ?? start.map(() => 0.25), { maxIter, tol });
  const ice = iceOf(r.x, P.ice, fixed);
  return { x: free.map(k => Math.log(ice[k])), loss: r.f, ice, evals };
}

// The speed scales the data does not pin: held at P.ice's values, only c0, c1, k1 are fitted.
export const heldOf = P => ({ v1: P.ice.v1, v2: P.ice.v2 });

// Fit the ice on raw ice rows (v1 and v2 held unless opts.fixed says otherwise):
// {ice: {c0, c1, v1, k1, v2, ...rest of P.ice}, loss, n, evals}.
export function fitIce(rows, P, opts = {}) {
  const prepped = rows.map(r => prepRow(r, P, {}, opts.start)).filter(Boolean);
  const r = fitPrepared(prepped, prepped.map(() => 1), P, { fixed: heldOf(P), ...opts });
  return { ice: r.ice, loss: r.loss, n: prepped.length, evals: r.evals };
}

// ---- the linear throw fits ---------------------------------------------------------------

// Solve the normal equations A b = y for the columns of A (rows of X).
export function lstsq(X, y) {
  const p = X[0].length;
  const M = Array.from({ length: p }, () => new Array(p + 1).fill(0));
  for (let i = 0; i < X.length; i++) {
    for (let a = 0; a < p; a++) {
      for (let b = 0; b < p; b++) M[a][b] += X[i][a] * X[i][b];
      M[a][p] += X[i][a] * y[i];
    }
  }
  for (let c = 0; c < p; c++) {
    let piv = c;
    for (let r = c + 1; r < p; r++) if (Math.abs(M[r][c]) > Math.abs(M[piv][c])) piv = r;
    [M[c], M[piv]] = [M[piv], M[c]];
    for (let r = 0; r < p; r++) {
      if (r === c) continue;
      const f = M[r][c] / M[c][c];
      for (let k = c; k <= p; k++) M[r][k] -= f * M[c][k];
    }
  }
  return M.map((row, i) => row[p] / row[i]);
}

const hasSplit = h => Number.isFinite(h.split) && h.split > 0;

// The weight map's rows: each hit with a split, its measured start speed carried back through
// `ice` from start.y to y = SPEED_Y (speedAt's law, so speedAt(split, start.y) gives it back):
// [{sid, split, y, v, at}] with v the measured speed and at the carried one.
export function weightRows(hits, ice) {
  return hits.filter(hasSplit).map(h => {
    const v = Math.hypot(h.start.vx, h.start.vy);
    return { sid: h.sid, split: h.split, y: h.start.y, v, at: speedAfter(v, h.start.y - SPEED_Y, ice) };
  });
}

// throw.weight on weightRows: speed at SPEED_Y ~ c0 + c1 * 21.945/split, c2 held at 0 (R24).
export function fitWeightRows(rows) {
  const [c0, c1] = lstsq(rows.map(r => [1, HOG_TO_HOG / r.split]), rows.map(r => r.at));
  return { c0, c1, c2: 0, n: rows.length };
}

export const fitWeight = (hits, ice) => fitWeightRows(weightRows(hits, ice));

// The angle (deg) of a hit's start velocity off -y, positive toward its curl.
export function headingDeg(h) {
  const off = Math.atan2(h.start.vx, -h.start.vy) * 180 / Math.PI;
  return turnOf(h.curl) === "in" ? off : -off;
}

// throw.heading: heading (deg, toward the curl) ~ h0 + h1 * split
export function fitHeading(hits) {
  const rows = hits.filter(h => hasSplit(h) && h.curl && h.start.vy < 0);
  const [h0, h1] = lstsq(rows.map(h => [1, h.split]), rows.map(headingDeg));
  return { h0, h1, n: rows.length };
}

// ---- cross-checks ------------------------------------------------------------------------

// The hog-line speed a fitted ice run backwards from a hit's start implies.
export function hogSpeedImplied(h, P, w) {
  const s = { x: h.start.x, y: h.start.y, vx: h.start.vx, vy: h.start.vy, w };
  for (let i = 0; i < 4000; i++) {
    const py = s.y, pvx = s.vx, pvy = s.vy;
    iceStep(s, -0.01, P.ice);
    if (s.y >= HOG_Y) {
      const f = (HOG_Y - py) / (s.y - py);
      return Math.hypot(pvx + f * (s.vx - pvx), pvy + f * (s.vy - pvy));
    }
  }
  return NaN;
}

// speedAt at the hog line against that implied speed, over the hits.
export function hogGap(hits, P) {
  const out = [];
  for (const h of hits) {
    if (!hasSplit(h) || !h.curl || h.rpm == null) continue;
    const implied = hogSpeedImplied(h, P, spinAt(turnOf(h.curl), h.rpm, P));
    const model = speedAt(h.split, HOG_Y, P);
    if (Number.isFinite(implied) && Number.isFinite(model)) {
      out.push({ sid: h.sid, end: h.end, rock: h.rock, split: h.split, implied, model, rel: (model - implied) / implied });
    }
  }
  return out;
}

// A stone launched straight down-sheet from the hog line at speedAt(split, hog), run forward
// through the ice to the hit's start y: its heading there (deg, toward the curl) from the
// curl alone, and the fitted heading at the same split.
export function headingCheck(hits, P) {
  const out = [];
  for (const h of hits) {
    if (!hasSplit(h) || !h.curl || h.rpm == null || h.start.vy >= 0) continue;
    const w = spinAt(turnOf(h.curl), h.rpm, P);
    const v0 = speedAt(h.split, HOG_Y, P);
    if (!(v0 > 0)) continue;
    const s = { x: 0, y: HOG_Y, vx: 0, vy: -v0, w };
    let reached = false;
    for (let i = 0; i < 6000 && (s.vx !== 0 || s.vy !== 0); i++) {
      iceStep(s, 0.01, P.ice);
      if (s.y <= h.start.y) { reached = true; break; }
    }
    if (!reached) continue;
    const sign = Math.sign(w);
    const ice = Math.atan2(s.vx, -s.vy) * 180 / Math.PI * sign;
    const fitted = headingAt(h.split, w, P) * 180 / Math.PI * sign;
    out.push({ sid: h.sid, ice, fitted, measured: headingDeg(h), diff: fitted - ice });
  }
  return out;
}

// ---- the report ---------------------------------------------------------------------------

const fmt = (v, d = 4) => (Number.isFinite(v) ? Number(v.toPrecision(d)).toString() : "n/a");
const range = (vals, d = 4) => `${fmt(quantile(vals, 0.025), d)} .. ${fmt(quantile(vals, 0.975), d)}`;
const sig6 = v => Number(v.toPrecision(6));

function seattleToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles" }).format(new Date());
}

// What fit_ice hands writeParams: the throw maps, the weight fit's row count (data.weightRows:
// data.hits is the contact fit's, R17) and no check (R25: the old check was of other values, so
// the page says "not yet checked" until check.mjs runs). A full fit also gives `ice` and the
// window ({from, to, games, rocks}); --maps-only leaves both as they are.
export function fitPatch({ date, weight, heading, ice = null, window = null }) {
  const patch = {
    version: date, fitted: true,
    data: { ...(ice ? window : {}), weightRows: weight.n },
    throw: { weight: { c0: weight.c0, c1: weight.c1, c2: weight.c2 }, heading: { h0: heading.h0, h1: heading.h1 } },
    check: null,
  };
  if (ice) patch.ice = ice;
  return patch;
}

export const MAPS_HEAD = "## Throw maps";

// The report `text` with its "## Throw maps" section, to the end, replaced by `maps`.
export function spliceMaps(text, maps) {
  const m = /^## Throw maps$/m.exec(text);
  if (!m) throw new Error(`the report has no "${MAPS_HEAD}" section to replace: run the full fit first`);
  return text.slice(0, m.index) + maps;
}

function main(argv) {
  const args = { reps: 30, seed: 1, write: true, start: "mid", report: null, mapsOnly: false };
  const pos = [];
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--from") args.from = argv[++i];
    else if (a === "--to") args.to = argv[++i];
    else if (a === "--reps") args.reps = Number(argv[++i]);
    else if (a === "--seed") args.seed = Number(argv[++i]);
    else if (a === "--start") args.start = argv[++i];
    else if (a === "--report") args.report = argv[++i];
    else if (a === "--no-write") args.write = false;
    else if (a === "--maps-only") args.mapsOnly = true;
    else pos.push(a);
  }
  const dir = pos[0];
  if (!dir || !args.from || !args.to) throw new Error("usage: fit_ice.mjs <dir> --from YYYY-MM-DD --to YYYY-MM-DD [--maps-only]");
  return run(dir.replace(/^~(?=\/)/, process.env.HOME), args);
}

// The ice fit on the window's ice rows, from the seed ice (not whatever the params file holds
// now): the fitted values and everything the report's ice part shows.
function fitTheIce(dir, { from, to, reps, seed, start, log }) {
  const iceAll = readJsonl(path.join(dir, "ice.jsonl")).filter(r => inWindow(r, from, to));
  log(`window ${from}..${to}: ${iceAll.length} ice rows`);
  const base = { ...PARAMS, ice: { ...PARAMS.ice, ...SEED_ICE } };
  const why = {};
  let prepped = iceAll.map(r => prepRow(r, base, why, start)).filter(Boolean);
  const dropped = iceAll.length - prepped.length;
  const usable = prepped.length;
  const t0 = Date.now();
  makeLoss(prepped, prepped.map(() => 1), base.ice, HOLD)(FREE_KEYS.map(k => Math.log(base.ice[k])));
  const evalS = (Date.now() - t0) / 1000;
  log(`one loss evaluation over ${usable} rows: ${evalS.toFixed(2)} s`);
  let subsample = null;
  if (evalS > SLOW_EVAL_S) {
    const games = [...new Set(prepped.map(r => r.sid))];
    const rnd = prng(seed + 2);
    for (let i = games.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [games[i], games[j]] = [games[j], games[i]]; }
    const keep = new Set();
    let n = 0;
    const per = new Map();
    for (const r of prepped) per.set(r.sid, (per.get(r.sid) ?? 0) + 1);
    for (const g of games) { if (n >= SUBSAMPLE_ROWS) break; keep.add(g); n += per.get(g); }
    prepped = prepped.filter(r => keep.has(r.sid));
    subsample = { games: keep.size, rows: prepped.length };
    log(`slow: fitting on a seeded subsample of ${keep.size} games, ${prepped.length} rows`);
  }
  const full = fitPrepared(prepped, prepped.map(() => 1), base, { maxIter: 400, fixed: HOLD });
  log(`ice fit (v1, v2 held): ${JSON.stringify(full.ice)} loss ${full.loss.toFixed(6)} in ${full.evals} evaluations`);
  // What the hold costs: the same fit with all five free (inside BOUNDS).
  const free = fitPrepared(prepped, prepped.map(() => 1), base, { maxIter: 400 });
  log(`all five free: ${JSON.stringify(free.ice)} loss ${free.loss.toFixed(6)}`);
  const iceBoot = bootstrapGames(prepped, sample => {
    const counts = new Map();
    for (const r of sample) counts.set(r, (counts.get(r) ?? 0) + 1);
    const rows = [...counts.keys()];
    const f = fitPrepared(rows, rows.map(r => counts.get(r)), base, { x0: full.x, steps: full.x.map(() => 0.05), maxIter: 80, fixed: HOLD });
    log(`  bootstrap rep: ${JSON.stringify(f.ice)}`);
    return f.ice;
  }, reps, seed + 3);

  const fittedIce = Object.fromEntries(ICE_KEYS.map(k => [k, sig6(full.ice[k])]));
  const ice = { ...base.ice, ...fittedIce };
  const seedLoss = makeLoss(prepped, prepped.map(() => 1), base.ice, HOLD)(FREE_KEYS.map(k => Math.log(base.ice[k])));
  const rest = i => prepped.map(r => rowLoss(r, i).restErr);
  return { iceAll, usable, dropped, why, subsample, evalS, full, free, iceBoot, fittedIce, ice, seedLoss,
    seedErr: { rest: rest(base.ice) }, fitErr: { rest: rest(ice) } };
}

// The throw maps on `ice` (R24 for the weight), their bootstraps (the ice held) and the cross-checks.
function fitMaps(hitsAll, ice, seed) {
  const hits = hitsAll.filter(h => h.start && Number.isFinite(h.start.vy));
  const fitHits = hits.filter(h => h.start.y <= SPEED_Y);
  const wRows = weightRows(fitHits, ice);
  const weight = fitWeightRows(wRows), heading = fitHeading(fitHits);
  const BOOT = 200;
  const wBoot = bootstrapGames(wRows, s => fitWeightRows(s), BOOT, seed);
  const hBoot = bootstrapGames(fitHits, s => fitHeading(s), BOOT, seed + 1);
  const maps = {
    weight: { c0: sig6(weight.c0), c1: sig6(weight.c1), c2: 0 },
    heading: { h0: sig6(heading.h0), h1: sig6(heading.h1) },
  };
  const P = { ...PARAMS, ice, throw: { ...PARAMS.throw, ...maps } };
  // The planner's speed at each row's measured start, over the measured speed.
  const resid = wRows.map(r => speedAt(r.split, r.y, P) / r.v - 1);
  return { hits: hitsAll.length, fitHits, wRows, weight, heading, wBoot, hBoot, maps, P, resid,
    gap: hogGap(fitHits, P), hdg: headingCheck(fitHits, P) };
}

async function run(dir, { from, to, reps, seed, write, start, report: reportPath, mapsOnly }) {
  const log = m => console.error(`[${new Date().toISOString().slice(11, 19)}] ${m}`);
  const hitsAll = readJsonl(path.join(dir, "hits.jsonl")).filter(r => inWindow(r, from, to));
  const date = seattleToday();
  const iceRun = mapsOnly ? null : fitTheIce(dir, { from, to, reps, seed, start, log });
  const ice = iceRun ? iceRun.ice : PARAMS.ice;
  if (mapsOnly) log(`maps only, on the ice as fitted: ${JSON.stringify(ice)}`);
  const prev = PARAMS.throw.weight;
  const maps = fitMaps(hitsAll, ice, seed);
  log(`${hitsAll.length} hit rows; weight ${JSON.stringify(maps.weight)}; heading ${JSON.stringify(maps.heading)}`);

  const games = iceRun ? new Set([...iceRun.iceAll.map(r => r.sid), ...hitsAll.map(r => r.sid)]).size : null;
  if (write) {
    await writeParams(fitPatch({ date, weight: { ...maps.maps.weight, n: maps.weight.n }, heading: maps.maps.heading,
      ...(iceRun ? { ice: iceRun.fittedIce, window: { from, to, games, rocks: iceRun.usable } } : {}) }));
  }
  const mapsText = mapsReport({ from, to, date, mapsOnly, prev, ...maps });
  const out = reportPath ?? path.join(dir, "ice-fit.md");
  const text = iceRun
    ? iceReport({ from, to, date, start, games, ...iceRun }) + mapsText
    : spliceMaps(fs.readFileSync(path.join(dir, "ice-fit.md"), "utf8"), mapsText);
  fs.writeFileSync(out, text);
  log(`wrote ${out}`);
}

// Measured overhead-track speed over the speed implied by distance and time to rest, by y
// (controller's check on the same ice rows, 2026-11-30).
const SPEED_RATIO = [[0.5, 0.855], [1.0, 0.844], [1.5, 0.793], [2.0, 0.743], [2.5, 0.688]];

function gapLines(gap, hdg) {
  const hdgDiff = hdg.map(x => x.diff);
  const rel = gap.map(g => g.rel), worst = gap.reduce((a, b) => (Math.abs(b.rel) > Math.abs(a.rel) ? b : a));
  return {
    hdgMed: median(hdgDiff),
    lines: [
      `- Heading: fitted minus the ice run, median ${fmt(median(hdgDiff), 3)} deg, median absolute ${fmt(median(hdgDiff.map(Math.abs)), 3)} deg (${hdg.length} hits). The ice run alone: median ${fmt(median(hdg.map(x => x.ice)), 3)} deg; the fitted heading ${fmt(median(hdg.map(x => x.fitted)), 3)} deg; the measured start heading ${fmt(median(hdg.map(x => x.measured)), 3)} deg.`,
      `- Hog-line speed: speedAt at the hog against the speed the fitted ice, run backwards from the hit's start, implies (${gap.length} hits): median gap ${fmt(median(rel) * 100, 3)}%, median absolute ${fmt(median(rel.map(Math.abs)) * 100, 3)}%, p90 absolute ${fmt(quantile(rel.map(Math.abs), 0.9) * 100, 3)}%, worst ${fmt(worst.rel * 100, 3)}% (split ${worst.split} s, speedAt ${fmt(worst.model, 4)} m/s against ${fmt(worst.implied, 4)} m/s, game ${worst.sid} end ${worst.end} rock ${worst.rock}).`,
    ],
    med: median(rel), worst,
  };
}

// The report's ice part (a full fit only), up to the "## Throw maps" section.
function iceReport(c) {
  const L = ["# Ice and throw fit", ""];
  const notes = [
    `Track speeds are trusted only at y <= ${SPEED_Y} m (positions keep y <= 3.0). Above it they read 7-20% low (see "Why speeds are cut at ${SPEED_Y} m"). The ice fit runs each row from its first speed-zone window (y <= ${SPEED_Y}); the throw maps use only hits that start there (see "Throw maps").`,
    `v1 and v2 are held at the seed (${HOLD.v1}, ${HOLD.v2}); the data does not pin them. All five free (inside the box) the loss is ${fmt(c.free.loss, 5)} against ${fmt(c.full.loss, 5)} held (${fmt((c.full.loss / c.free.loss - 1) * 100, 2)}% worse; free: c0 ${fmt(c.free.ice.c0, 4)}, c1 ${fmt(c.free.ice.c1, 4)}, v1 ${fmt(c.free.ice.v1, 3)}, k1 ${fmt(c.free.ice.k1, 4)}, v2 ${fmt(c.free.ice.v2, 3)}).`,
    c.start === "first"
      ? `Start mode "first": each run starts at its first speed-zone sample with the window's mean velocity (0.25 s too slow for a slowing stone; a noise-free synthetic check shows the bias moves c0 by about 5% and k1 by about 18%).`
      : `Start mode "mid" (a deviation from "start at the first sample"): each run starts at the middle of its 0.5 s window, at the fitted line's position with its slope. A slowing stone's slope is its velocity at the middle, so this is unbiased; starting at the first sample with the same slope starts the stone 0.25 s of deceleration too slow. On noise-free synthetic rows the first-sample start recovers c0 0.0839 and k1 0.0041 for truths 0.08 and 0.005, the middle start 0.0802 and 0.0050. \`--start first\` reproduces the plain version.`,
  ];
  L.push("## Read first", "", ...notes.map(n => `- ${n}`), "");
  L.push(`Window ${c.from} .. ${c.to}. Fitted ${c.date} by scripts/hitsim/fit_ice.mjs.`, "",
    "## Why speeds are cut at 1.0 m", "",
    `On the same ice rows, the measured overhead-track speed divided by the speed implied by distance and time to rest is ${SPEED_RATIO.map(([y, r]) => `${r} at y = ${y}`).join(", ")} (a deceleration that rises at low speed would bias this the other way). The apparent deceleration by y band falls from about 0.12 near the tee to about 0.015 at 2-3 m. So track speeds read 7-20% low above about 1 m. Left in, they halved the ice's c0 (0.039 against the seed's 0.075) and flipped the weight map's y-slope c2 to -0.099 per metre.`, "",
    `Hit rows are cut the same way: reduce.mjs fits a hit's start over the pre-contact samples with y <= ${SPEED_Y} only (R14), at the window's mean time. (Before that, a hit's start velocity came from a window reaching up to y = 3.0, and for about half the weight rows it did reach above 1 m.)`, "");
  const wh = Object.entries(c.why).map(([k, v]) => `${v} ${k}`).join(", ") || "none";
  L.push("## Counts", "",
    `- Games: ${c.games}`,
    `- Ice rows in the window: ${c.iceAll.length}; run by the ice fit: ${c.usable}; dropped ${c.dropped}: ${wh} (no-speed-zone: never reaches y <= ${SPEED_Y} with 3 samples in its first 0.5 s; no-curl: no sense of curl or no rpm)`,
    c.subsample
      ? `- **Subsample.** One loss evaluation over all ${c.usable} rows took ${c.evalS.toFixed(2)} s (over 2 s), so the ice was fitted and bootstrapped on a seeded subsample of ${c.subsample.games} whole games, ${c.subsample.rows} rows.`
      : `- Full data: one loss evaluation over all ${c.usable} ice rows takes ${c.evalS.toFixed(2)} s, so the ice was fitted and bootstrapped on every row.`,
    `- Ice fit: ${c.full.evals} loss evaluations; final loss ${fmt(c.full.loss, 5)} (seed ice: ${fmt(c.seedLoss, 5)}).`,
    "", "## Fitted ice", "",
    `Ranges are 95% from a game bootstrap of ${c.iceBoot.length} reps (each warm-started from the full optimum, at most 80 iterations; a 2.5-97.5% range of ${c.iceBoot.length} reps is rough).`,
    "", "| value | seed | fitted | 95% range |", "|---|---|---|---|");
  for (const k of ICE_KEYS) {
    const rng = k in HOLD ? "held" : range(c.iceBoot.map(i => i[k]), 4);
    L.push(`| ice.${k} | ${SEED_ICE[k]} | ${fmt(c.ice[k], 5)} | ${rng} |`);
  }
  const q = a => `median ${fmt(median(a) * 100, 3)} cm, p90 ${fmt(quantile(a, 0.9) * 100, 3)} cm`;
  L.push("", "Rest-position error (distance between the simulated and the real rest, fit rows):", "",
    `- seed ice: ${q(c.seedErr.rest)}`, `- fitted ice: ${q(c.fitErr.rest)}`, "", "");
  return L.join("\n");
}

// The report's "## Throw maps" section, to the end: what --maps-only rewrites.
function mapsReport(c) {
  const fit = gapLines(c.gap, c.hdg);
  const pct = v => `${fmt(v * 100, 3)}%`;
  const carried = c.wRows.map(r => SPEED_Y - r.y);
  const L = [MAPS_HEAD, ""];
  L.push(c.mapsOnly
    ? `Refitted ${c.date} by scripts/hitsim/fit_ice.mjs --maps-only on the hit rows of ${c.from} .. ${c.to}, with the ice as frontend/core/hitsim-params.mjs holds it (not refitted: c0 ${fmt(c.P.ice.c0, 5)}, c1 ${fmt(c.P.ice.c1, 5)}, k1 ${fmt(c.P.ice.k1, 5)}). The weight map it replaces: c0 ${c.prev.c0}, c1 ${c.prev.c1}, c2 ${c.prev.c2}.`
    : `Fitted ${c.date} on the hit rows of ${c.from} .. ${c.to}, with the ice above.`, "");
  L.push(
    `- throw.weight is the speed at y = ${SPEED_Y} m, c0 + c1 * 21.945/split, with c2 held at 0 (R24). Each hit's start speed, measured at y <= ${SPEED_Y} m, is carried back through the fitted ice to y = ${SPEED_Y} m by speedAt's own law (the along-path slowing over the y distance), and the line is fitted to those speeds. speedAt runs the same ice forwards from the map's speed below ${SPEED_Y} m and backwards above it, so a throw the ice stops before its contact point is too light.`,
    `- throw.heading: least squares of each hit's start heading off -y (degrees, toward its curl) on split.`,
    `- Hit rows in the window: ${c.hits}; used by the weight fit: ${c.weight.n} (start.y <= ${SPEED_Y} m, with a split); by the heading fit: ${c.heading.n} (and a sense of curl). Distance carried up to ${SPEED_Y} m: median ${fmt(median(carried), 3)} m, p90 ${fmt(quantile(carried, 0.9), 3)} m.`,
    `- The planner's speed at each weight-fit row's measured start, speedAt(split, start.y) over the measured speed: median ${pct(median(c.resid))}, median absolute ${pct(median(c.resid.map(Math.abs)))}, p90 absolute ${pct(quantile(c.resid.map(Math.abs), 0.9))}.`);
  if (Math.abs(fit.hdgMed) >= 1) L.push(`- **Heading cross-check is off by ${fmt(fit.hdgMed, 3)} degrees (median), more than the 1 degree the plan expected.**`);
  L.push("", `Ranges are 95% from a game bootstrap of ${c.wBoot.length} reps, with the ice held at its fitted values.`, "",
    "| value | seed | fitted | 95% range |", "|---|---|---|---|");
  for (const k of ["c0", "c1"]) L.push(`| throw.weight.${k} | ${SEED_THROW.weight[k]} | ${fmt(c.weight[k], 5)} | ${range(c.wBoot.map(w => w[k]), 4)} |`);
  L.push(`| throw.weight.c2 | ${SEED_THROW.weight.c2} | 0 | held (R24) |`);
  L.push(`| throw.heading.h0 (deg) | ${SEED_THROW.heading.h0} | ${fmt(c.heading.h0, 4)} | ${range(c.hBoot.map(h => h.h0), 3)} |`);
  L.push(`| throw.heading.h1 (deg/s) | ${SEED_THROW.heading.h1} | ${fmt(c.heading.h1, 4)} | ${range(c.hBoot.map(h => h.h1), 3)} |`);

  L.push("", "### Cross-checks", "",
    `Heading: for each hit, a stone launched straight down-sheet from the hog line at \`speedAt(split, hog)\`, with the hit's spin, is run forward through the fitted ice to the hit's start y; its heading there (degrees off -y, toward the curl) is what the curl alone gives. It is compared with the fitted \`headingAt(split, w)\` at the same split. The straight launch is the check's assumption: whatever the thrower's own aim adds at the hog line is the difference.`,
    `Hog speed: gap = (speedAt(split, 6.401) - implied) / implied, where implied is the speed at the hog line from running the fitted ice backwards from the hit's measured start state.`, "",
    `Over the hits the maps were fitted on:`, "", ...fit.lines);
  L.push("", "By split (hits the maps were fitted on):", "", "| split | hits | median gap | median abs | worst abs |", "|---|---|---|---|---|");
  const edges = [0, 11, 12, 13, 14, 16, Infinity];
  for (let i = 0; i + 1 < edges.length; i++) {
    const g = c.gap.filter(x => x.split >= edges[i] && x.split < edges[i + 1]);
    if (!g.length) continue;
    const lab = edges[i + 1] === Infinity ? `>= ${edges[i]}` : `${edges[i]} .. ${edges[i + 1]}`;
    L.push(`| ${lab} | ${g.length} | ${fmt(median(g.map(x => x.rel)) * 100, 3)}% | ${fmt(median(g.map(x => Math.abs(x.rel))) * 100, 3)}% | ${fmt(Math.max(...g.map(x => Math.abs(x.rel))) * 100, 3)}% |`);
  }
  L.push("");
  return L.join("\n");
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(e => { console.error(e); process.exit(1); });
}
