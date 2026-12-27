"""Run the whole pipeline: a YouTube link in, a game timeline out."""

import functools
import json
import logging
import os
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from curling_score import clubs, timeline, version
from curling_score import weights as weights_mod
from curling_score.detect import (broommodel, delivery, longview, release, releasemodel,
                                  rocks, sequence, sidemodel, spinmodel)
from curling_score.feeds import as_feed
from curling_score.fpframes import record as fp_record
from curling_score.game import (
    aimlines,
    boardsplit,
    broomtime,
    endcheck,
    farfollow,
    fartime,
    fit,
    longguards,
    hogtime,
    linetime,
    placement,
    profile,
    releasetime,
    rules,
    scoreboard as sb,
    secondpass,
    segment,
    shots as shots_mod,
    sidereleases,
    spintime,
    thinking,
)
from curling_score.game import format as format_mod
from curling_score.geometry import constants as C, endcam, layout, sideview
from curling_score.ingest import cache, frames as F, proxy, source

log = logging.getLogger(__name__)

CALIB_FRAMES = 24
CALIB_STRIDE = 90  # keyframes apart, to spread samples across the whole video
SHOT_FPS = 10.0  # decoding dominates, so a high rate is nearly free

# The stages a caller can watch, in the order they run. A hosted worker turns
# these into a progress bar; the CLI ignores them.
# "scoreboard" sits ahead of "detect": the board is the score, so each game's
# board is read before any of its ends can be built.
PHASES = ("download", "proxy", "calibrate", "profile", "scoreboard", "detect",
          "rules")
# Each end is played into one house and thrown from behind the other.
OTHER_HOUSE = {"top": "bottom", "bottom": "top"}


# The ring's lateral fit stands where it puts the 4 ft strip's edges within this
# of their paint, everywhere below the house; past it, the strip's replaces it.
# The two agree to 3% (under 2 cm at the edges) where the ring fit is right.
STRIP_AGREES_M = 0.03


def _with_lateral(plate, view, name, progress):
    """``view`` with its across-the-sheet calibration, or unchanged if neither
    the ring's sides nor the 4 ft strip down the sheet could be read -- which
    costs that view its brooms and lines and nothing else. The hog tripwire is
    depth alone and never waits on this.

    The ring is fitted first and the painted centre line traced (a view whose
    line cannot be read keeps the ring's centre). Then the strip is found from
    paint alone and checked against it: a crowded house can throw the ring's
    fit off by 20% (sheet 2, 10/01) or leave it unreadable (sheet 5, 10/04),
    and in either case the strip's calibration is used instead."""
    ring = None
    try:
        ring = sideview.solve_lateral(plate, view, name=name)
    except sideview.SideViewError as exc:
        ring_error = exc
    else:
        try:
            ring = sideview.solve_centre_line(plate, ring, name=name)
        except sideview.SideViewError as exc:
            progress(f"{name} view: no painted centre line, lateral figures from the ring's centre: {exc}")
    try:
        strip = sideview.solve_strip(plate, view, name=name)
    except sideview.SideViewError as exc:
        if ring is None:
            progress(f"{name} view has no lateral calibration, so no brooms from it: "
                     f"{ring_error}; {exc}")
            return view
        return ring
    if ring is not None:
        off = sideview.strip_disagreement_m(ring, strip)
        if off <= STRIP_AGREES_M:
            return ring
        why = f"the ring's fit puts the 4 ft strip {off * 100:.0f} cm off its paint"
    else:
        why = f"the ring's sides were not read ({ring_error})"
    try:
        got = sideview.lateral_from_strip(view, strip)
    except sideview.SideViewError as exc:
        progress(f"{name} view: {why}, and the strip gives no calibration: {exc}")
        return ring or view
    progress(f"{name} view: {why}; lateral calibration from the strip instead "
             f"({got.lat_px_per_m_at_tee:.1f} px/m)")
    return got


def _side_calibration(sideviews) -> dict:
    out = {}
    for name, v in (sideviews or {}).items():
        d = {"rect": list(v.rect), "tee_row": round(v.tee_row, 2),
             "hog_row": round(v.hog_row, 2)}
        # An end camera's d is fitted; a long camera's is the constant, and
        # left out so Granite's calibration blocks read as they always have.
        d_m = getattr(v, "d_m", sideview.CAMERA_TO_FAR_TEE_M)
        if d_m != sideview.CAMERA_TO_FAR_TEE_M:
            d["d_m"] = round(d_m, 4)
        if getattr(v, "end_camera", False):
            d["end_camera"] = True
        if v.has_lateral:
            d["centre_col"] = round(v.centre_col, 2)
            d["lat_px_per_m_at_tee"] = round(v.lat_px_per_m_at_tee, 3)
            if v.centre_line is not None:
                d["centre_line"] = [round(v.centre_line[0], 3), round(v.centre_line[1], 6)]
        out[name] = d
    return out


def calibration_block(setups, sideviews) -> dict:
    """The timeline's record of how each panel and side view was calibrated."""
    return {
        **{
            name: {
                "rect": list(s.rect),
                "px_per_m": round(s.calib.px_per_m, 3),
                "center_px": [round(v, 2) for v in s.calib.center_px],
                "residual_m": (None if s.calib.residual_m is None
                               else round(s.calib.residual_m, 5)),
                "flipped": s.calib.flipped,
                **({} if s.calib.aspect == 1.0 else {"aspect": round(s.calib.aspect, 5)}),
                "hog_line": None if s.hog_line is None else s.hog_line.to_json(),
                "hog_line_error": s.hog_line_error,
                "sidelines": None if s.sidelines is None else s.sidelines.to_json(),
                "back_line": None if getattr(s, "back_line", None) is None else s.back_line.to_json(),
                "back_line_error": getattr(s, "back_line_error", None),
            }
            for name, s in setups.items()
        },
        **_side_calibration(sideviews),
    }


def _proxy_setups(setups, strip):
    """The same calibrations, with panel rects moved into proxy coordinates.

    A calibration is panel-relative -- its centre and scale describe the cropped
    panel, not the frame -- so only the crop rectangle changes.
    """
    return {
        name: profile.PanelSetup(
            rect=proxy.translate(s.rect, strip), calib=s.calib,
            # The lines are in panel pixels, so moving the panel does not move them.
            hog_line=s.hog_line, hog_line_error=s.hog_line_error,
            sidelines=s.sidelines, back_line=s.back_line, back_line_error=s.back_line_error,
            # The view's name stays; ``transform`` is left None so ``cut``
            # follows the translated rect.
            name=s.name,
        )
        for name, s in setups.items()
    }


def _no_phase(name, fraction, message=None):
    return None


# A stream that came up after an end's first rocks were thrown starts with
# stones already in the house, so the segmenter opens that end at the
# recording's first moment. Within this of it, the first end was joined late.
JOIN_S = 30.0


def follows_lost(dest_view, guards_from_long_m) -> bool:
    """Whether the camera facing the house is asked where the rocks seen at
    neither end went (`farfollow.follow_lost`). An end camera watches the
    guard zone; so does the long camera where the overheads show only the
    houses (``guards_from_long_m`` set, DFW): rocks it could follow to rest in
    play were charted hogged without it. Not Granite's long camera, whose
    overhead sees to the hog line."""
    if dest_view is None:
        return False
    return bool(getattr(dest_view, "end_camera", False)) or guards_from_long_m is not None


def joined_late(prev_end_s, start_s: float, recording_start_s: float = 0.0) -> bool:
    """Whether the recording began inside this end: it is the recording's
    first (nothing before it closed) and it opens with the recording. Its
    missing rocks were then thrown before the stream came up, and they are
    numbered first (`shots.from_deliveries`). The Tuesday Super League of
    2026-09-29 started just before its streams: every sheet's first end
    opened at 0 s showing its last 8-12 rocks."""
    return prev_end_s is None and start_s - recording_start_s <= JOIN_S


