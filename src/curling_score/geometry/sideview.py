"""The composite's two wide side views, and the far end's paint within them.

`geometry/layout.py` finds the overhead strip and ignores everything else;
everything else is two wide cameras, one at each end, each looking down the
sheet at the *other* end's house. Neither sees its own hog line -- that sits
about half a metre beneath the camera, out of frame -- so the throwing end's
hog line is watched by the camera at the target end, and which physical camera
that is alternates with the end, exactly as ``OTHER_HOUSE`` does.

They are worth the trouble because the overhead panel loses the throw before
the hog line on about 40% of deliveries: it is looking straight down at a
stone with the thrower and sweepers standing over it. From the end of the
sheet the sweepers are beside the stone, not on top of it.
"""

import dataclasses
import math
from dataclasses import dataclass

import numpy as np

from curling_score.feeds import Cut
from curling_score.geometry import constants as C

Rect = tuple[int, int, int, int]

# The minimum width worth calling a view; below this the strip is against the
# frame edge and there is no camera that side.
_MIN_VIEW_PX = 200


class SideViewError(RuntimeError):
    """A side view could not be located or read."""


def locate(layout, width: int, height: int) -> dict[str, Rect]:
    """The two wide views either side of the overhead strip."""
    x0 = min(layout.top[0], layout.bottom[0])
    x1 = max(layout.top[0] + layout.top[2], layout.bottom[0] + layout.bottom[2])
    views = {"left": (0, 0, x0, height), "right": (x1, 0, width - x1, height)}
    for name, (_x, _y, w, _h) in views.items():
        if w < _MIN_VIEW_PX:
            raise SideViewError(
                f"{name} view is only {w} px wide; the overhead strip runs to the edge"
            )
    return views


# Backboard to backboard is 45.720 m against 34.747 m tee to tee, so a tee sits
# 5.487 m from its own backboard and a camera on that wall is this far from the
# far tee. It sets only the curvature between the two fitted rows; the tripwire
# does not use it, and the depth scale at the hog line moves by under 5% across
# D = 35..45 m.
CAMERA_TO_FAR_TEE_M = C.TEE_TO_TEE_M + (C.BACKBOARD_TO_BACKBOARD_M - C.TEE_TO_TEE_M) / 2

# Measured on the clean plates of all ten of the club's side views (5 sheets,
# left and right), the annulus's greenness peak runs 6.44 to 13.27. 2.5 sits
# 2.6x below the weakest of those while staying clear of ice noise, and the
# hog line cannot be mistaken for paint at any threshold here: its greenness
# is negative, not merely small.
_GREEN_THRESHOLD = 2.5
# Fitted over both side views of all five club sheets, the tee lands at rows
# 410.2-489.7 of a 1080-row frame, i.e. 0.380-0.453. (0.33, 0.50) brackets that
# with about 0.05 spare either side.
_HOUSE_SEARCH = (0.33, 0.50)
# That was the 2025-26 season's framing. Sheets 2-4 were re-aimed over the
# 2026 summer, and their new positions are the framing from the 2026-27
# season on: on 2026-09-27 their tees sat at rows 305.8-368.6 (0.283-0.341),
# the 12-ft ring's far edge as high as row 290 (0.269). Sheet 2's ring fell
# wholly above row 356; sheets 3 and 4 were cut through and mispaired. Sheets
# 1 and 5 kept theirs (tees 463-494). A view the band above cannot fit is
# searched again from 0.20 -- 70 rows above the highest ring seen, and clear
# of the far wall's green stripe, which sits near row 150 where the house sits
# near 460. Only then: the rows above the house carry faint green on some
# right views (up to 2.3 on 24ysVAIxKg8 and AEqLTgM25Tc, against a threshold
# of 2.5), so widening every view's search would stake calibrations that are
# right, and already published, on that margin. Checked over 19 archived
# videos and 2026-09-27's five streams: every older view fits exactly as
# before (one lateral scale moves 0.13%).
_HOUSE_SEARCH_WIDE = (0.20, 0.50)
# Over the same ten views, the hog line sits 57-66 px below the annulus's last
# green edge. 140 is a little over twice the largest gap seen.
_HOG_SEARCH_PX = 140

# Measured across the club's five sheets: the far tee sits 78-90 rows above
# its hog line. A fit outside this found the wrong row, and a wrong row is far
# worse than no calibration -- every crossing after it is confidently
# mistimed.
PLAUSIBLE_ROWS = (60.0, 110.0)


