"""Split a stream into games and ends from a whole-video activity profile.

Curling alternates ends between the two houses, and the club streams one sheet
for four hours at a stretch. Both facts fall straight out of a cheap keyframe
sweep of stone counts per panel:

* the **active house** is whichever panel holds stones, and it switches on every
  end boundary;
* a **game** ends when both panels sit empty for a long stretch -- the sheet is
  cleared and reset -- or when the lights go out over that sheet.

Measured on the reference VOD, this recovers 7 alternating ends for the first
game and 6 for the second, agreeing with the wall scoreboard at two independent
timestamps. Deliberately does not use the scoreboard: it is often updated late,
so it validates but never times.
"""

from dataclasses import dataclass, field

from curling_score.geometry import constants as C

# Deliveries are never closer together than about fifteen seconds -- the
# players have to clear the house and set up between stones -- so sixteen of
# them cannot fit into less than this. Ends actually run about fifteen minutes,
# but a floor that follows from the rules is better than a generous guess: the
# old 120 s admitted a 120 s segment at the end of game 1 that was the players
# pushing the rocks back after the game had finished, and it was then analysed
# as an end and given a score.
MIN_DELIVERY_GAP_S = 15.0
MIN_END_S = C.STONES_PER_END * MIN_DELIVERY_GAP_S
# Two ends of one house in a row are one end cut in two by a run of the other
# house too short to be an end -- a takeout that emptied the house, and a
# stray stone in the other panel meanwhile -- unless the first already ran as
# long as a whole end, when what follows it is more likely the next draw's
# first rocks (09/29 Supper sheets 3 and 4). Of 364 complete four-player ends
# hosted on 2026-10-01 the shortest ran 575 s, and of 111 doubles ends 470 s;
# the four cut in two on 10/01 had run 250-465 s. As a multiple of the floor,
# so it scales with the format: 540 s for sixteen rocks, 338 s for ten.
# Whatever the first one ran, two such ends are one when their house held
# stones in every keyframe between them: nothing cleared it, so the same
# end's stones were still in play (`_held`).
WHOLE_END_FACTOR = 2.25
WHOLE_END_S = WHOLE_END_FACTOR * MIN_END_S
# A stream that came up just after an end was played opens on that end's
# rocks at rest in one house, being brought back, and the first end it shows
# begins in the other house soon after they clear: it is end 2. 10/15 Thursday
# Mens: the 7 pm draw began before its 19:10 streams, and sheets 1-4 opened on
# 4-10 stones in the bottom house for 105-175 s, 25-38 s before end 2 began in
# the top; numbered from 1, every board score sat an end early. A house held
# this long, not a person at the panel's edge for a keyframe or two (5-15 s
# of one "stone" on four of 132 recordings) ...
PLAYED_BEFORE_MIN_S = 30.0
# ... and cleared less than a changeover before the first end begins, not
# practice stones set out before the game (_OGoqF5W9-I: 425 s before it).
PLAYED_BEFORE_MAX_GAP_S = 120.0
# Both houses empty for longer than this means the sheet was reset -- or a
# long pause in a game, which boardsplit.join_games puts back together when
# the wall board stayed up through it.
GAME_GAP_S = 240.0
# A player standing over the stones hides them briefly; smooth that away.
SMOOTH_SAMPLES = 5
# A delivery slides through its own house on the way out of the hack, in view
# for a keyframe or two. While a takeout has left the house in play empty, that
# one stone is the most stones on the sheet, and the smoothing spreads it over
# SMOOTH_SAMPLES keyframes of the other house in play: 10/25 Sunday Skips sheet
# 1 under overhead-3, 402.5 s, which cut end 1's first 200 s off as too short
# to be an end (`_passing`). A stone seen in more keyframes than this is held
# there, not passing through, and is left to the rules for that.
PASSING_KEYFRAMES = 2
# A stone seen in no more keyframes than this, alone on an empty sheet, does
# not break up an empty stretch long enough to end a game (`_drop_strays`).
# 11/03 Tuesday Super League sheet 4: a broom head held into the top panel's
# corner behind the back line read as a stone in two keyframes four minutes
# into the 7 pm to 9 pm changeover, and the 280 s of empty sheet that should
# have ended the game came out as 130 s and 115 s either side of it. The
# smoothing spreads those two keyframes over 25-30 s, so the test counts the
# raw keyframes, as `PASSING_KEYFRAMES` does.
STRAY_KEYFRAMES = 2
# ... with at least this much empty sheet either side of it: a delivery thrown
# through an emptied house in the course of an end has the next rock 30-40 s
# behind it, and the end before it as close. Strays closer together than this
# are one stray, whichever houses they are in: 11/17 on the same sheet, the ice
# crew's dust mop read as a stone at the top hog line and then twice in the
# bottom house, 15 s and 35 s apart, three minutes into a 405 s changeover.
STRAY_EMPTY_S = 60.0
# ... and no more keyframes than this between them all.
STRAY_CLUSTER_KEYFRAMES = 3
# How far past the rule's own threshold a stretch of play or of empty sheet
# must run before a stream still being recorded treats it as settled. The
# smoothing can still relabel the last couple of samples, which can take a
# stretch that only just cleared ``MIN_END_S`` back under it; a minute is many
# samples even at the sparsest keyframes seen.
CONFIRM_MARGIN_S = 60.0
# An end a live stream may post ahead of that (`settled_ends`' ``early_clear_s``)
# has run as long as a whole end (WHOLE_END_FACTOR) and its house has then shown
# no stone for this long, in at least this many keyframes. More keyframes than
# the smoothing reaches (SMOOTH_SAMPLES // 2), so where the end finishes no
# longer moves with what comes next. It says only that the end may be over: a
# takeout empties a house too, so its rocks are counted before it is posted.
EARLY_CLEAR_S = 20.0
EARLY_CLEAR_KEYFRAMES = 3


