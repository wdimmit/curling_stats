// Replay a real hit through the engine and score where the stones finished.
//
// A hit row (scripts/hitsim/reduce.mjs) has the stones on the sheet before the throw (`before`),
// the thrown stone's state in the speed zone just before contact (`start`), its curl and rpm,
// and where everything finished: `finish.shooter` ({x, y} or null if it left play),
// `finish.struck` ([{id, to: {x, y} | null}]) and `still` (ids of stones that stayed put).
// The thrown stone is not in `before`.
import { simulate, distToOut } from "../../frontend/core/hitsim.mjs";
import { spinAt } from "../../frontend/core/hitsim-throw.mjs";
import { huber } from "./lib.mjs";

export const SHOOTER_ID = "shooter";
export const STILL_TOL = 0.05;        // m, a `still` stone the simulation moves less than this scores 0
export const DELTA = 0.15;            // m, the Huber delta of the loss

export const turnOf = curl => (curl === "right" ? "in" : "out");

// Whether a row can be replayed (R16): it needs a sense of curl ("left" / "right") and an rpm.
// Without them the shooter's spin direction or size is a guess, wrong about half the time, so
// the fit and the hold-out check both skip such rows.
export function replayable(row) {
  return (row.curl === "left" || row.curl === "right") && Number.isFinite(row.rpm);
}

// Run the row's hit: `before` plus the shooter at `start` with spin spinAt(turn, rpm, P).
export function replayHit(row, P, opts = {}) {
  const turn = turnOf(row.curl);
  const shooter = {
    id: SHOOTER_ID, color: row.color,
    x: row.start.x, y: row.start.y, vx: row.start.vx, vy: row.start.vy,
    w: spinAt(turn, row.rpm, P),
  };
  return simulate([...row.before, shooter], P, { frameEvery: 1e9, ...opts });
}

// Where the simulation left stone `id`: {x, y, out}, from final or removed.
function simFinish(result, id) {
  const f = result.final.find(s => s.id === id);
  if (f) return { x: f.x, y: f.y, out: false };
  const r = result.removed.find(s => s.id === id);
  return r ? { x: r.x, y: r.y, out: true } : null;
}

// How far off the simulation left one stone: `real` is {x, y} or null (left play); `sim` is
// simFinish's. A stone that really left play is off by how far the simulation left it from
// leaving (0 if it left too); one the simulation removed that really stayed, by how far its
// real finish is from leaving; otherwise by the distance between the finishes.
function stoneErr(real, sim) {
  if (!sim) return 1;                        // a stone the simulation lost track of: never in practice
  if (!real) return sim.out ? 0 : distToOut(sim);
  if (sim.out) return distToOut(real);
  return Math.hypot(sim.x - real.x, sim.y - real.y);
}

// The finish distances of a replayed row, metres: {shooter, struck: [...]} (stoneErr, unscored).
export function finishErrors(row, result) {
  return {
    shooter: stoneErr(row.finish.shooter, simFinish(result, SHOOTER_ID)),
    struck: row.finish.struck.map(s => stoneErr(s.to, simFinish(result, s.id))),
  };
}

// {total, shooter, struck, still}: Huber terms (delta metres) summed over the stones of each
// kind. Stones in `still` that the simulation moved more than STILL_TOL score that move.
export function hitLoss(row, result, delta = DELTA) {
  const err = finishErrors(row, result);
  const shooter = huber(err.shooter, delta);
  let struck = 0;
  for (const e of err.struck) struck += huber(e, delta);
  let still = 0;
  for (const id of row.still) {
    const b = row.before.find(s => s.id === id), sim = simFinish(result, id);
    if (!b || !sim) continue;
    const move = Math.hypot(sim.x - b.x, sim.y - b.y);
    if (move > STILL_TOL) still += huber(move, delta);
  }
  return { total: shooter + struck + still, shooter, struck, still };
}