@dataclass(frozen=True)
class SideView:
    """One wide side view, and where the far end's paint sits in it."""

    rect: Rect
    tee_row: float
    hog_row: float
    d_m: float = CAMERA_TO_FAR_TEE_M
    # Where the far house's centre sits on the tee row, in the view's own
    # columns, and how many pixels one metre across the sheet spans there. Both
    # come from `solve_lateral`. A view without them can still time a hog
    # crossing -- that is depth alone -- but cannot place anything across the
    # sheet.
    centre_col: float | None = None
    lat_px_per_m_at_tee: float | None = None
    # The painted centre line, col = a + b*row, traced below the house by
    # `solve_centre_line`. The ring fit's centre is a column only on the tee
    # row, and on VXU9's left camera it sits 4.5 px (3 cm) off the paint; the
    # line itself leans up to 13 px over the rows below the house. None falls
    # back to `centre_col` everywhere.
    centre_line: tuple[float, float] | None = None
    # The view's name (``left``/``right``) and, for a camera that needs more
    # than a crop, how it is taken from its file. Defaulted so a view pickled
    # before these existed still loads: it is nameless, and ``cut`` is a crop
    # of ``rect`` as it always was.
    name: str = ""
    transform: Cut | None = None
    # A camera at this house's own end looking back at it (`endcam`), rather
    # than a long camera at the far end. Its view stops just past the hog line.
    end_camera: bool = False

    def __post_init__(self):
        # What the readers of ``rect`` slice is the transform's output, so the
        # two must describe one view: ``rect`` is the whole of it.
        t = self.transform
        if t is not None:
            if t.name != self.name:
                raise ValueError(
                    f"view {self.name!r}: transform is for {t.name!r}")
            if tuple(self.rect) != (0, 0, *t.out_size):
                raise ValueError(
                    f"view {self.name!r}: rect {tuple(self.rect)} is not the "
                    f"transform's output (0, 0, {t.out_size[0]}, {t.out_size[1]})")

    @property
    def cut(self) -> Cut:
        """How this view is taken from its file: ``transform``, else a crop
        of ``rect``."""
        return self.transform or Cut(self.name, tuple(self.rect))

    @property
    def has_lateral(self) -> bool:
        return self.centre_col is not None and self.lat_px_per_m_at_tee is not None

    def lateral_px_per_m(self, row: float) -> float:
        """Pixels per metre across the sheet on ``row``.

        The same 1/(d - x) law as ``stone_width_at``, so it too is a line
        through ``yh``.
        """
        self._need_lateral()
        _c, yh = self._map()
        return self.lat_px_per_m_at_tee * (row - yh) / (self.tee_row - yh)

    def centre_col_at(self, row: float) -> float:
        """The centre line's column on ``row``: the paint where it was traced,
        else the ring's centre."""
        if self.centre_line is not None:
            a, b = self.centre_line
            return a + b * row
        self._need_lateral()
        return self.centre_col

    def lateral_x(self, col: float, row: float) -> float:
        """Metres across the sheet of a point on the ice at (col, row)."""
        self._need_lateral()
        return (col - self.centre_col_at(row)) / self.lateral_px_per_m(row)

    def to_house(self, col: float, row: float) -> tuple[float, float]:
        """A point ON THE ICE, from view pixels to house metres.

        Timeline axes: +y up-sheet toward the thrower, which is toward this
        camera; +x the thrower's right, which is image right -- the view is not
        mirrored. Anything standing up must be read at its foot: a stone's body
        rises about 17 px above its footprint at the tee.
        """
        self._need_lateral()
        return self.lateral_x(col, row), self.metres_at(row)

    def to_image(self, x_m: float, y_m: float) -> tuple[float, float]:
        """The view pixel ``(col, row)`` of a point on the ice."""
        self._need_lateral()
        row = self.row_for(y_m)
        return self.centre_col_at(row) + x_m * self.lateral_px_per_m(row), row

    def _need_lateral(self):
        if not self.has_lateral:
            raise SideViewError("this view has no lateral calibration; "
                                "run solve_lateral first")

    @property
    def rows_tee_to_hog(self) -> float:
        return self.hog_row - self.tee_row

    def _map(self) -> tuple[float, float]:
        u = self.rows_tee_to_hog * (self.d_m - C.TEE_TO_HOGLINE_M) / C.TEE_TO_HOGLINE_M
        return self.d_m * u, self.tee_row - u

    def row_for(self, x_m: float) -> float:
        """The image row of a point ``x_m`` from the far tee, toward the camera."""
        c, yh = self._map()
        return yh + c / (self.d_m - x_m)

    def metres_at(self, row: float) -> float:
        """How far from the far tee a given image row is."""
        c, yh = self._map()
        return self.d_m - c / (row - yh)

    def stone_width_at(self, row: float, width_at_hog: float) -> float:
        """How many pixels wide a stone is when its edge sits on ``row``.

        The one lateral fact this class can honestly supply. It carries no
        lateral scale of its own -- ``row_for``/``metres_at`` are depth only --
        but a stone's apparent width scales with the same 1/(d - x) the row
        spacing does, so one measured width pins the rest.

        Substituting ``metres_at`` into that ratio collapses to a line through
        ``yh``::

            w(row) = width_at_hog * (d - TEE_TO_HOGLINE) * (row - yh) / c

        which is worth noticing: sizing a box by hand needs one multiply, not
        a segmentation model. A reviewer who says where a stone is has, by
        saying it, also said how big it is.
        """
        c, yh = self._map()
        return width_at_hog * (self.d_m - C.TEE_TO_HOGLINE_M) * (row - yh) / c


def _green_profile(plate, rect):
    x, y, w, h = rect
    view = np.asarray(plate, dtype=np.float32)[y:y + h, x:x + w]
    mid = view[:, int(w * 0.30):int(w * 0.70)]
    green = (mid[:, :, 1] - (mid[:, :, 0] + mid[:, :, 2]) / 2).mean(axis=1)
    return green, view.mean(axis=(1, 2))


