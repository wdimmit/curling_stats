// Fit the hit simulator's contact and its struck stones' ice on direct measurements: the stones'
// velocities just after contact read from cached overhead detections (direct_track.py rows), and
// where the struck stones came to rest (hits.jsonl). Writes them into frontend/core/hitsim-params.mjs
// (through writeParams) and a report beside the data.
//
//   node scripts/hitsim/fit_direct.mjs <dir> --direct FILE [FILE ...] [--to 2026-11-20] [--reps 50]
//        [--seed 1] [--fade] [--report PATH] [--no-write]
//
// <dir> holds hits.jsonl; the report goes to <dir>/direct-fit.md. Rows dated after --to are left
// out, so check.mjs's hold-out stays unseen. A hit in several --direct files counts once (the
// first file's row).
//
// 1. The struck factor (ice.struck): each first-struck stone, from its measured state just after
//    the touch (its place at the touch carried along its measured velocity to the window's mean
//    time), is run alone on the fitted ice with along-path deceleration times the factor, and
//    scored against where it really finished (Huber, delta 0.15 m; a stone the run or the game
//    took out of play is scored by its distance from leaving, as replay.mjs scores finishes).
//    Rows: the struck stone moving at STRUCK_MIN_V or more, and no other stone of the set-up within
//    CLEAR_M of its straight line to its real finish or to where the unscaled ice leaves it.
//    With --fade the factor fades instead (ice.struck at the hit, to 1 over ice.struckTau seconds;
//    each row starts at the age it has slid since the hit); without, ice.struckTau is written 0.
// 2. The contact (eFull, eThin, kappa, mu): collide on each row's measured state at the touch (as
//    direct_compare.compareRow sets it up), then the shooter on the fitted ice and the struck stone
//    on the struck ice for their windows' mean times; scored by the two velocity differences over
//    the incoming speed (Huber, delta CONTACT_DELTA), within fit_contact.mjs's BOUNDS.
// Ranges: game bootstrap, each rep refitted from the full fit.
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { collide, iceStep, outOfPlay, distToOut } from "../../frontend/core/hitsim.mjs";
import { spinAt } from "../../frontend/core/hitsim-throw.mjs";
import { PARAMS } from "../../frontend/core/hitsim-params.mjs";
import { readJsonl, nelderMead, huber, bootstrapGames, quantile, median } from "./lib.mjs";
import { writeParams } from "./write_params.mjs";
import { replayable, turnOf, DELTA } from "./replay.mjs";
import { BOUNDS, KEYS } from "./fit_contact.mjs";

export const STRUCK_MIN_V = 0.3;     // m/s: slower windows are mostly the last few cm of the slide
export const CLEAR_M = 0.35;         // m: another stone this near the path could be hit on the way
export const STRUCK_BOUNDS = [0.5, 4];
export const CONTACT_DELTA = 0.05;   // of the incoming speed
const DT = 0.002;

const key = r => `${r.sid}|${r.end}|${r.rock}`;
const clamp = (v, [lo, hi]) => Math.max(lo, Math.min(hi, v));

// A stone {x, y, vx, vy, w, struck} carried alone on `ice` for t seconds, or to rest (t Infinity).
export function carry(s, t, ice) {
  const q = { ...s };
  for (let left = t; left > 1e-9 && (q.vx || q.vy) && !outOfPlay(q); left -= DT) iceStep(q, Math.min(DT, left), ice);
  return q;
}

// The measured state at the touch: the shooter's incoming velocity carried to the touch on the
// fitted ice with the hit's spin, placed touching the first-struck stone along the measured line
// of centres; the struck stone at rest where it was at the touch.
export function touchState(d, hit, P) {
  const first = d.struck.find(s => s.id === d.touch.id);
  const nx = first.at.x - d.touch.x, ny = first.at.y - d.touch.y, len = Math.hypot(nx, ny);
  const n = { x: nx / len, y: ny / len }, R = P.stone.R, vb = d.shooter_v_before;
  const a = carry({ x: 0, y: 0, vx: vb.vx, vy: vb.vy, w: spinAt(turnOf(hit.curl), hit.rpm, P) }, d.touch.dt - vb.t, P.ice);
  return {
    a: { ...a, x: first.at.x - 2 * R * n.x, y: first.at.y - 2 * R * n.y },
    b: { x: first.at.x, y: first.at.y, vx: 0, vy: 0, w: 0 },
    first, vIn: Math.hypot(a.vx, a.vy),
  };
}