def run_up_from(prev_end_s, start_s: float, *, crossed_games: bool = False) -> float:
    """Where an end's run-up begins: the moment the previous end closed.

    The segmenter starts an end when a stone first rests in its house, read
    from a keyframe sweep and smoothed, so the boundary lands after the first
    stone has settled -- and a first rock thrown through the house leaves
    nothing for it to see at all. Game 3 end 2 opened with a red into the top
    of the house at 986, fourteen seconds before the boundary; end 3 opened
    with a yellow through the house at 1903, thirty-seven seconds before.
    Both were detected and both were discarded as belonging to the run-up.

    Between the previous end closing and this one opening, this panel holds
    nothing but this end's stones (in doubles, its two placed stones and then
    its first deliveries). The previous end was played into the other house,
    and its stones are cleared toward the hack behind it, away from here. So
    everything from that close onward is this end's, bounded by the gap that
    would have split the games. The first end of a game has no
    previous end and gets the whole gap: game 5's opening yellow ran clean
    through the house 67 s before the segmenter saw the end begin, which is
    what a through-shot does -- it leaves nothing for the segmenter to see.
    The previous game's last rock still bounds it where there is one.

    "Closed" means the previous end's last rock came to rest, not when its
    house emptied: teams throw the next end's first rock while the far house
    is still being cleared. Game 4 end 2's hogged red left the hack at 1109,
    forty seconds after end 1's last rock stopped and a minute before the
    segmenter saw end 1's house empty.

    Within a game the close is the only bound a later end needs, because the
    previous end's rocks cannot lie before its own last rest -- so reaching
    back to it can never reach into it. This used to be clamped to
    ``GAME_GAP_S`` as well, which is really a second and shorter clock:
    ``GAME_GAP_S`` measures how long *both houses stay empty* before the sheet
    counts as reset, while a turnaround is scoring, clearing, walking down and
    setting up, all of which happen with stones still on the sheet. Game
    4RrNWSeNnMU end 4 took 443.8 s over that turnaround, and the 240 s clamp
    cut its window 19 s short of its first rock -- a red centre guard at rest
    at (+0.09, +2.51), which then cost the end its rock count and inverted its
    hammer.

    ``crossed_games`` is the case where the clamp earns its keep: the first end
    of a later game anchors to the *previous game's* last rock, and between
    games the sheet is open and players slide practice rocks. There the gap
    still bounds the reach. The first end of the video has nothing to anchor
    to and gets the gap alone.
    """
    from curling_score.detect.delivery import REQUIRED_LOOKBACK_S
    from curling_score.game.segment import GAME_GAP_S

    lookback = start_s - REQUIRED_LOOKBACK_S
    if prev_end_s is None:
        floor = start_s - GAME_GAP_S
    elif crossed_games:
        floor = max(prev_end_s, start_s - GAME_GAP_S)
    else:
        floor = prev_end_s
    return max(0.0, min(lookback, floor))


def read_board(path, game, progress=log.info, *, back_to_s=None):
    """One game's wall board, or None if it could not be read. Never raises.

    By the time this runs the job has already paid for the download, the
    proxy and the activity profile, and a hosted run will have paid for some
    of the detection too. Every other way the read can fail -- no board found,
    the frame occluded, the cards contradicting each other -- already returns
    None and leaves the game without a score, which is a designed outcome. A
    decode or geometry exception is no different in kind, so it degrades the
    same way instead of throwing the whole job away. Logged with its
    traceback, because "the board was not read" and "OpenCV fell over" want
    different responses from whoever reads the logs.
    """
    try:
        return sb.read_game_board(path, game.start_s, game.end_s, game.ends[-1].number,
                                  back_to_s=back_to_s)
    except Exception:
        log.exception("game %s: the wall scoreboard pass failed", game.index + 1)
        progress(f"  game {game.index + 1}: board read failed, see the log")
        return None


def resolve_format(game_format: str | None, title: str | None):
    """The format to analyse as: the one asked for, else what the title says."""
    return format_mod.by_name(game_format or source.format_from_title(title))


@dataclass
class EndContext:
    """What building one end needs that stays the same for the whole video.

    ``path`` is the full-resolution original, which the side views are decoded
    from. ``read_path`` is what the overhead detection reads -- the strip proxy
    for a recording, the recording itself for a live stream -- and
    ``read_setups`` are the panels in its coordinates. Both are a ``Feed``
    (``feeds.as_feed``; a bare path still works wherever it is read), so a
    recording's ``read_path`` has its top and bottom views on the proxy and
    the rest on the original. ``use_cache`` is off for
    a file still being written: the detection cache keys on the file's size, so
    a growing file would never hit it and would store truncated spans.
    """

    path: object
    read_path: object
    read_setups: dict
    sideviews: dict | None
    detector: object
    broom_model: object
    line_model: object
    fmt: format_mod.GameFormat
    use_cache: bool = True
    shot_fps: float = SHOT_FPS
    progress: object = log.info
    # Decode the end's window once for both panels (sequence.detect_spans)
    # rather than once each: for a live recording, read at full resolution
    # with no proxy and no cache, the decode is most of an end's cost.
    one_pass: bool = False
    # Where the recording (or the window analysed) begins, for `joined_late`,
    # and how far it was followed, for whether a game's last end was the
    # feed stopping rather than a concession (`finish_game`).
    recording_start_s: float = 0.0
    recording_end_s: float | None = None
    # The panels in `path`'s own coordinates, for where a false-positive box
    # sits in the original frame. None when `read_setups` already are, as for
    # a live recording; a VOD reads a strip proxy, so `analyze` fills it.
    frame_setups: dict | None = None
    # The hand model, which reads where the thrower let go along the line's
    # delivery path (`load_release_model`); None reads no releases.
    release_model: object = None
    # What reads each end's receiving panel, `end.house` (overhead-4,
    # `load_house_detector`); `detector` reads the thrower's. None reads both
    # with `detector`.
    house_detector: object = None
    # A club whose overheads show only the houses: the long camera behind the
    # thrower times the far hog line, and places guards beyond this far in
    # front of the tee (clubs.Club.far_hog_from_long, guards_from_long_m).
    far_hog_from_long: bool = False
    guards_from_long_m: float | None = None
    # A live end that has not settled yet (`live.session`, early ends): built
    # only if every rock of it was seen arriving, and given up, as
    # ``(None, None)``, before the side views are read if not.
    whole_only: bool = False


@dataclass
class BoardRead:
    """One game's wall board, and the block a timeline carries for it."""

    got: sb.GameBoard
    scores: sb.BoardScores
    block: dict


def _side_rects(panels, club, w, h):
    if club.side_views is not None:
        return dict(club.side_views)
    rects = sideview.locate(panels, width=w, height=h)
    if club.side_rows is not None:
        y0, y1 = club.side_rows
        rects = {n: (x, y0, rw, y1 - y0) for n, (x, _y, rw, _h) in rects.items()}
    return rects


def _end_views(calib_frames, panels, club, progress, cameras=None, end_camera=True):
    """A club whose side cameras each look back at their own house: one
    `SideView` per house, named for the role the long cameras' names carry --
    ``hogtime.CAMERA_FOR[house]``, the camera that sees that house's tee and
    hog line -- so every consumer reads it as it reads Granite's. With
    ``end_camera`` False, ``cameras`` are long cameras fitted the same way."""
    from curling_score.game import hogtime

    h, w = calib_frames[0].shape[:2]
    plate = np.median(np.stack([f.astype("float32") for f in calib_frames]), axis=0).astype("uint8")
    kind = "end" if end_camera else "long"
    try:
        rects = _side_rects(panels, club, w, h)
        views = {}
        for house, (side, paint) in (cameras or club.end_cameras).items():
            fit = endcam.solve(plate, rects[side], paint, name=f"{side} ({house} house)",
                               end_camera=end_camera)
            progress(f"{side} {kind} camera, {house} house: tee row {fit.view.tee_row:.1f}, hog row "
                     f"{fit.view.hog_row:.1f}, d {fit.view.d_m:.2f} m, ring {fit.ring_residual_m * 100:.1f} cm, "
                     f"centre line on {fit.centre_rows} rows")
            views[hogtime.CAMERA_FOR[house]] = fit.view
        if club.logo_rows and not end_camera:
            views = _tie_on_logo(plate, views, rects, cameras, club.logo_rows, progress)
        return views
    except sideview.SideViewError as exc:
        progress(f"{kind} cameras unusable, so this video has no splits: {exc}")
        return None


