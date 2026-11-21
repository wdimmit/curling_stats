"""The ice maker's rocks, in Python: a port of the browser's ``iceRocks``
(frontend/core/ice.mjs, with the helpers it leans on in line.mjs, timeline.mjs,
format.mjs and shots.mjs), kept in step with it by tests/test_ice_rows.py,
which runs the same documents through both and compares every row.

One row per rock that came to rest in the house without touching a stone and
whose turn is known: the end it was thrown in, the curl (sideways at rest from
the thrown line, + the way it was turned), the last-10 m bend, and the turns
from the hog line to rest. The browser reads them from the review timeline on
every page view; the weekly report wants them for every game of a week, so the
service stores them on each game (``summarize``) and the report adds them up.

Change ice.mjs, line.mjs or the timeline's shot order and this must follow:
bump ICE_ROWS_VERSION, so stored rows read as stale and are recomputed.

Names follow the JS (in snake_case). Where JS and Python differ the port goes
the JS way: truthiness (``{}`` and ``[]`` are truthy there), ``typeof v ===
"number"`` (a bool is not one), ``Number.isInteger``, and ``lstsq``'s own
normal equations rather than numpy's, whose numerics and failure cases differ.
"""

import math

from curling_score import timeline
from curling_score.geometry import constants as C

# Bump when ice.mjs / line.mjs / the shot order change what a game's rows are.
ICE_ROWS_VERSION = 1

# -- line.mjs ---------------------------------------------------------------
LINE_SCHEMA = 6
HOG_Y = 34.747 - 6.401                    # the throwing hog line, house metres
# A rock this close to a stone its throw disturbed has hit it: two radii
# centre to centre, and 10 cm for the positions' own error.
CONTACT_M = 2 * C.STONE_RADIUS_M + 0.10
CURL_MIN_M = 0.05                         # as linetime.CURL_MIN_M
# A break in the overhead track (line.mjs has the measurements behind these).
BREAK_WINDOW_S = 0.5
BREAK_WINDOW_N = 4                        # samples each side; fewer is a gap
BREAK_MIN = 0.5
BREAK_SPEED_MIN = 0.25                    # m/s
BREAK_FAR_Y = 3.8
PATH_CONTACT_M = CONTACT_M + 0.10

# -- ice.mjs ----------------------------------------------------------------
# The house's edge, as constants.mjs R.inHouse writes it. geometry's
# IN_HOUSE_MAX_D_M (1.829 + 0.142) is 1.9709999999999999, one ulp under.
IN_HOUSE_M = 1.971
TAIL_M = 10
RPM_PER_TURN = 2.5

_INF = float("inf")
_NAN = float("nan")


# -- JS semantics -----------------------------------------------------------
def _is_number(v) -> bool:
    """``typeof v === "number"``."""
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_integer(v) -> bool:
    """``Number.isInteger(v)``: a whole number, 3.0 included, a bool not."""
    if isinstance(v, bool):
        return False
    return isinstance(v, int) or (isinstance(v, float) and math.isfinite(v) and v.is_integer())


def _truthy(v) -> bool:
    """JS truthiness: null, false, 0, NaN and "" are falsy; ``{}`` and ``[]`` are not."""
    if v is None or v is False:
        return False
    if isinstance(v, (int, float)):
        return not (v == 0 or v != v)
    if isinstance(v, str):
        return v != ""
    return True


def _get(o, key):
    """``o?.key`` over a parsed document: None unless ``o`` is an object."""
    return o.get(key) if isinstance(o, dict) else None


def _coerce(v) -> float:
    """JS's number coercion for the few places arithmetic meets a stray value."""
    if v is None:
        return 0.0
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return v
    return _NAN


def _schema_reads_lines(doc) -> bool:
    """``Number(doc?.schema_version) >= LINE_SCHEMA``: false for anything else."""
    v = _get(doc, "schema_version")
    if isinstance(v, str):
        try:
            v = float(v) if v.strip() else 0.0
        except ValueError:
            return False
    elif v is None:
        v = 0.0
    elif isinstance(v, bool):
        v = float(v)
    elif not isinstance(v, (int, float)):
        return False
    return v >= LINE_SCHEMA


def _fsum(xs) -> float:
    """``xs.reduce((a, x) => a + x, 0)``: left to right, no compensation."""
    a = 0
    for x in xs:
        a += x
    return a


# -- format.mjs -------------------------------------------------------------
def _doubles(doc) -> bool:
    """``lineWithoutBroom(formatOf(doc))``: a document's format block is
    trusted only when it carries a throw table of whole numbers and positions;
    anything else is four-player."""
    f = _get(doc, "format")
    if (isinstance(f, dict) and isinstance(f.get("positions"), list)
            and isinstance(f.get("throw_table"), list) and f["throw_table"]
            and all(_is_integer(r) for r in f["throw_table"])):
        return f.get("name") == "doubles"
    return False


