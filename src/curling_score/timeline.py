"""Assemble the analysed game into a JSON-serialisable timeline.

Positions are in sheet metres with the origin at the tee of the playing house,
``+y`` up-sheet toward the delivery end and ``+x`` to the right facing
down-sheet.
"""

from copy import deepcopy
from datetime import datetime, timezone

from curling_score.game import (aimlines, classify, fartime, hogtime, rules, shots as shots_mod,
                                split, thinking)
from curling_score.game import format as format_mod
from curling_score.geometry import constants as C
from curling_score.ingest.source import watch_url_at

# 9: each shot's "spin" (rpm at release, game/spintime.py).
# 10: each line's "slide", "release_line" and "set" (game/aimlines.py); the
# final line is fitted over 9 ft past the hog line, "final_refused" when it
# could not be; "confirmed" is gone.
SCHEMA_VERSION = 10

# The published clock. A camera game is read on its recording's clock and
# published on the YouTube video's: every moment of the video in it moves by
# the recording's offset, and nothing else does. Every numeric ``*_s`` field a
# document can carry is one or the other (test_every_seconds_field_is_classified).
VIDEO_TIME_KEYS = frozenset({
    "start_s", "end_s", "t_release_s", "t_hog_s", "t_tee_s", "t_far_s", "t_enter_s",
    "t_rest_s", "t_video_s", "read_at_s"})
DURATION_KEYS = frozenset({
    "long_split_s", "long_split_panel_delta_s", "thinking_time_s", "split_s",
    "entry_speed_m_s", "release_speed_m_s", "v_hog_m_s",
    # How far the recording reaches: moved by the document, not by shift_times.
    "recorded_s", "duration_s"})
# Rows whose column is a moment of the video: a shot's track is [t, x, y].
VIDEO_TIME_ROWS = {"track": 0}

# To watch the shot being called and thrown, the video starts this far back
# from the release.
VIDEO_LEAD_IN_S = 5.0
# The overhead camera only sees the last few metres of a 45 m sheet, so the
# stone comes into view long after it left the hand. A rock whose release
# nobody saw is taken to have been released this long before it arrived.
RELEASE_TO_ARRIVAL_S = 15.0

# A doubles game is scheduled for eight ends (R17); an end after that is extra.
SCHEDULED_ENDS = 8


def _broom(b):
    """A `broomtime.TargetBroom` in house metres, or None."""
    if b is None:
        return None
    return {"x": round(float(b.x_m), 4), "y": round(float(b.y_m), 4),
            "seen": round(float(b.seen), 2),
            "confidence": round(float(b.confidence), 3)}


def _line(l):
    """A `linetime.Line` in house metres, or None."""
    if l is None:
        return None
    r = lambda v, n=4: None if v is None else round(float(v), n)
    out = {"start": None if l.start is None else {"x": r(l.start[0]), "y": r(l.start[1], 3)},
           "at_hog": {"x": r(l.at_hog_x), "offset_m": r(l.at_hog_offset)},
           # null, not absent: a doubles rock nobody held a broom for.
           "at_broom": None if l.at_broom_x is None else {"x": r(l.at_broom_x), "miss_m": r(l.miss)},
           "side": l.side, "curl": l.curl,
           "hog_path": [[r(y, 2), r(x, 3)] for y, x in l.hog_path],
           "path": [[r(y, 2), r(x, 3)] for y, x in l.path],
           # [t, y, x], t seconds from the release: the delivery chart's dots.
           "delivery": [[r(t, 2), r(y, 2), r(x, 3)] for t, y, x in getattr(l, "delivery", ())],
           "fit": None if l.fit_n is None else {"n": int(l.fit_n), "rms_m": r(l.fit_rms)},
           "slide": aimlines.aim_json(getattr(l, "slide", None)),
           "release_line": aimlines.aim_json(getattr(l, "release_line", None)),
           "set": aimlines.set_json(getattr(l, "set", None))}
    # A held broom with no final line to read against it: not "no broom held"
    # (at_broom null), but a final line too thin to fit.
    if getattr(l, "final_refused", False):
        out["final_refused"] = True
        if getattr(l, "held_broom", True):
            out["at_broom"] = {"x": None, "miss_m": None}
    # Only a broomless line has one; a line with a broom -- every
    # four-player line -- has none.
    tee = getattr(l, "at_tee_x", None)
    if tee is not None:
        out["at_tee"] = {"x": r(tee)}
    # [t, y, x] like a delivery sample: where the hand let go. Absent when the
    # release was not read, so a line from before it existed reads the same.
    rel = getattr(l, "release", None)
    if rel is not None:
        out["release"] = [r(rel[0], 2), r(rel[1], 2), r(rel[2], 3)]
    return out


def _spin(sp):
    """A `spinfit.Spin`, or None: the rock's rotation in rpm. ``rpm_range`` is
    [lo, hi] for a rock showing under half a turn in view, which is timed
    only that closely; null otherwise."""
    if sp is None:
        return None
    rng = getattr(sp, "rpm_range", None)
    return {"rpm": round(float(sp.rpm), 1), "rpm_avg": round(float(sp.rpm_avg), 1),
            "turns_in_view": round(float(sp.turns_in_view), 2), "samples": int(sp.samples),
            "rpm_range": None if rng is None else [round(float(rng[0]), 1), round(float(rng[1]), 1)]}


def _stone(d) -> dict:
    return {
        "color": d.color,
        "x": round(float(d.x_m), 4),
        "y": round(float(d.y_m), 4),
        "distance_to_tee": round(float((d.x_m**2 + d.y_m**2) ** 0.5), 4),
        "in_house": bool((d.x_m**2 + d.y_m**2) ** 0.5 <= C.IN_HOUSE_MAX_D_M),
        "confidence": round(float(d.confidence), 3),
    }


def _track(dv) -> list:
    """The flight as [[t, x, y], ...], rounded to what the viewer can draw.

    Centimetres and hundredths of a second: finer than the detector's own
    accuracy, and it keeps a four-hour game's tracks to a sensible file size.
    """
    if dv is None or not dv.track:
        return []
    return [
        [round(float(t), 2), round(float(x), 3), round(float(y), 3)]
        for t, x, y in dv.track
    ]


def _delta(delta) -> dict | None:
    """Round the house diff for output, leaving its shape alone."""
    if delta is None:
        return None
    def one(s):
        out = {"color": s["color"], "x": round(float(s["x"]), 4),
               "y": round(float(s["y"]), 4)}
        if "distance_m" in s:
            out |= {"from_x": round(float(s["from_x"]), 4),
                    "from_y": round(float(s["from_y"]), 4),
                    "distance_m": round(float(s["distance_m"]), 3)}
        return out
    return {k: [one(s) for s in delta.get(k, [])]
            for k in ("added", "removed", "moved")}


def _placement(placed, shots) -> dict | None:
    """A `placement.Placement` for output, or None when none was found."""
    if placed is None:
        return None
    pos = lambda s: None if s is None else {
        "color": s[0], "x": round(float(s[1]), 3), "y": round(float(s[2]), 3)}
    first = shots[0] if shots else None
    agrees = None
    if first is not None and not first.missing and not first.color_inferred:
        # The guard's team throws first, so a first rock of the hammer's colour
        # contradicts the placement read (or the shot list).
        agrees = first.color != placed.hammer
    return {"t_s": round(float(placed.t_s), 2), "hammer": placed.hammer,
            "house": pos(placed.house), "guard": pos(placed.guard),
            "power_play": placed.power_play, "complete": placed.complete,
            "agrees_with_shots": agrees}


