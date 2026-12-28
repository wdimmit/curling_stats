/* The practice pages, told apart by path:
 *   /practice             every session of mine, on any sheet
 *   /practice/sheet/N     start a session on a sheet; see each throw a few
 *                         seconds after it stops
 *   /practice/session/ID  one session's throws, running or long over
 *   /practice/shots       Practice shots: my throws across sessions, by turn
 *                         (PracticeShots.jsx); ?player=<id> a teammate's
 * The words for a throw are core/practice.mjs's; the API is
 * service/practice.py's. */
import { useCallback, useEffect, useState } from "react";
import { authedFetch, signIn } from "./auth.js";
import { dayText, timeText } from "./fmt.js";
import { PracticeShots } from "./PracticeShots.jsx";
import { signInTrouble } from "./signinState.mjs";
import { useAuthUser, useResource } from "./useAuth.js";
import { Card, Header, Pill, Warn } from "./ui.jsx";
import { aimFigures, clipState, curlText, leftOut, leftOutText, lengthText, lineText, listed,
         mergeTimings, restText, sensorText, rotationText, shown, summary,
         weightText } from "../core/practice.mjs";
import { DELIVERYBOX, deliveryGeometry } from "../core/index.mjs";
import { ClipPlayer } from "./clip.jsx";
import { DeliveryChart, SlideButton, dotColours } from "../viewer/Delivery.jsx";
import { SlideDialog } from "../viewer/SlideDialog.jsx";

const POLL_MS = 3000;
// How long "Throw N hidden · Undo" stays up.
const UNDO_MS = 8000;
const HAND_KEY = "practice.hand";
// Why a session ended, by its stored reason. stream_ended is a watch that
// finished: the name is from when practice read YouTube, kept for those too.
const ENDED = {
  stop: "you ended it", idle: "15 minutes without a throw", max: "the 3-hour limit",
  league: "a league game started", stream_ended: "the recording ended", failed: "the cameras could not be read",
};

// The club's sheets, for starting a session from the list of them.
const SHEETS = [1, 2, 3, 4, 5];

function route() {
  const p = location.pathname;
  if (/^\/practice\/shots\/?$/.test(p)) {
    return { shots: true, player: new URLSearchParams(location.search).get("player") };
  }
  const sheet = p.match(/^\/practice\/sheet\/(\d+)/);
  if (sheet) return { sheet: Number(sheet[1]) };
  const session = p.match(/^\/practice\/session\/([^/]+)/);
  if (session) return { session: decodeURIComponent(session[1]) };
  return {};
}

function savedHand() {
  try { return localStorage.getItem(HAND_KEY) === "left" ? "left" : "right"; }
  catch { return "right"; }
}

function saveHand(hand) {
  try { localStorage.setItem(HAND_KEY, hand); } catch { /* private window */ }
}

/* Which rocks are mine: every rock, or one colour's when a partner throws
 * the other (service/practice.py other_color). */
function ColourPick({ name, color, onChange }) {
  return (
    <p className="choices colour-pick">Your rocks{" "}
      {[[null, "All"], ["red", "Red"], ["yellow", "Yellow"]].map(([c, word]) => (
        <label key={word}>
          <input type="radio" name={name} checked={color === c} onChange={() => onChange(c)} />{" "}
          {c && <span className={`rock-dot ${c}`} aria-hidden="true" />}{word}
        </label>
      ))}
    </p>
  );
}

function ago(iso) {
  const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000);
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  return new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

/* A small house, from the thrower's end: where it stopped, and the broom. */
function House({ rest, broom }) {
  const rings = [[1.829, "#2e6fd8"], [1.219, "#fff"], [0.61, "#d83a2e"], [0.152, "#fff"]];
  return (
    <svg viewBox="-2.4 -2.4 4.8 4.8" width="120" height="120" aria-hidden="true"
         style={{ background: "var(--ice, #eef3f6)", borderRadius: 8 }}>
      {rings.map(([r, fill]) => <circle key={r} r={r} fill={fill} stroke="#9aa" strokeWidth="0.02" />)}
      <line x1="-2.4" x2="2.4" y1="0" y2="0" stroke="#9aa" strokeWidth="0.02" />
      {broom && <rect x={broom.x - 0.08} y={broom.y - 0.08} width="0.16" height="0.16"
                      fill="#222" />}
      {rest && rest.ring !== "out" &&
        <circle cx={rest.x} cy={rest.y} r="0.145" fill="#f2c200" stroke="#333" strokeWidth="0.03" />}
    </svg>
  );
}

