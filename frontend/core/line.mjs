/* What the Detail pane says about one rock, from schema 6's `line`: where its
 * thrown line passed the skip's broom, where it sat before the push, and where
 * the camera behind the thrower saw it go. In doubles a rock nobody held a
 * broom for has a line too, pinned where it crosses the tee (`at_tee`) instead
 * of at the broom. Pure -- core/** may not touch the DOM. See
 * docs/superpowers/specs/2026-09-24-shot-line-detail-design.md. */
import { R, STRIPBOX, WATCH_TABS } from "./constants.mjs";
import { isSplitEstimated } from "./stats.mjs";
import { formatOf, lineWithoutBroom } from "./format.mjs";
import { notThrown } from "./shots.mjs";

export const LINE_SCHEMA = 6;
// Schema 10: the slide and release lines beside the final one, each at the
// broom (game/aimlines.py), and the final line over 9 ft past the hog line.
export const AIM_SCHEMA = 10;
export const HOG_Y = 34.747 - 6.401;      // the throwing hog line, house metres
export const TEE_Y = 34.747;              // the throwing tee
export const HACK_Y = 34.747 + 3.658;     // the hack line
// "On the broom", the practice card's "to the broom" and At the hog line's
// "On the line": within 2 in, the lines' typical error at the broom (583 rocks,
// 2026-10-31: release 1.7 in, slide 2.4 in), the same on every page.
export const ON_M = 2 * 0.0254;
// A foothold's centre. WCF R1: each hack's inside edge is 76 mm from the
// centre line and a hack is at most 152 mm wide. There is no centre hack.
export const HACK_X_M = 0.152;

/* An offset as a curler says it: feet and inches, to the nearest inch. The
 * sign is the caller's business -- it says which side in words. */
export function feetInches(m) {
  const all = Math.abs(signedInches(m));
  const ft = Math.floor(all / 12), inch = all % 12;
  if (!ft) return `${inch} in`;
  return inch ? `${ft} ft ${inch} in` : `${ft} ft`;
}

/* Metres as whole inches, keeping the sign, rounded as feetInches says them:
 * half an inch away from zero either side, so the words and the sums agree. */
export function signedInches(m) {
  return Math.sign(m) * Math.round(Math.abs(m) * 100 / 2.54);
}

/* Where this rock came to rest, when the house says which stone it was. */
export function restOf(shot) {
  const i = shot?.delivered_stone_index;
  const s = Number.isInteger(i) ? shot?.stones?.[i] : null;
  return s && typeof s.x === "number" && typeof s.y === "number" ? { x: s.x, y: s.y } : null;
}

/* The thrown line's x at depth y, through the two points the timeline gives:
 * the hog line and the broom -- or, for a doubles rock nobody held a broom
 * for, the hog line and the tee. */
export function lineX(shot, y) {
  const l = shot?.line, b = shot?.target_broom;
  if (!l || l.at_hog?.x == null) return null;
  if (b && l.at_broom?.x != null) {
    const k = (l.at_broom.x - l.at_hog.x) / (b.y - HOG_Y);
    return l.at_hog.x + k * (y - HOG_Y);
  }
  if (!b && l.at_tee?.x != null) {
    const k = (l.at_tee.x - l.at_hog.x) / (0 - HOG_Y);
    return l.at_hog.x + k * (y - HOG_Y);
  }
  return null;
}

/* Where a [[y, x], ...] path (shot.line.path's order) crosses sheet y -- by default the far hog
 * line, 6.401 m from the tee -- and how fast it is going sideways there: {x, slope}, slope the
 * segment's x change per metre down-sheet. Null when no segment straddles y. */
export function hogCrossing(path, y = 6.401) {
  for (let i = 0; i + 1 < (path?.length ?? 0); i++) {
    const [y1, x1] = path[i], [y2, x2] = path[i + 1];
    if (y1 !== y2 && (y1 - y) * (y2 - y) <= 0) {
      return { x: x1 + (y1 - y) / (y1 - y2) * (x2 - x1), slope: (x2 - x1) / (y1 - y2) };
    }
  }
  return null;
}

/* The middle value, or null for none. */
export const median = xs => {
  const s = [...xs].sort((a, b) => a - b), m = s.length >> 1;
  return !s.length ? null : s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};

/* Each player's hack for a game, keyed "color|slot": a player throws from one
 * hack all game. Where their stones sat before the push says which, but the
 * turn moves it too -- a rock that curls right is set 5-10 cm further to the
 * thrower's left than one that curls left, on either hack -- so each turn's
 * median counts once, however many of each the player threw. Dead centre is
 * the left hack, which nearly everyone uses (22 of 24 players, 2026-09-25). */