def _tie_on_logo(plate, views, rects, cameras, logo_rows, progress):
    """The two long cameras refitted together on a logo both see; the fits
    as they were if it cannot be read or the tie does not close."""
    from curling_score.game import hogtime
    from curling_score.geometry import logotie

    side_of = {hogtime.CAMERA_FOR[house]: side for house, (side, _paint) in cameras.items()}
    paint_of = {hogtime.CAMERA_FOR[house]: paint for house, (_side, paint) in cameras.items()}
    names = sorted(views)
    try:
        cams = []
        for name in names:
            x0, y0, w, h = rects[side_of[name]]
            img = np.ascontiguousarray(plate[y0:y0 + h, x0:x0 + w])
            outer, inner = endcam.ring_edges(img, paint_of[name])
            cams.append(logotie.Camera(
                view=views[name], ring_pts=np.vstack([outer, inner]),
                ring_radii=np.r_[np.full(len(outer), C.R_12FT_M),
                                 np.full(len(inner), paint_of[name].inner_radius_m)],
                outline=logotie.logo_outline(img, logo_rows[side_of[name]])))
        got = logotie.tie(*cams)
    except sideview.SideViewError as exc:
        progress(f"long cameras not tied on the logo: {exc}")
        return views
    if not got.logo_after_m <= logotie.MAX_LOGO_RESIDUAL_M:
        progress(f"long cameras not tied: the logo still {got.logo_after_m * 100:.1f} cm apart")
        return views
    for name, v in zip(names, got.views):
        progress(f"{name} long camera tied on the logo: d {views[name].d_m:.2f} -> {v.d_m:.2f} m, "
                 f"lateral {views[name].lat_px_per_m_at_tee:.1f} -> {v.lat_px_per_m_at_tee:.1f} px/m at the tee")
    progress(f"logo outlines {got.logo_before_m * 100:.1f} -> {got.logo_after_m * 100:.1f} cm apart; rings "
             + ", ".join(f"{r * 100:.1f} cm" for r in got.ring_m))
    return dict(zip(names, got.views))


def calibrate_from(calib_frames, *, skip_longview: bool, progress=log.info,
                   panels=None, side_rects=None, club: clubs.Club = clubs.GRANITE):
    """Panels, their calibrations and the side views, from a few keyframes.

    Returns ``(panels, setups, sideviews)``; ``sideviews`` is None when they
    were skipped or could not be read, which costs the splits and nothing else.
    ``panels`` (a ``PanelLayout``) and ``side_rects`` say where they are,
    where that is known (frames composed from a sheet's cameras,
    ``feeds/cameras.py``); otherwise they are looked for.
    """
    if panels is None:
        panels = club.panel_layout or layout.detect_panels(calib_frames)
    setups = profile.calibrate_panels(calib_frames, panels, club)
    for name, setup in setups.items():
        residual = setup.calib.residual_m
        progress(
            f"{name} panel {setup.rect} {setup.calib.px_per_m:.1f} px/m "
            + ("(no 4-foot ring to check by)" if residual is None
               else f"(residual {residual * 100:.2f} cm)")
        )
        back = setup.back_line
        progress(f"{name} panel back line: {back.columns} columns ({back.scatter_px:.2f} px)"
                 if back is not None else f"{name} panel back line: none; {setup.back_line_error}")
        sides = setup.sidelines
        if sides is None:
            continue
        progress(f"{name} panel sidelines: " + ", ".join(
            f"{side} {line.support} rows ({line.scatter_px:.2f} px)" if line is not None
            else f"{side} none"
            for side, line in (("left", sides.left), ("right", sides.right)))
            + "".join(f"; {why}" for why in sides.missing))
    # The two wide side views. They watch the far end's hog line, which the
    # overhead panel loses on about 40% of throws, and they are read straight
    # from the original -- like the scoreboard, and for the same reason.
    sideviews = None
    if not skip_longview and club.end_cameras:
        sideviews = _end_views(calib_frames, panels, club, progress)
    elif not skip_longview and club.long_cameras:
        sideviews = _end_views(calib_frames, panels, club, progress, club.long_cameras, end_camera=False)
    elif not skip_longview:
        h, w = calib_frames[0].shape[:2]
        plate = np.median(
            np.stack([f.astype("float32") for f in calib_frames]), axis=0)
        try:
            rects = side_rects or sideview.locate(panels, width=w, height=h)
            sideviews = {n: sideview.solve(plate, r, name=n)
                         for n, r in rects.items()}
            sideviews = {n: _with_lateral(plate, v, n, progress)
                         for n, v in sideviews.items()}
        except sideview.SideViewError as exc:
            progress(f"side views unusable, so this video has no splits: {exc}")
    return panels, setups, sideviews


def load_models(weights, imgsz: int, device, *, skip_longview: bool,
                skip_line: bool, progress=log.info):
    """The overhead detector, the broom model and the line model: ``(detector,
    broom_model, line_model)``. The broom and line models are None where they
    are not wanted or not there; the overhead detector never is -- without
    ``weights`` this raises (`weights.require`), before any decoding."""
    detector = _overhead_detector(weights_mod.require(weights), imgsz, device)
    progress(f"detecting with {weights} at imgsz={imgsz}")
    # The skip's target broom, read in the camera that sees the destination
    # house. None without a model -- no brooms, the same timeline otherwise.
    broom_model = None if skip_longview else broommodel.default_model()
    if broom_model is not None:
        progress(f"finding target brooms with {weights_mod.broom_path()}")
    # The rock's thrown line against the broom: the side model again, which
    # hogtime has already loaded (`sidemodel._load` is cached). No broom
    # model means no brooms, so there is nothing for a line to be measured
    # against either.
    line_model = (None if (skip_longview or skip_line or broom_model is None)
                  else sidemodel.default_model())
    # The rock's spin: the handle-point model on the line model's boxes, so it
    # comes with the line (and, through it, with the broom model). Loaded here,
    # not on the first end, so a pinned file that is missing or will not load
    # stops the job before any detection runs; `spintime` takes it from the
    # same cache.
    if line_model is not None and spinmodel.default_model() is not None:
        progress(f"reading spin with {weights_mod.spin_path()}")
    return detector, broom_model, line_model


def _overhead_detector(weights, imgsz: int, device):
    from curling_score.detect import yolo

    detector = yolo.YoloDetector(weights, conf=0.30, device=device, imgsz=imgsz)
    detector.model.overrides["half"] = True
    return detector


def load_house_detector(detector, weights, house_weights, imgsz: int, device,
                        progress=log.info):
    """What reads each end's receiving panel beside ``detector``, which was
    loaded from ``weights``: ``detector`` itself when ``house_weights`` is None
    or the same file -- one model in memory, and the detection cache's keys
    as they were -- else a second model, loaded as the first was."""
    if house_weights is None or weights_mod.same_file(house_weights, weights):
        return detector
    house = _overhead_detector(house_weights, imgsz, device)
    progress(f"reading the receiving panel with {house_weights} at imgsz={imgsz}")
    return house


def load_release_model(line_model, progress=log.info):
    """The hand model, or None: without a line there is no delivery path to
    read the release along, and without weights there is no model. Loaded with
    the others, before any detection runs, so a pinned file that is missing or
    will not load stops the job at its start."""
    if line_model is None:
        return None
    model = releasemodel.default_model()
    if model is not None:
        progress(f"reading releases with {weights_mod.release_path()}")
    return model


def board_block(got) -> BoardRead:
    """A board read as the timeline carries it: every card, and the scores."""
    scores = got.scores
    return BoardRead(got=got, scores=scores, block={
        "read_at_s": round(got.read_at_s, 2),
        "reads": got.reads,
        "unread_ends": list(scores.unread_ends),
        "final": scores.final,
        # Each team's starting score off an "H" card (zeros without one);
        # already inside "final", and where the running score starts.
        "handicap": dict(scores.handicap),
        "cards": {
            color: [
                {"slot": c.slot, "end": c.end,
                 "confidence": round(c.confidence, 4)}
                for c in getattr(got.board, color)
            ]
            for color in sb.COLORS
        },
        "per_end": {str(k): v for k, v in sorted(scores.per_end.items())},
    })


def board_for_game(path, game, progress=log.info, *,
                   back_to_s=None) -> BoardRead | None:
    """One game's wall board from the original, or None. Never raises.
    ``path`` is a path or a ``Feed``; the frames are the ``board`` view's."""
    progress(f"  game {game.index + 1}: reading the wall scoreboard...")
    got = read_board(path, game, progress=progress, back_to_s=back_to_s)
    if got is None:
        progress(f"  game {game.index + 1}: board not read")
        return None
    board = board_block(got)
    scores = board.scores
    progress(
        f"  game {game.index + 1}: board says {scores.final} "
        f"in {got.reads} read(s)"
        + (f", {got.filled} card(s) from earlier reads" if got.filled else "")
        + (f", ends {list(scores.unread_ends)} not posted"
           if scores.unread_ends else "")
    )
    return board


