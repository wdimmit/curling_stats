// The check on hits the fit never saw: replay the held-out hit rows with the fitted values and
// with two baselines, report how far off the stones finish, and record the headline in
// frontend/core/hitsim-params.mjs (through writeParams).
//
//   node scripts/hitsim/check.mjs <dir> --from 2026-11-21 [--no-write]
//
// <dir> holds hits.jsonl and ice.jsonl (scripts/hitsim/reduce.mjs); the report goes to <dir>/check.md.
// --from must be after the fits' window (PARAMS.data.to): it refuses otherwise (R25).
//
// Rows: hit rows dated --from or later (open-ended), replayable (R16), with start.y <= SPEED_Y.
// Three replays of each, all on the fitted ice and throw maps with spinFactor 1; only
// P.contact differs: the fitted values, the Hit Lab's, and a perfect collision.
// Headline (summarise): the median and p90 of every stone's finish distance pooled -- each
// replayed shooter and each struck stone -- from replay.mjs's finishErrors. The fit beats a
// baseline when both its pooled median and p90 are lower than that baseline's.
// Draws (drawCheck): the held-out ice rows (untouched draws) thrown as the page's draw plan; the
// median and p90 of the distance from the plan's target to the real rest go in check.draws.
// The page quotes inPlay instead (R23): the same distances over only the stones that really
// stayed in play, since a stone that left play really and in the simulation scores 0.
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { PARAMS } from "../../frontend/core/hitsim-params.mjs";
import { planDraw } from "../../frontend/core/hitsim-draw.mjs";
import { rockCovered, speedAt, headingAt, spinAt, SPEED_Y } from "../../frontend/core/hitsim-throw.mjs";
import { readJsonl, inWindow, quantile } from "./lib.mjs";
import { writeParams } from "./write_params.mjs";
import { replayHit, replayable, finishErrors, turnOf, SHOOTER_ID } from "./replay.mjs";

export const HIT_LAB = { eFull: 0.90, eThin: 0.78, kappa: 0.5, mu: 0.3 };
export const PERFECT = { eFull: 1, eThin: 1, kappa: 0.5, mu: 0 };
export const TOUCHING_M = 0.304;          // 2R + 2 cm
export const THIN_BELOW = 0.5;            // rockCovered under this is a thin hit
const OPEN_END = "9999-12-31";

// ---- pure pieces ----------------------------------------------------------------------------

// `from` if the hold-out starts after the fits' window (`data`, PARAMS.data), else an error:
// rows on or before data.to were fitted on.
export function holdoutFrom(from, data) {
  if (data?.to && from <= data.to) {
    throw new Error(`--from ${from} is inside the fits' window (${data.from} .. ${data.to}): the check needs hits the fits never saw`);
  }
  return from;
}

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

// {median_m, p90_m, n}: the finish distances of the stones that really stayed in play -- each
// shooter and struck stone whose real finish is on the sheet -- pooled; n is those stones.
export function inPlaySummary(rows, results) {
  const d = [];
  rows.forEach((row, i) => {
    const e = finishErrors(row, results[i]);
    if (row.finish.shooter !== null) d.push(e.shooter);
    row.finish.struck.forEach((s, k) => { if (s.to !== null) d.push(e.struck[k]); });
  });
  return { median_m: quantile(d, 0.5), p90_m: quantile(d, 0.9), n: d.length };
}

// {agree, really, sim}: struck stones that left play both really and in the simulation, that
// really left play, and that the simulation took out of play.
export function leftPlayCounts(rows, results) {
  const c = { agree: 0, really: 0, sim: 0 };
  rows.forEach((row, i) => {
    for (const s of row.finish.struck) {
      const real = s.to === null, sim = results[i].removed.some(r => r.id === s.id);
      if (real && sim) c.agree++;
      if (real) c.really++;
      if (sim) c.sim++;
    }
  });
  return c;
}