# -- line.mjs ---------------------------------------------------------------
def _rest_of(shot):
    """Where this rock came to rest, when the house says which stone it was."""
    i = _get(shot, "delivered_stone_index")
    stones = _get(shot, "stones")
    s = None
    if _is_integer(i) and isinstance(stones, list) and 0 <= i < len(stones):
        s = stones[int(i)]
    if isinstance(s, dict) and _is_number(s.get("x")) and _is_number(s.get("y")):
        return {"x": s["x"], "y": s["y"]}
    return None


def _line_x(shot, y):
    """The thrown line's x at depth y: through the hog line and the broom, or
    for a doubles rock nobody held a broom for, the hog line and the tee."""
    l, b = _get(shot, "line"), _get(shot, "target_broom")
    at_hog = _get(l, "at_hog")
    if not _truthy(l) or _get(at_hog, "x") is None:
        return None
    hog_x = _coerce(at_hog["x"])
    at_broom, at_tee = _get(l, "at_broom"), _get(l, "at_tee")
    if _truthy(b) and _get(at_broom, "x") is not None:
        k = (_coerce(at_broom["x"]) - hog_x) / (_coerce(_get(b, "y")) - HOG_Y)
        return hog_x + k * (y - HOG_Y)
    if not _truthy(b) and _get(at_tee, "x") is not None:
        k = (_coerce(at_tee["x"]) - hog_x) / (0 - HOG_Y)
        return hog_x + k * (y - HOG_Y)
    return None


def _struck_stones(shot):
    """The stones this rock's throw disturbed, where they sat before it."""
    d = _get(shot, "house_delta")
    removed = _get(d, "removed")
    moved = _get(d, "moved")
    pts = [{"x": _get(s, "x"), "y": _get(s, "y")} for s in (removed if isinstance(removed, list) else [])]
    pts += [{"x": _get(s, "from_x"), "y": _get(s, "from_y")} for s in (moved if isinstance(moved, list) else [])]
    return [p for p in pts if _is_number(p["x"]) and _is_number(p["y"])]


def _velocity(pts):
    """Least-squares velocity through {t, x, y} samples."""
    tm = _fsum(p["t"] for p in pts) / len(pts)
    stt = _fsum((p["t"] - tm) * (p["t"] - tm) for p in pts)
    if not stt > 0:
        return None
    return {k: _fsum((p["t"] - tm) * p[k] for p in pts) / stt for k in ("x", "y")}


def _track_break(track, standing):
    """Where a track of [t, x, y] breaks beside a stone that stood there: the
    peak of the first run of breaks within reach of one of ``standing``, and
    not at the panel's far edge. -1 when there is none."""
    pts = [{"t": p[0], "x": p[1], "y": p[2]} for p in track]
    runs = []
    run = None
    for i, p in enumerate(pts):
        before = [q for q in pts[:i + 1] if p["t"] - q["t"] <= BREAK_WINDOW_S + 1e-6]
        after = [q for q in pts[i:] if q["t"] - p["t"] <= BREAK_WINDOW_S + 1e-6]
        vin = _velocity(before) if len(before) >= BREAK_WINDOW_N else None
        vout = _velocity(after) if len(after) >= BREAK_WINDOW_N else None
        speed = math.hypot(vin["x"], vin["y"]) if vin else 0
        # A rock leaves a stone it strikes slower than it came. A track that
        # speeds up is following the stone that was struck.
        size = (math.hypot(vout["x"] - vin["x"], vout["y"] - vin["y"]) / speed
                if vout and speed >= BREAK_SPEED_MIN and math.hypot(vout["x"], vout["y"]) < speed
                else 0)
        if size < BREAK_MIN:
            run = None
            continue
        if run is None:
            run = []
            runs.append(run)
        run.append((i, size))
    for r in runs:
        i, best = r[0]
        for j, size in r[1:]:
            if size > best:
                i, best = j, size
        p = pts[i]
        if p["y"] <= BREAK_FAR_Y and any(math.hypot(p["x"] - s["x"], p["y"] - s["y"]) <= CONTACT_M
                                         for s in standing):
            return i
    return -1


