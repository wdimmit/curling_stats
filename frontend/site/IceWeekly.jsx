/* The ice maker's weekly report: how much the ice curled each week of the
 * season, on all sheets together and on each sheet, and whether a week
 * differs clearly from the week before.
 *
 * The API lists every game of the season with its stored ice rows
 * (service/ice_weekly.py); frontend/core/iceweekly.mjs works out each week's
 * figure, range and change in the browser. That takes about a second a
 * reading on a full season, so it runs after the first paint, once per
 * reading shown.
 *
 * With accounts on it is for people signed in, like /ice. */
import { useEffect, useState } from "react";
import { signIn } from "./auth.js";
import { IceWeekChart, INPUT_LABEL, f1, scaleFor, signed, weekName } from "./IceWeekChart.jsx";
import { READINGS, IceSwitch } from "./iceShared.jsx";
import { signInTrouble } from "./signinState.mjs";
import { Card, Header } from "./ui.jsx";
import { useAuthUser, useResource } from "./useAuth.js";
import { MIN_GAMES, MIN_ROCKS } from "../core/ice.mjs";
import { weekly } from "../core/iceweekly.mjs";

// Each payload's reports, by reading: worked out once, kept for the visit.
const worked = new WeakMap();

// What a reading's cache holds when weekly() threw.
const FAILED = { failed: true };

/* weekly() on `payload` for `field`, or null until it is ready, or FAILED if it
 * threw. It waits a frame, so "Working out the ranges…" is painted first. */
function useWeekly(payload, field) {
  const [, setReady] = useState(0);
  const got = payload ? worked.get(payload)?.get(field) || null : null;
  useEffect(() => {
    if (!payload || got) return undefined;
    let timer = 0;
    const frame = requestAnimationFrame(() => {
      timer = setTimeout(() => {
        if (!worked.has(payload)) worked.set(payload, new Map());
        const byField = worked.get(payload);
        if (!byField.has(field)) {
          try {
            byField.set(field, weekly(payload, field));
          } catch (e) {
            console.error("weekly ice report failed", e);
            byField.set(field, FAILED);
          }
        }
        setReady(n => n + 1);
      }, 0);
    });
    return () => { cancelAnimationFrame(frame); clearTimeout(timer); };
  }, [payload, field, got]);
  return got;
}

const DAYS = { Sun: "Sunday", Mon: "Monday", Tue: "Tuesday", Wed: "Wednesday", Thu: "Thursday",
               Fri: "Friday", Sat: "Saturday" };
const plural = (n, one, many) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const titleOf = panel => (panel.sheet == null ? "All sheets" : `Sheet ${panel.sheet}`);

/* How many of the draws played in both weeks went the same way as the
 * change: "higher in 4 of 9 draws" for a rise, "lower in …" otherwise. */
const drawsOf = c => {
  if (!c.of) return "";
  const up = c.diff != null && c.diff > 0;
  return `${up ? `higher in ${c.higher}` : `lower in ${c.lower}`} of ${c.of} draws`;
};

const WEEK_MS = 7 * 86400000;
// The weeks are Sundays' dates; noon UTC keeps a daylight-saving change out of the sum.
const weekAfter = (from, to) => Date.parse(`${to}T12:00:00Z`) - Date.parse(`${from}T12:00:00Z`) === WEEK_MS;

/* `pending`: games are still being processed somewhere in the season. */
function Summary({ s, pending }) {
  if (!s) {
    return (
      <p className="summary">
        {pending ? "Games are still being processed; the comparison appears when they're done."
          : "There's no complete week before this one to compare with yet."}
      </p>
    );
  }
  const draws = drawsOf(s);
  const tail = draws ? `, ${draws}` : "";
  const soFar = s.soFar ? " · so far" : "";
  const against = weekAfter(s.from, s.to) ? "the week before" : `the week of ${weekName(s.from)}`;
  const head = `Week of ${weekName(s.to)} against ${against}, all sheets: `;
  if (s.diff == null) return <p className="summary">{head}too few games to say{soFar}{tail}.</p>;
  return (
    <p className="summary">
      {head}<b>{signed(s.diff)} in</b>{soFar} (likely {signed(s.lo)} to {signed(s.hi)}){tail}.{" "}
      {s.clear ? (s.diff < 0 ? "Clearly lower." : "Clearly higher.") : "No clear difference."}
    </p>
  );
}

