"""Turn observed deliveries into an ordered, attributed sequence of shots.

Each delivery is one shot, and the stone it leaves in the house names its
thrower. What the cameras missed is placed by the rule that teams strictly
alternate.

That alternation is also an error-correcting code. If two consecutive
deliveries read as the same colour, a delivery went unseen between them, and we
insert it rather than let every later shot shift by one -- which would misname
the thrower for the rest of the end.
"""

import functools
from dataclasses import dataclass

from curling_score.game import rules


@dataclass
class Shot:
    """One delivery and the house it left behind."""

    number: int  # 1..16 within the end
    color: str
    stones: list
    t_rest_s: float
    color_inferred: bool = False  # colour came from alternation, not a new stone
    missing: bool = False  # never observed; inserted to preserve alternation
    confidence: float = 1.0
    # The delivery this shot was built from, kept so the flight and the route
    # that confirmed it survive into the timeline. None for a placeholder.
    delivery: object = None
    # The throw seen leaving the other house, when one was paired to this
    # arrival. It carries the only view we get of the stone before the far
    # hog line, so the long split and the thinking-time clock both read it.
    # None whenever the throwing-end camera did not follow the delivery.
    release: object = None
    # When this rock crossed the delivering end's tee line, for the shots no
    # release was paired to. The clock wants that instant and nothing else,
    # which is far less than "was a rock thrown at all" -- see
    # ``thinking.time_shots``. Deliberately not folded into ``release``: a
    # split needs a speed as well as an instant, and must never read one of
    # these.
    tee_s: float | None = None
    # True when ``tee_s`` is the typical lag subtracted from the arrival
    # rather than anything seen. Travels with the shot so that no total can
    # quietly absorb a guess.
    tee_estimated: bool = False
    # When this rock crossed the *throwing* end's hog line, read from the
    # side view -- see ``hogtime.time_hog_crossings``. None whenever the
    # detector would not commit to a crossing; nothing stands in for it.
    t_hog_s: float | None = None
    # hogtime's whole verdict on the side view, samples included -- kept even
    # when it refused to time the crossing, because the line pass
    # (`linetime`) measures a big-weight hit the speed bound turns away.
    hog_crossing: object = None
    # When this rock's leading edge reached the DESTINATION hog line, from that
    # end's panel, with the throwing panel's own reading beside it -- a
    # ``split.FarCrossing`` attached by ``fartime.time_far_crossings``. None
    # until that pass has run.
    far_crossing: object = None
    # Where the skip held the target broom in the second before this rock
    # crossed the throwing end's tee -- a `broomtime.TargetBroom` in house
    # metres -- or None when no pad was held still, or there is no model.
    target_broom: object = None
    # Every pad held still in that second, best first, when practice asked for
    # them all (``broomtime.time_target_brooms(all_held=True)``); `linetime`
    # moves ``target_broom`` to the one the rock was thrown at.
    held_brooms: tuple = ()
    # Where this rock's thrown line passed the skip's broom, where it sat
    # before the push and where it went -- a `linetime.Line` -- or None when
    # it could not be measured.
    line: object = None
    # Whether we believe the house we are showing. False means we could not
    # read it and a person has to fill it in -- which is a different statement
    # from an empty house, and must never be rendered as one.
    state_known: bool = True
    # What this shot did to the sheet: {"added": [...], "removed": [...],
    # "moved": [...]}, each a list of {"color", "x", "y"} (moved also carries
    # "from_x"/"from_y"/"distance_m"). The evidence a shot was a hit.
    house_delta: dict | None = None
    # Which entry in ``stones`` is the stone that was just thrown.
    delivered_stone_index: int | None = None
    # For a ``missing`` shot, why the plan put a rock there (`Unseen`).
    unseen: str | None = None


@dataclass(frozen=True)
class Unseen:
    """A rock in an end's plan that nothing saw, and what put it there:

    * ``alternation`` -- two rocks of one colour ran, so one went between;
    * ``house`` -- the sheet held more stones than rocks seen so far;
    * ``lead`` -- the recording began inside the end (`_lead_blanks`);
    * ``gap`` -- a long pause between two rocks (`GAP_FACTOR`), the one guess;
    * ``tail`` -- whatever the end is still short, after its last rock seen.

    The first three are evidence a rock was thrown. A gap and a tail are only
    where a missed rock would most likely be -- and in an end that was
    conceded, rocks that were never thrown (`timeline.concede`).
    """

    why: str


