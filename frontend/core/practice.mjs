/* A practice throw in a curler's words: where it stopped, its line, its
 * weight, which way it curled -- and which throws the page shows at all. Pure
 * functions of the throw records the API serves (service/practice.py), so the
 * page and its tests agree on every word. */

import { feetInches, ON_M, SLIDE_SHOWN } from "./line.mjs";

const RINGS = {
  button: "Button", 4: "4-foot", 8: "8-foot", 12: "12-foot",
  short: "In front", long: "Behind", out: "Out of play",
};
// "On the broom" for the summary strip: within six inches. (A single figure's
// "to the broom" is ON_M, shared with the game page.)
const NEAR_BROOM_M = 0.1524;

export function ringWord(rest) {
  return rest ? RINGS[rest.ring] ?? null : null;
}

export function restText(rest) {
  if (!rest) return null;
  const ring = ringWord(rest);
  if (rest.ring === "out" || rest.to_tee_m == null) return ring;
  return `${ring} · ${feetInches(rest.to_tee_m)} from the tee`;
}

const IN_PER_M = 1 / 0.0254;

/* Whole inches: finer would claim more than the cameras measure. */
const inches = v => String(Math.round(Math.abs(v) * IN_PER_M));

/* A miss at the broom as { value: '9"', side: "narrow" }, or "to the broom"
 * within an inch. ``side`` is the pipeline's; without one, left or right. */
function offsetParts(miss, side) {
  if (Math.abs(miss) <= ON_M) return { value: "to the broom", side: null };
  return { value: `${inches(miss)}"`, side: side ?? (miss > 0 ? "right" : "left") };
}

/* A broomless line, where it crosses the far tee: '8" left of centre'. */
const centreParts = x => ({ value: `${inches(x)}"`, side: `${x < 0 ? "left" : "right"} of centre` });

/* The final line's figure: against the broom, else the far tee; null when
 * it could not be fitted. */
function finalParts(line) {
  if (!line || line.final_refused) return null;
  if (line.miss_m != null) return offsetParts(line.miss_m, line.side);
  if (line.aim_x != null) return centreParts(line.aim_x);
  return null;
}

/* A slide or release line's figure, null when it was not fitted or is too
 * uncertain to show (game/aimlines.py). */
function aimParts(a) {
  if (!a || !a.shown) return null;
  if (a.at_broom) return offsetParts(a.at_broom.miss_m, a.side);
  if (a.at_tee) return centreParts(a.at_tee.x);
  return null;
}

/* How far the release moved the line from the slide's: '+7"' wide, '−7"'
 * narrow, or '7" right' without a curl. */
export function setParts(m, curl) {
  if (curl !== "left" && curl !== "right") return { value: `${inches(m)}" ${m > 0 ? "right" : "left"}` };
  return { value: `${m > 0 ? "+" : "−"}${inches(m)}"` };
}

/* The card's three lines and the set: { slide, release, final, set }, each
 * null where it was not measured or is not shown. null altogether for a
 * record from before the slide and release lines were stored. While the
 * slide is held back (SLIDE_SHOWN, core/line.mjs) there is no slide key and
 * no set. */
export function aimFigures(t, { slide = SLIDE_SHOWN } = {}) {
  const line = t?.line;
  if (!line || !("slide" in line)) return null;
  const out = {
    release: aimParts(line.release_line),
    final: finalParts(line),
    set: slide && line.set?.shown ? setParts(line.set.m, t.curl) : null,
  };
  return slide ? { slide: aimParts(line.slide), ...out } : out;
}

/* A figure in words: '9" narrow', "to the broom", '8" left of centre'. */
export function figureWords(f) {
  return f.side ? `${f.value} ${f.side}` : f.value;
}

/* ``short`` is the throws table's, in the card's inch marks: '5" narrow',
 * the broom left understood. */
export function lineText(line, { short = false } = {}) {
  if (!line) return null;
  if (short) {
    const f = finalParts(line);
    return f && figureWords(f);
  }
  if (line.miss_m != null) {
    if (Math.abs(line.miss_m) <= ON_M) return "On the broom";
    const off = `${feetInches(line.miss_m)} ${line.side ?? (line.miss_m < 0 ? "left" : "right")}`;
    return short ? off : `${off} of the broom`;
  }
  if (line.aim_x != null) {
    return `aimed ${feetInches(line.aim_x)} ${line.aim_x < 0 ? "left" : "right"} of centre`;
  }
  return null;
}

export function weightText(split) {
  return split == null ? null : `${split.toFixed(1)} s`;
}

export function curlText(curl) {
  return curl === "left" || curl === "right" ? `Curled ${curl}` : null;
}

/* In-turn or out-turn: the way it curled, read through the thrower's hand.
 * Seen from above, a rock turning clockwise curls to the thrower's right --
 * a right-hander's in-turn, a left-hander's out-turn. */
export function turnText(curl, hand) {
  if (curl !== "left" && curl !== "right") return null;
  return curl === (hand === "left" ? "left" : "right") ? "In" : "Out";
}

/* How fast it was set turning, in whole rpm: a range for a rock that showed
 * under half a turn in view (game/spintime.py), which is timed only that
 * closely. */
