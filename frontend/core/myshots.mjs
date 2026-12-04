/* My shots: every rock one person threw, across the games they said they
 * played, grouped by what kind of shot it was and which way it turned.
 *
 * Each game arrives graded and cut down to the player by the server
 * (timeline.for_player, /api/me/plays/{game}/doc), so it is laid out here
 * with no overrides -- the parity test in test_viewer_js.py holds that to
 * what the viewer shows. The figures are the Detail pane's own (lineNumbers,
 * lineFigures), so a rock reads the same here as on its game's page.
 *
 * Pure -- core/** may not touch the DOM. */
import { SCATTERBOX, TYPE } from "./constants.mjs";
import { roleText } from "./format.mjs";
import { aimFrame, aimLines } from "./delivery.mjs";
import {
  ON_M, feetInches, formatHash, lineFigures, lineNumbers, median, narrowOf, sideNames, turnName, withHash,
} from "./line.mjs";
import { groupOf, positionLabel } from "./report.mjs";
import { notThrown, typeOf } from "./shots.mjs";
import { buildGameView, endIdentity, endKey } from "./timeline.mjs";

// The report's groups as this page shows them: a guard is a draw that stops
// short, so the two are one group here. The rocks table still names each.
export const SHOT_GROUPS = [["Hit", ["Hit"], "Hits"], ["Draw", ["Draw", "Guard"], "Draws & guards"],
                            ["Other", ["Other"], "Other rocks"]];
// From the curl and the hack the player threw from (line.turnName).
export const TURNS = [["in-turn", "In-turn"], ["out-turn", "Out-turn"], [null, "Turn not known"]];

const OTHER = { red: "yellow", yellow: "red" };
const capital = w => (w ? w[0].toUpperCase() + w.slice(1) : w);

/* Which of its team's players threw a rock, counting from 1: the slot, or on
 * a document older than slots, the position's place. Mirrors
 * timeline.slot_of. */
export function slotOf(shot, fmt) {
  const k = shot?.thrower_slot;
  if (Number.isInteger(k)) return k;
  const i = fmt.positions.indexOf(shot?.position);
  return i >= 0 ? i + 1 : null;
}

/* What "I played…" offers: each slot, by name and by the rocks it throws --
 * "Skip" and "7th & 8th", or in doubles "Player B" and "2nd–4th". For a team
 * of three (`short`), only the three who threw: Lead, Second, Skip. */
export const positionChoices = (fmt, short = false) => fmt.positions
  .map((p, i) => ({ slot: i + 1, label: positionLabel(p, fmt), role: roleText(fmt, i + 1, short) }))
  .filter(c => c.role);

/* The ends "I played…" can mark as switched (doubles): each end of the view
 * by the number it was detected with -- what Source.switched_ends keys on --
 * and the number it shows. */
export const endChoices = view => view.ends.map(({ end }) => ({ id: endIdentity(end), number: end.number }));

/* The ends `color`'s pair switched, as the game says: the document's own
 * roles_swapped (api.game_doc serves Source.switched_ends there), by end
 * identity. A swap only a chart holds (an end-level override) is the
 * chart's, not the game's, so it is not one of these. */
export const switchedEnds = (view, color) => view.ends
  .filter(({ end }) => end.roles_swapped?.[color] === true)
  .map(({ end }) => endIdentity(end));

/* The chart's own swap of `color` on end `e`, turned off: an end-level
 * override from before switched ends lived on the game, which would keep the
 * End box ticked once the game's mark is gone. {key, fields} for the
 * override store, or null when the chart holds no such swap. */
export function chartSwapOff(overrides, g, e, color) {
  const key = endKey(g, e);
  const held = overrides?.[key]?.roles_swapped;
  if (!held || typeof held !== "object" || held[color] !== true) return null;
  return { key, fields: { roles_swapped: { ...held, [color]: false } } };
}

/* "4–7", "2 & 4", "2, 3 & 5": end numbers as a person says them -- a run of
 * three or more as a range, every other end on its own. */
export function endsText(ns) {
  const parts = [];
  for (let i = 0; i < ns.length;) {
    let j = i;
    while (j + 1 < ns.length && ns[j + 1] === ns[j] + 1) j++;
    if (j - i >= 2) parts.push(`${ns[i]}–${ns[j]}`);
    else for (let k = i; k <= j; k++) parts.push(String(ns[k]));
    i = j + 1;
  }
  return parts.length > 1 ? `${parts.slice(0, -1).join(", ")} & ${parts[parts.length - 1]}` : parts[0] || "";
}

