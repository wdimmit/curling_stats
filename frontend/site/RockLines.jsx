/* One rock's three lines, over My shots: the slide, the release and the final,
 * each read where it reaches the skip's broom, in a sentence, three numbers and
 * a picture; under them the rock among the rest of its turn group, on that
 * group's two charts. Spec: docs/superpowers/specs/2026-12-04-rock-lines-design.md.
 *
 * Every word and shape is core's (core/rocklines.mjs); this lays them out. A
 * phone gets it full-screen and one panel at a time; from 640 px it is a panel
 * over the page with both pictures side by side (site.css). */
import { useEffect, useRef, useState } from "react";
import {
  ICE, STEPS, drawable, groupNoun, iceGeometry, lineGlyph, onScatter, rockWords, sideSwipe, stepKey, stepsGeometry,
  turnSpread,
} from "../core/rocklines.mjs";
import { rockClip } from "../core/myshots.mjs";
import { reportUrl } from "../runtime/plays.mjs";
import { ClipPlayer } from "./clip.jsx";
import { ChartSwitch, DeliveryOverlay, MissScatter } from "./ShotCharts.jsx";

const lineColor = key => `var(--l-${key})`;
const FIELD = { final: "miss_m", release: "release_m", slide: "slide_m" };

/* The rock row's way in: a small picture of the three lines, then "Lines". */
export function LinesButton({ row, onOpen }) {
  const g = lineGlyph(row);
  return (
    <button type="button" className="lines" onClick={e => onOpen(row.key, e.currentTarget)}
            aria-label={`Lines for end ${row.end}, rock ${row.number}`}>
      <svg width={g.w} height={g.h} viewBox={`0 0 ${g.w} ${g.h}`} aria-hidden="true">
        <line x1={g.c} x2={g.c} y1={0} y2={g.h} className="lg-broom" />
        <line x1={g.x1} x2={g.x2} y1={7} y2={7} className="lg-join" />
        {g.dots.map(d => <circle key={d.key} cx={d.x} cy={7} r={3.6} style={{ fill: lineColor(d.key) }} />)}
      </svg>
      Lines
    </button>
  );
}

function Ice({ row, hi }) {
  const g = iceGeometry(row);
  const fade = key => (hi && hi !== key ? 0.18 : 1);
  return (
    <figure className="rv-fig">
      <svg viewBox={`0 0 ${ICE.w} ${ICE.h}`} role="img" aria-label="The rock's three lines, from above">
        {g.rungs.map(r => (
          <g key={r.label}>
            <line x1={0} x2={ICE.w} y1={r.y} y2={r.y} className="rv-rung" />
            <text x={6} y={r.y - 4}>{r.label}</text>
          </g>
        ))}
        <line x1={g.aim.x1} y1={g.aim.y1} x2={g.aim.x2} y2={g.aim.y2} className="rv-aim" />
        <circle cx={g.broom.x} cy={g.broom.y} r={5} className="rv-broom" />
        <text x={8} y={16}>← {g.sides[0]}</text>
        <text x={ICE.w - 8} y={16} textAnchor="end">{g.sides[1]} →</text>
        {g.lines.map(l => (
          <g key={l.key} opacity={fade(l.key)}>
            <line x1={l.x1} y1={l.y1} x2={l.x2} y2={l.y2} style={{ stroke: lineColor(l.key) }}
                  strokeWidth={hi === l.key ? 3 : 2} />
            <circle cx={l.x2} cy={l.y2} r={4.5} style={{ fill: lineColor(l.key) }} className="rv-dot" />
          </g>
        ))}
        {g.path && <polyline points={g.path} className="rv-path" />}
        {g.release && (
          <g>
            <circle cx={g.release.x} cy={g.release.y} r={5} style={{ fill: lineColor("release") }} className="rv-dot" />
            <text x={g.release.x + 9} y={g.release.y + 4} className="rv-lab">let go</text>
          </g>
        )}
        {g.labels.map(l => (
          <text key={l.key} x={l.x} y={l.y} textAnchor="middle" className="rv-name" opacity={l.key === "broom" ? 1 : fade(l.key)}
                style={l.key === "broom" ? undefined : { fill: lineColor(l.key) }}>{l.text}</text>
        ))}
      </svg>
      <figcaption>{g.caption}</figcaption>
    </figure>
  );
}

