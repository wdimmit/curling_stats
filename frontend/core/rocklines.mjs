/* One rock's three lines on My shots: the slide, the release and the final,
 * each read where it reaches the skip's broom (game/aimlines.py), in words and
 * in shapes. Spec: docs/superpowers/specs/2026-12-04-rock-lines-design.md.
 *
 * Rows are playerRocks' (core/myshots.mjs): `nums` in metres + to the
 * thrower's right, `lines` in aimFrame's frame. The words say narrow and wide
 * by the rock's own turn, so a row mirrored into its group's frame reads the
 * same. Every amount is worked out from the rounded figures as shown, so a
 * screenshot adds up. */
import { ON_M, broomWords, feetInches, median, narrowOf } from "./line.mjs";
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
const shownIn = (v, turn) => (Math.abs(v) <= ON_M ? 0 : Math.round(narrowOf(v, turn) / IN));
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
    ...(shown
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
  const wider = vs.filter(v => (Math.abs(v) <= ON_M ? 0 : Math.round(v / IN)) < mine).length;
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

export const rockHash = key => `#rock=${encodeURIComponent(key)}`;

export function rockFromHash(hash) {
  const m = /^#rock=(.+)$/.exec(hash || "");
  return m ? decodeURIComponent(m[1]) : null;
}

/* A finger's move as a step through the rocks: 1 for the next (a swipe to
 * the left), -1 for the one before, 0 for anything not plainly sideways. */
export function sideSwipe(dx, dy) {
  if (Math.abs(dx) <= 50 || Math.abs(dx) <= 2 * Math.abs(dy)) return 0;
  return dx < 0 ? 1 : -1;
}
