// Fit the hit simulator's stone-on-stone contact on real hits, write it into frontend/core/hitsim-params.mjs (through writeParams) and a report beside the data.
//
//   node scripts/hitsim/fit_contact.mjs <dir> --from 2026-10-24 --to 2026-11-20 [--reps 20] [--seed 1] [--report PATH] [--no-write]
//
// <dir> holds hits.jsonl (scripts/hitsim/reduce.mjs); the report goes to <dir>/contact-fit.md.
//
// Each hit row is replayed (replay.mjs: the stones before the throw plus the shooter at its
// measured start, with the ice and throw maps as fit_ice.mjs left them) and scored by where
// the stones finished (hitLoss: Huber, delta 0.15 m, summed over the shooter, the struck
// stones and the `still` stones the simulation moved). The loss is the mean over rows.
//
//   Rows are replayed only if replay.mjs's replayable(row) says so (a sense of curl and an rpm: R16).
//   contact.{eFull, eThin, kappa, mu} are fitted with Nelder-Mead from the seed values, clamped:
//   e in [0.5, 1], kappa in [0.3, 0.7], mu in [0, 1]. throw.spinFactor is held at 1 (R15): the
//   ice and the heading map were fitted with it at 1, and the curl's min(1, |w|/wSat) couples them.
//   Bootstrap: whole games (sids) resampled, --reps (20) runs warm-started from the full-data
//   optimum, at most 80 iterations each.
//   If one loss evaluation over the rows takes over 10 s the fit and bootstrap run on a seeded
//   subsample of whole games holding about 3,000 hits (R5); the report says so.
//   It writes check: null (R25): run check.mjs next, then rebuild the site (scripts/hitsim/README.md).
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { PARAMS } from "../../frontend/core/hitsim-params.mjs";
import { readJsonl, inWindow, nelderMead, bootstrapGames, prng, quantile, median } from "./lib.mjs";
import { writeParams } from "./write_params.mjs";
import { replayHit, replayable, hitLoss, finishErrors, STILL_TOL } from "./replay.mjs";

// What the fit starts from and compares with (not whatever the params file holds now).
export const SEED_CONTACT = { eFull: 0.9, eThin: 0.78, kappa: 0.5, mu: 0.3 };
export const SEED_SPIN = 1;
export const KEYS = ["eFull", "eThin", "kappa", "mu"];
export const BOUNDS = { eFull: [0.5, 1], eThin: [0.5, 1], kappa: [0.3, 0.7], mu: [0, 1] };
const STEP = { eFull: 0.05, eThin: 0.05, kappa: 0.05, mu: 0.1 };
const SUBSAMPLE_ROWS = 3000;
const SLOW_EVAL_S = 10;

const clampTo = (k, v) => Math.min(BOUNDS[k][1], Math.max(BOUNDS[k][0], v));

// P with the contact of the vector x over KEYS (clamped); the throw (spinFactor included) is P's.
export function paramsOf(x, P) {
  const v = Object.fromEntries(KEYS.map((k, i) => [k, clampTo(k, x[i])]));
  return {
    ...P,
    contact: { ...P.contact, eFull: v.eFull, eThin: v.eThin, kappa: v.kappa, mu: v.mu },
  };
}

export const vectorOf = P => [P.contact.eFull, P.contact.eThin, P.contact.kappa, P.contact.mu].map((v, i) => clampTo(KEYS[i], v));

// The weighted mean loss of `rows` (weights default to 1) under P, and its terms.
export function meanLoss(rows, P, weights = null) {
  let wsum = 0;
  const t = { total: 0, shooter: 0, struck: 0, still: 0 };
  for (let i = 0; i < rows.length; i++) {
    const w = weights ? weights[i] : 1;
    const l = hitLoss(rows[i], replayHit(rows[i], P));
    for (const k of Object.keys(t)) t[k] += w * l[k];
    wsum += w;
  }
  for (const k of Object.keys(t)) t[k] /= wsum;
  return t;
}

function fitVector(rows, weights, P, { x0, steps, maxIter = 400, tol = 1e-8 } = {}) {
  const start = x0 ?? vectorOf(P);
  let evals = 0;
  const f = x => {
    evals++;
    const l = meanLoss(rows, paramsOf(x, P), weights).total;
    return Number.isFinite(l) ? l : 1e3;
  };
  const r = nelderMead(f, start, steps ?? KEYS.map(k => STEP[k]), { maxIter, tol });
  const x = r.x.map((v, i) => clampTo(KEYS[i], v));
  return { x, loss: r.f, evals };
}