def recording_board_reader(path, progress=log.info):
    """``read_board`` for a recording's `build_games`: each game's board, read
    once, walking back as far as its first end's end when the late reads all
    fail (`sb.read_game_board`). A live stream reads it after every end
    instead, and keeps the newest read that worked."""
    return lambda game: board_for_game(path, game, progress=progress,
                                       back_to_s=game.ends[0].end_s)


class StageClock:
    """Seconds an end spends in each stage, for the log line a live lane's
    budget is read from. ``mark(name)`` charges the time since the previous
    mark to ``name``; stages marked more than once add up."""

    ORDER = ("detect", "rules", "follow", "lost", "hog", "side", "brooms",
             "lines", "release", "aim", "spin")

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.started = self._last = clock()
        self.seconds = {}

    def mark(self, name):
        now = self.clock()
        self.seconds[name] = self.seconds.get(name, 0.0) + now - self._last
        self._last = now

    def line(self) -> str:
        names = [n for n in self.ORDER if n in self.seconds]
        names += sorted(n for n in self.seconds if n not in self.ORDER)
        parts = ", ".join(f"{n} {self.seconds[n]:.1f}" for n in names)
        return f"{parts} s (total {self._last - self.started:.1f} s)"


def build_one_end(ctx: EndContext, game, end, prev_end_s, board_score):
    """One end, from detection to the timeline's record of it.

    Returns ``(built, closed_s)``: the end's timeline dict, and when its last
    rock came to rest, which is where the next end's run-up begins. Nothing
    else carries from one end to the next. ``(None, None)`` under
    ``ctx.whole_only`` when not every rock was seen arriving.
    """
    rec = fp_record.active()
    if rec is not None:
        rec.begin_end()
    fmt, progress = ctx.fmt, ctx.progress
    path, read_path, read_setups = ctx.path, ctx.read_path, ctx.read_setups
    sideviews = ctx.sideviews
    setup = read_setups[end.house]
    progress(f"  game {game.index + 1} end {end.number} ({end.house})...")
    stages = StageClock()
    from_s = run_up_from(prev_end_s, end.start_s,
                         crossed_games=end is game.ends[0])
    far = read_setups[OTHER_HOUSE[end.house]]
    # The receiving panel reads with its own model; the thrower's with the
    # stone model (`EndContext.house_detector`).
    house_detector = ctx.detector if ctx.house_detector is None else ctx.house_detector
    if ctx.one_pass:
        from curling_score.detect.delivery import REQUIRED_LOOKBACK_S

        # The spans detect_end and the far panel's detect_span would read.
        near_from = max(0.0, min(end.start_s - REQUIRED_LOOKBACK_S, from_s))
        seq, far_seq = sequence.detect_spans(
            read_path, [(setup, near_from, ctx.shot_fps, house_detector),
                        (far, from_s, release.RELEASE_FPS)], end.end_s, ctx.detector)
    else:
        seq = sequence.detect_end(read_path, setup, end, ctx.shot_fps,
                                  house_detector, use_cache=ctx.use_cache,
                                  from_s=from_s)
    stages.mark("detect")
    # The tracking keeps same-colour stones a stone's width apart; the house
    # read takes the detector's frames, where two touching stones both show.
    house_seq = seq
    seq = rocks.separated(seq)
    if ctx.one_pass:
        far_seq = rocks.separated(far_seq)
    # Anything thrown since the previous end closed is this end's;
    # anything earlier on this panel is not.
    deliveries = [
        d for d in delivery.find_deliveries(
            seq, view_x_limit_m=setup.view_x_limit_m,
            view_y_min_m=setup.view_y_min_m,
        )
        if d.t_enter >= from_s
    ]
    # Doubles: every delivery of the end comes after its placement is
    # complete, so find that moment before anything is counted.
    placed = (placement.find(seq, from_s, end.end_s)
              if fmt.placed_per_team else None)
    deliveries, before_placement = placement.exclude(deliveries, placed)
    # The first pass has to be strict or sweepers count as stones. Once
    # it is in hand the rules say where the gaps are and what colour
    # belongs in them, so a second look can be far more permissive
    # without letting phantoms in everywhere else.
    gap_from = (end.start_s if placed is None
                else max(end.start_s, placed.t_s + placement.SETTLE_S))
    gaps = secondpass.gaps_to_search(
        deliveries, gap_from, end.end_s,
        per_end=fmt.delivered_per_end, per_team=fmt.delivered_per_team)
    recovered, recovered_early = placement.exclude(
        secondpass.search(seq, gaps, deliveries), placed)
    if recovered:
        deliveries = sorted(
            deliveries + recovered, key=lambda d: d.t_enter
        )
    # The other panel is the thrower's house, and every delivery
    # crosses it on the way out. A throw seen there with no arrival
    # here is a hogged rock -- the one kind of miss this house can
    # never show, and it puts every later thrower off by one. Paired
    # only now, after the second pass: an arrival the gap search
    # recovers is still an arrival, and a release standing in for it
    # would have hidden the very gap that finds it.
    stages.mark("rules")
    if not ctx.one_pass:
        far_seq = rocks.separated(sequence.detect_span(
            read_path, far, from_s, end.end_s,
            release.RELEASE_FPS, ctx.detector, use_cache=ctx.use_cache))
        stages.mark("detect")
    since = from_s if placed is None else max(from_s, placed.t_s)
    arrivals = deliveries
    releases, thrown_by, unaccounted = release.find_and_pair(
        far_seq, far.view_y_min_m, arrivals, seq,
        since=since,
        view_x_limit_m=far.view_x_limit_m,
    )
    # What the overhead could not place -- a guard frozen to another in its
    # last strip, a throw that ran through the house -- and the hogs it
    # mistook for arrivals, pushed down the sheet: the long camera facing this
    # house followed each to where it stopped. Without that camera, the
    # overhead's timing alone (`farfollow.entry_track`).
    dest_view = sideviews[hogtime.CAMERA_FOR[end.house]] if sideviews is not None else None
    stages.mark("rules")
    matched = thrown_by
    arrivals, thrown_by, unaccounted, n_followed = farfollow.place(
        unaccounted, thrown_by, arrivals, seq,
        follow_fn=lambda color, t: farfollow.follow(path, dest_view, color, t),
        camera_sees_house=getattr(dest_view, "end_camera", False))
    # A hog taken back from the arrival it was matched to keeps the match's
    # standing in the fit (`fit.paired_ids`).
    taken_back = farfollow.taken_back(unaccounted, matched)
    stages.mark("follow")
    if n_followed:
        progress(f"    end {end.number}: {n_followed} throw(s) the overhead could not "
                 f"place, placed from the long camera")

    def by_the_rules(unaccounted):
        cands = (sorted(arrivals + unaccounted, key=lambda d: d.t_enter)
                 if unaccounted else arrivals)
        # An end holds its format's deliveries thrown strictly in turn, so
        # a longer or doubled candidate list is provably wrong. Without
        # this an over-counted end does not merely score badly, it cannot
        # be built at all: the last shot has no thrower.
        # Stones moved while the house is cleared after the last shot
        # look like deliveries in every way but one: nothing released them.
        return cands, fit.fit_end(fit.drop_clearing(
            cands, seq, fit.released_ids(thrown_by, unaccounted),
            per_end=fmt.delivered_per_end),
            paired=fit.paired_ids(thrown_by, taken_back),
            per_end=fmt.delivered_per_end, per_team=fmt.delivered_per_team)

    deliveries, kept = by_the_rules(unaccounted)
    if ctx.whole_only:
        # A release with no arrival does not count here -- it may be a hogged
        # rock, or no rock at all with the last one still to come -- unless
        # the rock itself was followed to where it stopped or ran through.
        not_arrived = {id(d) for d in unaccounted
                       if d.reason not in (release.REASON_REST, release.REASON_THROUGH)}
        n_arrived = sum(id(d) not in not_arrived for d in kept)
        if n_arrived < fmt.delivered_per_end or (
                fmt.placed_per_team and (placed is None or not placed.complete)):
            stages.mark("rules")
            progress(f"    end {end.number}: {n_arrived}/{fmt.delivered_per_end} rocks seen "
                     f"arriving, not posted early ({stages.line()})")
            return None, None
    # A rock seen at neither end: a hogged rock whose thrower also hid its
    # release from above leaves this end one short and nothing to say where,
    # and the blank then goes last -- which, for a missed rock 1, names every
    # thrower after it wrongly and hands the hammer to the other team. The
    # long camera facing the thrower still sees it slide out of the hack.
    lost = []
    short = fmt.delivered_per_end - len(kept)
    if sideviews is not None and 0 < short <= shots_mod.MAX_FILL:
        stages.mark("rules")
        lost = sidereleases.lost_rocks(
            path, sideviews[hogtime.CAMERA_FOR[OTHER_HOUSE[end.house]]],
            kept=kept, releases=releases, thrown_by=thrown_by, arrivals=arrivals,
            house_frames=seq, t0=since, t1=end.end_s)
        stages.mark("lost")
        if lost:
            progress(f"    end {end.number}: {len(lost)} rock(s) the overhead saw at "
                     f"neither end, from the long camera")
            # An end camera sees a guard the house-only overhead never could,
            # and so does a long camera where the overhead shows only the
            # houses (DFW): there every guard short of the house is lost.
            if follows_lost(dest_view, ctx.guards_from_long_m):
                lost, n_placed = farfollow.follow_lost(
                    lost, lambda color, t: farfollow.follow(path, dest_view, color, t))
                if n_placed:
                    progress(f"    end {end.number}: {n_placed} of them placed from the camera "
                             f"facing the house")
            unaccounted = unaccounted + lost
            deliveries, kept = by_the_rules(unaccounted)
    # Audit what detection actually offered, before the rules trim
    # it -- that is the honest measure of how well detection did.
    audit = endcheck.check(deliveries, per_end=fmt.delivered_per_end,
                           per_team=fmt.delivered_per_team)
    dropped = len(deliveries) - len(kept)
    if rec is not None:
        try:
            _record_quiet(rec, seq, kept)
        except Exception:
            # Collecting frames for labelling must never cost the job its end.
            log.exception("fpframes: quiet-span check failed")
    # The arrangement as it stood when rock 1 was on its way: a power
    # play set up in two steps shows its final shape here.
    if placed is not None and kept:
        placed = placement.read_before(seq, placed, kept[0].t_enter)
    # The next end's run-up begins when this end's last rock stopped.
    closed_s = min(end.end_s, kept[-1].t_rest) if kept else end.end_s
    late = joined_late(prev_end_s, end.start_s, ctx.recording_start_s)
    held: list = []
    shots = shots_mod.from_deliveries(
        kept, seq, house_frames=house_seq, thrown_by={id(d): r for r, d in thrown_by.items()},
        fmt=fmt,
        before=placed.seed if placed is not None else (),
        base=placement.fill_base(placed, fmt),
        joined_late=late, held=held)
    if held:
        progress(f"    end {end.number}: {len(held)} stone(s) held under a player: "
                 + ", ".join(f"rock {h['shot']} {h['color']}" for h in held))
    lead_missed = 0
    if late:
        while lead_missed < len(shots) and shots[lead_missed].missing:
            lead_missed += 1
        if lead_missed:
            progress(f"    end {end.number}: the recording joined it late -- "
                     f"its first {lead_missed} rock(s) were thrown before it began")
    # Only now that the rules have settled which rocks exist: the
    # clock wants a tee crossing for each of them, which is a far
    # weaker thing to ask of the same footage than a release was, and
    # cannot reach back into the shot list.
    thinking.time_shots(shots, far_seq, far.view_y_min_m)
    stages.mark("rules")
    if sideviews is not None:
        hog_view = sideviews[hogtime.CAMERA_FOR[OTHER_HOUSE[end.house]]]
        # Each pass decodes its next rock's window while it reads this one's.
        with longview.reading_ahead() as ahead:
            # The release read decodes nothing of its own: a strip of the lane
            # is kept from every 30 fps decode of hogtime's camera until the
            # lines are done. Made before hogtime, from the shots the rules
            # settled, and pointed again at the releases once the long camera
            # has filled in the ones the overhead lost.
            keeper = releasetime.keeper_for(shots, hog_view, ctx.release_model)
            try:
                with longview.keeping(keeper):
                    hogtime.time_hog_crossings(
                        shots, path, sideviews[hogtime.CAMERA_FOR[OTHER_HOUSE[end.house]]])
                    stages.mark("hog")
                    # The releases the throwing panel lost -- a thrower whose body hides
                    # the stone from above -- from hogtime's camera, which faces the
                    # delivery. Before the brooms and lines: both read what it gives.
                    n_side = sidereleases.time_side_releases(
                        shots, path, sideviews[hogtime.CAMERA_FOR[OTHER_HOUSE[end.house]]])
                    stages.mark("side")
                    if n_side:
                        progress(f"    end {end.number}: {n_side} release(s) from the long camera")
                    # Such a rock was kept for hogtime's window, which hangs off
                    # its arrival; its delivery read decodes past it.
                    releasetime.follow_releases(keeper, shots)
                    # The skip's target broom, from the camera that sees the
                    # destination house -- the OTHER camera from hogtime's.
                    broomtime.time_target_brooms(
                        shots, path, sideviews[hogtime.CAMERA_FOR[end.house]],
                        model=ctx.broom_model)
                    stages.mark("brooms")
                    # Where the rock's thrown line passed the skip's broom -- the
                    # hog-crossing camera for the line, the destination camera for
                    # where it went. Needs hogtime's crossing and broomtime's broom.
                    # In doubles, a rock nobody held a broom for is measured too.
                    # Timed: the delivery's read costs the live lane most of what this adds.
                    t_lines = time.monotonic()
                    n_lines = linetime.time_lines(
                        shots, path, sideviews[hogtime.CAMERA_FOR[OTHER_HOUSE[end.house]]],
                        sideviews[hogtime.CAMERA_FOR[end.house]], model=ctx.line_model,
                        without_broom=fmt.line_without_broom)
                    progress(f"    end {end.number}: lines {n_lines}/{len(shots)} "
                             f"in {time.monotonic() - t_lines:.1f} s")
                    stages.mark("lines")
                # Where the thrower's hand let go, along each line's delivery
                # path, from the strips kept above. Timed with what it held, for
                # the live lane's budget and a worker's memory. Attach-only:
                # whatever fails here costs the end its releases, nothing more.
                if keeper is not None:
                    try:
                        t_release = time.monotonic()
                        n_release = releasetime.time_releases(shots, keeper, hog_view,
                                                              model=ctx.release_model)
                        progress(f"    end {end.number}: release {n_release}/{len(shots)} "
                                 f"in {time.monotonic() - t_release:.1f} s "
                                 f"({keeper.nbytes / 1e6:.0f} MB kept)")
                    except Exception:  # noqa: BLE001
                        log.exception("end %s: the release read failed; no releases",
                                      end.number)
                    stages.mark("release")
                    # Where the slide was aimed and where the release sent the
                    # rock: two more lines, read from the release point on.
                    n_aim = aimlines.attach_aim_lines(shots)
                    progress(f"    end {end.number}: aim lines {n_aim}/{len(shots)}")
                    stages.mark("aim")
            finally:
                # ~20 MB a rock: let it go before the next end, whatever happened.
                if keeper is not None:
                    keeper.clear()
            # How fast the thrower set the rock turning: hogtime's camera again,
            # its own 10 fps read from just past the hog line. Needs hogtime's
            # crossing to start from; timed, for the live lane's budget.
            t_spin = time.monotonic()
            n_spin = spintime.time_spins(
                shots, path, sideviews[hogtime.CAMERA_FOR[OTHER_HOUSE[end.house]]],
                model=ctx.line_model)
            progress(f"    end {end.number}: spin {n_spin}/{len(shots)} "
                     f"in {time.monotonic() - t_spin:.1f} s")
            stages.mark("spin")
            progress(f"    end {end.number}: side views {ahead.summary()}")
    # Stage 3, the destination hog line, from that panel's painted line.
    # In this block ``setup`` is the destination panel and ``far`` is
    # the THROWING panel -- far from the house being played to.
    fartime.time_far_crossings(shots, near_line=far.hog_line,
                               far_line=setup.hog_line)
    # A house-only panel has no line: an end camera above the destination's
    # hog line sees the stone come in over it instead.
    if sideviews is not None:
        n_far = fartime.time_far_crossings_from_end_camera(
            shots, path, sideviews[hogtime.CAMERA_FOR[end.house]])
        stages.mark("far")
        if n_far:
            progress(f"    end {end.number}: far hog line {n_far}/{len(shots)} from the end camera")
        if ctx.far_hog_from_long:
            n_long = fartime.time_far_crossings_from_long_camera(
                shots, path, sideviews[hogtime.CAMERA_FOR[end.house]])
            stages.mark("far")
            progress(f"    end {end.number}: far hog line {n_long}/{len(shots)} from the long camera")
    built = timeline.build_end(
        end.number, end.house, end.start_s, end.end_s, shots,
        board_score=board_score,
        fmt=fmt,
        placement=placed,
    )
    if sideviews is not None and ctx.guards_from_long_m is not None:
        view = sideviews[hogtime.CAMERA_FOR[end.house]]
        n_guards = longguards.add(built, view, longguards.stones_reader(path, view),
                                  ctx.guards_from_long_m)
        progress(f"    end {end.number}: {n_guards} stone(s) placed from the long camera "
                 f"beyond the overhead's view")
    if built.get("placement") is not None:
        built["placement"]["candidates_dropped"] = (
            len(before_placement) + len(recovered_early))
    if lead_missed:
        # How many rocks the recording missed at this end's start: numbered
        # first, and not counted by `timeline.reads_short` past MAX_FILL.
        built["joined_late"] = lead_missed
    built["deliveries_seen"] = len(deliveries)
    built["releases_seen"] = len(releases)
    built["releases_unaccounted"] = len(unaccounted)
    # The rocks the chart calls hogged: not every release the far house missed
    # (a far hog crossing, or the long camera, can say it was not).
    built["hogged"] = sum(1 for s in built.get("shots") or [] if s.get("shot_type") == "hogged")
    built["lost_rocks_found"] = len(lost)
    built["deliveries_recovered"] = len(recovered)
    built["deliveries_dropped"] = dropped
    built["thrown"] = audit.thrown
    built["complete"] = audit.complete
    built["problems"] = audit.problems
    if fmt.placed_per_team and (placed is None or not placed.complete):
        # Say so when the placement stage had to fall back: the hammer
        # then comes from rock 1, or rock 1's fill base is one short.
        built["problems"] = list(audit.problems) + [
            "no placement found; hammer read from the first rock"
            if placed is None else "the placement's guard was not seen"]
    built["missed_after"] = audit.missed_after
    built["detection_confidence"] = round(audit.confidence, 3)
    p = built.get("placement")
    placed_note = "" if not fmt.placed_per_team else (
        "no placement, " if not p else
        f"placement {p['hammer']}"
        + (f" power play {p['power_play']}" if p["power_play"] else "") + ", ")
    n_before = (p or {}).get("candidates_dropped", 0)
    stages.mark("rules")
    progress(f"    end {end.number}: stages {stages.line()}")
    progress(
        f"    {len(kept)}/{fmt.delivered_per_end} deliveries "
        f"(R{audit.thrown['red']} Y{audit.thrown['yellow']} offered"
        f"{f', +{len(recovered)} recovered' if recovered else ''}"
        f"{f', -{dropped} against the rules' if dropped else ''}"
        f"{f', -{n_before} before placement' if n_before else ''}), "
        + placed_note
        + (f"board says {built['score']}" if built["score"] is not None
           else f"board silent, detected {built['detected_score']}")
    )
    if rec is not None:
        try:
            # The boxes are in the panel's own pixels; the rect is the panel's
            # place in the original frame, which a proxy read does not share.
            rec.close_end(
                # Whole frames: the file the board view is in (the composite).
                game=game.index, end=end.number, house=end.house,
                video=as_feed(path).path_for("board"),
                near_rect=(ctx.frame_setups or read_setups)[end.house].rect,
                near_seq=seq,
                cameras={tuple(v.rect): n for n, v in (sideviews or {}).items()})
        except Exception:
            # Building its arguments is outside close_end's own guard.
            log.exception("fpframes: closing the end failed")
    return built, closed_s