export function playerHacks(shots) {
  const by = new Map();
  for (const s of shots || []) {
    const x = s?.line?.start?.x;
    if (s?.missing || typeof x !== "number" || s.thrower_slot == null) continue;
    const k = `${s.color}|${s.thrower_slot}`;
    if (!by.has(k)) by.set(k, []);
    by.get(k).push({ x, curl: turnOf(s) });
  }
  const out = {};
  for (const [k, rocks] of by) {
    const turn = c => rocks.filter(r => r.curl === c).map(r => r.x);
    const l = turn("left"), r = turn("right");
    const x = l.length && r.length ? (median(l) + median(r)) / 2 : median(rocks.map(q => q.x));
    out[k] = { side: x <= 0 ? "left" : "right", x };
  }
  return out;
}

/* This rock's hack: its player's, which buildGameView sets, else the side its
 * own stone sat on. */
export function hackOf(shot) {
  if (shot?.hack?.side) return shot.hack.side;
  const x = shot?.line?.start?.x;
  return typeof x === "number" ? (x <= 0 ? "left" : "right") : null;
}

/* The hack-to-broom line's x at depth y: from the foothold this rock was
 * thrown from to the skip's broom. */
export function hackAimX(shot, y) {
  const side = hackOf(shot), b = shot?.target_broom;
  if (!side || !b) return null;
  const hx = side === "left" ? -HACK_X_M : HACK_X_M;
  return hx + (b.x - hx) * (y - HACK_Y) / (b.y - HACK_Y);
}

// A rock this close to a stone its throw disturbed has hit it: two radii
// centre to centre, and 10 cm for the positions' own error.
const CONTACT_M = 2 * R.stone + 0.10;
const CURL_MIN_M = 0.05;                  // as linetime.CURL_MIN_M

/* The stones this rock's throw disturbed, where they sat before it. */
export function struckStones(shot) {
  const d = shot?.house_delta;
  return [...(d?.removed ?? []).map(s => ({ x: s.x, y: s.y })),
          ...(d?.moved ?? []).map(s => ({ x: s.from_x, y: s.from_y }))]
    .filter(p => typeof p.x === "number" && typeof p.y === "number");
}

// A break in the overhead track: the rock's velocity over the half second
// after a sample differs from the half second before by at least half its
// speed. Measured on the 44 hosted charts (2026-09-28): on hits the reach
// test below places, the break peaks within two samples of it on 610 of 721.
// The track jitters 1-2 cm a sample, which swamps any shorter window, and
// swamps a rock slower than BREAK_SPEED_MIN whatever the window.
const BREAK_WINDOW_S = 0.5;
const BREAK_WINDOW_N = 4;                 // samples each side; fewer is a gap
const BREAK_MIN = 0.5;
const BREAK_SPEED_MIN = 0.25;             // m/s
// The panel's far edge reads the track badly: 624 of the 807 breaks on rocks
// that disturbed nothing were deeper than this.
const BREAK_FAR_Y = 3.8;

// The path from behind the thrower loses a rock as it closes on a stone --
// from that far back the two read as one box -- so it often ends just out of
// reach of the stone it struck. Past where the overhead lost the rock (a
// sweeper over it: s_0MZM5biOgc46X2jEa e4 r9), the path's nearest sample
// within this places the hit. Measured on the 161 hosted charts of
// 2026-10-10, on the 500 hits the overhead placed whose path came within this
// but never within reach: read there, 9 cm from the overhead's reading (p90
// 28 cm); read to rest, 42 cm (p90 1.40 m).
const PATH_CONTACT_M = CONTACT_M + 0.10;

/* Least-squares velocity through {t, x, y} samples. */
function velocity(pts) {
  const tm = pts.reduce((a, p) => a + p.t, 0) / pts.length;
  const stt = pts.reduce((a, p) => a + (p.t - tm) ** 2, 0);
  if (!(stt > 0)) return null;
  const v = k => pts.reduce((a, p) => a + (p.t - tm) * p[k], 0) / stt;
  return { x: v("x"), y: v("y") };
}

/* Where a track of [t, x, y] breaks beside a stone that stood there: the
 * peak of the first run of breaks within reach of one of `standing`, and not
 * at the panel's far edge. -1 when there is none. */