def _curl_end(shot):
    """Where curl stops being measured: the rock's last position before it
    came within reach of a stone its throw disturbed, else where it came to
    rest (see line.mjs ``curlEnd`` for the why of each branch). ``hit`` without
    a position: it was already touching when first seen. None: nothing to
    measure to."""
    hits = _struck_stones(shot)
    path = _get(_get(shot, "line"), "path")
    if hits:
        def reach(p):
            return min(math.hypot(p["x"] - h["x"], p["y"] - h["y"]) for h in hits)

        t = _get(shot, "track")
        track = t if isinstance(t, list) else []
        sources = [
            [{"x": p[1], "y": p[2]} for p in track],
            [{"x": p[1], "y": p[0]} for p in (path if isinstance(path, list) else [])],
        ]
        touched, best = False, None
        for pts in sources:
            i = next((n for n, p in enumerate(pts) if reach(p) <= CONTACT_M), -1)
            if i < 0:
                continue
            touched = True
            if i > 0 and (best is None or reach(pts[i - 1]) < reach(best)):
                best = pts[i - 1]
        if touched:
            return {"x": best["x"], "y": best["y"], "hit": True} if best else {"hit": True}
        before = _get(shot, "stones_before")
        standing = [p for p in [*hits, *(before if isinstance(before, list) else [])]
                    if _is_number(_get(p, "x")) and _is_number(_get(p, "y"))]
        i = _track_break(track, standing)
        if i > 0:
            return {"x": track[i - 1][1], "y": track[i - 1][2], "hit": True}
        # Only past where the overhead lost it.
        lost = track[-1][2] if track else _INF
        near = None
        for p in sources[1]:
            if p["y"] < lost and (near is None or reach(p) < reach(near)):
                near = p
        if near is not None and reach(near) <= PATH_CONTACT_M:
            return {"x": near["x"], "y": near["y"], "hit": True}
    end = _rest_of(shot)
    if end is None and isinstance(path, list) and path:
        end = {"x": path[-1][1], "y": path[-1][0]}
    return {**end, "hit": False} if end else None


def _curl_of(shot):
    """How far the rock had curled off its thrown line by ``_curl_end``;
    None without a line or an end to measure to."""
    end = _curl_end(shot)
    if end is None:
        return None
    lx = _line_x(shot, end["y"]) if _is_number(end.get("x")) else None
    if lx is None:
        return {"hit": end["hit"], "m": None, "dir": None}
    m = end["x"] - lx
    return {"hit": end["hit"], "m": m,
            "dir": None if abs(m) < CURL_MIN_M else "right" if m > 0 else "left"}


def _line_reason(shot, doc):
    """Why this rock has no line to read, or None. Fail closed, as the JS does."""
    if not _schema_reads_lines(doc):
        return "This chart predates line measurement"
    if (_get(shot, "shot_type") or "unknown") == "not_thrown":
        return "This rock was never thrown"
    if _truthy(_get(shot, "missing")):
        return "This rock was never seen"
    if not _truthy(_get(shot, "target_broom")) and not _doubles(doc):
        return "No broom was held still before the release"
    if not _truthy(_get(shot, "line")):
        return "The hog-line camera lost this rock"
    return None


# -- ice.mjs ----------------------------------------------------------------
def _lstsq(X, y):
    """Least squares: the b minimising |X b - y|, through the normal
    equations and Gauss-Jordan elimination with partial pivoting; None when
    they are singular."""
    k = len(X[0]) if X else 0
    S = [[0] * (k + 1) for _ in range(k)]
    for n, row in enumerate(X):
        for i in range(k):
            for j in range(k):
                S[i][j] += row[i] * row[j]
            S[i][k] += row[i] * y[n]
    for i in range(k):
        p = i
        for r in range(i + 1, k):
            if abs(S[r][i]) > abs(S[p][i]):
                p = r
        S[i], S[p] = S[p], S[i]
        if abs(S[i][i]) < 1e-12:
            return None
        for r in range(k):
            if r == i:
                continue
            f = S[r][i] / S[i][i]
            for c in range(i, k + 1):
                S[r][c] -= f * S[i][c]
    return [row[k] / row[i] for i, row in enumerate(S)]


def _tangent_at(path, y0, half=2.0):
    """dx/dy of ``path`` ([[y, x], ...]) at y0, and its x there, from a
    quadratic through the points within ``half`` m; None without enough."""
    pts = [p for p in path if abs(p[0] - y0) <= half]
    if len(pts) < 5:
        return None
    ys = [p[0] for p in pts]
    if max(ys) - min(ys) < 1.5 * half:
        return None
    # x = a + b u + c u^2, u = y - y0.
    b = _lstsq([[1, p[0] - y0, (p[0] - y0) * (p[0] - y0)] for p in pts], [p[1] for p in pts])
    return {"slope": b[1], "x": b[0]} if b else None


def _tail_bend(path, rest, d=TAIL_M):
    """How far the rock bent over its last ``d`` m: its x at rest against where
    the path's tangent ``d`` m before rest would have taken it."""
    if not isinstance(path, list) or not rest:
        return None
    t = _tangent_at(path, rest["y"] + d)
    return rest["x"] - (t["x"] - t["slope"] * d) if t else None


def _rpm_of(spin):
    """The rock's rate as thrown: a range's middle when only a range was read."""
    rpm = _get(spin, "rpm")
    if _is_number(rpm):
        return rpm
    r = _get(spin, "rpm_range")
    return (_coerce(r[0]) + _coerce(r[1])) / 2 if isinstance(r, list) and len(r) == 2 else None


