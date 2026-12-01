// The check on hits the fit never saw: replay the held-out hit rows with the fitted values and
// with two baselines, report how far off the stones finish, and record the headline in
// frontend/core/hitsim-params.mjs (through writeParams).
//
//   node scripts/hitsim/check.mjs <dir> --from 2026-11-21 [--no-write]
//
// <dir> holds hits.jsonl (scripts/hitsim/reduce.mjs); the report goes to <dir>/check.md.
//
// Rows: hit rows dated --from or later (open-ended), replayable (R16), with start.y <= SPEED_Y.
// Three replays of each, all on the fitted ice and throw maps with spinFactor 1; only
// P.contact differs: the fitted values, the Hit Lab's, and a perfect collision.
// Headline (summarise): the median and p90 of every stone's finish distance pooled -- each
// replayed shooter and each struck stone -- from replay.mjs's finishErrors. The fit beats a
// baseline when both its pooled median and p90 are lower than that baseline's.
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { PARAMS } from "../../frontend/core/hitsim-params.mjs";
import { rockCovered, SPEED_Y } from "../../frontend/core/hitsim-throw.mjs";
import { readJsonl, inWindow, quantile } from "./lib.mjs";
import { writeParams } from "./write_params.mjs";
import { replayHit, replayable, finishErrors, SHOOTER_ID } from "./replay.mjs";

export const HIT_LAB = { eFull: 0.90, eThin: 0.78, kappa: 0.5, mu: 0.3 };
export const PERFECT = { eFull: 1, eThin: 1, kappa: 0.5, mu: 0 };
export const TOUCHING_M = 0.304;          // 2R + 2 cm
export const THIN_BELOW = 0.5;            // rockCovered under this is a thin hit
const OPEN_END = "9999-12-31";

// ---- pure pieces ----------------------------------------------------------------------------

// The pooled finish distances (m) of the replayed rows: each shooter's, then each struck stone's.
export function pooledErrors(rows, results) {
  const d = [];
  rows.forEach((row, i) => {
    const e = finishErrors(row, results[i]);
    d.push(e.shooter, ...e.struck);
  });
  return d;
}

// {median_m, p90_m, n}: the median and 90th percentile of the pooled finish distances; n is the rows.
export function summarise(rows, results) {
  const d = pooledErrors(rows, results);
  return { median_m: quantile(d, 0.5), p90_m: quantile(d, 0.9), n: rows.length };
}

export const BUCKETS = ["single takeout", "one moved, stayed", "two or more moved", "touching", "thin", "full", "no shooter contact"];

// The struck stone the shooter reaches first: of finish.struck (which is not in contact order),
// the one whose place before the throw is nearest the shooter's start. null if none.
function firstStruck(row) {
  let best = null, bestD = Infinity;
  for (const s of row.finish.struck) {
    const b = row.before.find(q => q.id === s.id);
    if (!b) continue;
    const d = Math.hypot(b.x - row.start.x, b.y - row.start.y);
    if (d < bestD) { best = b; bestD = d; }
  }
  return best;
}

// The overlapping buckets a row falls in. `cut` is the angle (rad) between the shooter's velocity
// and the line of centres at the replay's first contact involving the shooter, or null when the
// replay has none (such a row is counted under "no shooter contact" and neither thin nor full).
export function bucketsOf(row, cut) {
  const out = [];
  const struck = row.finish.struck;
  if (struck.length === 1) out.push(struck[0].to === null ? "single takeout" : "one moved, stayed");
  else if (struck.length >= 2) out.push("two or more moved");
  const first = firstStruck(row);
  if (first && row.before.some(b => b.id !== first.id && Math.hypot(b.x - first.x, b.y - first.y) <= TOUCHING_M)) out.push("touching");
  if (cut === null) out.push("no shooter contact");
  else out.push(rockCovered(cut) < THIN_BELOW ? "thin" : "full");
  return out;
}

// Replay `row` under P, also returning the cut at the shooter's first contact (null if it has
// none). The path to that contact does not depend on the contact values, so the cut is the same
// whichever P.contact is used; it is read from the fitted run.
export function replayWithCut(row, P) {
  let cut = null;
  const onContact = ({ a, b }) => {
    if (cut !== null) return;
    const [s, o] = a.id === SHOOTER_ID ? [a, b] : b.id === SHOOTER_ID ? [b, a] : [null, null];
    if (!s) return;
    const nx = o.x - s.x, ny = o.y - s.y, n = Math.hypot(nx, ny);
    cut = Math.atan2(Math.abs(s.vx * ny - s.vy * nx) / n, (s.vx * nx + s.vy * ny) / n);
  };
  const res = replayHit(row, P, { onContact });
  return { res, cut };
}

// ---- the report -----------------------------------------------------------------------------

const fmt = (v, d = 3) => (Number.isFinite(v) ? Number(v.toPrecision(d)).toString() : "n/a");
const cm = v => `${fmt(v * 100)} cm`;
const sig6 = v => Number(v.toPrecision(6));

function seattleToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles" }).format(new Date());
}

// Per-contact figures for the rows at `idx`: finish distances of the shooters, of the struck
// stones and pooled, and the left-play agreement of the struck stones.
function figures(rows, results, idx) {
  const shooter = [], struck = [];
  const left = { bothLeft: 0, realOnly: 0, simOnly: 0 };
  for (const i of idx) {
    const e = finishErrors(rows[i], results[i]);
    shooter.push(e.shooter);
    struck.push(...e.struck);
    for (const s of rows[i].finish.struck) {
      const real = s.to === null, sim = results[i].removed.some(r => r.id === s.id);
      if (real && sim) left.bothLeft++;
      else if (real) left.realOnly++;
      else if (sim) left.simOnly++;
    }
  }
  return { shooter, struck, pooled: [...shooter, ...struck], left };
}

const row3 = (label, f) => `| ${label} | ${cm(quantile(f.shooter, 0.5))} / ${cm(quantile(f.shooter, 0.9))} | ${cm(quantile(f.struck, 0.5))} / ${cm(quantile(f.struck, 0.9))} | ${cm(quantile(f.pooled, 0.5))} / ${cm(quantile(f.pooled, 0.9))} | ${f.left.bothLeft} | ${f.left.realOnly} | ${f.left.simOnly} |`;
const HEAD = ["| contact | shooter median / p90 | struck median / p90 | pooled median / p90 | really left, sim left | really left, sim stayed | really stayed, sim left |",
  "|---|---|---|---|---|---|---|"];

function table(rows, runs, idx) {
  return [...HEAD, ...runs.map(r => row3(r.name, figures(rows, r.results, idx)))];
}

// Whether `fit` beats `base` on the pooled finish distances: both median and p90 lower.
function beats(fit, base) {
  const f = { m: quantile(fit, 0.5), p: quantile(fit, 0.9) }, b = { m: quantile(base, 0.5), p: quantile(base, 0.9) };
  return { median: f.m < b.m, p90: f.p < b.p, both: f.m < b.m && f.p < b.p, dMedian: b.m - f.m, dP90: b.p - f.p };
}

const beatLine = (name, c) => `- ${name}: ${c.both ? "**beaten**" : "**not beaten**"} (median ${c.median ? "lower" : "not lower"} by ${cm(Math.abs(c.dMedian))}${c.median ? "" : " (the fit is higher)"}; p90 ${c.p90 ? "lower" : "not lower"} by ${cm(Math.abs(c.dP90))}${c.p90 ? "" : " (the fit is higher)"}).`;

function report(c) {
  const { from, counts, rows, runs, buckets, pooled } = c;
  const L = ["# Check on unseen hits", ""];
  const fitted = runs[0];
  const fp = pooled[fitted.name], hp = pooled["Hit Lab"], pp = pooled["perfect collision"];
  L.push(`Run ${c.date} by scripts/hitsim/check.mjs on the hits dated ${from} or later: games the fits never used (the ice and contact fits used 2026-10-24 .. 2026-11-20).`,
    "", "## Headline", "",
    `- **${rows.length} hit rows replayed**, ${fp.length} stones pooled (${rows.length} shooters plus ${fp.length - rows.length} struck stones).`,
    `- Pooled finish distance, median / p90: **fitted ${cm(quantile(fp, 0.5))} / ${cm(quantile(fp, 0.9))}**, Hit Lab ${cm(quantile(hp, 0.5))} / ${cm(quantile(hp, 0.9))}, perfect collision ${cm(quantile(pp, 0.5))} / ${cm(quantile(pp, 0.9))}.`,
    `- The fit beats a baseline when its pooled median and its pooled p90 are both lower. **Beats both: ${c.beatsBaselines ? "yes" : "no"}.**`,
    beatLine("Hit Lab", c.vsHitLab), beatLine("Perfect collision", c.vsPerfect), "");

  L.push("## Rows", "",
    `- Hit rows dated ${from} or later: ${counts.holdout}.`,
    `- Dropped as not replayable (R16): ${counts.noCurl + counts.noRpm} (${counts.noCurl} with no sense of curl, ${counts.noRpm} with a curl but no rpm: the spin direction or size would be a guess).`,
    `- Dropped for start.y above ${SPEED_Y} m (the speed zone; above it track speeds read low): ${counts.highStart}.`,
    `- Replayed: ${rows.length}.`, "");

  L.push("## What is replayed", "",
    "Every replay uses the fitted ice and throw maps with spinFactor 1; only the contact differs.", "",
    "| | eFull | eThin | kappa | mu |", "|---|---|---|---|---|",
    ...[["fitted", PARAMS.contact], ["Hit Lab", HIT_LAB], ["perfect collision", PERFECT]]
      .map(([n, k]) => `| ${n} | ${fmt(k.eFull, 4)} | ${fmt(k.eThin, 4)} | ${fmt(k.kappa, 4)} | ${fmt(k.mu, 4)} |`), "");

  L.push("## All rows", "",
    "Finish distance between the simulated and the real finish of a stone: shooter, struck stones, and both pooled (a stone that really left play scores how far the simulation left it from leaving; both left: 0). The last three columns count struck stones by whether they left play really and in the simulation.", "",
    ...table(rows, runs, rows.map((_, i) => i)), "");

  L.push("## By kind of hit", "",
    "Buckets overlap: a row can be in several. `thin` and `full` split rows by `rockCovered(cut) < 0.5` where the cut is the angle between the shooter's velocity and the line of centres at the replay's first contact involving the shooter; a replay with no such contact is in neither (it is counted under `no shooter contact`). The first-struck stone, for `touching`, is the struck stone whose place before the throw is nearest the shooter's start (the row's struck list is not in contact order).", "");
  const desc = {
    "single takeout": "exactly one struck stone, and it really left play",
    "one moved, stayed": "exactly one struck stone, still in play",
    "two or more moved": "two or more struck stones",
    "touching": `the first-struck stone's centre is within ${TOUCHING_M} m of another stone's before the throw`,
    "thin": `rockCovered(cut) < ${THIN_BELOW}`,
    "full": `rockCovered(cut) >= ${THIN_BELOW}`,
    "no shooter contact": "the fitted replay's shooter touches no stone",
  };
  for (const name of BUCKETS) {
    const idx = buckets[name];
    L.push(`### ${name} (n = ${idx.length} rows)`, "", `${desc[name]}.`, "");
    if (!idx.length) { L.push("No rows.", ""); continue; }
    L.push(...table(rows, runs, idx), "");
  }
  return L.join("\n");
}

