// The hit simulator page's pure logic: editing the set-up, when to say a throw isn't
// checked against real hits, how close the check says the simulation gets, and the set-up
// a game's hand-over (tryshot.mjs) opens the page on.
//
// Sheet frame as in hitsim.mjs: metres, origin at the tee, +y up-sheet toward the
// thrower, +x the thrower's right facing down-sheet. Stones are {id, color, x, y}.
import { LIMIT, R } from "./constants.mjs";
import { onSheet } from "./house.mjs";
import { outOfPlay } from "./hitsim.mjs";
import { lineXFrom } from "./hitsim-draw.mjs";
import { SPEED_Y, headingAt, spinAt } from "./hitsim-throw.mjs";
import { LINE_NOTE, SPLIT_NOTES, TRY_NOTES, leftHandedNote } from "./tryshot.mjs";

// Where the check on real hits stops (Ruling R22): its hits all make contact below the speed
// zone's edge, since a hit's measured start needs track speeds there (scripts/hitsim/check.md
// gives the y-range it covered).
export const CHECKED_Y = SPEED_Y;
export const GUARD_NOTE = "Hits this far up the house aren't checked against real ones yet.";
const NOT_CHECKED = "Not yet checked against real hits.";

// ---- The rock slider (spec 2026-12-02): the strike point as a signed rock value ----
// A hit's strike point is `impactAngle` (atan2 from the target's centre to where they touch). The
// slider says it the way players do: how much of the target the thrown stone covers, and on which
// side. Its value runs -AIM_MAX..AIM_MAX: 100 - |value| is the rock %, a negative value strikes the
// target's left side and a positive one its right (as the thrower sees it, and as the page draws
// it), 0 a full hit. `line` is {split, turn, rpm}, which sets the direction the stone comes in on.
export const AIM_MAX = 99;

// The direction (radians, sheet frame) the thrown stone travels at contact: planThrow's.
export function lineAngle({ split, turn, rpm }, P) {
  const h = headingAt(split, spinAt(turn, rpm, P), P);
  return Math.atan2(-Math.cos(h), Math.sin(h));
}

// The strike point as {value, pct, side}, side "left", "right" or null for a full hit; null on the
// target's far side, which the thrown stone can't reach. The cut c is planThrow's, so pct is its
// rockCovered to the whole %.
export function aimOf({ impactAngle, ...line }, P) {
  let c = impactAngle - Math.PI - lineAngle(line, P);
  c = Math.atan2(Math.sin(c), Math.cos(c));
  if (Math.cos(c) <= 0) return null;
  const k = Math.round(100 * Math.abs(Math.sin(c)));
  const value = c > 0 ? -k : k;
  return { value, pct: 100 - k, side: value < 0 ? "left" : value > 0 ? "right" : null };
}

// The strike point for a slider value, along this line.
export function impactFor(value, line, P) {
  return lineAngle(line, P) + Math.PI - Math.sign(value) * Math.asin(Math.min(1, Math.abs(value) / 100));
}

// The strike point after the line changes from `from` to `to` (a new weight, turn or spin): it
// turns with the line, so the rock % and side stay (the user's slider doesn't move on its own).
export function keepCut(impactAngle, from, to, P) {
  return impactAngle + lineAngle(to, P) - lineAngle(from, P);
}

// Named weights beside the split slider, heaviest first: the user's hog-to-hog times (12/01).
export const WEIGHT_MARKS = [
  { name: "Peel", split: 7.5 }, { name: "Firm", split: 8.5 }, { name: "Normal", split: 9.5 },
  { name: "Control", split: 10.5 }, { name: "Board", split: 11.5 }, { name: "Hack", split: 12.5 },
];

// Where a stone may be put: the viewer's LIMIT, but out to a stone's width short of the
// hog line (HOGGED_Y_M), so guards can be placed and hit, and no further back than the last
// spot still in play (hitsim.mjs outOfPlay: y < -1.971 is out), so a nudge can't push a stone
// out of play. Across, LIMIT.x is already the side lines' edge of play (2.233).
const PLACE = { ...LIMIT, yLo: -1.971, yHi: 6.259 };
// A drop here is a drag off the sheet: off the drawn sheet, or out of play.
const off = p => !onSheet(p) || outOfPlay(p);
const D = 2 * R.stone;
const PASSES = 20;
const MOVED_M = 0.01;

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

