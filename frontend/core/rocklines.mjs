/* One rock's three lines on My shots: the slide, the release and the final,
 * each read where it reaches the skip's broom (game/aimlines.py), in words and
 * in shapes. Spec: docs/superpowers/specs/2026-12-04-rock-lines-design.md.
 *
 * Rows are playerRocks' (core/myshots.mjs): `nums` in metres + to the
 * thrower's right, `lines` in aimFrame's frame. The words say narrow and wide
 * by the rock's own turn, so a row mirrored into its group's frame reads the
 * same. Every amount is worked out from the rounded figures as shown, so a
 * screenshot adds up. */
import { ON_M, TEE_Y, broomWords, feetInches, median, narrowOf, sideNames, signedInches } from "./line.mjs";
import { HACK_PAST, HOG_PAST } from "./delivery.mjs";
import { SHOT_GROUPS } from "./myshots.mjs";

const IN = 0.0254;

const turned = r => r?.turn === "right" || r?.turn === "left";
const num = v => typeof v === "number" && Number.isFinite(v);

/* Whether a row has what the rock view draws: all three lines, a turn to say
 * wide and narrow by, and the lines' shapes. */
export function drawable(row) {
  const n = row?.nums;
  return Boolean(n && num(n.slide_m) && num(n.release_m) && num(n.miss_m) && turned(row) && row.lines);
}

/* A figure in inches as shown, + narrow: 0 on the broom (within ON_M). */
const shownIn = (v, turn) => (Math.abs(v) <= ON_M ? 0 : signedInches(narrowOf(v, turn)));
const lower = s => s[0].toLowerCase() + s.slice(1);
const fig = (v, turn) => lower(broomWords(v, turn));
const move = d => (d === 0 ? "nothing" : `${feetInches(Math.abs(d) * IN)} ${d > 0 ? "narrower" : "wider"}`);

/* Everything the rock view says about `row`, for the player (`yours`) or a
 * teammate. `sentence` is [{text, line?}], `line` naming the figure a span
 * underlines. */
