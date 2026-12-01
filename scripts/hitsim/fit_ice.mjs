// Fit the hit simulator's ice and its throw mapping on the reduced rows, write them into
// frontend/core/hitsim-params.mjs (through writeParams) and a report beside the data.
//
//   node scripts/hitsim/fit_ice.mjs <dir> --from 2026-10-24 --to 2026-11-20 [--reps 30] [--seed 1] [--no-write]
//
// <dir> holds ice.jsonl and hits.jsonl (scripts/hitsim/reduce.mjs); the report goes to
// <dir>/ice-fit.md. Sheet frame: metres, +y up-sheet, stones travel -y.
//
//   ice.{c0, c1, v1, k1, v2}  each ice row is started alone at its first trusted sample, with
//       the velocity fitted over its first 0.5 s and spin spinAt(turn, rpm), and run through
//       the engine's own iceStep. The loss is the mean over the row's later track samples of
//       Huber(distance to the real position, 0.05 m), plus Huber(distance to the real rest);
//       the rows' losses are averaged. Parameters are fitted as logs (all stay positive).
//   throw.weight   least squares of a hit's start speed on [1, 21.945/split, start.y].
//   throw.heading  least squares of a hit's heading off -y, signed toward its curl, on split.
//   Bootstrap: whole games (sids) resampled; 200 reps for the two linear fits, --reps (30)
//       warm-started Nelder-Mead runs of at most 80 iterations for the ice.
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { PARAMS } from "../../frontend/core/hitsim-params.mjs";
import { iceStep, alongDecel } from "../../frontend/core/hitsim-ice.mjs";
import { spinAt, speedAt, headingAt, HOG_Y } from "../../frontend/core/hitsim-throw.mjs";
import { readJsonl, inWindow, nelderMead, huber, bootstrapGames, prng, quantile, median } from "./lib.mjs";
import { writeParams } from "./write_params.mjs";

export const DT = 0.02;               // s, the fit's integration step
const HUBER_DELTA = 0.05;             // m
const VEL_WINDOW = 0.5;               // s of track the start velocity is fitted over
const T_MAX = 60;                     // s, a run is cut here
const ICE_KEYS = ["c0", "c1", "v1", "k1", "v2"];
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

// Slope of v on t by least squares.
function slope(ts, vs) {
  const n = ts.length, mt = ts.reduce((a, b) => a + b, 0) / n, mv = vs.reduce((a, b) => a + b, 0) / n;
  let num = 0, den = 0;
  for (let i = 0; i < n; i++) { num += (ts[i] - mt) * (vs[i] - mv); den += (ts[i] - mt) ** 2; }
  return den > 0 ? num / den : NaN;
}