function Steps({ row, hi }) {
  const g = stepsGeometry(row);
  const fade = key => (hi && hi !== key ? 0.25 : 1);
  return (
    <figure className="rv-fig">
      <svg viewBox={`0 0 ${STEPS.w} ${STEPS.h}`} role="img" aria-label="The miss, step by step">
        {g.ticks.map(t => (
          <g key={t.x}>
            <line x1={t.x} x2={t.x} y1={14} y2={g.axisY} className={t.label === "broom" ? "rv-zero" : "rv-rung"} />
            {t.label && <text x={t.x} y={g.axisY + 15} textAnchor="middle">{t.label}</text>}
          </g>
        ))}
        <text x={14} y={STEPS.h - 6}>← {g.sides[0]}</text>
        <text x={STEPS.w - 14} y={STEPS.h - 6} textAnchor="end">{g.sides[1]} →</text>
        {g.band && <rect x={g.band.x1} y={g.band.y - 12} width={g.band.x2 - g.band.x1} height={24} rx={4}
                         style={{ fill: lineColor("release") }} opacity={0.15} />}
        {g.bars.map((b, i) => (
          <g key={b.key} opacity={fade(b.key)}>
            <rect x={b.x1} y={b.y - 9} width={b.width} height={18} rx={4} style={{ fill: lineColor(b.key) }}
                  opacity={i === 0 ? 0.35 : b.faint ? 0.3 : 0.85} />
            <circle cx={b.end} cy={b.y} r={6} style={{ fill: lineColor(b.key) }} className="rv-dot" />
            <text x={b.tx} y={b.y - 13} textAnchor={b.anchor} className="rv-lab">{b.label}</text>
            <text x={b.tx} y={b.y + 5} textAnchor={b.anchor}>{b.words}</text>
            {i < 2 && <line x1={b.end} x2={b.end} y1={b.y + 9} y2={g.bars[i + 1].y - 9} className="rv-join" />}
          </g>
        ))}
      </svg>
      <figcaption>Start where the slide was aimed, add what the hand did at the release, then the curl before the hog.</figcaption>
    </figure>
  );
}

/* The rock `rowKey` of `group` (shotGroups'), over the page. ‹ ›, the arrow
 * keys and a sideways swipe call `onMove(key, ±1)` with the rock that step
 * reaches, round the group's drawable rocks; ‹ My shots and Esc call `onClose`. */