export function rockWords(row, { yours = true } = {}) {
  const n = row.nums, turn = row.turn;
  const a = { sl: shownIn(n.slide_m, turn), rl: shownIn(n.release_m, turn), fi: shownIn(n.miss_m, turn) };
  a.hand = a.rl - a.sl;
  a.curl = a.fi - a.rl;
  const shown = n.set_shown === true;
  const err = num(n.set_se_m) ? feetInches(Math.round(2 * n.set_se_m / IN) * IN) : null;
  const closer = Math.abs(a.rl) < Math.abs(a.sl) - 2 ? ", closer to the broom"
    : Math.abs(a.rl) > Math.abs(a.sl) + 2 ? ", further from the broom" : "";
  const sentence = [
    { text: "The slide was aimed " }, { text: fig(n.slide_m, turn), line: "slide" }, { text: ". " },
    ...(shown && a.rl === 0
      ? [{ text: `${yours ? "Your release" : "The release"} moved it ${move(a.hand)}${err ? ` (± ${err})` : ""}, ` },
         { text: "onto the broom", line: "release" }, { text: ". " }]
      : shown
      ? [{ text: `${yours ? "Your release" : "The release"} moved it ${move(a.hand)}${err ? ` (± ${err})` : ""}${closer}, to ` },
         { text: fig(n.release_m, turn), line: "release" }, { text: ". " }]
      : [{ text: "The release read " }, { text: fig(n.release_m, turn), line: "release" },
         { text: `, too close to the slide's to tell apart${err ? ` (the cameras' error here is ± ${err})` : ""}. ` }]),
    { text: "Past the hog it read " }, { text: fig(n.miss_m, turn), line: "final" },
    { text: `: the early curl moved it ${move(a.curl)}.` },
  ];
  const handSub = shown ? `hand ${move(a.hand)}${err ? ` ± ${err}` : ""}`
    : err ? `within ± ${err} of the slide` : "can't tell from the slide";
  const handStep = shown ? `hand: ${move(a.hand)}${err ? ` ± ${err}` : ""}`
    : err ? `hand: within ± ${err}, can't tell` : "hand: can't tell";
  return {
    title: `End ${row.end} · Rock ${row.number}`,
    sub: `${row.game} · ${row.typeName}, ${row.turnName}`,
    sentence,
    three: [
      { key: "slide", label: "Slide", value: broomWords(n.slide_m, turn), sub: yours ? "where you aimed" : "where they aimed" },
      { key: "release", label: "Release", value: broomWords(n.release_m, turn), sub: handSub },
      { key: "final", label: "Final", value: broomWords(n.miss_m, turn), sub: `curl ${move(a.curl)}` },
    ],
    steps: [
      { key: "slide", label: "Slide", words: `aimed ${fig(n.slide_m, turn)}` },
      { key: "release", label: "Set", words: handStep },
      { key: "final", label: "After release", words: `curl: ${move(a.curl)}` },
    ],
    faintSet: !shown,
    amounts: a,
  };
}

/* "in-turn draws & guards": a shotGroups group, as the rock view names it. */
export function groupNoun(group) {
  const plural = SHOT_GROUPS.find(g => g[0] === group.group)?.[2] ?? "rocks";
  return `${group.turnName ?? "turn not known"} ${plural.toLowerCase()}`;
}

const KEYS = { final: "miss_m", release: "release_m", slide: "slide_m" };

/* Where `row`'s `which` line ("final", "release" or "slide") sits among its
 * group's (`drawn`, the group's rows in its frame): the median and the sample
 * standard deviation in metres, how many read wider, and the line that says so. */
export function turnSpread(drawn, row, which, { yours = true, noun = "rocks" } = {}) {
  const k = KEYS[which];
  const turn = row.turn;
  const vs = drawn.map(r => r.nums?.[k]).filter(num).map(v => narrowOf(v, turn));
  const n = vs.length;
  if (n < 3) return { n, median_m: null, sd_m: null, wider: null, words: "Too few rocks with this line to show a spread." };
  const mid = median(vs);
  const mean = vs.reduce((s, v) => s + v, 0) / n;
  const sd = Math.sqrt(vs.reduce((s, v) => s + (v - mean) ** 2, 0) / (n - 1));
  const mine = shownIn(row.nums[k], turn);
  const wider = vs.filter(v => (Math.abs(v) <= ON_M ? 0 : signedInches(v)) < mine).length;
  // Back to + right for broomWords, which says the side by the turn.
  const words = `${yours ? "Your" : "Their"} ${which} line on ${noun} sits ${fig(narrowOf(mid, turn), turn)} in the middle, `
    + `two-thirds within ± ${feetInches(sd)}. This rock's: ${fig(row.nums[k], turn)}. `
    + `${wider} of ${yours ? "your" : "their"} ${n} were wider.`;
  return { n, median_m: narrowOf(mid, turn), sd_m: sd, wider, words };
}

/* The key `d` (±1) on from `key` in `keys`, round from the last to the first. */
export function stepKey(keys, key, d) {
  const i = keys.indexOf(key);
  return keys[((i < 0 ? 0 : i + d) % keys.length + keys.length) % keys.length];
}

/* The group a drawable rock `key` is in, or null when it is in none. */
export function findRock(groups, key) {
  for (const g of groups || []) {
    if (g.rows.some(r => r.key === key && drawable(r))) return { groupId: g.id, key };
  }
  return null;
}

/* Whether the dot chart can put this rock on its row: it needs a hog-to-hog time. */
export const onScatter = row => Number.isFinite(row?.nums?.split_s);

export const rockHash = key => `#rock=${encodeURIComponent(key)}`;

export function rockFromHash(hash) {
  const m = /^#rock=(.+)$/.exec(hash || "");
  try { return m ? decodeURIComponent(m[1]) : null; } catch { return null; }   // a hand-mangled address
}

/* A finger's move as a step through the rocks: 1 for the next (a swipe to
 * the left), -1 for the one before, 0 for anything not plainly sideways. */
export function sideSwipe(dx, dy) {
  if (Math.abs(dx) <= 50 || Math.abs(dx) <= 2 * Math.abs(dy)) return 0;
  return dx < 0 ? 1 : -1;
}

/* ---------- shapes ---------- */

// Fixed viewBoxes: the drawings fill their boxes and never size them.
export const ICE = { w: 358, h: 300 };
export const STEPS = { w: 358, h: 220 };

// The far hog line, metres past the throwing tee: fixed on the sheet,
// wherever the skip holds the broom.
const FAR_HOG_PAST = TEE_Y - HOG_PAST;
// A Step by step label's width per character at 11.5 px, a little over what
// Chrome measures (5.25), so the estimate errs toward room to spare.
const CHAR_PX = 5.6;
const r1 = v => +v.toFixed(1);

/* The rock from above, as the thrower sees it from the hack: hack at the
 * foot, the broom at the top, across stretched so the three lines show apart.
 * Shapes in the box's pixels, + right. */
export function iceGeometry(row, box = ICE) {
  const { w, h } = box;
  const L = row.lines, top = 50, bottom = h - 14, A0 = -3.8, A1 = L.broomYp;
  const keys = ["slide", "release", "final"].filter(k => L[k]);
  const pts = row.path?.pts || [];
  const reach = Math.max(12 * IN, ...keys.flatMap(k => [Math.abs(L[k].from.dx), Math.abs(L[k].to.dx)]),
                         ...pts.map(p => Math.abs(p.dx)));
  const kAlong = (bottom - top) / (A1 - A0), kAcross = (w / 2 - 18) / reach;
  const cx = w / 2;
  const X = dx => r1(cx + Math.max(-(w / 2 - 6), Math.min(w / 2 - 6, dx * kAcross)));
  const Y = yp => r1(bottom - (yp - A0) * kAlong);
  const stretch = Math.round(kAcross / kAlong);
  const lines = keys.map(k => ({ key: k, x1: X(L[k].from.dx), y1: Y(L[k].from.yp), x2: X(L[k].to.dx), y2: Y(L[k].to.yp) }));
  const ends = [...lines.map(l => ({ key: l.key, text: l.key, x: l.x2 })), { key: "broom", text: "broom", x: cx }]
    .sort((a, b) => a.x - b.x);
  for (let i = 1; i < ends.length; i++) if (ends[i].x - ends[i - 1].x < 46) ends[i].x = ends[i - 1].x + 46;
  const back = Math.max(0, ends[ends.length - 1].x - (w - 24));
  const on = Math.max(0, 24 - (ends[0].x - back));
  const path = pts.length >= 2 ? pts.map(p => `${X(p.dx)},${Y(p.yp)}`).join(" ") : null;
  return {
    stretch,
    rungs: [[HACK_PAST, "hack"], [0, "tee"], [HOG_PAST, "hog"], [FAR_HOG_PAST, "far hog"]].map(([yp, label]) => ({ label, y: Y(yp) })),
    aim: { x1: cx, y1: Y(HACK_PAST), x2: cx, y2: Y(A1) },
    broom: { x: cx, y: Y(A1) },
    path,
    lines,
    release: L.release && !L.release.estimated ? { x: X(L.release.from.dx), y: Y(L.release.from.yp) } : null,
    labels: ends.map(e => ({ key: e.key, text: e.text, x: r1(e.x - back + on), y: r1(Y(A1) - 12) })),
    sides: sideNames(row.turn),
    caption: `From above, as you see it from the hack: hack at the foot, broom at the top. Across is stretched ${stretch}×`
      + (path ? " so the lines show apart. Grey is the rock's tracked path." : " so the lines show apart."),
  };
}

/* The miss added up, down the page: the slide from the broom, the set (what
 * the hand did) from the slide line to the release line, then what happened
 * after the release. Thrower's frame, + right. */
export function stepsGeometry(row, box = STEPS) {
  const { w, h } = box;
  const n = row.nums, words = rockWords(row);
  // The figures as the words say them (whole inches, 0 on the broom), back in
  // metres + right, so a bar labelled "on the broom" ends on the broom.
  const shown = k => narrowOf(words.amounts[k] * IN, row.turn);
  const sl = shown("sl"), rl = shown("rl"), fi = shown("fi");
  const L0 = 14, R0 = 14, axisY = h - 34;
  const vals = [0, sl, rl, fi];
  const lo = Math.min(-12 * IN, ...vals) - 4 * IN, hi = Math.max(12 * IN, ...vals) + 4 * IN;
  const X = v => r1(L0 + (v - lo) / (hi - lo) * (w - L0 - R0));
  const ticks = [];
  for (let t = Math.ceil(lo / (6 * IN)); t * 6 * IN <= hi; t++) {
    ticks.push({ x: X(t * 6 * IN), label: t === 0 ? "broom" : t % 2 === 0 ? `${Math.abs(t) / 2} ft` : "" });
  }
  const gap = (axisY - 56) / 2;
  const chain = [[0, sl], [sl, rl], [rl, fi]];
  const bars = words.steps.map((s, i) => {
    const [a, b] = chain[i], end = X(b), x1 = Math.min(X(a), end), x2 = Math.max(X(a), end);
    // The words go beside the bar on whichever side they fit, by an estimate of
    // their width; where neither does, on the roomier side, kept inside.
    const tw = Math.max(s.label.length, s.words.length) * CHAR_PX;
    const fitsRight = x2 + 10 + tw <= w, fitsLeft = x1 - 10 - tw >= 0;
    const start = end < w / 2 ? fitsRight || !fitsLeft && w - x2 >= x1 : !(fitsLeft || !fitsRight && x1 >= w - x2);
    const tx = start ? r1(Math.min(x2 + 10, w - tw)) : r1(Math.max(x1 - 10, tw));
    return { key: s.key, x1, x2, width: r1(Math.max(3, x2 - x1)), y: 40 + i * gap, end, faint: i === 1 && words.faintSet,
             label: s.label, words: s.words, anchor: start ? "start" : "end", tx };
  });
  const se = num(n.set_se_m) ? 2 * n.set_se_m : null;
  return {
    ticks, bars, axisY,
    band: se == null ? null : { x1: X(rl - se), x2: X(rl + se), y: bars[1].y },
    sides: sideNames(row.turn),
  };
}

/* The Lines button's picture: the three lines' points at the broom, at 0.55 px
 * an inch either side of a broom tick, in the thrower's frame. */
export function lineGlyph(row) {
  const w = 46, c = 23;
  const at = v => r1(Math.max(4, Math.min(42, c + v / IN * 0.55)));
  const dots = [["slide", row.nums.slide_m], ["release", row.nums.release_m], ["final", row.nums.miss_m]]
    .map(([key, v]) => ({ key, x: at(v) }));
  const xs = dots.map(d => d.x);
  return { w, h: 14, c, x1: Math.min(...xs), x2: Math.max(...xs), dots };
}
