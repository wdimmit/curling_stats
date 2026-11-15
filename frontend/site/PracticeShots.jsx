/* Practice shots: a person's throws from their practice sessions, by turn,
 * at /practice/shots -- My shots' twin for practice. A teammate who shares
 * My shots shares this too, read at /practice/shots?player=<id>.
 *
 * The throws come cut down to the person's own (service/practice_shots.py),
 * newest session first. A checklist of the sessions picks which the report
 * draws on, remembered in this browser as My shots' game filter is. Each
 * turn group is a card: its summary, chart C (SpreadChart.jsx) and every
 * throw, with its clip. Every number and word is core's
 * (core/practiceshots.mjs, core/practice.mjs); this only lays them out. */
import { Fragment, useMemo, useState } from "react";
import { SLIDE_SHOWN } from "../core/line.mjs";
import { andList } from "../core/myshots.mjs";
import { aimFigures, figureWords, lineText, rpmText, weightText } from "../core/practice.mjs";
import { groupSummary, sessionsNeedingTime, summaryWords, turnGroups } from "../core/practiceshots.mjs";
import { ClipPlayer } from "./clip.jsx";
import { dayText, timeText } from "./fmt.js";
import { loadOff, saveOff, Whose } from "./Shots.jsx";
import { SpreadChart } from "./SpreadChart.jsx";
import { Card, Warn } from "./ui.jsx";
import { useAuthUser, useResource } from "./useAuth.js";

const DASH = "–";
// The sessions left out, by id; a teammate's report keeps its own.
const OFF = "curlchart:practice-off";
const offKey = player => (player ? `${OFF}:${player}` : OFF);
// Your own report's routes, or a teammate's twins (service/api.py).
const apiBase = player => (player ? `/api/players/${encodeURIComponent(player)}` : "/api/me");
const throwsUrl = player => (player ? `${apiBase(player)}/practice/throws` : "/api/me/practice/throws");
const clipUrl = (t, player) =>
  `${apiBase(player)}/practice/throws/${encodeURIComponent(t.session_id)}/${encodeURIComponent(t.id)}/clip`;
const rowKey = t => `${t.session_id}/${t.id}`;
const shortDay = iso => new Date(iso).toLocaleDateString([], { month: "short", day: "numeric" });
const fig = f => (f ? figureWords(f) : DASH);

/* Which sessions the report draws on: one box each, ticked unless left out. */
function SessionList({ sessions, off, setOff }) {
  const on = sessions.filter(s => !off.has(s.id)).length;
  const flip = id => {
    const next = new Set(off);
    if (next.has(id)) next.delete(id); else next.add(id);
    setOff(next);
  };
  return (
    <section className="card sessions">
      <h3>Sessions <span className="muted">{on} of {sessions.length} in the report</span></h3>
      {sessions.map(s => {
        const left = off.has(s.id);
        return (
          <label key={s.id} className={left ? "muted" : undefined}>
            <input type="checkbox" checked={!left} onChange={() => flip(s.id)} />
            <span>{dayText(s.started_at)}, {timeText(s.started_at)} · Sheet {s.sheet} ·{" "}
              {s.mine} throw{s.mine === 1 ? "" : "s"}{left ? " · not in the report" : ""}</span>
          </label>
        );
      })}
      <p className="muted">Remembered in this browser. New sessions are included.</p>
    </section>
  );
}

/* Every throw of a group, in the practice card's words, each with its clip. */
function ThrowTable({ throws, labels, player, open, setOpen }) {
  const cols = SLIDE_SHOWN ? 7 : 6;
  return (
    <table className="rocks">
      <tbody>
        <tr><th>Throw</th>{SLIDE_SHOWN && <th className="slide">Slide</th>}
          <th className="release">Release</th><th>Final</th><th>Weight</th><th>Rotation</th><th /></tr>
        {throws.map(t => {
          const key = rowKey(t);
          // A throw from before the slide and release lines were stored has
          // no figures (aimFigures null), but still its final line.
          const f = aimFigures(t);
          const shown = Boolean(t.clip) && open === key;
          return (
            <Fragment key={key}>
              <tr>
                <td className="game">{labels.get(t.session_id) ?? shortDay(t.released_at)} · {t.n}</td>
                {SLIDE_SHOWN && <td data-label="Slide">{fig(f?.slide)}</td>}
                <td data-label="Release">{fig(f?.release)}</td>
                <td data-label="Final">{f ? fig(f.final) : lineText(t.line, { short: true }) ?? DASH}</td>
                <td data-label="Weight">{weightText(t.split_s) ?? DASH}</td>
                <td data-label="Rotation">{rpmText(t.spin) ?? DASH}</td>
                <td className="actions">
                  {t.clip && (
                    <button className="primary" aria-expanded={shown}
                            onClick={() => setOpen(shown ? null : key)}>▶ Clip</button>
                  )}
                </td>
              </tr>
              {shown && (
                <tr className="clip-row">
                  <td colSpan={cols}><ClipPlayer src={clipUrl(t, player)} /></td>
                </tr>
              )}
            </Fragment>
          );
        })}
      </tbody>
    </table>
  );
}

