/* My shots' two charts for one group of rocks: where each crossed the broom
 * against its weight, and every delivery laid over the others. The geometry
 * is core's (missScatter, deliveryOverlay), tested under node; this maps it to
 * SVG. The plot is painted as ice in literal colours, as the viewer paints
 * it, so it reads the same in dark mode; the words around it take the page's
 * own ink from site.css. */
import { useId } from "react";
import { PAINT } from "../core/constants.mjs";
import { deliveryOverlay } from "../core/delivery.mjs";
import { missScatter } from "../core/myshots.mjs";

// useId's characters are not all allowed in a url(#…) reference.
const useClipId = () => "clip" + useId().replace(/[^A-Za-z0-9_-]/g, "");
const RELEASE_TICK = 4;            // px each side of a path

function Plot({ plot }) {
  return <rect x={plot.x} y={plot.y} width={plot.w} height={plot.h}
               fill={PAINT.ice} stroke={PAINT.iceLine} />;
}

function Sides({ sides }) {
  return sides.map(s => (
    <text key={s.text} x={s.x} y={s.y} textAnchor={s.anchor} className="sc-side">{s.text}</text>
  ));
}

/* Two or three choices in a row, one pressed: which chart, which line. */
export function ChartSwitch({ value, onChange, options, label }) {
  return (
    <div className="chart-switch" role="group" aria-label={label}>
      {options.map(([v, text]) => (
        <button type="button" key={v} aria-pressed={v === value} onClick={() => onChange(v)}>{text}</button>
      ))}
    </div>
  );
}

const LINE_KEYS = [["slide", "slide_m"], ["release", "release_m"], ["final", "miss_m"]];

/* One rock on the dot chart: its slide, release and final on its own split's
 * row, joined, the line the chart shows ringed. */
function ScatterRock({ g, sel, which }) {
  if (!Number.isFinite(sel.nums.split_s)) return null;
  const at = LINE_KEYS.map(([key, k]) => ({ key, k, ...g.place(sel.nums[k], sel.nums.split_s) }));
  const [s, r, f] = at;
  return (
    <g className="sc-rock">
      <line x1={s.x} y1={s.y} x2={r.x} y2={r.y} stroke={PAINT.accent} strokeWidth={1.5} />
      <line x1={r.x} y1={r.y} x2={f.x} y2={f.y} stroke={PAINT.accent} strokeWidth={1.5} strokeDasharray="3 2" />
      {at.map(p => (
        <circle key={p.key} cx={p.x} cy={p.y} r={p.k === which ? 7.5 : 6} style={{ fill: `var(--l-${p.key})` }}
                stroke={p.k === which ? PAINT.accent : PAINT.ice} strokeWidth={2}
                strokeDasharray={p.clipped ? "2 2" : undefined} />
      ))}
    </g>
  );
}

/* The group's dots. `which` picks the line every dot shows (today's chart is
 * the final, `miss_m`); with `sel`, a drawn row, the others fade and that rock
 * is drawn on top, and the rock view writes its own caption. */
export function MissScatter({ rows, turn, which = "miss_m", sel = null }) {
  const g = missScatter(rows, turn, undefined, which);
  if (!g.points.length) {
    return <p className="muted shotchart-none">No rock here was both measured at the broom and timed.</p>;
  }
  const { plot } = g;
  return (
    <figure className="shotchart">
      <svg viewBox={`0 0 ${g.w} ${g.h}`} role="img"
           aria-label={`Where ${g.points.length} rocks crossed the broom, against their weight`}>
        <Plot plot={plot} />
        <rect x={g.band.x} y={g.band.y} width={g.band.w} height={g.band.h}
              fill={PAINT.twelve} fillOpacity={0.14} />
        {g.xTicks.map(t => (
          <g key={t.x}>
            <line x1={t.x} x2={t.x} y1={plot.y} y2={plot.y + plot.h}
                  stroke={t.zero ? PAINT.rail : PAINT.iceLine} />
            {t.label && <text x={t.x} y={plot.y + plot.h + 13} textAnchor="middle">{t.label}</text>}
          </g>
        ))}
        {g.yTicks.map(t => (
          <g key={t.y}>
            <line x1={plot.x} x2={plot.x + plot.w} y1={t.y} y2={t.y} stroke={PAINT.iceLine}
                  strokeDasharray="2 3" />
            <text x={plot.x - 5} y={t.y + 4} textAnchor="end">{t.label}</text>
          </g>
        ))}
        <Sides sides={g.sides} />
        <text x={plot.x + plot.w / 2} y={g.h - 4} textAnchor="middle" className="sc-axis">{g.xLabel}</text>
        {g.points.map(p => (
          <a key={p.key} href={p.href || undefined}>
            {/* Past the edge: drawn on it, as a ring that says it is further. */}
            <circle cx={p.cx} cy={p.cy} r={p.clipped ? 6 : 4.5}
                    fill={p.clipped || p.hollow ? PAINT.ice : PAINT.accent} stroke={PAINT.accent}
                    strokeWidth={1.5} strokeDasharray={p.clipped ? "2 2" : undefined}
                    opacity={sel ? 0.28 : 0.8} />
          </a>
        ))}
        {sel && <ScatterRock g={g} sel={sel} which={which} />}
      </svg>
      {!sel && <figcaption>
        Where each rock crossed the broom, by its weight: heavier at the top, {g.yLabel} down
        the side. The band is on the broom. Hollow: the split is estimated.
        {g.clipped ? ` Dashed: further out than the edge.` : ""}
        {g.skipped ? ` ${g.skipped} not plotted.` : ""}
      </figcaption>}
    </figure>
  );
}

