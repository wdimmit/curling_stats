/* Try a hit: set up stones in the house, pick one to hit and where on it, choose the
 * weight and the turn, and watch every stone the hit moves slow and curl to rest.
 *
 * One outcome per throw, from the engine the fits were run through
 * (core/hitsim-throw.mjs and core/hitsim.mjs) with the fitted PARAMS. The set-up and the
 * notes are core/hitsim-ui.mjs; the drawing and the gestures are HitSimSheet.jsx.
 *
 * With accounts on it is for people signed in, like the ice reports.
 *
 * Laid out by the site's PHONE_QUERY, as the viewer is: on a phone everything stacks under
 * the sheet; elsewhere the controls sit beside it. */
import { useMemo, useState, useSyncExternalStore } from "react";
import { signIn } from "./auth.js";
import { HitSimSheet } from "./HitSimSheet.jsx";
import { signInTrouble } from "./signinState.mjs";
import { Card, Header } from "./ui.jsx";
import { useAuthUser } from "./useAuth.js";
import { PHONE_QUERY } from "../core/constants.mjs";
import { PARAMS } from "../core/hitsim.mjs";
import { planThrow, throwAndRun } from "../core/hitsim-throw.mjs";
import { GUARD_NOTE, WEIGHT_MARKS, accuracyNote, editHouse, needsNote } from "../core/hitsim-ui.mjs";

// From a little heavier than Peel (the fits saw hits down to about 7 s) to past Hack.
const SPLIT = { min: 7, max: 15 };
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

const nameOf = s => (s.id === "shooter" ? `the thrown ${s.color}` : s.color);

/* What the set-up says before a throw: what to tap next, or what's wrong with the hit. */
function Prompt({ stones, target, plan }) {
  if (!stones.length) {
    return "Tap the ice to place a stone. Drag a stone to move it, or off the sheet to remove it.";
  }
  if (!target) return "Tap a stone to hit it.";
  if (plan.invalid === "behind") {
    return "The thrown stone can't reach that side of the target. Tap a point facing the hog line.";
  }
  if (plan.invalid === "too-light") return "Too light: at this weight it stops before it gets there.";
  const rock = `How much rock: ${Math.round(plan.rockCovered * 100)}%.`;
  if (plan.blockedBy !== null) {
    return `${rock} Another stone is in the way (ringed). Throw anyway to play it off that stone.`;
  }
  return `${rock} Tap around the target to change where it's struck.`;
}