def build_end(number, house, start_s, end_s, shots, board_score=None, fmt=None,
             placement=None) -> dict:
    """One end: its shots, the house they left, and the board's score for it.

    ``board_score`` is what the wall board says this end was; ``None`` means
    the board could not speak to it. A blank end is not that: nobody scoring
    is a real ``{"red": 0, "yellow": 0}`` read off the board, and the two have
    to stay tellable apart -- an unread end that came out as a zero would be
    inference wearing the board's clothes.

    The detected score is still computed, as ``detected_score``, because the
    disagreement between the two is the only check we have on either.

    ``fmt`` is the :class:`format.GameFormat` this end was played under;
    ``None`` means fours, which is every chart made before doubles existed.

    ``placement`` is doubles' positioned stones (`placement.Placement`); it
    names the hammer.
    """
    fmt = fmt or format_mod.FOURS
    shots = list(shots)
    scoring = shots_mod.scoring_shot(shots)
    final = scoring.stones if scoring else []
    detected_score = rules.score_end(
        [rules.Stone(color=d.color, x=d.x_m, y=d.y_m) for d in final]
    )

    clock = thinking.for_end(shots)

    out_shots = []
    for i, s in enumerate(shots):
        throw = fmt.throw_info(s.number)
        dv = getattr(s, "delivery", None)
        rel = getattr(s, "release", None)
        t_hog, v_hog, far = hogtime.crossing(s), hogtime.speed_at_hog(s), fartime.crossing(s)
        sp = split.long_split(dv, t_hog=t_hog, v_hog=v_hog, far=far)
        t_tee = thinking.tee_crossing(s)
        think = clock.per_shot[i] if i < len(clock.per_shot) else None
        kind, kind_conf = classify.classify_shot(s)
        t_enter = None if dv is None else round(float(dv.t_enter), 2)
        t_thrown = (float(rel.t) if rel is not None
                    else None if t_enter is None else t_enter - RELEASE_TO_ARRIVAL_S)
        out_shots.append(
            {
                "number": s.number,
                "color": s.color,
                "has_hammer": throw.has_hammer,
                "thrower_slot": throw.position_slot,
                "position": fmt.positions[throw.position_slot - 1],
                "rock_of_player": throw.rock_of_player,
                "label": fmt.shot_label(number, s.number),
                "t_rest_s": None if s.missing else round(float(s.t_rest_s), 2),
                "t_enter_s": t_enter,
                # Where to start the video to see the shot being called and
                # thrown, not merely its arrival.
                "t_video_s": (
                    None if t_thrown is None else round(max(0.0, t_thrown - VIDEO_LEAD_IN_S), 2)
                ),
                "confidence": round(float(s.confidence), 3),
                "color_inferred": bool(s.color_inferred),
                "missing": bool(s.missing),
                # For a rock nothing saw, what put it in the end (`shots.Unseen`).
                "unseen": getattr(s, "unseen", None) if s.missing else None,
                "state_known": bool(getattr(s, "state_known", True)),
                "shot_type": kind,
                "shot_type_confidence": round(float(kind_conf), 3),
                "shot_type_source": "auto",
                "reason": None if dv is None else dv.reason,
                "travel_m": None if dv is None else round(float(dv.travel_m), 3),
                "entry_speed_m_s": (
                    None if dv is None else round(float(dv.speed_at()), 3)
                ),
                # Seen leaving the other house. None whenever that camera lost
                # the throw, which is most of what limits the two timings below.
                "t_release_s": None if rel is None else round(float(rel.t), 2),
                "release_speed_m_s": (
                    None if rel is None else round(float(rel.speed_m_s), 3)
                ),
                # "overhead", or "side" where the long camera facing the
                # thrower filled in one that panel lost (`game/sidereleases`).
                "release_source": (
                    None if rel is None else getattr(rel, "source", "overhead")
                ),
                # Where a clip of this rock switches cameras and how long the
                # facing camera keeps it (game/clips.py, practice/clips.py):
                # the throwing hog line from the side view and the speed
                # there, and the far hog line from the destination panel.
                "t_hog_s": None if t_hog is None else round(float(t_hog), 2),
                "v_hog_m_s": None if v_hog is None else round(float(v_hog), 3),
                "t_far_s": None if far is None or far.t is None else round(float(far.t), 2),
                "t_tee_s": None if t_tee is None else round(float(t_tee), 2),
                # True when the crossing -- and so the interval below -- is the
                # typical lag taken off the arrival rather than a sighting.
                "t_tee_estimated": bool(getattr(s, "tee_estimated", False)),
                "long_split_s": (
                    None if sp is None else round(float(sp.seconds), 2)
                ),
                "long_split_baseline_m": (
                    None if sp is None else round(float(sp.baseline_m), 3)
                ),
                # How far the far crossing was reached for, in the PANEL's y
                # units -- 0 when it was observed. Not the old
                # `long_split_extrapolated_m`, which was the throwing end in
                # metres: different end, different units, and old charts still
                # read that one.
                # The panel's own tripwire against the side view's answer, or
                # null when the panel had no reading. While the composite's
                # sources are out of step this measures the desync rather than
                # the detector -- see scripts/ds13/sync_report.py.
                "long_split_panel_delta_s": (
                    None if sp is None or sp.panel_delta is None
                    else round(float(sp.panel_delta), 3)
                ),
                "long_split_far_reach_u": (
                    None if sp is None else round(float(sp.far_reach), 4)
                ),
                "thinking_time_s": (
                    None if think is None else round(float(think), 2)
                ),
                "track": _track(dv),
                "house_delta": _delta(getattr(s, "house_delta", None)),
                "delivered_stone_index": getattr(s, "delivered_stone_index", None),
                "stones": [_stone(d) for d in s.stones],
                # Where the skip held the broom before the rock crossed the
                # tee, in house metres; null when no pad was held still, or the
                # timeline was made without a broom model.
                "target_broom": _broom(getattr(s, "target_broom", None)),
                # Where the rock's thrown line passed the broom, where it sat
                # before the push and where it went; null when not measured.
                "line": _line(getattr(s, "line", None)),
                # How fast the thrower set the rock turning, rpm: the first
                # turn and a quarter from 8 m past the throwing tee, from the
                # camera facing the thrower (game/spintime.py). null when not
                # read: a hogged rock, a fast hit gone after half a turn.
                "spin": _spin(getattr(s, "spin", None)),
            }
        )

    out = {
        "number": number,
        "house": house,
        "start_s": round(float(start_s), 2),
        "end_s": round(float(end_s), 2),
        "hammer": shots_mod.hammer_from_shots(shots),
        # The score is the board's or it is nothing. "scored_from_shot" below
        # stays as it was: it names the shot that settled the house, which is
        # a detection fact and not a score.
        "score": None if board_score is None else dict(board_score),
        "score_source": None if board_score is None else "board",
        "detected_score": detected_score,
        "shots": out_shots,
        "shots_observed": sum(1 for s in shots if not s.missing),
        # Every rock an end holds was thrown. Where the list is shorter than
        # that, the missing ones could not even be placed, and the viewer has
        # to say so rather than present a short end as a whole one.
        "shots_expected": fmt.delivered_per_end,
        "unplaced_shots": max(0, fmt.delivered_per_end - len(shots)),
        "splits_measured": sum(1 for o in out_shots if o["long_split_s"] is not None),
        "thinking_time": {
            **{c: round(v, 2) for c, v in clock.by_color.items()},
            "measured_shots": clock.measured_shots,
            "unmeasured_shots": clock.unmeasured_shots,
            "estimated_shots": clock.estimated_shots,
            "anomalies": clock.anomalies,
        },
        "scored_from_shot": scoring.number if scoring else None,
        "final_stones": [_stone(d) for d in final],
        "scoreboard_agrees": None,
    }
    if fmt.placed_per_team:
        # The house stone's team has the hammer: observed directly, where
        # reading it from the first rock depends on having seen rock 1.
        out["placement"] = _placement(placement, shots)
        if placement is not None:
            out["hammer"] = placement.hammer
        out["hammer_source"] = "first_shot" if placement is None else "placement"
    return out


def _handicap(hc) -> "dict | None":
    """Each team's starting score off an "H" card, or None when neither has
    one -- the form a game records it in."""
    if not isinstance(hc, dict) or not any(int(hc.get(c) or 0) for c in rules.COLORS):
        return None
    return {c: int(hc.get(c) or 0) for c in rules.COLORS}


def board_handicap(block) -> "dict | None":
    """The handicap a document's scoreboard block records, or None."""
    return _handicap(block.get("handicap")) if isinstance(block, dict) else None


def board_agrees(final, detected_final, handicap) -> "bool | None":
    """Whether the board's final matches the detector's. The board's includes
    any handicap -- its rightmost card -- and the stones never saw one, so it
    is taken off first. None while the board has no final."""
    if final is None:
        return None
    hc = _handicap(handicap) or {}
    return {c: final.get(c, 0) - hc.get(c, 0) for c in rules.COLORS} == {
        c: (detected_final or {}).get(c, 0) for c in rules.COLORS}


