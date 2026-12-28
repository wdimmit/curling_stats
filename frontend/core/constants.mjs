/* Numbers and tables the whole frontend agrees on.
 *
 * Plain ESM with no React and no DOM, because the Python test suite imports
 * this directly under bare node -- see tests/test_viewer_js.py.
 */

/* The house is painted with literal colours rather than CSS variables: var()
 * in a presentation attribute is not dependable, and a house that silently
 * fails to paint is far worse than one that does not follow the theme. */
export const PAINT = {
  ice: "#fffdf7", iceLine: "#cfc8b6", rail: "#8c8472",
  twelve: "#3f9c47", four: "#3b4fa8", granite: "#9a9a95",
  graniteEdge: "#5f5f5b", red: "#d13438", yellow: "#e8b400",
  warn: "#8a4f12", accent: "#16130c", thrown: "#ffffff",
};

/* Metres. The SVG user-space unit is a metre, which is why none of the
 * geometry below needs a scale factor. */
export const R = {
  button: 0.152, four: 0.610, eight: 1.219, twelve: 1.829, stone: 0.142,
  inHouse: 1.971, hog: 6.401, back: -1.829, halfWidth: 2.375,
};

// Keep placed stones where they can still be seen: the viewBox stops at 6.0,
// short of the hog line, and a stone dropped past it would vanish.
export const LIMIT = { x: R.halfWidth - R.stone, yLo: -2.45, yHi: 5.9 };

export const DRAG_MIN_M = 0.03;   // below this a pointer gesture is a click
export const SAVE_DEBOUNCE_MS = 800;
export const TYPICAL_GAP_S = 45;  // a club delivery about every 45 s
export const POLL_MS = 15000;
/* How often a page showing a game still being played looks for its next end.
 * An end takes ~15 minutes and is published within a few of finishing, so a
 * half minute is prompt without being busy; the ETag makes an unchanged
 * answer a 304. */
export const LIVE_POLL_MS = 30000;
// Mirrors of the server's numbers, pinned equal by TestFlagConstants.
export const NOTE_MAX = 2000;       // api.MAX_FLAG_NOTE: longest flag note
export const VIDEO_LEAD_IN_S = 5;   // timeline.VIDEO_LEAD_IN_S: t_video_s's lead-in, and the viewer's default
export const RELEASE_TO_ARRIVAL_S = 15;  // timeline.RELEASE_TO_ARRIVAL_S: an unseen release, before the arrival

/* Must stay byte-identical to the phone block in style.css. The JS gate and
 * the stylesheet gate being the same string is what keeps the behaviour that
 * assumes the phone shell from applying where the shell does not. A test
 * asserts the two are equal. */
export const PHONE_QUERY = "(max-width: 640px) and (min-height: 461px)";

/* The wide desktop layout (spec 2026-10-15): the charting bar under the
 * video, the figures under the house, one line chart the height of the page.
 * From 1500 px, so a 14-inch laptop (a 1512 x 827 window) gets it as well as
 * a 1080p screen (amended 2026-10-20; it was 1700).
 * React decides what renders by this; style.css lays it out by the same
 * string, byte for byte -- a test asserts it, as for PHONE_QUERY. */
export const WIDE_QUERY = "(min-width: 1500px)";

/* The portrait iPad layout (spec 2026-10-16): a coarse pointer held upright,
 * between a phone and a desktop. React decides what renders by this;
 * style.css lays it out by the same string, byte for byte -- a test asserts
 * it, as for WIDE_QUERY. */
export const TABLET_QUERY = "(any-pointer: coarse) and (orientation: portrait) and (min-width: 700px) and (max-width: 1199px)";

/* The phone viewer's bottom tabs, in order: the one table the tab bar draws
 * and a link's #tab= is checked against. */
export const WATCH_TABS = [["house", "House"], ["detail", "Detail"], ["delivery", "Delivery"],
                           ["timing", "Timing"]];

/* The Detail pane's sheet strip: the whole sheet, thrower at the bottom, in
 * a 150x420 px box -- about 3x wider across than along. Metres y0..y1 from
 * the destination tee. */
export const STRIPBOX = { w: 150, h: 420, y0: -2.3, y1: 38.9, half: 2.375 };
/* The desktop strip before it is turned on its side: ×1.5 across (24 px/m
 * against 16 px/m along), so the whole sheet fits under the video. */