@dataclass(frozen=True)
class Sample:
    """One keyframe's worth of activity."""

    t: float
    top_stones: int
    bottom_stones: int
    top_playable: bool = True
    bottom_playable: bool = True


@dataclass
class EndSegment:
    number: int
    house: str  # "top" or "bottom"
    start_s: float
    end_s: float


@dataclass
class GameSegment:
    index: int
    start_s: float
    end_s: float
    ends: list[EndSegment] = field(default_factory=list)
    # Whether the game can take no more ends. Only a stream still being
    # recorded ever has an open one; see `settled_ends`.
    closed: bool = True


def _active_house(samples) -> list[str | None]:
    """Which house is in play at each sample, or None when nothing is."""
    out = []
    for s in samples:
        top = s.top_stones if s.top_playable else 0
        bottom = s.bottom_stones if s.bottom_playable else 0
        if top == 0 and bottom == 0:
            out.append(None)
        else:
            out.append("top" if top > bottom else "bottom")
    return out


def _smooth(active: list[str | None]) -> list[str | None]:
    """Fill short gaps and drop short blips using a windowed majority vote."""
    n = len(active)
    out: list[str | None] = list(active)
    half = SMOOTH_SAMPLES // 2
    for i in range(n):
        lo, hi = max(0, i - half), min(n, i + half + 1)
        window = [a for a in active[lo:hi] if a is not None]
        if not window:
            out[i] = None
            continue
        out[i] = max(set(window), key=window.count)
    return out


