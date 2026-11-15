/* The Practice shots report's arithmetic and words: throws grouped by turn,
 * each group's slide and release lines at the broom as a spread, and the
 * summary strip in the practice card's wording. Pure functions of the throw
 * records the API serves, so the page and its tests agree on every word. */

import { median, ON_M } from "./line.mjs";
import { setParts, turnText } from "./practice.mjs";

const IN_PER_M = 1 / 0.0254;
const GROUPS = [
  { id: "in-turn", label: "In-turn", sides: "turn" },
  { id: "out-turn", label: "Out-turn", sides: "turn" },
  { id: "unknown", label: "Turn not known", sides: "hand" },
];
const DASH = "–";

const isNum = v => typeof v === "number" && Number.isFinite(v);

/* Metres across the broom at the broom: + wide / - narrow when the figure
 * says which, else + right. null when it was not fitted or is not shown. */
export function acrossAt(aim) {
  if (!aim?.shown || !aim.at_broom || !isNum(aim.at_broom.miss_m)) return null;
  const m = aim.at_broom.miss_m;
  if (aim.side === "wide") return Math.abs(m);
  if (aim.side === "narrow") return -Math.abs(m);
  return m;
}

/* In-turn, out-turn, and the throws whose turn was not read, in that order,
 * empty groups left out. "unknown" is worded left/right by hand. */
export function turnGroups(throws) {
  const by = { "in-turn": [], "out-turn": [], unknown: [] };
  for (const t of throws ?? []) {
    const turn = turnText(t.curl, t.hand);
    by[turn === "In" ? "in-turn" : turn === "Out" ? "out-turn" : "unknown"].push(t);
  }
  return GROUPS.map(g => ({ ...g, throws: by[g.id] })).filter(g => g.throws.length);
}

/* The p-quantile of sorted values, linear between ranks at p * (n - 1). */
function quantile(sorted, p) {
  const r = p * (sorted.length - 1), i = Math.floor(r);
  return i + 1 < sorted.length ? sorted[i] + (r - i) * (sorted[i + 1] - sorted[i]) : sorted[i];
}

/* The median and the middle half of the values: { median, lo, hi } with the
 * quartiles as lo and hi. Nulls (throws without the figure) are left out. */
export function spread(values) {
  const s = (values ?? []).filter(isNum).sort((a, b) => a - b);
  if (!s.length) return null;
  return { median: median(s), lo: quantile(s, 0.25), hi: quantile(s, 0.75) };
}

/* The median with the whole range: { median, lo: min, hi: max }. */
function range(values) {
  const s = (values ?? []).filter(isNum).sort((a, b) => a - b);
  return s.length ? { median: median(s), lo: s[0], hi: s[s.length - 1] } : null;
}

/* One group's figures. Slide and release are spreads across the broom; a
 * throw without a figure of a kind is left out of it, and a part no throw
 * has is null. ``noSlide`` counts the throws with no slide figure. */
export function groupSummary(throws) {
  const ts = throws ?? [];
  const slide = ts.map(t => acrossAt(t.line?.slide));
  const rpms = ts.map(t => t.spin?.rpm).filter(isNum);
  return {
    count: ts.length,
    weight: range(ts.map(t => t.split_s)),
    slide: spread(slide),
    release: spread(ts.map(t => acrossAt(t.line?.release_line))),
    set: range(ts.map(t => (t.line?.set?.shown ? t.line.set.m : null))),
    rpm: rpms.length ? median(rpms) : null,
    noSlide: slide.filter(v => v == null).length,
  };
}

const whole = v => String(Math.round(Math.abs(v) * IN_PER_M));
const sideWord = (v, sides) => (sides === "turn" ? (v > 0 ? "wide" : "narrow") : (v > 0 ? "right" : "left"));

/* A position across the broom: "On the broom" or '6" wide' (right/left by hand). */
function acrossWords(v, sides) {
  if (!isNum(v)) return DASH;
  return Math.abs(v) <= ON_M ? "On the broom" : `${whole(v)}" ${sideWord(v, sides)}`;
}

/* The middle half of a spread: 'half 4"–9" wide' within one side, else
 * 'half 3" narrow to 5" wide', an end at the broom reading "the broom". */
export function halfWords(sp, sides) {
  if (!sp) return DASH;
  const near = v => Math.abs(v) <= ON_M;
  const end = v => (near(v) ? "the broom" : `${whole(v)}" ${sideWord(v, sides)}`);
  const { lo, hi } = sp;
  if (!near(lo) && !near(hi) && (lo > 0) === (hi > 0)) {
    const [a, b] = [lo, hi].sort((x, y) => Math.abs(x) - Math.abs(y));
    return `half ${whole(a)}"–${whole(b)}" ${sideWord(hi, sides)}`;
  }
  if (near(lo) && near(hi)) return "half on the broom";
  return `half ${end(lo)} to ${end(hi)}`;
}

/* The summary strip's words for one group. */
export function summaryWords(sum, sides) {
  const w = sum.weight;
  return {
    count: `${sum.count} ${sum.count === 1 ? "throw" : "throws"}`,
    weight: !w ? DASH
      : `${w.median.toFixed(1)} s${w.lo.toFixed(1) === w.hi.toFixed(1) ? "" : ` (${w.lo.toFixed(1)}–${w.hi.toFixed(1)})`}`,
    slide: acrossWords(sum.slide?.median, sides),
    release: acrossWords(sum.release?.median, sides),
    set: sum.set ? setParts(sum.set.median, sides === "turn" ? "right" : null).value : DASH,
    rotation: isNum(sum.rpm) ? `${Math.round(sum.rpm)} rpm` : DASH,
  };
}
