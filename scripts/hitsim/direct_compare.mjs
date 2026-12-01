// The direct check: stone velocities measured just after contact on cached overhead detections
// (scripts/hitsim/direct_track.py) against collide run on the same incoming state.
//
//   node scripts/hitsim/direct_compare.mjs <dir>
//
// <dir> holds hits.jsonl (reduce.mjs) and direct.jsonl (direct_track.py); the report goes to
// <dir>/direct.md.
//
// For each measured row the shooter is placed touching the first-struck stone along the measured
// line of centres (where its measured incoming line reaches the stone, direct_track's `touch`), at
// its measured incoming velocity, with spin from the row's curl and rpm (spinAt, spinFactor 1);
// the struck stone at rest. collide gives both stones' velocities, and each is carried alone on the
// fitted ice for its measured window's mean time after the touch, so the prediction describes the
// moment the measurement does (a stone left with 0.15 m/s loses about a third of it in 0.35 s).
// Compared by cut band, measured against predicted with the fitted contact and with the Hit Lab's:
//   leftover  the shooter's |v_after| / |v_before|
//   struck    the struck stone's |v_after| / the shooter's |v_before|: the other half of the
//             restitution, (1 + e) / 2 on a full hit, which a stopped shooter cannot show
//   drag      the struck stone's direction off the line of centres n (degrees), positive toward the
//             side the shooter's spin pushes it: +t for an in-turn (w > 0), -t for an out-turn,
//             t = (-n.y, n.x) as in collide
//   split     the angle between the two stones' directions (degrees)
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { collide } from "../../frontend/core/hitsim-contact.mjs";
import { iceStep } from "../../frontend/core/hitsim-ice.mjs";
import { PARAMS } from "../../frontend/core/hitsim-params.mjs";
import { spinAt, SPEED_Y } from "../../frontend/core/hitsim-throw.mjs";
import { replayable, turnOf } from "./replay.mjs";
import { HIT_LAB } from "./check.mjs";
import { readJsonl, quantile, median, bootstrapGames } from "./lib.mjs";

export const BANDS = [[0, 5], [5, 15], [15, 30], [30, 50], [50, 90]];   // cut, degrees
export const REPS = 200, BOOT_SEED = 20261201;
const DEG = 180 / Math.PI;
const ICE_DT = 0.002;

const angle = (u, v) => Math.acos(Math.max(-1, Math.min(1, (u.vx * v.vx + u.vy * v.vy) / (Math.hypot(u.vx, u.vy) * Math.hypot(v.vx, v.vy)))));

// {leftover, struck, drag, split} of a shooter's incoming and outgoing velocity and the struck
// stone's outgoing one, for the line of centres n and the shooter's turn (spin +1 in, -1 out).
export function metrics(vBefore, shooter, struck, n, spin) {
  const t = { x: -n.y, y: n.x }, vIn = Math.hypot(vBefore.vx, vBefore.vy);
  return {
    leftover: Math.hypot(shooter.vx, shooter.vy) / vIn,
    struck: Math.hypot(struck.vx, struck.vy) / vIn,
    drag: spin * Math.atan2(struck.vx * t.x + struck.vy * t.y, struck.vx * n.x + struck.vy * n.y) * DEG,
    split: angle(shooter, struck) * DEG,
  };
}

// A stone {x, y, vx, vy, w} carried alone on the ice for t seconds (a copy).
function onIce(s, t, ice) {
  const q = { ...s };
  for (let left = Math.max(0, t); left > 1e-9; left -= ICE_DT) iceStep(q, Math.min(ICE_DT, left), ice);
  return q;
}

// One measured row `d` against collide under P: {cut (degrees), measured, predicted}, or null when
// collide finds the stones not approaching (a graze the measured line only just reaches).
export function compareRow(d, hit, P) {
  const first = d.struck.find(s => s.id === d.touch.id);
  const nx = first.at.x - d.touch.x, ny = first.at.y - d.touch.y, len = Math.hypot(nx, ny);
  const n = { x: nx / len, y: ny / len };
  const vb = d.shooter_v_before;
  const turn = turnOf(hit.curl), spin = turn === "in" ? 1 : -1;
  const R = P.stone.R;
  const a = { x: first.at.x - 2 * R * n.x, y: first.at.y - 2 * R * n.y, vx: vb.vx, vy: vb.vy, w: spinAt(turn, hit.rpm, P) };
  const b = { x: first.at.x, y: first.at.y, vx: 0, vy: 0, w: 0 };
  if (!collide(a, b, P)) return null;
  const cut = angle(vb, { vx: n.x, vy: n.y }) * DEG;
  return {
    cut,
    measured: metrics(vb, d.shooter_v_after, first.v_after, n, spin),
    predicted: metrics(vb, onIce(a, d.shooter_v_after.t, P.ice), onIce(b, first.v_after.t, P.ice), n, spin),
  };
}