function Group({ group, labels, player, openClip, setOpenClip }) {
  // Open to begin with when short, then the reader's, as My shots' groups.
  const [open, setOpen] = useState(group.throws.length <= 12);
  const w = summaryWords(groupSummary(group.throws), group.sides);
  return (
    <section className="card shotgrp" id={group.id}>
      <h3>{group.label} <span className="muted">{w.count}</span></h3>
      {group.sides === "hand" && (
        <p className="muted grpnote">No curl was measured, so these can&apos;t be called in-turn or
          out-turn. Left and right are the thrower&apos;s.</p>
      )}
      <dl className="shotsum">
        <div><dt>Weight</dt><dd>{w.weight}</dd></div>
        {SLIDE_SHOWN && <div><dt className="slide">Slide</dt><dd>{w.slide}</dd></div>}
        <div><dt className="release">Release</dt><dd>{w.release}</dd></div>
        {SLIDE_SHOWN && <div><dt className="set">Set</dt><dd>{w.set}</dd></div>}
        <div><dt>Rotation</dt><dd>{w.rotation}</dd></div>
      </dl>
      <SpreadChart throws={group.throws} sides={group.sides} />
      <details open={open} onToggle={e => setOpen(e.currentTarget.open)}>
        <summary>Every throw ({group.throws.length})</summary>
        <ThrowTable throws={group.throws} labels={labels} player={player}
                    open={openClip} setOpen={setOpenClip} />
      </details>
    </section>
  );
}

/* ``player`` is the ?player= of the link: a teammate's id, or your own,
 * which is just your own report. */
export function PracticeShots({ player }) {
  const { user } = useAuthUser();
  const theirs = player && player !== user?.uid ? player : null;
  const list = useResource(throwsUrl(theirs));
  const sharing = useResource("/api/me/shots-sharing");
  const players = sharing.data?.players ?? [];
  const name = theirs ? (players.find(p => p.id === theirs)?.name || "Your teammate") : null;
  // Not shared, or not a teammate: the server will not say which.
  const denied = Boolean(theirs) && list.error?.status === 404;
  const sessions = list.data?.sessions ?? [];
  const [off, setOffState] = useState(() => loadOff(offKey(theirs)));
  // Only sessions still listed are kept: a gone session's id would linger for ever.
  const setOff = next => {
    const listed = new Set(sessions.map(s => s.id));
    const kept = new Set([...next].filter(id => listed.has(id)));
    setOffState(kept);
    saveOff(offKey(theirs), kept);
  };
  // The one clip that is open, by row key: another throw's Clip closes it, in any group.
  const [openClip, setOpenClip] = useState(null);
  const groups = useMemo(
    () => turnGroups((list.data?.throws ?? []).filter(t => !off.has(t.session_id))),
    [list.data, off]);
  // A row's prefix: its session's day, with the time too when another listed
  // session starts the same day (a row's number restarts in each session).
  const labels = useMemo(() => {
    const sessions = list.data?.sessions ?? [];
    const timed = new Set(sessionsNeedingTime(sessions));
    return new Map(sessions.map(s => [
      s.id, timed.has(s.id) ? `${shortDay(s.started_at)}, ${timeText(s.started_at)}` : shortDay(s.started_at)]));
  }, [list.data]);
  const share = sharing.data;

  return (
    <>
      {(theirs || players.length > 0) && <Whose players={players} theirs={theirs} base="/practice/shots" />}
      <h2>{theirs && share && !denied ? `${name}'s practice shots` : "Practice shots"}</h2>
      {!denied && (
        theirs ? (
          <p className="muted intro">{name}&apos;s throws from practice. Their game rocks are
            on <a href={`/shots?player=${encodeURIComponent(theirs)}`}>their shots</a>.</p>
        ) : (
          <p className="muted intro">Your throws from practice. Game rocks are
            on <a href="/shots">My shots</a>.</p>
        )
      )}
      {list.loading && !list.data ? <p className="muted">Loading…</p>
       : denied ? (
          <Card>
            <p style={{ marginTop: 0 }}>These practice shots are not shared with you. They may
            have stopped sharing them, or you are no longer on a team together.</p>
            <a className="btn" href="/practice/shots">My practice shots</a>
          </Card>
        )
       : list.error ? <Warn>Could not load {theirs ? "these" : "your"} practice throws.</Warn>
       : !sessions.length && theirs ? <Card>{name} has no practice throws yet.</Card>
       : !sessions.length ? (
          <div className="card empty">No practice throws yet. Start a session
            from <a href="/practice">My practice</a>.</div>
        ) : (
          <>
            <SessionList sessions={sessions} off={off} setOff={setOff} />
            {groups.length ? groups.map(g => (
              <Group key={g.id} group={g} labels={labels} player={theirs}
                     openClip={openClip} setOpenClip={setOpenClip} />))
             : <Card>Tick a session to see {theirs ? "their" : "your"} throws.</Card>}
          </>
        )}
      {!theirs && share && (
        <footer>
          {share.share && share.teams.length ? `Members of ${andList(share.teams)} can see this page too. `
                                             : "Only you can see this page. "}
          Sharing is set on <a href="/shots">My shots</a>.
        </footer>
      )}
    </>
  );
}