// ---- running --------------------------------------------------------------------------------

function main(argv) {
  const args = { write: true };
  const pos = [];
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--from") args.from = argv[++i];
    else if (a === "--no-write") args.write = false;
    else pos.push(a);
  }
  if (!pos[0] || !args.from) throw new Error("usage: check.mjs <dir> --from YYYY-MM-DD [--no-write]");
  return run(pos[0].replace(/^~(?=\/)/, process.env.HOME), args);
}

async function run(dir, { from, write }) {
  const log = m => console.error(`[${new Date().toISOString().slice(11, 19)}] ${m}`);
  const holdout = readJsonl(path.join(dir, "hits.jsonl")).filter(r => inWindow(r, from, OPEN_END));
  const sensed = r => r.curl === "left" || r.curl === "right";
  const replayables = holdout.filter(replayable);
  const rows = replayables.filter(r => r.start.y <= SPEED_Y);
  const counts = {
    holdout: holdout.length,
    noCurl: holdout.filter(r => !sensed(r)).length,
    noRpm: holdout.filter(r => sensed(r) && !Number.isFinite(r.rpm)).length,
    highStart: replayables.length - rows.length,
  };
  log(`from ${from}: ${counts.holdout} hit rows, ${rows.length} replayed (dropped ${counts.noCurl} no curl, ${counts.noRpm} no rpm, ${counts.highStart} start above ${SPEED_Y} m)`);

  const withContact = contact => ({ ...PARAMS, contact: { ...PARAMS.contact, ...contact }, throw: { ...PARAMS.throw, spinFactor: 1 } });
  const fittedP = withContact(PARAMS.contact);
  const fittedRuns = rows.map(r => replayWithCut(r, fittedP));
  const cuts = fittedRuns.map(r => r.cut);
  const runs = [
    { name: "fitted", results: fittedRuns.map(r => r.res) },
    { name: "Hit Lab", results: rows.map(r => replayHit(r, withContact(HIT_LAB))) },
    { name: "perfect collision", results: rows.map(r => replayHit(r, withContact(PERFECT))) },
  ];
  const buckets = Object.fromEntries(BUCKETS.map(b => [b, []]));
  rows.forEach((r, i) => { for (const b of bucketsOf(r, cuts[i])) buckets[b].push(i); });

  const pooled = Object.fromEntries(runs.map(r => [r.name, pooledErrors(rows, r.results)]));
  const vsHitLab = beats(pooled.fitted, pooled["Hit Lab"]), vsPerfect = beats(pooled.fitted, pooled["perfect collision"]);
  const beatsBaselines = vsHitLab.both && vsPerfect.both;
  const head = summarise(rows, runs[0].results);
  log(`fitted: median ${cm(head.median_m)}, p90 ${cm(head.p90_m)} over ${head.n} rows; beats both baselines: ${beatsBaselines}`);

  const date = seattleToday();
  if (write) {
    await writeParams({ check: { median_m: sig6(head.median_m), p90_m: sig6(head.p90_m), n: head.n, date, beatsBaselines } });
  }
  const out = path.join(dir, "check.md");
  fs.writeFileSync(out, report({ from, date, counts, rows, runs, buckets, pooled, vsHitLab, vsPerfect, beatsBaselines }));
  log(`wrote ${out}`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(e => { console.error(e); process.exit(1); });
}