// (x, y) clamped and nudged clear of every stone in `others`, each overlap pushed out to
// touching along the line of centres; null if no clear spot turns up.
function clearSpot(others, x, y) {
  x = clamp(x, -PLACE.x, PLACE.x); y = clamp(y, PLACE.yLo, PLACE.yHi);
  for (let pass = 0; pass < PASSES; pass++) {
    let nudged = false;
    for (const o of others) {
      const dx = x - o.x, dy = y - o.y, d = Math.hypot(dx, dy);
      if (d >= D - 1e-9) continue;
      // Dropped dead on top: no line of centres, so out along the sheet's x axis.
      const nx = d > 0 ? dx / d : 1, ny = d > 0 ? dy / d : 0;
      x = clamp(o.x + nx * D, -PLACE.x, PLACE.x); y = clamp(o.y + ny * D, PLACE.yLo, PLACE.yHi);
      nudged = true;
    }
    if (!nudged) return { x, y };
  }
  return null;
}

const nextId = stones =>
  `s${1 + stones.reduce((m, s) => Math.max(m, +(/^s(\d+)$/.exec(s.id)?.[1] ?? 0)), 0)}`;

// The set-up after one edit; `stones` is never mutated. action is one of
// {add: true, color, x, y}, {move: true, id, x, y}, {remove: true, id} or {clear: true}.
// A stone dropped off the sheet or out of play is removed (moved) or not added; one dropped
// over another is nudged out to touching; if it can't be placed in play, nothing changes.
export function editHouse(stones, action) {
  if (action.clear) return [];
  if (action.remove) return stones.filter(s => s.id !== action.id);
  if (action.add) {
    if (off(action)) return stones;
    const p = clearSpot(stones, action.x, action.y);
    return p ? [...stones, { id: nextId(stones), color: action.color, ...p }] : stones;
  }
  if (action.move) {
    if (off(action)) return stones.filter(s => s.id !== action.id);
    const p = clearSpot(stones.filter(s => s.id !== action.id), action.x, action.y);
    return p ? stones.map(s => (s.id === action.id ? { ...s, ...p } : s)) : stones;
  }
  return stones;
}

// Whether a throw reaches past where hits have been checked against real ones: its
// target, its contact, or any stone it moved more than 1 cm started or finished above
// CHECKED_Y. `plan` is planThrow's, `result` throwAndRun's (null before the throw: then
// only the target and the contact), `before` the set-up.
export function needsNote(plan, result, before) {
  if (!plan || plan.invalid) return false;
  const s = plan.shooter;
  // planThrow's cut is the angle from the shooter's heading to the line of centres. The
  // shooter's centre at contact and the target's; the point where they touch is between.
  const a = Math.atan2(s.vy, s.vx) + plan.cut;
  const ys = [s.y, s.y + 2 * R.stone * Math.sin(a)];
  if (result) {
    const end = new Map([...result.final, ...result.removed].map(e => [e.id, e]));
    for (const b of [...before, s]) {
      const e = end.get(b.id);
      if (e && Math.hypot(e.x - b.x, e.y - b.y) > MOVED_M) ys.push(b.y, e.y);
    }
  }
  return ys.some(y => y > CHECKED_Y);
}

// The check's numbers as one plain sentence (Ruling R23): how far from the real finish a stone
// that really stayed in play ends up. Stones that left play, really and in the simulation, score
// 0 in the check's pooled headline, which would flatter this sentence.
export function accuracyNote(P) {
  const c = P.check;
  if (!c?.inPlay) return NOT_CHECKED;
  const cm = m => Math.round(m * 100);
  const caveat = c.beatsBaselines ? "" : " (no better than a textbook collision yet)";
  const hits = `Checked on ${c.n.toLocaleString("en-US")} real hits near the tee${caveat}: a stone that stays `
    + `in play typically finishes within ${cm(c.inPlay.median_m)} cm of where the real one did `
    + `(9 in 10 within ${cm(c.inPlay.p90_m)} cm).`;
  if (!c.draws) return hits;
  return `${hits} Draws: an untouched draw typically stops within ${cm(c.draws.median_m)} cm of where the real one `
    + `did (9 in 10 within ${cm(c.draws.p90_m)} cm).`;
}