def _crossings(sig, lo, hi, thresh):
    out = []
    for i in range(lo, min(hi, len(sig)) - 1):
        a, b = sig[i], sig[i + 1]
        if (a - thresh) * (b - thresh) < 0 and a != b:
            out.append(i + (thresh - a) / (b - a))
    return out


# TESTED AND REJECTED. Kept so the next person does not re-invent it.
#
# `_hog_row` returns the row whose dip against the ice above it is steepest.
# That is the paint's near edge only when the edge is sharp, and on
# VXU9xwmugRg's left view -- where the paint fades in over three rows -- it
# lands 2.77 px low, which at ~33 image rows a second is 0.084 s late on every
# crossing timed through that camera.
#
# `_hog_row_edge` below walks up from the dip to where luminance has recovered
# a fraction of the way to the ice, sub-pixel. On that one view it is a clear
# win: +0.45 px against +2.77.
#
# It does not survive a second video. Measured against 46 hand marks over four
# views (datasets/hogmarks, two videos), every fraction from 0.3 to 0.9:
#
#     view            argmin   edge@0.5   edge@0.7
#     VXU9 left        +2.77     +0.45      +1.04
#     VXU9 right       -0.14     -1.61      -1.28
#     AEqL left        -1.02     -1.84      -1.51
#     AEqL right       -0.86     -1.73      -1.38
#     worst             2.77      1.84       1.51
#     mean |err|        1.20      1.41       1.30
#
# So it trades a 2.77 px worst case for a 1.51 px one and makes the typical
# view slightly worse, on a sample of four. Three of the four views are already
# within ~1 px of truth with `_hog_row` -- about 0.03 s, well inside the 0.15 s
# a crossing is judged by -- and VXU9's left view is the outlier, not the rule.
# Changing the fitter would move all 225 calibrated views and the constants
# derived from them to buy an improvement this thin.
#
# What would settle it: marks on enough views to say whether VXU9 left is rare
# or whether a third of cameras fade their paint in. Until then `solve` keeps
# calling `_hog_row`.
HOG_EDGE_FRACTION = 0.5


def _hog_row_edge(lum, start, name, frac: float = HOG_EDGE_FRACTION):
    """The near edge of the hog line's paint, to sub-pixel precision.

    Not used by :func:`solve` -- see the note above for why. Kept because it is
    the obvious next idea and the evidence against it is worth more than the
    idea.
    """
    import numpy as np

    stop = min(start + _HOG_SEARCH_PX, len(lum) - 6)
    if stop <= start:
        raise SideViewError(f"{name}: no ice below the house to look for a hog line")
    seg = np.asarray(lum[start:stop], dtype=float)
    # Anchor on the same RELATIVE dip `_hog_row` uses -- each row against the
    # ice a few rows above it -- not on the raw minimum. The raw minimum is not
    # the paint: on AEqLTgM25Tc's left view something 46 px above the hog line
    # is darker than it, and anchoring there put the fit at row 541 against a
    # true 588. A relative dip asks "how much darker than the ice just above",
    # which is what a painted line on ice actually is.
    dips = [seg[i] - seg[max(0, i - 9):max(1, i - 4)].mean()
            for i in range(len(seg))]
    i_min = int(np.argmin(dips))
    above = seg[max(0, i_min - 25):max(1, i_min - 8)]
    if not len(above):
        raise SideViewError(f"{name}: no ice above the paint to measure against")
    ice = float(np.median(above))
    dark = float(seg[i_min])
    if ice - dark < 1.0:
        raise SideViewError(f"{name}: no luminance dip that could be a hog line")
    thr = ice - frac * (ice - dark)
    for i in range(i_min, 0, -1):
        if seg[i] <= thr < seg[i - 1]:
            span = seg[i - 1] - seg[i]
            step = (seg[i - 1] - thr) / span if span else 0.0
            return start + (i - 1) + step
    raise SideViewError(f"{name}: the paint's near edge was never crossed")


def _hog_row(lum, start, name):
    stop = min(start + _HOG_SEARCH_PX, len(lum) - 6)
    if stop <= start:
        raise SideViewError(f"{name}: no ice below the house to look for a hog line")
    dips = [lum[i] - lum[max(0, i - 9):i - 4].mean() for i in range(start, stop)]
    return start + int(np.argmin(dips))


def solve(plate, rect: Rect, name: str = "", label: str | None = None) -> SideView:
    """Fit the far house's tee and hog rows from paint alone.

    The tee is fitted, not taken as the green annulus's centroid: perspective
    magnifies its near half and drags a centroid about 2 px toward the camera.
    The hog line is the darkest full-width row below the house.

    ``name`` is the view's (``left``/``right``) and is stored on it, ``""``
    when unknown; ``label`` is what its errors call it, ``name`` by default.
    """
    label = label or name or "side"
    green, lum = _green_profile(plate, rect)
    try:
        return _solve_within(green, lum, rect, name, label, _HOUSE_SEARCH)
    except SideViewError:
        return _solve_within(green, lum, rect, name, label, _HOUSE_SEARCH_WIDE)


