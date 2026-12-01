// From the player's inputs to a throw: a target stone, a point on its edge (the impact
// point), a weight (hog-to-hog split, seconds) and a turn (in/out + rpm) become the
// shooter's state at contact, the path it took to get there, and a run of the engine.
//
// Sheet frame: metres, origin at the tee, +y up-sheet toward the thrower, +x the
// thrower's right facing down-sheet. The shooter travels down-sheet (-y). Spin w > 0 is
// clockwise seen from above (an in-turn for a right-hander), curling toward +x.
import { simulate } from "./hitsim.mjs";
import { alongDecel, iceStep } from "./hitsim-ice.mjs";

export const HOG_Y = 6.401;        // the near hog line
export const TRUSTED_Y = 3.0;      // the reduced tracks' positions are trusted up to here
export const SPEED_Y = 1.0;        // track speeds are trusted only up to here: above it they read 7-20% low
const HOG_TO_HOG = 21.945;         // m, the distance the split is timed over
const APPROACH_STEP = 0.1;         // m between approach points
const SUBSTEPS = 10;               // backward ice steps per approach point
const BEHIND_COS = 0.05;           // contact normal vs. the incoming velocity
const TOO_LIGHT = 0.05;            // m/s at contact

// How much of the target the shooter's line covers: 1 for a full hit, 0 for a graze.
export function rockCovered(cutRad) {
  return 1 - Math.abs(Math.sin(cutRad));
}

// Speed (m/s) at sheet y for a hog-to-hog split. Linear in 1/split and y inside
// the speed zone (y <= SPEED_Y); above it, the ice's slowing run backwards from y = SPEED_Y.
export function speedAt(split, y, P) {
  const w = P.throw.weight;
  const trusted = Math.min(y, SPEED_Y);
  let v = w.c0 + w.c1 * (HOG_TO_HOG / split) + w.c2 * trusted;
  if (y <= SPEED_Y) return v;
  // Backwards in distance s along the path, a stone speeds up: dv/ds = a(v) / v.
  const n = Math.max(1, Math.ceil((y - SPEED_Y) / 0.01));
  const ds = (y - SPEED_Y) / n;
  const rate = u => alongDecel(u, P.ice) / u;
  for (let i = 0; i < n; i++) {
    const k1 = rate(v);
    v += ds * rate(v + 0.5 * ds * k1);
  }
  return v;
}

// Spin (rad/s) for a turn and rpm: an in-turn is clockwise from above, w > 0.
export function spinAt(turn, rpm, P) {
  return (turn === "in" ? 1 : -1) * rpm * 2 * Math.PI / 60 * P.throw.spinFactor;
}

// The angle off straight down-sheet toward the curl side (radians, signed like w).
export function headingAt(split, w, P) {
  const { h0, h1 } = P.throw.heading;
  const deg = h0 + h1 * split;
  return deg * Math.PI / 180 * Math.sign(w) * Math.min(1, Math.abs(w) / P.ice.wSat);
}

// The shooter's path from the hog line to contact, run backwards through the ice's own
// step (negative dt), one point every 0.1 m of path. Returns [[x, y], ...] hog line
// first, and the shooter's state at the first point.
function backAlong(contact, P) {
  const pts = [[contact.x, contact.y]];
  const s = { ...contact };
  let startState = { ...contact };
  if (contact.y >= HOG_Y) return { approach: pts, start: startState };
  for (let i = 0; i < 1000; i++) {
    const prev = { ...s };
    const v = Math.hypot(s.vx, s.vy);
    const dt = (APPROACH_STEP / SUBSTEPS) / v;
    for (let k = 0; k < SUBSTEPS; k++) iceStep(s, -dt, P.ice);
    if (s.y >= HOG_Y) {
      // Interpolate the crossing of the hog line between prev and s.
      const f = (HOG_Y - prev.y) / (s.y - prev.y);
      const lerp = key => prev[key] + f * (s[key] - prev[key]);
      startState = { ...s, x: lerp("x"), y: HOG_Y, vx: lerp("vx"), vy: lerp("vy"), w: lerp("w") };
      pts.push([startState.x, HOG_Y]);
      break;
    }
    pts.push([s.x, s.y]);
  }
  pts.reverse();
  return { approach: pts, start: startState };
}

// First stone (other than the target) that the approach comes within 2R of, or null.
function firstBlocker(approach, stones, targetId, R) {
  const D = 2 * R;
  for (let i = 0; i + 1 < approach.length; i++) {
    const [ax, ay] = approach[i], [bx, by] = approach[i + 1];
    const sx = bx - ax, sy = by - ay, len2 = sx * sx + sy * sy;
    let best = null, bestT = Infinity;
    for (const o of stones) {
      if (o.id === targetId) continue;
      const t = len2 > 0 ? Math.max(0, Math.min(1, ((o.x - ax) * sx + (o.y - ay) * sy) / len2)) : 0;
      const d = Math.hypot(o.x - (ax + t * sx), o.y - (ay + t * sy));
      if (d < D - 1e-9 && t < bestT) { best = o.id; bestT = t; }
    }
    if (best !== null) return best;
  }
  return null;
}

// input: {color, targetId, impactAngle, split, turn, rpm}; impactAngle is atan2 from the
// target's centre to the contact point. Returns {invalid: "behind" | "too-light"} or
// {shooter, cut, rockCovered, approach, start, blockedBy}.
export function planThrow(input, stones, P) {
  const R = P.stone.R;
  const target = stones.find(s => s.id === input.targetId);
  const nx = -Math.cos(input.impactAngle), ny = -Math.sin(input.impactAngle);  // shooter -> target
  const w = spinAt(input.turn, input.rpm, P);
  const h = headingAt(input.split, w, P);
  const ux = Math.sin(h), uy = -Math.cos(h);                                   // velocity direction
  const dot = ux * nx + uy * ny;
  if (dot <= BEHIND_COS) return { invalid: "behind" };
  const x = target.x - 2 * R * nx, y = target.y - 2 * R * ny;
  const speed = speedAt(input.split, y, P);
  if (speed <= TOO_LIGHT) return { invalid: "too-light" };
  const cut = Math.atan2(ux * ny - uy * nx, dot);
  const shooter = { id: "shooter", color: input.color, x, y, vx: speed * ux, vy: speed * uy, w };
  const { approach, start } = backAlong(shooter, P);
  return {
    shooter, cut, rockCovered: rockCovered(cut), approach, start,
    blockedBy: firstBlocker(approach, stones, input.targetId, R),
  };
}

// Plan the throw and run the engine with the shooter added at contact (or, with
// `anyway` and a blocked approach, at the hog line). result is null for an invalid throw.
export function throwAndRun(input, stones, P, { anyway = false } = {}) {
  const plan = planThrow(input, stones, P);
  if (plan.invalid) return { plan, result: null };
  const from = anyway && plan.blockedBy !== null ? plan.start : plan.shooter;
  const shooter = { ...plan.shooter, x: from.x, y: from.y, vx: from.vx, vy: from.vy, w: from.w };
  return { plan, result: simulate([...stones, shooter], P) };
}
