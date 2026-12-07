"""Where a throw went that the far house's overhead could not place, from the
long camera facing that house.

A release paired with no arrival is settled from the overhead's before/after
read of the far house (`detect.release.settle`), and "nothing changed" made it
hogged. The user reviewed the 39 such rocks on cached video (2026-10-04,
~/curling-work/unmatched): 15 were hogs, 12 crossed the hog line and left
through the house or out the side, and 8 stopped in play as guards.

* A guard in the overhead's last strip, just inside the hog line, is often not
  a stone of its own there -- frozen to another, it merges with it -- so the
  house never changed.
* A hogged stone is pushed down the sheet by a player afterwards, and the
  overhead sees that push enter the house and run through it exactly as a
  through-shot does.

The long camera facing the destination sees all of it. It follows the
delivered stone from ~15 m out to where it stops, at a precision across the
sheet of about a centimetre and along it of a few tenths of a metre: the six
guards stopped 3.3-5.6 m from the tee and stayed, the hogs stopped on the
line (6.35-6.45 m) and were moved within seconds, and a stone that ran through
never stopped at all. So `follow` reads one of REST, HOG or THROUGH, or None
when the camera could not say.

Where the camera cannot say, the overhead's timing is the fallback
(`entry`): a stone with the pace to run through the house reaches the
overhead's far edge within ~19 s of its release (reviewed throughs 13.7-18.2 s),
and a pushed hog later (19.9-27.4 s).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from curling_score.fpframes import record as fp_record
from curling_score.geometry import constants as C

REST = "rest"
HOG = "hog"
THROUGH = "through"

# The decode: from before the stone reaches the far third of the sheet (seen
# from ~15 m out at release + 12 s) to well past when a hog is moved.
WINDOW_S = (6.0, 45.0)
FPS = 4.0
# Rows of the view the detector reads: from above the tee (the house) to well
# below the hog line (the stone on its way).
ROWS_ABOVE_TEE = 80
ROWS_BELOW_HOG = 260
CONF = 0.3
# A stone crossing the band's near edge is cut off there, its foot pinned to
# the edge row while it moves -- which reads as a stone standing still. Boxes
# whose foot is this close to that edge are not where the stone is.
EDGE_ROWS = 6

# The stone on its way: first seen this far up-sheet of the tee, on the sheet.
SEED_MIN_Y_M = 7.5
# An end camera (`geometry/endcam.py`) sits above the destination's hog line
# looking back at its house, and its view ends just past that line: a stone on
# its way is first seen within this of the view's edge. So is a stone already
# parked there, which is why such a view's seed must also be somewhere no stone
# sat when the window opened (`PARKED_S`), a few seconds before any throw
# reaches the far hog line.
END_SEED_BAND_M = 1.0
PARKED_S = 1.0
SEED_BY_S = 26.0                # after the release
ON_SHEET_X_M = 2.2
# Its pace there, to aim the first gate: ~1 m/s at 10-15 m from the tee in the
# reviewed rocks, faster for a takeout.
SEED_SPEED_M_S = 1.2
# Following it from one sample to the next.
# Across the sheet the stone barely moves -- even curling, under 0.15 m/s --
# and the camera reads it to about a centimetre, so the gate there grows with
# the stone's own sideways speed and the time since it was last seen, from a
# tenth of a metre. A guard frozen to another sits 0.29 m from it, centre to
# centre, and must not hand the follower over to its neighbour (Wednesday
# Womens 09/30 S1 end 3 rock 11 did, at a flat 0.45 m).
GATE_X_MIN_M = 0.08
GATE_X_PER_S = 0.12
GATE_X_MAX_M = 0.45
GATE_Y_MIN_M = 0.6              # along the sheet the camera reads depth coarsely
LOST_AFTER_S = 2.5
# Stopped: still to within these over this long.
STILL_X_M = 0.15
STILL_Y_M = 0.5
STILL_S = 1.5
STOPPED_Y_M = 0.25
MOVING_M_S = 0.2
# What happens next: a guard stays until a later shot (the next is 30 s and
# more away); a hog is moved by a player within seconds of stopping.
STAY_FROM_S = 3.0
STAY_TO_S = 12.0
STAY_X_M = 0.2
STAY_Y_M = 0.6
STAY_SHARE = 0.5
# Depth error near the hog line is a few tenths of a metre, so the line itself
# decides nothing alone: a stone moved promptly after stopping this far out is
# a hog, and one that stays was ruled in play.
HOG_NEAR_Y_M = 5.5
IN_PLAY_MAX_Y_M = C.TEE_TO_HOGLINE_M + 0.3
# Running through: seen in the house still moving, having crossed the hog line
# in time to have the pace for it (`THROUGH_MAX_LAG_S`), and never having
# slowed nearly to a stop and then sped up again -- a sliding stone only slows,
# so that is a hog stopped and pushed on by a player.
THROUGH_MAX_Y_M = 1.0
SPEED_SPAN_S = 1.0
NEAR_STOP_M_S = 0.15
RESTART_M_S = 0.35
RESTART_AWAY_M = 0.6

# The overhead's own sight of it (`entry`).
THROUGH_MAX_LAG_S = 19.0
ENTRY_MIN_Y_M = 3.5
ENTRY_MIN_TRAVEL_M = 3.0
# The overhead reads a resting stone to a couple of centimetres: still within
# this over this long has stopped.
OVERHEAD_STILL_M = 0.1
OVERHEAD_STILL_S = 1.0
# Its view ends 2.0-2.3 m behind the tee, where a stone running out of it is
# cut off and looks still; a stop this far back is not the overhead's to call.
BACK_EDGE_Y_M = -1.6
# A stop it saw come barely any way is no throw arriving unless the camera saw
# one stop too. Players' feet at the far edge of the view, where the scale
# crushes metres into centimetres, read as a stone that came in a few cm and
# stopped: Knock the Dust Off 10/17 D1 S1 end 4 rock 3 (f_1A7j) was placed at
# (-0.38, +5.44) so, while the camera saw it stop 0.7 m short of the hog line
# and be pushed off. A stone already in the house, seen again once a player
# steps off it, looks the same. Of this season's 16 rests placed this way
# (2026-10-20) the 8 under 0.5 m were all one or the other, checked on video:
# five hogs, one stone already there, and two the camera saw stop nearby;
# the rest came 0.67 m or more.
ENTRY_REST_MIN_RUN_M = 0.5


@dataclass(frozen=True)
class Outcome:
    kind: str                   # REST, HOG or THROUGH
    t: float                    # when it stopped, or was last seen running
    x_m: float
    y_m: float
    samples: int                # how many sightings it was followed through


def _still_from(path, i):
    """Index past the end of a still run starting at ``i``, or None."""
    t0, x0, y0 = path[i]
    j = i
    while j + 1 < len(path) and abs(path[j + 1][1] - x0) <= STILL_X_M \
            and abs(path[j + 1][2] - y0) <= STILL_Y_M:
        j += 1
    return j + 1 if path[j][0] - t0 >= STILL_S else None


def _speeds(path):
    """``(t, y, speed)`` along the path, each speed over the SPEED_SPAN_S before it."""
    out = []
    j = 0
    for i, (t, x, y) in enumerate(path):
        while path[j][0] < t - SPEED_SPAN_S and j < i:
            j += 1
        if j < i:
            t0, x0, y0 = path[j]
            out.append((t, y, math.hypot(x - x0, y - y0) / (t - t0)))
    return out


def _restarted(path):
    """The first near-stop the stone was moved on from, as an index into
    ``path``, or None. Moved on means sped up again AND went somewhere: the
    camera's depth jitter alone can make a parked stone read 0.2-0.3 m/s."""
    sp = _speeds(path)
    offset = len(path) - len(sp)
    for i, (t, y, v) in enumerate(sp):
        if v > NEAR_STOP_M_S:
            continue
        k = i + offset
        _t, x0, y0 = path[k]
        rest = sp[i + 1:]
        if any(v2 >= RESTART_M_S for _t2, _y2, v2 in rest) and any(
                math.hypot(px - x0, py - y0) >= RESTART_AWAY_M for _pt, px, py in path[k + 1:]):
            return k
    return None


