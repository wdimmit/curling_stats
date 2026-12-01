// From the player's inputs to a throw: a target stone, a point on its edge (the impact
// point), a weight (hog-to-hog split, seconds) and a turn (in/out + rpm) become the
// shooter's state at contact, the path it took to get there, and a run of the engine.
//
// Sheet frame: metres, origin at the tee, +y up-sheet toward the thrower, +x the
// thrower's right facing down-sheet. The shooter travels down-sheet (-y). Spin w > 0 is
// clockwise seen from above (an in-turn for a right-hander), curling toward +x.
import { outOfPlay, simulate } from "./hitsim.mjs";
import { alongDecel, iceStep } from "./hitsim-ice.mjs";

export const HOG_Y = 6.401;        // the near hog line
export const TRUSTED_Y = 3.0;      // the reduced tracks' positions are trusted up to here
export const SPEED_Y = 1.0;        // track speeds are trusted only up to here: above it they read 7-20% low
const HOG_TO_HOG = 21.945;         // m, the distance the split is timed over
const APPROACH_STEP = 0.1;         // m between approach points
const SUBSTEPS = 10;               // backward ice steps per approach point
const BEHIND_COS = 0.05;           // contact normal vs. the incoming velocity
const TOO_LIGHT = 0.05;            // m/s at contact: slower, and the stone stops before (or as) it gets there
const ALONG_STEP = 0.01;           // m, speedAfter's step
// speedAfter's most steps (1 km of path at ALONG_STEP). Real paths are tens of metres; this
// only stops an absurd distance (a split near 0 puts the weight map's rest billions of metres
// away) from freezing the page.
const ALONG_MAX_STEPS = 100000;

// How much of the target the shooter's line covers: 1 for a full hit, 0 for a graze.
export function rockCovered(cutRad) {
  return 1 - Math.abs(Math.sin(cutRad));
}

// Speed (m/s) after `dist` metres of path through the ice from speed v: forwards (dist > 0) the
// stone slows, and is 0 once it has stopped; backwards (dist < 0) it speeds up. The ice's slowing
// law integrated in v^2, which stays smooth down to rest: d(v^2)/ds = -2 a(v). A negative v is 0,
// and so is the answer for a v or dist that isn't finite.
export function speedAfter(v, dist, ice) {
  if (!Number.isFinite(v) || !Number.isFinite(dist)) return 0;
  let e = Math.max(v, 0) ** 2;
  const n = Math.min(ALONG_MAX_STEPS, Math.max(1, Math.ceil(Math.abs(dist) / ALONG_STEP)));
  const h = dist / n;
  const f = u => -2 * alongDecel(Math.sqrt(Math.max(u, 0)), ice);
  for (let i = 0; i < n && dist !== 0; i++) {
    const k1 = f(e), k2 = f(e + 0.5 * h * k1), k3 = f(e + 0.5 * h * k2), k4 = f(e + h * k3);
    e += (h / 6) * (k1 + 2 * k2 + 2 * k3 + k4);
    if (e <= 0) return 0;
  }
  return Math.sqrt(e);
}

// The weight map: the sheet y at which an untouched stone thrown at this hog-to-hog split comes
// to rest, A - B (D/T - C T)^2. On a sheet that slows a stone steadily its speed at the far hog
// is about D/T - C T, and the distance it runs on from there goes as that speed squared. Fitted
// on every delivery whatever it did (scripts/hitsim/fit_weight.mjs), as curlers name weights by
// where a stone would stop.
export function restY(split, P) {
  const { A, B, C } = P.throw.weight;
  return A - B * Math.max(0, HOG_TO_HOG / split - C * split) ** 2;
}

// Speed (m/s) at sheet y for a hog-to-hog split: the ice run backwards from the map's rest up to
// y, so the ice brings the stone from y to rest exactly there; 0 at or past the rest (it stops
// first).
export function speedAt(split, y, P) {
  const r = restY(split, P);
  return y <= r ? 0 : speedAfter(0, r - y, P.ice);
}

// How far (m of path) the ice takes a stone at speed v to rest: d(v^2)/ds = -2 a(v), integrated in
// v^2 (Simpson, `n` intervals).
export function stopDistance(v, ice, n = 200) {
  if (!(v > 0)) return 0;
  const g = e => 1 / (2 * alongDecel(Math.sqrt(e), ice));
  const h = v * v / n;
  let s = g(0) + g(v * v);
  for (let i = 1; i < n; i++) s += (i % 2 ? 4 : 2) * g(i * h);
  return (h / 3) * s;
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
// target's centre to the contact point. Returns {invalid: "behind" | "too-light" | "off-sheet"}
// or {shooter, cut, rockCovered, approach, start, blockedBy}. "too-light": the ice stops the
// stone before the contact point (speedAt there is under TOO_LIGHT). "off-sheet": the path from
// the hog line into the contact crosses the side line (a target near the side, struck on the
// side the curl comes from), so a throw would be out of play before it got there.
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
  if (approach.some(([ax, ay]) => outOfPlay({ x: ax, y: ay }))) return { invalid: "off-sheet" };
  return {
    shooter, cut, rockCovered: rockCovered(cut), approach, start,
    blockedBy: firstBlocker(approach, stones, input.targetId, R),
  };
}

// Plan the throw and run the engine with the shooter added at the hog line (plan.start), so
// the run shows the rock coming in (design 2026-12-01). The approach is the planned contact
// state run backwards through the ice, so played forwards it reaches that contact (within a
// few mm): the hit is the one the check measured. A stone in the way (plan.blockedBy) is hit
// first, as it would be. A contact above the hog line has no approach: it starts there.
// result is null for an invalid throw.
export function throwAndRun(input, stones, P) {
  const plan = planThrow(input, stones, P);
  if (plan.invalid) return { plan, result: null };
  const from = plan.start;
  const shooter = { ...plan.shooter, x: from.x, y: from.y, vx: from.vx, vy: from.vy, w: from.w };
  return { plan, result: simulate([...stones, shooter], P) };
}
