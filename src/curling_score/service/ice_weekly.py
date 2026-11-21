"""The weekly ice report's data: every game of the season, keyed by its
Sunday-to-Saturday week and its draw slot, with the ice rows each game stores
(service/ice_rows.py) -- all columnar, so the browser can do the arithmetic.

Like the draws list (ice_report), it is built from the sources alone and
never loads a timeline: a game's rocks were read once, when its run finished,
and live on ``Source.ice``.

A slot is one league's draw of one weekday: the 7 pm and the 9 pm games of a
Tuesday are two. The weekly change compares a slot with itself, so a slot
seen in only one week has nothing to compare and is left out (its games
counted in ``left_out``).
"""

import collections
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from curling_score.service import ice_rows
from curling_score.service.ice_report import DRAW_GAP, start_of
from curling_score.service.thinking_report import league_of

TZ = ZoneInfo("America/Los_Angeles")

# The first Sunday the report counts, when the season's early weeks are not
# to be trusted (None: the whole season). Provisional until the user decides;
# see "Check results" in the design spec.
SEASON_FLOOR: date | None = None

DAYS = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")


def _local(at: datetime) -> datetime:
    """``at`` in Seattle time (a naive time is read as UTC)."""
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(TZ)


def _sunday_on_or_before(d: date) -> date:
    return d - timedelta(days=(d.weekday() + 1) % 7)


def week_of(at: datetime) -> date:
    """The Sunday on or before ``at``'s Seattle date: the week's key."""
    return _sunday_on_or_before(_local(at).date())


def season_start(today: date) -> date:
    """The Sunday of the week holding Sep 1 of ``today``'s season (September
    to August), or of ``SEASON_FLOOR`` when that is later."""
    year = today.year if today.month >= 9 else today.year - 1
    start = _sunday_on_or_before(date(year, 9, 1))
    if SEASON_FLOOR is not None:
        start = max(start, _sunday_on_or_before(SEASON_FLOOR))
    return start


def _clock(first: datetime) -> str:
    """A draw's first start to the half hour, :45 and later going to the next
    hour: "7:00 pm" (as the spike, ana.py, names them)."""
    at = first.replace(minute=round(first.minute / 30) * 30 % 60, second=0, microsecond=0)
    if first.minute >= 45:
        at = (first + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    return f"{at.hour % 12 or 12}:{at.minute:02d} {'am' if at.hour < 12 else 'pm'}"


def _name(league: str, fmt: str, first: datetime) -> str:
    short = league.replace(" 2026-2027", "").replace(" League", "")
    return f"{short}{' · ' + fmt if fmt != 'fours' else ''} {_clock(first)}"


def build(sources, now: datetime) -> dict:
    """The payload for ``GET /api/reports/ice/weekly``.

    Games with no date, or before the season's start, are left out. The rest
    are listed (``games``, in start order) with the slot they were played in
    and their rocks (``rocks``, whose ``game`` indexes into ``games``). A game
    whose stored ice is missing or stale is ``pending`` and has no rocks."""
    start = season_start(_local(now).date())

    dated = []
    for s in sources:
        at = start_of(s)
        if at is not None and _local(at).date() >= start:
            dated.append((_local(at), s))
    dated.sort(key=lambda g: (g[0], g[1].sheet is None, g[1].sheet or 0, g[1].id))

    # A league's games on one day fall into draws wherever one starts more
    # than DRAW_GAP after the draw before it began.
    byday = collections.defaultdict(list)
    for at, s in dated:
        byday[(league_of(s)[0], s.format or "fours", at.date())].append((at, s))
    slot_of, names, weeks = {}, {}, collections.defaultdict(set)
    for (league, fmt, day), games in byday.items():
        dow, first, idx = (day.weekday() + 1) % 7, None, -1
        for at, s in games:
            if first is None or at - first > DRAW_GAP:
                first, idx = at, idx + 1
            key = (league, fmt, dow, idx)
            slot_of[s.id] = key
            names.setdefault(key, _name(league, fmt, first))
            weeks[key].add(week_of(at))

    kept = sorted(k for k in names if len(weeks[k]) > 1)
    index = {k: i for i, k in enumerate(kept)}

    games = {"sid": [], "sheet": [], "week": [], "slot": [], "version": [], "input": [],
             "pending": []}
    rocks = {"game": [], "curl_m": [], "tail_m": [], "turns": []}
    left_out = 0
    for at, s in dated:
        key = slot_of[s.id]
        if key not in index:
            left_out += 1
            continue
        ice = ice_rows.current(s)
        games["sid"].append(s.id)
        games["sheet"].append(s.sheet)
        games["week"].append(week_of(at).isoformat())
        games["slot"].append(index[key])
        games["version"].append(ice["version"] if ice else None)
        games["input"].append(ice["input"] if ice else None)
        games["pending"].append(ice is None)
        if ice:
            n = len(ice["rows"]["curl_m"])
            rocks["game"].extend([len(games["sid"]) - 1] * n)
            for col in ("curl_m", "tail_m", "turns"):
                rocks[col].extend(ice["rows"][col])

    return {
        "today_week": week_of(now).isoformat(),
        "season_start": start.isoformat(),
        "slots": [{"league": k[0], "format": k[1], "day": DAYS[k[2]], "name": names[k]}
                  for k in kept],
        "games": games,
        "rocks": rocks,
        "left_out": left_out,
    }