/* A week against the one before: the change and its range, or why there's
 * none, and how many of the draws played in both weeks went the same way. */
function ChangeItem({ c }) {
  const soFar = c.soFar ? " · so far" : "";
  const draws = drawsOf(c);
  return (
    <li className={c.clear ? undefined : "unclear"}>
      <span className="wk">{weekName(c.from)} → {weekName(c.to)}</span>
      {c.diff == null ? (
        <>
          <span className="v">too few games{soFar}</span>
          {draws ? <small>{draws}</small> : null}
        </>
      ) : (
        <>
          <span className="v">{signed(c.diff)} in{soFar}{c.clear ? "" : " · no clear difference"}</span>
          <small>likely {signed(c.lo)} to {signed(c.hi)}{draws ? ` · ${draws}` : ""}</small>
        </>
      )}
    </li>
  );
}

const SHOWN_CHANGES = 4;

function Panel({ panel, club, weeks, scale, reading }) {
  const title = titleOf(panel);
  const games = panel.cells.map(c => c.games).filter(Boolean);
  const lo = Math.min(...games), hi = Math.max(...games);
  return (
    <article className={`panel${club ? "" : " club"}`}>
      <div className="phead">
        <h3>{title}</h3>
        {games.length ? <small>{lo === hi ? lo : `${lo}–${hi}`} games a week</small> : null}
      </div>
      <IceWeekChart title={title} readingName={reading.name} weeks={weeks} cells={panel.cells}
                    club={club?.cells} scale={scale} />
      {panel.changes.length ? (
        <ul className="changes">
          {panel.changes.slice(-SHOWN_CHANGES).reverse().map(c => <ChangeItem key={c.to} c={c} />)}
        </ul>
      ) : null}
    </article>
  );
}

