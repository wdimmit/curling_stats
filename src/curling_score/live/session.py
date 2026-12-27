"""One live stream, from its first minutes to its last end.

A session owns a growing recording and turns it into a timeline one end at a
time. Each call to :meth:`LiveSession.step` does the single most useful thing
there is to do, and says what it did:

* **Calibrate** once fifteen minutes are recorded, from keyframes spread over
  what exists, and again every fifteen minutes until the calibration holds
  still. Measured on 17 cached videos, calibrating from the first 10-60
  minutes moves stone positions by at most ~1.4 cm against the whole video,
  but twice before 30 minutes a panel's hog paint was missed, and once a side
  camera's tee row came out 27 px off -- so a first calibration is used, not
  trusted, until two in a row agree. One missing a side view or a hog line
  is tried again within minutes, a few times, before that cadence resumes,
  and an end built while something was missing is built again once a
  calibration has it -- after the ends that are new, before the stream is
  finished.
* **Follow the profile** -- the keyframe stone counts -- as the file grows.
* **Build the next settled end** (:func:`segment.settled_ends`), strictly in
  order, since each end's run-up begins where the previous one closed. Then
  read the open game's board again and publish. A pause the empty sheet took
  for a new game is joined back on where the board stayed up through it
  (:func:`boardsplit.join_games`); a changeover it missed -- stones in view,
  or too short -- is split where the board was cleared across it
  (:func:`boardsplit.split_games`); and an end in which nothing was thrown is
  published only once a real end follows it (:func:`timeline.nothing_thrown`),
  all as ``analyze`` does for a recording.
* **Build an end early**, with ``early_ends``: the end just played, once its
  house is cleared (:data:`segment.EARLY_CLEAR_S`), if every one of its rocks
  was seen arriving. It is posted some six minutes sooner, and still has to
  settle: when it does, the board is read again and it is confirmed, or, if
  the footage since has moved it, dropped and built again as any end is.
  An end missing a rock waits to settle, as without this.
* **Finish** when the stream ends: settle and build what is left, take the
  final board reads, publish the last document.

The session never decides *when* it runs: the worker's lane calls
:meth:`next_end_due` across sessions and steps the one whose end has waited
longest. Everything that touches video goes through ``pipeline``, so the
session's own decisions are testable without any.
"""

import logging
from copy import deepcopy
import dataclasses
from dataclasses import dataclass
from datetime import datetime, timezone

from curling_score import analyze, timeline
from curling_score.feeds import as_feed
from curling_score.fpframes import record
from curling_score.game import boardsplit, segment
from curling_score.game.segment import EndSegment, GameSegment
from curling_score.geometry.calibrate import CalibrationError

log = logging.getLogger(__name__)

# The first calibration waits for this much footage, then repeats this often
# until two calibrations in a row agree. By the last, a stream with no working
# calibration is given up, and one with a working calibration keeps it.
CALIB_FIRST_S = 900.0
CALIB_EVERY_S = 900.0
CALIB_GIVE_UP_S = 3600.0
# A calibration missing a side view or a hog line is tried again this soon,
# this many times, before the cadence above. 0SWB4g3SJoE (10/01 sheet 1): at
# 930 s players stood in front of the bottom house and the right view could
# not be calibrated across; from 1050 s on it could, but the next try came at
# 1845 s, after end 1 had gone out with no brooms. Each try costs the lane
# 15-25 s, so a camera that never calibrates costs it two minutes at most.
CALIB_RETRY_S = 120.0
CALIB_QUICK_TRIES = 5
# A stream that has ended with no calibration gets this many more tries.
ENDED_CALIB_TRIES = 2
# Two side-view calibrations agree when their tee and hog rows are this close.
SIDE_AGREE_PX = 3.0
# The profile is extended when the recording has grown this much.
PROFILE_EVERY_S = 30.0
# An open game's board is read this far behind the write head: a board read
# looks 90 s either side of a moment 60 s before the end it is given.
BOARD_BEHIND_S = 90.0
# An end that was not whole when it was tried early is tried again only once
# its house has been in play this much longer: a takeout had emptied it, and
# more rocks came. A stone passing through moves it by less.
EARLY_RETRY_S = 30.0


class LiveError(RuntimeError):
    """The stream cannot be processed live; the recording's VOD path takes it."""