// The rows each part can use, from the measured direct rows and their hit rows.
export function struckRows(direct, hits, P) {
  const out = [];
  for (const d of direct) {
    const hit = hits.get(key(d));
    const first = d.struck.find(s => s.id === d.touch.id);
    if (!first?.at || !first.v_after) continue;
    const v = first.v_after, speed = Math.hypot(v.vx, v.vy);
    if (speed < STRUCK_MIN_V) continue;
    const fin = hit.finish.struck.find(s => s.id === d.touch.id);
    if (!fin) continue;
    // its spin: what collide gives it on the measured state (only its sign and whether it is over
    // wSat move the curl)
    const st = touchState(d, hit, P);
    const b = { ...st.b };
    collide({ ...st.a }, b, P);
    // it has slid the window's mean time since the hit: its age, for a fading factor
    const start = { x: first.at.x + v.vx * v.t, y: first.at.y + v.vy * v.t, vx: v.vx, vy: v.vy, w: b.w,
                    struck: true, struckAge: v.t };
    const loose = carry(start, Infinity, { ...P.ice, struck: 1, struckTau: 0 });
    const others = hit.before.filter(s => s.id !== d.touch.id);
    const near = (p, q) => others.some(o => segDist(o, p, q) < CLEAR_M);
    if ((fin.to && near(start, fin.to)) || near(start, loose)) continue;
    out.push({ sid: d.sid, start, real: fin.to });
  }
  return out;
}

function segDist(p, a, b) {
  const dx = b.x - a.x, dy = b.y - a.y, L2 = dx * dx + dy * dy;
  const u = L2 ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / L2)) : 0;
  return Math.hypot(p.x - a.x - u * dx, p.y - a.y - u * dy);
}

// How far the run left a stone from its real finish (`real` null: it really left play).
export function restErr(real, sim) {
  const out = outOfPlay(sim);
  if (!real) return out ? 0 : distToOut(sim);
  if (out) return distToOut(real);
  return Math.hypot(sim.x - real.x, sim.y - real.y);
}

// The struck rows' loss on `ice` (its struck and struckTau as they are).
export function struckLossIce(rows, ice) {
  let s = 0;
  for (const r of rows) s += huber(restErr(r.real, carry(r.start, Infinity, ice)), DELTA);
  return s;
}

// ... with one constant factor k.
export function struckLoss(rows, k, ice) {
  return struckLossIce(rows, { ...ice, struck: k, struckTau: 0 });
}

// The fading factor (--fade): {struck: the factor at the hit, struckTau: the seconds it fades
// over}, by Nelder-Mead from x0, each held inside FADE_BOUNDS.
export const FADE_BOUNDS = { struck: [1, 6], struckTau: [0.1, 10] };
const fadeOf = x => ({ struck: clamp(x[0], FADE_BOUNDS.struck), struckTau: clamp(x[1], FADE_BOUNDS.struckTau) });
export function fitStruckFade(rows, ice, x0 = [2.3, 1.5]) {
  const best = nelderMead(x => struckLossIce(rows, { ...ice, ...fadeOf(x) }), x0, [0.3, 0.5], { maxIter: 200, tol: 1e-6 });
  return fadeOf(best.x);
}

// Golden-section search for the factor on [lo, hi].
export function fitStruck(rows, ice, [lo, hi] = STRUCK_BOUNDS, tol = 1e-4) {
  const g = (Math.sqrt(5) - 1) / 2;
  let a = lo, b = hi, c = b - g * (b - a), d = a + g * (b - a);
  let fc = struckLoss(rows, c, ice), fd = struckLoss(rows, d, ice);
  while (b - a > tol) {
    if (fc < fd) { b = d; d = c; fd = fc; c = b - g * (b - a); fc = struckLoss(rows, c, ice); }
    else { a = c; c = d; fc = fd; d = a + g * (b - a); fd = struckLoss(rows, d, ice); }
  }
  return (a + b) / 2;
}