function trackBreak(track, standing) {
  const pts = track.map(([t, x, y]) => ({ t, x, y }));
  const runs = [];
  let run = null;
  pts.forEach((p, i) => {
    const before = pts.slice(0, i + 1).filter(q => p.t - q.t <= BREAK_WINDOW_S + 1e-6);
    const after = pts.slice(i).filter(q => q.t - p.t <= BREAK_WINDOW_S + 1e-6);
    const vin = before.length >= BREAK_WINDOW_N ? velocity(before) : null;
    const vout = after.length >= BREAK_WINDOW_N ? velocity(after) : null;
    const speed = vin ? Math.hypot(vin.x, vin.y) : 0;
    // A rock leaves a stone it strikes slower than it came. A track that
    // speeds up is following the stone that was struck.
    const size = vout && speed >= BREAK_SPEED_MIN && Math.hypot(vout.x, vout.y) < speed
      ? Math.hypot(vout.x - vin.x, vout.y - vin.y) / speed : 0;
    if (size < BREAK_MIN) { run = null; return; }
    if (!run) runs.push(run = []);
    run.push({ i, size });
  });
  for (const r of runs) {
    const { i } = r.reduce((a, b) => (b.size > a.size ? b : a));
    const p = pts[i];
    if (p.y <= BREAK_FAR_Y && standing.some(s => Math.hypot(p.x - s.x, p.y - s.y) <= CONTACT_M)) return i;
  }
  return -1;
}

/* Where curl stops being measured: the rock's last position before it came
 * within reach of a stone its throw disturbed, else where it came to rest.
 * The overhead track is tried first -- ten a second, from the camera that
 * placed those stones -- then the path from behind the thrower. A rock that
 * never came near any of them is taken not to have hit one: the house diff
 * also moves stones a rock never touched (a detection dropout, a stone it
 * knocked on). Except where its track breaks beside a stone that stood there
 * (`stones_before`, which buildGameView gives each rock): the stone it struck
 * moved too little for the diff to count it, under 0.30 m. Or where the path
 * came nearest a stone its throw disturbed, a little out of reach of it
 * (PATH_CONTACT_M). `hit` without a position: it was already touching when
 * first seen. null: nothing to measure to. */
export function curlEnd(shot) {
  const hits = struckStones(shot);
  if (hits.length) {
    const reach = p => Math.min(...hits.map(h => Math.hypot(p.x - h.x, p.y - h.y)));
    const track = Array.isArray(shot.track) ? shot.track : [];
    const sources = [
      track.map(([, x, y]) => ({ x, y })),
      (Array.isArray(shot.line?.path) ? shot.line.path : []).map(([y, x]) => ({ x, y })),
    ];
    let touched = false, best = null;
    for (const pts of sources) {
      const i = pts.findIndex(p => reach(p) <= CONTACT_M);
      if (i < 0) continue;
      touched = true;
      if (i > 0 && (!best || reach(pts[i - 1]) < reach(best))) best = pts[i - 1];
    }
    if (touched) return best ? { x: best.x, y: best.y, hit: true } : { hit: true };
    const standing = [...hits, ...(Array.isArray(shot.stones_before) ? shot.stones_before : [])]
      .filter(p => typeof p?.x === "number" && typeof p?.y === "number");
    const i = trackBreak(track, standing);
    if (i > 0) return { x: track[i - 1][1], y: track[i - 1][2], hit: true };
    // Only past where the overhead lost it: a rock it followed by the stone
    // and on without a break did not hit it (s_1WB80m666M2idwp59 e3 r5, a
    // guard read the other colour after and so "removed", passed 0.39 m off).
    const lost = track.length ? track[track.length - 1][2] : Infinity;
    const unseen = sources[1].filter(p => p.y < lost);
    const near = unseen.reduce((a, p) => (!a || reach(p) < reach(a) ? p : a), null);
    if (near && reach(near) <= PATH_CONTACT_M) return { x: near.x, y: near.y, hit: true };
  }
  const path = shot?.line?.path;
  const end = restOf(shot) ?? (path?.length ? { x: path[path.length - 1][1], y: path[path.length - 1][0] } : null);
  return end ? { ...end, hit: false } : null;
}

/* How far the rock had curled off its thrown line by `curlEnd`, and which
 * way; null without a line or an end to measure to. */
function curlOf(shot) {
  const end = curlEnd(shot);
  if (!end) return null;
  const lx = typeof end.x === "number" ? lineX(shot, end.y) : null;
  if (lx == null) return { hit: end.hit, m: null, dir: null };
  const m = end.x - lx;
  return { hit: end.hit, m, dir: Math.abs(m) < CURL_MIN_M ? null : m > 0 ? "right" : "left" };
}

/* Which way the rock curled. After a hit it is read where curl is measured:
 * the pipeline's `curl` takes it from the rest position, which is after the
 * hit, and a hit-and-roll flips it. */
export function turnOf(shot, c = curlOf(shot)) {
  return c?.hit ? c.dir : shot?.line?.curl ?? null;
}

/* Wide is the side away from the curl, narrow the side it curls toward; with
 * no curl direction there is only left and right. */
function sideWord(v, curl) {
  if (curl === "left" || curl === "right") {
    const toward = curl === "right" ? 1 : -1;
    return Math.sign(v) === -toward ? "wide" : "narrow";
  }
  return v > 0 ? "right" : "left";
}