def _record_quiet(rec, seq, kept) -> None:
    """Note the overhead boxes that sit between two kept rocks and are not stones.

    With every stone at rest nothing on the sheet moves but people, so
    `settled_only` keeps the stones and what it drops is a box that should
    not have been drawn. Only a hook: nothing here changes what is built.
    """
    import curling_score.train.dataset as DS

    for a, b in zip(kept, kept[1:]):
        lo, hi = a.t_rest + DS.QUIET_MARGIN_S, b.t_enter - DS.QUIET_MARGIN_S
        if hi - lo < DS.MIN_QUIET_S:
            continue
        settled = DS.settled_only(seq, lo, hi)
        if not settled:
            continue
        keep = {id(d) for _t, dets in settled for d in dets}
        strays = [(t, [d for d in dets if id(d) not in keep])
                  for t, dets in seq if lo <= t <= hi]
        for tr in delivery._build_tracks(strays):
            rec.overhead_track("ovh.quiet", tr, quiet=[round(lo, 2), round(hi, 2)])


# A game whose recording ran on this long past its last end finished there:
# shorter, and the end may be the feed dying (Kozai Draw 5, 16:01), not a
# concession.
CONCEDE_MIN_AFTER_S = 120.0


def score_before_last(game, out_ends, scores) -> dict | None:
    """The score going into a game's last end: the board's where it posted
    every end before it, else what the detector made of them -- either way
    from the board's handicap, the start an "H" card gives a team."""
    last = out_ends[-1]["number"]
    per_end = {} if scores is None else scores.per_end
    hc = timeline.board_handicap({"handicap": getattr(scores, "handicap", None)}) or {}
    if all(per_end.get(n) is not None for n in range(1, last)):
        return {c: hc.get(c, 0) + sum(per_end[n].get(c, 0) for n in range(1, last))
                for c in rules.COLORS}
    if out_ends[0]["number"] != 1:
        return None
    return {c: hc.get(c, 0) + sum((e.get("detected_score") or {}).get(c, 0)
                                  for e in out_ends[:-1])
            for c in rules.COLORS}