@dataclass
class Calibration:
    """Panels, their calibrations and the side views, from ``[0, until_s]``."""

    panels: object
    setups: dict
    sideviews: dict | None
    until_s: float
    # False when the side views were left out on purpose (SKIP_LONGVIEW):
    # then there is nothing of them to wait for.
    side_expected: bool = True

    @property
    def complete(self) -> bool:
        """Both hog lines found and, where wanted, both side views calibrated
        across."""
        if not all(s.hog_line is not None for s in self.setups.values()):
            return False
        if not self.side_expected:
            return True
        return (self.sideviews is not None
                and all(v.has_lateral for v in self.sideviews.values()))

    def agrees_with(self, other) -> bool:
        if other is None or not other.complete or not self.complete:
            return False
        if not self.side_expected:
            return True
        return all(abs(v.tee_row - other.sideviews[n].tee_row) <= SIDE_AGREE_PX
                   and abs(v.hog_row - other.sideviews[n].hog_row) <= SIDE_AGREE_PX
                   for n, v in self.sideviews.items())


@dataclass
class Models:
    """The detectors, loaded once and shared by every session in a worker."""

    detector: object = None
    broom_model: object = None
    line_model: object = None
    release_model: object = None
    # The receiving panel's (`analyze.EndContext.house_detector`); None reads
    # it with `detector`. Practice reads both houses with `detector`.
    house_detector: object = None


def _side_worth(cal) -> int:
    """How much a calibration's side views read: one for each view, one
    more for each calibrated across."""
    if cal is None or cal.sideviews is None:
        return 0
    return sum(1 + bool(v.has_lateral) for v in cal.sideviews.values())


def _worth(cal) -> int:
    """What a calibration can give an end: one for each panel's hog line, and
    `_side_worth`. An end built with less is built again once there is more."""
    if cal is None:
        return 0
    return sum(s.hog_line is not None for s in cal.setups.values()) + _side_worth(cal)


