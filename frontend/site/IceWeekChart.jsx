/* One panel of the weekly ice report (IceWeekly.jsx): a reading's level week
 * by week, on the y axis every panel shares.
 *
 * x is the week's date, so a week with no games leaves a gap, and the lines
 * break there as they do at a week too short for a figure. A sheet's panel
 * draws its own line in blue, each week's likely range as a whisker, over the
 * all-sheets line in grey. A week still being played or processed is a hollow
 * point marked "so far". A week read from the club's cameras, wholly or in
 * part, has a light band behind it, named under the axis. Drawn at the
 * figure's own width, so text and marks keep their size on a phone. Hover,
 * tap or focus a week for its numbers; the page's tables hold them all too.
 * The pointer picks the week nearest it by x, however many the season has:
 * one layer takes every pointer event, so a phone's tap adjustment can't hand
 * it to a neighbour. Each week also has a focusable strip, reaching to the
 * midpoints with its neighbours, for the keyboard.
 * Once the weeks are closer than a dot is wide, only the dots that say
 * something are drawn: the newest, so far, a lone week, and the one shown. */
import { useEffect, useLayoutEffect, useRef, useState } from "react";

const DAY_MS = 86400000;
export const INPUT_LABEL = { cameras: "cameras", mixed: "part cameras" };

/* "Nov 8", from the Sunday's date. */
export const weekName = w => new Date(`${w}T12:00:00`)
  .toLocaleDateString("en-US", { month: "short", day: "numeric" });
export const f1 = v => (Math.round(v * 10) / 10).toFixed(1);
/* "−1.2", "+0.5", "0.0". */
export const signed = v => {
  const n = Math.round(v * 10) / 10;
  return `${n < 0 ? "−" : n > 0 ? "+" : ""}${Math.abs(n).toFixed(1)}`;
};

/* The element's width in CSS pixels, kept as it changes. */
function useWidth(fallback) {
  const ref = useRef(null);
  const [w, setW] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width) || fallback));
    ro.observe(el);
    return () => ro.disconnect();
  }, [fallback]);
  return [ref, w];
}

const STEPS = [0.5, 1, 2, 5, 10, 20, 50, 100];
const MAX_TICKS = 7;

/* One y scale for every panel, around every figure and range: the ends on a
 * round step, a tick at each, at most seven. null when no week has a figure. */
export function scaleFor(panels) {
  const vals = panels.flatMap(p => p.cells.flatMap(c => (c.level == null ? [] : [c.level, c.lo, c.hi])));
  if (!vals.length) return null;
  const min = Math.min(...vals), max = Math.max(...vals);
  const fit = step => {
    const lo = Math.floor(min / step) * step;
    const hi = Math.max(Math.ceil(max / step) * step, lo + step);
    const n = Math.round((hi - lo) / step) + 1;
    return { lo, hi, ticks: Array.from({ length: n }, (_, i) => lo + i * step) };
  };
  return STEPS.map(fit).find(f => f.ticks.length <= MAX_TICKS) || fit(STEPS[STEPS.length - 1]);
}

const tickText = v => (Number.isInteger(v) ? String(v) : v.toFixed(1));

/* Each week's place along x, in weeks from the first. */
const placesOf = weeks => {
  const day = w => Date.parse(`${w}T00:00:00Z`) / DAY_MS;
  return weeks.map(w => Math.round((day(w.week) - day(weeks[0].week)) / 7));
};

/* The runs of weeks a line joins: broken at a week with no figure, and at a
 * week with no games between two that have one. */
function runsOf(cells, place) {
  const out = [];
  let run = null;
  cells.forEach((c, i) => {
    if (c?.level == null) { run = null; return; }
    if (!run || place[i] - place[run[run.length - 1]] > 1) out.push(run = []);
    run.push(i);
  });
  return out;
}

/* Back-to-back weeks with the same camera label share one band. */
function bandsOf(weeks, place) {
  const out = [];
  weeks.forEach((w, i) => {
    const label = INPUT_LABEL[w.input];
    if (!label) return;
    const prev = out[out.length - 1];
    if (prev && prev.label === label && place[i] - place[prev.to] === 1) prev.to = i;
    else out.push({ from: i, to: i, label, input: w.input });
  });
  return out;
}

const H = 172, L = 30, R = 40, T = 12, PAD = 12;
const LABEL_GAP = 44;           // px a week's date label needs
const DOT_GAP = 14;             // px between weeks below which most dots go
const BAND_CHAR = 5.6;          // px per character of an 11px band label

