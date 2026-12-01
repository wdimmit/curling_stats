/* "Try this shot": the state a game page hands the hit simulator, from the rock
 * on screen, and the link it travels in (docs/superpowers/specs/
 * 2026-12-01-try-this-shot-design.md). Pure, and it goes into the game
 * viewer's bundle, so it must not import the simulator's engine (hitsim*.mjs).
 *
 * `shot` is a game view's shot (buildGameView): `stones_before` is the house the
 * rock was thrown into. Sheet frame: metres, origin at the tee, +y up-sheet,
 * +x the thrower's right. */
import { struckStones, curlEnd, turnOf, turnName, hogCrossing, withHash } from "./line.mjs";

// Past this the overhead panel's scale has collapsed; the first sample inside it
// is the earliest track point worth trusting (hitsim-throw.mjs's TRUSTED_Y).
const TRUSTED_Y = 3.0;
// How far a struck stone may sit from its place in the house before (reduce.mjs).
const MATCH_M = 0.10;

const r2 = v => Math.round(v * 100) / 100;
const r3 = v => Math.round(v * 1000) / 1000;
const num = v => typeof v === "number" && Number.isFinite(v);
const code = c => (c === "red" ? "r" : "y");
const stoneRow = s => [code(s.color), r2(s.x), r2(s.y)];
const placed = s => num(s?.x) && num(s?.y);

// The notes a hand-over carries, word for word. A hand-over is a link anyone can be sent, so the
// page (hitsim-ui.mjs setupFromTry) shows only notes in TRY_NOTES and drops any other text.
export const RPM_NOTE = "Spin rate not recorded: 10 rpm.";
export const TURN_NOTE = "Turn not recorded: in-turn.";
// No split: the page opens a draw at Hack weight and a hit at Normal (the user, 12/01), so the
// note goes by the kind of shot the page opens on.
export const SPLIT_NOTES = { draw: "Split not recorded: Hack weight.", hit: "Split not recorded: Normal weight." };
export const HOUSE_NOTE = "The house before this rock isn't known.";
export const HIT_MISSING_NOTE = "The stone this rock hit isn't in the house before it: shown as a draw along its line.";
export const LINE_NOTE = "Line not recorded.";
// The page's own, for a left-hander's rock (hitsim-ui.mjs setupFromTry): its turn buttons are a
// right-hander's, so the rock is set as the right-hander's turn that curls the same way.
export const leftHandedNote = turn => `Thrown left-handed: set as a right-hander's ${turn}-turn, which curls the same way.`;
export const TRY_NOTES = new Set([RPM_NOTE, TURN_NOTE, SPLIT_NOTES.draw, SPLIT_NOTES.hit, HOUSE_NOTE,
  HIT_MISSING_NOTE, LINE_NOTE, leftHandedNote("in"), leftHandedNote("out")]);

