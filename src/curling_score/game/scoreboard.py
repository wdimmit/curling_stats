"""Read the club's wall scoreboard.

The board is the traditional club design: a fixed strip of numbers 1-14 that is
the *cumulative* score, with the end number written on a card hung above it
(yellow) or below it (red). So a card's slot is the cumulative total it
records, and the digit on the card names the end that produced it -- which
means one late read of the board, with each card's digit decoded, carries the
score of every end that has been posted so far.

This is the game's score: an end's ``score`` is the board's or nothing, and
detection's own reading is kept beside it as ``detected_score``, a diagnostic.
It is still never used to time anything. The club often updates the board
late, sometimes several ends late, so an end the board has not reached comes
back unread. (Whether cards are showing at all does decide where one game ends
and the next begins; see ``game/boardsplit.py``.)
"""

from dataclasses import dataclass, field, replace

from curling_score.geometry import constants as C

SLOTS = 14
COLORS = ("red", "yellow")
# A team throws eight rocks, so eight is the most it can ever score in one
# end. A bigger step between two of its cards is physically impossible and
# says a card or a digit was misread.
MAX_SCORE_PER_END = C.STONES_PER_TEAM_PER_END


class ScoreboardError(RuntimeError):
    """The board could not be read or is internally inconsistent."""


# The "H" a handicapped game hangs at a team's starting score: the total before
# end 1, so it is read as end 0 (`digits.HANDICAP`, the card model's tenth
# class). Kept here as well so the arithmetic needs no import of the model.
HANDICAP = 0


@dataclass(frozen=True)
class BoardReading:
    """Which cumulative-score slots carry a card, per team."""

    yellow: set
    red: set

    def is_blank(self) -> bool:
        return not self.yellow and not self.red

    def key(self):
        return (frozenset(self.yellow), frozenset(self.red))


def cumulative(board) -> dict:
    """The running total each team has reached.

    Cards accumulate left to right, so only the rightmost one matters. Works
    over a raw `BoardReading` (slots are bare ints) or over a `CardBoard`
    (slots are `Card`s, defined below): either way a card whose digit was
    refused still counts here, since where it sits is read straight off the
    board and does not depend on the glyph.
    """
    def _slot(x):
        return x.slot if isinstance(x, Card) else x

    return {
        "yellow": max((_slot(x) for x in board.yellow), default=0),
        "red": max((_slot(x) for x in board.red), default=0),
    }


import cv2
import numpy as np

# The yellow and red team markers, one above the other at the board's left edge.
YELLOW_HSV = ((18, 90, 110), (38, 255, 255))
RED_HSV = [((0, 90, 60), (8, 255, 255)), ((172, 90, 60), (179, 255, 255))]
_MIN_MARKER_AREA = 120
_MARKER_DX = 25  # the two markers sit in the same column
_MARKER_DY = (35, 95)

# Slot geometry, expressed in units of the marker separation. Measured
# consistent to ~1 px across all five sheets.
_SLOT1_OFFSET = 0.737
_SLOT_PITCH = 0.362



@dataclass(frozen=True)
class BoardGeometry:
    """Where the board is and where each card slot sits."""

    anchor_x: float
    yellow_y: float
    red_y: float
    dy: float
    top_line_y: float  # under the sponsor banner
    mid_line_y: float  # under the printed 1-14 row
    bottom_line_y: float  # under the red row
    slot_x: list

    # The printed rules are anti-aliased over 2-3 rows, and that transition is
    # a strong left-to-right brightness ramp (150 -> 40 across the board width).
    # Reading a card band that starts on it makes every slot look occupied, so
    # both bands are inset well clear of their rule.
    @property
    def yellow_row(self):
        """Cards hang between the top border and the printed numbers."""
        gap = self.mid_line_y - self.top_line_y
        return (self.top_line_y + 0.14 * gap, self.top_line_y + 0.55 * gap)

    @property
    def red_row(self):
        """Cards hang between the numbers line and the board's bottom border."""
        gap = self.bottom_line_y - self.mid_line_y
        return (self.mid_line_y + 0.16 * gap, self.mid_line_y + 0.75 * gap)

    @property
    def printed_row(self):
        """The printed 1-14 numbers, under the yellow cards in the same band.

        Same bounds `_printed_digit_groups` already uses to count them.
        """
        gap = self.mid_line_y - self.top_line_y
        return (self.top_line_y + 0.58 * gap, self.mid_line_y - 0.03 * gap)


def _blobs(mask, min_area=_MIN_MARKER_AREA):
    n, _, stats, cent = cv2.connectedComponentsWithStats(mask, 8)
    return [
        (float(cent[i][0]), float(cent[i][1]), int(stats[i, cv2.CC_STAT_AREA]))
        for i in range(1, n)
        if stats[i, cv2.CC_STAT_AREA] >= min_area
    ]


# A card hung over a team marker cuts it in two. 11/17 Tuesday Super League
# sheet 4: the end-1 card hung on the red marker through the whole 7 pm game,
# leaving 76 px and 78 px of red either side of it, each under
# `_MIN_MARKER_AREA`, so no board was found until the board was cleared --
# neither its scores nor the clear that ends a game (`boardsplit`).
_MIN_PIECE_AREA = 30
# The pieces share the marker's flat side and are no further apart than a card
# is wide, well under half the marker's width.
_PIECE_EDGE_PX = 2
_MAX_PIECE_GAP = 0.5
# Each marker is a half disc, yellow's flat side up and red's down: its
# centroid sits 4r/3pi from the flat side. On whole markers of five sheets the
# centroid this puts back is within 1.3 px of the measured one.
_HALF_DISC_CENTROID = 4.0 / (3.0 * np.pi)
# What cut it is a card: white between the pieces, but for its digit's stroke
# (0.66 of the gap on 11/17). A person in front of the board cuts a marker too,
# and showed one half of it beside some other patch of colour (0.0 white, on
# 11/16 sheet 3): that is no marker put back.
_CARD_V, _CARD_S = 140, 60
_MIN_CARD_WHITE = 0.4
# A marker put back is about the size of the whole one it pairs with: red reads
# up to 1.33x yellow's area on the five sheets' whole pairs, and 1.33x on
# 11/17's put back.
_MAX_PAIR_AREA_RATIO = 1.8