def _passing(raw, active, samples, whole_s: float) -> list[str | None]:
    """``active`` with the stones passing through one house taken out while
    the other, the house in play, sits emptied mid-end (``PASSING_KEYFRAMES``).

    Only a run inside an empty stretch, seen in at most that many keyframes,
    with the other house holding stones on both sides of it -- and that house not yet
    in play as long as a whole end (``whole_s``), after which what follows is
    the next draw (`test_a_whole_end_is_never_joined_to_what_follows_it`).
    Taken out, the two runs either side are one, as an empty stretch alone
    always left them. A stone sliding through the house an end just finished,
    the next end's first, is the same house on one side and is left alone.
    """
    out = list(active)
    runs = _runs(active, samples)
    for k in range(1, len(runs) - 1):
        h, i0, i1 = runs[k]
        if h is None or runs[k - 1][0] is not None or runs[k + 1][0] is not None:
            continue
        if sum(raw[i] == h for i in range(i0, i1)) > PASSING_KEYFRAMES:
            continue
        before = [r for r in runs[:k] if r[0] is not None and out[r[1]] is not None]
        after = next((r for r in runs[k + 1:] if r[0] is not None), None)
        if not before or after is None or before[-1][0] == h or after[0] != before[-1][0]:
            continue
        # Holding stones either side, not specks of its own on an empty sheet
        # (hOKZoeJNTpM, 9,510-9,750 s).
        if any(sum(raw[i] == r[0] for i in range(r[1], r[2])) <= PASSING_KEYFRAMES
               for r in (before[-1], after)):
            continue
        first = before[-1]
        for r in reversed(before):
            if r[0] != first[0]:
                break
            first = r
        if samples[before[-1][2] - 1].t - samples[first[1]].t >= whole_s:
            continue
        out[i0:i1] = [None] * (i1 - i0)
    return out


def _held(samples, house: str) -> bool:
    """Whether ``house`` showed stones in every one of ``samples``.

    10/02 Friday Evening sheet 5, end 6: after rock 12 the skips changed
    ends, and one stood at the edge of the empty bottom house in red shoes,
    which counted as three red stones -- as many as the top house held. A tie
    names the bottom, so twice for 15-25 s the bottom was in play, cutting the
    end's first 12 rocks (605 s, past WHOLE_END_S) from its last 4. The top
    house held its three stones through both.
    """
    attr = "top" if house == "top" else "bottom"
    return all(getattr(s, f"{attr}_stones") > 0 and getattr(s, f"{attr}_playable")
               for s in samples)


def _runs(active, samples):
    """Contiguous stretches of a single active house, as (house, i0, i1)."""
    out, start = [], 0
    for i in range(1, len(active) + 1):
        if i == len(active) or active[i] != active[start]:
            out.append((active[start], start, i))
            start = i
    return out


def _played_before(samples, runs, first) -> bool:
    """Whether the recording opens on the rocks of an end played before it
    (``PLAYED_BEFORE_MIN_S``): a house of stones in the run it opens with,
    other than ``first``'s -- the first end -- and cleared within a
    within-game gap of that end beginning."""
    house, i0, i1 = runs[0]
    return (house is not None and house != first.house
            and samples[i1 - 1].t - samples[i0].t >= PLAYED_BEFORE_MIN_S
            and first.start_s - samples[i1 - 1].t < PLAYED_BEFORE_MAX_GAP_S)


def _drop_strays(runs, raw, samples) -> list:
    """``runs`` with every stray stone (``STRAY_KEYFRAMES``) inside an empty
    stretch long enough to end a game taken out, the empty runs either side of
    it made one.

    Only where the whole stretch, stray and all, is ``GAME_GAP_S`` or more, and
    either side of the stray at least ``STRAY_EMPTY_S``: inside a game, where
    nothing sits empty that long, a stray never moves an end -- its short run
    may be a delivery thrown through an emptied house, which is still in its
    end's window. Here it only lets the empty sheet end the game it would have
    ended. Strays with less than ``STRAY_EMPTY_S`` between them, in either
    house, are taken as one, of at most ``STRAY_CLUSTER_KEYFRAMES`` in all; a
    run of more than ``STRAY_KEYFRAMES`` among them is a stone held there, and
    they are left as they are.
    """
    def span(r):
        return samples[r[2] - 1].t - samples[r[1]].t

    def seen(r):
        h, i0, i1 = r
        return sum(raw[i] == h for i in range(i0, i1))

    def stray(r):
        return r[0] is not None and seen(r) <= STRAY_KEYFRAMES

    def empty(r):
        return r[0] is None and span(r) >= STRAY_EMPTY_S

    out = list(runs)
    k = 1
    while k < len(out) - 1:
        if not (empty(out[k - 1]) and stray(out[k])):
            k += 1
            continue
        # Through the strays that follow, across the short empty runs between
        # them, to the next long empty run.
        j, alone = k, False
        while j + 1 < len(out):
            nxt = out[j + 1]
            if empty(nxt):
                alone = True
                break
            if nxt[0] is not None and not stray(nxt):
                break
            j += 1
        before, after = out[k - 1], out[j + 1] if alone else None
        if (alone and sum(seen(r) for r in out[k:j + 1] if r[0] is not None)
                <= STRAY_CLUSTER_KEYFRAMES
                and samples[after[2] - 1].t - samples[before[1]].t >= GAME_GAP_S):
            out[k - 1:j + 2] = [(None, before[1], after[2])]
            continue
        k += 1
    return out