// ---- Opened from a game: the hand-over state (tryshot.mjs decodeTry) as the page's set-up ----

export const LEFT_OUT_NOTE = "A stone outside the area that can be set up was left out.";
const TARGET_LEFT_OUT_NOTE = "The stone this rock hit was left out: shown as a draw.";
const FULL = Math.PI / 2;        // the page's default impact point: a full hit
// The weight a hand-over with no split opens at (the user, 12/01): a draw at Hack, a hit at Normal.
const NO_SPLIT = {
  draw: WEIGHT_MARKS.find(m => m.name === "Hack").split,
  hit: WEIGHT_MARKS.find(m => m.name === "Normal").split,
};
// A played stone editHouse would move further than this to set it up is left out rather than
// shown somewhere it wasn't. Under it, frozen stones read up to 15 cm inside 2R stay, the later
// one nudged out to touching: of the stones a 5 cm limit left out on real rocks, 235 of 291 were
// one of a frozen pair read a few cm too close.
const NUDGE_OK_M = 0.15;
// What a hand-over may ask for, since it is a link anyone can be sent: the engine's step counts
// grow with the distances the weight map gives, and a split near 0 puts its rest billions of
// metres away, which froze the page. A split outside SPLITS is taken as not recorded; rpm and
// lineX are clamped; a `through` point off the sheet (|x| > LINE_X) is taken as no line; of
// `house` and `after`, rows past MAX_ROWS are dropped.
const SPLITS = [5, 25];
const RPMS = [0, 30];
const LINE_X = 2.4;
const MAX_ROWS = 16;
const LABEL_MAX = 80;            // characters of the back link's label
const SPLIT_NOTE_SET = new Set(Object.values(SPLIT_NOTES));
const PLAYED = new Set(["in-turn", "out-turn"]);

const num = v => typeof v === "number" && Number.isFinite(v);
const colourOf = c => ({ r: "red", y: "yellow" })[c] ?? null;
const rowStone = row => (Array.isArray(row) && colourOf(row[0]) && num(row[1]) && num(row[2])
  ? { color: colourOf(row[0]), x: row[1], y: row[2] } : null);

// The hand-over travels in a link anyone can be sent, so its back link must stay on this site: a
// path here, or an http(s) address on `origin`. Anything else (another site, "//host",
// "javascript:", a control character a browser would strip) is dropped.
function backLink(from, origin) {
  const url = from?.url;
  if (typeof url !== "string" || /[\u0000-\u001f\u007f\\]/.test(url)) return null;
  let ok = url.startsWith("/") && !url.startsWith("//");
  if (!ok && origin) {
    try {
      const u = new URL(url);
      ok = (u.protocol === "https:" || u.protocol === "http:") && u.origin === origin;
    } catch { ok = false; }
  }
  if (!ok) return null;
  // Capped by code point, so a long label is never cut through a character.
  return { url, label: typeof from.label === "string" ? [...from.label].slice(0, LABEL_MAX).join("") : "" };
}

// "The shot as played: red, 12.5 s, in-turn 11 rpm.", leaving out what wasn't recorded. The turn
// is the game page's name for it (`played`, from the thrower's hack) when there is one, else the
// right-hander's.
export function asPlayedLine(shot) {
  const parts = [shot?.color === "yellow" ? "yellow" : "red"];
  if (num(shot?.split)) parts.push(`${shot.split.toFixed(1)} s`);
  const turn = PLAYED.has(shot?.played) ? shot.played
    : shot?.turn === "in" || shot?.turn === "out" ? `${shot.turn}-turn` : null;
  const rpm = num(shot?.rpm) ? `${Math.round(shot.rpm)} rpm` : null;
  if (turn || rpm) parts.push([turn, rpm].filter(Boolean).join(" "));
  return `The shot as played: ${parts.join(", ")}.`;
}