def build_game(index, start_s, end_s, ends, board=None, fmt=None,
               handicap=None) -> dict:
    """One game, with the board's running score carried across its ends.

    ``board`` is the ``BoardScores`` read off the wall, or None when the board
    could not be read at all. Nothing here falls back to the detected figures:
    they are carried alongside, under ``detected``, purely as the check.

    ``handicap`` is each team's starting score from an "H" card, when the
    caller has only the document's scoreboard block (`board_handicap`); by
    default it is ``board.handicap``. The running score starts from it and the
    game records it, None without one.

    ``fmt`` is the :class:`format.GameFormat` this game was played under; it
    only matters for whether a blank end passes the hammer.
    """
    blank = (fmt or format_mod.FOURS).blank_passes_hammer
    ends = [dict(e) for e in ends]

    # The running total is only meaningful while every end up to here is
    # known. One unread end and everything after it is unknown too -- the
    # board's own for an end played before the recording, whose first end is
    # then end 2 (`segment._played_before`).
    hc = _handicap(handicap if handicap is not None
                   else getattr(board, "handicap", None))
    running = {c: (hc or {}).get(c, 0) for c in rules.COLORS}
    broken = False
    for number in range(1, ends[0]["number"] if ends else 1):
        before = None if board is None else board.per_end.get(number)
        if before is None:
            broken = True
            break
        for c in rules.COLORS:
            running[c] += before.get(c, 0)
    for end in ends:
        if end.get("score") is None:
            broken = True
        if broken:
            end["running"] = None
            continue
        for c in rules.COLORS:
            running[c] += end["score"].get(c, 0)
        end["running"] = dict(running)

    # The rules fix the whole hammer sequence from the first end's hammer and
    # the scores, independently of having seen who threw first in each end --
    # which is where reading it from detected deliveries goes wrong. Comparing
    # the two says whether the end structure hangs together. Those scores are
    # the board's now, so this no longer inherits a detection mistake -- but
    # it can only run as far as the board is known.
    known = []
    for end in ends:
        if end.get("score") is None:
            break
        known.append(end["score"])

    observed = [e.get("hammer") for e in ends[:len(known)]]
    seen = [h for h in observed if h]
    consistent = None
    for end in ends:
        end["hammer_expected"] = None
    if seen:
        expected = rules.hammer_chain(
            seen[0] if observed[0] else rules.first_hammer_given(
                seen[0], observed.index(seen[0]) + 1, known, blank_passes=blank,
            ),
            known, blank_passes=blank,
        )
        for end, want in zip(ends, expected):
            end["hammer_expected"] = want
        consistent = all(
            o == w for o, w in zip(observed, expected) if o
        )

    detected = [e.get("detected_score") or {c: 0 for c in rules.COLORS}
                for e in ends]

    clock = {c: 0.0 for c in rules.COLORS}
    measured = unmeasured = anomalies = estimated = splits = 0
    for end in ends:
        t = end.get("thinking_time") or {}
        for c in rules.COLORS:
            clock[c] += float(t.get(c, 0.0) or 0.0)
        measured += int(t.get("measured_shots", 0) or 0)
        unmeasured += int(t.get("unmeasured_shots", 0) or 0)
        estimated += int(t.get("estimated_shots", 0) or 0)
        anomalies += int(t.get("anomalies", 0) or 0)
        splits += int(end.get("splits_measured", 0) or 0)

    out = {
        "index": index,
        "start_s": round(float(start_s), 2),
        "end_s": round(float(end_s), 2),
        "teams": {c: {"name": None} for c in rules.COLORS},
        "thinking_time": {
            **{c: round(v, 2) for c, v in clock.items()},
            "measured_shots": measured,
            "unmeasured_shots": unmeasured,
            "estimated_shots": estimated,
            "anomalies": anomalies,
        },
        "splits_measured": splits,
        # The board's, and null unless it accounted for every end. What the
        # detector made of the same game sits apart, under "detected", where
        # nobody can mistake it for the score.
        "final": dict(board.final) if board is not None and board.final else None,
        # Each team's starting score off an "H" card -- included in "final"
        # and every "running" -- or None in a game without one.
        "handicap": hc,
        "detected": {
            "score_by_end": [dict(d) for d in detected],
            "final": rules.running_total(detected),
        },
        "hammer_consistent": consistent,
        "ends": ends,
    }
    if (fmt or format_mod.FOURS).placed_per_team:
        plays = {c: [] for c in rules.COLORS}
        for end in ends:
            p = end.get("placement") or {}
            if p.get("power_play"):
                plays[p["hammer"]].append(end["number"])
        out["power_plays"] = plays
        # R17: one power play per team per game, and none in an extra end.
        problems = []
        for c, used in plays.items():
            if len(used) > 1:
                problems.append(f"{c} used {len(used)} power plays (ends {used}); a team has one")
            late = [n for n in used if n > SCHEDULED_ENDS]
            if late:
                problems.append(f"{c} used a power play in an extra end ({late})")
        out["power_play_problems"] = problems
    return out


# The format check (it flags, never overrides). A doubles analysis whose
# complete placement shows in fewer than this share of ends, or whose ends
# offer fourteen or more rocks (counting what the placement dropped), looks
# like fours.
DOUBLES_MIN_PLACED = 0.4
FOURS_MIN_OFFERED = 14
# A fours analysis looks like doubles when its ends offer twelve or fewer
# rocks and three in four offer six or fewer a side.
DOUBLES_MAX_OFFERED = 12
DOUBLES_MAX_A_SIDE = 6
DOUBLES_SHARE = 0.75


def _offered(end) -> int:
    """What detection offered in an end, before the placement took its share.

    ``deliveries_seen`` is counted after the placement's exclusion, which in a
    four-player game analysed as doubles would hide the very rocks that give
    it away. A four-player end has no placement, so nothing is added.
    """
    seen = int(end.get("deliveries_seen", len(end.get("shots") or [])))
    return seen + int((end.get("placement") or {}).get("candidates_dropped", 0))