def finish_game(game, out_ends, board: BoardRead | None, fmt,
                progress=log.info, *, recorded_s=None) -> dict:
    """A game's timeline dict from its built ends and its board, if read.

    A finished game -- ``closed``, and recorded ``CONCEDE_MIN_AFTER_S`` past
    its end (``recorded_s``) -- whose last end stopped short may have been
    conceded (`timeline.concede`). Before that, an end whose missing rocks the
    filler put in a pause too short for them, followed by a changeover long
    enough, has them moved after its last rock seen (`timeline.tail_room`)."""
    scores = board.scores if board is not None else None
    board_block_ = board.block if board is not None else None
    for n in timeline.tail_room(out_ends, fmt):
        end = next(e for e in out_ends if e["number"] == n)
        progress(f"  game {game.index + 1} end {n}: {end['moved_to_tail']} rock(s) "
                 "thrown after its last one seen -- the next end began that much late")
    if (game.closed and out_ends and recorded_s is not None
            and recorded_s - game.end_s >= CONCEDE_MIN_AFTER_S
            and timeline.concede(out_ends[-1], score_before_last(game, out_ends, scores), fmt)):
        progress(f"  game {game.index + 1}: conceded after rock "
                 f"{out_ends[-1]['conceded_after']} of its last end")
    # The scores on the ends were attached by *detected* end number, which is
    # the board's real end number only when nothing but the game was
    # detected. Now that the ends are built we can see the practice
    # signature -- a leading end short of sixteen rocks -- and ask whether
    # the board accounted for every block we found. Doubtful means the
    # scores come back off the ends: a chart that says the board could not
    # be placed is honest, and one end out of step is not. The block keeps
    # "per_end", so a start time typed later puts them back (trim_to_start).
    if board_block_ is not None and not timeline.settle_board_scores(
            out_ends, board_block_, board.got.board.highest_end(), fmt=fmt):
        progress(f"  game {game.index + 1}: board scores withheld -- "
                 "leading practice, and the board is short of the ends")
        scores = None
    out_game = timeline.build_game(
        game.index, game.start_s, game.end_s, out_ends, board=scores,
        fmt=fmt, handicap=timeline.board_handicap(board_block_),
    )
    # The board's word against the detector's, which is the only thing
    # that can tell a misread board from a correct one. None while the
    # board left an end unread: there is nothing to compare.
    out_game["scoreboard"] = board_block_
    if board_block_ is not None:
        final = board_block_.get("final")
        agrees = timeline.board_agrees(final, out_game["detected"]["final"],
                                       timeline.board_handicap(board_block_))
        out_game["scoreboard"]["agrees_with_detection"] = agrees
        for end in out_game["ends"]:
            end["scoreboard_agrees"] = agrees
    return out_game