export function contactRows(direct, hits) {
  return direct.filter(d => {
    const first = d.struck.find(s => s.id === d.touch.id);
    return first?.at && first.v_after && d.shooter_v_after;
  }).map(d => ({ sid: d.sid, d, hit: hits.get(key(d)) }));
}

// The predicted velocities at each window's mean time under P: {shooter, struck, vIn}, or null when
// collide finds the stones not approaching.
export function predict(row, P) {
  const st = touchState(row.d, row.hit, P);
  const a = { ...st.a }, b = { ...st.b, struck: true };
  if (!collide(a, b, P)) return null;
  return { shooter: carry(a, row.d.shooter_v_after.t, P.ice), struck: carry(b, st.first.v_after.t, P.ice), vIn: st.vIn };
}

export function contactLoss(rows, P) {
  let s = 0;
  for (const r of rows) {
    const p = predict(r, P);
    if (!p) continue;
    const m = r.d.shooter_v_after, f = r.d.struck.find(q => q.id === r.d.touch.id).v_after;
    for (const [q, v] of [[p.shooter, m], [p.struck, f]]) {
      s += huber((q.vx - v.vx) / p.vIn, CONTACT_DELTA) + huber((q.vy - v.vy) / p.vIn, CONTACT_DELTA);
    }
  }
  return s;
}

const withContact = (P, x) => ({ ...P, contact: { ...P.contact, ...Object.fromEntries(KEYS.map((k, i) => [k, clamp(x[i], BOUNDS[k])])) } });

export function fitContact(rows, P, x0 = KEYS.map(k => P.contact[k])) {
  const f = x => contactLoss(rows, withContact(P, x));
  const best = nelderMead(f, x0, [0.05, 0.05, 0.05, 0.1], { maxIter: 300, tol: 1e-7 });
  return withContact(P, best.x).contact;
}

// ---- the report -------------------------------------------------------------------------------

const BANDS = [[0, 5], [5, 15], [15, 30], [30, 50], [50, 90]];
const fmt = (v, d = 3) => (Number.isFinite(v) ? Number(v.toPrecision(d)).toString() : "n/a");
const pct = v => `${fmt(v * 100)}%`;

// Per cut band, median measured and predicted struck fraction and shooter leftover.
function bandTable(rows, Ps) {
  const lines = ["| cut | n | struck measured | " + Ps.map(([n]) => `struck ${n}`).join(" | ") + " | leftover measured | " + Ps.map(([n]) => `leftover ${n}`).join(" | ") + " |",
                 "|" + "---|".repeat(4 + 2 * Ps.length)];
  for (const [lo, hi] of BANDS) {
    const got = [];
    for (const r of rows) {
      const ps = Ps.map(([, P]) => predict(r, P));
      if (ps.some(p => !p)) continue;
      const st = touchState(r.d, r.hit, Ps[0][1]);
      const n = { x: st.b.x - st.a.x, y: st.b.y - st.a.y }, nl = Math.hypot(n.x, n.y);
      const cut = Math.acos(Math.min(1, Math.abs(st.a.vx * n.x + st.a.vy * n.y) / (st.vIn * nl))) * 180 / Math.PI;
      if (cut < lo || cut >= hi) continue;
      const f = r.d.struck.find(q => q.id === r.d.touch.id).v_after, m = r.d.shooter_v_after;
      got.push({ sm: Math.hypot(f.vx, f.vy) / st.vIn, lm: Math.hypot(m.vx, m.vy) / st.vIn,
                 sp: ps.map(p => Math.hypot(p.struck.vx, p.struck.vy) / p.vIn), lp: ps.map(p => Math.hypot(p.shooter.vx, p.shooter.vy) / p.vIn) });
    }
    if (!got.length) continue;
    lines.push(`| ${lo}–${hi}° | ${got.length} | ${pct(median(got.map(g => g.sm)))} | ` +
      Ps.map((_, i) => pct(median(got.map(g => g.sp[i])))).join(" | ") + ` | ${pct(median(got.map(g => g.lm)))} | ` +
      Ps.map((_, i) => pct(median(got.map(g => g.lp[i])))).join(" | ") + " |");
  }
  return lines.join("\n");
}