/* The line under the switched ends: what saving does, and -- once some are
 * marked -- which ends they are, by the numbers the game shows. */
export function switchNote(numbers) {
  const tail = "Your partner gets the rocks you did not, in every end: saving marks the game for both of you.";
  if (!numbers.length) return tail;
  return `You threw the other rocks in end${numbers.length > 1 ? "s" : ""} ${endsText(numbers)}. ${tail}`;
}

/* What "I played…" saves. The switched ends go only when the person touched
 * them, so a partner saving their own rocks never unmarks the game's; ticked
 * off, they go as none, which clears them for both. */
export function playBody({ path, color, slot, touched, on, flips }) {
  const body = { path, color, slot };
  if (touched) body.switched_ends = on ? [...flips].sort((a, b) => a - b) : [];
  return body;
}

/* "Dimmit · Skip (7th & 8th)": a play as the report lists it. A slot its
 * team of three had nobody in -- saved before the team was marked -- says
 * so rather than naming rocks nobody threw. */
export function playText(play) {
  const team = play.teams?.[play.color] || capital(play.color);
  const fmt = play.format;
  const role = roleText(fmt, play.slot, (play.short_handed || []).includes(play.color));
  if (!role) return `${team} · This team played with three. Pick your rocks again`;
  return `${team} · ${positionLabel(fmt.positions[play.slot - 1], fmt)} (${role})`;
}

const shortDay = d => d.toLocaleDateString(undefined, { month: "short", day: "numeric" });

/* "Sep 29" and "v Grant": when a game was and who against, from the
 * player's side -- the sheet when nobody has named the other team. */
function gameParts(play, day) {
  const when = play.played_at ? day(new Date(play.played_at)) : "Undated";
  const them = play.teams?.[OTHER[play.color]];
  return { when, against: them ? `v ${them}` : play.sheet ? `sheet ${play.sheet}` : "" };
}

/* "Sep 29 v Grant": the game a rock was thrown in, from the player's side.
 * `day` formats the date, so the rest is testable without a locale. */
export function gameText(play, day = shortDay) {
  const { when, against } = gameParts(play, day);
  return !against ? when : against.startsWith("v ") ? `${when} ${against}` : `${when} · ${against}`;
}

/* The game filter's words. `off` is the Set of games left out, by source id:
 * the button's label, the games named beside it -- three at most, past which
 * the count says it -- and the line over the report. */
export function pickedText(plays, off, day = shortDay, who = null, starred = false) {
  const n = plays.length;
  const on = plays.filter(p => !off.has(p.source_id));
  const all = on.length === n;
  const games = k => `${k} game${k === 1 ? "" : "s"}`;
  const which = all ? (n === 1 ? "1 game" : `all ${n} games`) : `${on.length} of ${games(n)}`;
  return {
    on: on.length,
    all,
    label: !on.length ? "No games" : all ? (n === 1 ? "1 game" : `All ${n} games`) : `${on.length} of ${games(n)}`,
    names: !all && on.length && on.length <= 3 ? on.map(p => gameText(p, day)).join(", ") : "",
    intro: !on.length ? `Pick at least one game to see ${who ? `${who}'s` : "your"} rocks.`
      : `Every rock ${who || "you"} ${starred ? "starred" : "threw"} in ${which}, by shot and by turn. The turn is read from the way the rock curled and the hack ${who ? "they" : "you"} threw from.`,
  };
}

/* The rocks of `rows` that are starred. `stars` is a Map of game (source id)
 * to the Set of its starred rocks' names (Play.starred). */
export function starredRows(rows, stars) {
  return rows.filter(r => r.rock && stars.get(r.sourceId)?.has(r.rock));
}

/* The words for the Starred filter: its chip, over `count` starred rocks in
 * the games picked, and the line when none of them is. */
export function starredText(count, who = null) {
  return {
    label: `★ Starred · ${count}`,
    empty: who ? `${who} has not starred any rocks in these games.`
      : "No starred rocks in these games. Press ☆ beside a rock to star it.",
  };
}