def format_check(games, fmt) -> dict:
    """Whether the ends look like the format they were analysed as.

    With no ends there is nothing to judge, and the answer is "unknown".
    """
    ends = [e for g in games for e in g.get("ends", [])]
    offered = sorted(_offered(e) for e in ends)
    median = offered[len(offered) // 2] if offered else 0
    out = {"ends": len(ends), "median_offered": median}
    if fmt.placed_per_team:
        found = sum(1 for e in ends if e.get("placement"))
        # Only a complete placement is evidence: a house stone alone is just
        # a stone behind the button, which any game has.
        complete = sum(1 for e in ends if (e.get("placement") or {}).get("complete"))
        out = {**out, "placement_found": found, "placement_complete": complete}
        doubles = bool(ends) and complete / len(ends) >= DOUBLES_MIN_PLACED \
            and median < FOURS_MIN_OFFERED
    else:
        small = sum(1 for e in ends
                    if max((e.get("thrown") or {}).values(), default=99) <= DOUBLES_MAX_A_SIDE)
        doubles = bool(ends) and median <= DOUBLES_MAX_OFFERED \
            and small / len(ends) >= DOUBLES_SHARE
    looks = "unknown" if not ends else "doubles" if doubles else "fours"
    return {**out, "looks_like": looks}



def offset_at(clock, t: float) -> float:
    """How far a moment ``t`` of a camera recording moves to reach the video's
    clock. ``clock`` is a document's clock -- its ``steps`` (``[[camera_from_s,
    offset_s], ...]``) when the video lost time partway, else its one
    ``offset_s`` -- or a bare offset."""
    if isinstance(clock, (int, float)):
        return float(clock)
    steps = clock.get("steps") or [[0.0, clock["offset_s"]]]
    offset = steps[0][1]
    for start, step_offset in steps:
        if t >= start:
            offset = step_offset
    return float(offset)


def clock_offset_for(clock, v: float) -> float:
    """The offset ``offset_at`` gave the moment now at ``v`` on the video's
    clock: the last step whose camera time ``v - offset`` it covers."""
    if isinstance(clock, (int, float)):
        return float(clock)
    steps = clock.get("steps") or [[0.0, clock["offset_s"]]]
    offset = steps[0][1]
    for start, step_offset in steps:
        if v - step_offset >= start:
            offset = step_offset
    return float(offset)


def camera_time(clock, v: float) -> float:
    """The camera recording's moment that ``clock`` puts at ``v`` on the
    video's clock: the inverse of ``offset_at``."""
    return float(v) - clock_offset_for(clock, v)


def shift_times(games: list, clock) -> list:
    """``games`` on the video's clock: a deep copy with every moment of the
    video in it (``VIDEO_TIME_KEYS``, ``VIDEO_TIME_ROWS``) moved by the step of
    ``clock`` it falls in (:func:`offset_at`), rounded to the hundredth, and
    everything else as it was."""
    def move(t):
        return t if t is None else round(t + offset_at(clock, t), 2)

    def walk(o):
        if isinstance(o, dict):
            out = {}
            for k, v in o.items():
                if k in VIDEO_TIME_KEYS and isinstance(v, (int, float)) \
                        and not isinstance(v, bool):
                    out[k] = move(v)
                elif k in VIDEO_TIME_ROWS and isinstance(v, list):
                    col = VIDEO_TIME_ROWS[k]
                    out[k] = [[move(x) if i == col else x for i, x in enumerate(row)]
                              if isinstance(row, list) else deepcopy(row) for row in v]
                else:
                    out[k] = walk(v)
            return out
        if isinstance(o, list):
            return [walk(v) for v in o]
        return o

    return walk(games)

def build_document(video_id, url, sheet, duration_s, calibration, games,
                   window=None, processing_version=None, fmt=None, check=None,
                   clock: dict | None = None, wall_started: float | None = None) -> dict:
    """The whole analysis, ready to write to ``timeline.json``.

    ``window`` is the ``(start_s, end_s)`` of the stream that was analysed when
    the caller asked for only part of it; ``processing_version`` names the
    pipeline and model that produced this, so two documents for one video can
    be told apart. ``fmt`` is the :class:`format.GameFormat` the game was
    played under; a fours document writes no ``format`` block at all, and a
    document without one reads as fours. ``clock`` (``{"kind": "cameras",
    "offset_s", "aligned"[, "steps"]}``) says the games were read on a camera
    recording's clock: they are published on the video's (:func:`offset_at`),
    and the clock is kept in ``source``. With the recording's ``wall_started``
    too, ``source.wall_t0`` is the wall time of the video's t = 0, as the
    clock has it at the recording's start and at its end: a shot outside the
    stream is placed on a neighbouring one by it (service/streamlinks).
    """
    wall_t0 = None
    if clock is not None and wall_started is not None:
        wall_t0 = {"start": round(float(wall_started) - offset_at(clock, 0.0), 3),
                   "end": round(float(wall_started) - offset_at(clock, float(duration_s)), 3)}
    if clock is not None:
        # A camera game: its moments move onto the video's clock before the
        # links to the video are made from them.
        games = shift_times(games, clock)
        duration_s = round(float(duration_s) + offset_at(clock, float(duration_s)), 2)
    games = [dict(g) for g in games]
    for game in games:
        for end in game["ends"]:
            for shot in end["shots"]:
                # Prefer the moment before the throw: a link that lands on the
                # stone already at rest shows the one thing the viewer can
                # already see in the house diagram.
                t = shot.get("t_video_s")
                if t is None:
                    t = shot.get("t_rest_s")
                # Before the stream began (a camera game read from its
                # opening): not in this video at all.
                shot["youtube_url"] = (
                    watch_url_at(video_id, t) if t is not None and t >= 0 else None
                )
    start_s, end_s = window if window else (None, None)
    doc = {
        "schema_version": SCHEMA_VERSION,
        "processing_version": processing_version,
        "source": {
            "url": url,
            "video_id": video_id,
            "sheet": sheet,
            "duration_s": round(float(duration_s), 2),
            "analysed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "window": {
                "start_s": None if start_s is None else round(float(start_s), 2),
                "end_s": None if end_s is None else round(float(end_s), 2),
            },
        },
        "calibration": calibration,
        "games": games,
    }
    if clock is not None:
        doc["source"]["clock"] = dict(clock)
    if wall_t0 is not None:
        doc["source"]["wall_t0"] = wall_t0
    fmt = fmt or format_mod.FOURS
    if fmt is not format_mod.FOURS:
        # Written only when it says something: a four-player timeline stays
        # byte-for-byte what it was, and a missing block reads as fours.
        doc["format"] = fmt.to_json()
        if check is not None:
            doc["format"]["check"] = check
    elif check is not None and check.get("looks_like") not in (fmt.name, "unknown"):
        doc["format_warning"] = (
            f"analysed as {fmt.name}, but the ends look like "
            f"{check['looks_like']}: a median of {check['median_offered']} rocks "
            f"offered across {check['ends']} ends")
    return doc


def shot_identity(shot: dict) -> int:
    """The number a shot was detected with, which is what overrides key on.

    Moving a shot renumbers everything around it, so the displayed ``number``
    can drift from the one its corrections are filed under; ``id`` keeps the
    original where that has happened.
    """
    return int(shot.get("id", shot["number"]))


def end_identity(end: dict) -> int:
    """The number an end was detected with, which is what overrides key on.

    Trimming the practice off the front renumbers every end that survives, so
    the displayed ``number`` drifts from the one corrections were filed under;
    ``id`` keeps the original where that has happened. Same bargain as
    :func:`shot_identity`, one level up.
    """
    return int(end.get("id", end["number"]))


def _reorder(shots: list) -> list:
    """Honour ``before`` on any shot: it was thrown before the shot named.

    A blank appended to the end of a short end is the filler's best guess at
    where an unseen rock went. When the charter knows better -- the video shows
    two guards before the first rock we saw -- they move it, and this is the
    move. Shots are placed in the order of their original numbers so two moved
    before the same target keep their relative order.
    """
    moved = [s for s in shots if isinstance(s.get("before"), int)
             and s["before"] != shot_identity(s)]
    if not moved:
        return shots
    ids = {shot_identity(s) for s in shots}
    moved = [s for s in moved if s["before"] in ids]
    if not moved:
        return shots
    out = [s for s in shots if s not in moved]
    for s in sorted(moved, key=shot_identity):
        at = next((i for i, o in enumerate(out)
                   if shot_identity(o) == s["before"]), len(out))
        out.insert(at, s)
    return out


def _true_colours(wanted) -> set:
    return ({c for c in rules.COLORS if wanted.get(c) is True}
            if isinstance(wanted, dict) else set())


def _swapped(end: dict, patch, fmt) -> dict:
    """Which teams swapped roles this end: the document's own say
    (``end["roles_swapped"]``, the game's switched ends as api.game_doc
    serves them) and an end-level override's, together.

    Only a format whose two players can trade roles honours either; anything
    else -- a four-player chart, a value that is not the expected shape -- is
    no swap at all. Only true values count, so turning a swap off is the same
    as never having set it, and an override can add a swap to an end but never
    take away one the game holds.
    """
    if not fmt.swappable:
        return {}
    wanted = _true_colours(end.get("roles_swapped"))
    if isinstance(patch, dict):
        wanted |= _true_colours(patch.get("roles_swapped"))
    return {c: True for c in rules.COLORS if c in wanted}


def _assign_throwers(shots, end_number, fmt, swapped, short=frozenset()) -> None:
    """Who threw each rock of an end whose order did not change.

    A role swap moves the thrower fields and the label, never the number, the
    colour or the hammer. So does a team of three (``short``, its colours):
    its rocks go by the format's three-player table.
    """
    for s in shots:
        n = s.get("number")
        if not isinstance(n, int) or not 1 <= n <= fmt.delivered_per_end:
            continue
        swap = bool(swapped.get(s.get("color")))
        few = s.get("color") in short
        t = fmt.throw_info(n, swapped=swap, short=few)
        s["thrower_slot"] = t.position_slot
        s["position"] = fmt.positions[t.position_slot - 1]
        s["rock_of_player"] = t.rock_of_player
        s["label"] = fmt.shot_label(end_number, n, swapped=swap, short=few)


def _renumber(shots: list, end_number: int, patched: set, fmt=None, swapped=None,
              short=frozenset()) -> None:
    """Give a reordered end its numbers, throwers and labels afresh.

    Everything a shot's number implies follows it: who threw it, which of
    their two rocks it was, whether it is the hammer. Blanks take their colour
    from the alternation around them, since that colour was only ever
    inferred; a detected rock keeps the colour it was seen with, and so does
    any shot whose colour the charter set by hand.

    ``fmt`` is the :class:`format.GameFormat` the end was played under; ``None``
    means fours. ``swapped`` names the teams that traded roles this end
    (doubles). ``short`` names the teams that played with three.
    """
    fmt = fmt or format_mod.FOURS
    swapped = swapped or {}
    anchors = [(i, s["color"]) for i, s in enumerate(shots)
               if not s.get("color_inferred") or shot_identity(s) in patched]
    for i, s in enumerate(shots):
        s["id"] = shot_identity(s)
        s["number"] = i + 1
        if s.get("color_inferred") and anchors and shot_identity(s) not in patched:
            j, color = min(anchors, key=lambda a: abs(a[0] - i))
            s["color"] = color if (i - j) % 2 == 0 else rules.other_color(color)
        swap = bool(swapped.get(s["color"]))
        few = s["color"] in short
        t = fmt.throw_info(i + 1, swapped=swap, short=few)
        s["has_hammer"] = t.has_hammer
        s["thrower_slot"] = t.position_slot
        s["position"] = fmt.positions[t.position_slot - 1]
        s["rock_of_player"] = t.rock_of_player
        s["label"] = fmt.shot_label(end_number, i + 1, swapped=swap, short=few)


