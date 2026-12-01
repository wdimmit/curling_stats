// Reduce the pulled timelines to the rows the hit simulator's fitters read.
//
//   node scripts/hitsim/reduce.mjs <catalogue.json> <tl dir> <out dir>
//
// writes ice.jsonl (one row per untouched draw or guard), hits.jsonl (one per
// hit) and excluded.json (counts by reason, overall and by period).
// Sheet frame: metres, origin at the tee, +y up-sheet toward the thrower.
//
// A hit row's `start` is the last track sample before contact, with the
// velocity fitted by least squares over the samples within 0.5 s before it
// that lie inside the trusted zone. `contact_t` is the time of the first track
// sample within contact reach of a struck stone, null when the contact was
// placed from the path or a break in the track (the row still serves fitting).
// `before[].id` is the stone's index in the house before; `finish.struck[].to`
// is where a moved stone finished, null if it left play.
//
// A rock that cannot make a row is counted under exactly one reason, the first
// that applies, in this order:
//   old-schema      the chart predates spin (schema < 9); every rock of it
//   missing         the rock was never seen or never thrown, or a draw whose
//                   house shows no rest for it
//   no-contact      the house moved or removed stones but curlEnd places no
//                   hit with a position
//   beyond-trusted  the contact, or a stone it struck, sat beyond y = 3.0
//   no-velocity     under 3 track samples inside the zone to give the speed
//                   (hit), or under 10 (draw); or not heading down-sheet
//   arrivals        the house shows a stone arriving besides the thrown one
//   no-spin         no spin.rpm
//   no-before       no house before the shot, or a struck stone not in it
import fs from "fs";
import path from "path";
import { pathToFileURL } from "url";
import * as core from "../../frontend/core/index.mjs";
import { curlEnd, struckStones, turnOf, restOf } from "../../frontend/core/line.mjs";
import { R } from "../../frontend/core/constants.mjs";

export const TRUSTED_Y = 3.0;
export const MIN_SCHEMA = 9;
const MIN_ICE_SAMPLES = 10;
const MIN_VEL_SAMPLES = 3;
const VEL_WINDOW_S = 0.5;
const CONTACT_M = 2 * R.stone + 0.10;        // line.mjs's reach for "within contact"
const MATCH_M = 0.10;                        // a struck stone's place against the house before
export const FIT = ["2026-10-24", "2026-11-20"];          // Seattle dates, inclusive
export const HOLDOUT_FROM = "2026-11-21";

const num = v => typeof v === "number" && Number.isFinite(v);
const seattle = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles", year: "numeric", month: "2-digit", day: "2-digit" });
export const seattleDate = iso => seattle.format(new Date(iso));
export const periodOf = date => (date >= HOLDOUT_FROM ? "holdout" : date >= FIT[0] && date <= FIT[1] ? "fit" : "before");

/* Least-squares velocity of [t, x, y] samples, with t centred. */
function velocity(pts) {
  const n = pts.length;
  const tm = pts.reduce((a, p) => a + p[0], 0) / n;
  const xm = pts.reduce((a, p) => a + p[1], 0) / n;
  const ym = pts.reduce((a, p) => a + p[2], 0) / n;
  let stt = 0, stx = 0, sty = 0;
  for (const [t, x, y] of pts) { stt += (t - tm) ** 2; stx += (t - tm) * (x - xm); sty += (t - tm) * (y - ym); }
  return stt > 0 ? { vx: stx / stt, vy: sty / stt } : null;
}

/* The sample curlEnd names as the last before contact, found by its
 * coordinates (it hands back a track sample, as when the track breaks beside a
 * stone, or a path point, which is on no track). -1 when it is a path point. */
function startIndex(track, ce) {
  return track.findIndex(p => p[1] === ce.x && p[2] === ce.y);
}

/* Where each struck stone sat in the house before: the same colour, nearest,
 * each before-stone used once. Null if one is not there. */
