// The direct check: stone velocities measured just after contact on cached overhead detections
// (scripts/hitsim/direct_track.py) against collide run on the same incoming state.
//
//   node scripts/hitsim/direct_compare.mjs <dir>
//
// <dir> holds hits.jsonl (reduce.mjs), direct.jsonl and direct.meta.json (direct_track.py); the
// report goes to <dir>/direct.md.
//
// For each measured row the shooter's incoming velocity -- the least-squares slope over its window,
// which is its velocity at the window's mean time, about 0.35 s before the touch -- is carried on
// the fitted ice, with the row's spin (spinAt, spinFactor 1), to the touch. The shooter is placed
// there touching the first-struck stone along the measured line of centres (where its measured
// incoming line reaches the stone, direct_track's `touch`), the struck stone at rest. collide gives
// both stones' velocities, and each is carried alone on the fitted ice for its measured window's mean
// time after the touch, so the prediction describes the moment the measurement does (a stone left with
// 0.15 m/s loses about a third of it in 0.35 s). Every fraction, measured and predicted, is over the
// carried incoming speed. Compared by cut band, measured against predicted with the fitted contact and
// with the Hit Lab's:
//   leftover  the shooter's |v_after| / |v_in|
//   struck    the struck stone's |v_after| / |v_in|: the other half of the restitution,
//             (1 + e) / 2 on a full hit, which a stopped shooter cannot show
//   drag      the struck stone's direction off the line of centres n (degrees), positive toward the
//             side friction pushes it: the side the contact points slide past each other on, along
//             t = (-n.y, n.x) -- the sign of collide's slide, v_in . t + R w -- so a cut and the spin
//             both count; also as the per-row difference, measured minus predicted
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

// {leftover, struck, drag, split} of the shooter's incoming velocity at the touch and outgoing one and
// the struck stone's outgoing one, for the line of centres n and the side (+1 / -1 along t) friction
// pushes the struck stone.
export function metrics(vIn, shooter, struck, n, side) {
  const t = { x: -n.y, y: n.x }, speed = Math.hypot(vIn.vx, vIn.vy);
  return {
    leftover: Math.hypot(shooter.vx, shooter.vy) / speed,
    struck: Math.hypot(struck.vx, struck.vy) / speed,
    drag: side * Math.atan2(struck.vx * t.x + struck.vy * t.y, struck.vx * n.x + struck.vy * n.y) * DEG,
    split: angle(shooter, struck) * DEG,
  };
}

// A stone {x, y, vx, vy, w} carried alone on the ice for t seconds (a copy).
function onIce(s, t, ice) {
  const q = { ...s };
  for (let left = Math.max(0, t); left > 1e-9; left -= ICE_DT) iceStep(q, Math.min(ICE_DT, left), ice);
  return q;
}

// One measured row `d` against collide under P: {cut (degrees), vIn (the carried incoming speed, m/s),
// measured, predicted}, or null when collide finds the stones not approaching (a graze the measured
// line only just reaches).
export function compareRow(d, hit, P) {
  const first = d.struck.find(s => s.id === d.touch.id);
  const nx = first.at.x - d.touch.x, ny = first.at.y - d.touch.y, len = Math.hypot(nx, ny);
  const n = { x: nx / len, y: ny / len }, t = { x: -n.y, y: n.x };
  const R = P.stone.R, vb = d.shooter_v_before;
  // vb is the velocity at its window's mean time (vb.t from contact_t): carried to the touch (touch.dt).
  const a = onIce({ x: 0, y: 0, vx: vb.vx, vy: vb.vy, w: spinAt(turnOf(hit.curl), hit.rpm, P) }, d.touch.dt - vb.t, P.ice);
  const vIn = { vx: a.vx, vy: a.vy };
  a.x = first.at.x - 2 * R * n.x;
  a.y = first.at.y - 2 * R * n.y;
  const b = { x: first.at.x, y: first.at.y, vx: 0, vy: 0, w: 0 };
  const side = Math.sign(a.vx * t.x + a.vy * t.y + R * a.w) || 1;
  if (!collide(a, b, P)) return null;
  return {
    cut: angle(vIn, { vx: n.x, vy: n.y }) * DEG,
    vIn: Math.hypot(vIn.vx, vIn.vy),
    measured: metrics(vIn, d.shooter_v_after, first.v_after, n, side),
    predicted: metrics(vIn, onIce(a, d.shooter_v_after.t, P.ice), onIce(b, first.v_after.t, P.ice), n, side),
  };
}