/* The week's numbers, centred on the week's x (`cx`, in the svg's units,
 * which are CSS pixels): above the chart, or below it when there is no room
 * above. Placed after every render, once it has a size, so it follows its
 * week as the page scrolls. */
function Tip({ svg, cx, children }) {
  const ref = useRef(null);
  useLayoutEffect(() => {
    const el = ref.current, r = svg.getBoundingClientRect(), t = el.getBoundingClientRect();
    let left = r.left + cx - t.width / 2, top = r.top - t.height - 8;
    left = Math.max(8, Math.min(left, window.innerWidth - t.width - 8));
    if (top < 8) top = r.bottom + 8;
    Object.assign(el.style, { left: `${left}px`, top: `${top}px`, visibility: "visible" });
  });
  return <div className="weektip" ref={ref} role="tooltip">{children}</div>;
}

export function IceWeekChart({ title, readingName, weeks, cells, club, scale }) {
  const [box, W] = useWidth(300);
  const [at, setAt] = useState(null);           // { i, svg }: the week shown
  // The tip follows its week as the page scrolls (focusing a week scrolls it
  // into view), and a tap anywhere else puts it away.
  const shownWeek = at?.i;
  useEffect(() => {
    if (shownWeek == null) return undefined;
    const follow = () => setAt(a => (a ? { ...a } : a));
    const away = e => { if (!box.current?.contains(e.target)) setAt(null); };
    addEventListener("scroll", follow, { passive: true, capture: true });
    addEventListener("pointerdown", away, true);
    return () => {
      removeEventListener("scroll", follow, { capture: true });
      removeEventListener("pointerdown", away, true);
    };
  }, [shownWeek, box]);

  if (!scale) return <p className="muted">Too few games for a figure yet.</p>;
  const place = placesOf(weeks);
  const last = place[place.length - 1];
  const bands = bandsOf(weeks, place);
  const B = bands.length ? 38 : 24;
  const span = W - L - R - 2 * PAD;
  const step = last ? span / last : span;
  const x = i => L + PAD + (last ? place[i] * step : span / 2);
  const y = v => T + ((scale.hi - v) * (H - T - B)) / (scale.hi - scale.lo);
  const every = Math.max(1, Math.ceil(LABEL_GAP / step));
  const pts = (cs, run) => run.map(i => `${x(i)},${y(cs[i].level)}`).join(" ");
  const newest = cells.reduce((m, c, i) => (c.level == null ? m : i), -1);
  // A week's keyboard strip runs to the midpoints with its neighbours.
  const from = i => (i === 0 ? 0 : (x(i - 1) + x(i)) / 2);
  const to = i => (i === weeks.length - 1 ? W : (x(i) + x(i + 1)) / 2);
  const seriesRuns = runsOf(cells, place), clubRuns = club ? runsOf(club, place) : [];
  const lone = runs => new Set(runs.filter(run => run.length === 1).map(run => run[0]));
  const loneSeries = lone(seriesRuns), loneClub = lone(clubRuns);
  const dense = step < DOT_GAP;
  const dotted = (c, i, lones, end) => !dense || c.soFar || at?.i === i || i === end || lones.has(i);

  // Band labels under the dates, kept inside the figure and off each other.
  let right = -Infinity;
  const bandLabels = bands.map(b => {
    const w = b.label.length * BAND_CHAR;
    let cx = (x(b.from) + x(b.to)) / 2;
    cx = Math.max(w / 2, Math.min(cx, W - w / 2));
    if (cx - w / 2 < right + 6) cx = Math.min(right + 6 + w / 2, W - w / 2);
    right = cx + w / 2;
    return { ...b, cx };
  });

  const words = i => {
    const c = cells[i], cl = club?.[i], wk = weeks[i];
    const parts = [`${title}, week of ${weekName(wk.week)}${wk.soFar ? " so far" : ""}`];
    parts.push(c.level == null ? "too few games for a figure"
                               : `${f1(c.level)} in, likely ${f1(c.lo)} to ${f1(c.hi)}`);
    if (cl?.level != null) parts.push(`all sheets ${f1(cl.level)} in`);
    parts.push(`${c.rocks} rocks, ${c.games} games`);
    if (INPUT_LABEL[wk.input]) parts.push(INPUT_LABEL[wk.input]);
    return parts.join("; ");
  };
  const show = (i, e) => setAt({ i, svg: e.currentTarget.ownerSVGElement });
  const nearest = e => {
    const px = e.clientX - e.currentTarget.ownerSVGElement.getBoundingClientRect().left;
    return weeks.reduce((m, _, i) => (Math.abs(x(i) - px) < Math.abs(x(m) - px) ? i : m), 0);
  };
  const point = e => {
    const i = nearest(e);
    if (at?.i !== i) show(i, e);
  };
  const shown = at && cells[at.i];
  const shownClub = at && club?.[at.i];

  return (
    <div className="chart" ref={box}>
      <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="group"
           aria-label={`${title}, ${readingName} by week`}>
        {bands.map(b => (
          <rect key={b.from} className={`band ${b.input}`} x={Math.max(L, x(b.from) - step / 2)}
                width={Math.min(W - 4, x(b.to) + step / 2) - Math.max(L, x(b.from) - step / 2)}
                y={T - 6} height={H - B - T + 8} />
        ))}
        {scale.ticks.map(v => (
          <g key={v}>
            <line className="gridline" x1={L} x2={W - R + 8} y1={y(v)} y2={y(v)} />
            <text x={L - 6} y={y(v) + 4} textAnchor="end">{tickText(v)}</text>
          </g>
        ))}
        {weeks.map((w, i) => ((last - place[i]) % every === 0 ? (
          <text key={w.week} x={x(i)} y={H - B + 16} textAnchor="middle">{weekName(w.week)}</text>
        ) : null))}
        {bandLabels.map(b => (
          <text key={b.from} className="bandlabel" x={b.cx} y={H - 6} textAnchor="middle">{b.label}</text>
        ))}
        {at ? <line className="cross" x1={x(at.i)} x2={x(at.i)} y1={T - 6} y2={H - B + 2} /> : null}
        {club ? (
          <g className="ref">
            {clubRuns.map(run => <polyline key={run[0]} points={pts(club, run)} />)}
            {club.map((c, i) => (c.level == null || !dotted(c, i, loneClub, -1) ? null : (
              <circle key={i} className={c.soFar ? "hollow" : undefined} cx={x(i)} cy={y(c.level)} r={3.5} />
            )))}
          </g>
        ) : null}
        <g className="series">
          {cells.map((c, i) => (c.level == null ? null : (
            <line key={i} className="whisker" x1={x(i)} x2={x(i)} y1={y(c.lo)} y2={y(c.hi)} />
          )))}
          {seriesRuns.map(run => <polyline key={run[0]} points={pts(cells, run)} />)}
          {cells.map((c, i) => (c.level == null || !dotted(c, i, loneSeries, newest) ? null : (
            <circle key={i} className={c.soFar ? "hollow" : undefined} cx={x(i)} cy={y(c.level)}
                    r={at?.i === i ? 5.5 : 4.5} />
          )))}
        </g>
        {newest >= 0 ? (
          <text className="end" x={x(newest) + 9} y={y(cells[newest].level) + 4}>{f1(cells[newest].level)}</text>
        ) : null}
        {cells.map((c, i) => {
          if (c.level == null || !c.soFar) return null;
          if (i === newest) {
            const below = y(c.level) + 20;
            return <text key={i} className="sofar" x={x(i) + 9}
                         y={below > H - B - 2 ? y(c.level) - 11 : below}>so far</text>;
          }
          return <text key={i} className="sofar" x={x(i)} y={y(c.hi) - 7} textAnchor="middle">so far</text>;
        })}
        <rect className="hit" x={0} y={0} width={W} height={H} onPointerMove={point} onPointerDown={point}
              onPointerLeave={e => { if (e.pointerType === "mouse") setAt(null); }} />
        {weeks.map((w, i) => (
          <rect key={w.week} className="week" x={from(i)} y={0} width={to(i) - from(i)} height={H}
                tabIndex={0} aria-label={words(i)} onFocus={e => show(i, e)} onBlur={() => setAt(null)} />
        ))}
      </svg>
      {shown ? (
        <Tip svg={at.svg} cx={x(at.i)} key={at.i}>
          <div className="t">
            Week of {weekName(weeks[at.i].week)}{weeks[at.i].soFar ? " · so far" : ""}
            {INPUT_LABEL[weeks[at.i].input] ? ` · ${INPUT_LABEL[weeks[at.i].input]}` : ""}
          </div>
          {shown.level == null ? <div className="t">{title}: too few games</div> : (
            <>
              <div className="row"><i className="series" /><b>{f1(shown.level)} in</b> {title}</div>
              <div className="t">likely {f1(shown.lo)} to {f1(shown.hi)} in</div>
            </>
          )}
          {shownClub?.level != null ? (
            <div className="row"><i className="ref" /><b>{f1(shownClub.level)} in</b> All sheets</div>
          ) : null}
          <div className="t">{shown.rocks} rocks · {shown.games} games</div>
        </Tip>
      ) : null}
    </div>
  );
}
