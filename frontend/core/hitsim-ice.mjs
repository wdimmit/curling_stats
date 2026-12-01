// The ice: how a sliding stone slows, curls and loses spin. Pure functions of
// the stone's speed and spin, so the same laws can be read forwards (iceStep)
// or, later, integrated backwards in time.
//
// Sheet frame: metres, origin at the tee, +y up-sheet toward the thrower,
// +x the thrower's right facing down-sheet. A stone travels -y. Spin w is
// rad/s about the frame's z axis; w > 0 is clockwise seen from above (an
// in-turn for a right-hander), curling toward +x: a stone travelling -y with
// w > 0 gains +x.

// Below this speed (m/s) a stone is at rest.
export const V_STOP = 0.005;

// Along the path: deceleration (m/s^2, positive) at speed v. Friction falls
// as the stone slows, then rises again as it gets near rest: c0 + c1/(v + v1).
export function alongDecel(v, ice) {
  return ice.c0 + ice.c1 / (v + ice.v1);
}

// Sideways: acceleration (m/s^2, signed) at speed v and spin w, positive
// toward the curl of w > 0. It grows as the stone slows, and saturates in
// the spin: |w| >= wSat curls fully, less spin curls in proportion.
export function sideAccel(v, w, ice) {
  const frac = Math.min(1, Math.abs(w) / ice.wSat);
  return Math.sign(w) * frac * ice.k1 / (v + ice.v2);
}

// Spin: exponential decay over dt. spinDecay = 0 keeps the spin for the run.
export function spinAfter(w, dt, ice) {
  return w * Math.exp(-ice.spinDecay * dt);
}

// The along-path factor on a struck stone `age` seconds after its hit: ice.struck (1 without
// one), or, with ice.struckTau, a factor that starts at ice.struck and fades to 1 over that
// many seconds -- the tracks show struck stones braking hardest just after the hit.
export function struckFactor(age, ice) {
  const k0 = ice.struck ?? 1;
  if (!ice.struckTau) return k0;
  return 1 + (k0 - 1) * Math.exp(-age / ice.struckTau);
}

// Advance a moving stone {x, y, vx, vy, w} by dt: velocity from the laws
// above, position by the mean of the old and new velocity, spin by its decay.
// Other fields on the stone are left alone. Under V_STOP it stops dead.
//
// A stone marked `struck` (set moving from rest by a hit, see simulate) slows along its path by
// struckFactor times the law: the laws are fitted on thrown stones, which are swept, and a
// struck stone measured from just after its hit to rest stops far sooner. Its `struckAge`
// (seconds sliding since the hit) is counted here.
export function iceStep(s, dt, ice) {
  const v = Math.hypot(s.vx, s.vy);
  if (v < V_STOP) {
    s.vx = s.vy = s.w = 0;
    return;
  }
  const ux = s.vx / v, uy = s.vy / v;
  // Unit vector a quarter turn from u toward the curl of w > 0 (for u = -y that is +x);
  // the sign of w lives in sideAccel, which is signed.
  const nx = -uy, ny = ux;
  let k = 1;
  if (s.struck) {
    k = struckFactor(s.struckAge ?? 0, ice);
    s.struckAge = (s.struckAge ?? 0) + dt;
  }
  const vAlong = v - k * alongDecel(v, ice) * dt;
  const vSide = sideAccel(v, s.w, ice) * dt;
  const vx = vAlong * ux + vSide * nx;
  const vy = vAlong * uy + vSide * ny;
  s.x += 0.5 * (s.vx + vx) * dt;
  s.y += 0.5 * (s.vy + vy) * dt;
  s.vx = vx;
  s.vy = vy;
  s.w = spinAfter(s.w, dt, ice);
  if (Math.hypot(vx, vy) < V_STOP || vAlong <= 0) s.vx = s.vy = s.w = 0;
}