export const DESKBOX = { w: 114, h: 660, y0: -2.3, y1: 38.9, half: 2.375 };
/* The delivery close up (core/delivery.mjs): metres past the throwing tee
 * `from`..`to` along, `across` metres across -- the window only widens for a
 * rock that will not fit. The phone's is upright, about ×7 across; the
 * desktop's lies under the sideways strip, about ×4. */
export const DELIVERYBOX = { w: 358, h: 395, side: false, from: -4.0, to: 8.05, across: 1.6,
                             pad: { l: 34, r: 8, t: 10, b: 26 } };
export const DESKDELIVERYBOX = { w: 660, h: 230, side: true, from: -4.0, to: 8.05, across: 0.9,
                                 pad: { l: 10, r: 34, t: 18, b: 8 } };
/* The club's 4 ft centre stripe: its edges, metres either side of the centre
 * line. Mirrors geometry/sideview.py STRIP_HALF_M, which the long cameras'
 * calibration reads off the same paint; a test pins the two together. It is
 * painted in front of each house, not through or behind it. */
export const STRIPE_HALF_M = 0.6096;
/* The delivery opened large (spec 2026-10-15 §2): drawn ~1.5x, so a tick
 * every 2 in between the figured 6 in ones, and the paint under it. SPEEDBOX
 * is the speed chart under it: the same `from`/`to` and left and right pads,
 * so a point on the ice is at the same x in both. */
export const BIGDELIVERYBOX = { w: 1000, h: 250, side: true, from: -4.0, to: 8.05, across: 0.9, minorInches: 2,
                                paint: true, pad: { l: 10, r: 52, t: 18, b: 8 } };
export const SPEEDBOX = { w: 1000, h: 170, from: -4.0, to: 8.05, pad: { l: 10, r: 52, t: 16, b: 22 } };
/* The same two charts for the tablet's delivery dialog (spec 2026-10-16): 480
 * units wide, so a 688 px drawing (an iPad mini's dialog) scales by 1.43 and
 * the 8-unit labels draw at 11.5 px. The shared from/to/pads keep their x. */
export const TABLETDELIVERYBOX = { ...BIGDELIVERYBOX, w: 480, h: 160 };
export const TABLETSPEEDBOX = { ...SPEEDBOX, w: 480, h: 115 };
/* The slide close up (spec 2026-12-28), a phone's whole screen: the hack to
 * just past the tee, with the back line, at some x4 the phone chart's scale
 * along and x2 across. The top pad holds the note of a release past the edge. */
export const SLIDEBOX = { w: 358, h: 590, side: false, from: -4.0, to: 0.4, across: 0.9, minorInches: 2,
                          paint: true, back: true, pad: { l: 34, r: 10, t: 24, b: 26 } };
export const SPEED_GRID_M_S = 0.5;
/* The wide layout's line chart (core/linechart.mjs): a default size -- the
 * card measures its own box and passes w and h -- the band the funnel takes,
 * the delivery's share of the whole height (a full half, per the user), the
 * delivery's own pads (so the two parts line up), and the size of its legend:
 * two rows, a dot and "before release" (57 px at 8.5 px in a wide sans) over
 * a dot and "after release". */
export const LINEBOX = { w: 314, h: 760, funnel: 13, bottomShare: 0.5, pad: { l: 34, r: 8, t: 10, b: 26 },
                         legend: { w: 70, h: 21 } };
/* My shots (core/myshots.mjs): every rock of a group in one chart. The
 * overlay is the delivery close up with each rock's path measured off its own
 * hack-to-broom line -- `across` metres wide unless the rocks need more, and
 * never past `maxAcross`. The scatter is the miss at the broom against the
 * weight. */
export const OVERLAYBOX = { w: 358, h: 395, from: -4.0, to: 8.05, across: 0.6, maxAcross: 1.6,
                            pad: { l: 34, r: 8, t: 22, b: 26 } };
export const SCATTERBOX = { w: 358, h: 260, maxFeet: 6, pad: { l: 40, r: 10, t: 22, b: 34 } };
/* The delivery's dots (and the speed line under the large one): indigo while
 * the hand is on the handle, the strip's own path gold from the release on
 * (line.release), so the change of colour marks it; teal for every dot of a
 * rock whose release was not read, so no chart implies one it does not have.
 * Each reads on the ice (PAINT.ice), and before and after differ in
 * lightness, so the split survives colour blindness. game/clipburn.py burns
 * the same three into clips. */
