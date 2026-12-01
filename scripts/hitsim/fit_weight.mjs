// Fit the hit simulator's weight map -- where an untouched stone thrown at a hog-to-hog split
// comes to rest (hitsim-throw.mjs restY) -- on every delivery with a split, whatever it did, and
// write it into frontend/core/hitsim-params.mjs (through writeParams) with a report beside the data.
//
//   node scripts/hitsim/fit_weight.mjs <dir> --from 2026-10-24 --to 2026-11-20 [--reps 100] [--seed 1]
//        [--report PATH] [--no-write]
//
// <dir> holds throws.jsonl (scripts/hitsim/reduce.mjs's throwRow); the report goes to
// <dir>/weight-fit.md. Each row's rest: a stone that stopped untouched, where it stopped; any other
// (a hit, a stone through the house), its measured speed where it came into the speed zone run on
// to rest on the fitted ice (stopDistance), as if nothing were in the way. The map
// restY = A - B (D/T - C T)^2 is fitted by least absolute deviations -- a median: at one split the
// deliveries are a mixture of outcomes, and a fit on one kind of outcome is biased by the selection
// (a hit at a light split is one that got there, a draw at a heavy split one that stopped).
// Rows: splits SPLITS[0]..SPLITS[1] s in the window. Ranges: game bootstrap, each rep refitted from
// the full fit. Writes throw.weight {A, B, C} and data.weightRows, and check: null (R25).
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { PARAMS } from "../../frontend/core/hitsim-params.mjs";
import { restY, stopDistance, SPEED_Y } from "../../frontend/core/hitsim-throw.mjs";
import { WEIGHT_MARKS } from "../../frontend/core/hitsim-ui.mjs";
import { R } from "../../frontend/core/constants.mjs";
import { readJsonl, inWindow, nelderMead, bootstrapGames, quantile, median } from "./lib.mjs";
import { writeParams, REPLACE } from "./write_params.mjs";

export const SPLITS = [6, 17];
export const KEYS = ["A", "B", "C"];
const X0 = [6, 1.5, 0.05], STEPS = [1, 0.3, 0.02];

// A row's rest y on `ice`.
export function restOfRow(r, ice) {
  return r.rest ? r.rest.y : r.at.y - stopDistance(r.at.v, ice);
}

export function rowsFor(throws, ice) {
  return throws.filter(r => r.split >= SPLITS[0] && r.split <= SPLITS[1] && (r.rest || r.at))
    .map(r => ({ sid: r.sid, date: r.date, split: r.split, kind: r.rest ? "stopped" : "measured", rest: restOfRow(r, ice) }));
}

const mapOf = x => ({ throw: { weight: { A: x[0], B: x[1], C: x[2] } } });
export function lad(rows, x) {
  const P = mapOf(x);
  let s = 0;
  for (const r of rows) s += Math.abs(r.rest - restY(r.split, P));
  return s / rows.length;
}

// Nelder-Mead from x0, then once more from where it ended (a fresh simplex: a sum of absolute
// values has kinks a simplex can stall on).
export function fitWeight(rows, x0 = X0) {
  let best = nelderMead(x => lad(rows, x), x0, STEPS, { maxIter: 2000, tol: 1e-10 });
  best = nelderMead(x => lad(rows, x), best.x, STEPS.map(s => s / 10), { maxIter: 2000, tol: 1e-10 });
  return { A: best.x[0], B: best.x[1], C: best.x[2], loss: best.f, n: rows.length };
}

// ---- the report -------------------------------------------------------------------------------

const fmt = (v, d = 3) => (Number.isFinite(v) ? Number(v.toPrecision(d)).toString() : "n/a");
// A rest y in words: short of the tee, past it in the house, or past the back line (R.back).
const where = y => (y >= 0 ? `${fmt(y, 2)} m short of the tee`
  : y >= R.back ? `${fmt(-y, 2)} m past the tee`
  : `${fmt(-y, 2)} m past the tee (${fmt(R.back - y, 2)} m past the back line)`);