function matchStruck(shot, before) {
  const d = shot.house_delta;
  const items = [
    ...(d.removed ?? []).map(s => ({ color: s.color, x: s.x, y: s.y, to: null })),
    ...(d.moved ?? []).map(s => ({ color: s.color, x: s.from_x, y: s.from_y, to: { x: s.x, y: s.y } })),
  ].filter(s => num(s.x) && num(s.y));
  const pairs = [];
  items.forEach((it, k) => before.forEach(b => {
    const dist = Math.hypot(b.x - it.x, b.y - it.y);
    if ((!it.color || b.color === it.color) && dist <= MATCH_M) pairs.push({ k, id: b.id, dist });
  }));
  pairs.sort((a, b) => a.dist - b.dist);
  const got = new Map(), used = new Set();
  for (const p of pairs) if (!got.has(p.k) && !used.has(p.id)) { got.set(p.k, p.id); used.add(p.id); }
  if (got.size !== items.length) return null;
  return items.map((it, k) => ({ id: got.get(k), to: it.to }));
}

/* One rock: {ice}, {hit} or {skip: reason}. */
function reduceShot(doc, row, date, endNo, shot) {
  if (shot.missing) return { skip: "missing" };
  const struck = struckStones(shot);
  const delta = shot.house_delta ?? {};
  const inPlay = Number.isInteger(shot.delivered_stone_index);
  const arrivals = (delta.added?.length ?? 0) - (inPlay ? 1 : 0) !== 0;
  const rpm = shot.spin?.rpm;
  const track = Array.isArray(shot.track) ? shot.track.filter(p => p.length >= 3 && num(p[0]) && num(p[1]) && num(p[2])) : [];
  const common = { sid: row.source_id, date, sheet: row.sheet ?? doc.source?.sheet ?? null };

  if (!struck.length) {
    const rest = restOf(shot);
    if (!rest) return { skip: "missing" };
    const zone = track.filter(p => p[2] <= TRUSTED_Y);
    if (zone.length < MIN_ICE_SAMPLES) return { skip: "no-velocity" };
    if (arrivals) return { skip: "arrivals" };
    if (!num(rpm)) return { skip: "no-spin" };
    return { ice: { ...common, track: zone, rest, split: shot.long_split_s ?? null, rpm, curl: turnOf(shot) } };
  }

  const ce = curlEnd(shot);
  if (!ce?.hit || !num(ce.x) || !num(ce.y)) return { skip: "no-contact" };
  if (ce.y > TRUSTED_Y || struck.some(p => p.y > TRUSTED_Y)) return { skip: "beyond-trusted" };

  // The last track sample before contact: curlEnd's own, or, when the contact
  // came from the path, the last the track has above the contact. Its velocity
  // is fitted over the half second before it, inside the zone.
  // The track, where it came within reach of a struck stone, places the
  // contact better than a path from behind the thrower does.
  const reach = p => Math.min(...struck.map(s => Math.hypot(p[1] - s.x, p[2] - s.y)));
  const ci = track.findIndex(p => reach(p) <= CONTACT_M);
  let i = ci >= 1 ? ci - 1 : startIndex(track, ce);
  if (i < 0) for (let k = 0; k < track.length; k++) if (track[k][2] >= ce.y) i = k;
  if (i < 0 || track[i][2] > TRUSTED_Y) return { skip: "no-velocity" };
  const [t, x, y] = track[i];
  const window = track.slice(0, i + 1).filter(p => p[0] >= t - VEL_WINDOW_S - 1e-9 && p[2] <= TRUSTED_Y);
  const v = window.length >= MIN_VEL_SAMPLES ? velocity(window) : null;
  if (!v || !(v.vy < 0)) return { skip: "no-velocity" };
  if (arrivals) return { skip: "arrivals" };
  if (!num(rpm)) return { skip: "no-spin" };
  const before = Array.isArray(shot.stones_before)
    ? shot.stones_before.filter(s => num(s?.x) && num(s?.y)).map((s, id) => ({ id, color: s.color, x: s.x, y: s.y })) : null;
  const hit = before ? matchStruck(shot, before) : null;
  if (!hit) return { skip: "no-before" };
  const rest = restOf(shot);
  return {
    hit: {
      ...common, end: endNo, rock: shot.number, color: shot.color, before,
      start: { x, y, vx: v.vx, vy: v.vy, t },
      contact_t: ci > i ? track[ci][0] : null,
      split: shot.long_split_s ?? null, rpm, curl: turnOf(shot),
      finish: { shooter: rest, struck: hit },
      still: before.filter(b => !hit.some(h => h.id === b.id)).map(b => b.id),
    },
  };
}

