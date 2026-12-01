/* The hit simulator's sheet: back boards to just past the hog line, in metres.
 *
 * The SVG's user space is the sheet frame (x right, y up-sheet toward the thrower), so the
 * house is near the top and the hog line at the bottom, as the thrower sees it. The ice is
 * painted as viewer/House.jsx paints it -- the same PAINT, R and rings -- but redrawn here,
 * since that drawing is bound to the viewer's drag store and body state.
 *
 * In set-up it takes the gestures: a tap on the ice places a stone, a drag moves one (off
 * the sheet removes it), a tap on a stone makes it the target, and a tap around the target
 * picks where the thrown stone strikes it. Given a result, it plays the frames in real time
 * and takes no gestures. */
import { useEffect, useRef, useState } from "react";
import { DRAG_MIN_M, PAINT, R } from "../core/constants.mjs";

const VIEWBOX = "-2.6 -2.6 5.2 9.2";
const SLOP = 0.12;                    // m past a stone's edge that still picks it on a tap
const AROUND = 2 * R.stone + 0.15;    // a tap this near the target's centre picks the impact point

function sheetPoint(evt, svg) {
  const p = new DOMPoint(evt.clientX, evt.clientY)
    .matrixTransform(svg.getScreenCTM().inverse());
  return { x: p.x, y: p.y };
}

function nearest(stones, p, within) {
  let best = null, bestD = within;
  for (const s of stones) {
    const d = Math.hypot(s.x - p.x, s.y - p.y);
    if (d <= bestD) { best = s; bestD = d; }
  }
  return best;
}

/* The frame of `result` to draw: played from the first in real time each time `playId`
 * changes, then held on the last. */