def segment_games(samples, min_end_s: float = MIN_END_S) -> list[GameSegment]:
    """Group an activity profile into games, each holding its ends in order."""
    samples = list(samples)
    if not samples:
        return []

    raw = _active_house(samples)
    active = _passing(raw, _smooth(raw), samples, WHOLE_END_FACTOR * min_end_s)
    runs = _drop_strays(_runs(active, samples), raw, samples)

    def span(i0, i1):
        return samples[i1 - 1].t - samples[i0].t

    # Split into games wherever the sheet stayed empty long enough.
    games_runs: list[list] = [[]]
    for house, i0, i1 in runs:
        if house is None:
            if span(i0, i1) >= GAME_GAP_S:
                if games_runs[-1]:
                    games_runs.append([])
            continue
        games_runs[-1].append((house, i0, i1))

    whole_s = WHOLE_END_FACTOR * min_end_s
    games: list[GameSegment] = []
    for run_group in games_runs:
        # Merge consecutive runs of the same house: ends always alternate, so a
        # repeat means a brief dropout, not a new end.
        merged: list[list] = []
        for house, i0, i1 in run_group:
            if merged and merged[-1][0] == house:
                merged[-1][2] = i1
            else:
                merged.append([house, i0, i1])

        ends: list[EndSegment] = []
        last_i1 = 0     # one past the last sample of ends[-1]'s runs that could be ends
        core_end_s = 0.0  # where those runs left ends[-1]
        for h, i0, i1 in merged:
            # A run too short to be an end still finishes the one before it
            # when it would have joined it -- entTaSBFK3A end 2: rock 12's
            # takeout emptied the house, a red jacket over the other button
            # read as a stone, and the last 4 rocks ran 150 s. It only moves
            # where that end finishes, though: whether the end is whole, and
            # whether its house held its stones, stay as the runs that could
            # be ends left them, so practice stones flickering before a game
            # (_OGoqF5W9-I) cannot add up to a whole end that then refuses the
            # first real one, and a rock waiting at the hack while the next
            # end begins (AEqLTgM25Tc end 5) does not count as held.
            long = span(i0, i1) >= min_end_s
            if (ends and ends[-1].house == h
                    and (core_end_s - ends[-1].start_s < whole_s
                         or (long and _held(samples[last_i1:i0], h)))):
                # One end the other house's short run cut in two (WHOLE_END_S):
                # 10/01 Thursday Morning sheet 2 end 4, and Mens sheet 5 three
                # times in one game -- or, however long it had run, one whose
                # house kept its stones throughout: 10/02 Friday sheet 5 end 6.
                ends[-1].end_s = samples[i1 - 1].t
                if long:
                    core_end_s, last_i1 = ends[-1].end_s, i1
                continue
            if not long:
                continue
            ends.append(EndSegment(number=0, house=h, start_s=samples[i0].t,
                                   end_s=samples[i1 - 1].t))
            core_end_s, last_i1 = ends[-1].end_s, i1
        if not ends:
            continue
        # The recording's first game is numbered from 2 when it opens on an
        # end played before it (`_played_before`).
        first_number = 2 if not games and _played_before(samples, runs, ends[0]) else 1
        for n, end in enumerate(ends, start=first_number):
            end.number = n
        games.append(
            GameSegment(
                index=len(games),
                start_s=ends[0].start_s,
                end_s=ends[-1].end_s,
                ends=ends,
            )
        )
    return games