/* The viewer's Delivery chart: the rock from the hack to past the hog line,
 * the release marked on it when it was read (line.release). A tap opens the
 * slide close up. */
function Delivery({ t, n, onSlide }) {
  if (!(t.line?.delivery?.length >= 2)) return null;
  const shot = { line: t.line, target_broom: t.broom };
  const g = deliveryGeometry(shot, DELIVERYBOX);
  return g ? (
    <SlideButton onOpen={() => onSlide({ shot, who: `Throw ${n}` })}>
      <DeliveryChart g={g} fluid label={`Throw ${n}: the delivery from the hack${dotColours(g)}`} />
    </SlideButton>
  ) : null;
}

/* What the person's own sensors timed this throw at, on a session an app
 * pushes to (has_sensors); nothing at all on one it does not. */
function SensorLine({ t, sensors }) {
  if (!sensors) return null;
  return (
    <>
      <dt className="muted">Sensor</dt>
      <dd>{sensorText(t.sensor) ?? "no timing for this throw"}</dd>
    </>
  );
}

/* The three lines at the broom, large, under the delivery chart: where the
 * slide was aimed, where the release sent the rock (with how far it moved the
 * line from the slide's under it, when that is more than the two lines'
 * error) and the final line past the hog line; then ``children``. From the
 * stored lines (game/aimlines.py), so the game page says the same. The
 * layout is leilani-oti's, from PR #2. */
function LinesHero({ t, figures, children = null }) {
  // A figure in words ("to the broom") is set a size down from one in
  // numbers, so it fits the column on a phone.
  const value = f => (
    <div className={/\d/.test(f.value) ? "slide-value" : "slide-value words"}>
      {f.value}{f.side && <span> {f.side}</span>}</div>
  );
  const figure = (kind, label, f, why, extra = null) => (
    <div className={`slide-figure ${kind}`}>
      <div className="slide-label">{label}</div>
      {f ? value(f) : <div className="slide-value none">{why}</div>}
      {extra}
    </div>
  );
  const why = Array.isArray(t.line?.release) ? "not measured" : "no release read";
  const change = figures.set && <div className="slide-change">{figures.set.value} from the slide</div>;
  return (
    <div className="slide-hero">
      {"slide" in figures && figure("slide", "Slide", figures.slide, why)}
      {figure("release", "Release", figures.release, why, change)}
      {figure("final", "Final", figures.final, "not measured")}
      {children}
    </div>
  );
}

/* The weight, hog to hog, in the figures' style. Only for a rock that
 * arrived: one that did not never crossed the far hog line, so it has no
 * split (game/split.py long_split). */
function WeightFigure({ split }) {
  return (
    <div className="slide-figure weight">
      <div className="slide-label">Hog to hog</div>
      {split != null ? <div className="slide-value">{weightText(split)}</div>
                     : <div className="slide-value none">not timed</div>}
    </div>
  );
}

/* Where the rock came to rest, in the figures' style: the ring large, how far
 * from the tee under it. */
function RestFigure({ rest }) {
  const [ring, distance] = (restText(rest) ?? "").split(" · ");
  return (
    <div className="slide-figure rest">
      <div className="slide-label">Came to rest</div>
      {ring ? <div className="slide-value">{ring}</div>
            : <div className="slide-value none">not seen</div>}
      {distance && <div className="slide-change">{distance}</div>}
    </div>
  );
}

/* What the person's own sensors timed this throw at, in the figures' style,
 * on a session an app pushes to (has_sensors); nothing on one it does not. */
function SensorFigures({ t, sensors }) {
  if (!sensors) return null;
  const figure = (label, s) => (
    <div className="slide-figure sensor">
      <div className="slide-label">{label}</div>
      {s != null ? <div className="slide-value">{s.toFixed(2)}<span> s</span></div>
                 : <div className="slide-value none">not timed</div>}
    </div>
  );
  return <>{figure("Sensor short", t.sensor?.short_s)}{figure("Sensor long", t.sensor?.long_s)}</>;
}