// The row's start as the page would throw it (R24's check line): the measured start position,
// with the speed and heading of the page's maps, speedAt and headingAt. null without a split.
export function plannerStart(row, P) {
  if (!(Number.isFinite(row.split) && row.split > 0)) return null;
  const v = speedAt(row.split, row.start.y, P);
  const h = headingAt(row.split, spinAt(turnOf(row.curl), row.rpm, P), P);
  return { ...row.start, vx: v * Math.sin(h), vy: -v * Math.cos(h) };
}

// The distances (m) from each held-out ice row's real rest to where the page's draw plan says an
// untouched stone from the same line, split, turn and rpm would stop. `ice` rows are the untouched
// draws that stopped in play; a row needs `hog` (the long camera's x at the far hog line, the
// plan's line), a split, a curl and an rpm. Returns {d, noHog, unreplayable, invalid}: the
// distances and the counts of rows left out for no hog crossing, for no split/curl/rpm, and for a
// plan the weight map calls too light.
export function drawDistances(iceRows, P) {
  const d = [];
  let noHog = 0, unreplayable = 0, invalid = 0;
  for (const r of iceRows) {
    if (!r.hog || !Number.isFinite(r.hog.x)) { noHog++; continue; }
    if (!(Number.isFinite(r.split) && r.split > 0) || (r.curl !== "left" && r.curl !== "right") || !Number.isFinite(r.rpm) || !r.rest) { unreplayable++; continue; }
    const plan = planDraw({ color: "red", lineX: r.hog.x, split: r.split, turn: turnOf(r.curl), rpm: r.rpm }, P);
    if (plan.invalid) { invalid++; continue; }
    d.push(Math.hypot(plan.target.x - r.rest.x, plan.target.y - r.rest.y));
  }
  return { d, noHog, unreplayable, invalid };
}