// ---- the report -----------------------------------------------------------------------------

const fmt = (v, d = 3) => (Number.isFinite(v) ? Number(v.toPrecision(d)).toString() : "n/a");
const pct = v => `${fmt(v * 100)}%`;
const deg = v => `${fmt(v)}°`;
const bandOf = cut => BANDS.findIndex(([lo, hi]) => cut >= lo && (cut < hi || (hi === 90 && cut <= 90)));
const bandName = ([lo, hi]) => `${lo}–${hi}°`;
const range = (lo, hi, show) => `${show(lo)} .. ${show(hi)}`;

function seattleToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles" }).format(new Date());
}

// The game-bootstrap 95% range of f's value over resampled rows.
function boot(rows, f) {
  const b = bootstrapGames(rows, f, REPS, BOOT_SEED);
  return [quantile(b, 0.025), quantile(b, 0.975)];
}

// Per band: n, the measured median, the predicted medians (fitted, Hit Lab) and the measured
// median's game-bootstrap 95% range.
function bandStats(rows, key, show) {
  return BANDS.map((band, i) => {
    const inBand = rows.filter(r => r.band === i);
    const med = f => median(inBand.map(f));
    const [lo, hi] = boot(inBand, s => median(s.map(r => r.measured[key])));
    const fitted = med(r => r.fitted.predicted[key]);
    return { band, n: inBand.length, measured: med(r => r.measured[key]), fitted, hitLab: med(r => r.hitLab.predicted[key]),
      lo, hi, inside: inBand.length ? fitted >= lo && fitted <= hi : null, show };
  });
}

function table(stats) {
  return ["| cut | n | measured median | predicted, fitted | predicted, Hit Lab | measured 95% range (games) | fitted inside |",
    "|---|---|---|---|---|---|---|",
    ...stats.map(s => `| ${bandName(s.band)} | ${s.n} | ${s.show(s.measured)} | ${s.show(s.fitted)} | ${s.show(s.hitLab)} | ${s.n ? range(s.lo, s.hi, s.show) : "n/a"} | ${s.inside === null ? "n/a" : s.inside ? "yes" : "**no**"} |`)];
}

// Per band: the median of each row's measured minus predicted drag, with its game-bootstrap range.
function dragDiffs(rows) {
  return BANDS.map((band, i) => {
    const inBand = rows.filter(r => r.band === i);
    const one = name => {
      const diff = r => r.measured.drag - r[name].predicted.drag;
      return { median: median(inBand.map(diff)), range: boot(inBand, s => median(s.map(diff))) };
    };
    return { band, n: inBand.length, fitted: one("fitted"), hitLab: one("hitLab") };
  });
}

function diffTable(diffs) {
  const cell = x => `${deg(x.median)} | ${range(...x.range, deg)} | ${x.range[0] <= 0 && x.range[1] >= 0 ? "yes" : "**no**"}`;
  return ["| cut | n | measured − fitted, median | 95% range (games) | 0 inside | measured − Hit Lab, median | 95% range (games) | 0 inside |",
    "|---|---|---|---|---|---|---|---|",
    ...diffs.map(s => `| ${bandName(s.band)} | ${s.n} | ${s.n ? `${cell(s.fitted)} | ${cell(s.hitLab)}` : "n/a | n/a | n/a | n/a | n/a | n/a"} |`)];
}