def played(game, out_ends):
    """The game without the ends at its tail in which nothing was thrown
    (:func:`timeline.nothing_thrown`), and its built ends to match; None when
    nothing was thrown in any of it. The game itself is left as it was."""
    keep = len(out_ends)
    while keep and timeline.nothing_thrown(out_ends[keep - 1]):
        keep -= 1
    if keep == len(out_ends):
        return game, out_ends
    if not keep:
        return None, []
    ends = game.ends[:keep]
    return replace(game, ends=ends, end_s=ends[-1].end_s), out_ends[:keep]


def leaves_off_head(game, end, prev_end_s, recording_start_s: float = 0.0) -> bool:
    """Whether ``end``, at a game's head with nothing thrown in it, is left
    off: always in a later game (stones parked between games), and in the
    recording's first game unless the recording joined it (`joined_late`),
    since a stream that came up mid-end shows that end's last rocks or none.
    Wednesday Womens 10/14 S4: people in the top house 45-365 s, before
    anything was thrown, were end 1, and every end after it one too high."""
    return bool(game.index) or not joined_late(prev_end_s, end.start_s, recording_start_s)


def without_first_end(game):
    """``game`` without its first end, the rest numbered from its number --
    one, or two for a recording that opened on an end played before it
    (`segment._played_before`) -- none, for a live game whose next end has
    not settled yet."""
    ends = [replace(e, number=i)
            for i, e in enumerate(game.ends[1:], start=game.ends[0].number)]
    return replace(game, ends=ends, start_s=ends[0].start_s if ends else game.start_s)


def put_board_scores(out_ends, board: BoardRead | None) -> None:
    """Each built end's score from ``board``, or none: what build_end does
    with the board score it is handed, done again after the fact."""
    for end in out_ends:
        score = None if board is None else board.scores.per_end.get(end["number"])
        end["score"] = None if score is None else dict(score)
        end["score_source"] = None if score is None else "board"


def build_games(ctx: EndContext, games, *, read_board=None,
                phase=_no_phase) -> list[dict]:
    """Every game's ends built in order and each game finished with its board.

    ``read_board(game)`` is the game's :class:`BoardRead` or None; left out,
    the board is skipped and no game has a score. Ends at a game's tail in
    which nothing was thrown are left off, and a game of nothing but those is
    no game: the rest are numbered from 0 as they stand.
    """
    progress = ctx.progress
    total_ends = sum(len(g.ends) for g in games) or 1
    done_ends = 0
    out_games = []
    prev_end_s = None
    for game in games:
        # --- the wall scoreboard, read before a single end is built -------
        # The board is the score, so it has to be in hand before build_end
        # can be handed one. Never used for timing: the club often posts it
        # several ends late. It is the one stage that reads the
        # full-resolution original, so a caller that does not want to keep
        # that file can leave it out -- and then the game simply has no
        # score, which is the designed outcome and not an error.
        board = None
        if read_board is None:
            phase("scoreboard", game.index / len(games), "skipped")
        else:
            phase("scoreboard", game.index / len(games),
                  f"reading the wall scoreboard for game {game.index + 1}")
            board = read_board(game)

        out_ends = []
        k = 0
        while k < len(game.ends):
            end = game.ends[k]
            phase("detect", done_ends / total_ends,
                  f"game {game.index + 1} end {end.number}")
            run_up = prev_end_s
            built, prev_end_s = build_one_end(
                ctx, game, end, run_up,
                board_score=(None if board is None
                             else board.scores.per_end.get(end.number)))
            done_ends += 1
            if (not out_ends and k + 1 < len(game.ends)
                    and leaves_off_head(game, end, run_up, ctx.recording_start_s)
                    and timeline.nothing_thrown(built)):
                # Stones parked in a house before this game's first end, which
                # the board split put at its head (`boardsplit.board_decides`),
                # or people in a house before the recording's first game.
                # Left off before the next end is built, since an end's number
                # is in its labels and picks its board score.
                game = without_first_end(game)
                progress(f"  game {game.index + 1}: nothing thrown in its first "
                         "end, left off")
                if read_board is not None:
                    board = read_board(game)
                continue
            out_ends.append(built)
            k += 1
        kept, out_ends = played(game, out_ends)
        if kept is None:
            progress(f"  game {game.index + 1}: nothing thrown in it, so no game")
            continue
        if kept is not game:
            progress(f"  game {game.index + 1}: nothing thrown after end "
                     f"{len(kept.ends)}, {len(game.ends) - len(kept.ends)} end(s) left off")
            # The board was read at the old last end, which is often after the
            # club had cleared it. Read it at the game's own.
            if read_board is not None:
                board = read_board(kept)
                put_board_scores(out_ends, board)
        out_game = finish_game(replace(kept, index=len(out_games)), out_ends,
                               board, ctx.fmt, progress, recorded_s=ctx.recording_end_s)
        # Kept, but marked: the service leaves practice out of the catalogue.
        out_game["practice"] = timeline.is_practice(out_game)
        if out_game["practice"]:
            progress(f"  game {kept.index + 1}: no board card and few of its rocks "
                     "kept -- practice, not listed")
        out_games.append(out_game)
    return out_games


def _with_club_models(fn):
    """Run ``fn`` with its ``club``'s own models resolved (`weights.use_club`):
    every pass that finds the side model for itself -- the hog timer, the far
    follower, the processing version -- gets the club's, not Granite's."""
    @functools.wraps(fn)
    def run(*args, club: clubs.Club = clubs.GRANITE, **kw):
        with weights_mod.use_club(club):
            return fn(*args, club=club, **kw)
    return run


@_with_club_models
def analyze(url, root=None, shot_fps=SHOT_FPS, progress=log.info,
            use_proxy: bool = True, weights=None, imgsz: int = 448,
            device=None, *, start_s=None, end_s=None, sheet=None,
            game_format: str | None = None,
            skip_scoreboard: bool = False, skip_longview: bool = False,
            skip_line: bool = False,
            on_phase=None, info=None,
            download_attempts=None, feed=None, clock: dict | None = None,
            club: clubs.Club = clubs.GRANITE) -> dict:
    """Analyse a club VOD and return the timeline document.

    ``start_s``/``end_s`` bound the part of the stream that is *analysed*: the
    activity profile and every end within it. The download, calibration and
    proxy still cover the whole video -- a cropped-in-time proxy would shift
    every timestamp and change the detection cache's keys -- so this saves the
    detection time, which is what dominates, not the download.

    ``sheet`` overrides the number read from the title. ``game_format`` is
    ``"fours"`` or ``"doubles"``; ``None`` reads it from the title instead
    (see :func:`resolve_format`). ``skip_scoreboard`` leaves out the
    wall-board pass, and ``skip_longview`` leaves out the side views that time
    the throwing end's hog crossing -- both are stages that need the
    full-resolution original, for a caller that does not keep it.
    ``skip_line`` leaves out measuring each rock's thrown line against the
    broom, which otherwise runs whenever ``skip_longview`` did not already
    rule it out.
    ``on_phase(name, fraction, message)`` is called as
    the stages run, for a caller that wants to show progress. ``info`` lets a
    caller that already fetched the metadata pass it in rather than ask
    YouTube twice.

    ``feed`` reads a camera game again from its kept files (a ``cameras``
    Feed) instead of the video: nothing is downloaded, there is no strip
    proxy, and the sheet is calibrated from its cameras across
    ``info.duration_s``. ``clock`` is the clock it was published on
    (``timeline.build_document``), which this document keeps.
    ``weights`` None is the bundled default (`weights.default_path`), which
    raises when it is missing: stones are read with a trained model or the
    run does not start.
    """
    phase = on_phase or _no_phase
    # Before any fetching: a run without a model stops here, not after the download.
    weights = weights_mod.default_path() if weights is None else weights_mod.require(weights)
    info = info or source.fetch_info(url)
    sheet = sheet if sheet is not None else info.sheet
    fmt = resolve_format(game_format, info.title)
    progress(f"{info.title} ({info.duration_s / 3600:.2f} h, sheet {sheet}, {fmt.name})")

    if feed is not None and as_feed(feed).kind == "cameras":
        return _analyze_cameras(
            url, as_feed(feed), info, sheet, fmt, clock, root=root, shot_fps=shot_fps,
            progress=progress, weights=weights, imgsz=imgsz, device=device,
            start_s=start_s, end_s=end_s, skip_scoreboard=skip_scoreboard,
            skip_longview=skip_longview, skip_line=skip_line, phase=phase)
    phase("download", 0.0, "downloading video")
    download_kwargs = {}
    if download_attempts is not None:
        download_kwargs["attempts"] = download_attempts
    path = cache.ensure_cached(
        url, root=root,
        # A caller watching phases gets the fraction through on_phase, so
        # yt-dlp's own progress bar is redundant -- and it rewrites its line
        # thousands of times, which in a container makes the log unreadable.
        progress=on_phase is None,
        progress_hook=lambda f, m: phase("download", f, m),
        **download_kwargs,
    )
    phase("download", 1.0, "video ready")
    progress(f"video at {path}")

    phase("calibrate", 0.0, "sampling keyframes")
    progress("sampling keyframes for layout and calibration...")
    calib_frames = F.sample_keyframes(path, count=CALIB_FRAMES, stride=CALIB_STRIDE)
    progress(f"{len(calib_frames)} calibration frames")
    panels, setups, sideviews = calibrate_from(
        calib_frames, skip_longview=skip_longview, progress=progress, club=club)
    phase("calibrate", 1.0, "calibrated")

    # Every later pass decodes only the overhead strip, which is about a
    # sixteenth of the frame. Analysis is decode-bound, so this is 3-4x cheaper
    # per pass; the one-off transcode pays for itself after the first run.
    feed = as_feed(path)
    read_feed, read_setups = feed, setups
    if use_proxy:
        strip = proxy.strip_rect(panels.top, panels.bottom)
        phase("proxy", 0.0, "building strip proxy")
        proxy_path = proxy.ensure_proxy(
            path, info.video_id, strip, root=root, progress=progress,
            tick=lambda: phase("proxy", 0.0, "building strip proxy"),
        )
        # The proxy holds only the houses: the side views and the board are
        # still read from the original.
        read_feed = feed.on(("top", "bottom"), proxy_path)
        phase("proxy", 1.0, "proxy ready")
        read_setups = _proxy_setups(setups, strip)
        progress(f"reading from strip proxy {strip[2]}x{strip[3]}")
    else:
        phase("proxy", 1.0, "reading the full frame")

    return _read_games(
        url, info, sheet, fmt, feed, read_feed, setups, read_setups, sideviews,
        shot_fps=shot_fps, progress=progress, weights=weights, imgsz=imgsz, device=device,
        start_s=start_s, end_s=end_s, skip_scoreboard=skip_scoreboard,
        skip_longview=skip_longview, skip_line=skip_line, phase=phase, club=club)