def _parked(samples):
    """Where stones sat as the window opened, (x, y) each."""
    if not samples:
        return []
    t0 = samples[0][0]
    return [d[:2] for t, dets in samples if t - t0 <= PARKED_S for d in dets]


def _follow(samples, t_release, seed_min_y_m=SEED_MIN_Y_M, parked=()):
    """The delivered stone's sightings, as (t, x, y), from first to last."""
    seed = None
    for t, dets in samples:
        if t - t_release > SEED_BY_S:
            break
        up = [d for d in dets if d[1] >= seed_min_y_m and abs(d[0]) <= ON_SHEET_X_M
              and not any(abs(d[0] - px) <= STAY_X_M and abs(d[1] - py) <= STAY_Y_M for px, py in parked)]
        if up:
            x, y = max(up, key=lambda d: d[1])[:2]
            seed = (t, x, y)
            break
    if seed is None:
        return []
    path = [seed]
    vx, vy = 0.0, -SEED_SPEED_M_S
    for t, dets in samples:
        if t <= path[-1][0]:
            continue
        lt, lx, ly = path[-1]
        if t - lt > LOST_AFTER_S:
            break
        dt = t - lt
        px, py = lx + vx * dt, ly + vy * dt
        gate_x = min(GATE_X_MAX_M, GATE_X_MIN_M + GATE_X_PER_S * dt + abs(vx) * dt * 0.6)
        gate_y = max(GATE_Y_MIN_M, abs(vy) * dt * 0.6 + 0.4)
        near = [d for d in dets if abs(d[0] - px) <= gate_x and abs(d[1] - py) <= gate_y]
        if not near:
            continue
        x, y = min(near, key=lambda d: math.hypot(d[0] - px, d[1] - py))[:2]
        vx = 0.5 * vx + 0.5 * (x - lx) / dt
        vy = 0.5 * vy + 0.5 * (y - ly) / dt
        path.append((t, x, y))
    return path