def _cut_markers(mask, hsv, flat_side: str):
    """Markers a card has cut in two, as (x, y, area) like `_blobs`: two pieces
    side by side on one flat side, each too small to be a marker, with a card's
    white between them, put back together as the half disc they were cut from.
    The card hangs over the middle, so the marker's width and flat side survive
    it; its centroid is put where the whole half disc's would be, and its area
    is the whole disc's."""
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    pieces = [stats[i] for i in range(1, n)
              if _MIN_PIECE_AREA <= stats[i, cv2.CC_STAT_AREA] < _MIN_MARKER_AREA]
    out = []
    for i, a in enumerate(pieces):
        for b in pieces[i + 1:]:
            left, right = (a, b) if a[0] <= b[0] else (b, a)
            x0, x1 = int(left[0]), int(right[0] + right[2] - 1)
            gap = right[0] - (left[0] + left[2])
            width = x1 - x0 + 1
            if flat_side == "top":
                edges = (int(a[1]), int(b[1]))
            else:
                edges = (int(a[1] + a[3] - 1), int(b[1] + b[3] - 1))
            if abs(edges[0] - edges[1]) > _PIECE_EDGE_PX or not 0 < gap <= _MAX_PIECE_GAP * width:
                continue
            y0 = int(min(a[1], b[1]))
            y1 = int(max(a[1] + a[3], b[1] + b[3]))
            between = hsv[y0:y1, int(left[0] + left[2]):int(right[0])]
            white = (between[..., 2] >= _CARD_V) & (between[..., 1] <= _CARD_S)
            if not white.size or white.mean() < _MIN_CARD_WHITE:
                continue
            r = width / 2.0
            if flat_side == "top":
                y = min(edges) - 0.5 + _HALF_DISC_CENTROID * r
            else:
                y = max(edges) + 0.5 - _HALF_DISC_CENTROID * r
            out.append(((x0 + x1) / 2.0, y, int(np.pi * r * r / 2.0)))
    return out


def _horizontal_lines(gray, x0, x1, y0, y1):
    """Rows within a column range that are almost entirely dark."""
    band = gray[max(0, y0) : y1, max(0, x0) : x1]
    if band.size == 0:
        return []
    frac = (band < 120).mean(axis=1)
    rows = [y0 + i for i, v in enumerate(frac) if v >= 0.75]
    runs, out = [], []
    for y in rows:
        if runs and y == runs[-1][-1] + 1:
            runs[-1].append(y)
        else:
            runs.append([y])
    for r in runs:
        out.append(float(np.mean(r)))
    return out


def find_board(image) -> "BoardGeometry | None":
    """Locate the wall scoreboard from its two team-colour markers.

    The board sits at a different place on every sheet's wall, so it is found
    rather than assumed. The yellow marker with the red one directly beneath it
    is a distinctive pair; their separation also fixes the board's scale.
    """
    img = np.asarray(image)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

    ymask = cv2.inRange(hsv, np.array(YELLOW_HSV[0], np.uint8),
                        np.array(YELLOW_HSV[1], np.uint8))
    rmask = np.zeros(ymask.shape, np.uint8)
    for lo, hi in RED_HSV:
        rmask |= cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8))
    kernel = np.ones((3, 3), np.uint8)
    ymask = cv2.morphologyEx(ymask, cv2.MORPH_CLOSE, kernel)
    rmask = cv2.morphologyEx(rmask, cv2.MORPH_CLOSE, kernel)

    def pairs(yellows, reds):
        out = []
        for yx, yy, yarea in yellows:
            for rx, ry, rarea in reds:
                if abs(rx - yx) > _MARKER_DX:
                    continue
                if not (_MARKER_DY[0] <= ry - yy <= _MARKER_DY[1]):
                    continue
                out.append((yarea + rarea, yx, yy, ry, yarea, rarea))
        return out

    # The largest pair first -- but since the 2026 re-aim, sheets 3 and 4's
    # camera also shows the next sheet's markers at the frame's right edge,
    # about the size of the home board's, with the rest of that board out of
    # shot. A board whose card slots run off the frame cannot be read, so it is
    # passed over, and so is a pair with no printed rules around it.
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(float)
    yellows, reds = _blobs(ymask), _blobs(rmask)
    for _, ax, ay, ry, *_ in sorted(pairs(yellows, reds), reverse=True):
        geom = _board_at(gray, ax, ay, ry)
        if geom is not None:
            return geom
    # Only then a marker a card has cut in two (`_cut_markers`), beside a whole
    # one of about its size: every board found whole is found as it always was.
    cut_y, cut_r = _cut_markers(ymask, hsv, "top"), _cut_markers(rmask, hsv, "bottom")
    if not cut_y and not cut_r:
        return None
    cut = [p for p in pairs(yellows, cut_r) + pairs(cut_y, reds)
           if max(p[4], p[5]) <= _MAX_PAIR_AREA_RATIO * min(p[4], p[5])]
    for _, ax, ay, ry, *_ in sorted(cut, reverse=True):
        geom = _board_at(gray, ax, ay, ry)
        if geom is not None:
            return geom
    return None


def _board_at(gray, ax, ay, ry) -> "BoardGeometry | None":
    """The board whose markers are at (ax, ay) over (ax, ry), or None when its
    card slots run off the frame or its printed rules are not where the
    markers put them."""
    dy = ry - ay
    slot_x = [ax + _SLOT1_OFFSET * dy + _SLOT_PITCH * dy * k for k in range(SLOTS)]
    if slot_x[-1] >= gray.shape[1]:
        return None
    x0, x1 = int(slot_x[0]), int(slot_x[-1])
    lines = _horizontal_lines(gray, x0, x1, int(ay - 0.6 * dy), int(ry + 0.8 * dy))
    # Three printed rules bound the score area, and the two colour markers say
    # which is which: one above the yellow marker, one between the markers, one
    # below the red marker. Picking the outermost pair instead would span the
    # whole board and put both card rows in the wrong place.
    above = [y for y in lines if y < ay]
    between = [y for y in lines if ay < y < ry]
    below = [y for y in lines if y > ry]
    if not above or not between:
        return None
    top_line = max(above)
    mid_line = min(between)
    # The bottom rule is sometimes lost to glare; fall back on the measured
    # ratio of the red row's height to the marker separation.
    bottom_line = min(below) if below else mid_line + 0.62 * dy

    return BoardGeometry(
        anchor_x=ax, yellow_y=ay, red_y=ry, dy=dy,
        top_line_y=top_line, mid_line_y=mid_line, bottom_line_y=bottom_line,
        slot_x=slot_x,
    )


# Glyphs are normalised to a fixed box before correlating, so a card and a
# printed number are compared on shape alone rather than on size or exposure.
GLYPH_SHAPE = (22, 16)  # (rows, cols)