# The most rows between two green runs of one ring: the 8-ft's interior, 20
# rows at the nearest framing measured (sheet 1, tee 494). Twice that keeps a
# ring whole, and leaves out green that is not the ring -- on sheet 3's right
# view, 2026-09-27 at 19:31, a faint patch 120 rows above it.
_RING_GAP_PX = 40
# Runs closer than this are one band that noise split (Sheet 3's left view on
# 2026-09-27 read crossings at 350, 350 and 351). The narrowest gap between a
# ring's two bands measured is 8 rows (sheet 2's left view, 335-343).
_BAND_SPLIT_PX = 3
# Green fewer rows tall than this, with ice either side, is not a band of the
# ring. Sheet 1's left view on 2026-10-04 read one row at 2.72 where the dark
# backboard meets the ice, 30 rows above the ring, and took it for the 12-ft
# ring's far edge. Short runs near a band are that band: its faint edge (sheet
# 4's right view that day read rows 340-341 above a band starting at 344), or
# a band a shadow cut in two (rows 409-410 and 415-416 in a test drawn from
# one of the club's views). So runs closer than `_SLIVER_ICE_PX` are measured
# together, and only green standing apart is dropped.
_MIN_BAND_PX = 4
_SLIVER_ICE_PX = 10


def _ring_rows(green, lo, last):
    """The rows the ring's green spans and the bands it shows, as
    ``(first, last, bands)``, or None.

    The strongest run above the threshold, with every run within
    ``_RING_GAP_PX`` of it, and of those, taken in turn. Runs that make a band
    under ``_MIN_BAND_PX`` rows tall on their own are not paint.
    """
    runs, start = [], None
    for i in range(lo, last + 1):
        on = green[i] > _GREEN_THRESHOLD
        if on and start is None:
            start = i
        elif not on and start is not None:
            runs.append((start, i - 1))
            start = None
    if start is not None:
        runs.append((start, last))
    runs = _without_slivers(runs, lo, last)
    if not runs:
        return None
    k = max(range(len(runs)), key=lambda j: float(green[runs[j][0]:runs[j][1] + 1].max()))
    a, b = k, k
    while a > 0 and runs[a][0] - runs[a - 1][1] <= _RING_GAP_PX:
        a -= 1
    while b < len(runs) - 1 and runs[b + 1][0] - runs[b][1] <= _RING_GAP_PX:
        b += 1
    bands = 1 + sum(runs[j + 1][0] - runs[j][1] > _BAND_SPLIT_PX for j in range(a, b))
    return runs[a][0], runs[b][1], bands


def _without_slivers(runs, lo, last):
    """``runs`` less the green standing apart: runs closer than
    ``_SLIVER_ICE_PX`` are taken together, and a group under ``_MIN_BAND_PX``
    rows from its first row to its last is dropped. A group the rows searched
    cut through is kept whatever its size: how tall it is cannot be seen, and
    `_solve_within` refuses it anyway."""
    groups = []
    for run in runs:
        if groups and run[0] - groups[-1][-1][1] < _SLIVER_ICE_PX:
            groups[-1].append(run)
        else:
            groups.append([run])
    return [run for group in groups
            for run in group
            if group[-1][1] - group[0][0] + 1 >= _MIN_BAND_PX
            or group[0][0] <= lo or group[-1][1] >= last]


def _solve_within(green, lum, rect, name, label, search):
    h = rect[3]
    lo, hi = int(h * search[0]), int(h * search[1])
    last = min(hi, len(green)) - 1
    ring = _ring_rows(green, lo, last)
    if ring is None:
        raise SideViewError(f"{label}: found 0 green edges, need at least 2")
    if ring[0] <= lo or ring[1] >= last:
        # The rows searched start or stop inside the ring, so the outermost
        # crossings are not the 12-ft ring's and a fit from them is wrong by
        # a band's width -- 8 px of tee on sheet 3, 2026-09-27.
        raise SideViewError(
            f"{label}: the house runs past rows {lo}-{last} searched")
    if ring[2] < 2:
        # One band alone, its two edges fitted as the 12-ft pair, put 7pm
        # sheet 3's right tee 13 px low on 2026-09-27 -- and 60.3 rows above
        # the hog line, just inside the plausible band. The far band had sat
        # wholly above the rows searched.
        raise SideViewError(f"{label}: one green band where the ring shows two")
    edges = _crossings(green, ring[0] - 1, ring[1] + 2, _GREEN_THRESHOLD)
    if len(edges) < 2:
        raise SideViewError(f"{label}: found {len(edges)} green edges, need at least 2")

    # Fit from the outermost pair alone. A noisy plate can throw extra
    # crossings inside the annulus -- one of the club's ten views does,
    # yielding six -- and picking the 8-ft pair by position (edges[1],
    # edges[-2]) then mispairs silently: the fit still lands in the plausible
    # band, which is worse than failing. The inner edges were also the less
    # trustworthy pair regardless: paint bleed widens the band inward by
    # about 7 px against 4 px at the outer edge, so preferring them over the
    # outer pair is not a trade worth making even when they are genuine.
    seen = [edges[0], edges[-1]]
    want = np.array([-C.R_12FT_M, C.R_12FT_M])

    hog = _hog_row(lum, int(edges[-1]) + 12, label)

    def error(tee):
        v = SideView(rect=rect, tee_row=tee, hog_row=hog, name=name)
        return float(((np.array([v.row_for(x) for x in want]) - seen) ** 2).sum())

    tee = min(np.arange(hog - _HOG_SEARCH_PX, hog - 30, 0.05), key=error)
    view = SideView(rect=rect, tee_row=float(tee), hog_row=float(hog), name=name)
    if not PLAUSIBLE_ROWS[0] <= view.rows_tee_to_hog <= PLAUSIBLE_ROWS[1]:
        raise SideViewError(
            f"{label}: tee to hog measured {view.rows_tee_to_hog:.1f} px, "
            f"outside the {PLAUSIBLE_ROWS[0]:.0f}-{PLAUSIBLE_ROWS[1]:.0f} px "
            f"every sheet falls in -- the fit found the wrong row")
    return view