/* Every rock of the game this catalogue row names, as ice rows, hit rows and a
 * count of the rocks skipped for each reason. */
export function reduceGame(doc, row) {
  const out = { ice: [], hits: [], skips: {} };
  const skip = r => { out.skips[r] = (out.skips[r] ?? 0) + 1; };
  const games = doc.games ?? [];
  let gi = games.findIndex(g => g.index === row.game_index);
  if (gi < 0 && games.length === 1) gi = 0;
  if (gi < 0) throw new Error(`no game ${row.game_index} in ${row.source_id}`);
  const view = core.buildGameView(doc, gi, {});
  const date = seattleDate(row.played_at);
  const old = !((doc.schema_version ?? 0) >= MIN_SCHEMA);
  for (const { end, shots } of view.ends) {
    for (const shot of shots) {
      if (old) { skip("old-schema"); continue; }
      const r = reduceShot(doc, row, date, end.number, shot);
      if (r.ice) out.ice.push(r.ice);
      else if (r.hit) out.hits.push(r.hit);
      else skip(r.skip);
    }
  }
  return out;
}

const add = (counts, k, n = 1) => { counts[k] = (counts[k] ?? 0) + n; };

export function reduceAll(catalogue, tlDir, outDir) {
  fs.mkdirSync(outDir, { recursive: true });
  const iceFd = fs.openSync(path.join(outDir, "ice.jsonl"), "w");
  const hitFd = fs.openSync(path.join(outDir, "hits.jsonl"), "w");
  const summary = { games: {}, reasons: {}, rows: { ice: 0, hits: 0 }, periods: {} };
  const period = p => (summary.periods[p] ??= { games: 0, ice: 0, hits: 0, reasons: {} });
  for (const row of catalogue) {
    const p = period(periodOf(seattleDate(row.played_at)));
    if (row.excluded) { add(summary.games, "excluded (flagged)"); continue; }
    const file = path.join(tlDir, `${row.source_id}.json`);
    if (!fs.existsSync(file)) { add(summary.games, "no timeline"); continue; }
    let r;
    try { r = reduceGame(JSON.parse(fs.readFileSync(file, "utf8")), row); }
    catch (e) { add(summary.games, "unreadable"); console.error(`${row.source_id}: ${e.message}`); continue; }
    add(summary.games, "reduced");
    p.games++;
    for (const x of r.ice) fs.writeSync(iceFd, JSON.stringify(x) + "\n");
    for (const x of r.hits) fs.writeSync(hitFd, JSON.stringify(x) + "\n");
    summary.rows.ice += r.ice.length; summary.rows.hits += r.hits.length;
    p.ice += r.ice.length; p.hits += r.hits.length;
    for (const [k, n] of Object.entries(r.skips)) { add(summary.reasons, k, n); add(p.reasons, k, n); }
  }
  fs.closeSync(iceFd); fs.closeSync(hitFd);
  fs.writeFileSync(path.join(outDir, "excluded.json"), JSON.stringify(summary, null, 2) + "\n");
  return summary;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [cat, tl, out] = process.argv.slice(2);
  if (!out) { console.error("usage: node reduce.mjs <catalogue.json> <tl dir> <out dir>"); process.exit(2); }
  const s = reduceAll(JSON.parse(fs.readFileSync(cat, "utf8")), tl, out);
  console.log(JSON.stringify(s, null, 2));
}