export function RockView({ group, rowKey, dir = 0, onMove, onClose, clips, player }) {
  const yours = !player;
  const keys = group.rows.filter(drawable).map(r => r.key);
  const row = group.drawn.find(r => r.key === rowKey);
  const raw = group.rows.find(r => r.key === rowKey);
  // Per rock: a new rock starts with nothing lit and its clip shut.
  const [lit, setLit] = useState({ key: null, line: null });
  const [clipFor, setClipFor] = useState(null);
  const [panel, setPanel] = useState("ice");
  const [form, setForm] = useState("dots");
  const [which, setWhich] = useState("final");
  const closeRef = useRef(null);
  const clipRef = useRef(null);
  const start = useRef(null);
  const onStep = d => { if (keys.length) onMove(stepKey(keys, rowKey, d), d); };
  const stepRef = useRef(onStep);
  stepRef.current = onStep;

  useEffect(() => { closeRef.current?.focus(); }, []);
  // ▶ Clip opens the clip under the picture, past a phone's first screen: bring it up.
  useEffect(() => {
    if (clipFor !== rowKey) return;
    const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
    clipRef.current?.scrollIntoView({ block: "start", behavior: smooth ? "smooth" : "auto" });
  }, [clipFor, rowKey]);
  useEffect(() => {
    const onKey = e => {
      // Not a key the clip's player or a field is using, nor a browser shortcut.
      if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      if (/^(INPUT|TEXTAREA|SELECT|VIDEO|AUDIO)$/.test(e.target?.tagName)) return;
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowRight") stepRef.current(1);
      else if (e.key === "ArrowLeft") stepRef.current(-1);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [onClose]);

  if (!row || !drawable(row)) return null;
  const hi = lit.key === rowKey ? lit.line : null;
  const w = rockWords(row, { yours });
  const noun = groupNoun(group);
  const clip = raw && rockClip(raw, clips?.[raw.sourceId]);
  const clipOpen = clip && clipFor === rowKey;
  const spread = turnSpread(group.drawn, row, which, { yours, noun });
  const i = keys.indexOf(rowKey);

  return (
    <div className="rockview" role="dialog" aria-modal="true" aria-labelledby="rv-title">
      <div className="rv-sheet">
        <div className="rv-bar">
          <button type="button" ref={closeRef} onClick={onClose}>‹ My shots</button>
          <div className="rv-nav">
            <button type="button" aria-label="Previous rock" onClick={() => onStep(-1)}>‹</button>
            <span>{i + 1} of {keys.length}</span>
            <button type="button" aria-label="Next rock" onClick={() => onStep(1)}>›</button>
          </div>
        </div>
        <div className="rv-body" key={rowKey} data-dir={dir}
             onPointerDown={e => {
               // A finger swipes; a mouse drag is selecting the words.
               if (e.pointerType === "mouse") return;
               start.current = { x: e.clientX, y: e.clientY };
             }}
             onPointerUp={e => {
               const s = start.current;
               start.current = null;
               const d = s ? sideSwipe(e.clientX - s.x, e.clientY - s.y) : 0;
               if (d) onStep(d);
             }}>
          <div className="rv-head">
            <h2 id="rv-title">{w.title}</h2>
            <p className="muted">{w.sub}</p>
          </div>
          <p className="rv-story">
            {w.sentence.map((s, k) => (s.line ? <span key={k} className={`k ${s.line}`}>{s.text}</span> : s.text))}
          </p>
          <div className="rv-three">
            {w.three.map(t => (
              <button type="button" key={t.key} aria-pressed={hi === t.key}
                      onClick={() => setLit({ key: rowKey, line: hi === t.key ? null : t.key })}>
                <span className="rv-tl"><i style={{ background: lineColor(t.key) }} />{t.label}</span>
                <span className="rv-tv">{t.value}</span>
                <span className="rv-ts">{t.sub}</span>
              </button>
            ))}
          </div>
          <ChartSwitch value={panel} onChange={setPanel} label="Picture"
                       options={[["ice", "From above"], ["steps", "Step by step"]]} />
          <div className="rv-panels" data-show={panel}>
            <Ice row={row} hi={hi} />
            <Steps row={row} hi={hi} />
          </div>
          {clipOpen && (
            <div className="rv-clip" ref={clipRef}>
              <ClipPlayer src={`${reportUrl(raw.sourceId, player)}/clips/${encodeURIComponent(raw.rock)}`}
                          overlay={clip.overlay} burned={clip.burned} />
            </div>
          )}
          <section className="rv-turn" aria-labelledby="rv-turn-h">
            <h3 id="rv-turn-h">Among {yours ? "your" : "their"} {noun}</h3>
            <ChartSwitch value={form} onChange={setForm} label="Chart"
                         options={[["dots", "At the broom"], ["lines", "Deliveries"]]} />
            {form === "dots" && (
              <>
                <ChartSwitch value={which} onChange={setWhich} label="Line"
                             options={[["final", "Final"], ["release", "Release"], ["slide", "Slide"]]} />
                <p className="rv-lead">{spread.words}</p>
                <MissScatter rows={group.drawn} turn={group.turn} which={FIELD[which]} sel={row} />
                <p className="rv-cap">{onScatter(row) ? <>Each grey dot is one of {yours ? "your" : "their"} {noun}, where
                its {which} line crossed the broom, heavier at the top (hog to hog, s). This rock is in colour on
                its own row: slide, release and final, the {which} ringed. The band is on the broom.</>
                  : <>This rock wasn't timed hog to hog, so it has no row on this chart. Each grey dot is one of
                  {yours ? " your" : " their"} {noun}, where its {which} line crossed the broom.</>}</p>
              </>
            )}
            {form === "lines" && (
              <>
                <DeliveryOverlay rows={group.drawn} turn={group.turn} sel={row} />
                <p className="rv-cap">Every delivery, hack to past the hog line, off its own line from the
                foothold to the broom: straight up the dashed line is dead on. Blue is the median. This rock is
                in black, its release the orange dot, with its three lines heading for the broom.</p>
              </>
            )}
          </section>
        </div>
        <div className="rv-actions">
          {clip && (
            <button type="button" className="primary" aria-expanded={!!clipOpen}
                    onClick={() => setClipFor(clipOpen ? null : rowKey)}>▶ Clip</button>
          )}
          {raw?.href && <a className="btn watch" href={raw.href}>Watch ↗</a>}
        </div>
      </div>
    </div>
  );
}