def _min_count_bbox(mask, min_count):
    """Bounding box of `mask`, requiring several hits before a row or column
    counts.

    A single stray pixel -- a reflection, adjacent-slot bleed, a rule's
    anti-aliasing -- can be the only lit pixel in its row or column, yet a
    plain bbox-of-nonzero accepts it and stretches all the way out to it,
    which is a bigger box than the pixel earned. Real ink or a real card tile
    lights up several pixels together, not one, so requiring a minimum count
    per row and per column tells the two apart.
    """
    rows = np.flatnonzero(mask.sum(axis=1) >= min_count)
    cols = np.flatnonzero(mask.sum(axis=0) >= min_count)
    if rows.size == 0 or cols.size == 0:
        return None
    return rows.min(), rows.max() + 1, cols.min(), cols.max() + 1


# Ink reads at least this much darker than the window's own median -- true
# for a digit against bare board or against a white card alike.
_INK_MARGIN = 12.0
_MIN_INK_SUPPORT = 3   # rows/cols need this many ink pixels to count
_MIN_INK_PIXELS = 6    # fewer than this many ink pixels total is noise


def _glyph_ink(patch):
    """Localise a digit's ink within a raw window.

    Shared by `templates()` and `_card_glyph()` so a card and a printed
    number are localised exactly the same way before either is ever fitted
    into GLYPH_SHAPE and compared. Returns None where there isn't enough ink
    to trust -- a blank tile or an empty stretch of board.
    """
    level = float(np.median(patch))
    ink = patch < level - _INK_MARGIN
    if ink.sum() < _MIN_INK_PIXELS:
        return None
    bbox = _min_count_bbox(ink, _MIN_INK_SUPPORT)
    if bbox is None:
        return None
    y0, y1, x0, x1 = bbox
    return patch[y0:y1, x0:x1]


def _normalise(patch) -> "np.ndarray":
    """Fit to GLYPH_SHAPE preserving aspect ratio, mean-centre, unit std.

    Padded onto the fixed box rather than stretched to fill it: stretching a
    tight crop erases the one cue that tells a narrow "1" from a wide "3" --
    their relative width -- before correlation ever sees it.
    """
    pad_value = float(np.median(patch))
    ph, pw = patch.shape
    th, tw = GLYPH_SHAPE
    scale = min(th / ph, tw / pw)
    nh, nw = max(1, round(ph * scale)), max(1, round(pw * scale))
    resized = cv2.resize(patch.astype(np.float32), (nw, nh),
                          interpolation=cv2.INTER_AREA)
    g = np.full(GLYPH_SHAPE, pad_value, dtype=np.float32)
    y0, x0 = (th - nh) // 2, (tw - nw) // 2
    g[y0: y0 + nh, x0: x0 + nw] = resized
    g -= g.mean()
    sd = float(g.std())
    return g / sd if sd > 1e-6 else g


def templates(image, geom: BoardGeometry) -> dict:
    """The printed 1-14 glyphs, as normalised correlation templates.

    Not dead code: `read_digit` stopped consuming these in Task 6F -- it reads
    with a trained classifier now -- but this is also the self-labelling
    training-data extractor `scripts/harvest_glyphs.py` calls (the digit at
    slot *k* is *k*). Kept for that.

    Built per read rather than shipped: this tracks the board's own lighting,
    the sheet's own camera and any change to the board itself for free.
    """
    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_BGR2GRAY)
    y0, y1 = (int(v) for v in geom.printed_row)
    half_w = max(2, int(0.22 * geom.dy))
    out = {}
    for k, sx in enumerate(geom.slot_x, start=1):
        x0, x1 = int(sx) - half_w, int(sx) + half_w
        box = gray[y0:y1, x0:x1].astype(np.float32)
        glyph = _glyph_ink(box)
        # A printed digit is always there; fall back to the raw box rather
        # than dropping a slot outright if the ink test somehow comes up dry.
        out[k] = _normalise(glyph if glyph is not None else box)
    return out


# Below this class probability, the digit is not called. Ruling R19: the coarse
# grid value, not the per-fold "tight" threshold that the leave-one-video-out
# measurement fits to the very data it is scored on. At 0.9999 the measured
# run showed zero wrong digits *and* zero of 19 phantom (no-card) frames
# accepted, at 88.3% coverage -- still above the 87% gate. 0.999 buys about
# five more points of coverage but let a phantom through, and a phantom
# invents a scoring end no board self-check can catch (a 3-point end is legal).
# A wrong digit is worse than no digit, so this fails closed.
MIN_CONFIDENCE = 0.9999

# The card is a bright tile inside the slot. Segmenting it beats a fixed band,
# which clips the glyph tops -- the card sits higher in the band than the
# presence test needs to look.
_CARD_TILE_MARGIN = 10.0
_MIN_TILE_SUPPORT = 2   # rows/cols need this many bright pixels to count


def card_window(gray, geom: BoardGeometry, color: str, slot: int):
    """The raw slot window a card's glyph is found inside, or None off-frame.

    Split out of `_card_glyph` so the card-digit training set can store the
    *untouched* window rather than a processed glyph. Tile segmentation, ink
    localisation and GLYPH_SHAPE have each already been changed once in
    response to a measurement, and each change invalidates anything stored
    downstream of it; a stored window survives all three, so the set can be
    re-derived without re-downloading 15 GB of video. Public for that reason,
    and shared with `_card_glyph` so the two can never drift apart.
    """
    row = geom.yellow_row if color == "yellow" else geom.red_row
    y1 = int(row[1])
    # The card's top sits above the presence band, so reach up to the rule.
    y0 = int(geom.top_line_y) if color == "yellow" else int(geom.mid_line_y)
    half_w = max(2, int(0.22 * geom.dy))
    sx = geom.slot_x[slot - 1]
    x0, x1 = int(sx) - half_w, int(sx) + half_w
    h, w = gray.shape
    if x0 < 0 or y0 < 0 or x1 > w or y1 > h or y1 - y0 < 6:
        return None
    return gray[y0:y1, x0:x1]


