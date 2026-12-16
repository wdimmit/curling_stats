/* What a single shot is, and what the page says about it. */
import { RELEASE_TO_ARRIVAL_S, TYPES } from "./constants.mjs";

export const isBlank = s => s && (s.state_known === false || s.missing);
export const typeOf = s => (s ? (s.shot_type || "unknown") : "unknown");
export const isGraded = s => s && typeof s.user_score === "number";
/* A rock a conceded end never threw (timeline.concede in the analyser), or
 * one a charter typed so: listed for its place in the end, thrown by nobody. */
export const notThrown = s => typeOf(s) === "not_thrown";

/* Nobody can grade a rock nobody saw. A blank's fast path is saying where it
 * was thrown and what was on the ice, so its peek carries different controls. */
export const peekMode = s => (isBlank(s) ? "order" : "grade");

/* Moving a rock renumbers all sixteen. On desktop the chip strip shows that
 * happening; the phone has no strip, so the change announces itself -- and
 * says where the colour came from, since `renumber` settles a blank's colour
 * from the alternation around it and the charter has no other way to know. */
export function renumberNotice(before, after) {
  if (!before || !after || before.number === after.number) return null;
  const why = after.color_inferred ? `, ${after.color} by alternation` : "";
  return `End renumbered — this is now rock ${after.number}${why}`;
}

/* Where in the video to start: the lead-in back from the release. A rock whose
 * release nobody saw was thrown about RELEASE_TO_ARRIVAL_S before it arrived,
 * and a rest time is the rock already stopped, a further eight seconds on. A
 * rock settled from its release in a chart older than 2026.10.01.1 carries no
 * release, but its t_enter is that release. */
const TIMED_BY_RELEASE = new Set(["hogged", "release-add", "release-remove"]);
function leadInTime(s, leadIn) {
  if (!s) return null;
  const back = t => t - leadIn;
  if (typeof s.t_release_s === "number") return back(s.t_release_s);
  if (typeof s.t_enter_s === "number")
    return back(s.t_enter_s - (TIMED_BY_RELEASE.has(s.reason) ? 0 : RELEASE_TO_ARRIVAL_S));
  if (typeof s.t_rest_s === "number") return back(s.t_rest_s - 8 - RELEASE_TO_ARRIVAL_S);
  if (typeof s.t_guess_s === "number") return back(s.t_guess_s - RELEASE_TO_ARRIVAL_S);
  return null;
}

/* Where in this game's own video a shot is. A shot outside its own stream --
 * thrown before it began or after it ended, on a camera game -- says which
 * video shows it (`video`, service/streamlinks), and is in none of this one. */
export function shotVideoTime(s, leadIn) {
  if (!s || s.video !== undefined) return null;
  const t = leadInTime(s, leadIn);
  return t === null ? null : Math.max(0, t);
}

/* Which video shows a shot, and where: {id, t}, or null when no stream does.
 * `docVideoId` is this game's own video. */
export function shotVideo(s, leadIn, docVideoId) {
  const t = leadInTime(s, leadIn);
  if (t === null || s.video === null) return null;
  if (s.video) return { id: s.video.id, t: Math.max(0, t + s.video.shift_s) };
  return { id: docVideoId, t: Math.max(0, t) };
}

/* How far YouTube's clock of the game's own video runs ahead of the chart's:
 * `source.video_shift_s`, on a chart read from a live recording that began
 * after the stream did (12/13-12/15/2026, live/recorder). 0 everywhere else.
 * Only the player and the links to the video add it: every other time on
 * the page stays on the chart's clock. */
export function videoShift(doc) {
  const v = doc?.source?.video_shift_s;
  return typeof v === "number" && Number.isFinite(v) ? v : 0;
}

/* A shot's YouTube link, or null when no stream shows it. `shift`
 * (videoShift) moves a link into the game's own video onto YouTube's clock. */
export function shotLink(s, leadIn, docVideoId, shift = 0) {
  const v = shotVideo(s, leadIn, docVideoId);
  if (!v) return null;
  const t = s.video ? v.t : v.t + shift;
  return `https://youtu.be/${v.id}?t=${Math.floor(t)}`;
}

/* One cell of the score table. An end with no board score is not a zero: the
 * board never spoke to it. "–" is a read blank end, "·" is an unread one. */
export const scoreCell = (score, color) =>
  score == null ? "·" : (score[color] ? String(score[color]) : "–");

/* A handicapped game's H column: each team's starting score off its "H" card
 * ("" for a team without one), or null when neither has one and no column is
 * drawn. The final and every running score already include it. */
export const handicapCells = game => {
  const h = game?.handicap;
  if (!h || !(h.red || h.yellow)) return null;
  return { red: h.red ? String(h.red) : "", yellow: h.yellow ? String(h.yellow) : "" };
};

/* Every rock still needing a person, in throwing order, plus the count of
 * rocks detection could not place at all. Both drive the header pill: one is
 * work you can do, the other is work nobody can. */
export function blankQueue(view) {
  const items = [];
  view.ends.forEach(({ end, shots }, ei) => {
    shots.forEach((s, si) => {
      if (isBlank(s))
        items.push({ ei, si, label: `E${end.number} · ${s.label || `shot ${s.number}`}` });
    });
  });
  const unplaced = view.game.ends.reduce((n, e) => n + (e.unplaced_shots || 0), 0);
  return { items, unplaced };
}

/* The next blank after where the cursor is, wrapping to the first. */
export function nextBlankAfter(items, ei, si) {
  if (!items.length) return null;
  const at = items.findIndex(it => it.ei > ei || (it.ei === ei && it.si > si));
  return items[at === -1 ? 0 : at];
}

/* Which group of shot types to show on arriving at a rock, or null for none.
 *
 * A rock nothing has typed opens no group. The detector offers only the four
 * coarse categories and is often wrong -- the fine type is a statement about
 * what was *called*, which is the charter's to give -- so a pre-opened row
 * there would be suggesting an answer nobody has.
 *
 * Otherwise the row stays where the charter left it, and moves only when this
 * rock's type is not in the group already open. That keeps a stable click
 * target through a run of similar shots, while never showing a typed rock
 * with nothing highlighted, which reads as ungraded when it is not.
 *
 * Only ever consulted on arriving at a different rock. Applied on every
 * render it would fight the charter: clicking "Hit" to turn a draw into a hit
 * would snap the row back to Draw before the type could be picked.
 */
export function openGroupFor(type, openGroup) {
  if (!type || type === "unknown") return null;
  if (TYPES.some(t => t.group === openGroup && t.id === type)) return openGroup;
  return TYPES.find(t => t.id === type)?.group ?? null;
}