# A team concedes the game when it does not have enough rocks left to tie or
# win (the user, 2026-10-17): 10/15 Thursday Mens sheet 2's 7 pm game stopped
# after rock 13 of its last end, red two down with one rock to come, and the
# players cleared the house and left. An end seen for less than half of it is
# too little to say where it stopped -- a scrap after a game, a fragment.
CONCEDE_MIN_SEEN = 0.5


def concede(end: dict, score_before: dict | None, fmt=None) -> bool:
    """Whether a game's last ``end`` was conceded, and if so mark it so: the
    rocks after its last one seen were never thrown. Changes ``end`` in place.

    It was, when the team behind going into it (``score_before``) had fewer
    rocks to come, after the last rock seen, than the points it needed to
    tie. The blanks the filler put in a long pause only because a rock might
    have gone there (`shots.Unseen` ``gap``) give way, so the rocks seen run
    on from each other and the rest are ``not_thrown``; a blank the sheet's
    stones or the colours proved was thrown stays missing. The rocks are
    renumbered as a reordered end is (`_renumber`), the old numbers kept in
    ``id``. A tied game, a game with no score, an end with nothing after its
    last rock seen, or one seen for less than ``CONCEDE_MIN_SEEN`` is left as
    it was.
    """
    fmt = fmt or format_mod.FOURS
    shots = list(end.get("shots") or [])
    seen = [i for i, s in enumerate(shots) if not s.get("missing")]
    if not seen or len(seen) < CONCEDE_MIN_SEEN * fmt.delivered_per_end or not score_before:
        return False
    behind = min(rules.COLORS, key=lambda c: score_before.get(c, 0))
    deficit = max(score_before.get(c, 0) for c in rules.COLORS) - score_before.get(behind, 0)
    kept = [s for s in shots[:seen[-1] + 1]
            if not (s.get("missing") and s.get("unseen") == "gap")]
    kept_ids = {id(s) for s in kept}
    rest = [s for s in shots if id(s) not in kept_ids]
    if deficit <= 0 or not rest:
        return False
    colour, left = kept[-1]["color"], 0
    for _ in rest:
        colour = rules.other_color(colour)
        left += colour == behind
    if left >= deficit:
        return False
    for s in rest:
        s.update(shot_type="not_thrown", shot_type_source="conceded", unseen="conceded")
    end["shots"] = kept + rest
    _renumber(end["shots"], end["number"], set(), fmt)
    end["conceded_after"] = len(kept)
    end["problems"] = ([p for p in end.get("problems") or [] if "deliveries, an end has" not in p]
                       + [f"conceded after rock {len(kept)}"])
    end["complete"] = not any(s.get("missing") for s in kept)
    return True


# A pair of blanks the filler put in a pause between two rocks (`shots.Unseen`
# "gap") says two rocks were thrown in it, so the pause runs some three of the
# end's intervals; the filler takes 1.7, because where else they could have
# gone is beyond one end's sight. The next end shows it: its rock 1 comes as
# much later after this end's last rock seen as the rocks thrown after it took.
# 11/17 Tuesday Super League sheet 1 end 6: a red flash after a 1.79x pause was
# charted as rock 16 with 14 and 15 blank; the user: it was rock 14. End 7
# began 172 s after it stopped, the game's other ends 26-41 s after theirs.
# Over the hosted charts (12/12) a complete end runs two of its intervals over
# the game's usual changeover 1.2% of the time; the three ends with this fault
# ran 2.2, 3.0 and 3.4 over, the gap blanks with an ordinary tail 0.9 at most.
# With fewer changeovers than this, what is usual is not known.
TAIL_MIN_CHANGEOVERS = 3