// {median_m, p90_m, n}: the median and 90th percentile of drawDistances; n is the rows scored.
export function drawCheck(iceRows, P) {
  const { d } = drawDistances(iceRows, P);
  return { median_m: quantile(d, 0.5), p90_m: quantile(d, 0.9), n: d.length };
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

// Replay `row` under P, also returning the cut at the shooter's first contact and where the
// shooter's centre was then ({x, y}; both null if it has none). The path to that contact does
// not depend on the contact values, so both are the same whichever P.contact is used; they are
// read from the fitted run.
export function replayWithCut(row, P) {
  let cut = null, at = null;
  const onContact = ({ a, b }) => {
    if (cut !== null) return;
    const [s, o] = a.id === SHOOTER_ID ? [a, b] : b.id === SHOOTER_ID ? [b, a] : [null, null];
    if (!s) return;
    const nx = o.x - s.x, ny = o.y - s.y, n = Math.hypot(nx, ny);
    cut = Math.atan2(Math.abs(s.vx * ny - s.vy * nx) / n, (s.vx * nx + s.vy * ny) / n);
    at = { x: s.x, y: s.y };
  };
  const res = replayHit(row, P, { onContact });
  return { res, cut, at };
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

// "y min ..., p10 ..., median ..., p90 ..., max ... m; above 1 m: k" for a list of y values.
function yRange(ys) {
  const q = p => fmt(quantile(ys, p));
  return `y min ${fmt(Math.min(...ys))}, p10 ${q(0.1)}, median ${q(0.5)}, p90 ${q(0.9)}, max ${fmt(Math.max(...ys))} m; above ${SPEED_Y} m: ${ys.filter(y => y > SPEED_Y).length}`;
}

function report(c) {
  const { from, counts, rows, runs, buckets, pooled, window: w } = c;
  const L = ["# Check on unseen hits", ""];
  const fitted = runs[0];
  const fp = pooled[fitted.name], hp = pooled["Hit Lab"], pp = pooled["perfect collision"];
  const ip = c.inPlay, lp = c.leftPlay;
  const fits = w ? `the ice and contact fits used ${w.from} .. ${w.to}` : "no fit window is recorded in hitsim-params.mjs";
  L.push(`Run ${c.date} by scripts/hitsim/check.mjs on the hits dated ${from} or later: games the fits never used (${fits}).`,
    "", "## Headline", "",
    `- **${rows.length} hit rows replayed**, ${fp.length} stones pooled (${rows.length} shooters plus ${fp.length - rows.length} struck stones).`,
    `- Pooled finish distance, median / p90: **fitted ${cm(quantile(fp, 0.5))} / ${cm(quantile(fp, 0.9))}**, Hit Lab ${cm(quantile(hp, 0.5))} / ${cm(quantile(hp, 0.9))}, perfect collision ${cm(quantile(pp, 0.5))} / ${cm(quantile(pp, 0.9))}.`,
    `- The fit beats a baseline when its pooled median and its pooled p90 are both lower. **Beats both: ${c.beatsBaselines ? "yes" : "no"}.**`,
    beatLine("Hit Lab", c.vsHitLab), beatLine("Perfect collision", c.vsPerfect),
    `- **What the page quotes (R23): stones that really stayed in play**, ${ip.fitted.n} of the ${fp.length} (the rest really left play, and score 0 in the pooled figure when the simulation took them out too). Finish distance, median / p90: **fitted ${cm(ip.fitted.median_m)} / ${cm(ip.fitted.p90_m)}**, Hit Lab ${cm(ip["Hit Lab"].median_m)} / ${cm(ip["Hit Lab"].p90_m)}, perfect collision ${cm(ip["perfect collision"].median_m)} / ${cm(ip["perfect collision"].p90_m)}.`,
    `- Struck stones that left play (fitted): really ${lp.really}, in the simulation ${lp.sim}, both ${lp.agree}.`,
    "");

  L.push("## Where the check reaches (R22)", "",
    `Every replayed row starts in the speed zone (start.y <= ${SPEED_Y} m), so the hits it checks make contact near the tee. The page's "not yet checked" note shows when a throw's target, its contact, or a stone it moved is above ${SPEED_Y} m.`, "",
    `- The shooter's centre at its first contact in the fitted replay, ${c.contactYs.length} rows${counts.noContact ? ` (${counts.noContact} have no shooter contact)` : ""}: ${yRange(c.contactYs)}.`,
    `- The first-struck stone before the throw (the struck stone nearest the shooter's start), ${c.firstYs.length} rows: ${yRange(c.firstYs)}.`, "");

  const pm = c.planner;
  L.push("## The page's maps (R24)", "",
    `- Replayed from the same start position with the speed and heading the page's maps give (speedAt, headingAt) instead of the measured ones, ${pm.n} rows with a split${pm.stopped ? ` (${pm.stopped} of them the maps call too light, and the shooter stays put)` : ""}: pooled ${cm(pm.maps.median_m)} / ${cm(pm.maps.p90_m)} against ${cm(pm.measured.median_m)} / ${cm(pm.measured.p90_m)} from the measured start; in play ${cm(pm.mapsIn.median_m)} / ${cm(pm.mapsIn.p90_m)} against ${cm(pm.measuredIn.median_m)} / ${cm(pm.measuredIn.p90_m)}. speedAt over the measured start speed: median ${fmt(pm.speed.median * 100)}%, median absolute ${fmt(pm.speed.abs50 * 100)}%, p90 absolute ${fmt(pm.speed.abs90 * 100)}%; headingAt minus the measured heading: median absolute ${fmt(pm.heading.abs50)} deg, p90 absolute ${fmt(pm.heading.abs90)} deg.`, "");

  const dr = c.draws;
  L.push("## Draws", "",
    `- Held-out ice rows (untouched draws that stopped in play, dated ${from} or later): ${dr.rows}. Each is thrown as the page's draw plan (planDraw) from its measured line at the far hog line (the long camera's x there), its split, turn and rpm, on the fitted ice and maps with spinFactor 1; the distance is from the plan's target to where the real stone stopped.`,
    `- Scored: ${dr.n}. Left out: ${dr.noHog} with no hog crossing, ${dr.unreplayable} with no split, curl or rpm, ${dr.invalid} the weight map calls too light.`,
    `- Distance from the real rest, **median ${cm(dr.median_m)}, p90 ${cm(dr.p90_m)}** (the page quotes both).`, "");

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
  holdoutFrom(from, PARAMS.data);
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
  const inPlay = Object.fromEntries(runs.map(r => [r.name, inPlaySummary(rows, r.results)]));
  const leftPlay = leftPlayCounts(rows, runs[0].results);
  log(`fitted: median ${cm(head.median_m)}, p90 ${cm(head.p90_m)} over ${head.n} rows; beats both baselines: ${beatsBaselines}; in play ${cm(inPlay.fitted.median_m)} / ${cm(inPlay.fitted.p90_m)} over ${inPlay.fitted.n} stones`);

  // R22: where the checked hits sit.
  const contactYs = fittedRuns.filter(r => r.at).map(r => r.at.y);
  counts.noContact = rows.length - contactYs.length;
  const firstYs = rows.map(firstStruck).filter(Boolean).map(b => b.y);
  // R24: the same rows thrown with the page's maps from the same start.
  const planned = rows.map(r => ({ row: r, start: plannerStart(r, fittedP) })).filter(p => p.start);
  const pRows = planned.map(p => p.row);
  const pRes = planned.map(p => replayHit({ ...p.row, start: p.start }, fittedP));
  const mRes = pRows.map(r => fittedRuns[rows.indexOf(r)].res);
  const speedRel = planned.map(p => Math.hypot(p.start.vx, p.start.vy) / Math.hypot(p.row.start.vx, p.row.start.vy) - 1);
  const headDiff = planned.map(p => (Math.atan2(p.start.vx, -p.start.vy) - Math.atan2(p.row.start.vx, -p.row.start.vy)) * 180 / Math.PI);
  const abs = a => a.map(Math.abs);
  const planner = {
    n: planned.length, stopped: planned.filter(p => p.start.vx === 0 && p.start.vy === 0).length,
    maps: summarise(pRows, pRes), measured: summarise(pRows, mRes),
    mapsIn: inPlaySummary(pRows, pRes), measuredIn: inPlaySummary(pRows, mRes),
    speed: { median: quantile(speedRel, 0.5), abs50: quantile(abs(speedRel), 0.5), abs90: quantile(abs(speedRel), 0.9) },
    heading: { abs50: quantile(abs(headDiff), 0.5), abs90: quantile(abs(headDiff), 0.9) },
  };
  log(`the page's maps from the same start: pooled ${cm(planner.maps.median_m)} / ${cm(planner.maps.p90_m)} against ${cm(planner.measured.median_m)} / ${cm(planner.measured.p90_m)} over ${planner.n} rows`);

  // The draws: held-out ice rows, thrown as the page's draw plan.
  const iceRows = readJsonl(path.join(dir, "ice.jsonl")).filter(r => inWindow(r, from, OPEN_END));
  const dd = drawDistances(iceRows, fittedP);
  const draws = { median_m: quantile(dd.d, 0.5), p90_m: quantile(dd.d, 0.9), n: dd.d.length };
  const drawsReport = { ...draws, rows: iceRows.length, noHog: dd.noHog, unreplayable: dd.unreplayable, invalid: dd.invalid };
  log(`draws: median ${cm(draws.median_m)}, p90 ${cm(draws.p90_m)} over ${draws.n} of ${iceRows.length} ice rows (left out: ${dd.noHog} no hog crossing, ${dd.unreplayable} no split/curl/rpm, ${dd.invalid} too light)`);

  const date = seattleToday();
  if (write) {
    const ipf = inPlay.fitted;
    await writeParams({ check: { median_m: sig6(head.median_m), p90_m: sig6(head.p90_m), n: head.n, date, beatsBaselines,
      inPlay: { median_m: sig6(ipf.median_m), p90_m: sig6(ipf.p90_m), n: ipf.n }, leftPlay,
      draws: { median_m: sig6(draws.median_m), p90_m: sig6(draws.p90_m), n: draws.n } } });
  }
  const out = path.join(dir, "check.md");
  fs.writeFileSync(out, report({ from, date, counts, rows, runs, buckets, pooled, vsHitLab, vsPerfect, beatsBaselines,
    inPlay, leftPlay, contactYs, firstYs, planner, draws: drawsReport, window: PARAMS.data }));
  log(`wrote ${out}`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(e => { console.error(e); process.exit(1); });
}