def unseen(dv) -> bool:
    """Whether a plan entry's delivery is a rock nothing saw."""
    return isinstance(dv, Unseen)


def scoring_shot(shots):
    """The shot whose house decides the end.

    The last shot that actually left stones on the sheet, not simply the last
    shot. A trailing candidate is routinely a phantom thrown up by the players
    clearing the house -- stones really are dragged down-sheet and across, which
    is a delivery in every visible respect except that the end is over -- and by
    the time it settles the sheet is bare. Four of game 1's eight ends scored
    from an empty house before this rule existed.

    One function so the review and the timeline cannot disagree about which
    moment decided an end.
    """
    return next((s for s in reversed(list(shots)) if s.stones), None)


def hammer_from_shots(shots) -> str | None:
    """Which colour holds the hammer, read from who threw first.

    The team delivering the first stone of an end does not have last rock, so
    this is observed rather than assumed -- no need to know the coin toss.
    """
    if not shots:
        return None
    return rules.other_color(shots[0].color)


# How long after a stone settles to read the house it left.
SETTLE_WINDOW_S = 12.0

# Two readings of the same resting stone differ by detector jitter and by the
# averaging ``stones_in_window`` does, but not by much; a stone that shifted
# further than this was struck.
MOVED_MIN_M = 0.30
# Beyond this, two same-coloured stones are different stones rather than one
# that moved. A stone driven right out of the house travels much further than
# this, but so does the gap between two unrelated rocks, and calling a removal
# plus an arrival a "move" would invent a collision that did not happen. Only
# where arrivals are unknown: given the thrower, nothing else can arrive, and a
# struck stone is paired however far it went (see `house_delta`).
ASSOCIATE_MAX_M = 1.50


def _xy(stone):
    """Position of a stone, however it is represented."""
    if isinstance(stone, dict):
        return float(stone["x"]), float(stone["y"])
    return float(stone.x_m), float(stone.y_m)


def _color(stone):
    return stone["color"] if isinstance(stone, dict) else stone.color


def _pos(stone) -> dict:
    x, y = _xy(stone)
    return {"color": _color(stone), "x": x, "y": y}