// ---- the report -----------------------------------------------------------------------------

const fmt = (v, d = 3) => (Number.isFinite(v) ? Number(v.toPrecision(d)).toString() : "n/a");
const pct = v => `${fmt(v * 100)}%`;
const deg = v => `${fmt(v)}°`;
const bandOf = cut => BANDS.findIndex(([lo, hi]) => cut >= lo && (cut < hi || (hi === 90 && cut <= 90)));
const bandName = ([lo, hi]) => `${lo}–${hi}°`;

function seattleToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles" }).format(new Date());
}

// Per band: n, the measured median, the predicted medians (fitted, Hit Lab) and the measured
// median's game-bootstrap 95% range.
function bandStats(rows, key, show) {
  return BANDS.map((band, i) => {
    const inBand = rows.filter(r => r.band === i);
    const med = f => median(inBand.map(f));
    const boot = bootstrapGames(inBand, s => median(s.map(r => r.measured[key])), REPS, BOOT_SEED);
    const lo = quantile(boot, 0.025), hi = quantile(boot, 0.975), fitted = med(r => r.fitted.predicted[key]);
    return { band, n: inBand.length, measured: med(r => r.measured[key]), fitted, hitLab: med(r => r.hitLab.predicted[key]),
      lo, hi, inside: inBand.length ? fitted >= lo && fitted <= hi : null, show };
  });
}

function table(stats) {
  return ["| cut | n | measured median | predicted, fitted | predicted, Hit Lab | measured 95% range (games) | fitted inside |",
    "|---|---|---|---|---|---|---|",
    ...stats.map(s => `| ${bandName(s.band)} | ${s.n} | ${s.show(s.measured)} | ${s.show(s.fitted)} | ${s.show(s.hitLab)} | ${s.n ? `${s.show(s.lo)} .. ${s.show(s.hi)}` : "n/a"} | ${s.inside === null ? "n/a" : s.inside ? "yes" : "**no**"} |`)];
}

const byBand = stats => stats.filter(s => s.n).map(s => `${bandName(s.band)} ${s.show(s.measured)} vs ${s.show(s.fitted)}${s.inside ? "" : " (outside)"}`).join("; ");

