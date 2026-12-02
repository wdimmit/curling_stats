/* The hit simulator's sheet: back boards to just past the hog line, in metres.
 *
 * The SVG's user space is the sheet frame (x right, y up-sheet toward the thrower), so the
 * house is near the top and the hog line at the bottom, as the thrower sees it. The ice is
 * painted as viewer/House.jsx paints it -- the same PAINT, R and rings -- but redrawn here,
 * since that drawing is bound to the viewer's drag store and body state.
 *
 * In set-up it takes the gestures. For a hit: a tap on the ice places a stone, a drag moves
 * one (off the sheet removes it), a tap on a stone makes it the target, and a tap around the
 * target picks where the thrown stone strikes it. For a draw: a tap anywhere on the ice (a stone
 * included) puts the target there, a drag that starts on the target marker moves it, and a stone
 * dragged still moves. A swipe that starts on bare ice is the page's: on a phone it scrolls the
 * page (spec 2026-12-02), and it never edits the set-up or moves a queued draw. Only a press that
 * starts on a stone or the draw target is grabbed, and that one never scrolls. A tap is a press
 * that moves less than TAP_PX on the screen. Given a result, it plays the frames in real time and
 * takes no gestures.
 *
 * `ghosts`, the real house after a played rock, are drawn over everything as faded stones. */
import { useEffect, useRef, useState } from "react";
import { PAINT, R } from "../core/constants.mjs";

const VIEWBOX = "-2.6 -2.6 5.2 9.2";
const VIEW = { x: 2.6, top: -2.6 };   // the viewBox's half width and its top edge (the back end)
const SLOP = 0.12;                    // m past a stone's edge that still picks it (or the draw marker)
// A press that moves less than this (CSS px) between down and up is a tap; from it on, a drag or
// a swipe. In screen px, not metres: a finger's drift is the same on any screen, and the
// viewer's DRAG_MIN_M (3 cm) is 2-3 px of this sheet on a phone, which a tap drifts past.
const TAP_PX = 10;
const AROUND = 2 * R.stone + 0.15;    // a tap this near the target's centre picks the impact point
// In set-up a swipe on the sheet pans the page up and down, and two fingers may zoom it where the
// browser knows that keyword. Safari doesn't, and would drop the whole value, leaving double-tap zoom
// on for taps around a target.
const PAN = globalThis.CSS?.supports?.("touch-action", "pan-y pinch-zoom") ? "pan-y pinch-zoom" : "pan-y";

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
 * changes, then held on the last; `onEnd(playId)` once the last is reached. */