function report(c) {
  const P = mapOf([c.fit.A, c.fit.B, c.fit.C]), Pold = c.old;
  const L = ["# The weight map: where an untouched stone stops", "",
    `Fitted ${c.date} by scripts/hitsim/fit_weight.mjs on the deliveries of ${c.from} .. ${c.to} with a split of ${SPLITS[0]}..${SPLITS[1]} s.`, "",
    "## Rows",
    `- ${c.rows.length} deliveries in ${new Set(c.rows.map(r => r.sid)).size} games: ${c.rows.filter(r => r.kind === "stopped").length} stopped untouched (their rest), ${c.rows.filter(r => r.kind === "measured").length} measured where they came into the speed zone and run on to rest on the fitted ice (hits and stones through the house).`,
    `- Later deliveries (after ${c.to}, not fitted on): ${c.later.length}.`, "",
    "## The map",
    "restY = A - B (21.945/T - C T)^2: the far-hog speed of a stone on a steadily slowing sheet, and the distance it runs on from there as that squared. Fitted by least absolute deviations; ranges from a game bootstrap.", "",
    "| value | fitted | 95% range |", "|---|---|---|",
    ...KEYS.map(k => `| throw.weight.${k} | ${fmt(c.fit[k], 5)} | ${fmt(quantile(c.boot.map(b => b[k]), 0.025), 4)} .. ${fmt(quantile(c.boot.map(b => b[k]), 0.975), 4)} |`), "",
    `Mean absolute distance to the map: ${fmt(c.fit.loss * 100)} cm over the fit's rows.`, "",
    "By split: the deliveries' median rest against the map (y in m, minus is past the tee; the back line is at -1.83).", "",
    `| split | fit rows | median rest | map | later rows | later median |${Pold ? " map before |" : ""}`, `|---|---|---|---|---|---|${Pold ? "---|" : ""}`];
  for (let T = 7.5; T <= 16.01; T += 0.5) {
    const b = c.rows.filter(r => r.split >= T - 0.25 && r.split < T + 0.25), l = c.later.filter(r => r.split >= T - 0.25 && r.split < T + 0.25);
    if (b.length < 10) continue;
    L.push(`| ${T.toFixed(1)} | ${b.length} | ${fmt(median(b.map(r => r.rest)))} | ${fmt(restY(T, P))} | ${l.length} | ${l.length ? fmt(median(l.map(r => r.rest))) : "-"} |${Pold ? ` ${fmt(Pold(T))} |` : ""}`);
  }
  const err = (rs, f) => rs.map(r => Math.abs(r.rest - f(r.split)));
  L.push("", `Later deliveries, |rest - map|: median ${fmt(median(err(c.later, T => restY(T, P))) * 100)} cm, p90 ${fmt(quantile(err(c.later, T => restY(T, P)), 0.9) * 100)} cm` +
    (Pold ? `; the map before: median ${fmt(median(err(c.later, Pold)) * 100)} cm, p90 ${fmt(quantile(err(c.later, Pold), 0.9) * 100)} cm.` : "."), "",
    "## The page's named weights", "", "| weight | split | an untouched stone stops |", "|---|---|---|",
    ...WEIGHT_MARKS.map(m => `| ${m.name} | ${m.split} s | ${where(restY(m.split, P))} |`), "");
  return L.join("\n");
}

// ---- main -------------------------------------------------------------------------------------

function seattleToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles" }).format(new Date());
}
const sig6 = v => Number(v.toPrecision(6));

async function main(argv) {
  const opt = (name, dflt) => { const i = argv.indexOf(name); return i < 0 ? dflt : argv[i + 1]; };
  const dir = argv[0]?.replace(/^~(?=\/)/, process.env.HOME);
  const from = opt("--from"), to = opt("--to");
  if (!dir || !from || !to) throw new Error("usage: fit_weight.mjs <dir> --from YYYY-MM-DD --to YYYY-MM-DD [--reps N] [--seed S] [--report PATH] [--no-write]");
  const reps = Number(opt("--reps", 100)), seed = Number(opt("--seed", 1)), write = !argv.includes("--no-write");
  const log = m => console.error(`[${new Date().toISOString().slice(11, 19)}] ${m}`);
  const all = readJsonl(path.join(dir, "throws.jsonl"));
  const rows = rowsFor(all.filter(r => inWindow(r, from, to)), PARAMS.ice);
  const later = rowsFor(all.filter(r => r.date > to), PARAMS.ice);
  log(`${rows.length} deliveries in the window, ${later.length} after it`);
  const fit = fitWeight(rows);
  log(`weight ${JSON.stringify(fit)}`);
  const boot = bootstrapGames(rows, rs => fitWeight(rs, [fit.A, fit.B, fit.C]), reps, seed);
  // The map before, for the report: this form, or the speed-at-SPEED_Y line it replaced (12-01).
  const w = PARAMS.throw.weight;
  const old = w && "A" in w ? T => restY(T, PARAMS)
    : w && "c0" in w ? T => SPEED_Y - stopDistance(Math.max(0, w.c0 + w.c1 * 21.945 / T + (w.c2 ?? 0) * SPEED_Y), PARAMS.ice)
    : null;
  const out = opt("--report", path.join(dir, "weight-fit.md"));
  fs.writeFileSync(out, report({ date: seattleToday(), from, to, rows, later, fit, boot, old }));
  log(`wrote ${out}`);
  if (write) {
    await writeParams({ version: seattleToday(), fitted: true,
                        throw: { weight: { [REPLACE]: true, A: sig6(fit.A), B: sig6(fit.B), C: sig6(fit.C) } },
                        data: { weightRows: rows.length }, check: null });
    log("wrote the parameters");
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(e => { console.error(e); process.exit(1); });
}