// An ice row as the fit runs it: start state, times from the start, the real positions
// and rest. null when the row cannot be run (no sense of curl, no rpm, too few samples
// in the first 0.5 s, not heading down-sheet).
export function prepRow(row, P) {
  if (!row.curl || row.rpm == null || !row.rest || !row.track || row.track.length < 3) return null;
  const [t0, x0, y0] = row.track[0];
  const early = row.track.filter(p => p[0] - t0 <= VEL_WINDOW + 1e-9);
  if (early.length < 3) return null;
  const ts = early.map(p => p[0] - t0);
  const vx = slope(ts, early.map(p => p[1])), vy = slope(ts, early.map(p => p[2]));
  if (!(vy < 0) || !Number.isFinite(vx)) return null;
  const w = spinAt(turnOf(row.curl), row.rpm, P);
  return {
    sid: row.sid, row, start: { x: x0, y: y0, vx, vy, w },
    times: row.track.slice(1).map(p => p[0] - t0), xs: row.track.slice(1).map(p => [p[1], p[2]]),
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

// The fit's box, on the ice values. The data barely constrains the speed scales v1 and
// v2 (the loss moves by under 1% from v2 = 0.15 to v2 -> infinity), and unbounded they
// run off to 1e-7 and 1e3; inside the box they stay readable. A fitted value sitting on
// a bound says the data did not pin it.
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

// Fit the ice on raw ice rows: {ice: {c0, c1, v1, k1, v2, ...rest of P.ice}, loss, n, evals}.
export function fitIce(rows, P, opts = {}) {
  const prepped = rows.map(r => prepRow(r, P)).filter(Boolean);
  const r = fitPrepared(prepped, prepped.map(() => 1), P, opts);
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

// throw.weight: start speed ~ c0 + c1 * 21.945/split + c2 * start.y
export function fitWeight(hits) {
  const rows = hits.filter(hasSplit);
  const [c0, c1, c2] = lstsq(rows.map(h => [1, HOG_TO_HOG / h.split, h.start.y]),
    rows.map(h => Math.hypot(h.start.vx, h.start.vy)));
  return { c0, c1, c2, n: rows.length };
}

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

function main(argv) {
  const args = { reps: 30, seed: 1, write: true };
  const pos = [];
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--from") args.from = argv[++i];
    else if (a === "--to") args.to = argv[++i];
    else if (a === "--reps") args.reps = Number(argv[++i]);
    else if (a === "--seed") args.seed = Number(argv[++i]);
    else if (a === "--no-write") args.write = false;
    else pos.push(a);
  }
  const dir = pos[0];
  if (!dir || !args.from || !args.to) throw new Error("usage: fit_ice.mjs <dir> --from YYYY-MM-DD --to YYYY-MM-DD");
  return run(dir.replace(/^~(?=\/)/, process.env.HOME), args);
}

async function run(dir, { from, to, reps, seed, write }) {
  const log = m => console.error(`[${new Date().toISOString().slice(11, 19)}] ${m}`);
  const iceAll = readJsonl(path.join(dir, "ice.jsonl")).filter(r => inWindow(r, from, to));
  const hitsAll = readJsonl(path.join(dir, "hits.jsonl")).filter(r => inWindow(r, from, to));
  log(`window ${from}..${to}: ${iceAll.length} ice rows, ${hitsAll.length} hit rows`);

  // -- the linear throw fits
  const hits = hitsAll.filter(h => h.start && Number.isFinite(h.start.vy));
  const weight = fitWeight(hits), heading = fitHeading(hits);
  const BOOT = 200;
  const wBoot = bootstrapGames(hits, s => fitWeight(s), BOOT, seed);
  const hBoot = bootstrapGames(hits, s => fitHeading(s), BOOT, seed + 1);
  log(`weight ${JSON.stringify(weight)}; heading ${JSON.stringify(heading)}`);

  // -- the ice
  let prepped = iceAll.map(r => prepRow(r, PARAMS)).filter(Boolean);
  const dropped = iceAll.length - prepped.length;
  const usable = prepped.length;
  const t0 = Date.now();
  makeLoss(prepped, prepped.map(() => 1), PARAMS.ice)(ICE_KEYS.map(k => Math.log(PARAMS.ice[k])));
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
  const full = fitPrepared(prepped, prepped.map(() => 1), PARAMS, { maxIter: 400 });
  log(`ice fit: ${JSON.stringify(full.ice)} loss ${full.loss.toFixed(6)} in ${full.evals} evaluations`);
  // How much the speed scales matter: the same fit with v1 and v2 held at the seed's values.
  const held = fitPrepared(prepped, prepped.map(() => 1), PARAMS, { maxIter: 400, fixed: { v1: PARAMS.ice.v1, v2: PARAMS.ice.v2 } });
  log(`v1, v2 held at the seed: ${JSON.stringify(held.ice)} loss ${held.loss.toFixed(6)}`);
  const iceBoot = bootstrapGames(prepped, sample => {
    const counts = new Map();
    for (const r of sample) counts.set(r, (counts.get(r) ?? 0) + 1);
    const rows = [...counts.keys()];
    const f = fitPrepared(rows, rows.map(r => counts.get(r)), PARAMS, { x0: full.x, steps: full.x.map(() => 0.05), maxIter: 80 });
    log(`  bootstrap rep: ${JSON.stringify(f.ice)}`);
    return f.ice;
  }, reps, seed + 3);

  // -- the fitted parameters, and the cross-checks that need them
  const fitted = {
    ice: Object.fromEntries(ICE_KEYS.map((k, i) => [k, sig6(full.ice[k])])),
    throw: {
      weight: { c0: sig6(weight.c0), c1: sig6(weight.c1), c2: sig6(weight.c2) },
      heading: { h0: sig6(heading.h0), h1: sig6(heading.h1) },
    },
  };
  const P = { ...PARAMS, ice: { ...PARAMS.ice, ...fitted.ice }, throw: { ...PARAMS.throw, ...fitted.throw } };
  const gap = hogGap(hits, P), hdg = headingCheck(hits, P);
  const seedLoss = makeLoss(prepped, prepped.map(() => 1), PARAMS.ice)(ICE_KEYS.map(k => Math.log(PARAMS.ice[k])));
  const errs = ice => {
    const rs = prepped.map(r => rowLoss(r, ice));
    return { rest: rs.map(x => x.restErr) };
  };
  const seedErr = errs(PARAMS.ice), fitErr = errs(P.ice);

  const games = new Set([...iceAll.map(r => r.sid), ...hitsAll.map(r => r.sid)]).size;
  if (write) {
    await writeParams({
      version: seattleToday(), fitted: true,
      data: { from, to, games, hits: weight.n, rocks: usable },
      ...fitted,
    });
  }
  fs.writeFileSync(path.join(dir, "ice-fit.md"),
    report({ from, to, reps, hits: hitsAll.length, weight, heading, wBoot, hBoot, iceAll, usable, dropped, subsample, evalS,
      hits_: hits, full, held, iceBoot, P, gap, hdg, seedLoss, seedErr, fitErr, games, prepped }));
  log(`wrote ${path.join(dir, "ice-fit.md")}`);
}

const Y_BINS = [[-2, -0.5], [-0.5, 0.5], [0.5, 1.5], [1.5, 2.3], [2.3, 3.1]];

// dv/dy of a stone slowing under the fitted ice, at 1 m/s: a / v.
function speedSlopeFromIce(P) {
  return alongDecel(1, P.ice);
}

function report(c) {
  const { P, gap, hdg } = c;
  const hdgDiff = hdg.map(x => x.diff);
  const hdgMed = median(hdgDiff), hdgAbs = median(hdgDiff.map(Math.abs));
  const rel = gap.map(g => g.rel), worst = gap.reduce((a, b) => (Math.abs(b.rel) > Math.abs(a.rel) ? b : a));
  const L = [];
  L.push("# Ice and throw fit", "");
  if (Math.abs(hdgMed) >= 1) {
    L.push(`**Heading cross-check is off by ${fmt(hdgMed, 3)} degrees (median), more than the 1 degree the plan expected.** See "Heading cross-check" below.`, "");
  }
  const notes = [];
  const pinned = ICE_KEYS.filter(k => Math.abs(Math.log(P.ice[k] / BOUNDS[k][0])) < 1e-3 || Math.abs(Math.log(P.ice[k] / BOUNDS[k][1])) < 1e-3);
  if (pinned.length) notes.push(`${pinned.join(", ")} sit${pinned.length === 1 ? "s" : ""} on a bound of the fit's box: the data does not pin ${pinned.length === 1 ? "it" : "them"} (see Flatness). Their bootstrap ranges are the bound itself.`);
  if (c.weight.c2 < 0) notes.push(`throw.weight.c2 is negative (${fmt(c.weight.c2, 3)} per metre): for the same split, a hit's start speed falls toward the edge of the trusted zone. A slowing stone should speed up with y. See "Start speed against start y".`);
  if (Math.abs(median(rel)) > 0.1) notes.push(`The hog-line speed from \`speedAt\` is ${fmt(median(rel) * 100, 3)}% (median) from the one the fitted ice implies, worst ${fmt(worst.rel * 100, 3)}%: more than the 10% seen in Task 4's review.`);
  if (notes.length) L.push("## Read first", "", ...notes.map(n => `- ${n}`), "");
  L.push(`Window ${c.from} .. ${c.to}. Fitted ${seattleToday()} by scripts/hitsim/fit_ice.mjs.`, "",
    "## Counts", "",
    `- Games: ${c.games}`,
    `- Hit rows in the window: ${c.hits}; used by the weight and heading fits: ${c.weight.n} (heading: ${c.heading.n}; rows with no split or no curl sense are left out)`,
    `- Ice rows in the window: ${c.iceAll.length}; run by the ice fit: ${c.usable} (${c.dropped} dropped: no curl sense, no rpm, or too few samples in the first 0.5 s)`,
    c.subsample
      ? `- **Subsample.** One loss evaluation over all ${c.usable} rows took ${c.evalS.toFixed(2)} s (over 2 s), so the ice was fitted and bootstrapped on a seeded subsample of ${c.subsample.games} whole games, ${c.subsample.rows} rows.`
      : `- Full data: one loss evaluation over all ${c.usable} ice rows takes ${c.evalS.toFixed(2)} s, so the ice was fitted and bootstrapped on every row.`,
    `- Ice fit: ${c.full.evals} loss evaluations; final loss ${fmt(c.full.loss, 5)} (seed ice: ${fmt(c.seedLoss, 5)}).`,
    `- Flatness: with v1 and v2 held at their seed values (${PARAMS.ice.v1}, ${PARAMS.ice.v2}) and only c0, c1, k1 free, the loss is ${fmt(c.held.loss, 5)} (c0 ${fmt(c.held.ice.c0, 4)}, c1 ${fmt(c.held.ice.c1, 4)}, k1 ${fmt(c.held.ice.k1, 4)}), ${fmt((c.held.loss / c.full.loss - 1) * 100, 2)}% above the free fit.`,
    `- Bounds on the ice values (a value on a bound is not pinned by the data): ${ICE_KEYS.map(k => `${k} ${BOUNDS[k][0]}..${BOUNDS[k][1]}`).join(", ")}. At a bound in this fit: ${ICE_KEYS.filter(k => Math.abs(Math.log(c.P.ice[k] / BOUNDS[k][0])) < 1e-3 || Math.abs(Math.log(c.P.ice[k] / BOUNDS[k][1])) < 1e-3).join(", ") || "none"}.`,
    "", "## Fitted values", "",
    `Ranges are 95% from a game bootstrap: ${c.iceBoot.length} reps for the ice (each warm-started from the full optimum, at most 80 iterations; a 2.5-97.5% range of ${c.iceBoot.length} reps is rough), 200 reps for the throw maps.`,
    "", "| value | seed | fitted | 95% range |", "|---|---|---|---|");
  for (const k of ICE_KEYS) {
    L.push(`| ice.${k} | ${PARAMS.ice[k]} | ${fmt(P.ice[k], 5)} | ${range(c.iceBoot.map(i => i[k]), 4)} |`);
  }
  const rowsW = [["throw.weight.c0", "c0", PARAMS.throw.weight.c0], ["throw.weight.c1", "c1", PARAMS.throw.weight.c1], ["throw.weight.c2", "c2", PARAMS.throw.weight.c2]];
  for (const [name, k, seed] of rowsW) L.push(`| ${name} | ${seed} | ${fmt(c.weight[k], 5)} | ${range(c.wBoot.map(w => w[k]), 4)} |`);
  L.push(`| throw.heading.h0 (deg) | ${PARAMS.throw.heading.h0} | ${fmt(c.heading.h0, 4)} | ${range(c.hBoot.map(h => h.h0), 3)} |`);
  L.push(`| throw.heading.h1 (deg/s) | ${PARAMS.throw.heading.h1} | ${fmt(c.heading.h1, 4)} | ${range(c.hBoot.map(h => h.h1), 3)} |`);
  const q = a => `median ${fmt(median(a) * 100, 3)} cm, p90 ${fmt(quantile(a, 0.9) * 100, 3)} cm`;
  L.push("", "Rest-position error (distance between the simulated and the real rest, fit rows):", "",
    `- seed ice: ${q(c.seedErr.rest)}`, `- fitted ice: ${q(c.fitErr.rest)}`);

  L.push("", "## Heading cross-check", "",
    `For each of ${hdg.length} fit-window hits: a stone launched straight down-sheet from the hog line at \`speedAt(split, hog)\`, with the hit's spin, run forward through the fitted ice to the hit's start y. Its heading there (degrees off -y, toward the curl) is what the curl alone gives. It is compared with the fitted heading \`headingAt(split, w)\` at the same split (the angle the throw module applies at contact).`, "",
    `- Fitted heading minus the ice run: median ${fmt(hdgMed, 3)} deg, median absolute ${fmt(hdgAbs, 3)} deg.`,
    `- The ice run alone: median ${fmt(median(hdg.map(x => x.ice)), 3)} deg. The fitted heading: median ${fmt(median(hdg.map(x => x.fitted)), 3)} deg. The measured start heading: median ${fmt(median(hdg.map(x => x.measured)), 3)} deg.`,
    "- The straight launch is the cross-check's assumption: whatever the thrower's own aim adds at the hog line is the difference.");

  L.push("", "## Hog-line speed: speedAt against the ice run backwards", "",
    `For each of ${gap.length} fit-window hits: \`speedAt(split, 6.401)\` (the linear weight map) against the speed at the hog line that the fitted ice, run backwards from the hit's measured start state, implies. Gap = (speedAt - implied) / implied.`, "",
    `- Median gap ${fmt(median(rel) * 100, 3)}%, median absolute ${fmt(median(rel.map(Math.abs)) * 100, 3)}%, 90th percentile absolute ${fmt(quantile(rel.map(Math.abs), 0.9) * 100, 3)}%.`,
    `- Worst: ${fmt(worst.rel * 100, 3)}% (split ${worst.split} s, speedAt ${fmt(worst.model, 4)} m/s against ${fmt(worst.implied, 4)} m/s, game ${worst.sid} end ${worst.end} rock ${worst.rock}).`,
    "", "By split (seconds, hog to hog):", "", "| split | hits | median gap | median abs | worst abs |", "|---|---|---|---|---|");
  const edges = [0, 11, 12, 13, 14, 16, Infinity];
  for (let i = 0; i + 1 < edges.length; i++) {
    const g = gap.filter(x => x.split >= edges[i] && x.split < edges[i + 1]);
    if (!g.length) continue;
    const lab = edges[i + 1] === Infinity ? `>= ${edges[i]}` : `${edges[i]} .. ${edges[i + 1]}`;
    L.push(`| ${lab} | ${g.length} | ${fmt(median(g.map(x => x.rel)) * 100, 3)}% | ${fmt(median(g.map(x => Math.abs(x.rel))) * 100, 3)}% | ${fmt(Math.max(...g.map(x => Math.abs(x.rel))) * 100, 3)}% |`);
  }
  L.push("", "The throw module is left as it is; this gap is the weight map's linear y-slope against the ice law.", "");
  L.push("## Start speed against start y", "",
    `The weight map's y-slope c2 is ${fmt(c.weight.c2, 3)} per metre: for the same split, a hit's measured start speed falls as its start y rises toward the edge of the trusted zone, where a slowing stone should show the opposite (the fitted ice says about +${fmt(speedSlopeFromIce(P), 2)} per metre). Median start speed (m/s) by split and start y, with the hit count:`,
    "", `| split | ${Y_BINS.map(([a, b]) => `y ${a}..${b}`).join(" | ")} |`, `|---|${Y_BINS.map(() => "---").join("|")}|`);
  for (const [a, b] of [[0, 10], [10, 11], [11, 12], [12, 13], [13, 20]]) {
    const cells = Y_BINS.map(([y0, y1]) => {
      const g = c.hits_.filter(h => hasSplit(h) && h.split >= a && h.split < b && h.start.y >= y0 && h.start.y < y1);
      return g.length ? `${fmt(median(g.map(h => Math.hypot(h.start.vx, h.start.vy))), 3)} (${g.length})` : "-";
    });
    L.push(`| ${a} .. ${b} | ${cells.join(" | ")} |`);
  }
  L.push("");
  return L.join("\n");
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(e => { console.error(e); process.exit(1); });
}