# -- timeline.mjs -----------------------------------------------------------
def _ordered_shots(end):
    """The end's shots in the order they were thrown, each carrying the house
    it was thrown into (``stones_before``): the last one read before it, as
    buildGameView lays it out. Rock 1 is thrown into doubles' placed stones, or
    an empty house; a rock never seen, or seen with no reading of the house,
    leaves the house as it was. Copies: the document is not touched."""
    shots = end.get("shots")
    shots = shots if isinstance(shots, list) else []
    placement = end.get("placement")
    house = [s for s in (_get(placement, "house"), _get(placement, "guard")) if _truthy(s)]
    out = []
    for s in timeline._reorder(shots):
        out.append({**s, "stones_before": house})
        if not _truthy(s.get("missing")) and s.get("state_known") is not False:
            stones = s.get("stones")
            house = [] if stones is None else stones
    return out


# -- the rows ---------------------------------------------------------------
def rows_raw(doc: dict) -> list[dict]:
    """One row per rock of ``doc``'s games that stopped in the house untouched
    and whose turn is known, unrounded, in ``iceRocks``' order:
    ``{"end", "curl_m", "tail_m", "turns"}``. ``tail_m`` and ``turns`` are None
    where the path or the spin did not say."""
    out = []
    games = _get(doc, "games")
    for game in games if isinstance(games, list) else []:
        ends = _get(game, "ends")
        for end in ends if isinstance(ends, list) else []:
            for s in _ordered_shots(end):
                if _truthy(s.get("missing")) or not _truthy(s.get("line")):
                    continue
                if _line_reason(s, doc) is not None:
                    continue
                c, rest = _curl_of(s), _rest_of(s)
                if not c or c["hit"] is not False or not _is_number(c["m"]) or not rest:
                    continue
                if math.hypot(rest["x"], rest["y"]) > IN_HOUSE_M:
                    continue
                turn = _get(s["line"], "curl")        # a rest read is not a hit: the pipeline's
                if turn != "left" and turn != "right":
                    continue
                sign = 1 if turn == "right" else -1
                bend = _tail_bend(_get(s["line"], "path"), rest)
                rpm = _rpm_of(s.get("spin"))
                out.append({
                    "end": end.get("number"),
                    "curl_m": sign * c["m"],
                    "tail_m": None if bend is None else sign * bend,
                    "turns": None if rpm is None else rpm / RPM_PER_TURN,
                })
    return out


def _round(v, nd):
    # + 0.0 turns a -0.0 into 0.0: a rock that read 0 stays 0 in the stored JSON.
    return None if v is None else round(v, nd) + 0.0


def _finite(v):
    return v is not None and math.isfinite(v)


def rows(doc: dict) -> dict:
    """``rows_raw`` as columns, as they are stored: lengths to the millimetre,
    turns to a hundredth. Nothing non-finite is stored (JSON has no NaN): a
    rock whose curl is not finite is left out, and a tail or turns that is not
    finite reads None. ``rows_raw`` is left as it is, for parity with the JS."""
    raw = [r for r in rows_raw(doc) if _finite(r["curl_m"])]
    return {
        "end": [r["end"] for r in raw],
        "curl_m": [_round(r["curl_m"], 3) for r in raw],
        "tail_m": [_round(r["tail_m"], 3) if _finite(r["tail_m"]) else None for r in raw],
        "turns": [_round(r["turns"], 2) if _finite(r["turns"]) else None for r in raw],
    }


def summarize(doc: dict | None, run_id: str | None, play_start_s: float | None,
              run_source: str | None) -> dict:
    """What a game stores of its ice: the rows, and what they were read from
    (``run_id`` and ``play_start_s`` say whether they are still current; the
    version of the analysis that made the timeline and whether the run was a
    camera feed or a YouTube video say how to read them)."""
    version = _get(doc, "processing_version")
    return {
        "run_id": run_id,
        "play_start_s": play_start_s,
        "v": ICE_ROWS_VERSION,
        "version": version.split("+", 1)[0] if isinstance(version, str) else None,
        "input": "cameras" if run_source == "cameras" else "youtube",
        "rows": rows(doc) if doc is not None else {"end": [], "curl_m": [], "tail_m": [], "turns": []},
    }


def current(src) -> dict | None:
    """``src.ice`` when it was read from the run and play start the game has
    now, by this version of the reading; else None (read it again)."""
    ice = getattr(src, "ice", None)
    if (isinstance(ice, dict)
            and ice.get("run_id") == src.current_run_id
            and ice.get("play_start_s") == src.play_start_s
            and ice.get("v") == ICE_ROWS_VERSION):
        return ice
    return None
