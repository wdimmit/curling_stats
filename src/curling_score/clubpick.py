"""Which club's stream a video is, from the video itself.

A worker knows the club from the channel (`clubs.for_channel`) or from its
``CLUB``. Someone pasting a link into the desktop app knows neither, and many
clubs stream from channels no profile names. So each profile is tried on the
video's calibration keyframes -- the same frames `analyze` calibrates from --
and the one whose paint and cameras fit best is the club.

A profile fits when its panels calibrate: the rings in its paint are found
where it says the panels are, with the 4-foot where the 12-foot puts it
(within :data:`MAX_RESIDUAL_M`). A profile that paints no 4-foot has nothing
to check its rings by, so its side views must calibrate too. Among those that
fit, one whose side views calibrate beats one whose do not, and then the
smaller ring residual wins. Granite is tried first and wins ties, as the
profile everything was built on.

Tried on one cached video per club (2026-12-07), each picked its own. The
right profile's residual was 0.6-8.4 cm (8.4 on Cincinnati's 720p stream); a
wrong one's that got as far as a residual, 11.5 cm (Dallas on Coyotes') to
19 m, never with its side views. Coyotes and Martensville (no 4-foot)
calibrated other clubs' panels but not their side views. The margin is the
side views more than the residual: where they fail on the right profile, the
person picks the club on the page.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from curling_score import clubs

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Fit:
    """How one club's profile did on the frames."""

    club: clubs.Club
    panels: int                 # panels calibrated: 2, or 0 where it failed
    sideviews: bool             # its side views calibrated too
    residual_m: float | None    # mean 4-foot residual of the panels that check one
    error: str | None = None

    @property
    def ok(self) -> bool:
        if self.panels != 2:
            return False
        if self.residual_m is None:
            return self.sideviews
        return self.residual_m <= MAX_RESIDUAL_M

    def rank(self):
        """Larger is better."""
        residual = self.residual_m if self.residual_m is not None else RESIDUAL_UNKNOWN_M
        return (self.ok, self.sideviews, -residual)

    def describe(self) -> str:
        if self.panels != 2:
            return f"{self.club.name}: no fit ({self.error})"
        res = "no 4-foot" if self.residual_m is None else f"residual {self.residual_m * 100:.1f} cm"
        side = "side views" if self.sideviews else "no side views"
        verdict = "" if self.ok else ", rejected"
        return f"{self.club.name}: panels, {side}, {res}{verdict}"


# A 4-foot this far from where the 12-foot puts it is not this club's house.
MAX_RESIDUAL_M = 0.10

# What a club that paints no 4-foot (so has no residual to check by) is ranked
# as: worse than a good ring fit, better than a poor one.
RESIDUAL_UNKNOWN_M = 0.05


def _fits_frame(club: clubs.Club, frame) -> bool:
    """Whether the club's fixed rects lie inside ``frame``: a profile drawn
    for 1920x1080 cannot be tried on a 720p video."""
    h, w = frame.shape[:2]
    rects = []
    if club.panel_layout is not None:
        rects += [club.panel_layout.top, club.panel_layout.bottom]
    rects += list((club.side_views or {}).values())
    return all(x >= 0 and y >= 0 and x + rw <= w and y + rh <= h for x, y, rw, rh in rects)


def try_club(frames, club: clubs.Club) -> Fit:
    """Calibrate ``frames`` as ``club``'s stream."""
    from curling_score import analyze

    if not _fits_frame(club, frames[0]):
        h, w = frames[0].shape[:2]
        return Fit(club, 0, False, None, f"drawn for a larger frame than {w}x{h}")
    try:
        _panels, setups, sideviews = analyze.calibrate_from(
            frames, skip_longview=False, progress=lambda *_: None, club=club)
    except Exception as exc:  # noqa: BLE001 - any failure is "not this club"
        return Fit(club, 0, False, None, f"{type(exc).__name__}: {exc}")
    residuals = [s.calib.residual_m for s in setups.values() if s.calib.residual_m is not None]
    return Fit(club, len(setups), bool(sideviews),
               sum(residuals) / len(residuals) if residuals else None)


def candidates():
    """Every profile, Granite first."""
    rest = [c for c in clubs.CLUBS.values() if c is not clubs.GRANITE]
    return [clubs.GRANITE, *rest]


def pick_for_url(url, *, root=None, on_phase=None, attempts=None):
    """Download ``url`` (where `analyze` will then find it cached) and
    :func:`pick` from its calibration keyframes: ``(club or None, fits)``."""
    from curling_score import analyze
    from curling_score.ingest import cache
    from curling_score.ingest import frames as F

    phase = on_phase or (lambda *_: None)
    phase("download", 0.0, "downloading video")
    kw = {} if attempts is None else {"attempts": attempts}
    path = cache.ensure_cached(url, root=root, progress=on_phase is None,
                               progress_hook=lambda f, m: phase("download", f, m), **kw)
    phase("download", 1.0, "video ready")
    phase("calibrate", 0.0, "working out which club's stream this is")
    frames = F.sample_keyframes(path, count=analyze.CALIB_FRAMES, stride=analyze.CALIB_STRIDE)
    return pick(frames)


def pick(frames, progress=log.info) -> tuple[clubs.Club | None, list[Fit]]:
    """The club whose profile fits ``frames`` best, or None when none does,
    with every profile's fit (best first) to say why."""
    fits = []
    for club in candidates():
        fit = try_club(frames, club)
        progress(fit.describe())
        fits.append(fit)
    # sorted is stable: Granite, tried first, wins a tie.
    fits.sort(key=Fit.rank, reverse=True)
    best = fits[0] if fits and fits[0].ok else None
    return (best.club if best else None), fits
