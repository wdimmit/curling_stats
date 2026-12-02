/* Try a shot: set up stones in the house, then throw a hit (pick a stone and where on it) or
 * a draw (pick where it stops), choose the weight and the turn, and watch every stone it moves
 * slow and curl to rest.
 *
 * One outcome per throw, from the engine the fits were run through
 * (core/hitsim-throw.mjs, core/hitsim-draw.mjs and core/hitsim.mjs) with the fitted PARAMS.
 * The set-up and the notes are core/hitsim-ui.mjs; the drawing and the gestures are
 * HitSimSheet.jsx.
 *
 * Opened from a game (`#shot=…`, core/tryshot.mjs) it starts on that rock's house with the
 * shot queued, the real house after it as faded stones, a link back to the game, the shot as
 * played and any notes. A missing or malformed hash opens it empty. The address is never
 * rewritten: the queued shot lives in the page's state. Another `#shot=` link pasted into the
 * open tab sets it up afresh.
 *
 * With accounts on it is for people signed in, like the ice reports.
 *
 * Laid out by the site's PHONE_QUERY, as the viewer is: on a phone everything stacks under
 * the sheet; elsewhere the controls sit beside it. */
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { signIn } from "./auth.js";
import { HitSimSheet } from "./HitSimSheet.jsx";
import { signInTrouble } from "./signinState.mjs";
import { Card, Header } from "./ui.jsx";
import { useAuthUser } from "./useAuth.js";
import { PHONE_QUERY, R } from "../core/constants.mjs";
import { PARAMS } from "../core/hitsim.mjs";
import { drawFromTarget, planDraw, throwDraw } from "../core/hitsim-draw.mjs";
import { planThrow, throwAndRun } from "../core/hitsim-throw.mjs";
import { AIM_MAX, GUARD_NOTE, WEIGHT_MARKS, accuracyNote, aimOf, editHouse, impactFor, keepCut, needsNote,
  setupFromTry } from "../core/hitsim-ui.mjs";
import { decodeTry } from "../core/tryshot.mjs";

// From a little heavier than Peel (the fits saw hits down to about 7 s) to a guard's weight:
// a guard that rests about 3.3 m in front of the tee needs about 16.5 s.
const SPLIT = { min: 7, max: 17 };
const NORMAL = WEIGHT_MARKS.find(m => m.name === "Normal").split;
const FULL = Math.PI / 2;           // the up-sheet side of the target: a full hit