function zone(p) {
  const d = Math.hypot(p.x, p.y);
  if (d <= R.button + R.stone) return "Button";
  if (d <= R.four + R.stone) return "4-foot";
  if (d <= R.eight + R.stone) return "8-foot";
  if (d <= R.inHouse) return "12-foot";
  return p.y > 0 ? "In front" : "Behind";
}

export function lineReason(shot, doc) {
  // Fail closed: undefined < 6 is false, so undated charts would pass through.
  // See boardReadable in wire.mjs for the same convention.
  if (!(Number(doc?.schema_version) >= LINE_SCHEMA)) return "This chart predates line measurement";
  if (notThrown(shot)) return "This rock was never thrown";
  if (shot?.missing) return "This rock was never seen";
  // A doubles rock nobody held a broom for still has its line.
  if (!shot?.target_broom && !lineWithoutBroom(formatOf(doc))) return "No broom was held still before the release";
  if (!shot?.line) return "The hog-line camera lost this rock";
  return null;
}

const fig = (key, label, value, note, extra = {}) =>
  ({ key, label, value, note, tick: null, dim: false, ...extra });

/* Left or Right, with where this rock's own stone sat. */
function hackFig(shot) {
  const side = hackOf(shot);
  if (!side) return fig("hack", "Hack", "–", "not seen before the push");
  const x = shot?.line?.start?.x;
  const note = typeof x !== "number" ? "as on this player's other rocks"
    : Math.round(Math.abs(x) * 100 / 2.54) === 0 ? "stone set on the centre line"
    : `stone set ${feetInches(x)} ${x < 0 ? "left" : "right"} of centre`;
  return fig("hack", "Hack", side === "left" ? "Left" : "Right", note);
}

/* Has this chart's pipeline read spin at all: schema 9 on. Charts from before
 * were not reprocessed, so they show no Rotation figure rather than a dash on
 * every rock. */
export function spinReadable(doc) {
  return (doc?.schema_version ?? 0) >= 9;
}

/* In-turn or out-turn. A stone curls the way it turns, and a right-hander --
 * on the left hack, as nearly everyone is -- turns an in-turn clockwise, which
 * curls right. So in-turn when the rock curls away from its hack's side,
 * out-turn when it curls toward it; null without both. */
export function turnName(shot, curlDir = turnOf(shot)) {
  const hack = hackOf(shot);
  if (!hack || (curlDir !== "left" && curlDir !== "right")) return null;
  return curlDir === hack ? "out-turn" : "in-turn";
}

/* The rock's spin as thrown, in whole rpm, and which turn. A rock showing
 * under half a turn in view is timed only to a range, and shows it. */
function rotationFig(shot, curlDir) {
  const rpm = shot?.spin?.rpm;
  if (typeof rpm !== "number") return fig("rotation", "Rotation", "–", "not read");
  const [lo, hi] = (shot.spin.rpm_range ?? [rpm, rpm]).map(Math.round);
  const value = lo === hi ? `${lo} rpm` : `${lo}–${hi} rpm`;
  return fig("rotation", "Rotation", value, turnName(shot, curlDir) ?? "turn not known");
}

const curlFig = c => c?.m != null
  ? fig("curl", "Curl", feetInches(c.m), c.hit ? "from its line to where it hit a stone" : "from its line to where it stopped")
  : fig("curl", "Curl", "–", c?.hit ? "hit a stone before it was seen" : "no rest position");

/* Does this chart carry the slide and release lines: schema 10 on. Older
 * charts keep the single line they had, and show no empty Slide or Release. */
export const aimReadable = doc => Number(doc?.schema_version) >= AIM_SCHEMA;

/* Whether the slide line, and the set between it and the release line, are
 * shown. On 249 hosted rocks (2026-10-31) the slide read outside the broom by
 * 0.40 x the broom's offset from centre, PR #2's off-centre reading; checked
 * that day against the paint behind the tee, the overhead's rests and the
 * broom pad, the cameras are right and the stone really leaves the hack
 * heading outside the broom, so it is shown. false holds both back without a
 * reprocess. Shared with the practice card (core/practice.mjs). */
export const SLIDE_SHOWN = true;

const FINAL_THIN = "too few sightings past the hog line";

/* A slide or release line's miss at the broom when it is shown, else null. */
const aimMiss = a => (a?.shown && typeof a.at_broom?.miss_m === "number" ? a.at_broom.miss_m : null);

/* The figures' numbers, before any words: what the report adds up and plots
 * across many rocks. Follows lineFigures branch for branch -- it is what
 * lineFigures formats. Distances are metres, + to the thrower's right; null
 * where the figure would read "–". */