def _card_glyph(gray, geom: BoardGeometry, color: str, slot: int):
    """One card's ink, localised the same way `templates()` localises a
    printed number.

    Returns None where the slot falls outside the frame, no bright tile is
    found (an empty slot), or no ink is found inside the tile (a blank
    card). The card is found by its tile first -- a printed number has no
    tile to find it by, but a card does, and a spectator's hand never
    brightens anything -- and then its ink is localised inside that tile with
    the same `_glyph_ink` that localises a printed number's ink in its own
    raw window. Localising both the same way, and fitting both into
    GLYPH_SHAPE the same way, keeps a card and its template at the same
    effective scale: cropping one tighter than the other -- or stretching
    one to fill the box and not the other -- puts them at different scales
    that correlation reads as a real difference before digit shape gets a
    say.
    """
    window = card_window(gray, geom, color, slot)
    if window is None:
        return None
    return glyph_in_window(window)


def glyph_in_window(window):
    """Everything `_card_glyph` does *after* `card_window`.

    Split out for the same reason `card_window` was: the card-digit training
    set stores raw windows, and a model trained on those raw windows while
    measured through `_card_glyph` is measuring a path production never takes.
    That mistake has been made here once already and produced a confident 81.5%
    that meant nothing. With the tail a function, the training set and
    production run the same code over the same pixels by construction rather
    than by two copies agreeing.
    """
    box = np.asarray(window, dtype=np.float32)
    level = float(np.median(box))
    tile = box > level + _CARD_TILE_MARGIN     # the white card against the board
    if tile.sum() < 12:
        return None
    bbox = _min_count_bbox(tile, _MIN_TILE_SUPPORT)
    if bbox is None:
        return None
    ty0, ty1, tx0, tx1 = bbox
    card = box[ty0:ty1, tx0:tx1]
    if card.size < 12:
        return None

    return _glyph_ink(card)


def read_digit(glyph) -> tuple:
    """Best-matching card digit for a glyph, and the model's confidence.

    Backed by the trained classifier in `digits` (`digits.ConvModel`, promoted
    to production in Task 6F). The model needs no per-read printed-row
    templates, only the glyph itself.

    The second element is the winning class *probability*, not a correlation
    margin: an occluded or clipped glyph spreads its probability mass over
    several classes, so its top probability collapses towards uniform, which
    is exactly the signal to refuse it below `MIN_CONFIDENCE`.
    """
    digit, conf = classify_digit(glyph)
    return (digit if conf >= MIN_CONFIDENCE else None), conf


def classify_digit(glyph) -> tuple:
    """The classifier's top class for a glyph and its probability, ungated.

    ``(None, 0.0)`` with no glyph. `read_digit` is this behind
    `MIN_CONFIDENCE`; `read_cards` keeps the top class of a card under the bar
    as its `Card.guess`.
    """
    if glyph is None or glyph.size < 4:
        return None, 0.0
    from curling_score.game import digits as D  # deferred: digits imports
                                                  # this module at load time

    digit, conf = D.load_default_model().predict(glyph)
    return (None if digit is None else int(digit)), float(conf)


def _row_boxes(gray, row_bounds, slot_x, half_w):
    """Each slot's raw window in one row, or None where it falls off-frame.

    Split out of `read_slots` so `is_readable` can compute the same row
    level it does -- checking a *different* quantity from the one that ends
    up trusted would let the two silently drift apart.
    """
    y0, y1 = int(row_bounds[0]), int(row_bounds[1])
    h, w = gray.shape
    boxes = []
    for sx in slot_x:
        x0, x1 = int(sx) - half_w, int(sx) + half_w
        if x0 < 0 or y0 < 0 or x1 > w or y1 > h:
            boxes.append(None)
        else:
            box = gray[y0:y1, x0:x1]
            boxes.append(box if box.size >= 12 else None)
    return boxes


def _row_level(boxes) -> "float | None":
    """Median of a row's per-slot medians, or None if nothing is in-frame.

    Most slots are empty, so this is a robust read of that row's own bare
    board brightness -- and it adapts to lighting drift over an evening.
    """
    present = [b for b in boxes if b is not None]
    if not present:
        return None
    return float(np.median([np.median(b) for b in present]))


def read_slots(image, geom: BoardGeometry) -> BoardReading:
    """Which slots carry a card, asked of `slotmodel` over each slot's card
    window. Two brightness thresholds did this until 2026-09-30 and missed
    "1" cards -- a thin stroke, or a card hung high -- and with them every
    end-1 score; see `slotmodel`."""
    from curling_score.game import slotmodel

    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_BGR2GRAY)
    keys, inputs = [], []
    for name in ("yellow", "red"):
        for k in range(1, SLOTS + 1):
            window = card_window(gray, geom, name, k)
            if window is not None and window.size:
                keys.append((name, k))
                inputs.append(slotmodel.as_input(window))
    found = {"yellow": set(), "red": set()}
    if inputs:
        p_card = slotmodel.load_default().probs(np.stack(inputs))[:, 1]
        for (name, k), p in zip(keys, p_card):
            if p >= slotmodel.MIN_P_CARD:
                found[name].add(k)
    return BoardReading(yellow=found["yellow"], red=found["red"])


@dataclass(frozen=True)
class Card:
    """One hung card: where it sits, which end it records, how sure we are.

    ``confidence`` is the trained classifier's winning class probability (see
    `read_digit`), not a correlation margin -- the field predates the switch
    to a trained model in Task 6F and is named for what it holds now.
    """

    slot: int           # the cumulative score this card marks
    end: "int | None"   # the end that produced it; None when not read
    confidence: float
    # The classifier's top class whatever its confidence: ``end`` when that
    # was read, and for a card under `MIN_CONFIDENCE` the one thing it might
    # be. Never scored on its own; `read_game_board` lets an earlier
    # confident read of the same slot confirm it.
    guess: "int | None" = None


@dataclass(frozen=True)
class CardBoard:
    """Every card on the board, per team, in slot order."""

    yellow: tuple
    red: tuple

    def is_blank(self) -> bool:
        return not self.yellow and not self.red

    def all_cards(self) -> list:
        return ([("yellow", c) for c in self.yellow]
                + [("red", c) for c in self.red])

    def highest_end(self) -> int:
        """The latest end the board is known to record. 0 if none is."""
        return max((c.end for _, c in self.all_cards() if c.end is not None),
                    default=0)


def read_cards(image, geom: BoardGeometry) -> CardBoard:
    """Every card on the board, with the end number each one records.

    Finds the occupied slots with `read_slots`, then reads each one's glyph
    straight off the image and hands it to `read_digit` alone. `read_digit`
    is backed by a trained classifier (Task 6F), so there is no per-read
    exemplar table to build here -- that was only needed by the correlation
    matcher `read_digit` replaced.
    """
    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_BGR2GRAY)
    present = read_slots(image, geom)
    out = {}
    for color, slots in (("yellow", present.yellow), ("red", present.red)):
        cards = []
        for slot in sorted(slots):
            guess, confidence = classify_digit(_card_glyph(gray, geom, color, slot))
            end = guess if confidence >= MIN_CONFIDENCE else None
            cards.append(Card(slot=slot, end=end, confidence=confidence, guess=guess))
        out[color] = tuple(cards)
    return CardBoard(yellow=out["yellow"], red=out["red"])