function Nights({ nights, weeks }) {
  const pairs = nights[0]?.changes || [];
  if (!pairs.length) return null;
  const soFar = new Set(weeks.filter(w => w.soFar).map(w => w.week));
  return (
    <>
      <h2>When did it change?</h2>
      <p className="muted">Each night's league draws against the same draws the week before, all
      sheets together: the middle draw's change, and how many draws were lower.</p>
      <div className="tablewrap nights">
        <table>
          <thead>
            <tr>
              <th>Night</th>
              {pairs.map(p => (
                <th key={p.to} className="num">
                  {weekName(p.from)} → {weekName(p.to)}
                  {soFar.has(p.from) || soFar.has(p.to) ? <small>so far</small> : null}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {nights.map(n => (
              <tr key={n.day}>
                <th scope="row">{DAYS[n.day] || n.day}</th>
                {n.changes.map(c => (
                  <td key={c.to} className="num">
                    {c.median == null ? <span className="muted">too few</span> : (
                      <><b>{signed(c.median)} in</b><small>lower in {c.lower} of {c.of}</small></>
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

/* "2026.10.02.4" against "2026.10.11.1", part by part. */
const byVersion = (a, b) => {
  const pa = a.split(".").map(Number), pb = b.split(".").map(Number);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    if ((pa[i] ?? -1) !== (pb[i] ?? -1)) return (pa[i] ?? -1) - (pb[i] ?? -1);
  }
  return 0;
};
const shortVersion = v => v.replace(/^\d{4}\./, "");

function Versions({ versions }) {
  const vs = Object.keys(versions).sort(byVersion);
  if (!vs.length) return <td className="muted">—</td>;
  const list = vs.map(v => `${v}: ${plural(versions[v], "game", "games")}`).join("\n");
  return (
    <td title={list}>
      {vs.length === 1 ? shortVersion(vs[0]) : `${shortVersion(vs[0])} to ${shortVersion(vs[vs.length - 1])}`}
      {vs.length > 1 ? <small>{vs.length} versions</small> : null}
    </td>
  );
}

const inputText = ({ youtube, cameras }) => (
  !youtube && !cameras ? "—" : !cameras ? "YouTube" : !youtube ? "cameras"
    : `${youtube} YouTube · ${cameras} cameras`);

function EveryNumber({ panels, weeks }) {
  return (
    <>
      <h2>Every number</h2>
      <p className="muted">The chart's figure is each week after matching every league draw to
      itself (see below). The median rock is the plain middle rock, with no matching.</p>
      <div className="tablewrap">
        <table className="every">
          <thead>
            <tr>
              <th /><th>Week of</th><th className="num">Figure</th><th className="num">Likely range</th>
              <th className="num">Median rock</th><th className="num">Rocks</th><th className="num">Games</th>
              <th className="num">Mean turns</th><th>Versions</th><th>Input</th>
            </tr>
          </thead>
          {panels.map(p => {
            const rows = p.cells.map((c, i) => [c, weeks[i]]).filter(([c]) => c.games > 0);
            return (
              <tbody key={titleOf(p)}>
                {rows.map(([c, wk], j) => (
                  <tr key={wk.week}>
                    {j === 0 ? <th scope="rowgroup" rowSpan={rows.length}>{titleOf(p)}</th> : null}
                    <td>{weekName(wk.week)}{wk.soFar ? <small>so far</small> : null}</td>
                    {c.level == null ? (
                      <><td className="num muted">—</td><td className="num muted">too few games</td></>
                    ) : (
                      <><td className="num"><b>{f1(c.level)} in</b></td>
                        <td className="num">{f1(c.lo)}–{f1(c.hi)}</td></>
                    )}
                    <td className="num">{c.median == null ? "—" : `${f1(c.median)} in`}</td>
                    <td className="num">{c.rocks.toLocaleString()}</td>
                    <td className="num">{c.games}</td>
                    <td className="num">{c.turns == null ? "—" : c.turns.toFixed(1)}</td>
                    <Versions versions={c.versions} />
                    <td>{inputText(c.inputs)}</td>
                  </tr>
                ))}
              </tbody>
            );
          })}
        </table>
      </div>
    </>
  );
}

function Method({ panels }) {
  const counted = panels[0].cells;
  const rocks = counted.reduce((a, c) => a + c.rocks, 0), games = counted.reduce((a, c) => a + c.games, 0);
  return (
    <>
      <h2>How it's worked out</h2>
      <div className="method">
        <p><b>Which rocks.</b> Only rocks that stopped in the house without touching another stone,
        as on the draw-against-draw report: their weight and depth are much alike, so what's left to
        differ is the ice. {plural(rocks, "rock", "rocks")} from {plural(games, "game", "games")}.</p>
        <p><b>Matching each draw to itself.</b> Every league draw, such as Tuesday Super at 9 pm, has
        its own usual curl, because the players and the hour differ. Each rock is read against its own
        draw's usual curl over the season. So a week reads lower when the same draws curled less, and
        not because a different mix of leagues played on a sheet that week.</p>
        <p><b>Likely ranges.</b> Each sheet's games for the week were drawn again at random, 1,000
        times. The range holds 95% of the results. A change whose range crosses zero is no clear
        difference. Each draw's usual curl is held fixed while the games are drawn again: how much it
        could vary is left out, so the ranges are a little narrower than working it out afresh each
        time would give.</p>
        <p><b>Enough to say.</b> A week needs {MIN_GAMES} games and {MIN_ROCKS} rocks for a figure, on
        a sheet or all sheets together, and a change needs a figure for both weeks. “Lower in 7 of 15
        draws” counts the league draws played in both weeks with a few rocks in each.</p>
        <p><b>Weeks</b> run Sunday to Saturday, Seattle time. The cameras don't see sweeping, so this
        is the ice as it was played, sweepers included.</p>
      </div>
    </>
  );
}

function Report({ r, reading }) {
  const scale = scaleFor(r.panels);
  const club = r.panels[0];
  const cameras = r.weeks.some(w => INPUT_LABEL[w.input]);
  const pending = r.weeks.reduce((a, w) => a + w.pending, 0);
  return (
    <>
      <Summary s={r.summary} pending={pending > 0} />
      <div className="legend" aria-hidden="true">
        <span><i className="series" />This sheet, with its likely range</span>
        <span><i className="ref" />All sheets</span>
        {cameras ? <span><i className="band" />Read from the club's cameras</span> : null}
      </div>
      <div className="panels">
        {r.panels.map(p => (
          <Panel key={titleOf(p)} panel={p} club={p === club ? null : club} weeks={r.weeks}
                 scale={scale} reading={reading} />
        ))}
      </div>
      {cameras ? (
        <p className="muted note">A shaded week was read from the club's cameras instead of YouTube:
        all of it (“cameras”) or some of its games (“part cameras”). The cameras and YouTube may read
        curl differently, and that's still being checked.</p>
      ) : null}
      {pending ? (
        <p className="muted note">{plural(pending, "game is", "games are")} still processing and not
        counted yet.</p>
      ) : null}
      {r.leftOut ? (
        <p className="muted note">{r.leftOut === 1 ? "1 game from a one-off event isn't counted"
          : `${r.leftOut.toLocaleString()} games from one-off events aren't counted`}.</p>
      ) : null}
      <Nights nights={r.nights} weeks={r.weeks} />
      <EveryNumber panels={r.panels} weeks={r.weeks} />
      <Method panels={r.panels} />
    </>
  );
}

export function IceWeekly() {
  const { user, ready, accounts } = useAuthUser();
  const report = useResource("/api/reports/ice/weekly",
                             { skip: !ready || (accounts && !user), deps: [user?.uid] });
  const signedOut = ready && accounts && !user;
  const [err, setErr] = useState("");
  const [readingKey, setReadingKey] = useState("curl");
  const reading = READINGS.find(r => r.key === readingKey);
  const payload = report.data;
  const result = useWeekly(payload?.games?.sid?.length ? payload : null, reading.field);

  return (
    <>
      <Header links={[["/", "All games"], ["/thinking", "Thinking time"], ["/ice", "Ice report", true]]} />
      <main>
        <IceSwitch on="weekly" />
        <p className="muted" style={{ marginTop: 0 }}>How much the ice curled each week of the season,
        on all sheets together and on each sheet, and whether a week differs clearly from the week
        before. Only rocks that stopped in the house without touching another stone are counted.</p>
        {signedOut ? (
          <Card>
            <p style={{ marginTop: 0 }}>The weekly ice report is for signed-in members.</p>
            <button className="primary"
                    onClick={() => signIn().catch(e => setErr(signInTrouble(e)))}>
              Sign in</button>
            {err ? <p className="muted">{err}</p> : null}
          </Card>
        ) : !ready || report.loading ? <p className="muted">Loading…</p>
         : report.error ? <p className="warn">The report could not be loaded. Try again in a minute.</p>
         : !payload?.games?.sid?.length ? <p className="muted">No league games this season yet.</p>
         : (
          <div id="iceweekly">
            <div className="tabs" role="tablist">
              {READINGS.map(r => (
                <button key={r.key} role="tab" aria-selected={r === reading}
                        className={`tab${r === reading ? " on" : ""}`}
                        onClick={() => setReadingKey(r.key)}>{r.name}</button>
              ))}
            </div>
            <p className="muted note">{reading.name}: the median rock, {reading.about}. In inches.</p>
            {!result ? <p className="muted">Working out the ranges…</p>
              : result === FAILED ? <p className="warn">The ranges could not be worked out. Try again in a minute.</p>
              : <Report r={result} reading={reading} />}
          </div>
        )}
      </main>
    </>
  );
}