export function rpmText(spin) {
  if (typeof spin?.rpm !== "number") return null;
  const [lo, hi] = (spin.rpm_range ?? [spin.rpm, spin.rpm]).map(Math.round);
  return lo === hi ? `${lo} rpm` : `${lo}–${hi} rpm`;
}

/* The throws table's Turn: which turn and how fast, "In · 9 rpm", either
 * alone when the other was not read. */
export function rotationText(t, hand) {
  const parts = [turnText(t.curl, hand), rpmText(t.spin)].filter(Boolean);
  return parts.length ? parts.join(" · ") : null;
}

/* The throws to show: a stone that arrived with nothing seen releasing it
 * was not thrown -- on real practice footage, every one was a stone placed by
 * hand for a drill. A release that never arrived stays: that is a hog. */
export function shown(throws) {
  return (throws ?? []).filter(t => !(t.arrived && t.release_source == null));
}

/* A session kept to one colour (service/practice.py other_color) leaves the
 * partner's rocks out of the list, numbering and all. ``showOthers`` puts
 * them back, muted, so a misread one can be kept as "Mine after all". A rock
 * hidden by "Not my throw" stays listed, as it always has. */
const leftOutOne = t => t.other_color && t.hidden;

export function listed(throws, { showOthers = false } = {}) {
  return showOthers ? (throws ?? []) : (throws ?? []).filter(t => !leftOutOne(t));
}

export function leftOut(throws) {
  return (throws ?? []).filter(leftOutOne);
}

export function leftOutText(n, color) {
  return `${n} ${color} rock${n === 1 ? "" : "s"} left out`;
}

export function summary(throws) {
  const mine = (throws ?? []).filter(t => !t.hidden);
  const splits = mine.map(t => t.split_s).filter(s => s != null);
  const misses = mine.map(t => t.line?.miss_m).filter(m => m != null);
  return {
    count: mine.length,
    weightMin: splits.length ? Math.min(...splits) : null,
    weightMax: splits.length ? Math.max(...splits) : null,
    onBroom: misses.filter(m => Math.abs(m) <= NEAR_BROOM_M).length,
    withBroom: misses.length,
  };
}

/* How long a session ran, for the list of sessions. */
export function lengthText(seconds) {
  const min = Math.floor(seconds / 60);
  if (min < 1) return "under a minute";
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60), m = min % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

/* What the card shows where a clip goes: "play" when the throw has one,
 * "wait" for the newest throw of a live session while its clip is still to be
 * cut (clip false: the worker cuts it a few seconds after the rock stops), else
 * nothing. null is a clip that is not coming; a throw with no clip field is
 * from before clips. A stone nobody released has no clip coming. */
export function clipState(t, { live, newest }) {
  if (t.clip) return "play";
  if (live && newest && t.clip === false && t.t_release_s != null) return "wait";
  return null;
}

// A signed link lasts an hour (CLIP_URL_S); one older than this is asked for again.
export const CLIP_LINK_MS = 50 * 60 * 1000;

export function linkFresh(entry, nowMs) {
  return !!entry && nowMs - entry.at < CLIP_LINK_MS;
}

/* The overlay entry for the piece of a clip playing at ``t`` seconds
 * (practice/overlay.py): the camera's broom and lines, or null. The last
 * frame belongs to the last piece. */
export function overlayAt(overlay, t) {
  if (!overlay || !overlay.length) return null;
  const hit = overlay.find(p => t >= p.t0 && t < p.t1);
  if (hit) return hit;
  const last = overlay[overlay.length - 1];
  return Math.abs(t - last.t1) < 1e-6 ? last : null;
}

/* How many of a piece's slide dots ([t, u, v, kind], in time order on the
 * clip's clock) the rock has reached at clip time ``t``. */
export function dotsShown(piece, t) {
  const dots = piece?.dots ?? [];
  let n = 0;
  while (n < dots.length && dots[n][0] <= t) n++;
  return n;
}

/* A person's own sensors' times for a throw (service/practice.py's
 * timing_view): "short 3.21 s · long 13.94 s", either left out when the app
 * did not send it. */
export function sensorText(s) {
  if (!s) return null;
  const parts = [];
  if (s.short_s != null) parts.push(`short ${s.short_s.toFixed(2)} s`);
  if (s.long_s != null) parts.push(`long ${s.long_s.toFixed(2)} s`);
  return parts.length ? parts.join(" · ") : null;
}

/* The throws table's rows in time order: each throw ({ throw, n }, n its
 * number on the page) and each sensor timing no throw paired with
 * ({ timing }), by when the throw was released or the timing crossed the hog
 * line. A timing goes after a throw at the same moment. */
export function mergeTimings(throws, timings) {
  const rows = (throws ?? []).map((t, i) => ({ throw: t, n: i + 1, at: Date.parse(t.released_at) }));
  for (const timing of timings ?? []) rows.push({ timing, at: Date.parse(timing.hog_at) });
  return rows
    .map((r, i) => ({ ...r, i }))
    .sort((a, b) => a.at - b.at || a.i - b.i)
    .map(({ at: _at, i: _i, ...r }) => r);
}