@dataclass(frozen=True)
class BoardScores:
    """What the board says, end by end."""

    per_end: dict          # end number -> {"red": int, "yellow": int}
    unread_ends: tuple     # ends the board cannot speak to, ascending
    final: "dict | None"   # None while any end is unread; includes the handicap
    # Each team's starting score from an "H" card, 0 without one. Not an end:
    # the running total starts from it, and `final` -- the rightmost card --
    # already includes it.
    handicap: dict = field(default_factory=lambda: {c: 0 for c in COLORS})


def per_end_from_cards(board: CardBoard, n_ends: int) -> BoardScores:
    """Turn one board state into the score of each end.

    Within a team the cards are cumulative, so an end's score is the step
    from the previous card. An end with no card anywhere was blank -- but
    only if a *later* end is posted; past the last card, blank and
    not-yet-posted look identical and the end is reported unread instead.

    ``n_ends`` only extends how far we look for unread ends. It never gates
    a card: the board is the score, so a card past the detected end count is
    still read.

    Three physical facts are checked, and a violation raises `ScoreboardError`
    rather than return something wrong: an end number appears at most once
    across both teams; within a team slots strictly increase with end number;
    and a team's step from one card to the next is at most
    `MAX_SCORE_PER_END`, since only eight rocks a side are thrown.

    An "H" card (`HANDICAP`, end 0) is a team's starting score: its first
    step counts from the H's slot rather than from 0, and it is reported in
    `BoardScores.handicap`. It must be its row's first card, and a row has at
    most one.

    They are necessary and nowhere near sufficient, so do not read them as a
    net. A board with one card per team passes all three trivially, and a
    single yellow card at slot 2 whose digit is misread as 5 passes them while
    reporting ends 1-4 as *read blank* -- four certainties manufactured out of
    one misread. `MIN_CONFIDENCE` on the digit itself is what actually keeps
    misreads out; these checks are the cheap backstop behind it.
    """
    for color, card in board.all_cards():
        if card.end is None:
            raise ScoreboardError(
                f"{color} card at slot {card.slot}: end number could not be read"
            )

    # An "H" is the team's score before end 1: at most one to a row, and
    # nothing on that row can sit left of it. One anywhere else is a misread.
    handicap = {c: 0 for c in COLORS}
    for color in COLORS:
        row = getattr(board, color)
        hs = [c for c in row if c.end == HANDICAP]
        if len(hs) > 1:
            raise ScoreboardError(f"{color} row carries {len(hs)} H cards")
        if hs:
            if hs[0].slot != min(c.slot for c in row):
                raise ScoreboardError(
                    f"{color} H card at slot {hs[0].slot} is not the row's first card"
                )
            handicap[color] = hs[0].slot

    seen = {}
    for color, card in board.all_cards():
        if card.end == HANDICAP:
            continue
        if card.end in seen:
            raise ScoreboardError(
                f"both teams cannot score in one end: end {card.end}"
            )
        seen[card.end] = color

    per_end = {}
    for color in COLORS:
        cards = sorted((c for c in getattr(board, color) if c.end != HANDICAP),
                       key=lambda c: c.end)
        prev = handicap[color]
        for card in cards:
            if card.slot <= prev:
                raise ScoreboardError(
                    f"{color} total went backwards: {prev} -> {card.slot}"
                )
            if card.slot - prev > MAX_SCORE_PER_END:
                raise ScoreboardError(
                    f"{color} cannot score {card.slot - prev} in one end: "
                    f"{prev} -> {card.slot}"
                )
            per_end[card.end] = {
                **{c: 0 for c in COLORS}, color: card.slot - prev,
            }
            prev = card.slot

    highest = board.highest_end()
    span = max(n_ends, highest)
    unread = []
    for end in range(1, span + 1):
        if end in per_end:
            continue
        if end < highest:
            per_end[end] = {c: 0 for c in COLORS}   # read as blank
        else:
            unread.append(end)

    return BoardScores(
        per_end=per_end,
        unread_ends=tuple(unread),
        final=None if unread else cumulative(board),
        handicap=handicap,
    )


_MIN_PRINTED_DIGITS = 11


def _printed_band(gray, geom: BoardGeometry):
    """The pixel band the printed 1-14 row lives in, or None off-frame.

    Shared by `_printed_digit_groups` and `_printed_row_level` so the two
    can never disagree about which pixels "the printed row" means.
    """
    gap = geom.mid_line_y - geom.top_line_y
    y0, y1 = int(geom.top_line_y + 0.58 * gap), int(geom.mid_line_y - 0.03 * gap)
    x0, x1 = int(geom.slot_x[0] - 0.3 * geom.dy), int(geom.slot_x[-1] + 0.3 * geom.dy)
    h, w = gray.shape
    if y0 < 0 or y1 > h or x0 < 0 or x1 > w or y1 - y0 < 4:
        return None
    return gray[y0:y1, x0:x1]


def _printed_digit_groups(image, geom: BoardGeometry) -> int:
    """Count the digit groups visible in the printed 1-14 row."""
    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_BGR2GRAY)
    band = _printed_band(gray, geom)
    if band is None:
        return 0

    dark = (band < 130).mean(axis=0) > 0.20
    # A person is a wide solid block; real digits are narrow with gaps between.
    groups, run = 0, 0
    max_run = 0
    for on in dark:
        if on:
            run += 1
        else:
            if run >= 2:
                groups += 1
            max_run = max(max_run, run)
            run = 0
    if run >= 2:
        groups += 1
    max_run = max(max_run, run)
    if max_run > 0.9 * geom.dy:  # a solid block far wider than any numeral
        return 0
    return groups


def _printed_row_level(gray, geom: BoardGeometry) -> "float | None":
    """Median brightness of bare board *between* the printed digits.

    `_printed_digit_groups` establishes that this strip is unoccluded --
    that is the only thing it checks -- so once it has passed, the board
    pixels here (excluding the digit ink itself, which is not "bare") are a
    trustworthy read of this frame's board brightness under this frame's
    lighting. `is_readable` compares each card row's own level against this
    one, because the printed row can pass while a card row is covered (see
    `is_readable` for why that happens and why it matters).
    """
    band = _printed_band(gray, geom)
    if band is None:
        return None
    dark_cols = (band < 130).mean(axis=0) > 0.20
    bare = band[:, ~dark_cols]
    if bare.size == 0:
        return None
    return float(np.median(bare))


