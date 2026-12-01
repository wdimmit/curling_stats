// The hit simulator's engine: stones on the ice, one fixed step at a time.
// Pure JS, no DOM; the page and the offline fitting scripts both call simulate().
//
// Sheet frame: metres, origin at the tee, +y up-sheet toward the thrower, +x the
// thrower's right facing down-sheet (see hitsim-params.mjs). Spin w > 0 is
// clockwise seen from above.
import { collide } from "./hitsim-contact.mjs";
import { iceStep } from "./hitsim-ice.mjs";

export * from "./hitsim-contact.mjs";
export * from "./hitsim-ice.mjs";
export * from "./hitsim-params.mjs";

// Out of play, as centre positions: touching a side line (|x| > 2.233), or
// completely across the back line (y < -1.971).
const X_OUT = 2.233;
const Y_OUT = -1.971;

export function outOfPlay({ x, y }) {
  return Math.abs(x) > X_OUT || y < Y_OUT;
}

// How far a stone's centre can still move, straight, before leaving play.
export function distToOut({ x, y }) {
  return Math.max(0, Math.min(X_OUT - Math.abs(x), y + 1.971));
}

const MAX_PASSES = 20;

// Simulate `stones` ([{id, color, x, y, vx = 0, vy = 0, w = 0, a = 0}], never mutated)
// until nothing moves or tMax. `a` is the handle's angle (radians, clockwise from above,
// like w): it turns by w each step a stone moves, so a struck stone's handle shows the spin
// the hit gave it. Returns
//   frames:   [{t, stones: [{id, x, y, a}]}], every frameEvery plus the first and last
//   final:    the in-play stones at the end, [{id, color, x, y}] (at rest unless tMax came first)
//   removed:  [{id, color, x, y, t}] stones that left play, in order
//   contacts: [{t, a, b, Jn, Jt}] one per collide() call, in time order (a, b are ids)
//   t:        the time the run ended
//
// opts.onContact({t, a, b}), if given, is called after each collision that happened with copies
// of both stones ({id, color, x, y, vx, vy, w}) as they were at touching, before the impulse.
//
// Each step: iceStep every moving stone; remove out-of-play stones; resolve
// contacts by up to 20 pairwise passes; push still-overlapping pairs apart.
// Contacts are taken at exact touching: the overlap found at the end of a step is
// undone along the pair's relative velocity (the time tau since they touched),
// collide() is called there, and both stones are advanced tau again at their new
// velocities. Colliding at the overlap instead tilts the line of centres by
// ~v*dt/2R (up to ~0.8 degrees), which is first order in dt.
export function simulate(stones, P, opts = {}) {
  const { dt = 0.002, frameEvery = 1 / 30, tMax = 40, onContact = null } = opts;
  const D = 2 * P.stone.R;
  let live = stones.map(s => ({
    id: s.id, color: s.color, x: s.x, y: s.y, vx: s.vx ?? 0, vy: s.vy ?? 0, w: s.w ?? 0,
    a: s.a ?? 0, struck: s.struck ?? false,
  }));
  const removed = [], contacts = [], frames = [];
  let t = 0;

  const moving = s => s.vx !== 0 || s.vy !== 0;
  const anyMoving = () => live.some(moving);

  // Out-of-play stones leave in input order within a step.
  function sweepOut() {
    if (!live.some(outOfPlay)) return;
    for (const s of live) {
      if (outOfPlay(s)) removed.push({ id: s.id, color: s.color, x: s.x, y: s.y, t });
    }
    live = live.filter(s => !outOfPlay(s));
  }

  function resolveContacts() {
    for (let pass = 0; pass < MAX_PASSES; pass++) {
      let hit = false;
      for (let i = 0; i < live.length; i++) {
        for (let j = i + 1; j < live.length; j++) {
          const a = live[i], b = live[j];
          const dx = b.x - a.x, dy = b.y - a.y;
          if (dx * dx + dy * dy >= D * D) continue;
          // Time since touching: |p - rv*tau| = D with p = b - a, rv = vb - va, only
          // for an approaching pair (p.rv < 0; collide ignores the others).
          const rx = b.vx - a.vx, ry = b.vy - a.vy;
          const pr = dx * rx + dy * ry, rr = rx * rx + ry * ry;
          let tau = 0;
          if (pr < 0 && rr > 0) {
            const disc = Math.max(0, pr * pr - rr * (dx * dx + dy * dy - D * D));
            tau = Math.min(dt, Math.max(0, (pr + Math.sqrt(disc)) / rr));
          }
          if (tau > 0) {
            a.x -= a.vx * tau; a.y -= a.vy * tau;
            b.x -= b.vx * tau; b.y -= b.vy * tau;
          }
          const pre = onContact ? [{ ...a }, { ...b }] : null;
          const restA = !moving(a), restB = !moving(b);
          const r = collide(a, b, P);
          // A stone the hit sets moving from rest slides on the struck law from now on
          // (iceStep); the stone that was moving keeps its own.
          if (r) {
            if (restA) { a.struck = true; a.struckAge = 0; }
            if (restB) { b.struck = true; b.struckAge = 0; }
          }
          if (tau > 0) {
            a.x += a.vx * tau; a.y += a.vy * tau;
            b.x += b.vx * tau; b.y += b.vy * tau;
          }
          if (r) {
            contacts.push({ t, a: a.id, b: b.id, Jn: r.Jn, Jt: r.Jt });
            if (onContact) onContact({ t, a: pre[0], b: pre[1] });
            hit = true;
          }
        }
      }
      if (!hit) break;
    }
  }

  // Equal and opposite along the line of centres, velocities untouched. Repeated
  // because pushing one pair apart can overlap a neighbour (a row of stones).
  function separate() {
    for (let pass = 0; pass < MAX_PASSES; pass++) {
      let moved = false;
      for (let i = 0; i < live.length; i++) {
        for (let j = i + 1; j < live.length; j++) {
          const a = live[i], b = live[j];
          const dx = b.x - a.x, dy = b.y - a.y, d2 = dx * dx + dy * dy;
          if (d2 >= D * D) continue;
          const d = Math.sqrt(d2);
          // Exactly coincident centres have no normal; split along the sheet's x axis.
          const nx = d > 0 ? dx / d : 1, ny = d > 0 ? dy / d : 0;
          const h = 0.5 * (D - d);
          a.x -= h * nx; a.y -= h * ny;
          b.x += h * nx; b.y += h * ny;
          moved = true;
        }
      }
      if (!moved) break;
    }
  }

  function frame() {
    frames.push({ t, stones: live.map(s => ({ id: s.id, x: s.x, y: s.y, a: s.a })) });
  }

  // Stones given overlapping (or out of play) are put right before the clock starts.
  sweepOut();
  separate();
  frame();
  let nFrame = 1, lastFrameT = 0, n = 0;
  while (anyMoving() && t < tMax - 1e-9) {
    n++;
    t = n * dt;
    for (const s of live) {
      if (!moving(s)) continue;
      const w0 = s.w;
      iceStep(s, dt, P.ice);
      s.a += 0.5 * (w0 + s.w) * dt;   // the step's mean spin, as iceStep moves x by the mean velocity
    }
    sweepOut();
    resolveContacts();
    separate();
    if (t >= nFrame * frameEvery - 1e-9) {
      frame();
      lastFrameT = t;
      nFrame = Math.floor(t / frameEvery + 1e-9) + 1;
    }
  }
  sweepOut();                  // a final push can in principle leave a stone over a line
  if (t > lastFrameT) frame();

  return {
    frames,
    final: live.map(s => ({ id: s.id, color: s.color, x: s.x, y: s.y })),
    removed,
    contacts,
    t,
  };
}