function useFrame(result, playId) {
  const [at, setAt] = useState({ key: null, i: 0 });
  useEffect(() => {
    if (!result) return undefined;
    const { frames } = result;
    let raf = 0, t0 = null, k = 0;
    const step = now => {
      if (t0 === null) t0 = now;
      const t = (now - t0) / 1000;
      while (k + 1 < frames.length && frames[k + 1].t <= t) k++;
      setAt(prev => (prev.key === playId && prev.i === k ? prev : { key: playId, i: k }));
      if (k + 1 < frames.length) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [result, playId]);
  if (!result) return null;
  return result.frames[at.key === playId ? at.i : 0];
}

/* The ice, the rings, the tee and hog lines and the centre line, as viewer/House.jsx. */
function Ice() {
  return (
    <>
      <rect x={-R.halfWidth} y={R.back} width={2 * R.halfWidth}
            height={R.hog - R.back} fill={PAINT.ice} stroke={PAINT.iceLine}
            strokeWidth={0.02} />
      {[[R.twelve, PAINT.twelve], [R.eight, PAINT.ice],
        [R.four, PAINT.four], [R.button, PAINT.ice]].map(([r, fill]) => (
        <circle key={r} cx={0} cy={0} r={r} fill={fill} />
      ))}
      {[0, R.hog].map(y => (
        <line key={y} x1={-R.halfWidth} y1={y} x2={R.halfWidth} y2={y}
              stroke={PAINT.rail} strokeWidth={y ? 0.05 : 0.02} />
      ))}
      <line x1={0} y1={R.back} x2={0} y2={R.hog} stroke={PAINT.rail} strokeWidth={0.015} />
    </>
  );
}

/* The handle, seen from above: a bar from just behind the bolt out toward the stone's edge.
 * At a = 0 it points down-sheet (up the screen); it turns clockwise as a grows, as the
 * engine's spin does (w > 0 clockwise from above, and the SVG's y runs down the screen). */
const HANDLE = { w: 0.044, back: 0.03, out: 0.8 * R.stone };

function Handle({ x, y, a }) {
  return (
    <rect x={x - HANDLE.w / 2} y={y - HANDLE.out} width={HANDLE.w} height={HANDLE.out + HANDLE.back}
          rx={HANDLE.w / 2} fill={PAINT.accent} transform={`rotate(${(a * 180) / Math.PI} ${x} ${y})`} />
  );
}

function Stone({ id, x, y, a = 0, color, thrown, ring }) {
  return (
    <g pointerEvents="none" data-id={id}>
      {/* The viewer rings the thrown stone in white, which vanishes on bare ice; ink here. */}
      {thrown && (
        <circle cx={x} cy={y} r={R.stone + 0.07} fill="none"
                stroke={PAINT.accent} strokeWidth={0.03} strokeDasharray="0.09 0.07" />
      )}
      <circle cx={x} cy={y} r={R.stone} fill={PAINT.granite}
              stroke={PAINT.graniteEdge} strokeWidth={0.02} />
      <circle cx={x} cy={y} r={R.stone * 0.55} fill={color === "red" ? PAINT.red : PAINT.yellow} />
      <Handle x={x} y={y} a={a} />
      {ring && (
        <circle cx={x} cy={y} r={R.stone + 0.05} fill="none" stroke={ring}
                strokeWidth={0.035} strokeDasharray="0.07 0.05" />
      )}
    </g>
  );
}

/* The thrown stone's way in: its path from the hog line and where it is at contact. */
function Approach({ plan }) {
  const s = plan.shooter;
  return (
    <g pointerEvents="none">
      <polyline points={plan.approach.map(([x, y]) => `${x},${y}`).join(" ")} fill="none"
                stroke={PAINT.accent} strokeWidth={0.025} strokeDasharray="0.12 0.08" opacity={0.7} />
      <circle cx={s.x} cy={s.y} r={R.stone} fill="none" stroke={PAINT.accent}
              strokeWidth={0.02} strokeDasharray="0.06 0.05" />
    </g>
  );
}

/* The point on the target where the two touch, drawn over the stones. */
function Impact({ target, impactAngle }) {
  return (
    <circle cx={target.x + R.stone * Math.cos(impactAngle)} cy={target.y + R.stone * Math.sin(impactAngle)}
            r={0.06} fill={PAINT.thrown} stroke={PAINT.accent} strokeWidth={0.025} pointerEvents="none" />
  );
}

/* `stones` is the set-up and `plan` planThrow's for it (or null). With `result`, the throw
 * is played (again whenever `playId` changes) and the set-up is not editable. */
export function HitSimSheet({ stones, targetId, impactAngle, plan, result, playId, color,
                              onEdit, onTarget, onImpact }) {
  const svgRef = useRef(null);
  const gesture = useRef(null);
  const [drag, setDrag] = useState(null);       // {id, x, y} while a stone is dragged
  const frame = useFrame(result, playId);
  const target = stones.find(s => s.id === targetId) ?? null;

  const onPointerDown = ev => {
    if (result) return;
    const p = sheetPoint(ev, svgRef.current);
    const s = nearest(stones, p, R.stone + SLOP);
    gesture.current = { id: s ? s.id : null, start: p, moved: false };
    if (s) svgRef.current.setPointerCapture(ev.pointerId);
  };

  const onPointerMove = ev => {
    const g = gesture.current;
    if (!g || g.id === null) return;
    const p = sheetPoint(ev, svgRef.current);
    if (!g.moved && Math.hypot(p.x - g.start.x, p.y - g.start.y) < DRAG_MIN_M) return;
    g.moved = true;
    setDrag({ id: g.id, x: p.x, y: p.y });
  };

  const onPointerUp = ev => {
    const g = gesture.current;
    gesture.current = null;
    if (!g) return;
    const p = sheetPoint(ev, svgRef.current);
    if (g.moved) {
      setDrag(null);
      onEdit({ move: true, id: g.id, x: p.x, y: p.y });
      return;
    }
    if (Math.hypot(p.x - g.start.x, p.y - g.start.y) >= DRAG_MIN_M) return;   // a swipe
    if (g.id !== null && g.id !== targetId) { onTarget(g.id); return; }
    if (target && Math.hypot(p.x - target.x, p.y - target.y) <= AROUND) {
      onImpact(Math.atan2(p.y - target.y, p.x - target.x));
      return;
    }
    onEdit({ add: true, color, x: p.x, y: p.y });
  };

  const onPointerCancel = () => { gesture.current = null; setDrag(null); };

  let drawn;
  if (frame) {
    const colors = new Map(stones.map(s => [s.id, s.color]));
    drawn = frame.stones.map(s => (
      <Stone key={s.id} id={s.id} x={s.x} y={s.y} a={s.a} color={colors.get(s.id) ?? plan.shooter.color}
             thrown={s.id === "shooter"} />
    ));
  } else {
    const blocker = plan && !plan.invalid ? plan.blockedBy : null;
    drawn = stones.map(s => {
      const at = drag && drag.id === s.id ? drag : s;
      const ring = s.id === targetId ? PAINT.accent : s.id === blocker ? PAINT.warn : null;
      return <Stone key={s.id} id={s.id} x={at.x} y={at.y} color={s.color} ring={ring} />;
    });
  }

  return (
    <svg ref={svgRef} viewBox={VIEWBOX} aria-label="The sheet, from the back boards to the hog line"
         style={{ width: "100%", height: "auto", maxHeight: "85vh", display: "block",
                  touchAction: result ? "auto" : "none",
                  // A double click selects the drawing, and a drag that starts on a selection
                  // becomes the browser's own drag and cancels ours.
                  userSelect: "none", WebkitUserSelect: "none" }}
         onPointerDown={onPointerDown} onPointerMove={onPointerMove}
         onPointerUp={onPointerUp} onPointerCancel={onPointerCancel}>
      <Ice />
      {!frame && !drag && target && plan && !plan.invalid && <Approach plan={plan} />}
      {drawn}
      {!frame && !drag && target && <Impact target={target} impactAngle={impactAngle} />}
    </svg>
  );
}