def _lost_moving(path) -> bool:
    """Whether the follower lost the stone while it was still on its way: short
    of the far hog line and never once still. Sweepers walking between the
    camera and the stone hide it for seconds -- DFW's 46wEMds_tYQ end 3 rock 1
    went from 16.4 m to 10.0 m unseen over 5 s -- which is longer than
    LOST_AFTER_S, so the follower gives up on a stone that is still coming."""
    if not path or path[-1][2] <= IN_PLAY_MAX_Y_M:
        return False
    return all(_still_from(path, i) is None for i in range(len(path)))


def _follow_on(samples, t_release, **kw):
    """`_follow`, picked up again from the next sighting down the sheet each
    time it lost a stone that was still on its way (`_lost_moving`). A stone
    that stopped short stays lost: one moving later is somebody else's."""
    path = _follow(samples, t_release, **kw)
    while _lost_moving(path):
        later = [(t, dets) for t, dets in samples if t > path[-1][0]]
        more = _follow(later, t_release, **kw)
        if not more or more[0][2] > path[-1][2] + GATE_Y_MIN_M:
            break
        path = path + more
    return path


def _in_time(path, t_release) -> bool:
    """Whether the stone crossed the far hog line soon enough after its release
    to have had the pace to run through the house."""
    crossed = next((pt for pt, _px, py in path if py <= C.TEE_TO_HOGLINE_M), None)
    return crossed is not None and crossed - t_release <= THROUGH_MAX_LAG_S