function Latest({ t, n, sid, live, newest, sensors, onHide }) {
  const clip = clipState(t, { live, newest });
  // The throw whose slide is open: it stays, though the card moves to a new one.
  const [sliding, setSliding] = useState(null);
  const closeSliding = useCallback(() => setSliding(null), []);
  // A throw recorded before the three lines were stored keeps its rows.
  const figures = aimFigures(t);
  return (
    <Card>
      <p className="muted" style={{ margin: 0 }}>
        Throw {n}{curlText(t.curl) ? ` · ${curlText(t.curl)}` : ""} · {ago(t.released_at)}
      </p>
      {clip === "play" && (
        <ClipPlayer src={`/api/practice/sessions/${encodeURIComponent(sid)}/throws/`
                         + `${encodeURIComponent(t.id)}/clip`}
                    overlay={t.overlay} autoPlay={live && newest} />
      )}
      {clip === "wait" && <p className="muted">Clip on its way…</p>}
      <Delivery t={t} n={n} onSlide={setSliding} />
      <SlideDialog sliding={sliding} onClose={closeSliding} />
      {!t.arrived ? (
        <>
          <p><strong>Released, didn't arrive</strong> (hogged?)</p>
          {figures ? (
            <LinesHero t={t} figures={figures}>
              <SensorFigures t={t} sensors={sensors} />
            </LinesHero>
          ) : (
            <dl style={{ margin: 0 }}>
              <dt className="muted">Line</dt>
              <dd>{lineText(t.line) ?? "not measured"}</dd>
              <SensorLine t={t} sensors={sensors} />
            </dl>
          )}
        </>
      ) : (
        <div style={{ display: "flex", gap: 16, alignItems: "center" }}>
          {figures ? (
            <div style={{ flex: 1, minWidth: 0 }}>
              <LinesHero t={t} figures={figures}>
                <WeightFigure split={t.split_s} />
                <RestFigure rest={t.rest} />
                <SensorFigures t={t} sensors={sensors} />
              </LinesHero>
            </div>
          ) : (
            <dl style={{ flex: 1, margin: 0 }}>
              <dt className="muted">Line</dt>
              <dd>{lineText(t.line) ?? "not measured"}</dd>
              <dt className="muted">Weight</dt>
              <dd>{weightText(t.split_s) ? `${weightText(t.split_s)} hog to hog` : "not timed"}</dd>
              <dt className="muted">Came to rest</dt>
              <dd>{restText(t.rest) ?? "not seen"}</dd>
              <SensorLine t={t} sensors={sensors} />
            </dl>
          )}
          <House rest={t.rest} broom={t.broom} />
        </div>
      )}
      {/* Here, not in the table: a tap meant to pick a throw never hides one. */}
      <p className="not-mine">
        <button className="quiet" onClick={() => onHide(t, !t.hidden)}>
          {t.hidden ? "Mine after all" : "Not my throw"}</button>
      </p>
    </Card>
  );
}

/* One session: its throws, kept up to date while it runs. ``onDone`` is the
 * sheet page's way to start another; without it, that is a link to the sheet.
 * ``heading`` says which sheet and when, for a page that has not. */