// Fit contact.{eFull, eThin, kappa, mu} on hit rows, starting from P's values (the rows are
// replayed as given: filter them with replayable first): {contact: {eFull, eThin, kappa, mu}, loss, evals}.
export function fitContact(rows, P, opts = {}) {
  const r = fitVector(rows, rows.map(() => 1), P, opts);
  const p = paramsOf(r.x, P);
  return { contact: { eFull: p.contact.eFull, eThin: p.contact.eThin, kappa: p.contact.kappa, mu: p.contact.mu },
    loss: r.loss, evals: r.evals };
}

// What the fit hands writeParams: the contact, spinFactor held (R15), the games and hit rows it
// used (R17; from, to and rocks stay as fit_ice wrote them), and no check: the old one was of
// other values, so the page says "not yet checked" until check.mjs runs (R25).
export function contactPatch({ date, games, hits, contact }) {
  return { version: date, fitted: true, data: { games, hits }, contact, throw: { spinFactor: SEED_SPIN }, check: null };
}

// ---- the report ---------------------------------------------------------------------------

const fmt = (v, d = 4) => (Number.isFinite(v) ? Number(v.toPrecision(d)).toString() : "n/a");
const range = (vals, d = 4) => `${fmt(quantile(vals, 0.025), d)} .. ${fmt(quantile(vals, 0.975), d)}`;
const sig6 = v => Number(v.toPrecision(6));
const cm = v => `${fmt(v * 100, 3)} cm`;

function seattleToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles" }).format(new Date());
}

// Per-row losses and finish distances under P.
function evaluate(rows, P) {
  const per = rows.map(r => {
    const res = replayHit(r, P);
    return { loss: hitLoss(r, res), err: finishErrors(r, res), res };
  });
  return per;
}

function main(argv) {
  const args = { reps: 20, seed: 1, write: true, report: null };
  const pos = [];
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--from") args.from = argv[++i];
    else if (a === "--to") args.to = argv[++i];
    else if (a === "--reps") args.reps = Number(argv[++i]);
    else if (a === "--seed") args.seed = Number(argv[++i]);
    else if (a === "--report") args.report = argv[++i];
    else if (a === "--no-write") args.write = false;
    else pos.push(a);
  }
  const dir = pos[0];
  if (!dir || !args.from || !args.to) throw new Error("usage: fit_contact.mjs <dir> --from YYYY-MM-DD --to YYYY-MM-DD");
  return run(dir.replace(/^~(?=\/)/, process.env.HOME), args);
}

async function run(dir, { from, to, reps, seed, write, report: reportPath }) {
  const log = m => console.error(`[${new Date().toISOString().slice(11, 19)}] ${m}`);
  const hitsAll = readJsonl(path.join(dir, "hits.jsonl")).filter(r => inWindow(r, from, to));
  const usable = hitsAll.filter(replayable);
  const sensed = r => r.curl === "left" || r.curl === "right";
  const skipped = { noCurl: hitsAll.filter(r => !sensed(r)).length, noRpm: hitsAll.filter(r => sensed(r) && !Number.isFinite(r.rpm)).length };
  log(`window ${from}..${to}: ${hitsAll.length} hit rows, ${usable.length} replayable (skipped ${skipped.noCurl} with no curl, ${skipped.noRpm} with no rpm)`);
  const base = { ...PARAMS, contact: { ...PARAMS.contact, ...SEED_CONTACT }, throw: { ...PARAMS.throw, spinFactor: SEED_SPIN } };

  let rows = usable;
  const t0 = Date.now();
  meanLoss(rows, base);
  const evalS = (Date.now() - t0) / 1000;
  log(`one loss evaluation over ${rows.length} rows: ${evalS.toFixed(2)} s`);
  let subsample = null;
  if (evalS > SLOW_EVAL_S) {
    const per = new Map();
    for (const r of rows) per.set(r.sid, (per.get(r.sid) ?? 0) + 1);
    const games = [...per.keys()];
    const rnd = prng(seed + 2);
    for (let i = games.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [games[i], games[j]] = [games[j], games[i]]; }
    const keep = new Set();
    let n = 0;
    for (const g of games) { if (n >= SUBSAMPLE_ROWS) break; keep.add(g); n += per.get(g); }
    rows = rows.filter(r => keep.has(r.sid));
    subsample = { games: keep.size, rows: rows.length };
    log(`slow: fitting on a seeded subsample of ${keep.size} games, ${rows.length} rows`);
  }

  const full = fitVector(rows, rows.map(() => 1), base, { maxIter: 400 });
  const P = paramsOf(full.x, base);
  log(`fit: ${JSON.stringify(Object.fromEntries(KEYS.map((k, i) => [k, full.x[i]])))} loss ${full.loss.toFixed(6)} in ${full.evals} evaluations`);

  const boot = bootstrapGames(rows, sample => {
    const counts = new Map();
    for (const r of sample) counts.set(r, (counts.get(r) ?? 0) + 1);
    const uniq = [...counts.keys()];
    const f = fitVector(uniq, uniq.map(r => counts.get(r)), base, { x0: full.x, steps: KEYS.map(k => STEP[k] / 5), maxIter: 80 });
    log(`  bootstrap rep: ${f.x.map(v => v.toFixed(4)).join(" ")}`);
    return Object.fromEntries(KEYS.map((k, i) => [k, f.x[i]]));
  }, reps, seed + 3);

  const seedEval = evaluate(rows, base), fitEval = evaluate(rows, P);
  const games = new Set(rows.map(r => r.sid)).size;
  if (write) {
    await writeParams(contactPatch({ date: seattleToday(), games, hits: rows.length,
      contact: Object.fromEntries(KEYS.map(k => [k, sig6(P.contact[k])])) }));
  }
  const out = reportPath ?? path.join(dir, "contact-fit.md");
  fs.writeFileSync(out, report({ from, to, reps, hitsAll, skipped, rows, subsample, evalS, full, boot, base, P, seedEval, fitEval, games }));
  log(`wrote ${out}`);
}