function useFrame(result, playId, onEnd) {
  const [at, setAt] = useState({ key: null, i: 0 });
  const ended = useRef(onEnd);
  ended.current = onEnd;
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
      else ended.current?.(playId);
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

/* A draw's target: where it stops if nothing is in its way, a ringed cross the size of a stone.
 * One past the back end of the drawing (a heavy draw) is an arrow at the top edge, where its
 * path (`approach`, hog line first) leaves the drawing. */
const ARM = R.stone + 0.07;
function DrawTarget({ at, approach }) {
  if (at.y < VIEW.top + R.stone) {
    const tip = VIEW.top + 0.03;
    let x = at.x;
    for (let i = 0; i + 1 < approach.length; i++) {
      const [x1, y1] = approach[i], [x2, y2] = approach[i + 1];
      if (y1 >= tip && tip > y2) { x = x1 + (y1 - tip) / (y1 - y2) * (x2 - x1); break; }
    }
    x = Math.max(-VIEW.x + 0.15, Math.min(VIEW.x - 0.15, x));
    return (
      <polygon points={`${x},${tip} ${x - 0.13},${tip + 0.22} ${x + 0.13},${tip + 0.22}`}
               fill={PAINT.accent} pointerEvents="none" data-mark="draw-target-off" />
    );
  }
  return (
    <g pointerEvents="none" data-mark="draw-target">
      <circle cx={at.x} cy={at.y} r={R.stone} fill="none" stroke={PAINT.accent} strokeWidth={0.03} />
      <path d={`M${at.x - ARM},${at.y}H${at.x + ARM}M${at.x},${at.y - ARM}V${at.y + ARM}`}
            stroke={PAINT.accent} strokeWidth={0.02} />
    </g>
  );
}

/* Where the stones of the played rock's house really stopped: faded, over everything. */
function Ghosts({ ghosts }) {
  return (
    <g pointerEvents="none" data-mark="ghosts">
      {ghosts.map((g, i) => (
        <circle key={i} cx={g.x} cy={g.y} r={R.stone} fill={g.color === "red" ? PAINT.red : PAINT.yellow}
                fillOpacity={0.18} stroke={g.color === "red" ? PAINT.red : PAINT.yellow}
                strokeWidth={0.03} strokeOpacity={0.85} />
      ))}
    </g>
  );
}

/* `stones` is the set-up and `plan` the planner's for it (planThrow's for a hit, planDraw's for a
 * draw; or null). With `result`, the throw is played (again whenever `playId` changes, then
 * `onPlayed(playId)` at its end) and the set-up is not editable. In draw mode
 * `onDrawTarget({x, y})` is where the ice was touched. */
export function HitSimSheet({ stones, mode = "hit", targetId, impactAngle, plan, result, playId, color,
                              ghosts = [], maxHeight = "85vh",
                              onEdit, onTarget, onImpact, onDrawTarget, onPlayed }) {
  const svgRef = useRef(null);
  const gesture = useRef(null);
  const aim = useRef({ raf: 0, p: null });      // a draw target dragged: one update per frame
  const [drag, setDrag] = useState(null);       // {id, x, y} while a stone is dragged
  const frame = useFrame(result, playId, onPlayed);
  const draw = mode === "draw";
  const target = draw ? null : stones.find(s => s.id === targetId) ?? null;
  const drawAt = draw && plan && !plan.invalid ? plan.target : null;

  useEffect(() => () => cancelAnimationFrame(aim.current.raf), []);

  // Whether a press at p is the sheet's: on the draw target (drawn over the stones) or on a stone.
  // Any other press is the page's to scroll.
  const onDrawAt = p => !!drawAt && Math.hypot(p.x - drawAt.x, p.y - drawAt.y) <= R.stone + SLOP;
  const grabs = p => onDrawAt(p) || !!nearest(stones, p, R.stone + SLOP);
  // The sheet lets a touch pan the page (touch-action pan-y), so a press it grabs has to cancel
  // that scroll as it starts. React's touch listeners are passive, so this one is the DOM's own;
  // it reads this render's set-up through `live`. Two fingers are always the page's (pinch zoom).
  const live = useRef(null);
  live.current = { grabs, result };
  useEffect(() => {
    const svg = svgRef.current;
    const onTouchStart = ev => {
      const { grabs: takes, result: playing } = live.current;
      if (playing || ev.touches.length !== 1) return;
      if (takes(sheetPoint(ev.touches[0], svg))) ev.preventDefault();
    };
    svg.addEventListener("touchstart", onTouchStart, { passive: false });
    return () => svg.removeEventListener("touchstart", onTouchStart);
  }, []);
  const aimAt = p => {
    aim.current.p = p;
    if (!aim.current.raf) {
      aim.current.raf = requestAnimationFrame(() => { aim.current.raf = 0; onDrawTarget(aim.current.p); });
    }
  };
  const aimDone = p => {
    cancelAnimationFrame(aim.current.raf);
    aim.current.raf = 0;
    onDrawTarget(p);
  };

  const onPointerDown = ev => {
    if (result) return;
    // A mouse swipe from bare ice (not captured: it is ignored) would otherwise select the page's
    // text across the sheet, and the next drag, starting on that selection, would become the
    // browser's own drag and cancel ours.
    if (ev.pointerType === "mouse") ev.preventDefault();
    const p = sheetPoint(ev, svgRef.current);
    // In draw mode the target marker, drawn over the stones, is picked before them (as near as a
    // stone is), and only a drag that starts on it moves it. Anything else is a tap or a swipe,
    // settled on the way up.
    if (onDrawAt(p)) {
      gesture.current = { aim: true };
      svgRef.current.setPointerCapture(ev.pointerId);
      return;
    }
    const s = nearest(stones, p, R.stone + SLOP);
    gesture.current = { id: s ? s.id : null, at: { x: ev.clientX, y: ev.clientY }, moved: false };
    if (s) svgRef.current.setPointerCapture(ev.pointerId);
  };

  // How far (CSS px) the pointer is from where it went down.
  const travel = (g, ev) => Math.hypot(ev.clientX - g.at.x, ev.clientY - g.at.y);

  const onPointerMove = ev => {
    const g = gesture.current;
    if (g?.aim) { aimAt(sheetPoint(ev, svgRef.current)); return; }
    if (!g || g.id === null) return;
    if (!g.moved && travel(g, ev) < TAP_PX) return;
    g.moved = true;
    const p = sheetPoint(ev, svgRef.current);
    setDrag({ id: g.id, x: p.x, y: p.y });
  };

  const onPointerUp = ev => {
    const g = gesture.current;
    gesture.current = null;
    if (!g) return;
    const p = sheetPoint(ev, svgRef.current);
    if (g.aim) { aimDone(p); return; }
    if (g.moved) {
      setDrag(null);
      onEdit({ move: true, id: g.id, x: p.x, y: p.y });
      return;
    }
    if (travel(g, ev) >= TAP_PX) return;                    // a swipe
    if (draw) { aimDone(p); return; }                 // a tap, on the ice or a stone: draw to it
    if (g.id !== null && g.id !== targetId) { onTarget(g.id); return; }
    if (target && Math.hypot(p.x - target.x, p.y - target.y) <= AROUND) {
      onImpact(Math.atan2(p.y - target.y, p.x - target.x));
      return;
    }
    onEdit({ add: true, color, x: p.x, y: p.y });
  };

  const onPointerCancel = () => {
    gesture.current = null;
    setDrag(null);
    cancelAnimationFrame(aim.current.raf);
    aim.current.raf = 0;
  };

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
      const ring = s.id === target?.id ? PAINT.accent : blocker != null && s.id === blocker ? PAINT.warn : null;
      return <Stone key={s.id} id={s.id} x={at.x} y={at.y} color={s.color} ring={ring} />;
    });
  }

  return (
    <svg ref={svgRef} viewBox={VIEWBOX} aria-label="The sheet, from the back boards to the hog line"
         style={{ width: "100%", height: "auto", maxHeight, display: "block",
                  touchAction: result ? "auto" : PAN,
                  // A double click selects the drawing, and a drag that starts on a selection
                  // becomes the browser's own drag and cancels ours.
                  userSelect: "none", WebkitUserSelect: "none" }}
         onPointerDown={onPointerDown} onPointerMove={onPointerMove}
         onPointerUp={onPointerUp} onPointerCancel={onPointerCancel}>
      <Ice />
      {!frame && !drag && target && plan && !plan.invalid && <Approach plan={plan} />}
      {/* A draw's plan doesn't depend on the stones, so it stays up while one is dragged. */}
      {!frame && drawAt && <Approach plan={plan} />}
      {drawn}
      {!frame && !drag && target && <Impact target={target} impactAngle={impactAngle} />}
      {!frame && drawAt && <DrawTarget at={drawAt} approach={plan.approach} />}
      {ghosts.length > 0 && <Ghosts ghosts={ghosts} />}
    </svg>
  );
}