export function lineNumbers(shot, doc) {
  const reason = lineReason(shot, doc);
  const l = reason ? null : shot.line;
  const split = typeof shot?.long_split_s === "number" ? shot.long_split_s : null;
  const out = {
    reason, predates: reason === "This chart predates line measurement", broomless: false,
    split_s: split, split_estimated: split != null && isSplitEstimated(shot),
    rest: restOf(shot), hack: hackOf(shot),
    miss_m: null, on_broom: null, hog_off_m: null, curl: null, turn: null,
    slide_m: null, release_m: null, set_m: null, set_shown: false, set_se_m: null, final_refused: false,
  };
  if (!l) return out;
  out.curl = curlOf(shot);
  out.turn = turnOf(shot, out.curl);
  out.final_refused = l.final_refused === true;
  if (!shot.target_broom) return { ...out, broomless: true };
  out.slide_m = aimMiss(l.slide);
  out.release_m = aimMiss(l.release_line);
  out.set_shown = l.set?.shown === true;
  // The set's own standard error, which it must clear twice over to be shown.
  out.set_se_m = typeof l.set?.se_m === "number" ? l.set.se_m : null;
  // Stored + wide by the pipeline's curl, read to where the rock rested; the
  // figures' wide follows `turn`, which a hit reads at the contact and a
  // hit-and-roll flips. Back to + right, then into turn's frame.
  out.set_m = !out.set_shown ? null
    : l.set.m * (l.curl === "right" ? -1 : 1) * (out.turn === "right" ? -1 : 1);
  if (out.final_refused || typeof l.at_broom?.miss_m !== "number") return out;
  out.miss_m = l.at_broom.miss_m;
  out.on_broom = Math.abs(out.miss_m) <= ON_M;
  // The same two lines as At the broom, read at the hog line: the thrown line,
  // and the line from this rock's hack to the broom. Not the pipeline's
  // `offset_m`, which starts that line at the stone instead.
  const aim = hackAimX(shot, HOG_Y);
  out.hog_off_m = aim == null || typeof l.at_hog?.x !== "number" ? null : l.at_hog.x - aim;
  return out;
}

/* An offset measured toward the side the rock curls to: + narrow, - wide.
 * null with no turn to say which side is which. sideWord's convention. */
export function narrowOf(v, turn) {
  if (typeof v !== "number") return null;
  return turn === "right" ? v : turn === "left" ? -v : null;
}

/* What the thrower's left and right of the line are called for a turn:
 * curling right, left of the line is wide. */
export const sideNames = turn =>
  (turn === "right" ? ["wide", "narrow"] : turn === "left" ? ["narrow", "wide"] : ["left", "right"]);

/* A miss at the broom in words: "On the broom", "2 ft 4 in wide". */
export const broomWords = (v, turn) => (Math.abs(v) <= ON_M ? "On the broom" : `${feetInches(v)} ${sideWord(v, turn)}`);

/* The slide or release figure (`key`), from its stored line `a`: why it is a
 * dash, or its miss and `note`. */
function aimFig(key, label, l, a, note) {
  if (!Array.isArray(l.release)) return fig(key, label, "–", "no release read");
  if (!a || !a.at_broom) return fig(key, label, "–", "too few sightings");
  if (!a.shown) return fig(key, label, "–", "too uncertain to show");
  return { ...fig(key, label, "", note), miss: a.at_broom.miss_m };
}

/* How far the release moved the line from the slide's, when it is more than
 * the two lines' own error: + wider, − narrower, as the practice card says it
 * -- short enough for the desktop card's one line of note. */
function setNote(n, slide) {
  if (!slide || !n.set_shown) return "9 ft past the release";
  const m = n.set_m;
  if (n.turn !== "left" && n.turn !== "right") return `${feetInches(m)} ${m > 0 ? "right" : "left"} of the slide`;
  return `${m > 0 ? "+" : "−"}${feetInches(m)} from the slide`;
}