def read_outcome(samples, t_release, *, seed_min_y_m=SEED_MIN_Y_M) -> Outcome | None:
    """What became of the throw, from the rock colour's sightings per frame.

    ``samples`` is ``[(t, [(x_m, y_m, conf), ...]), ...]`` in time order, in
    house metres from the far tee (+y toward the thrower). None when the
    stone was never followed, or its ending is ambiguous. ``seed_min_y_m`` is
    for an end camera, whose view ends at the hog line.
    """
    # Stones already sitting where the throw is looked for when the window
    # opens are not it -- for an end camera a guard parked at the view's edge,
    # for a long camera a hog from earlier in the end not yet moved off: DFW's
    # sit at 8-11 m, and the follower took one for the throw and stayed on it.
    path = _follow_on(samples, t_release, seed_min_y_m=seed_min_y_m, parked=_parked(samples))
    if len(path) < 3:
        return None
    k = _restarted(path)
    if k is not None:
        t, x, y = path[k]
        # Stopped out by the line and pushed on: a hog being cleared away.
        if y >= HOG_NEAR_Y_M:
            return Outcome(HOG, t, x, y, len(path))
        # Stopped in play and moved later -- by a later shot, or a sweeper's
        # foot. Where it stopped is what this throw did.
        path = path[:k + 1]
    for i in range(len(path)):
        if _still_from(path, i) is None:
            continue
        # Still by the run's own test from its first sample, but a stone creeps
        # its last half metre: where it ended is everything from here on, which
        # the stone sitting there dominates, and it stopped on reaching it.
        settled = path[i:]
        x = float(np.median([p[1] for p in settled]))
        y = float(np.median([p[2] for p in settled]))
        t_stop = next((p[0] for p in settled
                       if abs(p[1] - x) <= STILL_X_M and abs(p[2] - y) <= STOPPED_Y_M), None)
        if t_stop is None:
            # Nothing sat where it ended: the follower was handed between
            # two stones, and which one is the throw it cannot say.
            return None
        later = [(t, dets) for t, dets in samples
                 if t_stop + STAY_FROM_S <= t <= t_stop + STAY_TO_S]
        if len(later) < 4:
            return None
        here = sum(1 for _t, dets in later
                   if any(abs(d[0] - x) <= STAY_X_M and abs(d[1] - y) <= STAY_Y_M for d in dets))
        stayed = here >= STAY_SHARE * len(later)
        if y <= C.THROUGH_BACK_Y_M:
            # Out of play behind the house, where a stone that ran through
            # comes to rest -- or where a hog is pushed, too late to be the throw.
            return Outcome(THROUGH, t_stop, x, y, len(path)) if _in_time(path, t_release) else None
        if stayed and y <= IN_PLAY_MAX_Y_M and abs(x) <= C.SIDELINE_ABS_X_M:
            return Outcome(REST, t_stop, x, y, len(path))
        if not stayed and y >= HOG_NEAR_Y_M:
            return Outcome(HOG, t_stop, x, y, len(path))
        return None
    t, x, y = path[-1]
    if y <= THROUGH_MAX_Y_M and _in_time(path, t_release):
        pt, _px, py = path[-2]
        if (py - y) / max(t - pt, 1e-6) >= MOVING_M_S:
            return Outcome(THROUGH, t, x, y, len(path))
    return None


def follow(video, view, color, t_release, *, model=None, decode=None, detect=None) -> Outcome | None:
    """`read_outcome` over the long camera ``view`` facing the destination house.

    None without a side model or a laterally calibrated view, or when the
    camera could not say -- the caller then keeps what the overhead decided.
    """
    if view is None or not getattr(view, "has_lateral", False):
        return None
    if model is None:
        from curling_score.detect import sidemodel
        model = sidemodel.default_model()
        if model is None:
            return None
    if decode is None:
        from curling_score.detect import longview
        decode = longview.decode
    if detect is None:
        from curling_score.detect import sidemodel
        detect = sidemodel.detect_band
    frames, times = decode(video, view.cut, t_release + WINDOW_S[0], t_release + WINDOW_S[1], FPS)
    if not len(frames):
        return None
    lo = int(view.tee_row) - ROWS_ABOVE_TEE
    hi = min(int(view.cut.out_size[1]), int(view.hog_row) + ROWS_BELOW_HOG)
    boxes = detect(model, frames, times, lo, hi, color, imgsz=800, conf=CONF)
    rec = fp_record.active()
    samples = []
    for t, per in zip(times, boxes):
        dets = []
        for cx, row, w, conf in per:
            if row >= hi - EDGE_ROWS:
                continue
            if rec is not None:
                rec.side_box(view, t, cx, row, w, conf, color=color, pass_="follow")
            x, y = view.to_house(cx, row)
            dets.append((x, y, conf))
        samples.append((t, dets))
    if getattr(view, "end_camera", False):
        return read_outcome(samples, t_release,
                            seed_min_y_m=view.metres_at(hi - EDGE_ROWS) - END_SEED_BAND_M)
    return read_outcome(samples, t_release)