# The lateral fit, measured on VXU9's two views on 2026-09-23. Along the tee row
# bare ice reads -6..+5 in greenness while the near band peaks ~22 and the far
# band only ~10, so a fixed threshold finds noise: each band is found above a
# low floor, then its edges are placed at half its own peak.
_BAND_FLOOR = 5.0
_BAND_MIN_PX = 10
_BAND_SMOOTH_PX = 7
# Rows either side of the tee that are read. The tee line's own rows (within
# 1.5 of it) are skipped; each row is corrected for the chord it crosses the
# ring on, which is shorter than the diameter away from the tee.
_LATERAL_ROWS = 4
_LATERAL_MIN_ROWS = 3
# The 8-ft span over the 12-ft span, against the chords' own ratio. Paint bleed
# moves it by a few hundredths; a mispaired band moves it by far more.
_RATIO_TOL = 0.08
# Pixels per metre across the sheet at the far tee. The club's views measured
# 128-149 (Phase 0) and the ring spans ~480-555 px of an ~810 px view; this is
# wide enough for any sheet's framing and narrow enough to refuse a fit that
# took one band for both.
PLAUSIBLE_LAT_PX_PER_M = (90.0, 220.0)


def _bands(prof):
    """Every green band along one row, left to right, as (start, stop)."""
    runs, start = [], None
    for i, on in enumerate(np.append(prof > _BAND_FLOOR, False)):
        if on and start is None:
            start = i
        elif not on and start is not None:
            runs.append((start, i))
            start = None
    return [r for r in runs if r[1] - r[0] >= _BAND_MIN_PX]


def _ring_chords(prof, runs, a8_over_a12):
    """The 12-ft and 8-ft chords this row cuts, as ``(l12, l8, r8, r12)``, or
    None when no two bands make them.

    The ring's two bands are next to each other -- nothing green lies inside
    the 8-ft -- so only neighbouring runs are paired, and the pair whose inner
    span over outer span is nearest the chords' own ratio wins. Not the two
    longest: the neighbouring sheets' rings show at the view's edges, and in
    sheet 2's wider 2026-27 framing they are longer than this ring's bands.
    """
    best = None
    for a, b in zip(runs, runs[1:]):
        left, right = _band_edges(prof, a), _band_edges(prof, b)
        if left is None or right is None:
            continue
        (l12, l8), (r8, r12) = left, right
        outer, inner = r12 - l12, r8 - l8
        if outer <= 0 or inner <= 0:
            continue
        miss = abs(inner / outer - a8_over_a12)
        if miss <= _RATIO_TOL and (best is None or miss < best[0]):
            best = (miss, (l12, l8, r8, r12))
    return None if best is None else best[1]


def _band_edges(prof, run):
    a, b = run
    half = float(prof[a:b].max()) / 2
    xs = _crossings(prof, max(0, a - 30), min(len(prof), b + 30), half)
    return (xs[0], xs[-1]) if len(xs) >= 2 else None


