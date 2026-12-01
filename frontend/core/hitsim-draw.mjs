// Draws: a stone that starts at the far hog line on a line and runs from there, with the weight
// map's speed (hitsim-throw.mjs) and a heading that follows the turn. The throw page's "draw"
// mode and the hand-over from a played rock are built on these.
//
// Sheet frame as in hitsim-throw.mjs: metres, origin at the tee, +y up-sheet toward the thrower,
// +x the thrower's right. The stone travels -y; w > 0 curls it toward +x.
import { outOfPlay, simulate } from "./hitsim.mjs";
import { iceStep } from "./hitsim-ice.mjs";
import { HOG_Y, speedAt, spinAt } from "./hitsim-throw.mjs";

const TOO_LIGHT = 0.05;      // m/s at the hog line: slower, and the stone stops before it gets going
const RUN_STEP = 0.002;      // s, drawRun's ice step
const RUN_MAX = 60;          // s, a run that has not stopped by then is cut off
const PATH_EVERY = 0.05;     // m of path between recorded points (the brief asks for 0.1 at most)
const SPLIT_RANGE = [7, 17]; // s, the hog-to-hog splits a draw is thrown at
const BISECT_STEPS = 40;

// The angle off straight down-sheet at the far hog line, toward the curl side (radians, signed
// like w and scaled by the spin as headingAt is).
export function hogHeadingAt(split, w, P) {
  const { h0, h1 } = P.throw.hogHeading;
  const deg = h0 + h1 * split;
  return deg * Math.PI / 180 * Math.sign(w) * Math.min(1, Math.abs(w) / P.ice.wSat);
}

// The stone's velocity and spin at the hog line for a split, turn and rpm.
function hogState(split, turn, rpm, P) {
  const v = speedAt(split, HOG_Y, P);
  const w = spinAt(turn, rpm, P);
  const h = hogHeadingAt(split, w, P);
  return { v, w, vx: v * Math.sin(h), vy: -v * Math.cos(h) };
}

// A stone alone from (0, HOG_Y) at the weight map's speed, run through the ice to rest. It is not
// removed when it leaves play (so its rest may be a virtual point past the back line, and
// HOG_Y + dy rises steadily with the split); `out` says it left play at some point.
// Returns {dx, dy, path: [[x, y], ...], out}: the offset from the start at rest and the positions
// on the way, the start first.
export function drawRun(split, turn, rpm, P) {
  const { w, vx, vy } = hogState(split, turn, rpm, P);
  const s = { x: 0, y: HOG_Y, vx, vy, w };
  const path = [[0, HOG_Y]];
  let out = false, last = [0, HOG_Y];
  for (let i = 0; i < RUN_MAX / RUN_STEP && (s.vx !== 0 || s.vy !== 0); i++) {
    iceStep(s, RUN_STEP, P.ice);
    if (outOfPlay({ x: s.x, y: s.y })) out = true;
    if (Math.hypot(s.x - last[0], s.y - last[1]) >= PATH_EVERY) {
      last = [s.x, s.y];
      path.push(last);
    }
  }
  if (s.x !== last[0] || s.y !== last[1]) path.push([s.x, s.y]);
  return { dx: s.x, dy: s.y - HOG_Y, path, out };
}

// The draw thrown on line `lineX` (its x at the hog line): the shooter at the hog line, where an
// untouched run puts it (`target`) and the way there (`approach`). {invalid: "too-light"} when the
// weight map has the stone stopping at the hog line.
export function planDraw({ color, lineX, split, turn, rpm }, P) {
  if (speedAt(split, HOG_Y, P) <= TOO_LIGHT) return { invalid: "too-light" };
  const { w, vx, vy } = hogState(split, turn, rpm, P);
  const run = drawRun(split, turn, rpm, P);
  return {
    shooter: { id: "shooter", color, x: lineX, y: HOG_Y, vx, vy, w },
    target: { x: lineX + run.dx, y: HOG_Y + run.dy },
    approach: run.path.map(([x, y]) => [lineX + x, y]),
    out: run.out,
  };
}

// The split in [lo, hi] and line for an untouched stone that stops on {x, y}: bisection on the
// rest's y, which rises with the split. A y beyond reach clamps to lo (too deep) or hi.
export function drawFromTarget({ x, y }, turn, rpm, P, [lo, hi] = SPLIT_RANGE) {
  const restAt = split => HOG_Y + drawRun(split, turn, rpm, P).dy;
  let split;
  if (y <= restAt(lo)) split = lo;
  else if (y >= restAt(hi)) split = hi;
  else {
    let a = lo, b = hi;
    for (let i = 0; i < BISECT_STEPS; i++) {
      const m = 0.5 * (a + b);
      if (restAt(m) < y) a = m; else b = m;
    }
    split = 0.5 * (a + b);
  }
  return { lineX: x - drawRun(split, turn, rpm, P).dx, split };
}

// The line (x at the hog line) whose untouched path passes through x at sheet y, for a split,
// turn and rpm; null when the run never reaches y.
export function lineXFrom({ x, y }, split, turn, rpm, P) {
  const { path } = drawRun(split, turn, rpm, P);
  for (let i = 0; i + 1 < path.length; i++) {
    const [x1, y1] = path[i], [x2, y2] = path[i + 1];
    if (y1 >= y && y >= y2 && y1 > y2) return x - (x1 + (y1 - y) / (y1 - y2) * (x2 - x1));
  }
  return null;
}

// Plan the draw and run the engine with the shooter added at the hog line among `stones`.
// result is null for an invalid plan.
export function throwDraw(input, stones, P) {
  const plan = planDraw(input, P);
  if (plan.invalid) return { plan, result: null };
  return { plan, result: simulate([...stones, plan.shooter], P) };
}