/* `n` is lineNumbers' answer for this rock, for a caller that has it already. */
export function lineFigures(shot, doc, n = lineNumbers(shot, doc), { slide = SLIDE_SHOWN } = {}) {
  const { reason, predates } = n;
  const weight = n.split_s != null
    ? fig("weight", "Weight", `${n.split_s.toFixed(1)} s`,
          n.split_estimated ? "hog line to hog line, estimated" : "hog line to hog line")
    : fig("weight", "Weight", "–", "not timed");
  // After Weight: the two things the thrower set, how hard and how much turn.
  const withRotation = figs => (spinReadable(doc)
    ? figs.flatMap(f => (f.key === "weight" ? [f, rotationFig(shot, n.turn)] : [f]))
    : figs);
  const restFig = n.rest
    ? fig("rest", "Came to rest", zone(n.rest), `${Math.hypot(n.rest.x, n.rest.y).toFixed(1)} m from the button`)
    : fig("rest", "Came to rest", "–", "not matched to a stone");
  // Schema 10 on: the slide and release lines lead, and the broom figure is
  // the final line. Before it, the one line the chart has.
  const aims = aimReadable(doc);
  const finalLabel = aims ? "Final" : "At the broom";
  const lines = (value, note) => (aims
    ? [...(slide ? [fig("slide", "Slide", value, note)] : []), fig("release", "Release", value, note)] : []);
  if (reason) {
    return { predates, reason, figures: withRotation([
      ...lines("–", reason), fig("broom", finalLabel, "–", reason),
      hackFig(shot), fig("hog", "At the hog line", "–", reason),
      weight, fig("curl", "Curl", "–", ""), restFig]) };
  }
  if (n.broomless) {
    // A doubles rock nobody held a broom for: nothing measures against one,
    // but the hack, the weight, the rest and the curl do not need it.
    return { predates, reason, figures: withRotation([
      ...lines("–", "no broom held in the house"),
      fig("broom", finalLabel, "–", "no broom held in the house"),
      hackFig(shot),
      fig("hog", "At the hog line", "–", "no broom to aim at"),
      weight, curlFig(n.curl), restFig]) };
  }
  const l = shot.line;
  const worded = f => (f.miss == null ? f : { ...fig(f.key, f.label, broomWords(f.miss, n.turn), f.note) });
  const aimFigs = !aims ? [] : [
    ...(slide ? [worded(aimFig("slide", "Slide", l, l.slide, "the slide, to the broom"))] : []),
    worded(aimFig("release", "Release", l, l.release_line, setNote(n, slide)))];
  const broom = n.miss_m == null ? fig("broom", finalLabel, "–", FINAL_THIN)
    : fig("broom", finalLabel, broomWords(n.miss_m, n.turn),
          aims ? "9 ft past the hog line" : "the thrown line, at the broom");
  const off = n.hog_off_m;
  const hog = n.final_refused ? fig("hog", "At the hog line", "–", FINAL_THIN)
    : off == null ? fig("hog", "At the hog line", "–", "needs the hack")
    : fig("hog", "At the hog line",
          Math.abs(off) <= ON_M ? "On the line" : `${feetInches(off)} ${sideWord(off, n.turn)}`,
          "of the hack-to-broom line");
  // The curl's distance is measured from the final line: none, none to say.
  const curl = n.final_refused ? fig("curl", "Curl", "–", FINAL_THIN) : curlFig(n.curl);
  return { predates, reason, figures: withRotation([...aimFigs, broom, hackFig(shot), hog, weight,
                                                    curl, restFig]) };
}

const SWIPE_MIN_PX = 50;
const SWIPE_EDGE_PX = 20;          // the browser's own back gesture lives here

/* A drag as a rock step: left for the next, right for the one before. */
export function swipeStep(dx, dy, x0) {
  if (x0 < SWIPE_EDGE_PX) return 0;
  if (Math.abs(dx) < SWIPE_MIN_PX || Math.abs(dx) <= 1.5 * Math.abs(dy)) return 0;
  return dx < 0 ? 1 : -1;
}

/* The rock `d` steps from (ei, si), across ends and over empty ones; null
 * past either end of the game. */
export function stepRock(view, ei, si, d) {
  const ends = view?.ends ?? [];
  let e = ei, s = si + d;
  while (e >= 0 && e < ends.length) {
    const n = ends[e].shots.length;
    if (s >= 0 && s < n) return { ei: e, si: s };
    if (s < 0) { e -= 1; if (e >= 0) s = ends[e].shots.length - 1; }
    else { e += 1; s = 0; }
  }
  return null;
}

const TABS = WATCH_TABS.map(([k]) => k);