function Simulator() {
  const phone = useSyncExternalStore(subscribePhone, isPhone, () => false);
  const [stones, setStones] = useState([]);
  const [color, setColor] = useState("red");
  const [targetId, setTargetId] = useState(null);
  const [impactAngle, setImpactAngle] = useState(FULL);
  const [split, setSplit] = useState(NORMAL);
  const [turn, setTurn] = useState("in");
  const [rpm, setRpm] = useState(10);
  const [run, setRun] = useState(null);          // {plan, result, before} after a throw
  const [playId, setPlayId] = useState(0);

  const target = stones.find(s => s.id === targetId) ?? null;
  const plan = useMemo(
    () => (target ? planThrow({ color, targetId, impactAngle, split, turn, rpm }, stones, PARAMS) : null),
    [target, color, targetId, impactAngle, split, turn, rpm, stones]);
  const accuracy = accuracyNote(PARAMS);
  const shown = run ? run.plan : plan;
  const note = run ? needsNote(run.plan, run.result, run.before) : needsNote(plan, null, stones);

  const edit = action => {
    const next = editHouse(stones, action);
    setStones(next);
    if (!next.some(s => s.id === targetId)) setTargetId(null);
  };
  const pick = id => { setTargetId(id); setImpactAngle(FULL); };
  const fire = anyway => {
    const { plan: p, result } = throwAndRun({ color, targetId, impactAngle, split, turn, rpm },
                                            stones, PARAMS, { anyway });
    setRun({ plan: p, result, before: stones });
    setPlayId(n => n + 1);
  };
  const clear = () => { setStones([]); setTargetId(null); setRun(null); };

  const ready = plan && !plan.invalid;
  return (
    <div style={phone ? undefined : { display: "flex", gap: 24, alignItems: "flex-start" }}>
      <div style={phone ? undefined : { flex: "0 1 440px", minWidth: 0 }}>
        <div style={row}>
          {run ? (
            <>
              <button type="button" className="primary" onClick={() => setPlayId(n => n + 1)}>Replay</button>
              <button type="button" onClick={() => setRun(null)}>Back to set-up</button>
            </>
          ) : (
            <>
              <button type="button" className="primary" disabled={!ready || plan.blockedBy !== null}
                      onClick={() => fire(false)}>Throw</button>
              {ready && plan.blockedBy !== null ? (
                <button type="button" onClick={() => fire(true)}>Throw anyway</button>
              ) : null}
            </>
          )}
          <span style={{ flex: 1 }} />
          <button type="button" onClick={clear}>Clear</button>
        </div>
        {/* Tall enough for the longest prompt and the guard note (4 lines on a phone, 3 beside
            the controls), so the sheet doesn't jump when the note comes and goes. */}
        <p style={{ margin: "10px 0", minHeight: phone ? "6em" : "4.5em" }}>
          {run ? (run.result.removed.length
            ? `Left play: ${run.result.removed.map(nameOf).join(", ")}.` : "Nothing left play.")
            : <Prompt stones={stones} target={target} plan={plan} />}
          {note ? <> <span role="note" style={{ color: "var(--warn)", fontWeight: 600 }}>{GUARD_NOTE}</span></>
            : null}
        </p>
        <HitSimSheet stones={run ? run.before : stones} targetId={targetId} impactAngle={impactAngle}
                     plan={shown} result={run ? run.result : null} playId={playId} color={color}
                     onEdit={edit} onTarget={pick} onImpact={setImpactAngle} />
      </div>
      <div style={phone ? { marginTop: 8 } : { flex: "1 1 260px", minWidth: 220 }}>
        <label>Colour, for stones you place and the one you throw</label>
        <Toggle options={[["red", "Red"], ["yellow", "Yellow"]]} value={color} onChange={setColor} />
        <Weight split={split} onChange={setSplit} />
        <label>Turn, for a right-handed thrower</label>
        <Toggle options={[["in", "In-turn ↻"], ["out", "Out-turn ↺"]]} value={turn} onChange={setTurn} />
        <label htmlFor="hs-rpm">Spin: {rpm} rpm</label>
        <input id="hs-rpm" type="range" min={0} max={20} step={1} value={rpm}
               onChange={e => setRpm(+e.target.value)} style={{ padding: 0 }} />
        <p className="muted" style={{ fontSize: 13 }}>{accuracy}</p>
        <p className="muted" style={{ fontSize: 13 }}>One outcome per throw: where the stones most
        likely finish on our ice, swept the way people normally sweep.</p>
      </div>
    </div>
  );
}

export function HitSim() {
  const { user, ready, accounts } = useAuthUser();
  const signedOut = ready && accounts && !user;
  const [err, setErr] = useState("");
  return (
    <>
      <Header links={[["/", "All games"], ["/hits/try", "Try a hit", true]]} />
      <main>
        <p className="muted" style={{ marginTop: 0 }}>Set up stones in the house, pick one to hit and
        where, choose the weight and the turn, and see where everything finishes.</p>
        {signedOut ? (
          <Card>
            <p style={{ marginTop: 0 }}>The hit simulator is for signed-in members.</p>
            <button className="primary"
                    onClick={() => signIn().catch(e => setErr(signInTrouble(e)))}>
              Sign in</button>
            {err ? <p className="muted">{err}</p> : null}
          </Card>
        ) : !ready ? <p className="muted">Loading…</p> : <Simulator />}
      </main>
    </>
  );
}