function struckSummary(rows, iceK) {
  const runs = rows.map(r => ({ r, sim: carry(r.start, Infinity, iceK) }));
  const errs = runs.map(({ r, sim }) => restErr(r.real, sim));
  const fakeOut = runs.filter(({ r, sim }) => r.real && outOfPlay(sim)).length;
  const missedOut = runs.filter(({ r, sim }) => !r.real && !outOfPlay(sim)).length;
  const ratio = runs.filter(({ r, sim }) => r.real && !outOfPlay(sim)).map(({ r, sim }) =>
    Math.hypot(r.real.x - r.start.x, r.real.y - r.start.y) / Math.max(1e-6, Math.hypot(sim.x - r.start.x, sim.y - r.start.y)));
  const what = iceK.struckTau ? `factor ${fmt(iceK.struck)} fading over ${fmt(iceK.struckTau)} s` : `factor ${fmt(iceK.struck)}`;
  return `${what}: median miss ${fmt(median(errs))} m (90% ${fmt(quantile(errs, 0.9))} m); real/simulated distance median ${fmt(median(ratio))}; ` +
    `run out of play but really stayed: ${fakeOut}; really left play but the run keeps it: ${missedOut}`;
}

function report(c) {
  const r = (b, k) => `${fmt(b[k][0])} .. ${fmt(b[k][1])}`;
  return [
    "# The direct fit: contact and struck stones from measured hits", "",
    `Run ${c.date} by scripts/hitsim/fit_direct.mjs on ${c.files.join(", ")}; rows dated to ${c.to}.`, "",
    "## Rows",
    `- Direct rows read: ${c.read}; measured: ${c.measured}; in hits.jsonl and replayable, dated to ${c.to}: ${c.usable} hits in ${c.games} games (${c.dupes} duplicates dropped).`,
    `- Struck-stone rows (moving at ${STRUCK_MIN_V} m/s or more, nothing within ${CLEAR_M} m of the way): ${c.sRows.length}.`,
    `- Contact rows (both stones followed after the touch): ${c.cRows.length}.`, "",
    "## The struck stones' ice",
    c.sIce.struckTau
      ? `- **ice.struck ${fmt(c.sIce.struck)}, ice.struckTau ${fmt(c.sIce.struckTau)} s** (game bootstrap ${c.reps} reps: ${r(c.sRange, "struck")}; ${r(c.sRange, "struckTau")} s): a stone a hit sets moving from rest slows along its path by 1 + (struck - 1) exp(-age / struckTau) times the fitted law, age the seconds since the hit.`
      : `- **ice.struck ${fmt(c.sIce.struck)}** (game bootstrap ${c.reps} reps: ${r(c.sRange, "struck")}): a stone a hit sets moving from rest slows along its path by this times the fitted law.`,
    `- At 1: ${struckSummary(c.sRows, { ...c.P0.ice, struck: 1, struckTau: 0 })}.`,
    `- Fitted: ${struckSummary(c.sRows, { ...c.P0.ice, ...c.sIce })}.`, "",
    "## The contact",
    `| | eFull | eThin | kappa | mu |`, `|---|---|---|---|---|`,
    `| before | ${KEYS.map(k => fmt(c.P0.contact[k])).join(" | ")} |`,
    `| fitted | ${KEYS.map(k => fmt(c.contact[k])).join(" | ")} |`,
    `| range | ${KEYS.map(k => r(c.cRange, k)).join(" | ")} |`, "",
    `Bounds as fit_contact.mjs: ${KEYS.map(k => `${k} ${BOUNDS[k][0]}..${BOUNDS[k][1]}`).join(", ")}. Loss: Huber (delta ${CONTACT_DELTA} of the incoming speed) on both stones' velocity differences at their windows' mean times; ${fmt(c.loss0)} before, ${fmt(c.loss1)} fitted.`, "",
    "Speed fractions just after contact (of the incoming speed at the touch), medians by cut, measured against the parameters before this fit and fitted (struck factor in both):", "",
    bandTable(c.cRows, [["before", { ...c.P0, ice: { ...c.P0.ice, ...c.sIce } }], ["fitted", c.P1]]), "",
  ].join("\n");
}

