/* The Practice shots report's arithmetic and words: throws grouped by turn,
 * each group's slide and release lines at the broom as a spread, and the
 * summary strip in the practice card's wording. Pure functions of the throw
 * records the API serves, so the page and its tests agree on every word. */

import { HACK_Y, HOG_Y, median, ON_M } from "./line.mjs";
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

/* The middle half of a spread: 'half 4"–9" wide' within one side ('half 4"
 * wide' when both ends round to one figure), else
 * 'half 3" narrow to 5" wide', an end at the broom reading "the broom". */
export function halfWords(sp, sides) {
  if (!sp) return DASH;
  const near = v => Math.abs(v) <= ON_M;
  const end = v => (near(v) ? "the broom" : `${whole(v)}" ${sideWord(v, sides)}`);
  const { lo, hi } = sp;
  if (!near(lo) && !near(hi) && (lo > 0) === (hi > 0)) {
    const [a, b] = [lo, hi].sort((x, y) => Math.abs(x) - Math.abs(y));
    if (whole(a) === whole(b)) return `half ${whole(a)}" ${sideWord(hi, sides)}`;
    return `half ${whole(a)}"–${whole(b)}" ${sideWord(hi, sides)}`;
  }
  if (near(lo) && near(hi)) return "half on the broom";
  return `half ${end(lo)} to ${end(hi)}`;
}

/* The listed sessions whose rows need the time of day beside the day: those
 * that share their local day with another listed session, since a row's
 * number restarts in each session. Returns their ids. */
export function sessionsNeedingTime(sessions) {
  const day = s => {
    const d = new Date(s.started_at);
    return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
  };
  const count = new Map();
  for (const s of sessions ?? []) count.set(day(s), (count.get(day(s)) ?? 0) + 1);
  return (sessions ?? []).filter(s => count.get(day(s)) > 1).map(s => s.id);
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

/* Chart C: a group's throws as lines on the ice, one panel for the slide and
 * one for the release. Depth is normalised per throw (the hack at the bottom
 * of the box, that throw's broom at the top) and across is the miss at the
 * broom, stretched so ``reachIn`` inches fills half the panel. */
export const SPREADBOX = { w: 156, h: 440, pad: 6, top: 30, bottom: 420, reachIn: 18 };
export const RELEASE_Y_TYPICAL = HOG_Y + 1.8;
const FAR_HOG_Y = 6.401;
const TICK_IN = 12;

const r1 = v => Math.round(v * 10) / 10;

/* The panel for one kind of line, "slide" or "release". ``lines`` are the
 * throws' own lines, ``leads`` the faint slide segments up to each release
 * point, ``median`` the same construction from the medians. ``missing``
 * counts the throws with no line of the kind. */
export function spreadPanel(throws, kind, box = SPREADBOX) {
  const { w, h, pad, top, bottom, reachIn } = box;
  const cx = w / 2;
  const reachM = reachIn * 0.0254;
  const k = (w / 2 - pad) / reachM;
  const px = v => cx + Math.max(-reachM, Math.min(reachM, v)) * k;
  const depth = f => bottom - f * (bottom - top);
  const frac = (y, broomY) => (HACK_Y - y) / (HACK_Y - broomY);

  const drawn = [];
  let missing = 0;
  (throws ?? []).forEach((t, i) => {
    const across = acrossAt(kind === "slide" ? t.line?.slide : t.line?.release_line);
    if (across == null) { missing++; return; }
    const y = t.line?.release?.[1];
    drawn.push({
      key: `${t.session_id ?? ""}/${t.id ?? i}`, across, slide: acrossAt(t.line?.slide),
      broomY: isNum(t.broom?.y) ? t.broom.y : 0,
      yRel: isNum(y) ? y : RELEASE_Y_TYPICAL,
    });
  });

  const lines = [], leads = [];
  for (const d of drawn) {
    const clipped = Math.abs(d.across) > reachM;
    if (kind === "slide") {
      lines.push({ key: d.key, x1: cx, y1: bottom, x2: r1(px(d.across)), y2: top, clipped });
      continue;
    }
    const f = frac(d.yRel, d.broomY);
    const x1 = d.slide == null ? cx : cx + Math.max(-reachM, Math.min(reachM, d.slide)) * k * f;
    const y1 = depth(f);
    lines.push({ key: d.key, x1: r1(x1), y1: r1(y1), x2: r1(px(d.across)), y2: top, clipped });
    if (d.slide != null) leads.push({ key: d.key, x1: cx, y1: bottom, x2: r1(x1), y2: r1(y1) });
  }

  const half = spread(drawn.map(d => d.across));
  const broomY = drawn.length ? median(drawn.map(d => d.broomY)) : 0;
  let med = null;
  if (half) {
    if (kind === "slide") {
      med = { x1: cx, y1: bottom, x2: r1(px(half.median)), y2: top };
    } else {
      const slideMed = spread(drawn.map(d => d.slide))?.median;
      const f = frac(median(drawn.map(d => d.yRel)), broomY);
      const x1 = slideMed == null ? cx : cx + Math.max(-reachM, Math.min(reachM, slideMed)) * k * f;
      med = { x1: r1(x1), y1: r1(depth(f)), x2: r1(px(half.median)), y2: top };
    }
  }

  const tick = sign => ({ x: r1(cx + sign * TICK_IN * 0.0254 * k), label: `${TICK_IN}"` });
  return {
    kind, w, h, cx, lines, leads, median: med,
    hogs: [HOG_Y, FAR_HOG_Y].map(y => r1(depth(frac(y, broomY)))),
    ticks: [tick(-1), tick(1)],
    stretch: Math.round(k / ((bottom - top) / (HACK_Y - broomY))),
    missing, half,
  };
}