class LiveSession:
    def __init__(self, video_id, url, recording, fmt, pipeline, *, sheet=None,
                 models=None, publish=None, progress=log.info,
                 now=lambda: datetime.now(timezone.utc), fp_recorder=None,
                 start_s: float = 0.0, early_ends: bool = False):
        """``early_ends``: post an end once its house is cleared and all its
        rocks were counted, before it settles.

        ``start_s``: where in the recording the game's stream began. A
        camera game's cameras are recorded from its league's schedule start
        (``playlists.standbys``), ahead of its stream; nothing before
        ``start_s`` is read, and every wait counts from it, as if the
        recording had begun there."""
        self.video_id, self.url, self.sheet, self.fmt = video_id, url, sheet, fmt
        self.start_s = max(float(start_s or 0.0), 0.0)
        self.recording, self.pipeline = recording, pipeline
        self.models = models or Models()
        self.publish = publish or (lambda doc: None)
        self.progress, self.now = progress, now
        self.fp_recorder = fp_recorder      # collects the checks' false-positive firings
        # A camera game's published clock (``timeline.build_document``): the
        # recording's offset from the video, set by the lane once it is known.
        self.clock = None
        # A camera game publishes nothing until its clock is known: set by the
        # lane for a camera job; ``_held`` says something waits to go out.
        self.wait_for_clock = False
        self._held = False
        self.min_end_s = fmt.delivered_per_end * segment.MIN_DELIVERY_GAP_S

        self.calibration = None     # the newest one that worked
        self.steady = False         # two complete calibrations in a row agreed
        self.next_calibration_s = self.start_s + CALIB_FIRST_S
        self.samples = []
        self.profiled_to = None     # t of the last keyframe in the profile
        self.games = {}             # index -> newest settled GameSegment
        self.built = {}             # (game, end) -> built end dict
        self.ends = {}              # (game, end) -> EndSegment it was built from
        self.built_with = {}        # (game, end) -> `_worth` of its calibration
        self.run_up = {}            # (game, end) -> prev_end_s it was built with
        self.early_ends = bool(early_ends)
        self.early = {}             # (game, end) -> EndSegment posted before it settled
        self.early_tried = {}       # (game, end) -> end_s it was last tried early at
        self._quick_tries = 0
        self.boards = {}            # game index -> newest BoardRead
        self.board_windows = {}     # (t0, t1) -> the board across a pause
        self.parked = set()         # start_s of ends left off a game's head
        self.prev_end_s = None
        self.done = False
        self._ended_calib_tries = 0
        # Its span of the sheet (set_ownership): from the floor -- where the
        # game before said its own ended -- to its own first changeover after
        # the next game opened, or after its stream ended.
        self.floor_s = None
        self.floor_pending = False
        self.handoff_s = None
        self.stream_end_s = None
        self.own_until_s = None

    def set_ownership(self, *, floor_s=None, floor_pending=False, handoff_s=None,
                      stream_end_s=None):
        """Where this game's span of the sheet begins and how its end is found,
        in the recording's seconds. ``floor_pending``: the game before has not
        said where its own ended, so nothing is built yet. ``floor_s``: read
        from there, as if the recording began there. ``handoff_s`` (the next
        game opened) or ``stream_end_s``: from the earlier of them, this game
        ends at its first changeover (`boardsplit.first_changeover`), and
        nothing after it is read."""
        if floor_s is not None and self.floor_s is None:
            self.floor_s = float(floor_s)
            self.start_s = max(self.start_s, self.floor_s)
            self.samples = [x for x in self.samples if x.t >= self.floor_s]
        self.floor_pending = bool(floor_pending) and self.floor_s is None
        if handoff_s is not None:
            self.handoff_s = float(handoff_s)
        if stream_end_s is not None:
            self.stream_end_s = float(stream_end_s)

    def deciding(self) -> bool:
        """Whether this game is still finding where its span ends: its stream
        is over or the next game opened, and its changeover has not come."""
        return self.own_until_s is None and (self.handoff_s is not None
                                             or self.stream_end_s is not None)

    def _mark(self) -> float:
        """Where this game began finding the end of its span: the earlier of
        the next game's opening and its stream's end."""
        return min(t for t in (self.handoff_s, self.stream_end_s) if t is not None)

    def _decide_own_until(self):
        if not self.deciding():
            return
        mark = self._mark()
        ends = [e for g in segment.settled_ends(self.samples, self.min_end_s,
                                                ended=self.recording.ended())
                for e in g.ends]
        moving = [x.t for x in self.samples if x.top_stones or x.bottom_stones]
        before = [t for t in moving if t < mark]
        got = boardsplit.first_changeover(
            ends, mark, self.profiled_to if self.profiled_to is not None else self.start_s,
            active_until=moving[-1] if moving else None,
            active_before=before[-1] if before else None, cleared=self._cleared)
        if got is None:
            return
        self._own_until(got)

    def _own_until(self, t, why=""):
        self.own_until_s = float(t)
        self.samples = [x for x in self.samples if x.t < self.own_until_s]
        self.progress(f"this game's span of the sheet ends at {self.own_until_s:.0f} s{why}")

    def _cleared(self, t_end, t_next):
        """The board cleared across a gap, or None until it is recorded far
        enough past it to tell."""
        if (not self.recording.ended() and self.recording.head_s()
                < t_next + boardsplit.LOOK_AFTER_S + boardsplit.HALF_S):
            return None
        return boardsplit.board_cleared(
            self._board_across(t_end - boardsplit.LOOK_BEFORE_S,
                               t_next + boardsplit.LOOK_AFTER_S), t_end)

    # --- what the lane asks -------------------------------------------------

    def next_end_due(self):
        """When the next end to build finished (its ``end_s``), or None when
        there is none ready. The lane builds the one that has waited longest."""
        if self.done or self.calibration is None:
            return None
        self._extend_profile()
        settled = self._early_settled()
        if settled is not None:
            return self.early[settled[0]].end_s
        end = self._next_end() or self._next_early()
        return None if end is None else end[1].end_s

    def needs_calibration(self) -> bool:
        """Whether this stream is waiting for its first calibration -- which
        blocks every end it will have, so the lane does it before anything
        else. Improving a calibration it already has is not urgent."""
        if self.done or self.calibration is not None:
            return False
        return self._calibration_due(self.recording.head_s(), self.recording.ended())

    def step(self):
        """Do the most useful thing there is; return what, or None if nothing."""
        if self.done:
            return None
        head, ended = self.recording.head_s(), self.recording.ended()
        if ended and self.calibration is None and (
                head <= self.start_s or self._ended_calib_tries >= ENDED_CALIB_TRIES):
            raise LiveError("the stream ended before it could be calibrated"
                            if head > self.start_s else "the stream ended with nothing recorded")
        if self._calibration_due(head, ended):
            return self._calibrate(head)
        if self.calibration is None:
            return None
        self._extend_profile()
        self._decide_own_until()
        # An early end is settled before anything after it is built: the next
        # end's run-up begins where this one closed.
        settled = self._early_settled()
        if settled is not None:
            return self._settle_early(*settled)
        nxt = self._next_end()
        if nxt is not None:
            self._build(*nxt)
            return "end"
        nxt = self._next_early()
        if nxt is not None:
            self._build(*nxt, early=True)
            return "early"
        again = self._next_rebuild()
        if again is not None:
            self._build(*again)
            return "rebuilt"
        if ended and self.profiled_to is not None:
            return self._finish()
        return None

    # --- calibration ----------------------------------------------------------

    def _calibration_due(self, head, ended):
        if self.steady:
            return False
        if self.calibration is not None and head - self.start_s >= CALIB_GIVE_UP_S:
            return False          # a working calibration is kept after an hour
        if self.calibration is None and (ended or self.deciding()):
            # A stream shorter than the wait still gets one; so does a game
            # whose stream ended (or the next game opened) before it had one:
            # until it has one it cannot say where its span ends.
            return True
        return head >= self.next_calibration_s

    def _calibrate(self, head):
        self.next_calibration_s = head + CALIB_EVERY_S
        if self.recording.ended():
            self._ended_calib_tries += 1
        try:
            got = self.pipeline.calibrate(
                self.recording.path, head, **({"start_s": self.start_s} if self.start_s else {}))
        except CalibrationError as exc:
            self.progress(f"calibration from {head:.0f} s failed: {exc}")
            if self.calibration is None and head - self.start_s >= CALIB_GIVE_UP_S:
                raise LiveError(f"no calibration after {head:.0f} s: {exc}") from exc
            if self.calibration is None and self.deciding():
                # Nothing on the sheet can be read -- on 2026-11-15 a game
                # taken up after its last end, the far end's lights off -- so
                # there is no game it could follow: its span ends at the mark.
                self._own_until(self._mark(), ": the sheet could not be read")
            return "calibration failed"
        if (got.side_expected and self.calibration is not None
                and _side_worth(got) < _side_worth(self.calibration)):
            # The panels are newer; the side views that worked are kept. On
            # sheet 3, 2026-09-27, a recalibration that lost both views took
            # the splits from every end after it. Kept views prove nothing
            # about the new ones, so this is not steady: it goes on trying.
            self.calibration = dataclasses.replace(
                got, sideviews=self.calibration.sideviews)
            self.steady = False
            self.progress(f"calibrated from {head:.0f} s, keeping the side "
                          "views before it: the new ones read less")
        else:
            self.steady = got.agrees_with(self.calibration)
            self.calibration = got
            self.progress(f"calibrated from {head:.0f} s"
                          + (", steady" if self.steady else ""))
        if not self.calibration.complete and self._quick_tries < CALIB_QUICK_TRIES:
            self._quick_tries += 1
            self.next_calibration_s = head + CALIB_RETRY_S
        return "calibrated"

    # --- profile and ends -----------------------------------------------------

    def _extend_profile(self):
        if self.own_until_s is not None and self.profiled_to is not None:
            # Nothing past its own span is read again. A span decided before
            # anything was read (no calibration then) is still read, up to it.
            return
        head = self.recording.head_s()
        if (self.profiled_to is not None and not self.recording.ended()
                and head - self.profiled_to < PROFILE_EVERY_S):
            return
        start = self.profiled_to if self.profiled_to is not None else (self.start_s or None)
        new = self.pipeline.samples(self.recording.path, self.calibration.setups,
                                    start, head, detector=self.models.detector)
        new = [s for s in new if (self.profiled_to is None or s.t > self.profiled_to)
               and s.t >= self.start_s
               and (self.own_until_s is None or s.t < self.own_until_s)]
        if new:
            self.samples.extend(new)
            self.profiled_to = new[-1].t
        elif self.profiled_to is None:
            self.profiled_to = self.start_s

    def _settled(self):
        games = self._numbered(segment.settled_ends(
            self.samples, self.min_end_s, ended=self.recording.ended()))
        for game in games:
            self.games[game.index] = self._with_early(game)
        return games

    def _numbered(self, games):
        """``games`` as they are published: joined and split by the board."""
        games = boardsplit.join_games(self._decidable(games), self._board_across)
        return [self._unparked(g) for g in boardsplit.split_games(games, self._board_across)]

    # --- ends posted before they settle ---------------------------------------

    def _with_early(self, game):
        """``game`` with the end posted early that it has not settled yet, so
        that a document published meanwhile keeps it."""
        for (index, number), end in self.early.items():
            if index == game.index and not game.closed and number > game.ends[-1].number:
                game = dataclasses.replace(game, ends=[*game.ends, end], end_s=end.end_s)
        return game

    def _next_early(self):
        """The end just played, if it may be posted before it settles. Asked
        only once every settled end is built. Never while this game is finding
        where its span of the sheet ends: the end could be the next game's."""
        if (not self.early_ends or self.floor_pending or self.recording.ended()
                or self.deciding() or self.own_until_s is not None):
            return None
        for game in self._numbered(segment.settled_ends(
                self.samples, self.min_end_s, early_clear_s=segment.EARLY_CLEAR_S)):
            for end in game.ends:
                key = (game.index, end.number)
                if key in self.built:
                    continue
                tried = self.early_tried.get(key)
                if tried is not None and end.end_s - tried <= EARLY_RETRY_S:
                    return None
                return game, end
        return None

    def _early_settled(self):
        """``(key, game, end)`` for an end posted early that later footage has
        now decided: its game and itself as settled, ``end`` None when it is
        not an end after all. None while there is nothing to say."""
        if not self.early:
            return None
        games = {g.index: g for g in self._settled()}
        for key in sorted(self.early):
            index, number = key
            game = games.get(index)
            if game is None:
                if self.recording.ended() or any(i > index for i in games):
                    return key, None, None
                continue
            end = next((e for e in game.ends if e.number == number), None)
            if end is not None or game.closed or game.ends[-1].number > number:
                return key, game, end
        return None

    def _settle_early(self, key, game, end):
        """Confirm an end posted early, or drop it to be built again."""
        was = self.early.pop(key)
        name = f"game {key[0] + 1} end {key[1]}"
        if (end is not None and end.house == was.house and end.start_s == was.start_s
                and not segment.held_after(self.samples, was.house, was.end_s, end.end_s)):
            self.games[game.index] = game
            self.ends[key] = end
            self.built[key]["end_s"] = round(float(end.end_s), 2)
            # Its score is often posted only now; and a game that has closed
            # says so.
            self.progress(f"{name}: posted early, confirmed")
            self._read_board(game)
            self._publish()
            return "confirmed"
        self.prev_end_s = self.run_up.pop(key)
        for kept in (self.built, self.ends, self.built_with):
            kept.pop(key)
        if game is not None:
            self.games[game.index] = game
        if end is None:
            self.progress(f"{name}: posted early, but not an end; withdrawn")
            self._publish()
        else:
            # Next in line to be built, and published again then.
            self.progress(f"{name}: posted early at {was.start_s:.0f}-{was.end_s:.0f} s "
                          f"({was.house}), settled at {end.start_s:.0f}-{end.end_s:.0f} s "
                          f"({end.house}); built again")
        return "withdrawn"

    def _unparked(self, game):
        """``game`` without the ends at its head found to be stones parked in
        a house (see `_build`), the rest numbered from one."""
        while game.ends and game.ends[0].start_s in self.parked:
            game = analyze.without_first_end(game)
        return game

    def _decidable(self, games):
        """The games up to the first gap the board has to decide -- a pause
        short enough to be one (`boardsplit.join_games`), or a gap between two
        ends of a game that is changeover-sized or between two ends of one house
        (`boardsplit.board_decides`, `boardsplit.split_games`) -- whose board
        is not yet recorded far enough past it to show a late clear. Held back
        until then, so each gap is decided once, before anything after it is
        built, and no end is ever renumbered. The end after a gap takes longer
        than that to settle, so the hold rarely costs anything."""
        if self.recording.ended():
            return games
        head = self.recording.head_s()

        def undecided(t_last_end_s, t_next_start_s):
            return (self._window(t_last_end_s, t_next_start_s) not in self.board_windows
                    and head < t_next_start_s + boardsplit.LOOK_AFTER_S + boardsplit.HALF_S)

        for i, g in enumerate(games):
            if i and (g.start_s - games[i - 1].end_s <= boardsplit.JOIN_MAX_GAP_S
                      and undecided(games[i - 1].end_s, g.start_s)):
                return games[:i]
            for k in range(1, len(g.ends)):
                a, b = g.ends[k - 1], g.ends[k]
                if boardsplit.board_decides(a, b) and undecided(a.end_s, b.start_s):
                    return games[:i] + [dataclasses.replace(g, end_s=a.end_s, ends=g.ends[:k],
                                                            closed=False)]
        return games

    @staticmethod
    def _window(t_last_end_s, t_next_start_s):
        return (round(t_last_end_s - boardsplit.LOOK_BEFORE_S, 2),
                round(t_next_start_s + boardsplit.LOOK_AFTER_S, 2))

    def _board_across(self, t0, t1):
        key = (round(t0, 2), round(t1, 2))
        if key not in self.board_windows:
            self.board_windows[key] = self.pipeline.board_states(
                self.recording.path, t0, t1)
        return self.board_windows[key]

    def _played(self, game):
        """``game`` without the built ends at its tail in which nothing was
        thrown, or None if that is all of it."""
        ends = list(game.ends)
        while ends and timeline.nothing_thrown(self.built.get((game.index, ends[-1].number), {})):
            ends.pop()
        if len(ends) == len(game.ends):
            return game
        if not ends:
            return None
        return dataclasses.replace(game, ends=ends, end_s=ends[-1].end_s)

    def _next_end(self):
        if self.floor_pending:
            # The game before has not said where its own ended: anything near
            # the start could be its.
            return None
        for game in self._settled():
            for end in game.ends:
                if (game.index, end.number) not in self.built:
                    return game, end
        return None

    def _next_rebuild(self):
        """The oldest end built with less than the calibration gives now, or
        None. Only after every new end: a published end that lacks its brooms
        matters less than one not published at all."""
        now = _worth(self.calibration)
        for index in sorted(self.games):
            game = self.games[index]
            for end in game.ends:
                key = (game.index, end.number)
                if key in self.built and self.built_with[key] < now:
                    return game, end
        return None

    def _build(self, game, end, early=False):
        """Build an end and publish -- or build it again, from the run-up it
        was first given, with a calibration that has what it lacked.
        ``early``: it has not settled, and is built only if it is whole."""
        key = (game.index, end.number)
        again = key in self.built
        if again:
            self.progress(f"game {game.index + 1} end {end.number}: built again with "
                          f"the calibration from {self.calibration.until_s:.0f} s")
        ctx = analyze.EndContext(
            path=self.recording.path, read_path=self.recording.path,
            read_setups=self.calibration.setups,
            sideviews=self.calibration.sideviews,
            detector=self.models.detector, broom_model=self.models.broom_model,
            line_model=self.models.line_model, fmt=self.fmt, use_cache=False,
            one_pass=True, progress=self.progress,
            release_model=self.models.release_model, recording_start_s=self.start_s,
            house_detector=self.models.house_detector,
            far_hog_from_long=bool(getattr(getattr(self.pipeline, "club", None),
                                           "far_hog_from_long", False)),
            guards_from_long_m=getattr(getattr(self.pipeline, "club", None),
                                       "guards_from_long_m", None),
            whole_only=early)
        run_up = self.run_up[key] if again else self.prev_end_s
        # The recorder only notes what the checks reject; the frames are cut
        # later, on the manager's keep thread, never inside an end's build.
        with record.recording(self.fp_recorder):
            built, closed = self.pipeline.build_end(ctx, game, end, run_up)
        if early:
            self.early_tried[key] = end.end_s
            if built is None:
                return              # not whole: it waits to settle
            self.early[key] = end
            self.games[game.index] = game
            self.progress(f"game {game.index + 1} end {end.number}: posted early, "
                          f"{self.recording.head_s() - closed:.0f} s after its last rock")
        if (not again and end.number == game.ends[0].number and timeline.nothing_thrown(built)
                and analyze.leaves_off_head(game, end, run_up, self.start_s)):
            # Stones parked in a house ahead of this game's first end, which
            # the board split put at its head (`boardsplit.board_decides`), or
            # people in a house before the stream's first game.
            # Never published: the end after it is built as end 1, as
            # analyze.build_games does for a recording.
            self.parked.add(end.start_s)
            self.prev_end_s = closed
            self.progress(f"game {game.index + 1}: nothing thrown in its first end, left off")
            return
        if not again:
            self.run_up[key] = run_up
            self.prev_end_s = closed
        self.built[key] = built
        self.ends[key] = end
        self.built_with[key] = _worth(self.calibration)
        self._read_board(game)
        self._publish()

    def _publish(self):
        """Publish the document as it stands -- unless this is a camera game
        whose clock is not known yet: its times would be on the cameras', not
        the video's. It is published as soon as the clock is (``set_clock``)."""
        if self.wait_for_clock and self.clock is None:
            self._held = True
            return
        self._held = False
        self.publish(self.document())

    def set_clock(self, clock):
        """A camera game's clock, new or changed: the whole game is published
        again on it, so every end moves to where the video has it."""
        if clock == self.clock:
            return
        self.clock = clock
        if self._held or self.built:
            self._publish()

    def _read_board(self, game):
        # A closed game's board is read the way analyze() reads it, from the
        # game's own end -- not the end of rocks left in a house after it,
        # by when the board is often cleared. An open game's board is read as
        # late as the recording allows: the club posts cards late, often an
        # end or more behind the play.
        game = self._played(game)
        if game is None:
            return
        read = game if game.closed else GameSegment(
            index=game.index, start_s=game.start_s,
            end_s=self.recording.head_s() - BOARD_BEHIND_S,
            ends=game.ends, closed=False)
        got = self.pipeline.read_board(self.recording.path, read)
        if got is not None:
            self.boards[game.index] = got

    def _finish(self):
        if self._next_end() is not None:
            return None
        for game in self.games.values():
            if game.ends and any((game.index, e.number) in self.built for e in game.ends):
                self._read_board(game)
        self.done = True
        self._publish()
        return "finished"

    # --- the document ---------------------------------------------------------

    def _board_for(self, index, n_ends):
        """The game's newest board read, scored against the ends it has now.

        A read keeps its cards, but which ends are unread -- and whether there
        is a final -- depends on how many ends the game has. A read taken five
        ends in, kept because the end-of-game read failed, would otherwise
        still say every end was posted and carry its five-end total as the
        final of a nine-end game (found comparing live with VOD on
        jgZ9wlxGYHM). A fresh block every time, since finish_game writes to it.
        """
        from curling_score.game import scoreboard as sb

        board = self.boards.get(index)
        if board is None:
            return None
        try:
            scores = sb.per_end_from_cards(board.got.board, n_ends)
        except sb.ScoreboardError as exc:
            self.progress(f"game {index + 1}: the board read does not fit {n_ends} ends: {exc}")
            return None
        got = sb.GameBoard(scores=scores, read_at_s=board.got.read_at_s,
                           reads=board.got.reads, board=board.got.board)
        return analyze.board_block(got)

    def document(self) -> dict:
        """The timeline as it stands: every built end, the boards' newest
        scores on them, and a ``live`` block saying how far it has got."""
        head = self.recording.head_s()
        out_games = []
        for index in sorted({g for g, _ in self.built}):
            game = self.games[index]
            built = sorted(k for k in self.built if k[0] == index)
            played = self._played(game)
            if played is None:
                continue
            numbers = {e.number for e in played.ends}
            keys = [k for k in built if k[1] in numbers]
            board = self._board_for(index, keys[-1][1])
            ends = []
            for key in keys:
                end = deepcopy(self.built[key])
                score = None if board is None else board.scores.per_end.get(key[1])
                end["score"] = None if score is None else dict(score)
                end["score_source"] = None if score is None else "board"
                ends.append(end)
            segs = [self.ends[k] for k in keys]
            # Numbered as published: a game of nothing thrown is no game.
            seg = GameSegment(index=len(out_games), start_s=game.start_s,
                              end_s=segs[-1].end_s, ends=segs, closed=game.closed)
            out = analyze.finish_game(seg, ends, board, self.fmt, self.progress,
                                      recorded_s=head)
            out["in_progress"] = not (self.done or (game.closed and len(built) == len(game.ends)))
            # Only a finished game: the club often posts its first cards ends late.
            out["practice"] = not out["in_progress"] and timeline.is_practice(out)
            out_games.append(out)
        cal = self.calibration
        doc = timeline.build_document(
            video_id=self.video_id, url=self.url, sheet=self.sheet,
            duration_s=head,
            calibration=({} if cal is None
                         else analyze.calibration_block(cal.setups, cal.sideviews)),
            games=out_games, window=(None, None),
            processing_version=self.pipeline.processing_version(
                None if cal is None else cal.sideviews),
            fmt=self.fmt, check=timeline.format_check(out_games, self.fmt),
            clock=self.clock, wall_started=getattr(self.recording, "wall_started", None))
        published_head = head + (timeline.offset_at(self.clock, head) if self.clock else 0.0)
        doc["live"] = {"in_progress": not self.done, "recorded_s": round(published_head, 1),
                       "updated_at": self.now().isoformat()}
        return doc