/* The state for one rock, or null for one never seen. */
export function shotToTry(shot, { fromUrl, label, houseKnown } = {}) {
  if (!shot || shot.missing) return null;
  const notes = [];
  const before = (Array.isArray(shot.stones_before) ? shot.stones_before : []).filter(placed);
  const turn = { right: "in", left: "out" }[turnOf(shot)] ?? null;
  const rpm = num(shot.spin?.rpm) ? shot.spin.rpm : null;
  const split = num(shot.long_split_s) ? shot.long_split_s : null;
  if (turn == null) notes.push(TURN_NOTE);
  if (rpm == null) notes.push(RPM_NOTE);
  if (houseKnown === false) notes.push(HOUSE_NOTE);

  const out = {
    color: shot.color === "yellow" ? "yellow" : "red",
    split: split == null ? null : r2(split),
    turn,
    rpm: rpm == null ? null : r2(rpm),
  };
  // The turn as the game page names it, from the player's hack: a left-hander's in-turn curls
  // the way a right-hander's out-turn does, and `turn` is the right-hander's.
  const played = turnName(shot);
  if (played) out.played = played;

  // A hit: the stone it struck nearest where it touched, found again in the house before.
  let hit = null;
  const struck = struckStones(shot);
  const c = struck.length ? curlEnd(shot) : null;
  if (c?.hit && placed(c)) {
    const near = struck.reduce((a, p) => (!a || Math.hypot(p.x - c.x, p.y - c.y) < Math.hypot(a.x - c.x, a.y - c.y) ? p : a), null);
    // house_delta's "moved" entries carry the colour of the moved stone at its new place.
    const colour = (shot.house_delta?.moved ?? []).find(m => m.from_x === near.x && m.from_y === near.y)?.color
      ?? (shot.house_delta?.removed ?? []).find(m => m.x === near.x && m.y === near.y)?.color;
    let best = -1, bestD = MATCH_M;
    before.forEach((s, i) => {
      const d = Math.hypot(s.x - near.x, s.y - near.y);
      if ((colour == null || s.color === colour) && d <= bestD) { best = i; bestD = d; }
    });
    if (best >= 0) {
      const t = before[best];
      hit = { target: best, impact: r3(Math.atan2(c.y - t.y, c.x - t.x)) };
    } else {
      notes.push(HIT_MISSING_NOTE);
    }
  }

  const shotOut = { ...out };
  if (hit) {
    Object.assign(shotOut, { kind: "hit", ...hit });
  } else {
    shotOut.kind = "draw";
    const cross = hogCrossing(shot.line?.path);
    const through = (Array.isArray(shot.track) ? shot.track : [])
      .find(p => Array.isArray(p) && num(p[1]) && num(p[2]) && p[2] <= TRUSTED_Y);
    if (cross && num(cross.x)) shotOut.lineX = r2(cross.x);
    else if (through) shotOut.through = [r2(through[1]), r2(through[2])];
    else notes.push(LINE_NOTE);
  }
  if (split == null) notes.push(SPLIT_NOTES[shotOut.kind]);

  return {
    v: 1,
    from: fromUrl ? { url: fromUrl, label: label ?? "" } : null,
    house: before.map(stoneRow),
    shot: shotOut,
    after: (Array.isArray(shot.stones) ? shot.stones : []).filter(placed).map(stoneRow),
    notes,
  };
}

/* base64url (no padding) of the UTF-8 JSON. */
export function encodeTry(state) {
  const bytes = new TextEncoder().encode(JSON.stringify(state));
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/* The state from "#shot=…", "shot=…" or the bare payload; null for anything else. */
export function decodeTry(hashOrString) {
  if (typeof hashOrString !== "string") return null;
  let s = hashOrString.replace(/^#/, "");
  const at = s.indexOf("shot=");
  if (at >= 0) s = s.slice(at + 5).split("&")[0];
  if (!/^[A-Za-z0-9_-]+$/.test(s)) return null;
  try {
    const b64 = s.replace(/-/g, "+").replace(/_/g, "/");
    const bin = atob(b64 + "=".repeat((4 - (b64.length % 4)) % 4));
    const bytes = Uint8Array.from(bin, ch => ch.charCodeAt(0));
    const st = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
    if (st && st.v === 1 && Array.isArray(st.house) && st.shot && typeof st.shot === "object" && !Array.isArray(st.shot)) return st;
  } catch { /* junk */ }
  return null;
}

/* Where the simulator's Back goes: this rock on a page that can't edit. A /c/ page
 * is the edit-access address, and a link carrying it must not travel, so it goes
 * back to the chart's view-only /s/ address (null when it has none). Always a site
 * path -- the simulator keeps only a path or a same-origin URL, and the server's
 * public base URL can differ from the origin the page was served on. Anything else
 * (/g/, /s/) is its own address. */
export function tryFromUrl(pathname, hash, chart) {
  if (!String(pathname ?? "").startsWith("/c/")) return withHash(pathname, hash);
  if (!chart?.share_url) return null;
  // The path of an absolute URL or of one that already is a path. (Not `new URL`: it
  // needs a base, and a literal one is a host the viewer is tested never to name.)
  const path = String(chart.share_url).split("#")[0].split("?")[0]
    .replace(/^[A-Za-z][A-Za-z0-9+.-]*:\/\/[^/]*/, "");
  return path.startsWith("/") ? withHash(path, hash) : null;
}