// How much the loss moves when one fitted value is put back to its seed value (or, for mu, to
// 0 and 0.1), the others held at the fit: a value whose loss barely moves is not pinned by the
// data. Markdown lines.
export function profileLines(rows, base, xFit) {
  const at = (k, v) => xFit.map((u, i) => (KEYS[i] === k ? v : u));
  const seedOf = k => SEED_CONTACT[k];
  const fitLoss = meanLoss(rows, paramsOf(xFit, base)).total;
  const L = ["| one value changed | value | loss | vs fit |", "|---|---|---|---|"];
  const add = (k, v) => {
    const l = meanLoss(rows, paramsOf(at(k, v), base)).total;
    L.push(`| ${k} | ${v} | ${fmt(l, 4)} | ${l >= fitLoss ? "+" : ""}${fmt((l / fitLoss - 1) * 100, 3)}% |`);
  };
  for (const k of KEYS) add(k, seedOf(k));
  add("mu", 0); add("mu", 0.1); add("eThin", clampTo("eThin", xFit[0]));
  return L;
}

function termMeans(ev) {
  const t = { total: 0, shooter: 0, struck: 0, still: 0 };
  for (const e of ev) for (const k of Object.keys(t)) t[k] += e.loss[k] / ev.length;
  return t;
}

// Finish distances (m) of the shooters and of the struck stones.
function dists(ev) {
  return { shooter: ev.map(e => e.err.shooter), struck: ev.flatMap(e => e.err.struck) };
}