export const DELIVERY_COLORS = { before: "#2d1e6b", after: "#a07a00", unknown: "#1f7a8c" };
/* The whole-game clock above Timing's list: short, so the list keeps the room. */
export const TIMINGBOX = { w: 640, h: 200, padL: 60, padR: 12, padT: 10, padB: 30 };

/* Curl Coach's taxonomy, in two levels.
 *
 * The four coarse categories are what the detector offers, and a charter may
 * leave it at one: "a draw" is a complete answer, not a half-filled one. So
 * the group carries a type of its own -- `base` below -- and the entries under
 * it are refinements. None of them repeats its own group, because being made
 * to pick "Draw" inside Draw is asking the same question twice.
 *
 * The fine type is a statement about what was *called*, which no amount of
 * tracking recovers; it is the charter's to give, or to leave alone.
 */
export const GROUPS = ["Draw", "Guard", "Hit", "Other"];

/* Other is a container, not a category: a rock is never "an Other". Its
 * entries are whole answers, so it has no base type. */
export const GROUP_TYPE = { Draw: "draw", Guard: "guard", Hit: "hit" };

export const TYPES = [
  { id: "draw",         name: "Draw",            group: "Draw",  base: true },
  { id: "freeze",       name: "Freeze",          group: "Draw"  },
  { id: "split_on",     name: "Split on",        group: "Draw"  },
  { id: "tap_up",       name: "Tap up",          group: "Draw"  },
  // Auto-tagged: out of play, but it took the time a draw takes to get there.
  { id: "draw_through", name: "Through",         group: "Draw"  },

  { id: "guard",        name: "Guard",           group: "Guard", base: true },
  { id: "centre_guard", name: "Centre guard",    group: "Guard" },
  { id: "corner_guard", name: "Corner guard",    group: "Guard" },

  { id: "hit",          name: "Hit",             group: "Hit",   base: true },
  { id: "hit_stick",    name: "Hit & stick",     group: "Hit"   },
  { id: "hit_roll",     name: "Hit & roll",      group: "Hit"   },
  { id: "double",       name: "Double",          group: "Hit"   },
  { id: "peel",         name: "Peel",            group: "Hit"   },
  { id: "raise",        name: "Raise",           group: "Hit"   },
  { id: "run_back",     name: "Run back",        group: "Hit"   },
  { id: "tick",         name: "Tick",            group: "Hit"   },
  { id: "in_off",       name: "In-off",          group: "Hit"   },
  // Auto-tagged: out of play at takeout weight, having touched nothing.
  { id: "flashed",      name: "Flashed",         group: "Hit"   },

  // Curl Coach exempts these from a percentage as "non scored shots". We do
  // not: every rock is scored. Nothing here is graded until a charter puts a
  // number on it, so exempting a type as well only threw away a judgement
  // somebody had deliberately made.
  { id: "through",      name: "Throw away",      group: "Other" },
  // Seen thrown, never reached the house: the detector saw it leave the
  // far house and nothing arrive.
  { id: "hogged",       name: "Hogged",          group: "Other" },
  { id: "not_thrown",   name: "Not thrown",      group: "Other" },
  { id: "unknown",      name: "Unknown",         group: "Other" },
];

/* What the picker offers inside a group: refinements only.
 *
 * A type this table does not know -- one retired since a chart was made --
 * needs no special case. The report falls back to the raw id under Other, and
 * the picker opens nothing and waits, which is the right thing to do about a
 * rock whose type means nothing here. */
export const subtypesOf = group =>
  TYPES.filter(t => t.group === group && !t.base);

export const TYPE = Object.fromEntries(TYPES.map(t => [t.id, t]));

export const MISS_REASONS = [
  "heavy", "light", "narrow", "wide", "wrong turn", "swept too long",
  "not swept enough", "wrecked on a guard", "rock picked", "hogged",
];

export const CHARTBOX = { w: 640, h: 210, padL: 46, padR: 8, padT: 8, padB: 22 };
/* The same chart in the aside is a third of the width, and the box scales
 * whole: at the report's proportions it comes out 95 px tall with the labels
 * on top of the lines. Taller and roomier in its own units, so that what the
 * browser scales down is still legible. */
export const TALLBOX = { w: 640, h: 400, padL: 96, padR: 12, padT: 14, padB: 52 };