function Live({ id, onDone, heading }) {
  const [view, setView] = useState(null);
  const [err, setErr] = useState("");
  // The throw the card shows: the latest unless one was picked from the table.
  const [picked, setPicked] = useState(null);
  // The throw just hidden, offered back for a few seconds.
  const [undo, setUndo] = useState(null);
  // The partner's rocks, put back in the list to rescue a misread colour.
  const [showOthers, setShowOthers] = useState(false);
  const load = useCallback(async () => {
    const res = await authedFetch(`/api/practice/sessions/${encodeURIComponent(id)}`,
                                  { cache: "no-cache" });
    if (res.ok) { setView(await res.json()); setErr(""); }
    else setErr(res.status === 404 ? "No such session." : `Could not load the session (${res.status}).`);
  }, [id]);

  // Polled while it runs; an ended session never changes again.
  const loaded = view != null;
  const running = view?.session.status === "active";
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!undo) return undefined;
    const t = setTimeout(() => setUndo(null), UNDO_MS);
    return () => clearTimeout(t);
  }, [undo]);
  useEffect(() => {
    if (loaded && !running) return undefined;
    const t = setInterval(() => { if (!document.hidden) load(); }, POLL_MS);
    return () => clearInterval(t);
  }, [load, loaded, running]);

  if (!view) return <p className="muted">{err || "Loading…"}</p>;
  const { session, watch } = view;
  const all = shown(view.throws);
  const throws = listed(all, { showOthers });
  const others = leftOut(all);
  const mine = throws.filter(t => !t.hidden);
  const shownIndex = picked != null ? throws.findIndex(t => t.id === picked) : -1;
  const card = shownIndex >= 0 ? throws[shownIndex] : mine[mine.length - 1];
  const cardN = shownIndex >= 0 ? shownIndex + 1 : throws.indexOf(card) + 1;
  const sum = summary(throws);
  const live = session.status === "active";
  const hide = async (t, hidden) => {
    await authedFetch(`/api/practice/sessions/${id}/throws/${encodeURIComponent(t.id)}`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ hidden }) });
    load();
  };
  const hideFromCard = (t, hidden) => {
    hide(t, hidden);
    setUndo(hidden ? { t, n: cardN } : null);
  };
  const stop = async () => {
    await authedFetch(`/api/practice/sessions/${id}/stop`, { method: "POST" });
    load();
  };
  const setColour = async color => {
    await authedFetch(`/api/practice/sessions/${id}`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ color }) });
    load();
  };
  const otherColour = session.color === "red" ? "yellow" : "red";
  // Sensor times show only on a session a sensor app has pushed to.
  const sensors = !!view.has_sensors;
  const rows = mergeTimings(throws, sensors ? view.timings : []);
  const calibrating = !watch.status || ["starting", "calibrating"].includes(watch.status);
  return (
    <>
      {heading && <h2>Sheet {session.sheet} · {dayText(session.started_at)}, {timeText(session.started_at)}</h2>}
      <p className="muted">
        {live ? (calibrating ? "Getting ready: finding the sheet on its cameras (a minute or two)…"
                             : `Watching for throw ${sum.count + 1}`)
              : `Session ended: ${ENDED[session.end_reason] ?? ENDED[session.status] ?? "ended"}.`}
        {live && <> <button onClick={stop}>End session</button></>}
        {!live && onDone && <> <button className="primary" onClick={onDone}>Start another</button></>}
        {!live && !onDone && <> <a className="btn primary" href={`/practice/sheet/${session.sheet}`}>Practise on sheet {session.sheet} again</a></>}
      </p>
      <ColourPick name="colour-live" color={session.color ?? null} onChange={setColour} />
      {session.color && others.length > 0 && (
        <p className="muted">
          {leftOutText(others.length, otherColour)} ·{" "}
          <button className="quiet" onClick={() => setShowOthers(!showOthers)}>
            {showOthers ? "Hide them" : "Show them"}</button>
        </p>
      )}
      {err && <Warn>{err}</Warn>}
      {card && <Latest t={card} n={cardN} sid={id} live={live} newest={picked == null}
                       sensors={sensors} onHide={hideFromCard} />}
      {picked != null && <p><button onClick={() => setPicked(null)}>Show the latest throw</button></p>}
      {sum.count > 0 && (
        <p>
          <strong>{sum.count} throw{sum.count === 1 ? "" : "s"}</strong>
          {sum.weightMin != null && <> · {weightText(sum.weightMin)}–{weightText(sum.weightMax)} weight</>}
          {sum.withBroom > 0 && <> · {sum.onBroom} of {sum.withBroom} within 6 in of the broom</>}
        </p>
      )}
      {rows.length > 0 && (
        <table className="practice-throws">
          <thead><tr><th>#</th><th>Turn</th><th>Weight</th><th>Line</th><th>Rest</th>
            {sensors && <th>Sensor</th>}</tr></thead>
          <tbody>
            {rows.slice().reverse().map(({ throw: t, n, timing }) => t ? (
              <tr key={t.id} className={t.hidden ? "muted" : undefined}
                  onClick={() => setPicked(t.id)} style={{ cursor: "pointer",
                    background: t.id === card?.id ? "rgba(242,194,0,0.18)" : undefined }}>
                <td className="n">{session.color && t.color &&
                      <span className={`rock-dot ${t.color}`} aria-label={t.color} />}{n}</td>
                <td>{rotationText(t, session.hand) ?? "–"}</td>
                <td>{weightText(t.split_s) ?? "–"}</td>
                <td>{lineText(t.line, { short: true }) ?? "–"}</td>
                <td>{t.arrived ? restText(t.rest) ?? "–" : "didn't arrive"}</td>
                {sensors && <td>{weightText(t.sensor?.long_s) ?? "–"}</td>}
              </tr>
            ) : (
              <tr key={timing.id} className="muted">
                <td>–</td>
                <td colSpan={4}>{timing.pending ? "Sensor: the cameras are still measuring…"
                                                 : "Sensor only: the cameras saw no throw"}
                  {timing.short_s != null && <> · short {timing.short_s.toFixed(2)} s</>}</td>
                <td>{weightText(timing.long_s) ?? "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {undo && (
        <div className="undo-bar" role="status">
          Throw {undo.n} hidden
          <button onClick={() => { hide(undo.t, false); setUndo(null); }}>Undo</button>
        </div>
      )}
    </>
  );
}

function Start({ sheet, onStarted }) {
  const [hand, setHand] = useState(savedHand);
  // Not remembered: a forgotten colour would hide half a solo session.
  const [color, setColor] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const go = async () => {
    setBusy(true); setErr("");
    try {
      const res = await authedFetch("/api/practice/sessions", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sheet, hand, color }) });
      const body = await res.json().catch(() => ({}));
      if (res.ok) onStarted(body.id);
      else setErr(body.detail || (res.status === 404 ? `Sheet ${sheet} has no cameras.`
                                                     : `Could not start (${res.status}).`));
    } finally { setBusy(false); }
  };
  return (
    <Card>
      <p className="choices">You throw{" "}
        {["right", "left"].map(h => (
          <label key={h}>
            <input type="radio" name="hand" checked={hand === h}
                   onChange={() => { setHand(h); saveHand(h); }} /> {h}-handed
          </label>
        ))}
      </p>
      <ColourPick name="colour" color={color} onChange={setColor} />
      <p><button className="primary" disabled={busy} onClick={go}>
        {busy ? "Starting…" : "Start session"}</button></p>
      <p className="muted">Every throw on sheet {sheet} counts until you end it. It ends by
        itself after 15 minutes with no throws. Sharing the sheet with a partner? Pick your
        colour and their rocks stay out of your list. If someone else throws, tap it, then
        "Not my throw".</p>
      {err && <Warn>{err}</Warn>}
    </Card>
  );
}