def _until_still(points):
    """``(points, stopped)``: the track up to where the stone first stood still
    -- a sliding stone only slows, so anything after that is a person -- and
    whether it did."""
    for i, (t, x, y) in enumerate(points):
        j = i
        while j + 1 < len(points) and points[j + 1][0] - t <= OVERHEAD_STILL_S:
            j += 1
        if (points[j][0] - t >= 0.8 * OVERHEAD_STILL_S
                and all(math.hypot(px - x, py - y) <= OVERHEAD_STILL_M
                        for _pt, px, py in points[i:j + 1])):
            return points[:j + 1], True
    return points, False


def entry(frames, color, t_release):
    """What the overhead saw of the throw in the far house, when it saw a stone
    of ``color`` come in at the far edge in time to be it: ``(Outcome, track)``,
    REST where it stopped in play or THROUGH when it ran on, or None.

    ``frames`` are the destination panel's detections. A late entry is a hog
    being pushed down the sheet, not the throw (see the module docstring). The
    track is cut where the stone first stood still: Tuesday Super 3/3 S4 end 4
    rock 16 came in at 18.2 s, stopped at (+0.05, +0.82) and was swept out by
    the players clearing the house 2.4 s later, which a whole track read as a
    stone that ran through.
    """
    from curling_score.detect import delivery as D

    lo, hi = t_release + 5.0, t_release + THROUGH_MAX_LAG_S
    window = [(t, d) for t, d in frames if lo - 40.0 <= t <= hi + 40.0]
    best = None
    for tr in D._build_tracks(window):
        if tr.color != color or not lo <= tr.ts[0] <= hi or tr.ys[0] < ENTRY_MIN_Y_M:
            continue
        if best is None or tr.ts[0] < best.ts[0]:
            best = tr
    if best is None:
        return None
    points, stopped = _until_still(tuple(zip(best.ts, best.xs, best.ys)))
    t, x, y = points[-1]
    in_play = y > C.THROUGH_BACK_Y_M and abs(x) <= C.SIDELINE_ABS_X_M
    if stopped and in_play:
        rest = [p for p in points if math.hypot(p[1] - x, p[2] - y) <= OVERHEAD_STILL_M]
        return Outcome(REST, rest[0][0], x, y, len(points)), points
    # Ran on: through the house and out of view, or to a stop out of play
    # behind it or at the side.
    if points[0][2] - min(p[2] for p in points) >= ENTRY_MIN_TRAVEL_M:
        return Outcome(THROUGH, t, x, y, len(points)), points
    return None


# What a hog pushed down the sheet can be taken for: an arrival that changed
# nothing in the house. One that took stones out or added one is a real throw,
# however late -- Sunday Skips 09/27 S2 end 3 rock 16 came in at draw weight
# (a 16.2 s split) 19.6 s after its release and cleared the house.
PUSHED_AS = ("gap-search", "left-view")


# A push can come later than `release.pair` looks, and is then paired with
# nothing. Friday Evening 10/09 S4 end 2 rock 12 stopped on the far hog line
# and was pushed into the house 32 s after its release -- the reviewed pushes
# came in 19.9-27.4 s -- and the rules kept the push as the shot and dropped
# the hog. Nothing thrown arrives that late: the slowest reviewed guards came
# in by 22.3 s, and the next stone of the same colour is two throws away. This
# is as far as the camera follows a hog being moved (`WINDOW_S`).
PUSH_MAX_LAG_S = WINDOW_S[1]


def _pushed_in(arrival) -> bool:
    """An arrival that came in at the far edge and was still moving when it left
    the panel, changing nothing: what a stone pushed down the sheet looks like."""
    return (arrival.reason in PUSHED_AS and not arrival.came_to_rest
            and arrival.entry_y_m >= ENTRY_MIN_Y_M)