def _read_games(url, info, sheet, fmt, feed, read_feed, setups, read_setups, sideviews, *,
                shot_fps, progress, weights, imgsz, device, start_s, end_s,
                skip_scoreboard, skip_longview, skip_line, phase, clock=None,
                club: clubs.Club = clubs.GRANITE) -> dict:
    """Everything after the source: the models, the activity profile, the
    games and their ends, the timeline. ``feed`` is what the frames are read
    from; ``read_feed`` the same or a strip proxy of its houses. ``club``
    says whether the long cameras time the far hog line and place the guards
    (`clubs.Club.far_hog_from_long`); a camera game is Granite's."""
    detector, broom_model, line_model = load_models(
        weights, imgsz, device, skip_longview=skip_longview,
        skip_line=skip_line, progress=progress)
    # The receiving panel's model; the profile below keeps `detector`.
    house_weights = weights_mod.receiving_for(weights)
    house_detector = load_house_detector(detector, weights, house_weights, imgsz,
                                         device, progress)
    release_model = load_release_model(line_model, progress)

    phase("profile", 0.0, "finding games and ends")
    progress("building activity profile...")
    sweep = None
    if start_s is not None or end_s is not None:
        sweep = profile.feed_sweep(read_feed, start_s=start_s, end_s=end_s)
    samples = profile.build_profile(read_feed, read_setups, sweep=sweep, detector=detector)
    games = segment.segment_games(
        samples, min_end_s=fmt.delivered_per_end * segment.MIN_DELIVERY_GAP_S)
    if not skip_scoreboard:
        # The empty sheet is a changeover's cue, and the board settles it both
        # ways. A pause in a game can sit empty as long, and the board, still
        # up through it, joins the game back together; a changeover with
        # stones still in view never reads empty long enough to end a game,
        # and the board, cleared after it, splits it. Read from the original:
        # the proxy holds only the houses.
        def states(t0, t1):
            return boardsplit.board_states(feed, t0, t1)

        n_before = len(games)
        games = boardsplit.join_games(games, states)
        if len(games) < n_before:
            progress(f"the scoreboard joined {n_before - len(games)} pause(s) "
                     "the empty sheet had called a new game")
        n_before = len(games)
        games = boardsplit.split_games(games, states)
        if len(games) > n_before:
            progress(f"the scoreboard split {len(games) - n_before} changeover(s) "
                     "the empty sheet did not")
    progress(f"{len(games)} game(s), {[len(g.ends) for g in games]} ends")
    phase("profile", 1.0, f"{len(games)} game(s)")

    ctx = EndContext(
        path=feed, read_path=read_feed, read_setups=read_setups,
        sideviews=sideviews, detector=detector, broom_model=broom_model,
        line_model=line_model, fmt=fmt, shot_fps=shot_fps, progress=progress,
        recording_start_s=float(start_s or 0.0),
        recording_end_s=samples[-1].t if samples else None,
        frame_setups=setups, release_model=release_model,
        house_detector=house_detector,
        far_hog_from_long=club.far_hog_from_long, guards_from_long_m=club.guards_from_long_m,
    )
    out_games = build_games(
        ctx, games, phase=phase,
        read_board=(None if skip_scoreboard
                    else recording_board_reader(feed, progress)))
    phase("detect", 1.0, "all ends detected")
    phase("scoreboard", 1.0, "skipped" if skip_scoreboard else "scoreboard read")
    phase("rules", 1.0, "timeline built")

    calibration = calibration_block(setups, sideviews)
    check = timeline.format_check(out_games, fmt)
    return timeline.build_document(
        video_id=info.video_id,
        url=source.canonical_url(url),
        sheet=sheet,
        duration_s=info.duration_s,
        calibration=calibration,
        games=out_games,
        window=(start_s, end_s),
        # The side detector is folded in: it times every throwing-end hog
        # crossing, so it changes the timeline as surely as the overhead one.
        # Resolved here rather than passed, because nothing upstream chooses
        # it -- `hogtime` takes the same default.
        processing_version=version.processing_version(
            weights, weights_mod.side_path(), weights_mod.broom_path(),
            line=line_model is not None and sideviews is not None,
            spin_weights=weights_mod.spin_path(),
            release_weights=(None if release_model is None
                             else weights_mod.release_path()),
            house_weights=house_weights),
        fmt=fmt,
        check=check,
        clock=clock,
    )

def _analyze_cameras(url, feed, info, sheet, fmt, clock, *, root, shot_fps, progress, weights,
                     imgsz, device, start_s, end_s, skip_scoreboard, skip_longview, skip_line,
                     phase) -> dict:
    """``analyze`` of a camera game's kept files: calibrated from its cameras
    across the recording, read without a proxy, published on ``clock``."""
    from curling_score.feeds import cameras

    phase("download", 1.0, "the cameras' files")
    progress(f"reading the cameras' files of {info.video_id}")
    phase("calibrate", 0.0, "sampling keyframes")
    panels, setups, sideviews = cameras.calibrate(
        feed, info.duration_s, skip_longview=skip_longview, progress=progress)
    phase("calibrate", 1.0, "calibrated")
    phase("proxy", 1.0, "reading the cameras' files")
    return _read_games(
        url, info, sheet, fmt, feed, feed, setups, setups, sideviews,
        shot_fps=shot_fps, progress=progress, weights=weights, imgsz=imgsz, device=device,
        start_s=start_s, end_s=end_s, skip_scoreboard=skip_scoreboard,
        skip_longview=skip_longview, skip_line=skip_line, phase=phase, clock=clock)


def write(document: dict, out_dir) -> Path:
    """Write ``timeline.json``, folding in any hand corrections alongside it.

    Written to a temporary file and renamed, so a crash mid-write leaves the
    previous timeline in place rather than a truncated one that fails to parse.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    overrides_path = out_dir / "overrides.json"
    if overrides_path.is_file():
        document = timeline.apply_overrides(
            document, json.loads(overrides_path.read_text())
        )
    path = out_dir / "timeline.json"
    fd, tmp = tempfile.mkstemp(dir=out_dir, prefix=".timeline-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(document, fh, indent=2)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path