/* Keys for a sensor app of mine to push its timings with
 * (POST /api/practice/sensors). A new key's secret is shown here once: only
 * its hash is kept. */
function SensorKeys() {
  const keys = useResource("/api/me/keys");
  const [name, setName] = useState("");
  const [made, setMade] = useState(null);
  const [err, setErr] = useState("");
  const make = async () => {
    setErr("");
    const res = await authedFetch("/api/me/keys", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }) });
    const body = await res.json().catch(() => ({}));
    if (res.ok) { setMade(body); setName(""); keys.reload(); }
    else setErr(body.detail || `Could not make a key (${res.status}).`);
  };
  const revoke = async k => {
    if (!window.confirm(`Revoke "${k.name}"? An app using it can no longer send timings.`)) return;
    await authedFetch(`/api/me/keys/${encodeURIComponent(k.id)}`, { method: "DELETE" });
    if (made?.id === k.id) setMade(null);
    keys.reload();
  };
  const list = keys.data?.keys ?? [];
  return (
    <details style={{ marginTop: 16 }}>
      <summary>Sensor app keys</summary>
      <Card>
        <p className="muted" style={{ marginTop: 0 }}>A sensor app that times your throws can
          send its times into your sessions with one of these. They show beside the
          cameras&apos; throws.</p>
        {made && (
          <p>
            Key for <strong>{made.name}</strong>. Copy it now: it is not shown again.<br />
            <input readOnly value={made.key} style={{ width: "100%", fontFamily: "monospace" }}
                   onFocus={e => e.target.select()} />
            <button onClick={() => navigator.clipboard?.writeText(made.key)}>Copy</button>
          </p>
        )}
        {list.length > 0 && (
          <table className="practice-sessions">
            <tbody>
              {list.map(k => (
                <tr key={k.id}>
                  <td>{k.name}</td>
                  <td className="muted">{k.last_used_at ? `used ${ago(k.last_used_at)}`
                                                        : `made ${dayText(k.created_at)}`}</td>
                  <td><button onClick={() => revoke(k)}>Revoke</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p>
          <input type="text" placeholder="Name it, e.g. Rock timer" value={name} maxLength={60}
                 onChange={e => setName(e.target.value)} />{" "}
          <button className="primary" onClick={make}>Make a key</button>
        </p>
        {err && <Warn>{err}</Warn>}
      </Card>
    </details>
  );
}

/* Every session of mine, newest first, by day. */
function Sessions() {
  const mine = useResource("/api/me/practice");
  const sessions = mine.data?.sessions ?? [];
  const days = [];
  for (const s of sessions) {
    const day = dayText(s.started_at);
    if (days[days.length - 1]?.day !== day) days.push({ day, sessions: [] });
    days[days.length - 1].sessions.push(s);
  }
  return (
    <>
      <h2>My practice</h2>
      {mine.data?.notice && <Warn>{mine.data.notice}</Warn>}
      <p style={{ marginBottom: 6 }}>Start a session on sheet</p>
      <p className="sheets">
        {SHEETS.map(n => <a key={n} className="btn" href={`/practice/sheet/${n}`}>{n}</a>)}
      </p>
      <Card>
        {mine.loading && !mine.data ? <span className="muted">Loading…</span>
         : mine.error ? "Could not load your sessions."
         : !sessions.length ? <span className="muted">No sessions yet.</span>
         : (
          <table className="practice-sessions">
            <tbody>
              {days.map(({ day, sessions: ss }) => [
                <tr key={day}><th colSpan={4}>{day}</th></tr>,
                ...ss.map(s => {
                  const end = s.ended_at ? Date.parse(s.ended_at) : Date.now();
                  return (
                    <tr key={s.id} onClick={() => { location.href = `/practice/session/${s.id}`; }}
                        style={{ cursor: "pointer" }}>
                      <td><a className="plain" href={`/practice/session/${s.id}`}>{timeText(s.started_at)}</a></td>
                      <td>Sheet {s.sheet}</td>
                      <td>{s.throws} throw{s.throws === 1 ? "" : "s"}</td>
                      <td>{s.active ? <Pill kind="live">Live</Pill>
                           : lengthText((end - Date.parse(s.started_at)) / 1000)}</td>
                    </tr>
                  );
                })])}
            </tbody>
          </table>
        )}
      </Card>
      <SensorKeys />
    </>
  );
}

function SignIn({ what }) {
  const { accounts } = useAuthUser();
  const [err, setErr] = useState("");
  return (
    <Card>
      <p>{what}</p>
      {accounts && <button className="primary"
        onClick={() => signIn().catch(e => setErr(signInTrouble(e)))}>Sign in</button>}
      {(!accounts || err) && <p className="muted">{err || "Accounts are not switched on for this site."}</p>}
    </Card>
  );
}

function Sheet({ sheet }) {
  const mine = useResource("/api/me/practice");
  const [sessionId, setSessionId] = useState(null);
  const active = mine.data?.sessions?.find(s => s.active && s.sheet === sheet);
  const current = sessionId ?? active?.id ?? null;
  return (
    <>
      <h2>Sheet {sheet}</h2>
      {mine.data?.notice && <Warn>{mine.data.notice}</Warn>}
      {mine.loading && !mine.data ? <p className="muted">Loading…</p>
        : current ? <Live id={current} onDone={() => { setSessionId(null); mine.reload(); }} />
        : <Start sheet={sheet} onStarted={setSessionId} />}
    </>
  );
}

export function Practice() {
  const where = route();
  const { user, ready } = useAuthUser();
  const home = where.sheet == null && !where.session && !where.shots;
  const links = [["/", "All games"], ["/practice", "My practice", home],
                 ["/shots", "My shots"], ["/practice/shots", "Practice shots", where.shots]];
  if (where.sheet != null) links.push([location.pathname, `Sheet ${where.sheet}`, true]);
  const ask = where.sheet != null
    ? `Sign in to practise on sheet ${where.sheet}: every throw you make shows up here a few seconds after it stops.`
    : where.shots ? "Sign in to see your practice shots."
    : "Sign in to see your practice sessions.";
  const signedOut = <>
    {!ready && <p className="muted">Loading…</p>}
    {ready && !user && <SignIn what={ask} />}
  </>;
  // Practice shots wears My shots' id: its cards, groups, tables and Whose
  // picker are styled there.
  if (where.shots) {
    return (
      <>
        <Header links={links} />
        <main id="shots" className="practice-shots">
          {signedOut}
          {ready && user && <PracticeShots key={user.uid} player={where.player} />}
        </main>
      </>
    );
  }
  return (
    <>
      <Header links={links} />
      <main id="practice">
        {signedOut}
        {ready && user && (where.sheet != null ? <Sheet key={user.uid} sheet={where.sheet} />
          : where.session ? <Live key={user.uid} id={where.session} heading />
          : <Sessions key={user.uid} />)}
      </main>
    </>
  );
}