def _ran_in(arrival) -> bool:
    """A push that also ran on across the house, as a throw with through-weight
    would. Paired with a release, a late arrival needs this much to be taken
    for a push: a light draw reaching the far edge late is not one."""
    return _pushed_in(arrival) and arrival.travel_m >= ENTRY_MIN_TRAVEL_M


def taken_back(unaccounted, thrown_by) -> list:
    """The hogs `place` made of releases ``thrown_by`` had matched to an
    arrival -- the arrival was the hog pushed down the sheet. ``thrown_by`` is
    the release -> arrival map `place` was given, and ``unaccounted`` what it
    returned. For `fit.paired_ids`."""
    from curling_score.detect import release as R

    matched = {id(r) for r in thrown_by}
    return [d for d in unaccounted
            if d.reason == R.REASON and id(getattr(d, "release", None)) in matched]


# Releases `release.settle` placed from the house SETTLE_S on, rather than
# found hogged. For the end's last throw that read is the players clearing it:
# Tuesday Super 10/13 S1 end 1 rock 16 (f_1XMj) stopped at (-0.72, +1.20), was
# swept off seconds later -- so its arrival was refused -- and settle took a
# yellow being pushed to (+1.75, -1.94), the far side of the house, for it. What
# the overhead saw arrive in time is the better account, as it is for a hog.
# Only for the last throw: mid-end the house is read before the next rock and
# nobody is clearing it, and in a tap or a raise the house and a track can each
# take a different stone of the colour for the throw. Of this season's 73
# house placements (2026-10-20), 23 last throws would move -- the six checked
# on video all for the better -- and two mid-end ones would have gone wrong
# (Sunday Skips 10/11 S1 e3 r4, Thursday Morning 10/15 S2 e4 r13).
HOUSE_SETTLED = ("release-add", "release-remove")


