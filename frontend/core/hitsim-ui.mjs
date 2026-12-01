// The hit simulator page's pure logic: editing the set-up, when to say a throw isn't
// checked against real hits, and how close the check says the simulation gets.
//
// Sheet frame as in hitsim.mjs: metres, origin at the tee, +y up-sheet toward the
// thrower, +x the thrower's right facing down-sheet. Stones are {id, color, x, y}.
import { LIMIT, R } from "./constants.mjs";
import { onSheet } from "./house.mjs";
import { outOfPlay } from "./hitsim.mjs";
import { SPEED_Y } from "./hitsim-throw.mjs";

// Where the check on real hits stops (Ruling R22): its hits all make contact below the speed
// zone's edge, since a hit's measured start needs track speeds there (scripts/hitsim/check.md
// gives the y-range it covered).
export const CHECKED_Y = SPEED_Y;
export const GUARD_NOTE = "Hits this far up the house aren't checked against real ones yet.";
const NOT_CHECKED = "Not yet checked against real hits.";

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