/* One rock on the deliveries: its path in ink, where it let go, and its three
 * lines heading off toward the broom as far as the chart reaches. */
function OverlayRock({ g, sel }) {
  const pt = p => g.place(p.dx, p.yp);
  const pts = sel.path?.pts || [];
  const L = sel.lines;
  return (
    <g className="sc-rock">
      {L && LINE_KEYS.filter(([key]) => L[key]).map(([key]) => {
        const a = pt(L[key].from), b = pt(L[key].to);
        return <line key={key} x1={a.x} y1={a.y} x2={b.x} y2={b.y} style={{ stroke: `var(--l-${key})` }} strokeWidth={2} />;
      })}
      {pts.length > 1 && <polyline points={pts.map(p => { const q = pt(p); return `${q.x},${q.y}`; }).join(" ")}
                                   fill="none" stroke={PAINT.accent} strokeWidth={3} strokeLinejoin="round" strokeLinecap="round" />}
      {L?.release && !L.release.estimated && (() => { const q = pt(L.release.from);
        return <circle cx={q.x} cy={q.y} r={5} style={{ fill: "var(--l-release)" }} stroke={PAINT.ice} strokeWidth={2} />; })()}
    </g>
  );
}

/* The group's deliveries. With `sel`, a drawn row, the others fade and that
 * rock is drawn over them, and the rock view writes its own caption. */
export function DeliveryOverlay({ rows, turn, sel = null }) {
  const clip = useClipId();
  const paths = rows.filter(r => r.path).map(r => ({
    key: r.key, pts: r.path.pts, start: r.path.start, release: r.path.release }));
  if (!paths.length) return <p className="muted shotchart-none">No rock here has a delivery path.</p>;
  const g = deliveryOverlay(paths, turn);
  const { plot } = g;
  const released = g.rocks.some(r => r.release);
  return (
    <figure className="shotchart">
      <svg viewBox={`0 0 ${g.w} ${g.h}`} role="img"
           aria-label={`${g.n} deliveries, each measured off its own line to the broom`}>
        <defs>
          <clipPath id={clip}><rect x={plot.x} y={plot.y} width={plot.w} height={plot.h} /></clipPath>
        </defs>
        <Plot plot={plot} />
        <g clipPath={`url(#${clip})`}>
          {g.lines.map(q => <line key={q.kind} x1={q.x1} y1={q.y1} x2={q.x2} y2={q.y2}
                                  stroke={PAINT.iceLine} strokeWidth={q.kind === "hog" ? 2 : 1} />)}
          <line x1={g.aim.x1} y1={g.aim.y1} x2={g.aim.x2} y2={g.aim.y2}
                stroke={PAINT.rail} strokeDasharray="4 3" />
          {g.rocks.map(r => (
            <g key={r.key}>
              <polyline points={r.d} fill="none" stroke={PAINT.accent} strokeOpacity={sel ? 0.18 : 0.28}
                        strokeWidth={1.3} strokeLinejoin="round" />
              {r.start && <circle cx={r.start.x} cy={r.start.y} r={2.2} fill={PAINT.accent} fillOpacity={0.5} />}
              {/* Where the hand let go: a tick across the path, as the
                  rock's own chart marks it, but unnamed -- the spread is
                  what shows. Drawn about its point, as the start dot is. */}
              {r.release && <line x1={-RELEASE_TICK} y1={0} x2={RELEASE_TICK} y2={0}
                                  transform={`translate(${r.release.x} ${r.release.y})`}
                                  stroke={PAINT.accent} strokeWidth={1.6} strokeLinecap="round" />}
            </g>
          ))}
          {g.median && <polyline points={g.median} fill="none" stroke={PAINT.four} strokeWidth={2.5}
                                 strokeLinejoin="round" />}
          {sel && <OverlayRock g={g} sel={sel} />}
        </g>
        {g.labels.map(l => <text key={l.kind} x={l.x} y={l.y} textAnchor={l.anchor}>{l.text}</text>)}
        {/* A tick every 3 in, a figure every 6 or 12. */}
        {g.ticks.map(t => (
          <g key={t.key}>
            <line x1={t.x1} y1={t.y1} x2={t.x2} y2={t.y2} className="sc-tick" />
            {t.label && <text x={t.lx} y={t.ly} textAnchor="middle">{t.label}</text>}
          </g>
        ))}
        <Sides sides={g.sides} />
      </svg>
      {!sel && <figcaption>
        Every delivery, hack to past the hog line, in inches off its own line from the
        foothold to the broom: straight up the dashed line is dead on. Blue is the
        median. Across is stretched ×{g.stretch}.
        {released ? " A tick across a path is where the hand let go." : ""}
      </figcaption>}
    </figure>
  );
}