function report(c) {
  const { P, base } = c;
  const L = [];
  const warn = [];
  if (P.contact.eFull > 0.98) warn.push(`eFull is ${fmt(P.contact.eFull)}, above 0.98: past what stones do on ice (nearly elastic).`);
  if (P.contact.eThin > 0.98) warn.push(`eThin is ${fmt(P.contact.eThin)}, above 0.98.`);
  for (const k of KEYS) {
    const v = P.contact[k];
    const [lo, hi] = BOUNDS[k];
    if (v <= lo + 1e-6 || v >= hi - 1e-6) warn.push(`${k} sits at its clamp (${v}, allowed ${lo}..${hi}).`);
  }
  L.push("# Contact fit", "");
  if (warn.length) L.push("## Warning", "", ...warn.map(w => `- ${w}`), "");
  L.push(`Window ${c.from} .. ${c.to}. Fitted ${seattleToday()} by scripts/hitsim/fit_contact.mjs. The ice and the throw weight/heading maps are as fit_ice.mjs left them (not refitted).`,
    "", `throw.spinFactor is held at ${SEED_SPIN}, not fitted: the ice and the heading map were fitted with it at ${SEED_SPIN}, and the curl's min(1, |w|/wSat) couples them. (An earlier free fit that also replayed the rows with no curl read gave spinFactor 0.7645, and putting it back to 1 cost only +0.26% loss.)`, "");

  const seedT = termMeans(c.seedEval), fitT = termMeans(c.fitEval);
  L.push("## Counts", "",
    `- Hit rows in the window: ${c.hitsAll.length}; skipped as not replayable: ${c.skipped.noCurl + c.skipped.noRpm} (${c.skipped.noCurl} with no sense of curl, ${c.skipped.noRpm} with a curl but no rpm: the spin direction or size is unknown, and a guess would be wrong about half the time; R16); replayable: ${c.hitsAll.length - c.skipped.noCurl - c.skipped.noRpm}.`,
    `- Games in the rows the fit used: ${c.games}; rows the fit used: ${c.rows.length}`,
    c.subsample
      ? `- **Subsample.** One loss evaluation over all ${c.hitsAll.length - c.skipped.noCurl - c.skipped.noRpm} replayable rows took ${c.evalS.toFixed(2)} s (over 10 s), so the fit and bootstrap used a seeded subsample of ${c.subsample.games} whole games, ${c.subsample.rows} rows.`
      : `- Full data: one loss evaluation over all ${c.rows.length} replayable rows takes ${c.evalS.toFixed(2)} s, so the fit and bootstrap used every row.`,
    `- Fit: ${c.full.evals} loss evaluations from the seed values; final loss ${fmt(c.full.loss, 5)}.`, "");

  L.push("## Fitted values", "",
    `Ranges are 95% from a game bootstrap of ${c.boot.length} reps (each warm-started from the full-data optimum, at most 80 iterations; a 2.5-97.5% range of ${c.boot.length} reps is rough: roughly the extremes).`, "",
    "| value | seed | fitted | 95% range |", "|---|---|---|---|");
  for (const k of KEYS) {
    L.push(`| contact.${k} | ${SEED_CONTACT[k]} | ${fmt(P.contact[k], 4)} | ${range(c.boot.map(b => b[k]), 4)} |`);
  }

  L.push("", "## Loss", "",
    "Mean per hit row, Huber (delta 0.15 m) summed over the stones of each kind.", "",
    "| | total | shooter | struck | still |", "|---|---|---|---|---|",
    `| seed | ${fmt(seedT.total, 4)} | ${fmt(seedT.shooter, 4)} | ${fmt(seedT.struck, 4)} | ${fmt(seedT.still, 4)} |`,
    `| fitted | ${fmt(fitT.total, 4)} | ${fmt(fitT.shooter, 4)} | ${fmt(fitT.struck, 4)} | ${fmt(fitT.still, 4)} |`, "");

  const dominated = ev => ev.filter(e => e.loss.still > 0 && e.loss.still > e.loss.shooter + e.loss.struck).length;
  const stillRows = ev => ev.filter(e => e.loss.still > 0).length;
  L.push(`Rows whose loss is dominated by the \`still\` term (still > shooter + struck): seed ${dominated(c.seedEval)}, fitted ${dominated(c.fitEval)} of ${c.rows.length}; rows with any still loss (a stone beyond ${STILL_TOL * 100} cm moved): seed ${stillRows(c.seedEval)}, fitted ${stillRows(c.fitEval)}.`, "");

  const sd = dists(c.seedEval), fd = dists(c.fitEval);
  const q = (a, p) => cm(quantile(a, p));
  L.push("## Finish distance", "",
    "Distance between the simulated and the real finish of a stone, metres on the fit rows (a stone that really left play scores how far the simulation left it from leaving; both left: 0).", "",
    "| | n | median | p90 |", "|---|---|---|---|",
    `| shooter, seed | ${sd.shooter.length} | ${q(sd.shooter, 0.5)} | ${q(sd.shooter, 0.9)} |`,
    `| shooter, fitted | ${fd.shooter.length} | ${q(fd.shooter, 0.5)} | ${q(fd.shooter, 0.9)} |`,
    `| struck, seed | ${sd.struck.length} | ${q(sd.struck, 0.5)} | ${q(sd.struck, 0.9)} |`,
    `| struck, fitted | ${fd.struck.length} | ${q(fd.struck, 0.5)} | ${q(fd.struck, 0.9)} |`, "");

  L.push("## What the data pins", "",
    "Loss (mean per row) with one value moved and the rest at the fit; the last row sets eThin = eFull (no cut dependence).", "",
    ...profileLines(c.rows, base, c.full.x), "");

  // How the 0.05-0.10 m "moved" bin, the most populated, may be house-read jitter: how many
  // struck stones are off by less than 10 cm already.
  const small = a => a.filter(d => d < 0.1).length;
  L.push("## Notes", "",
    `- Struck stones within 10 cm of their real finish: seed ${small(sd.struck)} of ${sd.struck.length}, fitted ${small(fd.struck)} of ${fd.struck.length}. Moves of 5-10 cm are the most populated "moved" bin in the rows and may include house-read jitter, so a fit cannot be expected to bring them to zero.`,
    `- The seed column fits from contact (${JSON.stringify(SEED_CONTACT)}) and spinFactor ${SEED_SPIN} on the fitted ice (${JSON.stringify(base.ice)}).`, "");
  return L.join("\n");
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(e => { console.error(e); process.exit(1); });
}