function report(c) {
  const { counts, rows, fittedP, hitLabP } = c;
  const L = ["# The direct check on cached detections", ""];
  const lo = c.leftover[0], st = c.struck[0];
  L.push(`Run ${c.date} by scripts/hitsim/direct_track.py (on the laptop's stand-in detection caches) and scripts/hitsim/direct_compare.mjs. Measured velocities just after contact, against \`collide\` run on the same measured incoming state.`,
    "", "## Headline", "",
    `- **${counts.measured} hits measured** in ${counts.gamesMatched} games (of ${counts.considered} hit rows considered in ${counts.games} games); ${rows.length} compared.`,
    `- Shooter's leftover fraction on cuts under 5° (n = ${lo.n}): **measured ${pct(lo.measured)}** (95% range ${pct(lo.lo)} .. ${pct(lo.hi)}), predicted **fitted ${pct(lo.fitted)}**, Hit Lab ${pct(lo.hitLab)}; the fitted prediction is ${lo.inside === null ? "not comparable (no rows)" : lo.inside ? "**inside**" : "**outside**"} the measured range. The Broomstones Hit Lab publishes 4–8% on near-full hits; at the instant of contact (collide alone, no ice) the predicted medians are fitted ${pct(c.atContact.fitted)}, Hit Lab ${pct(c.atContact.hitLab)}.`,
    `- The struck stone's speed fraction on the same hits: measured ${pct(st.measured)} (95% range ${pct(st.lo)} .. ${pct(st.hi)}), predicted fitted ${pct(st.fitted)}, Hit Lab ${pct(st.hitLab)}.`,
    `- Drag (the struck stone's angle off the line of centres, + toward the shooter's spin side), measured vs fitted median: ${byBand(c.drag)}.`,
    `- Split angle, measured vs fitted median: ${byBand(c.split)}.`,
    "");

  L.push("## Rows", "",
    `- Hit rows considered: ${counts.considered} — the hits.jsonl rows that are replayable (R16: a sense of curl and an rpm) with a \`contact_t\` (R9), in ${counts.games} games.`,
    `- Games matched to a cache file: ${counts.gamesMatched} (dated ${c.matchedDates}); unmatched: ${counts.games - counts.gamesMatched} (no hit of theirs matched any file).`,
    `- Hits matched to a file: ${counts.matched}; with no file: ${counts.skips["no-file"] ?? 0}.`,
    `- Hits measured: ${counts.measured}. Dropped after matching:`,
    ...Object.entries(counts.skips).filter(([k]) => k !== "no-file").sort((x, y) => y[1] - x[1]).map(([k, n]) => `  - ${k}: ${n} (${SKIPS[k] ?? k})`),
    `- Compared: ${rows.length}${counts.notApproaching ? ` (${counts.notApproaching} measured rows dropped: collide found the stones not approaching)` : ""}.`,
    `- Contacts above y = ${SPEED_Y} m (the touch, where track speeds start to read low): ${c.above}.`,
    `- Best match fraction of the hits with no file: ${c.noFile}.`,
    "");

  L.push("## Method", "",
    "- **Matching.** A hit's track (taken back to the camera's clock by the document's `clock`, if any) matches the cache file in which at least 80% of its samples have a detection of the shooter's colour within 0.02 m at the nearest frame (within 0.06 s); of several, the best.",
    "- **Following.** Every stone within 1.5 m of the shooter at `contact_t` is followed 0.5 s back and 1.2 s on, linked frame to frame nearest first, each to a detection of its colour within 0.25 m of where its last two links put it.",
    "- **The touch.** `contact_t` is the first track sample within 2R + 0.10 m of a struck stone, so the stones meet up to ~0.2 s later. The shooter's incoming velocity is the least-squares line over 0.5..0.05 s before `contact_t`; carried along it, the shooter is 2R from the first-struck stone (the struck stone nearest it at `contact_t`) at the touch. The line of centres and the cut are taken there; the outgoing velocities are the least-squares lines over 0.1..0.6 s after the touch.",
    "- **Prediction.** `collide` on that state (shooter touching along the line of centres at its measured incoming velocity, spin from the row's curl and rpm with spinFactor 1; struck stone at rest), then each stone alone on the fitted ice for its window's mean time after the touch (median shooter " + `${fmt(c.tAfter.shooter)} s, struck ${fmt(c.tAfter.struck)} s).`,
    `- **Bands** by the cut, the angle between the incoming velocity and the line of centres. Ranges: ${REPS} game-bootstrap resamples of the band's rows (seed ${BOOT_SEED}), 2.5th..97.5th percentile of the measured median. "fitted inside" says whether the fitted prediction's median lies in that range.`,
    "- **Drag** convention: the angle of the struck stone's velocity from the line of centres n toward t = (-n.y, n.x), times +1 for an in-turn (w > 0, clockwise from above) and -1 for an out-turn: positive is the side the shooter's spin pushes the struck stone (for a hit straight down-sheet, an in-turn's +t is +x, the thrower's right).",
    "- **What a full hit can show.** On the fitted ice a stone slows by about 0.2 m/s² near rest, so a shooter left with under ~0.05 m/s (about 4% of a typical 1.3 m/s hit) has stopped before the window's mean time: the measured leftover under 5° sits near that floor, and the prediction carried on the ice meets the same floor. The struck stone's speed fraction carries the rest of the restitution, (1 + e) / 2 on a full hit. Under 5° the split angle is mostly noise: a stopped shooter has no direction.",
    "", "| contact | eFull | eThin | kappa | mu |", "|---|---|---|---|---|",
    ...[["fitted", fittedP.contact], ["Hit Lab", hitLabP.contact]].map(([n, k]) => `| ${n} | ${fmt(k.eFull, 4)} | ${fmt(k.eThin, 4)} | ${fmt(k.kappa, 4)} | ${fmt(k.mu, 4)} |`),
    "");

  L.push("## Shooter's leftover fraction", "", "|v_after| / |v_before| of the shooter. The 0–5° band is the one the Hit Lab's 4–8% describes.", "", ...table(c.leftover), "");
  L.push("## Struck stone's speed fraction", "", "The struck stone's |v_after| / the shooter's |v_before|.", "", ...table(c.struck), "");
  L.push("## Drag", "", "The struck stone's angle off the line of centres, + toward the shooter's spin side.", "", ...table(c.drag), "");
  L.push("## Split angle", "", "The angle between the shooter's and the struck stone's outgoing directions.", "", ...table(c.split), "");
  return L.join("\n");
}