def _time(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and v == v else None


def _upper_median(values: list) -> float:
    """The middle value, the higher of two -- as `shots._fill_short_end` takes it."""
    return sorted(values)[len(values) // 2]


def _changeover(end: dict, next_end: dict) -> float | None:
    """Seconds from ``end``'s last rock seen stopping to ``next_end``'s rock 1
    being thrown; None when either was not seen."""
    rests = [_time(s.get("t_rest_s")) for s in end.get("shots") or [] if not s.get("missing")]
    rests = [t for t in rests if t is not None]
    first = (next_end.get("shots") or [None])[0]
    if not rests or first is None or first.get("missing"):
        return None
    thrown = _time(first.get("t_release_s"))
    return None if thrown is None else thrown - rests[-1]


def _gap_pairs(shots: list, step: float) -> list:
    """Each pair of gap blanks in ``shots``, with how many rocks the pause it
    stands in could hold: the pause less one interval of its own, in
    intervals. A pause without a timed rock on both sides holds whatever it
    is asked to -- nothing here can say otherwise."""
    timed = [(i, _time(s.get("t_enter_s"))) for i, s in enumerate(shots)
             if not s.get("missing")]
    timed = [(i, t) for i, t in timed if t is not None]
    out, i = [], 0
    while i < len(shots):
        if not (shots[i].get("missing") and shots[i].get("unseen") == "gap"):
            i += 1
            continue
        j = i
        while j < len(shots) and shots[j].get("missing") and shots[j].get("unseen") == "gap":
            j += 1
        before = next((t for k, t in reversed(timed) if k < i), None)
        after = next((t for k, t in timed if k >= j), None)
        holds = (float("inf") if before is None or after is None
                 else (after - before) / step - 1.0)
        out += [(shots[k:k + 2], holds) for k in range(i, j - 1, 2)]
        i = j
    return out


def _recharge(end: dict, shot: dict, after: dict | None) -> None:
    """``shot``'s thinking time afresh, now that ``after`` is the rock before
    it -- from that rock coming to rest to this one crossing the tee, as
    `thinking.for_end` reads it -- with the end's clock to match."""
    started = None if after is None or after.get("missing") else _time(after.get("t_rest_s"))
    stopped = None if shot.get("missing") else _time(shot.get("t_tee_s"))
    secs, odd = None, False
    if started is not None and stopped is not None:
        secs = stopped - (started + thinking.GRACE_S)
        odd = secs < 0
        secs = round(max(secs, 0.0), 2)
    old = shot.get("thinking_time_s")
    shot["thinking_time_s"] = secs
    clock = end.get("thinking_time")
    if not isinstance(clock, dict):
        return
    for value, sign in ((old, -1), (secs, 1)):
        if value is None:
            clock["unmeasured_shots"] = clock.get("unmeasured_shots", 0) + sign
            continue
        clock["measured_shots"] = clock.get("measured_shots", 0) + sign
        clock["estimated_shots"] = (clock.get("estimated_shots", 0)
                                    + sign * bool(shot.get("t_tee_estimated")))
        if shot.get("color") in rules.COLORS:
            clock[shot["color"]] = round(clock.get(shot["color"], 0.0) + sign * value, 2)
    clock["anomalies"] = clock.get("anomalies", 0) + odd


def tail_room(ends: list, fmt=None) -> list:
    """Move a game's gap blanks to the ends of their ends where the quiet after
    them says that is where the rocks were thrown; returns the numbers of the
    ends changed.

    A pair moves when the pause it stands in could not hold two rocks and the
    quiet after the end's last rock seen -- its changeover, less the game's
    usual -- could, counted in the end's own intervals between rocks, and the
    blanks already after that rock taking their room first. The pairs in the
    shortest pauses go first. The end is renumbered as a reordered one is
    (`_renumber`, the old numbers kept in ``id``), the rock the house was
    scored from keeps its place in ``scored_from_shot``, and a rock whose
    predecessor changed has its thinking time charged afresh. A game's last
    end has no changeover to read and is left as it is; so is every end of a
    game with fewer than `TAIL_MIN_CHANGEOVERS` known.
    """
    fmt = fmt or format_mod.FOURS
    quiet = [_changeover(a, b) for a, b in zip(ends, ends[1:])]
    known = [q for q in quiet if q is not None]
    if len(known) < TAIL_MIN_CHANGEOVERS:
        return []
    usual = _upper_median(known)
    changed = []
    for end, q in zip(ends, quiet):
        shots = end.get("shots") or []
        if q is None or not any(s.get("unseen") == "gap" for s in shots):
            continue
        entered = [_time(s.get("t_enter_s")) for s in shots if not s.get("missing")]
        entered = [t for t in entered if t is not None]
        steps = [b - a for a, b in zip(entered, entered[1:])]
        if len(steps) < 2:
            continue
        step = _upper_median(steps)
        if step <= 0:
            continue
        last = max(i for i, s in enumerate(shots) if not s.get("missing"))
        room = (q - usual) / step - sum(1 for s in shots[last + 1:] if s.get("missing"))
        moving = []
        for pair, holds in sorted(_gap_pairs(shots, step), key=lambda p: p[1]):
            if holds >= len(pair) or room < len(pair):
                break
            moving += pair
            room -= len(pair)
        if not moving:
            continue
        number_was = {id(s): s["number"] for s in shots}
        before = {id(b): a for a, b in zip(shots, shots[1:])}
        gone = {id(s) for s in moving}
        reordered = [s for s in shots if id(s) not in gone] + moving
        for s in moving:
            s["unseen"] = "tail"
        _renumber(reordered, end["number"], set(), fmt)
        for i, s in enumerate(reordered):
            after = reordered[i - 1] if i else None
            if before.get(id(s)) is not after:
                _recharge(end, s, after)
        scored = end.get("scored_from_shot")
        end["scored_from_shot"] = next(
            (s["number"] for s in reordered if number_was[id(s)] == scored), scored)
        end["shots"] = reordered
        end["moved_to_tail"] = len(moving)
        changed.append(end["number"])
    return changed


def apply_overrides(document: dict, overrides: dict) -> dict:
    """Layer hand corrections over the detected timeline.

    Overrides are keyed ``"<game>.<end>.<shot>"`` for a shot, or
    ``"<game>.<end>"`` for the end (doubles' ``roles_swapped``), so
    re-running the analysis never destroys work someone did by hand. A shot
    patch may carry ``before``, naming the shot this one was actually thrown
    before; the end is then put in that order and renumbered, with the
    original numbers kept in ``id`` so the keys still resolve.
    """
    fmt = format_mod.of_document(document)
    short = format_mod.short_handed_of(document)
    patches: dict[tuple[int, int], dict[int, dict]] = {}
    end_patches: dict[tuple[int, int], dict] = {}
    for key, patch in (overrides or {}).items():
        try:
            parts = [int(part) for part in key.split(".")]
        except ValueError:
            continue
        if len(parts) == 3:
            patches.setdefault((parts[0], parts[1]), {})[parts[2]] = patch
        elif len(parts) == 2:
            end_patches[(parts[0], parts[1])] = patch
    for game in document.get("games", []):
        for end in game["ends"]:
            ident = (game["index"], end_identity(end))
            here = patches.get(ident, {})
            for shot in end["shots"]:
                patch = here.get(shot_identity(shot))
                if patch is not None:
                    shot.update(patch)
                    shot["corrected"] = True
            swapped = _swapped(end, end_patches.get(ident), fmt)
            ordered = _reorder(end["shots"])
            if ordered is not end["shots"]:
                colour_set = {s for s, p in here.items() if "color" in p}
                _renumber(ordered, end["number"], colour_set, fmt, swapped, short)
                end["shots"] = ordered
            elif swapped or short:
                # A team of three is credited by colour, so a rock recoloured
                # onto or off it changes hands even where nothing moved.
                _assign_throwers(end["shots"], end["number"], fmt, swapped, short)
            if swapped:
                end["roles_swapped"] = swapped
    return document


def assign_short_handed(document: dict) -> dict:
    """Credit a team of three's rocks 3/3/2 (format.short_throw_table).

    Which teams played with three is not the pipeline's to know: api.game_doc
    writes it into the format block from the game's record, then calls this.
    Edits and returns the document it is given; one that does not say is
    left alone.
    """
    short = format_mod.short_handed_of(document)
    if not short:
        return document
    fmt = format_mod.of_document(document)
    for game in document.get("games", []):
        for end in game.get("ends", []):
            _assign_throwers(end.get("shots") or [], end["number"], fmt, {}, short)
    return document


def apply_switched_ends(document: dict, marks: dict | None) -> dict:
    """Credit the ends a doubles pair threw the other way round.

    ``marks`` is ``Source.switched_ends``: per colour, ``{"ends": [...]}``,
    the ends by the number they were detected with (:func:`end_identity`), so
    a practice trim that renumbers the game moves nothing. Each such end gets
    ``roles_swapped`` -- the field a chart's role swap writes, which
    apply_overrides and the viewer's layout both honour, so a later
    renumbering keeps the switch -- and its rocks change hands. Edits and
    returns the document it is given. A format whose players cannot trade
    roles, a colour, entry or end that is not what is expected, and an end the
    game does not have are all left alone.
    """
    fmt = format_mod.of_document(document)
    if not fmt.swappable or not isinstance(marks, dict):
        return document
    wanted = {}
    for colour in rules.COLORS:
        entry = marks.get(colour)
        ends = entry.get("ends") if isinstance(entry, dict) else None
        if not isinstance(ends, list):
            continue
        for n in ends:
            if isinstance(n, int) and not isinstance(n, bool):
                wanted.setdefault(n, set()).add(colour)
    if not wanted:
        return document
    for game in document.get("games", []):
        for end in game.get("ends", []):
            colours = wanted.get(end_identity(end))
            if not colours:
                continue
            swapped = {c: True for c in rules.COLORS
                       if c in colours or c in _true_colours(end.get("roles_swapped"))}
            end["roles_swapped"] = swapped
            _assign_throwers(end.get("shots") or [], end["number"], fmt, swapped)
    return document


# What one player's report needs of a rock somebody else threw: who threw it
# and whether it was seen -- enough for the browser to number the end and
# attribute every rock -- and none of the tracks and lines that make a
# timeline heavy.
_OTHER_ROCK_FIELDS = ("id", "number", "color", "color_inferred", "thrower_slot",
                      "position", "rock_of_player", "has_hammer", "missing",
                      "state_known", "shot_type", "shot_type_source", "label",
                      "corrected")


def slot_of(shot: dict, fmt) -> int | None:
    """Which of its team's players threw `shot`, counting from 1. Documents
    older than `thrower_slot` are read by position name; None when neither
    says."""
    slot = shot.get("thrower_slot")
    if isinstance(slot, int) and not isinstance(slot, bool):
        return slot
    try:
        return fmt.positions.index(shot.get("position")) + 1
    except ValueError:
        return None


def for_player(document: dict, color: str, slot: int) -> dict:
    """`document`, already graded, cut down to what one player's report reads.

    Edits and returns the document it is given. The player's own rocks are
    kept whole. Everyone else's keep only who threw them, plus the stones of
    the last rock read before each of the player's -- the house that rock was
    thrown into, which the viewer's buildGameView hands on as
    `stones_before` and the curl figure looks for a struck stone in.

    `before` is dropped from every rock. apply_overrides has already put the
    end in that order and renumbered it, but leaves the field on the rock; the
    browser, given no overrides, would read it as a move still to make and
    renumber the end again without the hand-set colours and role swaps.
    """
    fmt = format_mod.of_document(document)
    document.pop("calibration", None)
    for game in document.get("games", []):
        for end in game.get("ends", []):
            end.pop("final_stones", None)
            if "shots" not in end:
                continue
            shots = end["shots"]
            mine = [s.get("color") == color and slot_of(s, fmt) == slot for s in shots]
            # buildGameView's walk: the house moves on only at a rock that was
            # seen and whose house was read.
            houses, last = set(), None
            for i, s in enumerate(shots):
                if mine[i] and last is not None:
                    houses.add(last)
                if not s.get("missing") and s.get("state_known") is not False:
                    last = i
            out = []
            for i, s in enumerate(shots):
                s.pop("before", None)
                if mine[i]:
                    out.append(s)
                    continue
                kept = {k: s[k] for k in _OTHER_ROCK_FIELDS if k in s}
                if i in houses and "stones" in s:
                    kept["stones"] = s["stones"]
                out.append(kept)
            end["shots"] = out
    return document


# Why a game's board scores were left off its ends. The board is keyed by the
# real end number on each card; detection numbers the blocks it found. Nothing
# in the document says how many leading blocks were practice, so the two
# numberings can only be assumed equal -- and this design does not assume.
BOARD_ALIGNMENT_UNKNOWN = (
    "the game opens with an end short of a full end, so it may be "
    "practice, and the board does not account for every detected end -- which "
    "end each card belongs to cannot be settled without a start time"
)
# The same reason as four-player documents have always worded it. Kept word
# for word, because a fours timeline must stay byte-identical to what it was
# before there were formats; any other format gets the wording above, since
# a doubles end is ten delivered rocks, not sixteen.
_BOARD_ALIGNMENT_UNKNOWN_FOURS = (
    "the game opens with an end short of a full sixteen rocks, so it may be "
    "practice, and the board does not account for every detected end -- which "
    "end each card belongs to cannot be settled without a start time"
)


def board_per_end(board: dict | None) -> dict | None:
    """A board block's per-end scores, keyed by real end number, or None.

    The analyser writes the keys as strings, because JSON has no others, and
    a document round-tripped through a file brings them back the same way.
    Both are accepted here so a caller never has to care. None means the
    block cannot speak to individual ends at all, and its scores are then
    left exactly as they were.
    """
    per_end = (board or {}).get("per_end")
    if not isinstance(per_end, dict):
        return None
    out = {}
    for key, score in per_end.items():
        try:
            out[int(key)] = score
        except (TypeError, ValueError):
            return None
    return out


# An end in which nobody threw: rocks left sitting in a house -- pushed back
# after a game, set out before one, cleared away -- long enough to clear
# MIN_END_S. Monday sheet 3's ninth end, 2026-09-28, saw one delivery and no
# release. A clean-up can push enough stones about to offer many deliveries,
# though: 10/01 doubles sheet 5's eighth end, flagged twice, offered eleven,
# kept two and saw no release. Of 569 hosted ends on 2026-10-02, 8 saw no
# release: 7 were a game's last end, keeping 0-3 rocks, and none was a real
# end. The thrower's panel can still miss every release of a real one, so it
# is the rocks kept that decide: no more than half an end.
#
# And no end is one or two rocks (the user, flagging that eighth end): a last
# end that kept so few is the stream running out, or the next draw's first
# rocks (09/29 Supper sheet 4), not this game's end.
NOTHING_THROWN_MAX_DELIVERIES = 2
NOT_AN_END_MAX_ROCKS = 2


def nothing_thrown(end: dict) -> bool:
    """Whether a built end is not an end -- rocks in a house, a clean-up, a
    stray rock or two: two rocks kept or fewer, or no release seen and at
    most half an end kept. Only ever asked of a game's last ends; an end
    built without the counts is kept."""
    delivered, released = end.get("deliveries_seen"), end.get("releases_seen")
    if released is None or delivered is None:
        return False
    if released == 0 and delivered <= NOTHING_THROWN_MAX_DELIVERIES:
        return True
    kept = sum(1 for s in end.get("shots") or () if not s.get("missing"))
    if kept <= NOT_AN_END_MAX_ROCKS:
        return True
    return released == 0 and kept <= end.get("shots_expected", C.STONES_PER_END) // 2


# A practice session is not a game. Four were published as games in the week to
# 2026-10-06: two people throwing both colours (10/04 doubles sheet 1), one
# person alone after the league game (10/02 Friday sheet 5) and both 10/04
# Sunday Afternoon sheet 5 "games". None showed a board card all session -- nobody
# keeps score in practice -- and none kept more than 81% of its ends' rocks,
# since practice throws come in any number, of either colour, in any order. Of
# 127 games those two together pick out the four and six one- or two-end scraps
# of stones pushed about, and no real game: 17 real games read no card, from a
# board the reader could not read, and all kept 85% or more; the one real game
# that kept less (83%) had its board posted.
PRACTICE_MAX_KEPT = 0.85


def is_practice(game: dict) -> bool:
    """Whether a finished game was practice: no board card all game, and under
    ``PRACTICE_MAX_KEPT`` of its ends' rocks kept."""
    ends = game.get("ends") or []
    if not ends or ((game.get("scoreboard") or {}).get("per_end")):
        return False
    expected = sum(e.get("shots_expected", C.STONES_PER_END) for e in ends)
    kept = sum(1 for e in ends for s in e.get("shots") or () if not s.get("missing"))
    return kept < PRACTICE_MAX_KEPT * expected


def game_summary(game: dict) -> dict:
    """What a worker tells the service about a game: where it is, how many
    ends, and -- only when it was -- that it was practice."""
    out = {"index": game["index"], "start_s": game["start_s"], "end_s": game["end_s"],
           "ends": len(game["ends"])}
    if game.get("practice"):
        out["practice"] = True
    return out


def reads_short(end: dict) -> bool:
    """Whether an end is short of a full end, as the practice guard and the
    trim have always counted it: the shots listed, blanks included.

    An end a stream joined late lists a blank for every rock it missed, so it
    is always full length. A practice block at a stream's start is joined late
    too, though, and padding must not switch the guard off: past
    `shots.MAX_FILL` -- where the short-end filler never padded -- its leading
    blanks are not counted, so it reads exactly as short as it did before."""
    listed = len(end.get("shots") or [])
    lead = int(end.get("joined_late") or 0)
    if lead > shots_mod.MAX_FILL:
        listed -= lead
    return listed < end.get("shots_expected", C.STONES_PER_END)


def _board_fits_as_numbered(ends: list, fmt=None) -> bool:
    """Whether the board's scores, attached by detected end number, fit the
    detected ends at least as well as they would one end either way.

    One end later is a practice block in front: each card then belongs to
    the end after its own. One end earlier is a stream that came up inside
    end 2 (10/15 Thursday Morning), each card a block ahead. A numbering's
    fit counts two things per card: its score equals the stones' score for
    that end, and it hands the hammer on the way the next end was thrown
    (`rules.next_hammer`, with the format's blank rule). The hammer is the
    sturdier of the two -- the stones misread an end now and then, and one
    misread blank once lined the stones up with the cards a block ahead
    (10/27 Super League S5). Either other numbering fitting strictly better
    says this one is off; a tie, or no evidence at all, leaves it."""
    blank_passes = (fmt or format_mod.FOURS).blank_passes_hammer
    board = [e.get("score") if e.get("score_source") == "board" else None for e in ends]
    stones = [e.get("detected_score") for e in ends]
    hammers = [e.get("hammer") for e in ends]

    def same(a, b):
        return (isinstance(a, dict) and isinstance(b, dict)
                and int(a.get("red") or 0) == int(b.get("red") or 0)
                and int(a.get("yellow") or 0) == int(b.get("yellow") or 0))

    def hands_on(score, i):
        if not (0 <= i and i + 1 < len(hammers)) or not (hammers[i] and hammers[i + 1]):
            return False
        try:
            return rules.next_hammer(hammers[i], score, blank_passes) == hammers[i + 1]
        except ValueError:
            return False

    def fits(shift):
        n = 0
        for i, b in enumerate(board):
            j = i + shift
            if b is None or not 0 <= j < len(ends):
                continue
            n += same(b, stones[j]) + hands_on(b, j)
        return n

    here = fits(0)
    return here >= fits(1) and here >= fits(-1)


def settle_board_scores(ends: list, block: dict, highest_end: int,
                        fmt=None) -> bool:
    """Whether the board's scores may stay on these ends. Fails closed.

    The board's numbering is the real game's; ours is whatever detection cut
    out of the stream, practice and all. The two agree only when nothing but
    the game was detected, and one leading practice block silently moves
    every score one end early -- confidently wrong, which is worse than the
    inferred score this design removed.

    Two signs together say the alignment is doubtful. The first is the
    practice signature :func:`trim_to_start` already trusts: a leading end
    short of a full sixteen rocks. The second is a board that cannot account
    for every detected end -- if it names an end for every block we found,
    there is no room for a practice block in front of them. Doubtful means
    the scores come back off: the viewer can say the board could not be
    placed, which is true, where a plausible score would not be.

    Both conditions are recorded on ``block`` either way, because "the board
    did not account for every end" was previously visible only as a
    suppressed ``final``, where it read as ordinary conservatism.

    A short first end the stream *joined late* is the exception (the user's
    rule, 2026-12-12): a league game often starts before its stream opens,
    and missing its first rocks must not keep the board from being read. A
    practice block at the stream's start is joined late too, though, so the
    board stays as numbered only while it fits the stones at least as well
    as numbered one end either way, by score and by who threw last
    (:func:`_board_fits_as_numbered`).

    ``fmt`` is the game's :class:`format.GameFormat` (None is fours); it only
    words the reason. The short-end test reads each end's ``shots_expected``.
    """
    covers_every_end = int(highest_end) >= (ends[-1]["number"] if ends else 0)
    first_short = bool(ends) and reads_short(ends[0])
    block["accounts_for_every_end"] = covers_every_end
    if (covers_every_end or not first_short
            or (int(ends[0].get("joined_late") or 0) and _board_fits_as_numbered(ends, fmt))):
        block["scores_withheld"] = None
        return True
    block["scores_withheld"] = (
        _BOARD_ALIGNMENT_UNKNOWN_FOURS
        if (fmt or format_mod.FOURS).name == format_mod.FOURS.name
        else BOARD_ALIGNMENT_UNKNOWN)
    for end in ends:
        end["score"] = None
        end["score_source"] = None
    return False


def trim_to_start(document: dict, start_s: float | None) -> dict:
    """Drop the pre-game practice that the submitter's start time sits behind.

    Club streams open with practice: twenty minutes of players sliding rocks
    before the first end. The sheet never sits empty for ``GAME_GAP_S`` while
    that is going on, so :func:`segment.segment_games` cannot call it a
    separate game, and each block of it clears ``MIN_END_S``, so it arrives as
    leading ends -- numbered, scored, and pushing the real first end down the
    board. "Game starts at" is the one thing we know that the profile does
    not, and this is where it is spent.

    Only *leading* ends go, and only while two things hold: the end begins
    before ``start_s``, and it is short of a full sixteen rocks. The second is
    the guard. A time typed into a box is a guess; sixteen delivered rocks are
    an end, whatever the guess said, and stopping there means a start time
    given too late leaves a fat chart rather than an amputated one. A game
    always keeps at least one end, so a time past the whole game shows it all.

    Per chart, not per run: the run's document stays pristine, and two charts
    of the same game made from different start times each get their own view.
    """
    if start_s is None:
        return document
    document = deepcopy(document)
    fmt = format_mod.of_document(document)
    for i, game in enumerate(document.get("games", [])):
        ends = game.get("ends") or []
        drop = 0
        while drop < len(ends) - 1:
            end = ends[drop]
            if float(end["start_s"]) >= start_s:
                break
            if not reads_short(end):
                break
            drop += 1
        board = game.get("scoreboard")
        if drop == 0:
            # Nothing to amputate. But the guard just refused to drop
            # anything for the same reason a trim would have stopped where
            # it did: it takes this detected end to be the game's real
            # first one. That is exactly the fact a withheld board score was
            # waiting on -- analyze.py could not rule out a practice block
            # in front, and now the submitter's own start time has -- so a
            # withheld board still gets rekeyed here, just without the
            # renumbering a genuine trim would also have done. A board that
            # was never withheld has nothing to gain from this, and is left
            # alone rather than rebuilt for no reason.
            if not (isinstance(board, dict) and board.get("scores_withheld")):
                continue
            kept = [dict(e) for e in ends]
        else:
            kept = [dict(e) for e in ends[drop:]]
            for number, end in enumerate(kept, start=1):
                end["id"] = end_identity(end)
                end["number"] = number
                end["shots"] = [dict(s) for s in end["shots"]]
                for s in end["shots"]:
                    s["label"] = fmt.shot_label(number, s["number"])
        # Everything a game totals -- the running score, the hammer chain, the
        # clock, what the detector made of it -- was totalled over the practice
        # too, so rebuild rather than patch. Keys build_game does not own (the
        # scoreboard block) survive.
        # The board is keyed by the *real* end number printed on each card,
        # and :mod:`analyze` could only attach it by detected end number --
        # which the practice block in front had already shifted. Dropping the
        # practice is what settles the alignment: the first end kept here is
        # the game's first real end, so each kept end's score is re-derived
        # from the surviving board block rather than carried over. Without
        # this the shift merely becomes invisible, which is worse.
        per_end = board_per_end(board)
        unread = None
        if per_end is not None:
            for end in kept:
                score = per_end.get(end["number"])
                if not isinstance(score, dict):
                    score = None
                end["score"] = None if score is None else dict(score)
                end["score_source"] = None if score is None else "board"
            # Same root cause as the scores, one level up: the ends the
            # board never posted are numbered the same way, so the key
            # would otherwise name ends this chart does not have.
            unread = [n for n in range(1, len(kept) + 1)
                      if not isinstance(per_end.get(n), dict)]
        rebuilt = build_game(game["index"], kept[0]["start_s"], kept[-1]["end_s"],
                             kept, fmt=fmt, handicap=board_handicap(board))
        # The board is not rebuilt, so ordinarily what it says the game
        # finished rides through the trim untouched -- it is a fact about
        # the wall, not a total over the ends we kept. But when re-keying
        # leaves every kept end scored, the pre-trim "final" can be a stale
        # None: it was computed against the *detected* end count, practice
        # included, so a board that covers every real end still came back
        # with something left unread. The running total already in hand on
        # the last kept end is that same sum, correctly, so use it instead.
        # Where an end is still genuinely unread, the None stands.
        if isinstance(board, dict):
            if per_end is not None and not unread:
                rebuilt["final"] = deepcopy(rebuilt["ends"][-1]["running"])
            else:
                rebuilt["final"] = deepcopy(board.get("final"))
        game = document["games"][i] = {**game, **rebuilt}
        if isinstance(board, dict):
            block = {**board}
            if per_end is not None:
                block["unread_ends"] = unread
                block["accounts_for_every_end"] = not unread
                # Whatever the analyser could not place, a start time places.
                block["scores_withheld"] = None
            # The board on the wall shows the game and never the practice, so
            # a disagreement the practice caused has to clear with it. The
            # board's own final does not move when ends are dropped; the
            # detected one does, so that is what it is now compared against.
            # Two totals already in the document; nothing re-reads the video.
            if board.get("final") is not None:
                agrees = board_agrees(board["final"], game["detected"]["final"],
                                      board_handicap(board))
                block["agrees_with_detection"] = agrees
                for end in game["ends"]:
                    end["scoreboard_agrees"] = agrees
            game["scoreboard"] = block
    return document


def ends_trimmed(document: dict) -> int:
    """How many leading ends :func:`trim_to_start` took off the first game."""
    games = document.get("games") or []
    ends = (games[0].get("ends") if games else None) or []
    return (end_identity(ends[0]) - ends[0]["number"]) if ends else 0


def apply_entered_scores(document: dict, entries: dict | None) -> dict:
    """Fill the ends the board gave no score with the ones people entered.

    ``entries`` is ``Source.entered_scores``: the game's end number, as a
    string, to ``{red, yellow, by, at}``. The key is the number on the board's
    own cards, so it names the end the report shows as that number -- after
    :func:`trim_to_start` has taken any practice off, which is why this runs
    after it.

    Only ends whose score is still None are filled. The board's figure always
    wins, including one the board gave after somebody typed theirs in -- a
    reprocess, or a live game's card going up late. An entry for an end the
    game does not have is ignored. A chart from before board reading
    (schema < 4) is left alone: its ends hold the detector's guesses, which
    the viewer refuses to show, and an entered score among them would total
    with those.

    The running score, the hammer check and ``final`` are rebuilt the way
    :func:`trim_to_start` rebuilds them; keys :func:`build_game` does not own
    (the scoreboard block, the team names) are kept.
    """
    if not entries or int(document.get("schema_version") or 0) < 4:
        return document
    document = deepcopy(document)
    fmt = format_mod.of_document(document)
    for i, game in enumerate(document.get("games", [])):
        ends = [dict(e) for e in game.get("ends") or []]
        filled = []
        for end in ends:
            entry = entries.get(str(end["number"]))
            if end.get("score") is None and isinstance(entry, dict):
                end["score"] = {c: int(entry.get(c) or 0) for c in rules.COLORS}
                end["score_source"] = "entered"
                filled.append(end["number"])
        if not filled:
            continue
        rebuilt = build_game(game["index"], game["start_s"], game["end_s"], ends, fmt=fmt,
                             handicap=board_handicap(game.get("scoreboard")))
        rebuilt.pop("teams", None)
        known = bool(rebuilt["ends"]) and all(e.get("score") is not None
                                              for e in rebuilt["ends"])
        rebuilt["final"] = (deepcopy(rebuilt["ends"][-1]["running"]) if known
                            else deepcopy(game.get("final")))
        game = document["games"][i] = {**game, **rebuilt}
        board = game.get("scoreboard")
        if isinstance(board, dict) and isinstance(board.get("unread_ends"), list):
            game["scoreboard"] = {**board, "unread_ends": [n for n in board["unread_ends"]
                                                           if n not in filled]}
    return document