def place(unaccounted, thrown_by, arrivals, frames, *, follow_fn, camera_sees_house=False):
    """Settle what the overhead could not, by what the long camera saw.

    ``unaccounted`` are `detect.release.unaccounted`'s deliveries, ``thrown_by``
    maps a release to the arrival it was paired with, ``arrivals`` are the
    house's deliveries and ``frames`` its detections. ``follow_fn(color,
    t_release)`` is `follow` bound to the video and the camera facing the house,
    returning None when it cannot say.

    * A release settled as hogged, or the end's last throw placed by the
      house (`HOUSE_SETTLED`), that the overhead saw come in in time (`entry`)
      rests where it stopped, or runs through -- a stop it saw come barely any
      way (`ENTRY_REST_MIN_RUN_M`) only if the camera saw one too. Otherwise a
      house placement stands, and for a hog the camera is asked: one
      it saw stop in play becomes a rest there, one it saw run through runs
      through, and one it saw stop by the line and be moved on -- or could
      not follow -- stays hogged.
    * A release paired with an arrival that came in late and ran on is a hog
      pushed down the sheet, unless the camera saw the throw itself arrive:
      the arrival is dropped and the release is hogged.
    * An arrival paired with nothing, of a hogged release's colour, that came
      in later than any throw could (up to `PUSH_MAX_LAG_S`) and changed
      nothing is that hog being pushed, and is dropped.

    ``camera_sees_house``: an end camera above the destination's hog line
    watches the house itself, so for the end's last throw a stop it saw wins
    over the house's settling -- which, read after the skips have stood over
    the house and cleared it, finds it empty (rKiMmtVod0I end 1 rock 16).

    Returns ``(arrivals, thrown_by, unaccounted, changed)``, ``changed``
    counting the releases this placed differently.
    """
    from curling_score.detect import release as R

    releases = list(thrown_by) + [d.release for d in unaccounted
                                  if getattr(d, "release", None) is not None]
    last = max(releases, key=lambda r: r.t, default=None)
    out, changed = [], 0
    for d in unaccounted:
        r = getattr(d, "release", None)
        house = d.reason in HOUSE_SETTLED and r is last
        if r is None or (d.reason != R.REASON and not house):
            out.append(d)
            continue
        asked = []

        def camera():
            if not asked:
                asked.append(follow_fn(r.color, r.t))
            return asked[0]

        # Seen by the overhead coming in, in time to be the throw: that is the
        # stronger evidence, and the camera is not asked unless the stone
        # barely moved. Following a stone past a guard, the camera can lose it
        # for a frame and take the guard (Sunday Skips 09/27 S2 end 6 rock 5).
        seen = entry(frames, r.color, r.t)
        if seen is not None and seen[0].kind == REST \
                and seen[1][0][2] - seen[0].y_m < ENTRY_REST_MIN_RUN_M:
            seen_by_camera = camera()
            if seen_by_camera is None or seen_by_camera.kind != REST:
                seen = None
        if seen is not None:
            o, track = seen
            if o.kind == REST and o.y_m <= BACK_EDGE_Y_M:
                # At the back edge of the view the overhead cannot tell a stone
                # biting the back of the twelve-foot from one that ran out of
                # view there and looks still (Sunday Skips 09/27 S2 end 6 rock
                # 6). It reached here in time, so it crossed the hog line either
                # way: a rest only if the camera saw one.
                seen_by_camera = camera()
                if seen_by_camera is None or seen_by_camera.kind != REST:
                    o = Outcome(THROUGH, o.t, o.x_m, o.y_m, o.samples)
            out.append(R.ran_through(r, o.t, o.x_m, track) if o.kind == THROUGH
                       else R.came_to_rest_at(r, o.t, o.x_m, o.y_m, track))
            changed += 1
            continue
        if d.reason != R.REASON:
            o = camera() if camera_sees_house else None
            if o is not None and o.kind == REST:
                out.append(R.came_to_rest_at(r, o.t, o.x_m, o.y_m))
                changed += 1
            elif o is not None and o.kind == THROUGH:
                out.append(R.ran_through(r, o.t, o.x_m))
                changed += 1
            else:
                out.append(d)   # the house saw its stone; more than a follow says
            continue
        o = camera()
        if o is not None and o.kind == REST:
            out.append(R.came_to_rest_at(r, o.t, o.x_m, o.y_m))
            changed += 1
        elif o is not None and o.kind == THROUGH:
            out.append(R.ran_through(r, o.t, o.x_m))
            changed += 1
        else:
            out.append(d)
    pairs, dropped = {}, []
    for r, a in thrown_by.items():
        if a.t_enter - r.t > THROUGH_MAX_LAG_S and _ran_in(a):
            o = follow_fn(r.color, r.t)
            if o is None or o.kind == HOG:
                dropped.append(a)
                out.append(R.as_delivery(r))
                changed += 1
                continue
        pairs[r] = a
    # Every release still hogged here has had the camera's say already, and
    # the camera did not see its throw arrive.
    claimed = {id(a) for a in pairs.values()} | {id(a) for a in dropped}
    for d in out:
        r = getattr(d, "release", None)
        if d.reason != R.REASON or r is None:
            continue
        for a in arrivals:
            if (id(a) not in claimed and a.color == r.color
                    and THROUGH_MAX_LAG_S < a.t_enter - r.t <= PUSH_MAX_LAG_S
                    and _pushed_in(a)):
                dropped.append(a)
                claimed.add(id(a))
                changed += 1
    if dropped:
        arrivals = [a for a in arrivals if not any(a is x for x in dropped)]
    return arrivals, pairs, out, changed


def follow_lost(lost, follow_fn):
    """`place`'s say for a hog among the rocks the overhead saw at neither end
    (`sidereleases.lost_rocks`), which are found after it has run. A house-only
    overhead, like Cincinnati's, loses every guard short of the house this way.
    Returns ``(lost, changed)``."""
    from curling_score.detect import release as R

    out, changed = [], 0
    for d in lost:
        r = getattr(d, "release", None)
        o = follow_fn(r.color, r.t) if r is not None and d.reason == R.REASON else None
        if o is not None and o.kind == REST:
            out.append(R.came_to_rest_at(r, o.t, o.x_m, o.y_m))
        elif o is not None and o.kind == THROUGH:
            out.append(R.ran_through(r, o.t, o.x_m))
        else:
            out.append(d)
            continue
        changed += 1
    return out, changed