/* "A", "A and B", "A, B and C". */
export const andList = names => (names.length < 2 ? names[0] || ""
  : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`);

/* The words for sharing your report with your teams: the switch's, and the
 * page's footer either way. `sharing` is /api/me/shots-sharing's answer, or
 * null while it loads. */
export function sharingText(sharing) {
  const teams = andList(sharing?.teams || []);
  const on = Boolean(sharing?.share);
  return {
    label: "Let my teammates see my shots, in games and practice",
    note: on ? `Members of ${teams} can see your games and rocks here, and your practice throws on Practice shots.`
      : `Members of ${teams} would see your games and rocks here, and your practice throws on Practice shots, but not change them.`,
    footer: on ? `You and members of ${teams} can see this page. Only you can change it.`
      : "Only you can see which games you played and this page.",
  };
}

/* One line of the game filter's list: when, against whom, where you threw,
 * and how many of your rocks it holds -- "…" while it loads. `got` is the
 * game's loaded rocks, as the page keeps them. */
export function pickerRow(play, got, day = shortDay) {
  const { when, against } = gameParts(play, day);
  const fmt = play.format;
  const n = got?.rows?.length;
  return {
    when, against: against || play.title || "",
    position: fmt ? positionLabel(fmt.positions[play.slot - 1], fmt) : "",
    rocks: !got ? "…" : got.failed ? "–" : `${n} rock${n === 1 ? "" : "s"}`,
  };
}

/* The rocks `play`'s player threw in `doc`, one row each, and how many of
 * theirs were never seen. */
export function playerRocks(play, doc, day = shortDay) {
  const view = buildGameView(doc, 0, {});
  const game = gameText(play, day);
  const rows = [];
  let missing = 0;
  for (const { end, shots } of view.ends) {
    for (const s of shots) {
      if (s.color !== play.color || slotOf(s, view.format) !== play.slot) continue;
      if (notThrown(s)) continue;
      if (s.missing) { missing++; continue; }
      const type = typeOf(s);
      const nums = lineNumbers(s, doc);
      rows.push({
        key: `${play.source_id}.${end.number}.${s.number}`,
        sourceId: play.source_id,
        // Its name for its clip (service/gameclips.py), when clips are on.
        rock: s.rock ?? null, playedAt: play.played_at || "", game,
        end: end.number, number: s.number,
        type, typeName: TYPE[type]?.name ?? type, group: groupOf(type),
        turn: nums.turn, turnName: turnName(s, nums.turn), nums, figures: lineFigures(s, doc, nums).figures,
        path: aimFrame(s, doc), lines: aimLines(s, doc),
        href: play.view_path ? withHash(play.view_path, formatHash({ e: end.number, s: s.number })) : null,
      });
    }
  }
  return { rows, missing };
}

/* The rocks table's columns: every figure any of `rows` has, in the figures'
 * own order. A game charted before spin was read has no Rotation figure, so
 * a group spanning it and a newer game is not laid out by its first row. */
export function tableColumns(rows) {
  const cols = [];
  for (const r of rows) {
    let at = 0;
    for (const f of r.figures) {
      const i = cols.findIndex(c => c.key === f.key);
      if (i >= 0) at = i + 1;
      else cols.splice(at++, 0, { key: f.key, label: f.label });
    }
  }
  return cols;
}

/* A group's numbers. The broom counts are by side of the turn when there is
 * one -- `plus` narrow, `minus` wide -- and by the thrower's right and left
 * when there is not. `rows` are shotGroups' drawn rows: `mirrored` counts the
 * ones from the other hack. */
export function summarize(rows, turn) {
  const splits = rows.map(r => r.nums.split_s).filter(Number.isFinite);
  const missed = rows.filter(r => typeof r.nums.miss_m === "number");
  const side = r => (turn ? narrowOf(r.nums.miss_m, turn) : r.nums.miss_m);
  const broom = { n: missed.length, median: median(missed.map(side)), on: 0, plus: 0, minus: 0 };
  for (const r of missed) {
    if (r.nums.on_broom) broom.on++;
    else if (side(r) > 0) broom.plus++;
    else broom.minus++;
  }
  return {
    n: rows.length,
    weight: { n: splits.length, median: median(splits),
              lo: splits.length ? Math.min(...splits) : null,
              hi: splits.length ? Math.max(...splits) : null },
    broom,
    noMiss: rows.length - missed.length,
    noWeight: rows.length - splits.length,
    noPath: rows.filter(r => !r.path).length,
    mirrored: rows.filter(r => r.mirrored).length,
    mirroredHack: rows.find(r => r.mirrored)?.nums.hack ?? null,
  };
}

/* Every word the summary row shows, so the page does no arithmetic. */
export function summaryText(sum, turn) {
  const [plus, minus] = turn ? ["narrow", "wide"] : ["right", "left"];
  const w = sum.weight, b = sum.broom;
  const typical = b.n === 0 ? "–"
    : Math.abs(b.median) <= ON_M ? "On the broom"
    : `${feetInches(b.median)} ${b.median > 0 ? plus : minus}`;
  const some = (k, what) => (k ? `${k} ${what}` : null);
  return {
    count: `${sum.n} rock${sum.n === 1 ? "" : "s"}`,
    weight: w.n === 0 ? "–" : `${w.median.toFixed(1)} s`
      + (w.n > 1 && w.hi > w.lo ? ` (${w.lo.toFixed(1)}–${w.hi.toFixed(1)})` : ""),
    broom: b.n === 0 ? "–" : `${b.on} on · ${b.minus} ${minus} · ${b.plus} ${plus}`,
    typical,
    notes: [some(sum.noMiss, "not measured at the broom"), some(sum.noWeight, "not timed"),
            some(sum.noPath, "with no delivery path"),
            some(sum.mirrored, `from the ${sum.mirroredHack ?? "other"} hack, drawn mirrored`)].filter(Boolean),
  };
}

/* The way a group's rocks are drawn as curling, which names the sides of its
 * summary and charts wide and narrow. An in-turn from the other hack curls
 * the other way, so an in-turn or out-turn group takes the way most of its
 * rocks curled -- on a tie, the left hack's, which nearly everyone throws
 * from. A turn not known has it only when every rock curled the same way. */
function frameOf(rows, name) {
  if (!name) {
    const curls = new Set(rows.map(r => r.turn ?? null));
    return curls.size === 1 ? [...curls][0] : null;
  }
  const right = rows.filter(r => r.turn === "right").length, left = rows.length - right;
  return right > left ? "right" : left > right ? "left" : name === "in-turn" ? "right" : "left";
}

/* A rock's three lines (aimLines'), mirrored across its aim line. */
function flipLines(ls) {
  const end = e => ({ ...e, dx: -e.dx });
  const one = l => l && { ...l, from: end(l.from), to: end(l.to) };
  return { ...ls, slide: one(ls.slide), release: one(ls.release), final: one(ls.final) };
}

/* A rock as its group draws it: one that curled against the group's way --
 * thrown from the other hack -- mirrored, so its wide side lands on the
 * others' wide side. */
function framed(r, turn) {
  if (!turn || !r.turn || r.turn === turn) return r;
  const flip = v => (typeof v === "number" ? -v : v);
  const p = r.path;
  return {
    ...r, turn, mirrored: true,
    nums: { ...r.nums, miss_m: flip(r.nums.miss_m), slide_m: flip(r.nums.slide_m),
            release_m: flip(r.nums.release_m), turn },
    lines: r.lines && flipLines(r.lines),
    path: p && { ...p, pts: p.pts.map(q => ({ ...q, dx: -q.dx })),
                 start: p.start && { ...p.start, dx: -p.start.dx },
                 release: p.release && { ...p.release, dx: -p.release.dx } },
  };
}

/* The rocks in fixed order -- Hit, Draw & guard, Other, each in-turn, then
 * out-turn, then not known -- with the groups nobody threw left out. Within
 * a group, newest game first, a game's rocks together, then by end and rock.
 * `rows` are the rocks as thrown, for the table; `drawn` the same rocks as
 * the summary and the charts read them, in the frame `turn` names. */
export function shotGroups(rows) {
  const out = [];
  for (const [group, kinds, plural] of SHOT_GROUPS) {
    for (const [name, words] of TURNS) {
      const these = rows.filter(r => kinds.includes(r.group) && (r.turnName ?? null) === name);
      if (!these.length) continue;
      const desc = (x, y) => (x < y ? 1 : x > y ? -1 : 0);
      these.sort((a, b) => desc(a.playedAt, b.playedAt) || desc(a.sourceId, b.sourceId)
        || a.end - b.end || a.number - b.number);
      const turn = frameOf(these, name);
      const drawn = these.map(r => framed(r, turn));
      out.push({ id: `${group}-${name ?? "unknown"}`, group, turnName: name, turn,
                 label: `${plural} · ${words}`, rows: these, drawn,
                 summary: summarize(drawn, turn) });
    }
  }
  return out;
}

const r1 = v => +(+v).toFixed(1);
const FOOT_M = 0.3048;

/* Where each rock of a group crossed the broom against its weight. Across is
 * the miss in the thrower's frame, + right, so the sides read wide and narrow
 * by the group's turn as the overlay beside it does; down is the split, the
 * heavier (shorter) at the top. A rock past `maxFeet` sits on the edge,
 * marked clipped. `key` picks the line: the final (`miss_m`, today's chart),
 * or `release_m` or `slide_m`. `place(m, split)` puts one more rock on it. */
export function missScatter(rows, turn, box = SCATTERBOX, key = "miss_m") {
  const { w, h, maxFeet, pad } = box;
  const plotted = rows.filter(r => typeof r.nums[key] === "number" && Number.isFinite(r.nums.split_s));
  const reach = Math.max(FOOT_M, ...plotted.map(r => Math.abs(r.nums[key])));
  const feet = Math.min(maxFeet, Math.ceil(reach / FOOT_M - 1e-9));
  const half = feet * FOOT_M;
  const splits = plotted.map(r => r.nums.split_s);
  // A tick every half second, or every one or two across a group that runs
  // from guard weight to a peel: a label every few pixels reads as none.
  const least = splits.length ? Math.min(...splits) : 13.5;
  const most = splits.length ? Math.max(...splits) : 14.5;
  const step = most - least <= 3 ? 0.5 : most - least <= 6 ? 1 : 2;
  let lo = Math.floor(least / step) * step, hi = Math.ceil(most / step) * step;
  // At least a second tall, widened a step at a time so the ticks stay on it.
  while (hi - lo < 1 - 1e-9) {
    lo -= step;
    if (hi - lo < 1 - 1e-9) hi += step;
  }
  const plotW = w - pad.l - pad.r, plotH = h - pad.t - pad.b;
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const X = x => pad.l + (clamp(x, -half, half) + half) / (2 * half) * plotW;
  const Y = s => pad.t + (clamp(s, lo, hi) - lo) / (hi - lo) * plotH;
  const xTicks = [];
  // Every foot, labelled every other one past three feet a side.
  for (let k = -feet; k <= feet; k++) {
    const label = feet > 3 && k % 2 ? "" : k === 0 ? "0" : `${Math.abs(k)} ft`;
    xTicks.push({ x: r1(X(k * FOOT_M)), label, zero: k === 0 });
  }
  const yTicks = [];
  for (let s = lo; s <= hi + 1e-9; s += step) {
    yTicks.push({ y: r1(Y(s)), label: s.toFixed(step < 1 ? 1 : 0) });
  }
  const sides = sideNames(turn);
  return {
    w, h, plot: { x: pad.l, y: pad.t, w: plotW, h: plotH },
    band: { x: r1(X(-ON_M)), y: pad.t, w: r1(X(ON_M) - X(-ON_M)), h: plotH },
    xTicks, yTicks,
    sides: [{ x: pad.l + 2, y: pad.t - 8, text: sides[0], anchor: "start" },
            { x: pad.l + plotW - 2, y: pad.t - 8, text: sides[1], anchor: "end" }],
    xLabel: "at the broom", yLabel: "hog to hog, s",
    points: plotted.map(r => ({
      key: r.key, href: r.href, cx: r1(X(r.nums[key])), cy: r1(Y(r.nums.split_s)),
      hollow: !!r.nums.split_estimated,
      clipped: Math.abs(r.nums[key]) > half,
    })),
    place: (m, split) => ({ x: r1(X(m)), y: r1(Y(split)), clipped: Math.abs(m) > half }),
    skipped: rows.length - plotted.length,
    clipped: plotted.filter(r => Math.abs(r.nums[key]) > half).length,
  };
}

/* A rock's clip from its game's clip state (/api/me/plays/{id}/doc's
 * `clips`), when one can be played: {clip: true, burned?, overlay?}; else null. */
export function rockClip(row, clips) {
  const c = row.rock ? clips?.rocks?.[row.rock] : null;
  return c && c.clip === true ? c : null;
}

/* The games table's word on a game's clips, over the rocks the report lists
 * for it; null when clips are not on. */
export function clipText(rows, clips) {
  if (!clips || !rows.length) return null;
  const states = rows.map(r => (r.rock && clips.rocks?.[r.rock]) || null);
  if (states.some(c => !c || c.clip === false)) return "Clips on their way…";
  const made = states.filter(c => c.clip === true).length;
  if (made === rows.length) return `${made} clip${made === 1 ? "" : "s"}`;
  if (made) return `${made} of ${rows.length} clips`;
  if (states.every(c => c.reason === "video_gone")) return "No clips: the video is no longer kept";
  return "No clips";
}