class VideoPipeline:
    """The session's pipeline for real: every call reads the recording.

    Detection reads the growing recording itself -- no strip proxy, which is
    built from a finished file -- and never the detection cache, which keys
    on the file's size (see ``analyze.EndContext``).
    """

    def __init__(self, *, weights=None, skip_longview=False, line=True,
                 progress=log.info, house_weights=None, club=None):
        """``club``: the profile the stream is calibrated by (`clubs`), Granite's
        when None -- as `analyze.analyze` takes it for a VOD."""
        self.weights, self.skip_longview = weights, skip_longview
        self.line, self.progress = line, progress
        # The receiving panel's weights, named in the processing version;
        # None (or `weights`' file) is one model for both.
        self.house_weights = house_weights
        self.club = club

    def calibrate(self, path, until_s, start_s=None):
        """From keyframes spread over ``[start_s or 0, until_s]``."""
        from curling_score.geometry import layout
        from curling_score.ingest import frames as F

        if as_feed(path).kind == "cameras":
            # Each view is in its camera's file, cut as the sheet's layout says.
            from curling_score.feeds import cameras

            panels, setups, sideviews = cameras.calibrate(
                path, until_s, start_s=start_s, skip_longview=self.skip_longview,
                progress=self.progress)
            return Calibration(panels=panels, setups=setups, sideviews=sideviews,
                               until_s=until_s, side_expected=not self.skip_longview)
        frames = F.spread_keyframes(path, until_s, count=analyze.CALIB_FRAMES, start_s=start_s)
        if len(frames) < 2:
            raise CalibrationError(f"{len(frames)} keyframe(s) in the first "
                                   f"{until_s:.0f} s; need at least two")
        try:
            panels, setups, sideviews = analyze.calibrate_from(
                frames, skip_longview=self.skip_longview, progress=self.progress,
                **({"club": self.club} if self.club is not None else {}))
        except layout.LayoutError as exc:
            raise CalibrationError(f"panels not found: {exc}") from exc
        return Calibration(panels=panels, setups=setups, sideviews=sideviews,
                           until_s=until_s, side_expected=not self.skip_longview)

    def samples(self, path, setups, from_s, until_s, detector=None):
        from curling_score.game import profile

        return profile.build_profile(
            path, setups, sweep=profile.feed_sweep(path, start_s=from_s, end_s=until_s),
            detector=detector)

    def build_end(self, ctx, game, end, prev_end_s):
        # Built without a board score: the board is read again after every
        # end, and the session puts its newest scores on every end it publishes.
        # The recording is one file, so one feed carries every view of it.
        feed = as_feed(ctx.path)
        ctx = dataclasses.replace(ctx, path=feed, read_path=as_feed(ctx.read_path))
        return analyze.build_one_end(ctx, game, end, prev_end_s, board_score=None)

    def read_board(self, path, game):
        return analyze.board_for_game(path, game, progress=self.progress)

    def board_states(self, path, t0, t1):
        return boardsplit.board_states(path, t0, t1)

    def processing_version(self, sideviews):
        from curling_score import version
        from curling_score import weights as weights_mod
        from curling_score.detect import releasemodel

        # The release model is loaded whenever the line model is, its weights
        # are there and this machine runs it -- a GPU, or the CPU asked for
        # (`analyze.load_release_model`, `releasemodel.runs_here`) -- so those
        # say whether one read the releases.
        return version.processing_version(
            self.weights, weights_mod.side_path(), weights_mod.broom_path(),
            line=self.line and sideviews is not None, spin_weights=weights_mod.spin_path(),
            release_weights=(weights_mod.release_path() if releasemodel.runs_here()
                             else None),
            house_weights=self.house_weights)