def solve_lateral(plate, view: SideView, name: str = "side") -> SideView:
    """Fit the far house's centre column and lateral scale from paint alone.

    A row is a line of constant depth, so where it cuts the green annulus its
    two bands' outer edges are the 12-ft ring's chord at that depth and their
    inner edges the 8-ft's. Summing the two spans cancels paint erosion, which
    narrows the outer span by as much as it widens the inner. Each row is
    divided by its own chords and by its own lateral factor before the median,
    so rows off the tee do not bias the scale low.
    """
    x0, y0, w, h = view.rect
    img = np.asarray(plate, dtype=np.float32)[y0:y0 + h, x0:x0 + w]
    green = img[:, :, 1] - (img[:, :, 0] + img[:, :, 2]) / 2
    kernel = np.ones(_BAND_SMOOTH_PX) / _BAND_SMOOTH_PX
    _c, yh = view._map()
    lats, centres = [], []
    t = int(round(view.tee_row))
    for r in range(t - _LATERAL_ROWS, t + _LATERAL_ROWS + 1):
        if abs(r - view.tee_row) < 1.5 or not 0 <= r < h:
            continue
        prof = np.convolve(green[r], kernel, mode="same")
        y = view.metres_at(r)
        a12 = math.sqrt(C.R_12FT_M ** 2 - y ** 2)
        a8 = math.sqrt(C.R_8FT_M ** 2 - y ** 2)
        chords = _ring_chords(prof, _bands(prof), a8 / a12)
        if chords is None:
            continue
        l12, l8, r8, r12 = chords
        outer, inner = r12 - l12, r8 - l8
        factor = (r - yh) / (view.tee_row - yh)
        lats.append((outer + inner) / (2 * (a12 + a8)) / factor)
        centres.append((l12 + l8 + r8 + r12) / 4)
    if len(lats) < _LATERAL_MIN_ROWS:
        raise SideViewError(
            f"{name}: the ring's two sides were read on only {len(lats)} rows "
            f"near the tee, need {_LATERAL_MIN_ROWS}")
    lat, centre = float(np.median(lats)), float(np.median(centres))
    if not PLAUSIBLE_LAT_PX_PER_M[0] <= lat <= PLAUSIBLE_LAT_PX_PER_M[1]:
        raise SideViewError(
            f"{name}: {lat:.1f} px/m across the sheet is outside the "
            f"{PLAUSIBLE_LAT_PX_PER_M[0]:.0f}-{PLAUSIBLE_LAT_PX_PER_M[1]:.0f} "
            f"any framing gives -- the fit paired the wrong bands")
    if not 0.2 * w <= centre <= 0.8 * w:
        raise SideViewError(f"{name}: house centre at column {centre:.0f} of {w}")
    return dataclasses.replace(view, centre_col=centre, lat_px_per_m_at_tee=lat)


# The painted centre line below the house. Measured 2026-09-24 on the club's
# sheets 1, 2, 3 and 5: a straight image line to under 1 px (the side cameras
# have no lens distortion to bend it), leaning up to 13 px over the rows below
# the house, and interrupted on sheet 3 by a centre-ice logo. Traced twice:
# widely around the ring's centre, then narrowly around that first fit.
_CL_BELOW_TEE_ROWS = 40
_CL_STEP_ROWS = 2
_CL_WIDE_PX = 16
_CL_NARROW_PX = 4
_CL_MARGIN_PX = 12
_CL_MIN_DIP = 3.0
_CL_OUTLIER_PX = 1.5
_CL_MIN_ROWS = 100
_CL_MAX_RMS_PX = 1.5
_CL_MAX_SLOPE = 0.03


def _trace_dips(lum, rows, guide, half):
    """On each row, the darkest sub-pixel column within ``half`` of ``guide(row)``."""
    rs, cs = [], []
    w = lum.shape[1]
    kernel = np.ones(21) / 21
    for r in rows:
        g = int(round(guide(r)))
        lo, hi = g - half - _CL_MARGIN_PX, g + half + _CL_MARGIN_PX + 1
        if lo < 0 or hi > w:
            continue
        band = lum[r - 1:r + 2, lo:hi].mean(axis=0)
        seg = (band - np.convolve(band, kernel, mode="same"))[_CL_MARGIN_PX:-_CL_MARGIN_PX]
        i = int(np.argmin(seg))
        if seg[i] > -_CL_MIN_DIP or i in (0, len(seg) - 1):
            continue
        a, b, c = seg[i - 1], seg[i], seg[i + 1]
        den = a - 2 * b + c
        rs.append(r)
        cs.append(lo + _CL_MARGIN_PX + i + (0.5 * (a - c) / den if den else 0.0))
    return np.array(rs, float), np.array(cs, float)


def _robust_line(rs, cs):
    keep = np.ones(len(rs), bool)
    q = None
    for _ in range(5):
        if keep.sum() < 2:
            return None, keep
        q = np.polyfit(rs[keep], cs[keep], 1)
        keep = np.abs(cs - np.polyval(q, rs)) < _CL_OUTLIER_PX
    return q, keep


def solve_centre_line(plate, view: SideView, name: str = "side") -> SideView:
    """Trace the painted centre line below the house and fit it as a line."""
    view._need_lateral()
    x0, y0, w, h = view.rect
    lum = np.asarray(plate, dtype=np.float32)[y0:y0 + h, x0:x0 + w].mean(axis=2)
    rows = np.arange(int(view.tee_row) + _CL_BELOW_TEE_ROWS, h - 2, _CL_STEP_ROWS)
    rs, cs = _trace_dips(lum, rows, lambda r: view.centre_col, _CL_WIDE_PX)
    q, _ = _robust_line(rs, cs)
    if q is None:
        raise SideViewError(f"{name}: no painted centre line near column {view.centre_col:.0f}")
    rs, cs = _trace_dips(lum, rows, lambda r: np.polyval(q, r), _CL_NARROW_PX)
    q, keep = _robust_line(rs, cs)
    if q is None or keep.sum() < _CL_MIN_ROWS:
        raise SideViewError(f"{name}: the centre line was traced on only "
                            f"{int(keep.sum())} rows, need {_CL_MIN_ROWS}")
    rms = float(np.std(cs[keep] - np.polyval(q, rs[keep])))
    if rms > _CL_MAX_RMS_PX or abs(q[0]) > _CL_MAX_SLOPE:
        raise SideViewError(f"{name}: centre line fit {rms:.2f} px RMS, slope {q[0]:.4f}")
    return dataclasses.replace(view, centre_line=(float(q[1]), float(q[0])))