export function parseHash(hash) {
  const out = {};
  for (const part of String(hash || "").replace(/^#/, "").split("&")) {
    const [k, v] = part.split("=");
    if (k === "tab" && TABS.includes(v)) out.tab = v;
    else if ((k === "g" || k === "e" || k === "s") && /^\d+$/.test(v ?? "")) out[k] = Number(v);
  }
  return out;
}

/* No tab when none is given: only the phone's watching layout has tabs, and a
 * link made anywhere else should open on the recipient's own last tab rather
 * than on one its sender never saw. */
export function formatHash({ tab, g, e, s }) {
  const parts = tab ? [`tab=${tab}`] : [];
  if (g && g > 1) parts.push(`g=${g}`);
  parts.push(`e=${e}`, `s=${s}`);
  return `#${parts.join("&")}`;
}

/* A URL carrying this hash instead of whatever fragment it had. */
export function withHash(url, hash) {
  const bare = String(url ?? "").split("#")[0];
  const h = String(hash ?? "").replace(/^#/, "");
  return h ? `${bare}#${h}` : bare;
}

/* A parsed hash to a cursor: game by position (1-based), end and rock by
 * their numbers as the view now has them. null when any of it is gone. */
export function cursorFromHash(parsed, viewOf, gameCount) {
  if (parsed?.e == null || parsed?.s == null) return null;
  const gi = parsed.g ? parsed.g - 1 : 0;
  if (gi < 0 || gi >= gameCount) return null;
  const view = viewOf(gi);
  const ei = view.ends.findIndex(x => x.end?.number === parsed.e);
  if (ei < 0) return null;
  const si = view.ends[ei].shots.findIndex(x => x.number === parsed.s);
  return si < 0 ? null : { gi, ei, si };
}

/* What House draws as the rock's path, [x, y] in house metres: the camera
 * behind the thrower's where there is one, else the overhead panel's. */
export function trackPoints(shot) {
  const p = shot?.line?.path;
  if (Array.isArray(p) && p.length >= 2) return p.map(([y, x]) => [x, y]);
  const t = shot?.track;
  return Array.isArray(t) && t.length >= 2 ? t.map(q => [q[1], q[2]]) : [];
}

/* The Detail strip in pixels, from house metres. null only without a shot:
 * spec §5 wants the sheet, the other stones and the broom drawn even when
 * there is no line to put on it, so the pane never goes blank just because
 * one camera missed one rock. */
export function stripGeometry(shot, box = STRIPBOX) {
  if (shot == null) return null;
  const l = shot.line, b = shot.target_broom;
  const { w, h, y0, y1, half } = box;
  const kx = w / (2 * half), ky = h / (y1 - y0);
  const px = x => w / 2 + x * kx, py = y => (y - y0) * ky;
  const pt = (x, y) => ({ x: +px(x).toFixed(1), y: +py(y).toFixed(1) });
  const pts = list => list.map(([x, y]) => `${px(x).toFixed(1)},${py(y).toFixed(1)}`).join(" ");
  const rings = [0, TEE_Y].flatMap(ty => [[R.twelve, "twelve"], [R.eight, "eight"], [R.four, "four"], [R.button, "button"]]
    .map(([r, kind]) => ({ cy: +py(ty).toFixed(1), rx: +(r * kx).toFixed(1), ry: +(r * ky).toFixed(1), kind })));
  const own = shot.delivered_stone_index;
  const stones = (shot.stones || []).filter((_, i) => i !== own)
    .map(s => ({ cx: +px(s.x).toFixed(1), cy: +py(s.y).toFixed(1), color: s.color }));
  const rest = restOf(shot);
  const sheet = {
    w, h, rings,
    hogs: [+py(R.hog).toFixed(1), +py(HOG_Y).toFixed(1)],
    tees: [+py(0).toFixed(1), +py(TEE_Y).toFixed(1)],
    backs: [+py(R.back).toFixed(1), +py(TEE_Y - R.back).toFixed(1)],
    hack: +py(HACK_Y).toFixed(1),
    stones,
    broom: b ? pt(b.x, b.y) : null,
    rest: rest ? pt(rest.x, rest.y) : null,
  };
  // The aim line, the extension to the broom and the miss all measure against
  // the broom. A doubles rock nobody held a broom for still has its thrown
  // line, extended to the tee (`at_tee`), and where it went.
  const broomless = l && !b && l.at_tee?.x != null;
  if (!l || (!b && !broomless && !l.final_refused)) return { ...sheet, aim: null, thrown: null, ext: null, path: null, start: null, miss: null };
  const hp = (l.hog_path || []).map(([y, x]) => [x, y]);
  const lastY = hp.length ? hp[hp.length - 1][1] : HOG_Y - 3.6;
  if (broomless) {
    return {
      ...sheet, aim: null, miss: null,
      thrown: pts(hp),
      ext: pts([[lineX(shot, lastY), lastY], [lineX(shot, 0), 0]]),
      path: l.path?.length >= 2 ? pts(l.path.map(([y, x]) => [x, y])) : null,
      start: l.start ? pt(l.start.x, l.start.y) : null,
    };
  }
  const side = hackOf(shot);
  // A final line too thin to fit: the track and the path, nothing extended.
  if (l.final_refused) {
    return {
      ...sheet, miss: null, ext: null,
      aim: b && side ? pts([[side === "left" ? -HACK_X_M : HACK_X_M, HACK_Y], [b.x, b.y]]) : null,
      thrown: pts(hp),
      path: l.path?.length >= 2 ? pts(l.path.map(([y, x]) => [x, y])) : null,
      start: l.start ? pt(l.start.x, l.start.y) : null,
    };
  }
  const miss = l.at_broom.miss_m;
  return {
    ...sheet,
    // The intended line runs from the hack, as the hog-line figure measures it.
    aim: side ? pts([[side === "left" ? -HACK_X_M : HACK_X_M, HACK_Y], [b.x, b.y]]) : null,
    thrown: pts(hp),
    ext: pts([[lineX(shot, lastY), lastY], [lineX(shot, b.y), b.y]]),
    path: l.path?.length >= 2 ? pts(l.path.map(([y, x]) => [x, y])) : null,
    start: l.start ? pt(l.start.x, l.start.y) : null,
    miss: Math.abs(miss) <= ON_M ? null
      : { x1: +px(b.x).toFixed(1), x2: +px(l.at_broom.x).toFixed(1), y: +(py(b.y) - 7).toFixed(1), label: feetInches(miss) },
  };
}

/* stripGeometry's output as explicit shapes, so one renderer draws the strip
 * upright (the phone) or on its side (the desktop). Numbers and point strings
 * pass through untouched: the phone's markup must not change by a character. */
export function stripShapes(g) {
  if (!g) return null;
  const across = (y, kind) => ({ x1: 0, y1: y, x2: g.w, y2: y, kind });
  return {
    w: g.w, h: g.h,
    rings: g.rings.map(r => ({ cx: g.w / 2, cy: r.cy, rx: r.rx, ry: r.ry, kind: r.kind })),
    lines: [...g.hogs.map(y => across(y, "hog")), ...g.tees.map(y => across(y, "tee")),
            ...g.backs.map(y => across(y, "back")), across(g.hack, "hack"),
            { x1: g.w / 2, y1: 0, x2: g.w / 2, y2: g.h, kind: "centre" }],
    stones: g.stones.map(s => ({ x: s.cx, y: s.cy, color: s.color })),
    aim: g.aim, thrown: g.thrown, ext: g.ext, path: g.path,
    broom: g.broom ? { x: g.broom.x - 2, y: g.broom.y - 5, w: 4, h: 10 } : null,
    rest: g.rest, start: g.start,
    miss: g.miss ? { x1: g.miss.x1, y1: g.miss.y, x2: g.miss.x2, y2: g.miss.y, label: g.miss.label,
                     tx: (g.miss.x1 + g.miss.x2) / 2, ty: g.miss.y - 4, anchor: "middle", size: 9 } : null,
  };
}

const r1 = v => +(+v).toFixed(1);

/* A quarter turn, (x, y) -> (length - y, x): the hack at the left and the
 * thrower's left along the top. A rotation, not a mirror, so wide and narrow
 * still mean what they say. */
export function sideways(s) {
  if (!s) return null;
  const S = s.h, H = s.w;
  const t = (x, y) => [r1(S - y), r1(x)];
  const pt = p => { const [x, y] = t(p.x, p.y); return { ...p, x, y }; };
  // stripGeometry gives an empty string, not null, when there is nothing to
  // draw (an empty hog_path, say); either one means "nothing here".
  const pts = str => (str == null || str === "") ? null
    : str.split(" ").map(q => t(...q.split(",").map(Number)).join(",")).join(" ");
  let broom = null;
  if (s.broom) {
    const [cx, cy] = t(s.broom.x + s.broom.w / 2, s.broom.y + s.broom.h / 2);
    broom = { x: r1(cx - s.broom.h / 2), y: r1(cy - s.broom.w / 2), w: s.broom.h, h: s.broom.w };
  }
  let miss = null;
  if (s.miss) {
    const [x1, y1] = t(s.miss.x1, s.miss.y1), [x2, y2] = t(s.miss.x2, s.miss.y2);
    // The far house is ~30 px from the right edge, so the label cannot go
    // right of the bracket. It goes left of the broom marker (which spans
    // x1-12 .. x1-2), at the bracket's middle, haloed in ice by the renderer.
    miss = { x1, y1, x2, y2, label: s.miss.label, anchor: "end", size: 11, halo: true,
             tx: r1(x1 - 16), ty: r1(Math.min(Math.max((y1 + y2) / 2 + 4, 11), H - 3)) };
  }
  return {
    w: S, h: H,
    rings: s.rings.map(r => { const [cx, cy] = t(r.cx, r.cy); return { ...r, cx, cy, rx: r.ry, ry: r.rx }; }),
    lines: s.lines.map(l => {
      const [x1, y1] = t(l.x1, l.y1), [x2, y2] = t(l.x2, l.y2);
      return { ...l, x1, y1, x2, y2 };
    }),
    stones: s.stones.map(pt),
    aim: pts(s.aim), thrown: pts(s.thrown), ext: pts(s.ext), path: pts(s.path),
    broom, rest: s.rest && pt(s.rest), start: s.start && pt(s.start), miss,
  };
}