def _pairing(before, after, unmatched_before: float, unmatched_after: float):
    """The pairing of `before` with `after` stones of one colour that costs least.

    A pair costs the distance between the two; a stone left unpaired costs
    `unmatched_before` or `unmatched_after`. Exhaustive over which `before`
    stones are taken -- a colour has eight stones at most, so a few hundred
    states -- which is what makes it the best pairing overall rather than the
    closest pair first, the way a crowded house needs it.
    """
    d = [[((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5
          for (bx, by) in map(_xy, before)] for (ax, ay) in map(_xy, after)]

    @functools.lru_cache(maxsize=None)
    def best(j, taken):
        if j == len(after):
            return unmatched_before * (len(before) - bin(taken).count("1")), ()
        cost, rest = best(j + 1, taken)
        out = (cost + unmatched_after, (None,) + rest)
        for i in range(len(before)):
            if not taken >> i & 1:
                cost, rest = best(j + 1, taken | 1 << i)
                if cost + d[j][i] < out[0]:
                    out = (cost + d[j][i], (i,) + rest)
        return out

    return [(i, j, d[j][i]) for j, i in enumerate(best(0, 0)[1]) if i is not None]


def house_delta(before, after, moved_min_m: float = MOVED_MIN_M,
                thrower: str | None = None, delivered: int | None = None) -> dict:
    """What one delivery did to the house.

    Stones are paired with same-coloured counterparts so the pairing as a whole
    moves the stones least -- not closest pair first, which in a crowded house
    takes a nudged stone's new place for another stone that never moved and
    sends the one that was struck across the house to fill the gap.

    Nothing arrives on the sheet but the thrown rock. So given the `thrower`,
    a stone of the other colour that is not where one was before is one that
    was struck, however far it went -- and so is one of the thrower's own, once
    the thrown stone itself is known (`delivered`, an index into `after`).
    Without that, two stones further apart than ASSOCIATE_MAX_M are taken for a
    removal and an arrival rather than inventing a collision.
    """
    before, after = list(before), list(after)
    pairs = []
    for color in sorted({_color(s) for s in before + after}):
        bi = [i for i, s in enumerate(before) if _color(s) == color]
        ai = [j for j, s in enumerate(after) if _color(s) == color and j != delivered]
        known = thrower is not None and (color != thrower or delivered is not None)
        # Leaving a stone unpaired costs half the cap on each side, so a pair
        # further apart than the cap is never worth making; with the arrivals
        # known, an unpaired "after" stone costs more than any pairing can.
        cost = (0.0, 1e6) if known else (ASSOCIATE_MAX_M / 2, ASSOCIATE_MAX_M / 2)
        pairs += [(bi[i], ai[j], dist) for i, j, dist in _pairing(
            [before[i] for i in bi], [after[j] for j in ai], *cost)]

    took_b = {i for i, _, _ in pairs}
    took_a = {j for _, j, _ in pairs}
    moved = []
    for i, j, dist in sorted(pairs, key=lambda p: p[2]):
        if dist >= moved_min_m:
            fx, fy = _xy(before[i])
            moved.append({**_pos(after[j]), "from_x": fx, "from_y": fy,
                          "distance_m": dist})

    return {
        "added": [_pos(a) for j, a in enumerate(after) if j not in took_a],
        "removed": [_pos(b) for i, b in enumerate(before) if i not in took_b],
        "moved": moved,
    }


# A struck stone can only have been touched by something that came within a
# stone's width of it: two centres at contact are 2 * STONE_RADIUS_M apart. The
# slack covers the jitter in a tracked path and in a resting stone's read.
CONTACT_M = 0.43
# A collision shares the shooter's run-out between the stones, never adds to
# it, and they all slow at the same rate (`delivery.STONE_DECEL_M_S2`, itself
# on the slow side: rocks on the harness ice slow at 0.10-0.13). So a struck
# stone goes no further than the shooter would have gone from that point on.
# The slack allows for a speed read off a few tracked points.
REACH_SLACK = 1.5
# The shooter's speed at a point is read over this long either side of it.
REACH_SPEED_SPAN_S = 0.5
# Near a stone the shooter must have been followed without a break longer than
# this, or it may have passed or struck it unseen: players crowd over a hit,
# and the tracked path has holes of 0.7-2 s there on the harness games.
REACH_SEEN_WITHIN_M = 1.0
REACH_MAX_HOLE_S = 0.3


def _speed_into(track, k: int) -> float:
    """How fast the tracked stone was arriving at ``track[k]``: over the
    REACH_SPEED_SPAN_S before it, never after, since a shooter that struck
    something there stopped or turned on the spot."""
    t = track[k][0]
    near = [p for p in track[:k + 1] if t - p[0] <= REACH_SPEED_SPAN_S]
    a, b = near[0], near[-1]
    if b[0] <= a[0]:
        return 0.0
    return ((b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5 / (b[0] - a[0])


def _followed_near(track, x: float, y: float) -> bool:
    """Whether the shooter was followed without a hole wherever it was within
    REACH_SEEN_WITHIN_M of (x, y)."""
    d = [((p[1] - x) ** 2 + (p[2] - y) ** 2) ** 0.5 for p in track]
    return all(b[0] - a[0] <= REACH_MAX_HOLE_S for i, (a, b) in enumerate(zip(track, track[1:]))
               if min(d[i], d[i + 1]) <= REACH_SEEN_WITHIN_M)


def _run_out(track, x: float, y: float):
    """How near the tracked shooter came to (x, y), and how much further it
    could have sent a stone from there: the run-out its speed carries where it
    first came within CONTACT_M, or at its nearest if it never did."""
    from curling_score.detect.delivery import STONE_DECEL_M_S2

    gaps = [((p[1] - x) ** 2 + (p[2] - y) ** 2) ** 0.5 for p in track]
    k = next((i for i, g in enumerate(gaps) if g <= CONTACT_M),
             min(range(len(gaps)), key=gaps.__getitem__))
    v = _speed_into(track, k)
    return min(gaps), v * v / (2 * STONE_DECEL_M_S2)


def _to_leave_play(x: float, y: float) -> float:
    """How far a stone at (x, y) has to travel to be out of play: through the
    back line or onto a sideline, whichever is nearer."""
    from curling_score.geometry import constants as C

    return max(0.0, min(y - C.THROUGH_BACK_Y_M, C.SIDELINE_ABS_X_M - abs(x)))


def _unreachable(delta: dict, dv, previous=()) -> list:
    """The changes in ``delta`` the delivery ``dv`` cannot have made.

    A stone is struck by the shooter, or by a stone the shooter struck, so a
    removal or a move needs a path that came within CONTACT_M of the stone --
    directly, or through a stone of ``previous`` the path came that near -- and a
    run-out from there long enough to send it as far as it went: out of play
    for a removal, its distance for a move. A change that fails either is the
    house read losing or misplacing a stone -- players standing over it, or
    already clearing (f_0zkA, f_0ZH3, f_04v6) -- not a hit.

    Judged only where the shooter was followed to its rest, and only for
    stones down-sheet of where its track began: what happened before it came
    into view, or after it was lost, nothing here can rule out.
    """
    track = getattr(dv, "track", ()) or ()
    if len(track) < 2 or not getattr(dv, "came_to_rest", False):
        return []
    top = track[0][2]
    claims = ([("removed", c, c["x"], c["y"], _to_leave_play(c["x"], c["y"]))
               for c in delta["removed"]]
              + [("moved", c, c["from_x"], c["from_y"], c["distance_m"])
                 for c in delta["moved"]])
    claims = [c for c in claims
              if c[3] < top - CONTACT_M and _followed_near(track, c[2], c[3])]
    reach = {id(c[1]): _run_out(track, c[2], c[3]) for c in claims}
    # Every stone the shooter came within reach of can pass the hit on --
    # read as moved or not: one nudged less than MOVED_MIN_M is no move, and
    # can still drive the stone behind it (-f3R g1 e3 r16, a guard tapped
    # 0.2 m into a red that went 0.4 m deeper).
    struck = []
    for p in previous:
        px, py = _xy(p)
        gap, run = _run_out(track, px, py)
        if gap <= CONTACT_M:
            struck.append((px, py, run))
    # What a stone struck by one the shooter struck could carry is no more
    # than the shooter had at the first.
    chain = max((run for _, _, run in struck), default=0.0)
    out = []
    for kind, c, x, y, need in claims:
        gap, run = reach[id(c)]
        if gap > CONTACT_M:
            near = [1 for px, py, _ in struck if (px, py) != (x, y) and
                    ((px - x) ** 2 + (py - y) ** 2) ** 0.5 <= CONTACT_M + chain]
            run = chain if near else 0.0
        if need > run * REACH_SLACK:
            out.append((kind, c))
    return out


# The players clearing the house after the last rock do not always wait for it
# to stop. s_1EJGWBv46q5BUtMzT end 1's yellow draw was sliding at 0.4 m/s, 0.8 m
# from the tee, when it was shoved off to the back corner at 1.2 m/s. Its track
# ran on through the shove, so the stone never came to rest, the house was read
# in the clearing, and the end was scored from rock 15: red 2 where the board
# had yellow 1. A stone never speeds itself up -- sweeping only slows its
# slowing, and a collision shares its speed out -- so a track that picks up
# speed sharply has a hand on it. The speed before is read over PUSH_BEFORE_S
# up to the point and the speed after over PUSH_AFTER_S from it.
PUSH_BEFORE_S = 0.5
PUSH_AFTER_S = 0.3
# Picked up this many times over, and by this much: a track's own jitter at
# 10 fps is a few centimetres a sample.
PUSH_RATIO = 2.0
PUSH_GAIN_M_S = 0.4
# All but stopped, and at the house: players wait for that. A first speed-up
# anywhere else -- faster, or up the sheet where the panel's scale squeezes a
# running stone's speed -- is the tracking, and the rule stays out of it.
PUSH_MAX_SPEED_M_S = 0.5
PUSH_NEAR_TEE_M = 2.4
# Followed without a break across it: on the 2026-27 league timelines every
# speed-up that crossed a hole of a second or more in the track was a stone
# lost and found again somewhere else, not a push.
PUSH_MAX_HOLE_S = 0.3
# The pushed stone's read: seen sliding there, never seen at rest.
PUSHED_STONE_CONFIDENCE = 0.8


def _speed(track, i: int, j: int) -> float:
    dt = track[j][0] - track[i][0]
    if dt <= 0:
        return 0.0
    return ((track[j][1] - track[i][1]) ** 2 + (track[j][2] - track[i][2]) ** 2) ** 0.5 / dt


def _pushed_at(track) -> int | None:
    """The sample at which a stone all but stopped at the house was pushed,
    or None. Only the track's first sharp speed-up is judged."""
    from bisect import bisect_left, bisect_right

    from curling_score.detect.delivery import MIN_TRAVEL_M

    ts = [p[0] for p in track]
    for i in range(1, len(track)):
        if track[0][2] - track[i][2] < MIN_TRAVEL_M:
            continue
        a = bisect_right(ts, ts[i] - PUSH_BEFORE_S) - 1
        b = bisect_left(ts, ts[i] + PUSH_AFTER_S)
        if a < 0 or b >= len(ts):
            continue
        if any(ts[k + 1] - ts[k] > PUSH_MAX_HOLE_S for k in range(a, b)):
            continue
        v0, v1 = _speed(track, a, i), _speed(track, i, b)
        if v1 >= PUSH_RATIO * v0 and v1 >= v0 + PUSH_GAIN_M_S:
            at_house = (track[i][1] ** 2 + track[i][2] ** 2) ** 0.5 <= PUSH_NEAR_TEE_M
            return i if v0 <= PUSH_MAX_SPEED_M_S and at_house else None
    return None


def _pushed_off(dv, previous):
    """``dv`` as it was when the players pushed it, still sliding: its rest
    and its track end there. None unless it was never seen coming to rest,
    was pushed (`_pushed_at`), and touched no stone of ``previous`` first --
    after a contact the speed-up may be the tracker on a struck stone."""
    from dataclasses import replace

    track = getattr(dv, "track", ()) or ()
    if getattr(dv, "came_to_rest", True) or len(track) < 2:
        return None
    i = _pushed_at(track)
    if i is None:
        return None
    path = track[:i + 1]
    for p in previous:
        px, py = _xy(p)
        if min(((q[1] - px) ** 2 + (q[2] - py) ** 2) ** 0.5 for q in path) <= CONTACT_M:
            return None
    t, x, y = path[-1]
    return replace(dv, t_rest=t, rest_x_m=x, rest_y_m=y, travel_m=path[0][2] - y,
                   came_to_rest=True, track=tuple(path))


def _put_back(stones, previous, vetoed) -> list:
    """``stones`` with each change in ``vetoed`` undone: a stone read as
    removed is back where it sat, and one read as moved is back where it was."""
    stones = list(stones)
    for kind, c in vetoed:
        was = next((p for p in previous if _color(p) == c["color"]
                    and _xy(p) == ((c["x"], c["y"]) if kind == "removed"
                                   else (c["from_x"], c["from_y"]))), None)
        if was is None:
            continue
        if kind == "removed":
            stones.append(was)
        else:
            stones = [was if _color(s) == c["color"] and _xy(s) == (c["x"], c["y"]) else s
                      for s in stones]
    return stones


# A rock that strikes a stone stops at least a stone's width (0.28 m) from
# where that stone sat; one read closer than this to a stone already there of
# its colour is that stone, unmoved. Raises measured 0.19-0.30 m on the harness
# games; a misread rest 0.00-0.08 m.
SAME_SPOT_M = 0.15


def _delivered_index(stones, dv, previous=(), tol_m: float = 0.45) -> int | None:
    """Which stone in the house is the one just thrown.

    The nearest stone of the delivery's own colour to where it was last seen.
    A shooter that rolled out, or a rest position taken from a house change
    rather than from the stone itself, can leave nothing close enough -- in
    which case we say so rather than pointing at a bystander. A stone that was
    already on that spot before the shot, in `previous`, is a bystander too.
    """
    sat = [_xy(p) for p in previous if _color(p) == dv.color]
    best, best_d = None, tol_m
    for i, s in enumerate(stones):
        if _color(s) != dv.color:
            continue
        x, y = _xy(s)
        if any(((x - px) ** 2 + (y - py) ** 2) ** 0.5 < SAME_SPOT_M for px, py in sat):
            continue
        d = ((x - dv.rest_x_m) ** 2 + (y - dv.rest_y_m) ** 2) ** 0.5
        if d <= best_d:
            best, best_d = i, d
    return best


# A gap this many times the end's own median is long enough to hold a delivery
# we never saw. Judged against the end rather than a fixed number of seconds,
# because how long a team takes over a rock varies a lot between ends.
GAP_FACTOR = 1.7
# How many blanks are worth placing. The parity-and-gap argument below is
# decisive when an end is a rock or three short; it is worthless when half the
# end is missing, where every position would be invented. An end shorter than
# that is a detection failure rather than a few unseen rocks, and saying so at
# the end level beats scattering eight meaningless blanks through it.
MAX_FILL = 4


def _fill_short_end(seq, per_end: int, max_fill: int = MAX_FILL,
                    house_sizes=None, base: int = 0):
    """Mark the deliveries an end is missing, and where they went.

    ``fit_end`` enforces strict alternation by dropping candidates, so by the
    time we see a sequence it always alternates and never repeats a colour --
    which means a missed delivery shows up only as an end that is *short*, not
    as a break in the pattern. Sixteen rocks are thrown; anything less was
    thrown and not seen.

    Where they go is constrained more tightly than it looks. Inserting a single
    blank between two alternating neighbours would break the alternation, so a
    mid-end insertion has to come in pairs; an odd remainder can only belong at
    the end. On the reference VOD that decides every case on its own: the two
    ends missing one rock can only be missing their last, and the two missing
    three have exactly one gap long enough to hold a pair.

    Timing alone would not have done it -- one end has three gaps at twice its
    median and is only one rock short, because teams stop to confer and to
    measure. The parity rule is what makes the guess honest.

    ``house_sizes`` -- how many stones the sheet held after each seen delivery,
    in order -- is harder evidence still, and is used first. The sheet cannot
    hold more stones than rocks have been thrown, so a house of three after
    what looked like the first delivery means two went by unseen before it.
    That is exactly the case the gap rule cannot reach: a rock missed before
    the first one we saw leaves no gap between deliveries at all, and the
    blanks for it used to be appended to the end of the end, where they named
    the wrong throwers for every shot in between.
    ``base`` counts stones that were on the sheet before any rock was thrown,
    which doubles places there.
    """
    short = per_end - len(seq)
    if not 0 < short <= max_fill:
        return seq
    seq = list(seq)

    if house_sizes:
        sizes = iter(house_sizes)
        p = 0
        while p < len(seq):
            color, dv = seq[p]
            if not unseen(dv):
                need = next(sizes, 0) - base - (p + 1)
                if need > 0 and p == 0:
                    # Before the first rock seen there is no neighbour to
                    # alternate against, so any number of blanks fits: the
                    # colours simply run backwards from the first rock's.
                    k = min(need, short)
                    lead = [(color if (k - i) % 2 == 0 else rules.other_color(color),
                             Unseen("house")) for i in range(k)]
                    seq[0:0] = lead
                    short -= k
                    p += k
                elif need > 0:
                    # Mid-end, pairs -- for the same parity reason as below: a
                    # lone blank between two alternating neighbours cannot exist.
                    pairs = min((need + 1) // 2, short // 2)
                    pair = [(color, Unseen("house")), (rules.other_color(color), Unseen("house"))]
                    seq[p:p] = pair * pairs
                    short -= 2 * pairs
                    p += 2 * pairs
            p += 1

    real = [(i, dv) for i, (_c, dv) in enumerate(seq) if not unseen(dv)]
    if short >= 2 and len(real) >= 3:
        gaps = sorted(
            ((b.t_enter - a.t_enter, ib) for (_ia, a), (ib, b) in
             zip(real, real[1:])),
            reverse=True,
        )
        median = sorted(g for g, _ in gaps)[len(gaps) // 2]
        # Biggest gaps first, and apply them back to front so the earlier
        # insertion points keep their meaning.
        chosen = []
        for gap, at in gaps:
            if short < 2 or gap < GAP_FACTOR * median:
                break
            chosen.append(at)
            short -= 2
        for at in sorted(chosen, reverse=True):
            before = seq[at - 1][0]
            first = rules.other_color(before)
            seq[at:at] = [(first, Unseen("gap")), (rules.other_color(first), Unseen("gap"))]

    # Whatever is left was thrown after the last delivery we saw -- or was
    # never thrown at all, if the end was conceded. The charter can say which.
    for _ in range(short):
        seq.append((rules.other_color(seq[-1][0]) if seq else "red", Unseen("tail")))
    return seq


def _lead_blanks(seq, per_end: int):
    """Every rock ``seq`` is short of a full end, as blanks before its first:
    what a recording that began inside the end missed. The colours run
    backwards from the first rock seen, so the last rock seen is the end's
    last and its thrower holds the hammer. No `MAX_FILL` cap: with no gap to
    place, a missed start of any length has one home."""
    short = per_end - len(seq)
    if short <= 0 or not seq:
        return seq
    first = seq[0][0]
    lead = [(first if (short - i) % 2 == 0 else rules.other_color(first), Unseen("lead"))
            for i in range(short)]
    return lead + list(seq)


def _with_placeholders(deliveries):
    """Deliveries in order, with a gap marked wherever alternation breaks.

    Yields ``(color, delivery_or_None)``. Two deliveries of the same colour
    running means one between them was never seen; naming it keeps every later
    thrower correct and gives the viewer an explicit blank to chart, which is
    the honest thing to show for a shot we could not read.
    """
    out = []
    prev = None
    for dv in deliveries:
        if prev is not None and dv.color == prev:
            out.append((rules.other_color(prev), Unseen("alternation")))
        out.append((dv.color, dv))
        prev = dv.color
    return out


def from_deliveries(deliveries, frames, settle_window_s: float = SETTLE_WINDOW_S,
                    thrown_by=None, fmt=None, before=(), base: int = 0,
                    joined_late: bool = False, house_frames=None,
                    held: list | None = None):
    """Build the shot list from observed deliveries.

    Not inferred from how the house changed between settled states, which
    could not tell a thrown stone from one the players pushed back up the sheet
    between ends, so an end's "final" house was read from the staging that
    follows it -- on the reference VOD, seven minutes and eight stones after the
    last shot, scoring an end 5-0 that the club scored 0-1.

    Reading the house in the quiet window after each delivery settles fixes
    that, and the delivered stone names its own thrower, so no colour has to be
    inferred from the alternation rule.

    ``thrown_by`` maps ``id(delivery)`` to the ``Release`` it was paired with,
    keyed by identity because two deliveries of a colour can compare equal.
    ``fmt`` sets how many rocks an end holds; four-player unless told.
    ``before`` is the house rock 1 was thrown into (doubles' placed stones), and
    ``base`` how many of those the house reads count.

    ``joined_late`` says the recording began inside this end -- a stream that
    came up after the first rocks were thrown -- so every rock it is short was
    thrown before the first one seen (`_lead_blanks`), not wherever the gaps
    and house counts would put them.

    ``house_frames``, when given, are what the houses are read from; the rest
    reads ``frames``. The delivery tracking keeps same-colour stones a stone's
    width apart, and two touching stones at rest read closer than that
    (`rocks.ONE_STONE_M`), so the house wants the detector's own frames.

    A stone a read loses is put back where it sat if a player's box stood over
    its spot whenever it went unseen (`detect.cover`): the read cannot see it,
    which is not the stone gone. The boxes come with the house frames; frames
    without any change nothing. ``held``, when given, collects each stone put
    back as ``{"shot", "color", "x", "y"}``.
    """
    from curling_score.detect.cover import covered
    from curling_score.detect.rest import stones_in_window, until_disturbed
    from curling_score.game.format import FOURS

    deliveries = sorted(deliveries, key=lambda d: d.t_enter)
    frames = list(frames)
    if not deliveries or not frames:
        return []
    house = frames if house_frames is None else list(house_frames)
    per_end = (fmt or FOURS).delivered_per_end

    houses: dict[int, list] = {}
    reads: dict[int, list] = {}
    for i, dv in enumerate(deliveries):
        # Read between this stone settling and the next one being thrown.
        start = dv.t_rest
        limit = deliveries[i + 1].t_enter if i + 1 < len(deliveries) else float("inf")
        end = min(start + settle_window_s, limit)
        window = [(t, d) for t, d in house if start <= t <= end]
        if not window:
            window = [
                (t, d) for t, d in house if start <= t <= start + settle_window_s
            ]
        # The last rock's window has nothing to end it but the clock, and runs
        # on into the players clearing the house (s_0kdoX2XVKN5e2lBUF end 4:
        # four seconds after rock 16 stopped), so it ends where a settled stone
        # is first moved by hand. Between rocks the vote over the window stays
        # as it was: a stone lifted off there -- out of play at the side -- is
        # outvoted, where a cut would hand its removal to the next rock.
        if window and i + 1 == len(deliveries):
            # A prefix, taken by length: until_disturbed hands back plain
            # lists, and the frames' player boxes must stay with the read.
            window = window[:len(until_disturbed(window))]
        houses[i] = stones_in_window(window) if window else []
        reads[i] = window

    out: list[Shot] = []
    previous: list = list(before)
    seen = 0
    if joined_late:
        plan = _lead_blanks(_with_placeholders(deliveries), per_end)
    else:
        plan = _fill_short_end(_with_placeholders(deliveries), per_end,
                               house_sizes=[len(houses[i]) for i in range(len(deliveries))],
                               base=base)
    for color, dv in plan:
        if len(out) >= per_end:
            break
        if unseen(dv):
            # A delivery we never saw. Its house is unknown -- not empty -- and
            # the previous house is the last thing we actually observed, so the
            # next shot's delta is still measured against something real.
            out.append(
                Shot(
                    number=len(out) + 1,
                    color=color,
                    stones=[],
                    t_rest_s=float("nan"),
                    color_inferred=True,
                    missing=True,
                    confidence=0.0,
                    state_known=False,
                    unseen=dv.why,
                )
            )
            continue
        stones, window = houses[seen], reads[seen]
        seen += 1
        release = (thrown_by or {}).get(id(dv)) or getattr(dv, "release", None)
        # The last rock pushed off while still sliding, having touched
        # nothing: the house is the one it found, with it where the players
        # took it. The read after is the clearing -- they had already begun.
        pushed = _pushed_off(dv, previous) if seen == len(deliveries) else None
        if pushed is not None:
            from curling_score.detect.rocks import Detection

            dv = pushed
            stones = [*previous, Detection(color=dv.color, x_m=dv.rest_x_m, y_m=dv.rest_y_m,
                                           x_px=0.0, y_px=0.0, area_px=0.0,
                                           confidence=PUSHED_STONE_CONFIDENCE)]
            window = []
        thrown = (len(stones) - 1 if pushed is not None
                  else _delivered_index(stones, dv, previous))
        # A stone lost while a player stood over it is still where it sat.
        # Every rock, unlike the reach veto below: this needs no tracked path,
        # only the read's own frames -- the last rock's cut at the first hand
        # on a settled stone, so the players clearing the house are not held
        # against it.
        if window:
            hidden = [("removed", c) for c in house_delta(
                previous, stones, thrower=dv.color, delivered=thrown)["removed"]
                if covered(c["x"], c["y"], c["color"], window)]
            if hidden:
                stones = _put_back(stones, previous, hidden)
                if held is not None:
                    held.extend({"shot": len(out) + 1, "color": c["color"],
                                 "x": c["x"], "y": c["y"]} for _, c in hidden)
        # A stone this rock could not have reached is still where it was.
        # Only the last rock: between rocks the next read settles it, and
        # the tracking and the panel scale up-sheet are too rough to overrule
        # a real hit there (harness 10/29: 45 of 51 such vetoes were wrong).
        vetoed = [] if seen < len(deliveries) else _unreachable(
            house_delta(previous, stones, thrower=dv.color, delivered=thrown), dv, previous)
        if vetoed:
            stones = _put_back(stones, previous, vetoed)
        out.append(
            Shot(
                number=len(out) + 1,
                color=dv.color,
                stones=stones,
                t_rest_s=dv.t_rest,
                color_inferred=False,
                missing=False,
                confidence=1.0 if dv.came_to_rest else 0.8,
                delivery=dv,
                # Paired with its arrival, or -- a rock nothing saw arrive --
                # the release the delivery was made from.
                release=release,
                # An empty reading is normally a failure to see the house --
                # the stone just thrown has to be somewhere. The exception is a
                # stone that ran out of play, which legitimately leaves the
                # house exactly as it found it, empty included.
                state_known=bool(stones) or not dv.came_to_rest,
                house_delta=house_delta(previous, stones, thrower=dv.color,
                                        delivered=thrown),
                delivered_stone_index=thrown,
            )
        )
        previous = stones
    return out