# The 4 ft strip down the middle of the club's sheets (per the user,
# 2026-10-10): a painted line on each side, 1.2192 m apart, with the centre line
# between them, the whole length of the sheet. Three lines a known distance
# apart, right where the rock travels -- a check on the ring's lateral fit, and
# what replaces it when a crowded house throws that fit off or it cannot be
# read at all. Measured 2026-10-10 on all ten of the club's long cameras: the
# ring and the strip agree to 3% where the ring fit is right, and the strip's
# edges are straight image lines to the bottom of the picture.
STRIP_HALF_M = 1.2192 / 2
_ST_BELOW_TEE_ROWS = 40
_ST_STEP_ROWS = 3
_ST_MIN_DIP = 3.0
_ST_K_BIN = 0.002
_ST_K_SPAN = 1.5
_ST_SEARCH = (0.3, 0.7)      # where in the view the vanishing column may be
_ST_STRONG = 0.25            # a line worth considering, against the strongest
_ST_CENTRE_MAX_K = 0.06      # the centre line runs nearly straight up the view
_ST_SYMMETRY = 0.06          # the edges' spread either side of it may differ by this
_ST_NARROW_PX = 4
_ST_MIN_ROWS = 60
_ST_MAX_RMS_PX = 1.5


@dataclass(frozen=True)
class Strip:
    """The centre line and the strip's two edges as a view sees them: each a
    straight image line, ``col = a + b * row`` as ``(a, b)``. ``centre`` is None
    when only the edges could be traced."""

    left: tuple
    right: tuple
    centre: tuple | None

    def col(self, line: str, row: float) -> float:
        if line == "centre" and self.centre is None:
            return (self.col("left", row) + self.col("right", row)) / 2
        a, b = getattr(self, line)
        return a + b * row


def _row_dips(lum, rows):
    """Every dark dip on each row, against a 21 px running mean: (rows, cols,
    depths)."""
    kernel = np.ones(21) / 21
    rr, cc, dd = [], [], []
    for r in rows:
        band = lum[r - 1:r + 2].mean(axis=0)
        seg = band - np.convolve(band, kernel, mode="same")
        seg[:_CL_MARGIN_PX] = 0
        seg[-_CL_MARGIN_PX:] = 0
        mid = seg[1:-1]
        hit = np.nonzero((mid < seg[:-2]) & (mid <= seg[2:]) & (mid < -_ST_MIN_DIP))[0] + 1
        rr.extend([r] * len(hit))
        cc.extend(hit.tolist())
        dd.extend((-seg[hit]).tolist())
    return np.array(rr, float), np.array(cc, float), np.array(dd, float)


def solve_strip(plate, view: SideView, name: str = "side") -> Strip:
    """Find the centre line and the strip's edges from paint alone, without
    the ring's lateral fit -- only the depth fit's horizon.

    Lines along the sheet all meet at one vanishing point on the horizon row,
    so every dark dip below the house lies on a line through it, and the rate
    it moves across per row, ``k``, names the line. The vanishing column is the
    one that gathers the dips into the sharpest few ``k``. The centre line is
    the strongest of those near ``k = 0``; the strip's edges are the strongest
    pair either side of it at equal spread and a plausible scale -- which a
    broad sweep smear beside the strip is not, as it is not one sharp line.
    Each of the three is then traced narrowly and fitted on its own.
    """
    x0, y0, w, h = view.rect
    lum = np.asarray(plate, dtype=np.float32)[y0:y0 + h, x0:x0 + w].mean(axis=2)
    _c, yh = view._map()
    rows = np.arange(int(view.tee_row) + _ST_BELOW_TEE_ROWS, h - 2, _ST_STEP_ROWS)
    rr, cc, dd = _row_dips(lum, rows)
    if len(rr) < _ST_MIN_ROWS:
        raise SideViewError(f"{name}: almost no paint lines below the house")
    bins = np.arange(-_ST_K_SPAN, _ST_K_SPAN + _ST_K_BIN, _ST_K_BIN)
    best = None
    for vc in np.arange(_ST_SEARCH[0] * w, _ST_SEARCH[1] * w, 1.0):
        hist, _ = np.histogram((cc - vc) / (rr - yh), bins=bins, weights=dd)
        score = float((hist ** 2).sum())
        if best is None or score > best[0]:
            best = (score, vc, hist)
    _score, vc, hist = best
    ks = (bins[:-1] + bins[1:]) / 2
    sm = np.convolve(hist, np.ones(3), mode="same")
    peaks = [(ks[i], sm[i]) for i in range(1, len(sm) - 1)
             if sm[i] >= sm[i - 1] and sm[i] > sm[i + 1]]
    top = max((p[1] for p in peaks), default=0.0)
    peaks = [p for p in peaks if p[1] >= _ST_STRONG * top]
    near = [p for p in peaks if abs(p[0]) < _ST_CENTRE_MAX_K]
    if not near:
        raise SideViewError(f"{name}: no centre line among the paint below the house")
    k0 = max(near, key=lambda p: p[1])[0]
    pairs = []
    for kl, sl in peaks:
        for kr, sr in peaks:
            a, b = k0 - kl, kr - k0
            if a <= 0 or b <= 0 or abs(a - b) > _ST_SYMMETRY * (a + b) / 2:
                continue
            lat = (kr - kl) / (2 * STRIP_HALF_M) * (view.tee_row - yh)
            if PLAUSIBLE_LAT_PX_PER_M[0] <= lat <= PLAUSIBLE_LAT_PX_PER_M[1]:
                pairs.append((min(sl, sr), kl, kr))
    if not pairs:
        raise SideViewError(f"{name}: no pair of strip edges either side of the centre line")
    _s, kl, kr = max(pairs)

    def traced(k):
        rs, cs = _trace_dips(lum, rows, lambda r: vc + k * (r - yh), _ST_NARROW_PX)
        q, keep = _robust_line(rs, cs)
        if q is None or keep.sum() < _ST_MIN_ROWS:
            return None
        if float(np.std(cs[keep] - np.polyval(q, rs[keep]))) > _ST_MAX_RMS_PX:
            return None
        return float(q[1]), float(q[0])

    left, right = traced(kl), traced(kr)
    if left is None or right is None:
        raise SideViewError(f"{name}: the strip's edges could not be traced down the sheet")
    return Strip(left=left, right=right, centre=traced(k0))