// The page's set-up for a hand-over `state`: the house added stone by stone through editHouse
// (one it refuses, or would move more than NUDGE_OK_M, is left out, with LEFT_OUT_NOTE once), the
// shot (a hit on a stone left out becomes a draw on the shot's line), and what is shown beside
// it: the real "after" house as ghosts, the back link (kept only on this site, see backLink;
// `origin` is the page's), the as-played line and the notes. Unrecorded turn and rpm are the
// page's defaults, in-turn and 10 rpm; an unrecorded split is NO_SPLIT for the mode the page
// opens in, with the note for it. The link can be crafted, so what it asks for is bounded
// (SPLITS, RPMS, LINE_X, MAX_ROWS) and only the notes tryshot.mjs writes are shown.
export function setupFromTry(state, P, origin = null) {
  const shot = state?.shot ?? {};
  const notes = [];
  const note = n => { if (!notes.includes(n)) notes.push(n); };
  // A split note is the page's to add, for the mode it opens in (below).
  (Array.isArray(state?.notes) ? state.notes : []).filter(n => TRY_NOTES.has(n) && !SPLIT_NOTE_SET.has(n))
    .forEach(note);
  let stones = [];
  const idAt = new Map();          // index in state.house -> the id of the stone set up from it
  const house = Array.isArray(state?.house) ? state.house : [];
  let leftOut = house.length > MAX_ROWS;
  house.slice(0, MAX_ROWS).forEach((row, i) => {
    const s = rowStone(row);
    if (!s) { leftOut = true; return; }
    const next = editHouse(stones, { add: true, ...s });
    const added = next.length > stones.length ? next[next.length - 1] : null;
    if (!added || Math.hypot(added.x - s.x, added.y - s.y) > NUDGE_OK_M) { leftOut = true; return; }
    stones = next;
    idAt.set(i, added.id);
  });
  if (leftOut) note(LEFT_OUT_NOTE);

  let mode = "draw", targetId = null, impactAngle = FULL;
  if (shot.kind === "hit") {
    if (idAt.has(shot.target)) {
      mode = "hit";
      targetId = idAt.get(shot.target);
      if (num(shot.impact)) impactAngle = shot.impact;
    } else if (Number.isInteger(shot.target) && shot.target >= 0 && shot.target < house.length) {
      note(TARGET_LEFT_OUT_NOTE);
    }
  }

  const color = shot.color === "yellow" ? "yellow" : "red";
  const splitOk = num(shot.split) && shot.split >= SPLITS[0] && shot.split <= SPLITS[1];
  if (!splitOk) note(SPLIT_NOTES[mode]);
  const split = splitOk ? shot.split : NO_SPLIT[mode];
  const turn = shot.turn === "out" ? "out" : "in";
  const rpm = num(shot.rpm) ? clamp(shot.rpm, RPMS[0], RPMS[1]) : 10;
  // A left-hander's rock: the game page names its turn from the hack and the buttons here are a
  // right-hander's, so it is set as the right-hander's turn that curls the same way.
  const rightHanded = shot.turn === "in" || shot.turn === "out" ? `${shot.turn}-turn` : null;
  if (PLAYED.has(shot.played) && rightHanded && shot.played !== rightHanded) note(leftHandedNote(turn));

  let lineX = 0;
  if (num(shot.lineX)) lineX = shot.lineX;
  else if (Array.isArray(shot.through) && num(shot.through[0]) && num(shot.through[1])) {
    const [x, y] = shot.through;
    if (Math.abs(x) > LINE_X) note(LINE_NOTE);
    else lineX = lineXFrom({ x, y }, split, turn, rpm, P) ?? x;
  }
  lineX = clamp(lineX, -LINE_X, LINE_X);

  const ghosts = (Array.isArray(state?.after) ? state.after : []).slice(0, MAX_ROWS).map(rowStone).filter(Boolean);
  // As played, saying only what the page took as recorded.
  const asPlayed = asPlayedLine({ ...shot, split: splitOk ? split : null, rpm: num(shot.rpm) ? rpm : null });
  return {
    stones, color, split, turn, rpm, mode, targetId, impactAngle, lineX, ghosts,
    from: backLink(state?.from, origin), asPlayed, notes,
  };
}
