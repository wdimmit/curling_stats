/* Chart C, lines on the ice: one turn group's throws as a Slide panel and a
 * Release panel side by side, each throw drawn from the hack to its own
 * broom. The geometry is core's (spreadPanel, tested under node) and so are
 * the words (summaryWords, halfWords); this maps them to SVG. The ice is
 * painted in literal colours, as My shots' charts paint it, so it reads the
 * same in dark mode; the words around it take the page's ink from site.css.
 * While the slide is held back (SLIDE_SHOWN, core/line.mjs) there is no Slide
 * panel, no slide leading into a release line and no set. */
import { DELIVERY_COLORS, PAINT } from "../core/constants.mjs";
import { ON_M, SLIDE_SHOWN } from "../core/line.mjs";
import { setParts } from "../core/practice.mjs";
import { groupSummary, halfWords, SPREADBOX, spreadPanel, summaryWords } from "../core/practiceshots.mjs";

// Navy before the release, gold after: the delivery chart's colours.
const INK = { slide: DELIVERY_COLORS.before, release: DELIVERY_COLORS.after };
const OPACITY = { slide: 0.45, release: 0.5 };
const TITLE = { slide: "Slide", release: "Release" };
// Across the panel: wide/narrow in a turn's frame, else the thrower's left/right.
const SIDES = { turn: ["Narrow", "Wide"], hand: ["Left", "Right"] };
// The on-the-broom patch, ±ON_M, at the panel's own scale.
const PX_PER_IN = (SPREADBOX.w / 2 - SPREADBOX.pad) / SPREADBOX.reachIn;
const ON_PX = (ON_M / 0.0254) * PX_PER_IN;

const capital = s => s.charAt(0).toUpperCase() + s.slice(1);

/* A throw as the chart may draw it: while the slide is held back, without
 * one, so a release line starts on the hack-to-broom line with nothing
 * leading into it. */
const drawable = t => (SLIDE_SHOWN || !t.line ? t : { ...t, line: { ...t.line, slide: null } });

/* The set under both panels: its typical, then its range unless both ends
 * read the same. In a turn's frame as the card words it (+ wide, − narrow). */
function setWords(set, sides) {
  if (!set) return null;
  const word = m => setParts(m, sides === "turn" ? "right" : null).value;
  const [lo, hi] = [word(set.lo), word(set.hi)];
  return `${word(set.median)}${lo === hi ? "" : ` (${lo} to ${hi})`}`;
}

function Ice({ p }) {
  const { w, h, cx } = p;
  const { top, bottom } = SPREADBOX;
  const ink = INK[p.kind];
  return (
    <svg viewBox={`0 0 ${w} ${h}`} aria-hidden="true">
      <rect x={0.5} y={0.5} width={w - 1} height={h - 1} rx={6} fill={PAINT.ice} stroke={PAINT.iceLine} />
      <rect x={cx - ON_PX} y={top - ON_PX} width={2 * ON_PX} height={2 * ON_PX}
            fill={PAINT.twelve} fillOpacity={0.2} />
      {p.hogs.map((y, i) => (
        <g key={i}>
          <line x1={0} x2={w} y1={y} y2={y} stroke={PAINT.red} strokeOpacity={0.35} strokeWidth={2} />
          <text x={w - 4} y={y - 4} textAnchor="end">hog</text>
        </g>
      ))}
      <line x1={cx} y1={bottom} x2={cx} y2={top} stroke={PAINT.rail} strokeDasharray="4 3" />
      {p.ticks.map(t => (
        <g key={t.x}>
          <line x1={t.x} x2={t.x} y1={top - 12} y2={top - 6} stroke={PAINT.rail} />
          <text x={t.x} y={top - 15} textAnchor="middle">{t.label}</text>
        </g>
      ))}
      {p.leads.map(l => (
        <line key={l.key} x1={l.x1} y1={l.y1} x2={l.x2} y2={l.y2}
              stroke={INK.slide} strokeOpacity={0.25} strokeWidth={1.5} />
      ))}
      {/* Past the edge: drawn to it, dashed, as My shots marks its own. */}
      {p.lines.map(l => (
        <line key={l.key} x1={l.x1} y1={l.y1} x2={l.x2} y2={l.y2} stroke={ink}
              strokeOpacity={OPACITY[p.kind]} strokeWidth={1.5}
              strokeDasharray={l.clipped ? "3 2" : undefined} />
      ))}
      {p.median && <line x1={p.median.x1} y1={p.median.y1} x2={p.median.x2} y2={p.median.y2}
                         stroke={ink} strokeWidth={3} strokeLinecap="round" />}
      <circle cx={cx} cy={top} r={7} fill="none" stroke={PAINT.accent} strokeWidth={2} />
      <rect x={cx - 5} y={bottom - 2} width={10} height={6} rx={1} fill={PAINT.accent} />
      <text x={cx + 9} y={bottom + 5}>hack</text>
    </svg>
  );
}

function Panel({ p, typical, sides }) {
  const [left, right] = SIDES[sides === "hand" ? "hand" : "turn"];
  return (
    <div className="spread-panel">
      <dl className="shotsum">
        <div><dt className={p.kind}>{TITLE[p.kind]}</dt><dd>{typical}</dd></div>
      </dl>
      <div className="spread-sides"><span>← {left}</span><span>{right} →</span></div>
      <Ice p={p} />
      <p className="spread-half">{capital(halfWords(p.half, sides))}</p>
    </div>
  );
}

/* ``throws`` are one group's, ``sides`` its frame: "turn" or "hand". */
export function SpreadChart({ throws, sides }) {
  const kinds = SLIDE_SHOWN ? ["slide", "release"] : ["release"];
  const drawn = throws.map(drawable);
  const panels = kinds.map(k => spreadPanel(drawn, k));
  if (!panels.some(p => p.lines.length)) {
    return <p className="muted shotchart-none">
      No throw here has a {SLIDE_SHOWN ? "slide or release" : "release"} line.</p>;
  }
  const sum = groupSummary(throws);
  const words = summaryWords(sum, sides);
  const set = SLIDE_SHOWN ? setWords(sum.set, sides) : null;
  const missing = SLIDE_SHOWN ? panels[0].missing : 0;
  const clipped = panels.some(p => p.lines.some(l => l.clipped));
  const stretch = panels.find(p => p.lines.length).stretch;
  const label = [`${SLIDE_SHOWN ? "Slide and release" : "Release"} lines on the ice.`,
    ...panels.map(p => `${TITLE[p.kind]}, typical ${words[p.kind]}, ${halfWords(p.half, sides)}.`),
    set ? `Set ${set}.` : "",
    missing ? `${missing} with no slide read.` : ""].filter(Boolean).join(" ");
  return (
    <figure className="spread" role="img" aria-label={label}>
      {panels.map(p => <Panel key={p.kind} p={p} typical={words[p.kind]} sides={sides} />)}
      {set && <p className="spread-set"><b>Set</b> {set}</p>}
      <figcaption>
        Every throw&apos;s line, hack at the bottom, its own broom at the top. Across is
        stretched ×{stretch}. The bold line is the middle throw.
        {missing ? ` ${missing} with no slide read.` : ""}
        {clipped ? " Dashed: further out than the edge." : ""}
      </figcaption>
    </figure>
  );
}