def _cleared(samples, end, min_end_s: float, clear_s: float) -> bool:
    """Whether ``end`` ran as long as a whole end and its house then stood
    empty for ``clear_s``: some stretch after it, not the newest, since the
    next end's first rock slides back out through this house."""
    if end.end_s - end.start_s < WHOLE_END_FACTOR * min_end_s:
        return False
    since, seen = None, 0
    for s in samples:
        if s.t <= end.end_s:
            continue
        stones, playable = ((s.top_stones, s.top_playable) if end.house == "top"
                            else (s.bottom_stones, s.bottom_playable))
        if stones or not playable:
            since, seen = None, 0
            continue
        since, seen = s.t if since is None else since, seen + 1
        if s.t - since >= clear_s and seen >= EARLY_CLEAR_KEYFRAMES:
            return True
    return False


def held_after(samples, house: str, from_s: float, until_s: float) -> bool:
    """Whether ``house`` held a stone between the two times, for more
    keyframes in a row than one passing through it is seen in."""
    run = 0
    for s in samples:
        if not from_s < s.t <= until_s:
            continue
        run = run + 1 if (s.top_stones if house == "top" else s.bottom_stones) else 0
        if run > PASSING_KEYFRAMES:
            return True
    return False


def settled_ends(samples, min_end_s: float = MIN_END_S, *, ended: bool = False,
                 early_clear_s: float | None = None) -> list[GameSegment]:
    """The ends of a stream still being recorded that no later footage can move.

    Each game keeps only its settled ends, and a game with none is left out.
    An end has settled once the end after it has run ``min_end_s`` plus
    ``CONFIRM_MARGIN_S`` -- long enough that it will survive the ``min_end_s``
    filter whatever comes next, so nothing can merge across it -- or once its
    game is closed: a later game has begun, or the sheet has sat empty for
    ``GAME_GAP_S`` plus the margin, or ``ended`` says the stream is over.

    Every settled end is exactly the end ``segment_games`` gives for the whole
    video, including the boundaries, which is what lets a live timeline post
    an end without ever taking it back.

    ``early_clear_s`` also gives the first end that has not settled, once it
    has run as long as a whole end and its house has been empty that long
    (`_cleared`). That one is a candidate, not settled: later footage can
    still move it.
    """
    samples = list(samples)
    games = segment_games(samples, min_end_s)
    if not games:
        return []
    if ended:
        for game in games:
            game.closed = True
        return games

    raw = _active_house(samples)
    runs = _drop_strays(_runs(_smooth(raw), samples), raw, samples)
    house, i0, _ = runs[-1]
    empty_tail_s = samples[-1].t - samples[i0].t if house is None else 0.0

    out = []
    for game in games:
        if game is not games[-1] or empty_tail_s >= GAME_GAP_S + CONFIRM_MARGIN_S:
            game.closed = True
            out.append(game)
            continue
        # The last end is still being played. The one before it has settled
        # once the last one has run long enough; every earlier end is
        # followed by an end that is itself finished.
        last = game.ends[-1]
        keep = len(game.ends) - 1
        if keep and last.end_s - last.start_s < min_end_s + CONFIRM_MARGIN_S:
            keep -= 1
        if (early_clear_s is not None and keep < len(game.ends)
                and _cleared(samples, game.ends[keep], min_end_s, early_clear_s)):
            keep += 1
        if keep:
            game.ends = game.ends[:keep]
            game.end_s = game.ends[-1].end_s
            game.closed = False
            out.append(game)
    return out