const byBand = stats => stats.filter(s => s.n).map(s => `${bandName(s.band)} ${s.show(s.measured)} vs ${s.show(s.fitted)}${s.inside ? "" : " (outside)"}`).join("; ");
const kinds = gs => `${gs.filter(g => !g.live).length} VOD, ${gs.filter(g => g.live).length} live`;

function fileStats(files) {
  const spans = files.filter(f => f.frames).map(f => (f.t1 - f.t0) / 60);
  const dates = files.map(f => f.written).sort();
  return `| ${files.length} | ${dates.length ? `${dates[0]} .. ${dates[dates.length - 1]}` : "n/a"} | ${fmt(median(spans))} | ${fmt(median(files.filter(f => f.frames).map(f => f.detections / f.frames)))} | ${files.filter(f => f.frames && f.t0 < 1).length} |`;
}

function report(c) {
  const { counts, rows, fittedP, hitLabP, games, meta } = c;
  const L = ["# The direct check on cached detections", ""];
  const lo = c.leftover[0], st = c.struck[0];
  const matched = games.filter(g => g.matched), atOffset = matched.filter(g => g.offset);
  L.push(`Run ${c.date} by scripts/hitsim/direct_track.py (on the laptop's stand-in detection caches) and scripts/hitsim/direct_compare.mjs. Measured velocities just after contact, against \`collide\` run on the same measured incoming state.`,
    "", "## Headline", "",
    `- **${counts.measured} hits measured** in ${matched.length} games (${kinds(matched)}; ${atOffset.length} of them matched at a clock offset), of ${counts.considered} hit rows considered in ${games.length} games; ${rows.length} compared.`,
    `- Shooter's leftover fraction on cuts under 5° (n = ${lo.n}): **measured ${pct(lo.measured)}** (95% range ${range(lo.lo, lo.hi, pct)}), predicted **fitted ${pct(lo.fitted)}**, Hit Lab ${pct(lo.hitLab)}; the fitted prediction is ${lo.inside === null ? "not comparable (no rows)" : lo.inside ? "**inside**" : "**outside**"} the measured range. The Broomstones Hit Lab publishes 4–8% on near-full hits; at the instant of contact (collide alone, no ice after) the predicted medians are fitted ${pct(c.atContact.fitted)}, Hit Lab ${pct(c.atContact.hitLab)}.`,
    `- The struck stone's speed fraction on the same hits: measured ${pct(st.measured)} (95% range ${range(st.lo, st.hi, pct)}), predicted fitted ${pct(st.fitted)}, Hit Lab ${pct(st.hitLab)}.`,
    `- Drag (the struck stone's angle off the line of centres, + toward the side friction pushes it), per-row measured − fitted, median: ${c.dragDiff.filter(s => s.n).map(s => `${bandName(s.band)} ${deg(s.fitted.median)} (${range(...s.fitted.range, deg)})`).join("; ")}.`,
    `- Split angle, measured vs fitted median: ${byBand(c.split)}.`,
    "");

  const searched = games.filter(g => g.searched && !g.matched);
  L.push("## Rows", "",
    `- Hit rows considered: ${counts.considered} — the hits.jsonl rows that are replayable (R16: a sense of curl and an rpm) with a \`contact_t\` (R9), in ${games.length} games.`,
    `- Games matched to a cache file: ${matched.length} (${kinds(matched)}; dated ${c.matchedDates}). At zero offset: ${matched.length - atOffset.length}; at a constant clock offset: ${atOffset.length}${atOffset.length ? ` (${atOffset.map(g => `${g.sid} ${fmt(g.offset, 6)} s`).join(", ")})` : ""}.`,
    `- Games unmatched: ${games.length - matched.length}. Outside the caches' dates (files written ${meta.written[0]} .. ${meta.written[1]}; searched from the day before, ${meta.in_range[0]} .. ${meta.in_range[1]}): ${games.filter(g => !g.in_range).length}. In those dates but unmatched: ${searched.length} (${kinds(searched)}), each searched for a constant clock offset — evidence below.`,
    `- Hits matched to a file: ${counts.matched}; with no file: ${counts.skips["no-file"] ?? 0} (their best zero-offset match fraction: ${c.noFile}).`,
    `- Hits measured: ${counts.measured}. Dropped after matching:`,
    ...Object.entries(counts.skips).filter(([k]) => k !== "no-file").sort((x, y) => y[1] - x[1]).map(([k, n]) => `  - ${k}: ${n} (${SKIPS[k] ?? k})`),
    `- Compared: ${rows.length}${counts.notApproaching ? ` (${counts.notApproaching} measured rows dropped: collide found the stones not approaching)` : ""}.`,
    `- Measured touches above y = ${SPEED_Y} m: ${c.above}. The incoming velocity uses only the shooter's samples at y ≤ ${SPEED_Y} m (the speed zone: above it overhead speeds read low); a hit with under 3 of them is dropped as above-speed-zone.`,
    "");

  L.push("### Games in the caches' dates that matched nothing", "",
    "Per game, the best match fraction any of its hits reached under the 80% / 0.02 m / 0.06 s rule at any clock offset the search proposed (offsets proposed by detections of the shooter's colour within 0.02 m of two of a hit's first five track samples), with that offset and file; 0 means no offset was proposed. A game is matched at an offset when at least 3 of its hits match within 0.1 s of one.", "",
    "`agreeing` is the most of the game's hits whose best offsets lie within 0.1 s of one another, whatever their fraction.", "",
    "| game | date | kind | hits | best fraction | at offset (s) | file | agreeing |", "|---|---|---|---|---|---|---|---|",
    ...searched.map(g => `| ${g.sid} | ${g.date} | ${g.live ? "live" : "VOD"} | ${g.hits} | ${fmt(g.best?.match ?? 0)} | ${g.best?.offset == null ? "—" : fmt(g.best.offset, 6)} | ${g.best?.file ?? "—"} | ${g.agreeing} |`),
    "");

  const twins = c.files.unused.filter(f => c.files.used.some(u => u.t0 === f.t0 && u.t1 === f.t1));
  L.push("### The cache files", "",
    `${c.files.used.length} of ${meta.files.length} files hold a matched hit. ${twins.length} of the ${c.files.unused.length} unused files cover exactly the time span of a used one (same first and last frame time) with far fewer detections (median ${fmt(median(twins.map(f => f.detections / f.frames)))} per frame).`, "",
    "| files | n | written | median span (min) | median detections per frame | start at 0 s |", "|---|---|---|---|---|---|",
    `| used ${fileStats(c.files.used)}`, `| unused ${fileStats(c.files.unused)}`, "");

  L.push("## Method", "",
    "- **Matching.** A hit's track (taken back to the camera's clock by the document's `clock`, if any) matches the cache file in which at least 80% of its samples have a detection of the shooter's colour within 0.02 m at the nearest frame (within 0.06 s); of several, the best. A game none of whose hits matches, dated within the caches' write dates, is searched for a constant clock offset as above.",
    "- **Following.** Every stone within 1.5 m of the shooter at `contact_t` is followed 0.5 s back and 1.2 s on, linked frame to frame nearest first, each to a detection of its colour within 0.25 m of where its last two links put it.",
    `- **The touch.** \`contact_t\` is the first track sample within 2R + 0.10 m of a struck stone, so the stones meet up to ~0.2 s later. The shooter's incoming line is the least-squares fit to its samples at y ≤ ${SPEED_Y} m over 0.5..0.05 s before \`contact_t\`; carried along it, the shooter is 2R from the first-struck stone (the struck stone nearest it at \`contact_t\`) at the touch. The line of centres and the cut are taken there; the outgoing velocities are the least-squares lines over 0.1..0.6 s after the touch.`,
    `- **Incoming velocity.** The incoming line's slope is the shooter's velocity at its samples' mean time, a median ${fmt(c.carry)} s before the touch. It is carried on the fitted ice with the row's spin to the touch (a median ${pct(c.carryLoss)} slower) and that carried velocity is both collide's input and the denominator of every fraction, measured and predicted.`,
    "- **Prediction.** `collide` on that state (shooter touching along the line of centres, spin from the row's curl and rpm with spinFactor 1; struck stone at rest), then each stone alone on the fitted ice for its window's mean time after the touch " + `(median shooter ${fmt(c.tAfter.shooter)} s, struck ${fmt(c.tAfter.struck)} s).`,
    `- **Bands** by the cut, the angle between the incoming velocity and the line of centres. Ranges: ${REPS} game-bootstrap resamples of the band's rows (seed ${BOOT_SEED}), 2.5th..97.5th percentile of the median. "fitted inside" says whether the fitted prediction's median lies in the measured range; "0 inside" whether the paired difference's range holds 0.`,
    "- **Drag** convention: the angle of the struck stone's velocity from the line of centres n toward t = (-n.y, n.x), times the sign of the slide of the contact points along t at the touch (collide's s = v_in · t + R w, the shooter's incoming velocity and spin; the struck stone is at rest), so positive is the side friction pushes the struck stone. On a full hit the spin sets that side (an in-turn, w > 0, pushes it toward +t, the thrower's right on a hit straight down-sheet); beyond about 10° of cut the shooter sliding past sets it. The same sign is used for the measured and the predicted drag of a row.",
    "- **What a full hit can show.** On the fitted ice a stone slows by about 0.2 m/s² near rest, so a shooter left with under ~0.05 m/s (about 4% of a typical 1.3 m/s hit) has stopped before the window's mean time: the measured leftover under 5° sits near that floor, and the prediction carried on the ice meets the same floor. The struck stone's speed fraction carries the rest of the restitution, (1 + e) / 2 on a full hit. Under 5° the split angle is mostly noise: a stopped shooter has no direction.",
    "", "| contact | eFull | eThin | kappa | mu |", "|---|---|---|---|---|",
    ...[["fitted", fittedP.contact], ["Hit Lab", hitLabP.contact]].map(([n, k]) => `| ${n} | ${fmt(k.eFull, 4)} | ${fmt(k.eThin, 4)} | ${fmt(k.kappa, 4)} | ${fmt(k.mu, 4)} |`),
    "");

  L.push("## Shooter's leftover fraction", "", "|v_after| / |v_in| of the shooter. The 0–5° band is the one the Hit Lab's 4–8% describes.", "", ...table(c.leftover), "");
  L.push("## Struck stone's speed fraction", "", "The struck stone's |v_after| / the shooter's |v_in|.", "", ...table(c.struck), "");
  L.push("## Drag", "", "The struck stone's angle off the line of centres, + toward the side friction pushes it.", "", ...table(c.drag), "");
  L.push("### Drag, measured minus predicted per row", "", "Each row's measured drag minus its own prediction (same row, same sign), then the median.", "", ...diffTable(c.dragDiff), "");
  L.push("## Split angle", "", "The angle between the shooter's and the struck stone's outgoing directions.", "", ...table(c.split), "");
  return L.join("\n");
}