const SKIPS = {
  "shooter-not-seen": "no shooter detection at contact_t",
  "struck-not-seen": "no detection of the first-struck stone at contact_t",
  "ambiguous": "more than one candidate stone for the shooter or the first-struck stone",
  "few-before": "under 3 shooter samples 0.5..0.05 s before contact_t",
  "misses": "the measured incoming line does not reach the first-struck stone",
  "few-after": "under 3 samples of the shooter or the first-struck stone 0.1..0.6 s after the touch",
};

// ---- running --------------------------------------------------------------------------------

function run(dir) {
  const log = m => console.error(`[${new Date().toISOString().slice(11, 19)}] ${m}`);
  const key = r => `${r.sid}|${r.end}|${r.rock}|${r.contact_t}`;
  const hits = new Map(readJsonl(path.join(dir, "hits.jsonl")).filter(r => replayable(r) && r.contact_t != null).map(r => [key(r), r]));
  const direct = readJsonl(path.join(dir, "direct.jsonl"));
  const withContact = contact => ({ ...PARAMS, contact: { ...PARAMS.contact, ...contact }, throw: { ...PARAMS.throw, spinFactor: 1 } });
  const fittedP = withContact(PARAMS.contact), hitLabP = withContact(HIT_LAB);

  const skips = {};
  for (const d of direct) if (d.skip) skips[d.skip] = (skips[d.skip] ?? 0) + 1;
  const measured = direct.filter(d => !d.skip);
  const games = new Set(direct.map(d => d.sid)), gamesMatched = new Set(direct.filter(d => d.skip !== "no-file").map(d => d.sid));
  const rows = [];
  let notApproaching = 0;
  for (const d of measured) {
    const hit = hits.get(key(d));
    if (!hit) throw new Error(`direct row ${key(d)} has no replayable hit row`);
    const fitted = compareRow(d, hit, fittedP), hitLab = compareRow(d, hit, hitLabP);
    if (!fitted || !hitLab) { notApproaching++; continue; }
    // collide's leftover with no time on the ice after it
    const atTouch = { ...d, shooter_v_after: { ...d.shooter_v_after, t: 0 } };
    const first = d.struck.find(s => s.id === d.touch.id);
    rows.push({ sid: d.sid, band: bandOf(fitted.cut), measured: fitted.measured, fitted, hitLab,
      tShooter: d.shooter_v_after.t, tStruck: first.v_after.t,
      atContact: { fitted: compareRow(atTouch, hit, fittedP).predicted.leftover, hitLab: compareRow(atTouch, hit, hitLabP).predicted.leftover } });
  }
  const counts = { considered: direct.length, games: games.size, gamesMatched: gamesMatched.size,
    matched: direct.length - (skips["no-file"] ?? 0), measured: measured.length, skips, notApproaching };
  log(`${counts.considered} rows, ${counts.measured} measured, ${rows.length} compared`);
  const noFileFractions = direct.filter(d => d.skip === "no-file").map(d => d.match);
  const dates = direct.filter(d => d.skip !== "no-file").map(d => hits.get(key(d)).date).sort();
  const band0 = rows.filter(r => r.band === 0);
  const c = {
    date: seattleToday(), counts, rows, fittedP, hitLabP,
    leftover: bandStats(rows, "leftover", pct),
    struck: bandStats(rows, "struck", pct),
    drag: bandStats(rows, "drag", deg),
    split: bandStats(rows, "split", deg),
    atContact: { fitted: median(band0.map(r => r.atContact.fitted)), hitLab: median(band0.map(r => r.atContact.hitLab)) },
    tAfter: { shooter: median(rows.map(r => r.tShooter)), struck: median(rows.map(r => r.tStruck)) },
    matchedDates: dates.length ? `${dates[0]} .. ${dates[dates.length - 1]}` : "n/a",
    above: measured.filter(d => d.touch.y > SPEED_Y).length,
    noFile: noFileFractions.length
      ? `median ${fmt(median(noFileFractions))}, 95th percentile ${fmt(quantile(noFileFractions, 0.95))}, max ${fmt(Math.max(...noFileFractions))}`
      : "n/a",
  };
  const out = path.join(dir, "direct.md");
  fs.writeFileSync(out, report(c));
  log(`leftover under 5°: measured ${pct(c.leftover[0].measured)} (n ${c.leftover[0].n}), fitted ${pct(c.leftover[0].fitted)}; wrote ${out}`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const dir = process.argv[2];
  if (!dir) { console.error("usage: node direct_compare.mjs <dir>"); process.exit(2); }
  try { run(dir.replace(/^~(?=\/)/, process.env.HOME)); } catch (e) { console.error(e); process.exit(1); }
}