const row = { display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" };

const phoneMq = () => matchMedia(PHONE_QUERY);
function subscribePhone(cb) {
  const m = phoneMq();
  m.addEventListener("change", cb);
  return () => m.removeEventListener("change", cb);
}
const isPhone = () => phoneMq().matches;

function Toggle({ options, value, onChange }) {
  return (
    <div style={row}>
      {options.map(([v, text]) => (
        <button key={v} type="button" aria-pressed={v === value}
                className={v === value ? "primary" : undefined} onClick={() => onChange(v)}>
          {text}
        </button>
      ))}
    </div>
  );
}

/* Hit | Draw: the same choice as Toggle, but joined in one frame, so beside Throw (another dark
 * button) it reads as a switch and not as a second action. Disabled while a throw plays. */
function ModeSwitch({ value, onChange, disabled }) {
  const seg = { border: 0, borderRadius: 0, padding: "8px 14px" };
  return (
    <div role="group" aria-label="Shot"
         style={{ display: "inline-flex", border: "1px solid var(--line)", borderRadius: 7, overflow: "hidden" }}>
      {[["hit", "Hit"], ["draw", "Draw"]].map(([v, text], i) => (
        <button key={v} type="button" aria-pressed={v === value} onClick={() => onChange(v)} disabled={disabled}
                className={v === value ? "primary" : undefined}
                style={{ ...seg, borderLeft: i ? "1px solid var(--line)" : 0 }}>
          {text}
        </button>
      ))}
    </div>
  );
}

/* The split slider, the named weights under it where they fall on the scale. They are a
 * second apart, so alternate ones drop to a second row to stay clear of each other. */
function Weight({ split, onChange }) {
  const at = s => `${((s - SPLIT.min) / (SPLIT.max - SPLIT.min)) * 100}%`;
  return (
    <>
      <label htmlFor="hs-split">Weight: {split.toFixed(1)} s hog to hog</label>
      <input id="hs-split" type="range" min={SPLIT.min} max={SPLIT.max} step={0.1} value={split}
             onChange={e => onChange(+e.target.value)} style={{ padding: 0 }} />
      <div style={{ position: "relative", height: 58, margin: "0 8px" }}>
        {WEIGHT_MARKS.map((m, i) => (
          <button key={m.name} type="button" onClick={() => onChange(m.split)}
                  style={{ position: "absolute", left: at(m.split), top: i % 2 ? 29 : 0,
                           transform: "translateX(-50%)", padding: "2px 6px", fontSize: 12 }}>
            {m.name}
          </button>
        ))}
      </div>
      <small className="muted">Heavier to the left. The named weights are approximate.</small>
    </>
  );
}

/* How much rock, and on which side: thin on the target's left at the left end, a full hit in the
 * middle, thin on its right at the right end, in 1 % steps (spec 2026-12-02). ‹ and › step it; on a
 * desktop the arrow keys do too, as for any range input. */
function RockSlider({ value, disabled, onChange }) {
  const to = v => onChange(Math.max(-AIM_MAX, Math.min(AIM_MAX, v)));
  const words = value ? `${100 - Math.abs(value)}% of the rock, on its ${value < 0 ? "left" : "right"} side` : "full";
  const step = { width: 44, height: 40, padding: 0, fontSize: 22, lineHeight: 1 };
  return (
    <div style={{ display: "grid", gridTemplateColumns: "auto 1fr auto", gap: "2px 8px", alignItems: "center" }}>
      <button type="button" style={step} disabled={disabled} aria-label="Step 1% left" onClick={() => to(value - 1)}>‹</button>
      <input id="hs-rock" type="range" min={-AIM_MAX} max={AIM_MAX} step={1} value={value} disabled={disabled}
             aria-label="How much rock, and on which side" aria-valuetext={words}
             onChange={e => to(+e.target.value)} style={{ padding: 0 }} />
      <button type="button" style={step} disabled={disabled} aria-label="Step 1% right" onClick={() => to(value + 1)}>›</button>
      <div className="muted" style={{ gridColumn: 2, display: "flex", justifyContent: "space-between", fontSize: 11 }}>
        <span>thin · left</span><span>full</span><span>right · thin</span>
      </div>
    </div>
  );
}

const nameOf = s => (s.id === "shooter" ? `the thrown ${s.color}` : s.color);

/* What the set-up says before a throw: what to tap next, or what's wrong with the hit. */
function Prompt({ stones, target, plan, aim }) {
  if (!stones.length) {
    return "Tap the ice to place a stone. Drag a stone to move it, or off the sheet to remove it.";
  }
  if (!target) return "Tap a stone to hit it.";
  if (plan.invalid === "behind") {
    return "The thrown stone can't reach that side of the target. Tap a point facing the hog line.";
  }
  if (plan.invalid === "too-light") return "Too light: at this weight it stops before it gets there.";
  if (plan.invalid === "off-sheet") {
    return "To hit it there it would have to start off the sheet. Try the other turn, or tap a point facing the hog line more squarely.";
  }
  const rock = aim.value ? `How much rock: ${aim.pct}%, on its ${aim.side} side.` : "How much rock: 100% (full).";
  if (plan.blockedBy !== null) {
    return `${rock} Another stone is in the way (ringed): thrown, it hits that stone first.`;
  }
  return `${rock} Tap around the target for a rough pick, then fine-tune with ‹ ›.`;
}

/* The same for a draw: where its target is, or that it can't be thrown. */
function DrawPrompt({ plan }) {
  if (plan.invalid) return "Too light: at this weight it stops before the hog line.";
  const how = "Tap the ice to move it there, or drag it; drag a stone to move the stone (place stones in Hit).";
  if (plan.out) {
    const past = R.back - plan.target.y;       // its centre past the back line's, when it rests there
    return past > 0 ? `Untouched, it goes out of play: it would stop ${past.toFixed(1)} m past the back line. ${how}`
      : `Untouched, it goes out of play. ${how}`;
  }
  return `The ringed cross is where it stops if nothing is in its way. ${how}`;
}

/* The phone bar's one line before a hit: the rock and side, or why it can't be thrown (spec 2026-12-02). */
function BarAim({ stones, target, plan, aim }) {
  if (!stones.length) return "Tap the ice to place a stone.";
  if (!target) return "Tap a stone to hit it.";
  if (plan.invalid === "behind") return "It can't reach that side.";
  if (plan.invalid === "too-light") return "Too light to get there.";
  if (plan.invalid === "off-sheet") return "It would start off the sheet.";
  return (
    <>
      <b style={{ fontSize: 18 }}>{aim.pct}%</b> rock · {aim.side ? `${aim.side} side` : "full"}
      {plan.blockedBy !== null
        ? <span style={{ color: "var(--warn)", fontWeight: 600 }}> · a stone is in the way</span> : null}
    </>
  );
}

/* And before a draw. */
function barDraw(plan, split) {
  if (plan.invalid) return "Too light to reach the hog line.";
  return plan.out ? "Untouched, it goes out of play." : `Draw: ${split.toFixed(1)} s hog to hog.`;
}

/* On a phone: what the throw will do (or did), the rock slider and Throw, pinned to the bottom of
 * the screen so they're there wherever the page is scrolled (spec 2026-12-02). The line takes the
 * whole width and the slider (or nothing) and the buttons the row below, in every state, so the bar
 * keeps about the same height. `layout` is "aim" (a hit's set-up, the height the sheet is sized
 * for), "draw" or "run". */
function PhoneBar({ barRef, layout, text, slider, buttons }) {
  return (
    <div ref={barRef} data-bar="" data-layout={layout}
         style={{ position: "fixed", left: 0, right: 0, bottom: 0, zIndex: 5, background: "var(--panel)",
                  borderTop: "1px solid var(--line)", boxShadow: "0 -4px 14px rgb(0 0 0 / 0.09)",
                  paddingTop: 10, paddingBottom: "calc(10px + env(safe-area-inset-bottom, 0px))",
                  paddingLeft: "max(16px, env(safe-area-inset-left, 0px))",
                  paddingRight: "max(16px, env(safe-area-inset-right, 0px))",
                  display: "grid", gridTemplateColumns: "1fr auto", gap: "6px 10px", alignItems: "center" }}>
      <div style={{ gridColumn: "1 / -1", minWidth: 0 }}>{text}</div>
      <div style={{ minWidth: 0 }}>{slider}</div>
      <div style={{ ...row, flexWrap: "nowrap", justifyContent: "flex-end" }}>{buttons}</div>
    </div>
  );
}

/* Opened from a game: the way back, what was really played, and the hand-over's notes. */
function FromGame({ game }) {
  return (
    <div style={{ marginBottom: 10 }}>
      {game.from ? (
        <p style={{ margin: "0 0 4px" }}>
          <a href={game.from.url}>← Back to the game{game.from.label ? `: ${game.from.label}` : ""}</a>
        </p>
      ) : null}
      <p style={{ margin: 0 }}>
        {game.asPlayed}
        {game.ghosts.length ? <span className="muted"> Faded stones: where they really stopped.</span> : null}
      </p>
      {game.notes.length ? (
        <p className="muted" role="note" style={{ margin: "4px 0 0", fontSize: 13 }}>{game.notes.join(" ")}</p>
      ) : null}
    </div>
  );
}

/* `opened` is the hand-over state the page was opened with (decodeTry), or null. */
function Simulator({ opened }) {
  const phone = useSyncExternalStore(subscribePhone, isPhone, () => false);
  const [start] = useState(() => (opened ? setupFromTry(opened, PARAMS, location.origin) : null));
  const [stones, setStones] = useState(start?.stones ?? []);
  const [color, setColor] = useState(start?.color ?? "red");
  const [mode, setMode] = useState(start?.mode ?? "hit");
  const [targetId, setTargetId] = useState(start?.targetId ?? null);
  const [impactAngle, setImpactAngle] = useState(start?.impactAngle ?? FULL);
  const [lineX, setLineX] = useState(start?.lineX ?? 0);         // a draw's x at the far hog line
  const [split, setSplit] = useState(start?.split ?? NORMAL);
  const [turn, setTurn] = useState(start?.turn ?? "in");
  const [rpm, setRpm] = useState(start?.rpm ?? 10);
  // What came with a game's hand-over, shown until Clear: {from, asPlayed, notes, ghosts}.
  const [game, setGame] = useState(start);
  const [run, setRun] = useState(null);          // {plan, result, before, mode} after a throw
  const [playId, setPlayId] = useState(0);
  // A throw or a replay starts at the hog line, the sheet's bottom edge, which is often below the
  // fold (on a phone, and at 900 px high on a desktop): bring the whole sheet into view so the
  // rock is seen coming in.
  const sheetRef = useRef(null);
  useEffect(() => {
    if (playId > 0) sheetRef.current?.scrollIntoView({ block: "nearest" });
  }, [playId]);
  // The last playId whose replay reached its end: the outcome is said only then, not while the
  // rock is still coming in from the hog line.
  const [playedId, setPlayedId] = useState(0);
  const played = !!run && playedId === playId;
  // The phone bar's height: Throw scrolls the sheet clear of it, and the page ends with that much
  // room so the bar never covers the controls. The sheet is capped to fit above the bar as a hit's
  // set-up draws it (`capH`, the first such height this bar shows), not its height of the moment:
  // the bar is shorter for a draw and can be taller with an outcome and the guard note, and the
  // sheet mustn't resize under a throw.
  const [barH, setBarH] = useState(0);
  const [capH, setCapH] = useState(null);
  const barRef = useCallback(el => {
    if (!el) return undefined;
    setCapH(null);
    const ro = new ResizeObserver(() => {
      setBarH(el.offsetHeight);
      if (el.dataset.layout === "aim") setCapH(c => c ?? el.offsetHeight);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const barRoom = Math.max(capH ?? 0, barH);
  // The set-up lives only in this page, so a pull-to-refresh started on the sheet (where a swipe now
  // scrolls) would wipe it: the page doesn't overscroll into one while the simulator is open.
  useEffect(() => {
    const root = document.documentElement, was = root.style.overscrollBehaviorY;
    root.style.overscrollBehaviorY = "contain";
    return () => { root.style.overscrollBehaviorY = was; };
  }, []);

  const draw = mode === "draw";
  const target = draw ? null : stones.find(s => s.id === targetId) ?? null;
  // The strike point as the rock slider says it (null with no target, or on the target's far side,
  // where the slider shows a full hit), and the line that sets it.
  const line = { split, turn, rpm };
  const rockAim = target ? aimOf({ impactAngle, ...line }, PARAMS) : null;
  const rockValue = rockAim ? Math.max(-AIM_MAX, Math.min(AIM_MAX, rockAim.value)) : 0;
  const setRock = v => setImpactAngle(impactFor(v, line, PARAMS));
  // A new weight, turn or spin keeps the rock and side: the strike point turns with the line.
  const setLine = patch => {
    setImpactAngle(a => keepCut(a, line, { ...line, ...patch }, PARAMS));
    if (patch.split !== undefined) setSplit(patch.split);
    if (patch.turn !== undefined) setTurn(patch.turn);
    if (patch.rpm !== undefined) setRpm(patch.rpm);
  };
  const plan = useMemo(() => {
    if (draw) return planDraw({ color, lineX, split, turn, rpm }, PARAMS);
    return target ? planThrow({ color, targetId, impactAngle, split, turn, rpm }, stones, PARAMS) : null;
  }, [draw, target, color, lineX, targetId, impactAngle, split, turn, rpm, stones]);
  const accuracy = accuracyNote(PARAMS);
  const shown = run ? run.plan : plan;
  // The guard note is about hits: the accuracy note already says how close draws come. After a
  // throw it waits, with the outcome, for the replay to end.
  const note = run ? played && run.mode === "hit" && needsNote(run.plan, run.result, run.before)
    : !draw && needsNote(plan, null, stones);

  const edit = action => {
    const next = editHouse(stones, action);
    setStones(next);
    if (!next.some(s => s.id === targetId)) setTargetId(null);
  };
  // A freshly picked target starts at a full hit along the line the stone comes in on (100%, the
  // slider on its "full" tick), on the side facing the hog line.
  const pick = id => { setTargetId(id); setImpactAngle(impactFor(0, line, PARAMS)); };
  const aim = p => {
    const d = drawFromTarget(p, turn, rpm, PARAMS, [SPLIT.min, SPLIT.max]);
    setLineX(d.lineX);
    setLine({ split: d.split });
  };
  // Hits and draws alike are played from the hog line.
  const fire = () => {
    const { plan: p, result } = draw
      ? throwDraw({ color, lineX, split, turn, rpm }, stones, PARAMS)
      : throwAndRun({ color, targetId, impactAngle, split, turn, rpm }, stones, PARAMS);
    setRun({ plan: p, result, before: stones, mode });
    setPlayId(n => n + 1);
  };
  // Clear empties the ice and drops the game's hand-over; the controls stay as they are.
  const clear = () => {
    setStones([]); setTargetId(null); setImpactAngle(FULL); setLineX(0);
    setRun(null); setGame(null);
  };

  const ready = plan && !plan.invalid;
  const modeSwitch = <ModeSwitch value={run ? run.mode : mode} onChange={setMode} disabled={!!run} />;
  const throwButtons = run ? (
    <>
      <button type="button" className="primary" onClick={() => setPlayId(n => n + 1)}>Replay</button>
      <button type="button" onClick={() => setRun(null)}>Back to set-up</button>
    </>
  ) : <button type="button" className="primary" disabled={!ready} onClick={fire}>Throw</button>;
  const outcome = run && played ? (run.result.removed.length
    ? `Left play: ${run.result.removed.map(nameOf).join(", ")}.` : "Nothing left play.") : null;
  const guardNote = note ? <span role="note" style={{ color: "var(--warn)", fontWeight: 600 }}>{GUARD_NOTE}</span> : null;
  const rockSlider = <RockSlider value={rockValue} disabled={!target || !!run} onChange={setRock} />;
  // On a phone Throw (or Replay and Back to set-up) is in the bar, so the switch and Clear share the
  // top row; elsewhere all of them do.
  return (
    <>
      {game ? <FromGame game={game} /> : null}
      <div style={phone ? undefined : { display: "flex", gap: 24, alignItems: "flex-start" }}>
        <div style={phone ? undefined : { flex: "0 1 440px", minWidth: 0 }}>
          <div style={row}>
            {phone ? modeSwitch : <>{throwButtons}<span style={{ flex: 1 }} />{modeSwitch}</>}
            <span style={{ flex: 1 }} />
            <button type="button" onClick={clear}>Clear</button>
          </div>
          {/* Tall enough for the longest prompt and the guard note (4 lines on a phone, 3 beside
              the controls), so the sheet doesn't jump when the note comes and goes. */}
          <p style={{ margin: "10px 0", minHeight: phone ? "6em" : "4.5em" }}>
            {run ? outcome
              : draw ? <DrawPrompt plan={plan} /> : <Prompt stones={stones} target={target} plan={plan} aim={rockAim} />}
            {guardNote ? <> {guardNote}</> : null}
          </p>
          {/* On a phone the slider is in the bar. */}
          {draw || phone ? null : <div style={{ marginBottom: 10 }}>{rockSlider}</div>}
          <div ref={sheetRef} style={phone ? { scrollMarginBottom: barRoom + 8 } : undefined}>
            <HitSimSheet stones={run ? run.before : stones} mode={run ? run.mode : mode} targetId={targetId}
                         impactAngle={impactAngle} plan={shown} result={run ? run.result : null} playId={playId}
                         color={color} ghosts={game ? game.ghosts : []}
                         maxHeight={phone ? `calc(100svh - ${(capH ?? barH) + 16}px)` : "85vh"}
                         onEdit={edit} onTarget={pick} onImpact={setImpactAngle} onDrawTarget={aim}
                         onPlayed={setPlayedId} />
          </div>
        </div>
        <div style={phone ? { marginTop: 8 } : { flex: "1 1 260px", minWidth: 220 }}>
          <label>Colour, for stones you place and the one you throw</label>
          <Toggle options={[["red", "Red"], ["yellow", "Yellow"]]} value={color} onChange={setColor} />
          <Weight split={split} onChange={v => setLine({ split: v })} />
          <label>Turn, for a right-handed thrower</label>
          <Toggle options={[["in", "In-turn ↻"], ["out", "Out-turn ↺"]]} value={turn} onChange={v => setLine({ turn: v })} />
          <label htmlFor="hs-rpm">Spin: {Math.round(rpm * 10) / 10} rpm</label>
          <input id="hs-rpm" type="range" min={0} max={20} step={1} value={rpm}
                 onChange={e => setLine({ rpm: +e.target.value })} style={{ padding: 0 }} />
          <p className="muted" style={{ fontSize: 13 }}>{accuracy}</p>
          <p className="muted" style={{ fontSize: 13 }}>One outcome per throw: where the stones most
          likely finish on our ice, swept the way people normally sweep.</p>
        </div>
      </div>
      {phone ? (
        <>
          <div style={{ height: barRoom }} />
          <PhoneBar barRef={barRef} layout={run ? "run" : draw ? "draw" : "aim"}
                    buttons={throwButtons} slider={run || draw ? null : rockSlider}
                    text={run ? (played ? <>{outcome}{guardNote ? <> {guardNote}</> : null}</> : "Coming in from the hog line…")
                      : draw ? barDraw(plan, split) : <BarAim stones={stones} target={target} plan={plan} aim={rockAim} />} />
        </>
      ) : null}
    </>
  );
}

export function HitSim() {
  const { user, ready, accounts } = useAuthUser();
  const signedOut = ready && accounts && !user;
  const [err, setErr] = useState("");
  // The hand-over the page was opened with, and `n`, bumped for each one pasted in after: the
  // simulator is keyed on it, so a new `#shot=` sets the page up afresh, as a load of that link
  // would. A hash without `shot=` leaves the page as it is.
  const [opened, setOpened] = useState(() => ({ n: 0, state: decodeTry(location.hash) }));
  useEffect(() => {
    const onHash = () => {
      if (location.hash.includes("shot=")) setOpened(o => ({ n: o.n + 1, state: decodeTry(location.hash) }));
    };
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);
  return (
    <>
      <Header links={[["/", "All games"], ["/hits/try", "Try a shot", true]]} />
      <main>
        {opened.state ? null : (
          <p className="muted" style={{ marginTop: 0 }}>Set up stones in the house, then throw a hit
          (pick a stone and where to strike it) or a draw (pick where it stops), choose the weight and
          the turn, and see where everything finishes.</p>
        )}
        {signedOut ? (
          <Card>
            <p style={{ marginTop: 0 }}>The shot simulator is for signed-in members.</p>
            <button className="primary"
                    onClick={() => signIn().catch(e => setErr(signInTrouble(e)))}>
              Sign in</button>
            {err ? <p className="muted">{err}</p> : null}
          </Card>
        ) : !ready ? <p className="muted">Loading…</p> : <Simulator key={opened.n} opened={opened.state} />}
      </main>
    </>
  );
}