# How far below the bare-board reference a card row's own level can read
# before it counts as occluded rather than merely holding real cards.
# Measured over 339 clean rows and 7 rows containing a phantom (Task 7A):
# clean rows ranged -5.0..11.5 (median 1.5, p95 7.0); rows with a phantom
# ranged -1.5..73.2 (median 35.0, p5 1.5). 20 catches 4 of the 7 bad rows
# and refuses 0 of the 339 good ones -- it is a low bar on purpose, because a
# card row wrongly refused makes the whole frame unreadable (see below).
_ROW_OCCLUSION_MARGIN = 20.0


def _row_occluded(gray, geom: BoardGeometry, row_bounds, reference_level: float) -> bool:
    """Whether one card row reads too dark against the bare-board reference
    to trust, rather than merely holding real (bright) cards.

    Uses `_row_level` over the exact boxes `read_slots` builds for this row,
    so this check and the read it gates are always measuring the same
    quantity -- a row that passes here is a row `read_slots` would compute
    the same level for.
    """
    half_w = max(2, int(0.14 * geom.dy))
    boxes = _row_boxes(gray, row_bounds, geom.slot_x, half_w)
    level = _row_level(boxes)
    if level is None:
        return True  # off-frame or otherwise unreadable -- can't vouch for it
    return reference_level - level >= _ROW_OCCLUSION_MARGIN


def is_readable(image, geom: BoardGeometry) -> bool:
    """Whether the board is unobstructed enough to trust a reading.

    Checking only the printed 1-14 row -- as this function used to, on the
    premise that the row is "always there, so if it cannot be seen,
    something is standing in front of the board" -- misses half the board.
    That premise is false: the printed row sits ABOVE the red card band, in
    the gap between the two colour markers, so someone standing in front of
    only the board's *lower* half leaves the printed row completely clear.
    The check would pass while `read_slots` reads their clothing as cards.
    This is not hypothetical -- on `board_t04500.png` in
    `datasets/board-cards-train/s_iPqkT02q8/` that is exactly what happens:
    the printed row reads clean, `_printed_digit_groups` is satisfied, and
    `read_slots` reports eight red "cards" (a cumulative score of 13) where
    three or four people are standing in front of the red row and only one
    card is real. A phantom card is not a misread digit that a confidence
    threshold can catch downstream: it invents a scoring end, and no board
    self-check can catch it after the fact, because a three-point end is
    perfectly legal.

    So each card row is checked too, against a reference level sampled from
    the printed row itself -- the bare board *between* the digits, not the
    ink -- because that row has just been confirmed unoccluded above and is
    therefore a trustworthy brightness reference for this same board under
    this same lighting. A card row that comes back much darker than that
    reference is occluded. The check is per ROW, not per card or per slot:
    a slot cannot be blacklisted, because the same slot is a head in one
    frame of a video and a real card in another. And if either row fails,
    the whole frame is refused -- a board with one unreadable row cannot
    give a trustworthy cumulative score, and callers such as `read_cards_at`
    already step back and resample on a refused read.
    """
    if geom is None:
        return False
    if _printed_digit_groups(image, geom) < _MIN_PRINTED_DIGITS:
        return False

    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_BGR2GRAY).astype(float)
    reference = _printed_row_level(gray, geom)
    if reference is None:
        return False
    if _row_occluded(gray, geom, geom.yellow_row, reference):
        return False
    if _row_occluded(gray, geom, geom.red_row, reference):
        return False
    return True


# Threads a median is taken on, a band of rows each.
MEDIAN_THREADS = 8