def strip_disagreement_m(view: SideView, strip: Strip) -> float:
    """How far ``view``'s lateral calibration puts the strip's edges from their
    paint, in metres across the sheet: the worst row below the house."""
    view._need_lateral()
    worst = 0.0
    for r in np.arange(view.tee_row + _ST_BELOW_TEE_ROWS, view.rect[3] - 2, 10.0):
        y = view.metres_at(r)
        for line, x_m in (("left", -STRIP_HALF_M), ("right", STRIP_HALF_M)):
            off = abs(strip.col(line, r) - view.to_image(x_m, y)[0]) / view.lateral_px_per_m(r)
            worst = max(worst, off)
    return worst


def lateral_from_strip(view: SideView, strip: Strip) -> SideView:
    """``view`` with its across-the-sheet calibration taken from the strip: the
    centre from the painted centre line (else midway between the edges), and
    the scale from the edges' spread on the tee row."""
    lat = (strip.col("right", view.tee_row) - strip.col("left", view.tee_row)) / (2 * STRIP_HALF_M)
    if not PLAUSIBLE_LAT_PX_PER_M[0] <= lat <= PLAUSIBLE_LAT_PX_PER_M[1]:
        raise SideViewError(f"the strip gives {lat:.1f} px/m across the sheet")
    if strip.centre is not None:
        line = strip.centre
    else:
        line = tuple((p + q) / 2 for p, q in zip(strip.left, strip.right))
    return dataclasses.replace(view, centre_col=line[0] + line[1] * view.tee_row,
                               lat_px_per_m_at_tee=float(lat), centre_line=line)


# How far past the hog line a delivery is still worth a frame. Three metres is
# about 52 image rows at the club's fitted geometry -- enough to hold a stone
# just past the line without running down into the foreground, where
# perspective stretches a stone across half the frame.
PAST_HOG_M = 3.0


def ice_bounds(view) -> tuple[int, int]:
    """The rows a delivery crossing the hog line can occupy.

    The racks of stones stored beside the sheet are red and in every frame;
    a crop that takes them in fills a training set with furniture, not play.

    This is a **depth** bound, not a lateral one. ``SideView`` maps image rows
    to metres *along* the sheet and carries no lateral scale whatever, so there
    is no sideline to derive; but the racks do not sit beside the sheet in
    image terms, they sit *above* the house on the platform behind it.
    Measured on real frames from VXU9xwmugRg they run rows ~365-405, against a
    fitted tee at ~435 and hog at ~520.

    So the band runs from the tee to ``PAST_HOG_M`` past the hog line. The tee
    is the top rather than the back line (row ~415) or the hack (row ~398)
    because only the tee clears the racks with any margin -- the hack line
    computes to a row *inside* the measured rack band, and would have excluded
    nothing.
    """
    top = view.row_for(0.0)                                  # the tee
    bottom = view.row_for(C.TEE_TO_HOGLINE_M + PAST_HOG_M)
    return int(round(top)), int(round(bottom))


# How far below the hog line the crop runs, past `ice_bounds`. A delivery keeps
# travelling toward the camera after it crosses, and 60 rows is about a second
# of that at the club's geometry.
#
# There is no matching pad ABOVE. The band's top is the tee, and the racks of
# stones sit immediately above it -- measured rows ~365-405 against a tee at
# ~435. Any upward padding at all walks them back into the frame, which is the
# thing the crop exists to prevent: an unlabelled stone in a training image is
# not neutral, it teaches the model that stones are background.
BAND_PAD_BELOW = 60


def band_crop(view) -> tuple[int, int]:
    """The rows of a view the side models see, and are trained on.

    Cropping to this is what lets a labelling session be *complete*. Out of
    band there are parked stones, racks, the far wall and the scoreboard; a
    reviewer either boxes all of them, which is work with no bearing on timing
    a hog crossing, or leaves them unboxed, which poisons the set. Removing the
    pixels removes the question.
    """
    top, bottom = ice_bounds(view)
    return int(top), int(bottom + BAND_PAD_BELOW)