const SKIPS = {
  "shooter-not-seen": "no shooter detection at contact_t",
  "struck-not-seen": "no detection of the first-struck stone at contact_t",
  "ambiguous": "more than one candidate stone for the shooter or the first-struck stone",
  "few-before": "under 3 shooter samples 0.5..0.05 s before contact_t",
  "above-speed-zone": `3 or more shooter samples 0.5..0.05 s before contact_t, but under 3 of them at y ≤ ${SPEED_Y} m`,
  "misses": "the measured incoming line does not reach the first-struck stone",
  "few-after": "under 3 samples of the shooter or the first-struck stone 0.1..0.6 s after the touch",
};

// ---- running --------------------------------------------------------------------------------

function run(dir) {
  const log = m => console.error(`[${new Date().toISOString().slice(11, 19)}] ${m}`);
  const key = r => `${r.sid}|${r.end}|${r.rock}|${r.contact_t}`;
  const hits = new Map(readJsonl(path.join(dir, "hits.jsonl")).filter(r => replayable(r) && r.contact_t != null).map(r => [key(r), r]));
  const direct = readJsonl(path.join(dir, "direct.jsonl"));
  const meta = JSON.parse(fs.readFileSync(path.join(dir, "direct.meta.json"), "utf8"));
  const withContact = contact => ({ ...PARAMS, contact: { ...PARAMS.contact, ...contact }, throw: { ...PARAMS.throw, spinFactor: 1 } });
  const fittedP = withContact(PARAMS.contact), hitLabP = withContact(HIT_LAB);

  const skips = {};
  for (const d of direct) if (d.skip) skips[d.skip] = (skips[d.skip] ?? 0) + 1;
  const measured = direct.filter(d => !d.skip), matchedRows = direct.filter(d => d.skip !== "no-file");
  // the most of a game's hits whose best search offsets lie within 0.1 s of one another
  const agreeing = sid => {
    const offs = direct.filter(d => d.sid === sid && d.search?.offset != null).map(d => d.search.offset);
    return Math.max(0, ...offs.map(o => offs.filter(p => Math.abs(p - o) <= 0.1).length));
  };
  const games = Object.entries(meta.games).map(([sid, g]) => ({ sid, ...g, hits: direct.filter(d => d.sid === sid).length,
    matched: matchedRows.some(d => d.sid === sid), agreeing: g.searched ? agreeing(sid) : null }))
    .sort((a, b) => a.date.localeCompare(b.date) || a.sid.localeCompare(b.sid));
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
      tShooter: d.shooter_v_after.t, tStruck: first.v_after.t, carry: d.touch.dt - d.shooter_v_before.t,
      carryLoss: 1 - fitted.vIn / Math.hypot(d.shooter_v_before.vx, d.shooter_v_before.vy),
      atContact: { fitted: compareRow(atTouch, hit, fittedP).predicted.leftover, hitLab: compareRow(atTouch, hit, hitLabP).predicted.leftover } });
  }
  const counts = { considered: direct.length, matched: matchedRows.length, measured: measured.length, skips, notApproaching };
  log(`${counts.considered} rows, ${counts.measured} measured, ${rows.length} compared`);
  const noFileFractions = direct.filter(d => d.skip === "no-file").map(d => d.match);
  const dates = matchedRows.map(d => hits.get(key(d)).date).sort();
  const used = new Set(matchedRows.map(d => d.file));
  const usedFiles = meta.files.filter(f => used.has(f.file)), unusedFiles = meta.files.filter(f => !used.has(f.file));
  const band0 = rows.filter(r => r.band === 0);
  const c = {
    date: seattleToday(), counts, rows, fittedP, hitLabP, games, meta,
    leftover: bandStats(rows, "leftover", pct),
    struck: bandStats(rows, "struck", pct),
    drag: bandStats(rows, "drag", deg),
    dragDiff: dragDiffs(rows),
    split: bandStats(rows, "split", deg),
    atContact: { fitted: median(band0.map(r => r.atContact.fitted)), hitLab: median(band0.map(r => r.atContact.hitLab)) },
    tAfter: { shooter: median(rows.map(r => r.tShooter)), struck: median(rows.map(r => r.tStruck)) },
    carry: median(rows.map(r => r.carry)), carryLoss: median(rows.map(r => r.carryLoss)),
    matchedDates: dates.length ? `${dates[0]} .. ${dates[dates.length - 1]}` : "n/a",
    above: measured.filter(d => d.touch.y > SPEED_Y).length,
    noFile: noFileFractions.length
      ? `median ${fmt(median(noFileFractions))}, 95th percentile ${fmt(quantile(noFileFractions, 0.95))}, max ${fmt(Math.max(...noFileFractions))}`
      : "n/a",
    files: { used: usedFiles, unused: unusedFiles },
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