def median_frame(frames):
    """Median of several frames: removes anyone walking past the board.

    Cards stay hung for a whole end, so a window of a minute or two is far
    shorter than the board changes but far longer than anyone stands still.

    Taken a band of rows at a time on `MEDIAN_THREADS` threads: each pixel's
    median is its own, so the bands put back together are the whole frame's
    exactly. A 40-frame 1080p median took 1.4 s on one, and a live stream
    reads the board up to five times after every end.
    """
    from concurrent.futures import ThreadPoolExecutor

    stack = np.stack([np.asarray(f) for f in frames])
    rows = stack.shape[1]
    step = max(1, -(-rows // (2 * MEDIAN_THREADS)))
    with ThreadPoolExecutor(MEDIAN_THREADS, thread_name_prefix="median") as pool:
        bands = list(pool.map(lambda r0: np.median(stack[:, r0:r0 + step], axis=0),
                              range(0, rows, step)))
    return np.concatenate(bands, axis=0).astype(np.uint8)


# The board accumulates and never resets mid-game, so one good late read
# encodes the whole game. The sampler therefore walks BACKWARDS from just
# before the game's end and stops at the latest usable state, rather than
# sweeping the whole game or looking for a late posting after `end_s`. A card
# stays where it was hung, so a read's gaps -- a card under `MIN_CONFIDENCE`,
# or one it missed -- are filled from the earlier reads (`combine_reads`).
# Looking past `end_s` is unsafe: the board is cleared for the next game and
# then repopulated by it, so a later read risks being silently attributed to
# this one. The price is that a final end posted right at the buzzer can be
# missed -- it then shows up as a trailing unread end, which is the safe
# direction to fail in.
MAX_BOARD_READS = 5
BOARD_STEP_S = 300.0
BOARD_LEAD_S = 60.0


@dataclass(frozen=True)
class GameBoard:
    """One game's board, and what it cost to read."""

    scores: BoardScores
    read_at_s: float
    reads: int
    board: CardBoard
    filled: int = 0     # cards in ``board`` taken from earlier reads


def read_cards_at(video, t_seconds, window_s=90.0, max_frames=40):
    """The cards around a moment in the video, de-occluded by median.

    ``video`` is a path or a ``Feed``; the whole frame is read from the file
    the feed gives the ``board`` view (``frames.board_sweep``).

    Samples keyframes rather than a fixed frame rate. A fixed rate still makes
    the decoder reconstruct every frame in the window -- roughly 180 s of
    full-resolution video per read, and a game needs a dozen or more. The board
    only changes once an end, so the ~1 frame per 5 s that keyframes give is
    ample, and vastly cheaper.

    Memory, for whoever sizes the container: this pass is the pipeline's peak,
    because it is the only one reading full-resolution frames. ``max_frames``
    of them are held at once -- 40 x 1080p BGR is ~250 MB -- `median_frame`
    stacks them into another ~250 MB, `np.median` partitions a third copy, and
    the median itself comes back float64 (~50 MB at 1080p) before it is cast
    down. Measured at ~3x the frame bytes, so ~0.8 GB transient per read at
    1080p and proportionally more at 4K. That was free while the hosted worker
    always skipped this pass; it no longer skips it. ``max_frames`` is the dial
    if it has to come down.
    """
    from curling_score.ingest import frames as F

    lo, hi = max(0.0, t_seconds - window_s), t_seconds + window_s
    # Frames this far apart at least, so ``max_frames`` span the whole window
    # whatever the keyframe interval: YouTube keys every 5 s and every one is
    # taken, the cameras every 2 s, whose first 40 reached only t - 12 and could
    # all have a player in front of a card row (11/05 sheet 4, end 4).
    gap = 2 * window_s / max_frames
    imgs, last = [], None
    for t, img in F.board_sweep(video, start_s=lo, end_s=hi):
        if t < lo or (last is not None and t - last < gap - 1e-6):
            continue
        if len(imgs) >= max_frames:
            break
        imgs.append(img)
        last = t
    if not imgs:
        return None
    image = median_frame(imgs)
    geom = find_board(image)
    # is_readable also guards against an occluded card row, not just the
    # printed strip -- refuse the frame and let the caller resample.
    if geom is None or not is_readable(image, geom):
        return None
    return read_cards(image, geom)


# Two reads have to agree before `combine_reads` fills a gap. A gap's own best
# guess counts as one, so a card read under the bar needs one earlier confident
# read to confirm it, and a card the read missed outright needs two.
CONFIRM_READS = 2


def combine_reads(later: CardBoard, earlier) -> tuple:
    """``later`` with its gaps filled from ``earlier`` (latest first): the
    board, how many cards that filled, and whether a gap is in dispute.

    A hung card stays put until the board is cleared for the next game, so an
    earlier read of the same game still describes every card it saw. A slot
    ``later`` read confidently is kept whatever came before -- a later read
    wins. A slot it read under the bar takes the latest earlier confident read
    of that slot when `CONFIRM_READS` reads agree on it, the slot's own
    `Card.guess` counting as one.

    A slot ``later`` shows empty is weighed: each read that saw the card there
    is a vote for it, and each read that shows a later end but nothing in the
    slot -- ``later`` included -- a vote against. It is filled when
    `CONFIRM_READS` votes for outnumber those against, dropped when those
    against outnumber the votes for, and otherwise in dispute: an empty slot
    is how a missed card looks, so the board is not to be scored as it
    stands. 11/20 sheet 3: the latest read missed red's end-1 card, which
    made end 1 blank and gave red six in end 2. Only an end below the
    highest ``later`` shows is weighed: a missed card shows as a blank end,
    and an earlier read with a later end than a later one is another board.

    Fails closed: no gap is filled with an end the later read already shows
    elsewhere (a card that was moved), and two gaps claiming one end are both
    left, and in dispute. ``earlier`` has to be this game's reads only; the
    caller keeps the last game's board out.
    """
    rows = {color: {c.slot: c for c in getattr(later, color)} for color in COLORS}

    def claim(color, end):
        # An H is one per row, an end one per board.
        return (color, end) if end == HANDICAP else end

    shown = {claim(color, c.end) for color, c in later.all_cards() if c.end is not None}
    gaps = []   # (color, slot, its card in ``later`` or None, earlier reads of it)
    for color in COLORS:
        witnesses = {}
        for board in earlier:
            for c in getattr(board, color):
                if c.end is not None:
                    witnesses.setdefault(c.slot, []).append(c)
        for slot, seen in sorted(witnesses.items()):
            mine = rows[color].get(slot)
            if mine is not None and mine.end is not None:
                continue
            if claim(color, seen[0].end) in shown:
                continue
            gaps.append((color, slot, mine, seen))

    proposed, disputed = {}, False
    # A card read under the bar: the read itself says a card hangs there.
    for color, slot, mine, seen in gaps:
        card = seen[0]
        if mine is not None and (sum(c.end == card.end for c in seen)
                                 + (mine.guess == card.end)) >= CONFIRM_READS:
            proposed[color, slot] = card
    # A slot ``later`` shows empty, only ever below the highest end it shows:
    # a missed card shows as a blank there, and an earlier read with a later
    # end than a later read is another board -- the last game's, not cleared.
    top = max([later.highest_end()] + [c.end for c in proposed.values()])
    for color, slot, mine, seen in gaps:
        card = seen[0]
        if mine is not None or (card.end != HANDICAP and card.end >= top):
            continue
        votes = sum(c.end == card.end for c in seen)
        against = sum(
            1 for board in (later, *earlier)
            if _shows_after(board, card.end)
            and all(c.slot != slot for c in getattr(board, color)))
        if against > votes:
            continue
        if votes < CONFIRM_READS or votes == against:
            disputed = True
            continue
        proposed[color, slot] = card
    claims = {}
    for (color, _), card in proposed.items():
        key = claim(color, card.end)
        claims[key] = claims.get(key, 0) + 1
    filled = 0
    for (color, slot), card in proposed.items():
        if claims[claim(color, card.end)] == 1:
            rows[color][slot] = card
            filled += 1
        elif slot not in rows[color]:
            disputed = True
    board = CardBoard(**{color: tuple(rows[color][s] for s in sorted(rows[color]))
                         for color in COLORS})
    return board, filled, disputed


def _shows_after(board: CardBoard, end) -> bool:
    """Whether ``board`` reads a card for an end after ``end``."""
    return any(c.end is not None and c.end > end for _, c in board.all_cards())


def _another_board(earlier: CardBoard, later: CardBoard) -> bool:
    """Whether ``earlier`` cannot be an earlier read of ``later``'s board.

    Cards are never moved or taken down mid-game, so an earlier read of the
    same board agrees with every card a later one read confidently: the same
    end in a slot both read, each end (an H included) in one place, and no
    end past the latest ``later`` shows except in a slot ``later`` has a card
    in, unread. A read that breaks one is the last game's board not yet
    cleared, a card that was moved, or a misread -- no witness either way.
    """
    at = {(color, c.slot): c for color, c in later.all_cards()}
    where = {}
    for color, c in later.all_cards():
        if c.end is not None:
            where.setdefault(c.end, set()).add((color, c.slot))
    top = later.highest_end()
    for color, c in earlier.all_cards():
        if c.end is None:
            continue
        mine = at.get((color, c.slot))
        if mine is not None and mine.end is not None and mine.end != c.end:
            return True
        if c.end in where and (color, c.slot) not in where[c.end]:
            return True
        if c.end > top and mine is None:
            return True
    return False


def _disputed_by_later(board: CardBoard, later, everyone) -> bool:
    """Whether reads taken after ``board``'s own dispute one of its cards.

    A card is disputed by each later read that shows a later end but nothing
    in the card's slot, and backed by each read that saw it there; it stands
    as `combine_reads` would fill it -- no read against it, or
    `CONFIRM_READS` for it and more for than against. Falling back to an
    earlier board otherwise scores a card the later reads say is not there:
    a phantom, or the last game's board. ``later`` and ``everyone`` hold only
    reads that are witnesses at all.
    """
    if any(_another_board(board, b) for b in later):
        return True
    for color, c in board.all_cards():
        if c.end is None:
            continue
        against = sum(1 for b in later if _shows_after(b, c.end)
                      and all(x.slot != c.slot for x in getattr(b, color)))
        if not against:
            continue
        votes = sum(1 for b in everyone
                    if any(x.slot == c.slot and x.end == c.end for x in getattr(b, color)))
        if votes < CONFIRM_READS or votes <= against:
            return True
    return False


def _blank_ends(board: CardBoard) -> bool:
    """Whether the board passes over an end: one with no card below its
    highest. A missed card looks exactly like that."""
    ends = {c.end for _, c in board.all_cards()}
    return any(e not in ends for e in range(1, board.highest_end()))


def _contradicts_itself(board: CardBoard) -> bool:
    """Whether a read's confident cards break the board's rules on their own:
    an end shown twice, or a row whose ends do not rise slot by slot (an H
    counting as end 0). Such a read -- a grid anchored half a slot off reads
    one card in two windows -- is no witness for `combine_reads`. The step
    limit is not checked: with the H under the bar, a row's first card can
    sit more than `MAX_SCORE_PER_END` above nothing."""
    ends = [c.end for _, c in board.all_cards() if c.end not in (None, HANDICAP)]
    if len(ends) != len(set(ends)):
        return True
    for color in COLORS:
        row = sorted((c for c in getattr(board, color) if c.end is not None),
                     key=lambda c: c.slot)
        if any(a.end >= b.end for a, b in zip(row, row[1:])):
            return True
    return False


def _latest_usable(got, n_ends, floor_s):
    """The latest read in ``got`` (``(t, CardBoard)``, latest first) that
    `per_end_from_cards` accepts once `combine_reads` has filled it from the
    reads before it, with no gap in dispute and, for any but the latest, no
    card the reads after it dispute (`_disputed_by_later`); or None. Reads
    before ``floor_s``, reads that `_contradicts_itself`, and reads of
    `_another_board` are never witnesses."""
    witnesses = [(s, b) for s, b in got if not _contradicts_itself(b)]
    for i, (t, board) in enumerate(got):
        earlier = [b for s, b in got[i + 1:]
                   if s >= floor_s and not _contradicts_itself(b)
                   and not _another_board(b, board)]
        combined, filled, disputed = combine_reads(board, earlier)
        if disputed:
            continue
        if i and _disputed_by_later(combined, [b for s, b in witnesses if s > t],
                                    [b for _, b in witnesses]):
            continue
        try:
            scores = per_end_from_cards(combined, n_ends)
        except ScoreboardError:
            continue
        return GameBoard(scores=scores, read_at_s=t, reads=0, board=combined,
                         filled=filled)
    return None


def read_game_board(video, start_s, end_s, n_ends, *, read_at=None,
                    back_to_s=None):
    """The latest usable board state for one game, or None.

    Walks back from just before ``end_s``. Never looks past it: the board is
    cleared for the next game, and a board repopulated by that game would be
    read as this one's. A late final posting is therefore missed rather than
    misattributed, and shows up as a trailing unread end.

    A read is "usable" when the board is found, `is_readable` passes, the
    card set is not blank, and `per_end_from_cards` does not raise once
    `combine_reads` has filled its gaps from the reads taken before it.
    Raising (a `ScoreboardError`) means the board contradicted itself -- two
    teams scoring one end, or a team's total going backwards -- which is how a
    misread digit or a phantom card surfaces; the response is to step back
    and try another time, never to patch the reading up.

    Where the walk stops: at the latest read when it is usable and passes over
    no end. Otherwise it takes up to `CONFIRM_READS` more reads behind the
    latest usable one, since those are what can confirm a doubtful card or
    find a missed one -- a missed card looks just like a blank end. 11/13
    sheet 2: late in the game the H card read as an H, but under the bar, and
    a single-read walk fell back two ends.

    ``n_ends`` is a stopping hint only, passed straight through to
    `per_end_from_cards`: it says whether another read is worth spending, but
    it never gates a card or changes a score.

    ``back_to_s``, when given, lets the walk go on past `MAX_BOARD_READS`, a
    read every `BOARD_STEP_S`, back as far as that: a mid-game board with its
    later ends unread beats none. A recording passes the end of the game's
    first end -- before it, the board is blank or still the last game's, so
    no read before it fills a gap, and the extra reads stop there too. 10/01
    Thursday Morning sheet 2 had nothing usable in its last 25 minutes, where
    the stream stopped, but the board read cleanly at end 3.

    ``read_at`` is an injection point for tests: a callable ``(t) ->
    CardBoard | None`` replacing `read_cards_at`, so the sampler is testable
    without decoding any video.
    """
    read_at = read_at or (lambda t: read_cards_at(video, t))
    floor_s = start_s if back_to_s is None else max(start_s, back_to_s)
    tried, got, best = [], [], None
    t = end_s - BOARD_LEAD_S
    while True:
        if t < start_s or (len(tried) >= MAX_BOARD_READS
                           and (back_to_s is None or t < back_to_s)):
            break
        if best is not None:
            behind = sum(s < best.read_at_s for s in tried)
            if t < floor_s or behind >= CONFIRM_READS:
                break
        tried.append(t)
        board = read_at(t)
        if board is not None and not board.is_blank():
            got.append((t, board))
            best = _latest_usable(got, n_ends, floor_s)
            if (best is not None and best.read_at_s == got[0][0]
                    and not _blank_ends(best.board)):
                break
        t -= BOARD_STEP_S
    return None if best is None else replace(best, reads=len(tried))
