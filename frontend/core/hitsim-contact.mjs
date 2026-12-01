// Stone-on-stone contact: the Hit Lab's model (equal masses, one ~1 ms
// impulse, momentum and angular momentum conserved), in the sheet frame
// (see hitsim-params.mjs). Work is per unit mass, so a stone's moment of
// inertia is kappa R^2.

// Restitution falls from eFull on a full hit to eThin on a thin one.
export function eFor(cutRad, contact) {
  return contact.eFull + (contact.eThin - contact.eFull) * Math.abs(Math.sin(cutRad));
}

// Collide stones a and b ({x, y, vx, vy, w}), mutating both. Returns
// {Jn, Jt, slipped}, or null (nothing changed) when they are not approaching.
//
// n points from a to b and t = (-n.y, n.x). A contact point at offset r from
// a stone's centre moves at v + w * (-r.y, r.x): a's is at +R n, so it moves
// at v_a + w_a R t; b's is at -R n, so v_b - w_b R t. The slide is the
// tangential relative velocity of the two contact points. Jt (signed along t)
// is pushed onto b and taken from a; the torque of that force on either stone
// is -Jt R, so both spins change by -Jt / (kappa R).
export function collide(a, b, P) {
  const { R } = P.stone, { kappa, mu } = P.contact;
  const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy);
  if (!(d > 0)) return null;
  const nx = dx / d, ny = dy / d, tx = -ny, ty = nx;
  const rvx = a.vx - b.vx, rvy = a.vy - b.vy;
  const vn = rvx * nx + rvy * ny;                 // closing speed along the line of centres
  if (!(vn > 0)) return null;
  const vtTrans = rvx * tx + rvy * ty;
  const cut = Math.atan2(Math.abs(vtTrans), vn);  // angle between the approach and the line of centres
  const Jn = 0.5 * (1 + eFor(cut, P.contact)) * vn;
  const s = vtTrans + R * (a.w + b.w);            // slide at the contact, spin included
  const k = 2 * (1 + 1 / kappa);
  const stick = Math.abs(s) / k, cap = mu * Jn;
  const slipped = stick > cap;
  const Jt = Math.sign(s) * Math.min(stick, cap);
  a.vx -= Jn * nx + Jt * tx; a.vy -= Jn * ny + Jt * ty;
  b.vx += Jn * nx + Jt * tx; b.vy += Jn * ny + Jt * ty;
  const dw = -Jt / (kappa * R);
  a.w += dw; b.w += dw;
  return { Jn, Jt, slipped };
}