// ---- main -------------------------------------------------------------------------------------

function seattleToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles" }).format(new Date());
}
const sig6 = v => Number(v.toPrecision(6));

async function main(argv) {
  const dir = argv[0];
  const opt = (name, dflt) => { const i = argv.indexOf(name); return i < 0 ? dflt : argv[i + 1]; };
  const files = [];
  const di = argv.indexOf("--direct");
  for (let i = di + 1; di >= 0 && i < argv.length && !argv[i].startsWith("--"); i++) files.push(argv[i]);
  if (!dir || !files.length) throw new Error("usage: fit_direct.mjs <dir> --direct FILE [FILE ...] [--to DATE] [--reps N] [--seed S] [--report PATH] [--no-write]");
  const to = opt("--to", "2026-11-20"), reps = Number(opt("--reps", 50)), seed = Number(opt("--seed", 1));
  const write = !argv.includes("--no-write"), fade = argv.includes("--fade");
  const log = m => console.error(`[${new Date().toISOString().slice(11, 19)}] ${m}`);

  const hits = new Map(readJsonl(path.join(dir, "hits.jsonl")).filter(r => replayable(r) && r.contact_t != null).map(r => [key(r), r]));
  const seen = new Set();
  let read = 0, measured = 0, dupes = 0;
  const direct = [];
  for (const f of files) {
    for (const d of readJsonl(f)) {
      read++;
      if (d.skip) continue;
      measured++;
      const hit = hits.get(key(d));
      if (!hit || hit.date > to) continue;
      if (seen.has(key(d))) { dupes++; continue; }
      seen.add(key(d));
      direct.push(d);
    }
  }
  // spinFactor held at 1 (R15), as the direct check
  const P0 = { ...PARAMS, throw: { ...PARAMS.throw, spinFactor: 1 } };
  const sRows = struckRows(direct, hits, P0);
  log(`${direct.length} hits; ${sRows.length} struck rows`);
  const fitS = fade ? (rs, x0) => fitStruckFade(rs, P0.ice, x0) : rs => ({ struck: fitStruck(rs, P0.ice), struckTau: 0 });
  const sIce = fitS(sRows);
  const sBoot = bootstrapGames(sRows, rs => fitS(rs, [sIce.struck, sIce.struckTau]), reps, seed);
  log(`struck ice ${JSON.stringify(sIce)}`);
  const Pk = { ...P0, ice: { ...P0.ice, ...sIce } };
  const cRows = contactRows(direct, hits);
  const contact = fitContact(cRows, Pk);
  log(`contact ${JSON.stringify(contact)}`);
  const cBoot = bootstrapGames(cRows, rs => fitContact(rs, Pk, KEYS.map(q => contact[q])), reps, seed);
  const P1 = { ...Pk, contact };
  const c = {
    date: seattleToday(), files, to, read, measured, usable: direct.length, dupes,
    games: new Set(direct.map(d => d.sid)).size, sRows, cRows, reps, P0, sIce,
    sRange: Object.fromEntries(["struck", "struckTau"].map(q => [q, [quantile(sBoot.map(b => b[q]), 0.025), quantile(sBoot.map(b => b[q]), 0.975)]])),
    contact, cRange: Object.fromEntries(KEYS.map(q => [q, [quantile(cBoot.map(b => b[q]), 0.025), quantile(cBoot.map(b => b[q]), 0.975)]])),
    loss0: contactLoss(cRows, { ...P0, ice: Pk.ice }), loss1: contactLoss(cRows, P1), P1,
  };
  const out = opt("--report", path.join(dir, "direct-fit.md"));
  fs.writeFileSync(out, report(c));
  log(`wrote ${out}`);
  if (write) {
    await writeParams({ version: c.date, fitted: true, ice: { struck: sig6(sIce.struck), struckTau: sig6(sIce.struckTau) },
                        contact: Object.fromEntries(KEYS.map(q => [q, sig6(contact[q])])),
                        throw: { spinFactor: 1 }, data: { games: c.games, hits: cRows.length }, check: null });
    log("wrote the parameters");
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(e => { console.error(e); process.exit(1); });
}
