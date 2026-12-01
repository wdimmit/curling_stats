"""The hit simulator's offline data scripts (scripts/hitsim/).

Task 5: pull.py chooses and fetches the season's league timelines; reduce.mjs
reduces each to one row per untouched draw (ice.jsonl) and one per hit
(hits.jsonl). The tests drive reduce.mjs's reduceGame through node, on a real
schema-10 doubles game (tests/fixtures/hitsim) and on a schema-8 one
(tests/fixtures/ice) whose every rock must skip as old-schema.

Task 6: lib.mjs (readJsonl, nelderMead, huber, bootstrapGames), write_params.mjs and
fit_ice.mjs, driven through node on synthetic data.

Task 10: direct_track.py on synthetic detection-cache files (numpy only, written by the
cache's own save), and direct_compare.mjs's pure comparison against collide."""

import copy
import gzip
import importlib.util
import json
import math
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts" / "hitsim"
FIXTURES = ROOT / "tests" / "fixtures"
node = shutil.which("node")
needs_node = pytest.mark.skipif(node is None, reason="node is not installed")

SID = "s_06Qlhcjg3LYXwnvF5"          # schema 10, a Sunday doubles game
OLD_SID = "s_0lzbHbmROmb4mCZBQ"      # schema 8: no spin
TRUSTED_Y = 3.0
SPEED_Y = 1.0
CONTACT_M = 2 * 0.142 + 0.10         # as curlEnd's reach

ROW = {"source_id": SID, "video_id": "NvkqFjRJgrw", "title": "11/08 - Sheet 1 - Sunday Open Doubles League 2026-2027",
       "sheet": 1, "league": "Sunday Open Doubles League 2026-2027", "played_at": "2026-11-08T23:55:07+00:00",
       "game_index": 0, "status": "ready", "ends": 6, "format": "doubles"}
OLD_ROW = {**ROW, "source_id": OLD_SID, "played_at": "2026-09-10T02:00:00+00:00"}


def _load_pull():
    spec = importlib.util.spec_from_file_location("hitsim_pull", SCRIPTS / "pull.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _doc(folder, sid):
    with gzip.open(FIXTURES / folder / f"{sid}.json.gz", "rt") as f:
        return json.load(f)


def reduce_game(doc, row):
    script = ("import fs from 'fs';"
              f"import {{ reduceGame }} from {(SCRIPTS / 'reduce.mjs').as_uri()!r};"
              "const { doc, row } = JSON.parse(fs.readFileSync(0, 'utf8'));"
              "console.log(JSON.stringify(reduceGame(doc, row)));")
    proc = subprocess.run([node, "--input-type=module", "-e", script], input=json.dumps({"doc": doc, "row": row}),
                          capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@lru_cache(maxsize=1)
def _base():
    return reduce_game(_doc("hitsim", SID), ROW)


def _rocks(doc):
    return sum(len(e["shots"]) for g in doc["games"] for e in g["ends"])


def test_wanted_rows():
    pull = _load_pull()
    base = {"league": "Tuesday Super League 2026-2027", "format": "fours", "status": "ready"}
    assert pull.wanted(base)
    assert pull.wanted({**base, "format": "doubles", "league": "Sunday Open Doubles League 2026-2027"})
    assert not pull.wanted({**base, "league": "Tuesday Super League 2025-2026"})
    assert not pull.wanted({**base, "league": "Knock the Dust Off Spiel 2026"})
    assert not pull.wanted({**base, "format": "practice"})
    assert not pull.wanted({**base, "status": "running"})
    assert not pull.wanted({**base, "league": None})


def test_pull_pages_the_catalogue_and_skips_what_is_on_disk(tmp_path):
    pull = _load_pull()
    rows = {
        "p1": [{"source_id": "s_new", "league": "Monday League 2026-2027", "format": "fours", "status": "ready",
                "played_at": "2026-11-20T03:00:00+00:00"},
               {"source_id": "s_have", "league": "Monday League 2026-2027", "format": "fours", "status": "ready",
                "played_at": "2026-11-19T03:00:00+00:00"},
               {"source_id": "s_flag", "league": "Monday League 2026-2027", "format": "fours", "status": "ready",
                "played_at": "2026-11-18T03:00:00+00:00"}],
        "p2": [{"source_id": "s_old", "league": "Monday League 2025-2026", "format": "fours", "status": "ready",
                "played_at": "2026-07-30T03:00:00+00:00"}],
    }
    asked = []

    def get(url):
        asked.append(url)
        if url.endswith("/api/games"):
            return json.dumps({"games": rows["p1"], "older": "p2"}).encode()
        if "before=p2" in url:
            return json.dumps({"games": rows["p2"], "older": "p3"}).encode()
        return json.dumps({"url": url}).encode()

    (tmp_path / "tl").mkdir()
    (tmp_path / "tl" / "s_have.json").write_text('{"kept": true}')
    result = pull.pull(tmp_path, exclude={"s_flag"}, get=get, sleep=lambda s: None)
    # paging stopped at the page that reached before 2026-08-01: p3 was never asked for
    assert not any("before=p3" in u for u in asked)
    assert [u for u in asked if "timeline" in u] == [f"{pull.BASE}/g/s_new/timeline.json"]
    assert json.loads((tmp_path / "tl" / "s_have.json").read_text()) == {"kept": True}
    assert (tmp_path / "tl" / "s_new.json").exists() and not (tmp_path / "tl" / "s_flag.json").exists()
    cat = {r["source_id"]: r for r in json.loads((tmp_path / "catalogue.json").read_text())}
    assert set(cat) == {"s_new", "s_have", "s_flag"}             # wanted rows only
    assert cat["s_flag"]["excluded"] is True and not cat["s_new"].get("excluded")
    assert result["fetched"] == 1 and result["failed"] == []


def test_fetch_retries_a_503_three_times():
    import urllib.error
    pull = _load_pull()
    calls, waits = [], []

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"ok"

    def opener(url, timeout=None):
        calls.append(url)
        if len(calls) <= 3:
            raise urllib.error.HTTPError(url, 503, "busy", {}, None)
        return Resp()

    assert pull.fetch("http://x/y", opener=opener, sleep=waits.append) == b"ok"
    assert len(calls) == 4 and waits == [5, 5, 5]
    calls.clear()

    def always(url, timeout=None):
        calls.append(url)
        raise urllib.error.HTTPError(url, 503, "busy", {}, None)

    with pytest.raises(urllib.error.HTTPError):
        pull.fetch("http://x/y", opener=always, sleep=lambda s: None)
    assert len(calls) == 4


@needs_node
def test_reduce_fixture_accounts_for_every_rock():
    doc = _doc("hitsim", SID)
    out = _base()
    skips = out["skips"]
    n = len(out["ice"]) + len(out["hits"]) + sum(skips.values())
    assert n == _rocks(doc)
    # the fixture's non-missing rocks: everything but the rocks skipped as missing
    non_missing = sum(1 for g in doc["games"] for e in g["ends"] for s in e["shots"] if not s.get("missing"))
    assert n - skips.get("missing", 0) == non_missing
    assert set(skips) <= {"old-schema", "no-contact", "beyond-trusted", "no-velocity", "arrivals",
                          "no-spin", "no-before", "missing", "start-in-contact"}
    # recorded from the first correct run
    assert (len(out["ice"]), len(out["hits"]), skips) == PINNED


@needs_node
def test_throw_rows_are_every_delivery_with_a_split():
    """throws: one row per non-missing rock with a split, whatever it did -- a rest for a stone that
    stopped untouched, else a speed where it came into the speed zone -- each rest row's rest the
    rock's own, each hit row's speed its hit row's start speed."""
    doc = _doc("hitsim", SID)
    out = _base()
    with_split = sum(1 for g in doc["games"] for e in g["ends"] for s in e["shots"]
                     if not s.get("missing") and isinstance(s.get("long_split_s"), (int, float)) and s["long_split_s"] > 0)
    t = out["throws"]
    assert 0 < len(t) <= with_split
    assert all(("rest" in r) != ("at" in r) for r in t)
    assert all(r["split"] > 0 and r["sid"] == SID for r in t)
    assert any("rest" in r for r in t) and any("at" in r for r in t)
    assert all(r["at"]["y"] <= SPEED_Y and r["at"]["v"] > 0 for r in t if "at" in r)
    hits = {(h["end"], h["rock"]): h for h in out["hits"]}
    for r in t:
        h = hits.get((r["end"], r["rock"]))
        if h is not None and "at" in r:
            assert r["at"]["v"] == pytest.approx(math.hypot(h["start"]["vx"], h["start"]["vy"]))
            assert r["at"]["y"] == pytest.approx(h["start"]["y"])
    assert sum(1 for r in t if "rest" in r) >= len(out["ice"])        # every untouched draw that rested, and more


@needs_node
def test_ice_rows_are_untouched_draws_inside_the_trusted_zone():
    out = _base()
    assert out["ice"]
    for r in out["ice"]:
        assert set(r) == {"sid", "date", "sheet", "track", "rest", "split", "rpm", "curl", "hog"}
        assert r["sid"] == SID and r["date"] == "2026-11-08" and r["sheet"] == 1
        assert len(r["track"]) >= 10 and all(p[2] <= TRUSTED_Y for p in r["track"])
        assert set(r["rest"]) == {"x", "y"} and r["rpm"] > 0


@needs_node
def test_ice_rows_carry_the_hog_crossing():
    """Each untouched draw's row says where its long-camera path crossed the far hog line and how
    fast it was going sideways there (hogCrossing of the shot's path), or null when it never did."""
    doc = _doc("hitsim", SID)
    out = _base()
    # the shots' own crossings, by the rest they came to (an ice row's rest is its shot's restOf)
    expect = run_mjs(f"""import {{ hogCrossing, restOf }} from {(ROOT / 'frontend/core/line.mjs').as_uri()!r};
        import * as core from {(ROOT / 'frontend/core/index.mjs').as_uri()!r};
        const {{ doc, rows }} = JSON.parse(input);
        const view = core.buildGameView(doc, 0, {{}});
        const res = [];
        for (const {{ shots }} of view.ends) for (const shot of shots) {{
          const rest = shot.missing ? null : restOf(shot);
          const h = hogCrossing(shot.line?.path);
          if (rest && rows.some(r => r.rest.x === rest.x && r.rest.y === rest.y)) res.push({{ rest, hog: h }});
        }}
        out(res);""", stdin=json.dumps({"doc": doc, "rows": out["ice"]}))
    assert out["ice"] and all("hog" in r for r in out["ice"])
    for r in out["ice"]:
        if r["hog"] is not None:
            assert set(r["hog"]) == {"x", "slope"} and abs(r["hog"]["x"]) < 2.4
            e = [x for x in expect if x["rest"] == r["rest"]]
            assert e and r["hog"] in [x["hog"] for x in e]
    assert any(r["hog"] is not None for r in out["ice"])


@needs_node
def test_hit_rows_are_inside_the_trusted_zone_and_heading_down():
    doc = _doc("hitsim", SID)
    colour = {(e["number"], s["number"]): s["color"] for g in doc["games"] for e in g["ends"] for s in e["shots"]}
    hits = _base()["hits"]
    assert hits
    for h in hits:
        assert set(h) == {"sid", "date", "sheet", "end", "rock", "color", "before", "start", "contact_t",
                          "split", "rpm", "curl", "finish", "still"}
        assert h["date"] == "2026-11-08"        # 23:55 UTC is 15:55 in Seattle
        assert h["start"]["y"] <= SPEED_Y and h["start"]["vy"] < 0
        assert h["color"] == colour[(h["end"], h["rock"])]
        ids = {b["id"] for b in h["before"]}
        struck = [s["id"] for s in h["finish"]["struck"]]
        assert struck and set(struck) <= ids and len(set(struck)) == len(struck)
        assert not set(struck) & set(h["still"]) and set(h["still"]) <= ids
        assert set(struck) | set(h["still"]) == ids
        for b in h["before"]:
            if b["id"] in struck:
                assert b["y"] <= TRUSTED_Y
        assert h["contact_t"] is None or h["contact_t"] > h["start"]["t"]
        for s in h["finish"]["struck"]:
            assert s["to"] is None or set(s["to"]) == {"x", "y"}


@needs_node
def test_a_hit_row_describes_its_shot():
    doc = _doc("hitsim", SID)
    shots = {(e["number"], s["number"]): s for g in doc["games"] for e in g["ends"] for s in e["shots"]}
    for h in _base()["hits"]:
        s = shots[(h["end"], h["rock"])]
        assert h["rpm"] == s["spin"]["rpm"] and h["split"] == s.get("long_split_s")
        assert h["curl"] in ("left", "right", None)
        # the shooter's finish is its rest in the house
        rest = s["stones"][s["delivered_stone_index"]] if s["delivered_stone_index"] is not None else None
        assert (h["finish"]["shooter"] is None) == (rest is None)
        if rest:
            assert h["finish"]["shooter"] == {"x": rest["x"], "y": rest["y"]}
        removed = {(round(r["x"], 4), round(r["y"], 4)) for r in s["house_delta"]["removed"]}
        left_play = sum(1 for x in h["finish"]["struck"] if x["to"] is None)
        assert left_play == len(removed)


def _line(pts):
    """Least-squares line through [t, x, y] samples: (mean t, x there, y there, vx, vy)."""
    n = len(pts)
    tm, xm, ym = (sum(p[k] for p in pts) / n for k in range(3))
    stt = sum((p[0] - tm) ** 2 for p in pts)
    vx = sum((p[0] - tm) * (p[1] - xm) for p in pts) / stt
    vy = sum((p[0] - tm) * (p[2] - ym) for p in pts) / stt
    return tm, xm, ym, vx, vy


def _window(shot, h):
    """The pre-contact samples a start is fitted over: in the speed zone, within 0.5 s of the
    last sample before contact. Needs contact_t (the last sample is the one before it)."""
    last = max(p[0] for p in shot["track"] if p[0] < h["contact_t"])
    return [p for p in shot["track"] if last - 0.5 - 1e-9 <= p[0] <= last and p[2] <= SPEED_Y]


@needs_node
def test_a_hit_start_is_the_middle_of_its_in_zone_window():
    doc = _doc("hitsim", SID)
    hits = [h for h in _base()["hits"] if h["contact_t"] is not None]
    assert len(hits) >= 5
    for h in hits:
        win = _window(_shot(doc, h), h)
        assert len(win) >= 3
        tm, xm, ym, vx, vy = _line(win)
        assert h["start"]["t"] == pytest.approx(tm) and h["start"]["x"] == pytest.approx(xm)
        assert h["start"]["y"] == pytest.approx(ym) and h["start"]["vx"] == pytest.approx(vx)
        assert h["start"]["vy"] == pytest.approx(vy)
        assert min(p[0] for p in win) <= h["start"]["t"] <= max(p[0] for p in win)


@needs_node
def test_samples_above_the_speed_zone_do_not_enter_a_hit_start():
    """A hit whose pre-contact samples straddle y = 1.0 uses only the in-zone ones: moving the
    ones above it changes nothing."""
    doc = _doc("hitsim", SID)
    base = {(h["end"], h["rock"]): h for h in _base()["hits"]}
    straddling = 0
    for h in (h for h in base.values() if h["contact_t"] is not None):
        shot = _shot(doc, h)
        last = max(p[0] for p in shot["track"] if p[0] < h["contact_t"])
        above = [p for p in shot["track"] if last - 0.5 <= p[0] <= last and p[2] > SPEED_Y]
        if not above:
            continue
        straddling += 1
        d = copy.deepcopy(doc)
        for p in _shot(d, h)["track"]:
            if p[2] > SPEED_Y and p[0] < h["contact_t"]:
                p[1] += 0.7            # swing every pre-contact sample above the zone sideways
        again = [x for x in reduce_game(d, ROW)["hits"] if (x["end"], x["rock"]) == (h["end"], h["rock"])]
        assert len(again) == 1
        for k in ("x", "y", "vx", "vy", "t"):
            assert again[0]["start"][k] == pytest.approx(h["start"][k], abs=1e-9)
    assert straddling >= 2


@needs_node
def test_a_hit_with_under_three_in_zone_samples_before_contact_skips_as_no_velocity():
    doc = _doc("hitsim", SID)
    h = next(h for h in _base()["hits"] if h["contact_t"] is not None)
    d = copy.deepcopy(doc)
    shot = _shot(d, h)
    keep = [p for p in _window(shot, h)]
    for p in keep[:-2]:                 # leave two in-zone samples in the window
        p[2] = SPEED_Y + 0.5
    out = reduce_game(d, ROW)
    assert (h["end"], h["rock"]) not in [(x["end"], x["rock"]) for x in out["hits"]]
    assert out["skips"].get("no-velocity", 0) == _base()["skips"].get("no-velocity", 0) + 1


@needs_node
def test_track_ending_at_contact_still_reduces():   # Review Focus 5
    doc = _doc("hitsim", SID)
    hits = [h for h in _base()["hits"] if h["contact_t"] is not None]
    assert len(hits) >= 5
    cut = 0
    for h in hits:
        d = copy.deepcopy(doc)
        shot = next(s for g in d["games"] for e in g["ends"] if e["number"] == h["end"]
                    for s in e["shots"] if s["number"] == h["rock"])
        keep = [p for p in shot["track"] if p[0] <= h["contact_t"]]
        assert keep[-1][0] == h["contact_t"] and len(keep) < len(shot["track"]) + 1
        shot["track"] = keep
        again = [x for x in reduce_game(d, ROW)["hits"] if (x["end"], x["rock"]) == (h["end"], h["rock"])]
        assert len(again) == 1, (h["end"], h["rock"])
        for k in ("x", "y", "vx", "vy", "t"):
            assert again[0]["start"][k] == pytest.approx(h["start"][k], abs=1e-9)
        cut += 1
    assert cut == len(hits)


def _shot(doc, h):
    return next(s for g in doc["games"] for e in g["ends"] if e["number"] == h["end"]
                for s in e["shots"] if s["number"] == h["rock"])


def _after(shot):
    """The house after the shot, without the shooter."""
    return [s for k, s in enumerate(shot["stones"]) if k != shot["delivered_stone_index"]]


def _dist(a, b):
    return ((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2) ** .5


@needs_node
def test_a_still_stone_stayed_put():
    """`still` is the stones that did not move: each has a stone of its colour within 5 cm after."""
    doc = _doc("hitsim", SID)
    n = 0
    for h in _base()["hits"]:
        after = _after(_shot(doc, h))
        before = {b["id"]: b for b in h["before"]}
        for i in h["still"]:
            b = before[i]
            assert any(a["color"] == b["color"] and _dist(a, b) <= 0.05 for a in after), (h["end"], h["rock"], i)
            n += 1
    assert n > 20


@needs_node
def test_a_stone_moved_under_the_diffs_threshold_is_struck_not_still():
    doc = _doc("hitsim", SID)
    pick = None
    for h in _base()["hits"]:
        for i in h["still"]:
            b = next(x for x in h["before"] if x["id"] == i)
            if b["y"] <= TRUSTED_Y and all(_dist(x, b) > 0.8 for x in h["before"] if x["color"] == b["color"] and x["id"] != i):
                pick = (h, i, b)
                break
        if pick:
            break
    assert pick, "no still stone to nudge"
    h, i, b = pick
    d = copy.deepcopy(doc)
    twin = min((a for a in _after(_shot(d, h)) if a["color"] == b["color"]), key=lambda a: _dist(a, b))
    twin["x"] += 0.2                                    # 0.2 m: past 5 cm, under the diff's 30 cm
    again = next(x for x in reduce_game(d, ROW)["hits"] if (x["end"], x["rock"]) == (h["end"], h["rock"]))
    assert i not in again["still"]
    assert {"id": i, "to": {"x": twin["x"], "y": twin["y"]}} in again["finish"]["struck"]


@needs_node
def test_a_break_contact_row_has_the_stone_beside_the_contact_struck():
    rows = [h for h in _base()["hits"] if h["contact_t"] is None]
    assert rows
    for h in rows:
        near = min(h["before"], key=lambda b: _dist(b, h["start"]))
        assert near["id"] in [s["id"] for s in h["finish"]["struck"]], (h["end"], h["rock"])


@needs_node
def test_a_start_touching_a_stone_is_skipped():
    doc = _doc("hitsim", SID)
    base = _base()
    assert "start-in-contact" not in base["skips"]
    h = next(h for h in base["hits"] if h["rock"] > 1)
    d = copy.deepcopy(doc)
    end = next(e for g in d["games"] for e in g["ends"] if e["number"] == h["end"])
    prev = next(s for s in end["shots"] if s["number"] == h["rock"] - 1)
    # a stone sitting 0.2 m from where the shooter starts, in the house it is thrown into
    prev["stones"].append({"color": "red" if h["color"] == "yellow" else "yellow", "x": h["start"]["x"] + 0.2,
                           "y": h["start"]["y"], "distance_to_tee": 1.0, "in_house": True, "confidence": 0.9})
    out = reduce_game(d, ROW)
    assert (h["end"], h["rock"]) not in [(x["end"], x["rock"]) for x in out["hits"]]
    assert out["skips"].get("start-in-contact", 0) >= 1


def _with_still_stone(base_hits, doc, need_prev):
    """The first hit row with a still stone (and, if asked, a shot before it): (row, stone id, stone)."""
    for h in base_hits:
        if need_prev and h["rock"] == 1:
            continue
        for i in h["still"]:
            b = next(b for b in h["before"] if b["id"] == i)
            if b["y"] <= TRUSTED_Y:
                return h, i, b
    pytest.fail("no still stone")


@needs_node
def test_an_unlisted_moved_stone_beyond_the_trusted_zone_skips_the_row():
    doc = _doc("hitsim", SID)
    base = _base()
    h, i, b = _with_still_stone(base["hits"], doc, need_prev=True)
    d = copy.deepcopy(doc)
    end = next(e for g in d["games"] for e in g["ends"] if e["number"] == h["end"])
    prev = next(s for s in end["shots"] if s["number"] == h["rock"] - 1)
    stone = next(x for x in prev["stones"] if abs(x["x"] - b["x"]) < 1e-9 and abs(x["y"] - b["y"]) < 1e-9)
    stone["y"] = 3.4        # it stood beyond 3.0 before the shot; after it, it sits where it was: it moved
    out = reduce_game(d, ROW)
    assert (h["end"], h["rock"]) not in [(x["end"], x["rock"]) for x in out["hits"]]
    assert out["skips"].get("beyond-trusted", 0) == base["skips"]["beyond-trusted"] + 1


@needs_node
def test_a_before_stone_with_no_stone_after_it_skips_the_row():
    doc = _doc("hitsim", SID)
    base = _base()
    h, i, b = _with_still_stone(base["hits"], doc, need_prev=False)
    d = copy.deepcopy(doc)
    shot = _shot(d, h)
    k = min((k for k, a in enumerate(shot["stones"]) if k != shot["delivered_stone_index"] and a["color"] == b["color"]),
            key=lambda k: _dist(shot["stones"][k], b))
    del shot["stones"][k]
    if shot["delivered_stone_index"] is not None and k < shot["delivered_stone_index"]:
        shot["delivered_stone_index"] -= 1
    out = reduce_game(d, ROW)
    assert (h["end"], h["rock"]) not in [(x["end"], x["rock"]) for x in out["hits"]]
    assert out["skips"].get("no-before", 0) == base["skips"].get("no-before", 0) + 1


@needs_node
def test_old_schema_game_skips_every_rock():
    doc = _doc("ice", OLD_SID)
    assert doc["schema_version"] < 9
    out = reduce_game(doc, OLD_ROW)
    assert out["ice"] == [] and out["hits"] == []
    assert out["skips"] == {"old-schema": _rocks(doc)}


# (ice rows, hit rows, skips) of the fixture, as the first correct run printed them: 60 shots,
# one of them missing (hit starts fitted over the in-zone window only: 4 hits fewer than with
# the whole trusted zone, all counted under no-velocity)
PINNED = (22, 17, {"beyond-trusted": 9, "no-velocity": 8, "no-contact": 3, "missing": 1})


# ---- Task 6: lib.mjs, write_params.mjs, fit_ice.mjs -------------------------------------

def run_mjs(body: str, stdin="", timeout=600):
    """Run `body` (an ES module; call out(value); `input` is the stdin text) in node and return
    the JSON it printed last."""
    script = ("import fs from 'fs'; const input = fs.readFileSync(0, 'utf8');\n"
              "function out(v){ console.log(JSON.stringify(v)); }\n" + body)
    proc = subprocess.run([node, "--input-type=module", "-e", script], input=stdin,
                          capture_output=True, text=True, timeout=timeout)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


LIB = (SCRIPTS / "lib.mjs").as_uri()
FIT_ICE = (SCRIPTS / "fit_ice.mjs").as_uri()

# The seed parameters, pinned here: the repo's own hitsim-params.mjs is rewritten by every fit.
SEED_SRC = """// The hit simulator's parameters (a test seed). Written by scripts/hitsim/write_params.mjs.
export const PARAMS = {
  version: "seed",
  fitted: false,
  data: null,
  stone: { R: 0.142 },
  ice: { c0: 0.075, c1: 0.012, v1: 0.05, k1: 0.004, v2: 0.15, wSat: 0.5, spinDecay: 0 },
  contact: { eFull: 0.90, eThin: 0.78, kappa: 0.5, mu: 0.3 },
  throw: { spinFactor: 1.0, weight: { c0: -0.45, c1: 1.0, c2: 0.04 }, heading: { h0: 1.5, h1: 0 } },
  check: null,
};
"""


@pytest.fixture
def seed_file(tmp_path):
    f = tmp_path / "hitsim-params.mjs"
    f.write_text(SEED_SRC)
    return f


@needs_node
def test_nelder_mead_finds_a_quadratic_minimum():
    r = run_mjs(f"""import {{ nelderMead }} from {LIB!r};
        out(nelderMead(p => (p[0]-1)**2 + (p[1]+2)**2, [0, 0], [0.5, 0.5]));""")
    assert r["x"][0] == pytest.approx(1, abs=1e-4)
    assert r["x"][1] == pytest.approx(-2, abs=1e-4)
    assert r["f"] < 1e-8


@needs_node
def test_huber_is_quadratic_inside_delta_and_linear_outside():
    r = run_mjs(f"""import {{ huber }} from {LIB!r};
        out([huber(0.02, 0.05), huber(-0.02, 0.05), huber(0.15, 0.05)]);""")
    assert r == [pytest.approx(0.5 * 0.02 ** 2), pytest.approx(0.5 * 0.02 ** 2), pytest.approx(0.05 * (0.15 - 0.025))]


@needs_node
def test_bootstrap_resamples_whole_games():
    r = run_mjs(f"""import {{ bootstrapGames }} from {LIB!r};
        const rows = [];
        for (const [sid, n] of [["a", 1], ["b", 3], ["c", 2], ["d", 5]])
          for (let i = 0; i < n; i++) rows.push({{ sid, i }});
        const samples = bootstrapGames(rows, s => s, 40, 7);
        const again = bootstrapGames(rows, s => s, 40, 7);
        out({{ samples, same: JSON.stringify(samples) === JSON.stringify(again) }});""")
    sizes = {"a": 1, "b": 3, "c": 2, "d": 5}
    assert len(r["samples"]) == 40 and r["same"]
    distinct = set()
    for sample in r["samples"]:
        by_sid = {}
        for row in sample:
            by_sid.setdefault(row["sid"], []).append(row["i"])
        for sid, idx in by_sid.items():
            # a multiset of whole games: every copy of a sid carries all of its rows
            copies = len(idx) // sizes[sid]
            assert len(idx) == copies * sizes[sid]
            assert sorted(idx) == sorted(list(range(sizes[sid])) * copies)
        distinct.add(tuple(sorted(by_sid)))
    assert len(distinct) > 1            # the draws differ from one resample to the next


@needs_node
def test_write_params_round_trips(seed_file):
    seed = seed_file
    header = SEED_SRC.split("export const PARAMS")[0]
    r = run_mjs(f"""import {{ writeParams }} from {(SCRIPTS / 'write_params.mjs').as_uri()!r};
        const file = {str(seed)!r};
        await writeParams({{ version: "2026-11-30", fitted: true, data: {{ from: "2026-10-24", to: "2026-11-20", games: 3, hits: 5, rocks: 7 }},
                             ice: {{ c0: 0.081, k1: 0.0051 }}, throw: {{ weight: {{ c1: 1.2 }}, heading: {{ h0: 2.5 }} }} }}, file);
        const {{ PARAMS }} = await import(file + "?round1");
        await writeParams({{ check: {{ n: 2 }} }}, file);                     // a second write keeps the first
        const again = (await import(file + "?round2")).PARAMS;
        out({{ PARAMS, again }});""")
    P = r["PARAMS"]
    assert P["version"] == "2026-11-30" and P["fitted"] is True
    assert P["data"] == {"from": "2026-10-24", "to": "2026-11-20", "games": 3, "hits": 5, "rocks": 7}
    assert P["ice"]["c0"] == 0.081 and P["ice"]["k1"] == 0.0051
    assert P["ice"]["c1"] == 0.012 and P["ice"]["v1"] == 0.05 and P["ice"]["wSat"] == 0.5   # untouched
    assert P["stone"] == {"R": 0.142} and P["contact"]["eFull"] == 0.90
    assert P["throw"]["spinFactor"] == 1.0 and P["throw"]["weight"] == {"c0": -0.45, "c1": 1.2, "c2": 0.04}
    assert P["throw"]["heading"] == {"h0": 2.5, "h1": 0}
    assert P["check"] is None
    assert r["again"]["check"] == {"n": 2} and r["again"]["ice"] == P["ice"] and r["again"]["data"] == P["data"]
    assert seed.read_text().startswith(header)            # the header comment survives


@needs_node
@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity"])
def test_write_params_refuses_a_value_that_is_not_finite(seed_file, bad):
    """Ruling R25: NaN would be written as null; it throws instead, and the file is left alone."""
    before = seed_file.read_text()
    r = run_mjs(f"""import {{ writeParams }} from {(SCRIPTS / 'write_params.mjs').as_uri()!r};
        let err = null;
        try {{ await writeParams({{ throw: {{ weight: {{ c1: {bad} }} }} }}, {str(seed_file)!r}); }} catch (e) {{ err = e.message; }}
        out(err);""")
    assert r is not None and "throw.weight.c1" in r
    assert seed_file.read_text() == before


@needs_node
def test_fit_ice_patches_carry_the_heading_and_no_weight():
    """Ruling R25: fit_ice clears the check; it writes the heading map, never the weight map
    (fit_weight.mjs's) nor data.hits (R17's count); --maps-only leaves the ice and the window alone."""
    r = run_mjs(f"""import {{ fitPatch }} from {FIT_ICE!r};
        const heading = {{ h0: -10, h1: 1.2, n: 2300 }}, hogHeading = {{ h0: -1.5, h1: 0.35, n: 900 }};
        out({{ maps: fitPatch({{ date: "2026-12-01", heading, hogHeading }}),
              full: fitPatch({{ date: "2026-12-01", heading, hogHeading, ice: {{ c0: 0.1 }},
                               window: {{ from: "2026-10-24", to: "2026-11-20", games: 285, rocks: 4759 }} }}) }});""")
    m, f = r["maps"], r["full"]
    assert m == {"version": "2026-12-01", "fitted": True, "check": None,
                 "throw": {"heading": {"h0": -10, "h1": 1.2}, "hogHeading": {"h0": -1.5, "h1": 0.35}}}
    assert f["ice"] == {"c0": 0.1} and f["check"] is None and "weight" not in f["throw"]
    assert f["data"] == {"from": "2026-10-24", "to": "2026-11-20", "games": 285, "rocks": 4759}


@needs_node
def test_hog_heading_fit_recovers_known_values():
    """throw.hogHeading: deg = atan(slope) at the far hog line, toward the curl (negated for an
    out-turn), least squares on [1, split]."""
    r = run_mjs(f"""import {{ fitHogHeading }} from {FIT_ICE!r};
        let seed = 99;
        const rnd = () => {{ seed = (seed * 1664525 + 1013904223) % 4294967296; return seed / 4294967296; }};
        const rows = [];
        for (let i = 0; i < 300; i++) {{
          const split = 12 + 4 * rnd(), left = i % 2 === 1;
          const deg = -1.5 + 0.35 * split, slope = Math.tan(deg * Math.PI / 180) * (left ? -1 : 1);
          rows.push({{ split, curl: left ? "left" : "right", hog: {{ x: 0.1, slope }} }});
        }}
        rows.push({{ split: 14, curl: "right", hog: null }}, {{ split: null, curl: "right", hog: {{ x: 0, slope: 0.3 }} }},
                  {{ split: 14, curl: null, hog: {{ x: 0, slope: 0.3 }} }});
        out(fitHogHeading(rows));""")
    assert r["h0"] == pytest.approx(-1.5, abs=0.01) and r["h1"] == pytest.approx(0.35, abs=0.001)
    assert r["n"] == 300


FIT_WEIGHT = (SCRIPTS / "fit_weight.mjs").as_uri()


@needs_node
def test_weight_fit_recovers_a_known_rest_map():
    """Deliveries from a known map -- stones that stopped (their rest) and stones measured where
    they came into the speed zone (run on to rest on the ice) -- with a third of them 0.8 m either
    side of the map: the least-absolute-deviations fit finds the map's median through them."""
    r = run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ restY, speedAt }} from {(ROOT / 'frontend/core/hitsim-throw.mjs').as_uri()!r};
        import {{ rowsFor, fitWeight }} from {FIT_WEIGHT!r};
        const truth = {{ ...SEED, throw: {{ ...SEED.throw, weight: {{ A: 5.8, B: 5.48, C: 0.042 }} }} }};
        const throws = [];
        for (let i = 0; i < 900; i++) {{
          const split = 8 + (i % 80) * 0.1, off = [0, 0.8, -0.8][i % 3];
          const r = restY(split, truth) + off;
          if (r > 0.9 || i % 2) throws.push({{ sid: "g" + (i % 9), split, rest: {{ x: 0, y: r }} }});
          else {{
            const y = 0.8, v = speedAt(split, y, {{ ...truth, throw: {{ ...truth.throw, weight: {{ A: 5.8 + off, B: 5.48, C: 0.042 }} }} }});
            throws.push({{ sid: "g" + (i % 9), split, at: {{ y, v }} }});
          }}
        }}
        const rows = rowsFor(throws, SEED.ice);
        out({{ fit: fitWeight(rows), n: rows.length }});""", timeout=300)
    f = r["fit"]
    assert r["n"] == 900
    assert f["A"] == pytest.approx(5.8, abs=0.05) and f["B"] == pytest.approx(5.48, abs=0.05)
    assert f["C"] == pytest.approx(0.042, abs=0.002)


@needs_node
def test_a_replace_marker_drops_the_old_keys(seed_file):
    """The weight map changed form: writeParams with REPLACE leaves only the new keys."""
    r = run_mjs(f"""import {{ writeParams, REPLACE }} from {(SCRIPTS / 'write_params.mjs').as_uri()!r};
        await writeParams({{ throw: {{ weight: {{ [REPLACE]: true, A: 5.8, B: 5.48, C: 0.042 }} }} }}, {str(seed_file)!r});
        const {{ PARAMS }} = await import({seed_file.as_uri()!r} + "?x=1");
        out(PARAMS.throw);""")
    assert r["weight"] == {"A": 5.8, "B": 5.48, "C": 0.042}
    assert r["heading"] == {"h0": 1.5, "h1": 0} and r["spinFactor"] == 1.0


@needs_node
def test_maps_only_report_replaces_the_throw_maps_section():
    r = run_mjs(f"""import {{ spliceMaps }} from {FIT_ICE!r};
        let err = null;
        try {{ spliceMaps("# Ice\\n\\nno maps here\\n", "## Throw maps\\n\\nnew\\n"); }} catch (e) {{ err = e.message; }}
        out({{ s: spliceMaps("# Ice\\n\\nice part\\n\\n## Throw maps\\n\\nold\\n\\n## Cross-checks\\n\\nold too\\n", "## Throw maps\\n\\nnew\\n"), err }});""")
    assert r["s"] == "# Ice\n\nice part\n\n## Throw maps\n\nnew\n"
    assert r["err"] and "## Throw maps" in r["err"]


def _synthetic_ice_rows(truth, params_url):
    """Rows as ice.jsonl has them, simulated from known ice values plus 1 cm of noise."""
    return run_mjs(f"""import {{ PARAMS }} from {params_url!r};
        import {{ runRow, spinFor }} from {FIT_ICE!r};
        let seed = 12345;
        const rnd = () => {{ seed = (seed * 1664525 + 1013904223) % 4294967296; return seed / 4294967296; }};
        const gauss = () => Math.sqrt(-2 * Math.log(1 - rnd())) * Math.cos(2 * Math.PI * rnd());
        const P = {{ ...PARAMS, ice: {{ ...PARAMS.ice, ...{json.dumps(truth)} }} }};
        const rows = [];
        for (let i = 0; i < 800; i++) {{
          const turn = i % 2 ? "in" : "out", rpm = 8 + 10 * rnd();
          const speed = 0.15 + 0.85 * rnd(), head = (rnd() - 0.5) * 0.05;
          const s = {{ x: (rnd() - 0.5) * 0.6, y: 0.95, vx: speed * Math.sin(head), vy: -speed * Math.cos(head), w: spinFor(turn, rpm, PARAMS) }};
          const times = []; for (let t = 0; t < 25; t += 0.1) times.push(t);
          const run = runRow(s, times, P.ice);
          const track = [], t0 = 100 + 50 * rnd();
          times.forEach((t, k) => {{ if (t <= run.tStop) track.push([+(t0 + t).toFixed(1), run.pos[k][0] + 0.01 * gauss(), run.pos[k][1] + 0.01 * gauss()]); }});
          if (track.length < 10) continue;
          rows.push({{ sid: "g" + (i % 40), date: "2026-11-01", sheet: 1, track,
                      rest: {{ x: run.rest[0] + 0.01 * gauss(), y: run.rest[1] + 0.01 * gauss() }},
                      split: 12, rpm, curl: turn === "in" ? "right" : "left" }});
        }}
        out(rows);""")


@needs_node
def test_ice_fit_recovers_known_values(seed_file):
    rows = _synthetic_ice_rows({"c0": 0.08, "k1": 0.005}, seed_file.as_uri())
    assert len(rows) > 100
    r = run_mjs(f"""import {{ PARAMS }} from {seed_file.as_uri()!r};
        import {{ fitIce }} from {FIT_ICE!r};
        out(fitIce(JSON.parse(input), PARAMS, {{ maxIter: 400 }}));""", stdin=json.dumps(rows))
    assert r["ice"]["c0"] == pytest.approx(0.08, rel=0.10)
    assert r["ice"]["k1"] == pytest.approx(0.005, rel=0.10)


@needs_node
def test_ice_rows_start_at_the_first_sample_inside_the_speed_zone(seed_file):
    """Speeds read low above y = 1.0 m: a row starts at its first sample with y <= 1.0."""
    r = run_mjs(f"""import {{ PARAMS }} from {seed_file.as_uri()!r};
        import {{ prepRow }} from {FIT_ICE!r};
        const mk = (ys, x0 = 0) => ({{ sid: "g", curl: "right", rpm: 10, rest: {{ x: 0.1, y: -1 }},
          track: ys.map((y, i) => [50 + i / 10, x0 + 0.001 * i, y]) }});
        const ys = []; for (let i = 0; i < 60; i++) ys.push(2.93 - 0.05 * i);         // 2.93 down to -0.02
        const why = {{}};
        const a = prepRow(mk(ys), PARAMS, why, "first");
        const m = prepRow(mk(ys), PARAMS, {{}});
        const never = prepRow(mk(ys.map(y => y + 2)), PARAMS, why);                   // stays above 1.0
        const short = prepRow(mk([2.0, 1.5, 1.2, 0.99, 0.9]), PARAMS, why);           // 2 samples inside
        const nocurl = prepRow({{ ...mk(ys), curl: null }}, PARAMS, why);
        out({{ y0: a.start.y, n: a.times.length, vy: a.start.vy, my0: m.start.y, mn: m.times.length, mvy: m.start.vy, mt0: m.times[0],
              never, short, nocurl, why }});""")
    assert r["y0"] == pytest.approx(0.98)                          # the 40th sample: the first at or under 1.0
    assert r["n"] == 20                                           # and only the samples after it
    assert r["vy"] == pytest.approx(-0.5, rel=1e-6)               # 0.05 m every 0.1 s
    # the default starts at the window's middle (0.25 s on): the fitted line there, later samples only
    assert r["my0"] == pytest.approx(0.98 - 0.05 * 2.5) and r["mvy"] == pytest.approx(-0.5, rel=1e-6)
    assert r["mn"] == 18 and r["mt0"] == pytest.approx(0.05, abs=1e-6)
    assert r["never"] is None and r["short"] is None and r["nocurl"] is None
    assert r["why"] == {"no-speed-zone": 2, "no-curl": 1}


# ---- Task 7: replay.mjs, fit_contact.mjs ----------------------------------------------

REPLAY = (SCRIPTS / "replay.mjs").as_uri()
FIT_CONTACT = (SCRIPTS / "fit_contact.mjs").as_uri()
SEED_MJS = (ROOT / "tests" / "js" / "hitsim_seed.mjs").as_uri()


@needs_node
def test_loss_zero_when_simulation_matches():
    """A row whose finish is replayHit's own result scores 0 in every term."""
    r = run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ replayHit, hitLoss }} from {REPLAY!r};
        const before = [{{ id: 0, color: "red", x: 0.02, y: 0.0 }}, {{ id: 1, color: "yellow", x: -1.0, y: 1.5 }},
                        {{ id: 2, color: "yellow", x: 0.9, y: -0.9 }}];
        const row = {{ color: "red", before, start: {{ x: 0.1, y: 0.8, vx: 0, vy: -1.6 }}, rpm: 12, curl: "right" }};
        const res = replayHit(row, SEED);
        const at = id => res.final.find(s => s.id === id);
        const moved = before.filter(b => {{ const f = at(b.id); return !f || Math.hypot(f.x - b.x, f.y - b.y) > 1e-9; }});
        const sh = at("shooter");
        row.finish = {{ shooter: sh ? {{ x: sh.x, y: sh.y }} : null,
                       struck: moved.map(b => ({{ id: b.id, to: at(b.id) ? {{ x: at(b.id).x, y: at(b.id).y }} : null }})) }};
        row.still = before.filter(b => !moved.includes(b)).map(b => b.id);
        out({{ loss: hitLoss(row, res), moved: moved.length, still: row.still.length }});""")
    assert r["moved"] >= 1 and r["still"] >= 1          # the test row really is a hit
    assert r["loss"] == {"total": 0, "shooter": 0, "struck": 0, "still": 0}


@needs_node
def test_left_play_scored_by_distance_to_out():
    """A stone that really left play scores how far inside the simulation left it; one the
    simulation removed that really stayed scores how far its real finish is from leaving; a
    `still` stone moves only past 0.05 m."""
    r = run_mjs(f"""import {{ hitLoss }} from {REPLAY!r};
        import {{ huber }} from {(SCRIPTS / 'lib.mjs').as_uri()!r};
        const row = (shooter, struck, still = []) => ({{ before: [{{ id: 0, x: 0, y: 0 }}, {{ id: 1, x: 0.5, y: 1 }}, {{ id: 2, x: -0.5, y: 1 }}],
          finish: {{ shooter, struck }}, still }});
        const res = (final, removed = []) => ({{ final, removed }});
        // shooter really left; the simulation has it at rest 0.3 m inside the side line
        const a = hitLoss(row(null, []), res([{{ id: "shooter", x: 2.233 - 0.3, y: 0 }}]));
        // both left
        const b = hitLoss(row(null, []), res([], [{{ id: "shooter", x: 2.3, y: 0 }}]));
        // the simulation took a struck stone out which really finished 0.2 m from the back line
        const c = hitLoss(row({{ x: 0, y: 0 }}, [{{ id: 0, to: {{ x: 0, y: -1.971 + 0.2 }} }}]),
                          res([{{ id: "shooter", x: 0, y: 0 }}], [{{ id: 0, x: 0, y: -2.1 }}]));
        // a struck stone 0.1 m off its real finish, and a still stone moved 0.04 m and one moved 0.08 m
        const d = hitLoss(row({{ x: 0, y: 0 }}, [{{ id: 0, to: {{ x: 1, y: 1 }} }}], [1, 2]),
                          res([{{ id: "shooter", x: 0, y: 0 }}, {{ id: 0, x: 1.1, y: 1 }}, {{ id: 1, x: 0.5, y: 1.04 }}, {{ id: 2, x: -0.5, y: 1.08 }}]));
        out({{ a, b, c, d, h3: huber(0.3, 0.15), h2: huber(0.2, 0.15), h1: huber(0.1, 0.15), h8: huber(0.08, 0.15) }});""")
    assert r["a"]["shooter"] == pytest.approx(r["h3"]) and r["a"]["total"] == pytest.approx(r["h3"])
    assert r["h3"] == pytest.approx(0.15 * (0.3 - 0.075))        # Huber, delta 0.15
    assert r["b"]["total"] == 0
    assert r["c"]["struck"] == pytest.approx(r["h2"]) and r["c"]["shooter"] == 0
    assert r["d"]["struck"] == pytest.approx(r["h1"])
    assert r["d"]["still"] == pytest.approx(r["h8"])             # the 0.04 m move scores nothing
    assert r["d"]["total"] == pytest.approx(r["h1"] + r["h8"])


@needs_node
def test_rows_without_a_curl_or_rpm_are_not_replayable():
    """R16: a row needs a sense of curl and an rpm to be replayed."""
    r = run_mjs(f"""import {{ replayable }} from {REPLAY!r};
        const row = {{ curl: "left", rpm: 12 }};
        out({{ left: replayable(row), right: replayable({{ ...row, curl: "right" }}),
              noCurl: replayable({{ ...row, curl: null }}), missingCurl: replayable({{ rpm: 12 }}),
              noRpm: replayable({{ ...row, rpm: null }}), missingRpm: replayable({{ curl: "left" }}) }});""")
    assert r == {"left": True, "right": True, "noCurl": False, "missingCurl": False,
                 "noRpm": False, "missingRpm": False}


def _synthetic_hit_rows(truth, n=150):
    """Hit rows as hits.jsonl has them, from known contact values: a shooter aimed at a target
    stone at a random offset (full hits to thin), a bystander, a stone off the line."""
    return run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ replayHit }} from {REPLAY!r};
        let seed = 4242;
        const rnd = () => {{ seed = (seed * 1664525 + 1013904223) % 4294967296; return seed / 4294967296; }};
        const T = {json.dumps(truth)};
        const P = {{ ...SEED, contact: {{ ...SEED.contact, ...T.contact }}, throw: {{ ...SEED.throw, spinFactor: T.spinFactor ?? 1 }} }};
        const rows = [];
        for (let i = 0; i < {n}; i++) {{
          const ty = -0.2 + 1.2 * rnd(), tx = (rnd() - 0.5) * 0.6, off = (rnd() - 0.5) * 0.26;
          const speed = 0.9 + 1.4 * rnd();
          const before = [{{ id: 0, color: "yellow", x: tx, y: ty }}, {{ id: 1, color: "red", x: tx + 0.8 * (rnd() - 0.5), y: ty - 0.7 - 0.5 * rnd() }},
                          {{ id: 2, color: "yellow", x: -1.2 + 2.4 * rnd(), y: 2 + rnd() }}];
          const row = {{ sid: "g" + (i % 30), date: "2026-11-01", color: "red", before,
            start: {{ x: tx + off, y: ty + 0.9, vx: 0, vy: -speed }}, rpm: 8 + 10 * rnd(), curl: i % 2 ? "right" : "left" }};
          const res = replayHit(row, P);
          const at = id => res.final.find(s => s.id === id), pos = s => (s ? {{ x: s.x, y: s.y }} : null);
          const moved = before.filter(b => {{ const f = at(b.id); return !f || Math.hypot(f.x - b.x, f.y - b.y) > 1e-6; }});
          row.finish = {{ shooter: pos(at("shooter")), struck: moved.map(b => ({{ id: b.id, to: pos(at(b.id)) }})) }};
          row.still = before.filter(b => !moved.includes(b)).map(b => b.id);
          if (row.finish.struck.length) rows.push(row);
        }}
        out(rows);""")


@needs_node
def test_contact_fit_recovers_known_values():
    truth = {"contact": {"eFull": 0.85, "mu": 0.2}}
    rows = _synthetic_hit_rows(truth)
    assert len(rows) > 100
    r = run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ fitContact }} from {FIT_CONTACT!r};
        out(fitContact(JSON.parse(input), SEED, {{ maxIter: 250 }}));""", stdin=json.dumps(rows), timeout=900)
    assert r["contact"]["eFull"] == pytest.approx(0.85, abs=0.03)
    assert r["contact"]["mu"] == pytest.approx(0.2, abs=0.03)
    assert r["loss"] < 0.01


@needs_node
def test_contact_fit_patch_clears_the_check():
    """Ruling R25: a refit's params carry no check until check.mjs is run again."""
    r = run_mjs(f"""import {{ contactPatch }} from {FIT_CONTACT!r};
        out(contactPatch({{ date: "2026-12-01", games: 280, hits: 2413, contact: {{ eFull: 0.85, eThin: 0.85, kappa: 0.7, mu: 1 }} }}));""")
    assert r == {"version": "2026-12-01", "fitted": True, "data": {"games": 280, "hits": 2413},
                 "contact": {"eFull": 0.85, "eThin": 0.85, "kappa": 0.7, "mu": 1}, "throw": {"spinFactor": 1},
                 "check": None}


# ---- Task 8: check.mjs -----------------------------------------------------------------

CHECK = (SCRIPTS / "check.mjs").as_uri()


@needs_node
def test_check_refuses_a_from_inside_the_fit_window():
    """Ruling R25: the hold-out must start after the fits' window (PARAMS.data.to)."""
    r = run_mjs(f"""import {{ holdoutFrom }} from {CHECK!r};
        const data = {{ from: "2026-10-24", to: "2026-11-20", games: 280, hits: 2413, rocks: 4759, weightRows: 2422 }};
        const err = f => {{ try {{ holdoutFrom(f, data); return null; }} catch (e) {{ return e.message; }} }};
        out({{ on: err("2026-11-20"), before: err("2026-11-01"), after: err("2026-11-21"), unfitted: holdoutFrom("2026-11-01", null) }});""")
    assert r["on"] and "2026-11-20" in r["on"] and r["before"]
    assert r["after"] is None and r["unfitted"] == "2026-11-01"


@needs_node
def test_in_play_and_left_play_figures():
    """Ruling R23: inPlay pools the finish distance of every stone (shooter or struck) that really
    stayed in play; leftPlay counts struck stones: both left, really left, left in the simulation."""
    r = run_mjs(f"""import {{ inPlaySummary, leftPlayCounts }} from {CHECK!r};
        const rows = [
          {{ finish: {{ shooter: {{ x: 0, y: 0 }}, struck: [{{ id: 0, to: {{ x: 1, y: 1 }} }}, {{ id: 1, to: null }}] }} }},
          {{ finish: {{ shooter: null, struck: [{{ id: 0, to: null }}, {{ id: 1, to: {{ x: 0, y: -1 }} }}] }} }},
        ];
        const results = [
          // shooter 0.1 off; stone 0 0.3 off; stone 1 really left and the simulation took it out (0, left out)
          {{ final: [{{ id: "shooter", x: 0, y: 0.1 }}, {{ id: 0, x: 1, y: 1.3 }}], removed: [{{ id: 1, x: 3, y: 0, t: 1 }}] }},
          // shooter really left, the simulation too (left out); stone 0 really left but stayed; stone 1 0.2 m off
          {{ final: [{{ id: 0, x: 0, y: -1.7 }}, {{ id: 1, x: 0, y: -1.2 }}], removed: [{{ id: "shooter", x: 3, y: 0, t: 1 }}] }},
        ];
        out({{ inPlay: inPlaySummary(rows, results), left: leftPlayCounts(rows, results) }});""")
    assert r["inPlay"]["n"] == 3                      # 0.1, 0.3, 0.2
    assert r["inPlay"]["median_m"] == pytest.approx(0.2) and r["inPlay"]["p90_m"] == pytest.approx(0.28)
    assert r["left"] == {"agree": 1, "really": 2, "sim": 1}


@needs_node
def test_replay_with_cut_reports_where_the_shooter_touched():
    """The y-range of the check's contacts (R22) is read from the shooter's centre at its first contact."""
    r = run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ replayWithCut }} from {CHECK!r};
        const row = {{ color: "red", before: [{{ id: 0, color: "yellow", x: 0, y: 0 }}], curl: "right", rpm: 0,
                      start: {{ x: 0, y: 0.8, vx: 0, vy: -1.5 }} }};
        const miss = {{ ...row, start: {{ ...row.start, x: 1 }} }};
        const a = replayWithCut(row, SEED), b = replayWithCut(miss, SEED);
        out({{ cut: a.cut, at: a.at, missCut: b.cut, missAt: b.at }});""")
    assert r["cut"] == pytest.approx(0, abs=1e-9)
    assert r["at"]["x"] == pytest.approx(0, abs=1e-9) and r["at"]["y"] == pytest.approx(0.284, abs=1e-6)
    assert r["missCut"] is None and r["missAt"] is None


@needs_node
def test_planner_start_uses_the_pages_maps():
    """Ruling R24's check line: the row's start position, with the speed and heading the page's maps give."""
    r = run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ plannerStart }} from {CHECK!r};
        import {{ speedAt, headingAt, spinAt }} from {(ROOT / 'frontend/core/hitsim-throw.mjs').as_uri()!r};
        const row = {{ split: 10, curl: "right", rpm: 12, start: {{ x: 0.1, y: 0.5, vx: 0.03, vy: -1.4, t: 7 }} }};
        const s = plannerStart(row, SEED);
        const v = speedAt(10, 0.5, SEED), h = headingAt(10, spinAt("in", 12, SEED), SEED);
        out({{ s, v, h, none: plannerStart({{ ...row, split: null }}, SEED) }});""")
    s = r["s"]
    assert s["x"] == 0.1 and s["y"] == 0.5
    assert s["vx"] == pytest.approx(r["v"] * math.sin(r["h"])) and s["vy"] == pytest.approx(-r["v"] * math.cos(r["h"]))
    assert r["h"] > 0 and r["none"] is None


@needs_node
def test_summarise_medians():
    """The pooled median and p90 of the finish distances: shooters 0.1..0.4 m off give 0.25 m."""
    r = run_mjs(f"""import {{ summarise }} from {CHECK!r};
        const dists = [0.1, 0.2, 0.3, 0.4];
        const rows = dists.map(() => ({{ finish: {{ shooter: {{ x: 0, y: 0 }}, struck: [] }} }}));
        const results = dists.map(d => ({{ final: [{{ id: "shooter", x: 0, y: d }}], removed: [] }}));
        out(summarise(rows, results));""")
    assert r["median_m"] == pytest.approx(0.25)
    assert r["p90_m"] == pytest.approx(0.37)
    assert r["n"] == 4


@needs_node
def test_summarise_pools_the_shooter_and_every_struck_stone():
    r = run_mjs(f"""import {{ summarise }} from {CHECK!r};
        const rows = [{{ finish: {{ shooter: {{ x: 0, y: 0 }}, struck: [{{ id: 0, to: {{ x: 1, y: 1 }} }}, {{ id: 1, to: null }}] }} }}];
        // shooter 0.1 off; stone 0 0.3 off; stone 1 really left and the simulation took it out: 0
        const results = [{{ final: [{{ id: "shooter", x: 0, y: 0.1 }}, {{ id: 0, x: 1, y: 1.3 }}],
                           removed: [{{ id: 1, x: 3, y: 0, t: 1 }}] }}];
        out(summarise(rows, results));""")
    assert r["median_m"] == pytest.approx(0.1) and r["n"] == 1


@needs_node
def test_bucket_rules():
    """The overlapping buckets: touching at the 0.304 m edge, a single takeout vs one moved and
    stayed, two or more moved, thin vs full by rockCovered(cut), no shooter contact."""
    r = run_mjs(f"""import {{ bucketsOf }} from {CHECK!r};
        const st = (id, x, y) => ({{ id, color: "yellow", x, y }});
        // the first-struck stone (id 0) is the one nearest the shooter's start; a neighbour sits `gap` m from it
        const row = (gap, struck) => ({{ before: [st(0, 0, 0), st(1, gap, 0), st(2, 0, -2)],
          start: {{ x: 0, y: 0.9, vx: 0, vy: -1 }}, finish: {{ shooter: {{ x: 0, y: 1 }}, struck }} }});
        const left = [{{ id: 0, to: null }}], stayed = [{{ id: 0, to: {{ x: 0, y: -1 }} }}];
        const two = [{{ id: 0, to: null }}, {{ id: 2, to: {{ x: 0, y: -3 }} }}];
        const full = 0.1, thin = 1.2;                       // cut, rad: rockCovered 0.90 and 0.07
        out({{
          edge: bucketsOf(row(0.304, left), full), inside: bucketsOf(row(0.303, left), full), outside: bucketsOf(row(0.305, left), full),
          takeout: bucketsOf(row(2, left), full), moved: bucketsOf(row(2, stayed), thin), two: bucketsOf(row(2, two), full),
          noContact: bucketsOf(row(2, left), null),
          // the struck stone nearest the shooter's start is the first struck, wherever it sits in the list
          order: bucketsOf(row(0.2, [{{ id: 2, to: null }}, {{ id: 0, to: null }}]), full),
        }});""")
    assert "touching" in r["edge"] and "touching" in r["inside"] and "touching" not in r["outside"]
    assert "single takeout" in r["takeout"] and "touching" not in r["takeout"]
    assert "one moved, stayed" in r["moved"] and "single takeout" not in r["moved"]
    assert "two or more moved" in r["two"] and "single takeout" not in r["two"] and "one moved, stayed" not in r["two"]
    assert "full" in r["takeout"] and "thin" not in r["takeout"] and "thin" in r["moved"]
    assert r["noContact"] == ["single takeout", "no shooter contact"]     # neither thin nor full
    assert "touching" in r["order"]


# ---- Task 10: direct_track.py, direct_compare.mjs ------------------------------------------

def _load_direct_track():
    spec = importlib.util.spec_from_file_location("hitsim_direct_track", SCRIPTS / "direct_track.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cache_file(tmp_path, monkeypatch, name, frames):
    """`frames` ([(t, [(color, x, y), ...])]) written by the detection cache's own save."""
    from curling_score.detect import cache
    from curling_score.detect.rocks import Detection, Seen
    monkeypatch.setattr(cache, "cache_dir", lambda: tmp_path)
    cache.save(name, [(t, Seen([Detection(c, x, y, 0.0, 0.0, 400.0, 0.9) for c, x, y in dets]))
                      for t, dets in frames])
    return tmp_path / f"{name}.npz"


def test_match_by_track(tmp_path, monkeypatch):
    """A file matches when 80% of the track's samples have a same-colour detection within
    0.02 m at the nearest frame; the track's video times go back to the camera's by the clock."""
    dt = _load_direct_track()
    clock = {"kind": "cameras", "offset_s": 66.3858, "steps": [[0.0, 66.3858]]}
    cam = [133.62 + 0.1 * k for k in range(200)]                        # 10 fps camera frames
    path = {k: (0.3 + 0.002 * k, 9.0 - 0.1 * k) for k in range(50, 90)}  # a red stone in frames 50..89
    track = [[round(cam[k] + 66.3858, 2), round(x, 3), round(y, 3)] for k, (x, y) in path.items()]
    still = [("yellow", -0.5, 0.2), ("red", 1.0, -1.0)]

    def frames(shift, color="red", upto=90):
        return [(t, still + ([(color, path[k][0] + (shift if k < upto else 0.5), path[k][1])] if k in path else []))
                for k, t in enumerate(cam)]

    near = _cache_file(tmp_path, monkeypatch, "near", frames(0.01))
    far = _cache_file(tmp_path, monkeypatch, "far", frames(0.5))
    yellow = _cache_file(tmp_path, monkeypatch, "yellow", frames(0.0, color="yellow"))
    part = _cache_file(tmp_path, monkeypatch, "part", frames(0.0, upto=78))      # its last 30% 0.5 m off
    on_camera = dt.camera_track(track, clock)
    assert on_camera[0][0] == pytest.approx(cam[50], abs=0.006)
    assert dt.camera_track(track, None) == [tuple(p) for p in track]
    files = {p: dt.load_frames(p) for p in (near, far, yellow, part)}
    assert dt.match_fraction(files[near], on_camera, "red") == 1.0
    assert dt.match_fraction(files[far], on_camera, "red") == 0.0
    assert dt.match_fraction(files[yellow], on_camera, "red") == 0.0
    assert dt.match_fraction(files[part], on_camera, "red") == pytest.approx(0.7)
    assert dt.best_file(files, on_camera, "red") == (near, 1.0)
    assert dt.best_file({p: files[p] for p in (far, yellow, part)}, on_camera, "red")[0] is None


def test_velocity_after_contact(tmp_path, monkeypatch):
    """Straight-line detections at 10 fps with 1 cm noise: a red shooter at 1.5 m/s onto a yellow
    stone at the tee, which leaves at 1.2 m/s while the shooter carries on at 0.15 m/s. Another red
    stone sits 1 m from the contact."""
    import numpy as np
    dt = _load_direct_track()
    rng = np.random.default_rng(7)
    noise = lambda: 0.01 * rng.standard_normal()
    R2 = 2 * 0.142
    t_touch = 300.03
    shooter = lambda t: (0.0, R2 + 1.5 * (t_touch - t)) if t < t_touch else (0.0, R2 - 0.15 * (t - t_touch))
    struck = lambda t: (0.0, 0.0) if t < t_touch else (0.0, -1.2 * (t - t_touch))
    frames, track = [], []
    for t in (298.0 + 0.1 * k for k in range(40)):
        s = ("red", *(v + noise() for v in shooter(t)))
        frames.append((t, [s, ("yellow", *(v + noise() for v in struck(t))), ("red", -0.8 + noise(), -0.3 + noise())]))
        track.append((round(t, 2), round(s[1], 3), round(s[2], 3)))
    contact_t = next(t for t, x, y in track if math.hypot(x, y) <= R2 + 0.10)
    hit = {"color": "red", "before": [{"id": 0, "color": "yellow", "x": 0.0, "y": 0.0},
                                      {"id": 1, "color": "red", "x": -0.8, "y": -0.3}],
           "finish": {"shooter": {"x": 0.0, "y": 0.1}, "struck": [{"id": 0, "to": None}]}}
    f = _cache_file(tmp_path, monkeypatch, "contact", frames)
    m = dt.measure(dt.load_frames(f), hit, track, contact_t)
    assert "skip" not in m, m
    (s,) = m["struck"]
    assert s["id"] == 0 and math.hypot(s["v_after"]["vx"], s["v_after"]["vy"]) == pytest.approx(1.2, abs=0.05)
    assert s["v_after"]["vy"] < 0 and s["at"]["y"] == pytest.approx(0.0, abs=0.03)
    # the incoming window 0.5..0.05 s back holds 5 samples; the first, at y 1.08, is above the speed
    # zone, and 4 samples 0.1 s apart with 1 cm noise give the slope to about 0.045 m/s
    assert m["shooter_v_before"]["n"] == 4
    assert m["shooter_v_before"]["vy"] == pytest.approx(-1.5, abs=0.1)
    assert m["shooter_v_after"]["vy"] == pytest.approx(-0.15, abs=0.05)
    assert m["touch"]["id"] == 0 and contact_t + m["touch"]["dt"] == pytest.approx(t_touch, abs=0.03)


def test_offset_search_finds_a_constant_shift(tmp_path, monkeypatch):
    """A recording whose clock runs a constant 37.5 s from the track's: three deliveries are found at
    that offset and agree on it as the game's; a file of random detections matches nothing."""
    import numpy as np
    dt = _load_direct_track()
    rng = np.random.default_rng(3)
    shift = 37.5
    tracks = [[(round(t0 + 0.1 * i, 2), round(x0 + 0.003 * i, 3), round(4.5 - 0.12 * i, 3)) for i in range(40)]
              for t0, x0 in ((50.0, 0.2), (120.0, -0.4), (200.0, 0.6))]
    at = {round((t + shift) * 10): (x, y) for tr in tracks for t, x, y in tr}
    noise = lambda: [("red", rng.uniform(-2, 2), rng.uniform(-2, 4.5)) for _ in range(3)]
    shifted = _cache_file(tmp_path, monkeypatch, "shifted", [
        (k / 10, [("yellow", -0.6, 0.3)] + ([("red", *at[k])] if k in at else [])) for k in range(3000)])
    rand = _cache_file(tmp_path, monkeypatch, "random", [(k / 10, noise()) for k in range(3000)])
    files = {p: dt.load_frames(p) for p in (shifted, rand)}
    grids = {p: dt.index_frames(f) for p, f in files.items()}
    found = [dt.search_offset(files, grids, tr, "red") for tr in tracks]
    for key, offset, frac in found:
        assert key == shifted and offset == pytest.approx(shift, abs=0.01) and frac == 1.0
    assert dt.search_offset({rand: files[rand]}, {rand: grids[rand]}, tracks[0], "red")[2] < dt.MATCH_FRACTION
    assert dt.game_offset([(o, f) for _, o, f in found]) == pytest.approx(shift, abs=0.01)
    assert dt.game_offset([(o, f) for _, o, f in found[:2]]) is None              # two hits are not enough
    assert dt.game_offset([(37.5, 1.0), (37.55, 1.0), (52.0, 1.0)]) is None       # nor two that agree


DIRECT_COMPARE = (SCRIPTS / "direct_compare.mjs").as_uri()
CONTACT = (ROOT / "frontend" / "core" / "hitsim-contact.mjs").as_uri()
THROW = (ROOT / "frontend" / "core" / "hitsim-throw.mjs").as_uri()


@needs_node
def test_direct_compare_head_on_matches_collide():
    """A head-on in-turn contact measured exactly as collide makes it (the incoming line's mean time at
    the touch, so nothing to carry): the comparison's prediction is collide's (leftover about (1 - e) / 2,
    the struck stone dragged to the side its slide -- the spin, head-on -- pushes it) and agrees with the
    measurement; carried 0.35 s on the ice, the shooter has slowed."""
    r = run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ collide }} from {CONTACT!r};
        import {{ spinAt }} from {THROW!r};
        import {{ compareRow }} from {DIRECT_COMPARE!r};
        const P = {{ ...SEED, contact: {{ eFull: 0.852, eThin: 0.85, kappa: 0.7, mu: 1 }} }};
        const hit = {{ curl: "right", rpm: 10 }};
        const a = {{ x: 0, y: 0.284, vx: 0, vy: -2, w: spinAt("in", 10, P) }}, b = {{ x: 0, y: 0, vx: 0, vy: 0, w: 0 }};
        collide(a, b, P);
        const d = t => ({{ sid: "g", touch: {{ id: 0, dt: 0.05, x: 0, y: 0.284 }}, shooter_at: {{ x: 0, y: 0.384 }},
          shooter_v_before: {{ vx: 0, vy: -2, t: 0.05, n: 5 }}, shooter_v_after: {{ vx: a.vx, vy: a.vy, t, n: 5 }},
          struck: [{{ id: 0, at: {{ x: 0, y: 0 }}, v_after: {{ vx: b.vx, vy: b.vy, t: 0, n: 5 }} }}] }});
        out({{ now: compareRow(d(0), hit, P), later: compareRow(d(0.35), hit, P), collide: Math.hypot(a.vx, a.vy) / 2 }});""")
    now = r["now"]
    assert now["vIn"] == pytest.approx(2, rel=1e-12)
    assert now["cut"] == pytest.approx(0, abs=1e-6)
    assert now["predicted"]["leftover"] == pytest.approx(r["collide"], rel=1e-9)
    assert now["predicted"]["leftover"] == pytest.approx((1 - 0.852) / 2, abs=0.005)
    assert now["predicted"]["struck"] == pytest.approx((1 + 0.852) / 2, abs=0.005)
    for k in ("leftover", "struck", "drag", "split"):
        assert now["measured"][k] == pytest.approx(now["predicted"][k], rel=1e-9)
    assert now["predicted"]["drag"] > 0
    assert r["later"]["predicted"]["leftover"] < now["predicted"]["leftover"] - 0.01


@needs_node
def test_direct_compare_carries_the_incoming_velocity_to_the_touch():
    """The incoming line is the shooter's velocity 0.4 s before the touch: carried on the ice to the
    touch it is slower, and collide's input and every fraction's denominator are the carried speed."""
    r = run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ collide }} from {CONTACT!r};
        import {{ compareRow }} from {DIRECT_COMPARE!r};
        const P = {{ ...SEED, contact: {{ eFull: 0.852, eThin: 0.85, kappa: 0.7, mu: 1 }} }};
        const d = {{ sid: "g", touch: {{ id: 0, dt: 0.05, x: 0, y: 0.284 }}, shooter_at: {{ x: 0, y: 0.384 }},
          shooter_v_before: {{ vx: 0, vy: -2, t: -0.35, n: 5 }}, shooter_v_after: {{ vx: 0, vy: -0.1, t: 0, n: 5 }},
          struck: [{{ id: 0, at: {{ x: 0, y: 0 }}, v_after: {{ vx: 0, vy: -1.8, t: 0, n: 5 }} }}] }};
        const c = compareRow(d, {{ curl: "right", rpm: 0 }}, P);
        const a = {{ x: 0, y: 0.284, vx: 0, vy: -c.vIn, w: 0 }}, b = {{ x: 0, y: 0, vx: 0, vy: 0, w: 0 }};
        collide(a, b, P);
        out({{ c, leftover: Math.hypot(a.vx, a.vy) / c.vIn, struck: Math.hypot(b.vx, b.vy) / c.vIn }});""")
    c = r["c"]
    decel = 0.075 + 0.012 / (2 + 0.05)                     # the seed ice's slowing at 2 m/s
    assert c["vIn"] == pytest.approx(2 - 0.4 * decel, abs=0.001) and c["vIn"] < 1.97
    assert c["measured"]["leftover"] == pytest.approx(0.1 / c["vIn"], rel=1e-9)
    assert c["measured"]["struck"] == pytest.approx(1.8 / c["vIn"], rel=1e-9)
    assert c["predicted"]["leftover"] == pytest.approx(r["leftover"], rel=1e-6)
    assert c["predicted"]["struck"] == pytest.approx(r["struck"], rel=1e-6)


@needs_node
def test_drag_is_signed_by_the_slide():
    """With no spin, a 30-degree cut from either side drags the struck stone toward the side the
    shooter slides past it: positive drag both ways, whatever the turn."""
    r = run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ collide }} from {CONTACT!r};
        import {{ compareRow }} from {DIRECT_COMPARE!r};
        const P = {{ ...SEED, contact: {{ eFull: 0.852, eThin: 0.85, kappa: 0.7, mu: 1 }} }};
        const cut = Math.PI / 6;
        // a stone at the tee; the shooter touches it from straight up-sheet (n = (0, -1), t = (1, 0))
        const row = side => {{
          const v = {{ vx: side * 2 * Math.sin(cut), vy: -2 * Math.cos(cut) }};
          const a = {{ x: 0, y: 0.284, ...v, w: 0 }}, b = {{ x: 0, y: 0, vx: 0, vy: 0, w: 0 }};
          collide(a, b, P);
          return {{ sid: "g", touch: {{ id: 0, dt: 0, x: 0, y: 0.284 }}, shooter_at: {{ x: 0, y: 0.384 }},
            shooter_v_before: {{ ...v, t: 0, n: 5 }}, shooter_v_after: {{ vx: a.vx, vy: a.vy, t: 0, n: 5 }},
            struck: [{{ id: 0, at: {{ x: 0, y: 0 }}, v_after: {{ vx: b.vx, vy: b.vy, t: 0, n: 5 }} }}] }};
        }};
        const hit = {{ curl: "left", rpm: 0 }};
        out({{ plus: compareRow(row(1), hit, P), minus: compareRow(row(-1), hit, P) }});""")
    for c in (r["plus"], r["minus"]):
        assert c["cut"] == pytest.approx(30, abs=1e-9)
        assert c["predicted"]["drag"] > 2
        assert c["measured"]["drag"] == pytest.approx(c["predicted"]["drag"], rel=1e-9)
    assert r["plus"]["predicted"]["drag"] == pytest.approx(r["minus"]["predicted"]["drag"], rel=1e-9)


# ---- fit_direct.mjs: the struck stones' ice and the contact from direct measurements -----

FIT_DIRECT = (SCRIPTS / "fit_direct.mjs").as_uri()
ENGINE = (ROOT / "frontend" / "core" / "hitsim.mjs").as_uri()


@needs_node
def test_rest_err_scores_leaving_play_as_replay_does():
    r = run_mjs(f"""import {{ restErr }} from {FIT_DIRECT!r};
        import {{ distToOut }} from {ENGINE!r};
        const inPlay = {{ x: 0.3, y: -0.5 }}, gone = {{ x: 0, y: -2.5 }};
        out({{ bothOut: restErr(null, gone), keptIn: restErr(null, inPlay), want: distToOut(inPlay),
              ranOut: restErr({{ x: 0.1, y: -1.8 }}, gone), wantOut: distToOut({{ x: 0.1, y: -1.8 }}),
              both: restErr({{ x: 0.3, y: -0.1 }}, inPlay) }});""")
    assert r["bothOut"] == 0
    assert r["keptIn"] == pytest.approx(r["want"])
    assert r["ranOut"] == pytest.approx(r["wantOut"])
    assert r["both"] == pytest.approx(0.4)


@needs_node
def test_struck_factor_fit_recovers_a_known_factor():
    """Struck stones started at measured states and finished on ice slowed 2x: the fit finds 2."""
    r = run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ carry, fitStruck }} from {FIT_DIRECT!r};
        const truth = {{ ...SEED.ice, struck: 2 }}, rows = [];
        for (let i = 0; i < 40; i++) {{
          const ang = -Math.PI / 2 + (i % 9 - 4) * 0.15, v = 0.35 + 0.05 * (i % 12);
          const start = {{ x: (i % 5 - 2) * 0.2, y: 0.2, vx: v * Math.cos(ang), vy: v * Math.sin(ang), w: (i % 2 ? 1 : -1), struck: true }};
          const end = carry(start, Infinity, truth);
          rows.push({{ sid: "g" + (i % 7), start, real: {{ x: end.x, y: end.y }} }});
        }}
        out(fitStruck(rows, SEED.ice));""")
    assert r == pytest.approx(2, abs=0.02)


@needs_node
def test_fading_struck_fit_recovers_known_values():
    """Struck stones of several ages and speeds finished on a factor of 2.5 fading over 1 s: the
    fading fit finds both. Each row starts at its own age since the hit."""
    r = run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ carry, fitStruckFade }} from {FIT_DIRECT!r};
        const truth = {{ ...SEED.ice, struck: 2.5, struckTau: 1 }}, rows = [];
        for (let i = 0; i < 60; i++) {{
          const ang = -Math.PI / 2 + (i % 9 - 4) * 0.12, v = 0.3 + 0.06 * (i % 15);
          const start = {{ x: (i % 5 - 2) * 0.2, y: 0.4, vx: v * Math.cos(ang), vy: v * Math.sin(ang), w: 1,
                          struck: true, struckAge: 0.1 + 0.05 * (i % 8) }};
          const end = carry(start, Infinity, truth);
          rows.push({{ sid: "g" + (i % 7), start, real: {{ x: end.x, y: end.y }} }});
        }}
        out(fitStruckFade(rows, SEED.ice, [1.8, 2.5]));""", timeout=600)
    assert r["struck"] == pytest.approx(2.5, abs=0.1)
    assert r["struckTau"] == pytest.approx(1, abs=0.15)


@needs_node
def test_direct_contact_fit_recovers_known_values():
    """Direct rows made by collide with known values, each stone then carried on its own ice
    (the struck stone on the struck law) to its window's mean time: the fit finds the values."""
    r = run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ collide }} from {CONTACT!r};
        import {{ spinAt }} from {THROW!r};
        import {{ carry, fitContact }} from {FIT_DIRECT!r};
        const ice = {{ ...SEED.ice, struck: 1.5 }};
        const truth = {{ ...SEED, ice, contact: {{ eFull: 0.8, eThin: 0.9, kappa: 0.5, mu: 0.3 }} }};
        const hit = {{ curl: "right", rpm: 10 }}, rows = [];
        for (let i = 0; i < 60; i++) {{
          const cut = (i % 12) * 7 * Math.PI / 180, v = 1 + 0.05 * (i % 9), R = SEED.stone.R;
          const n = {{ x: Math.sin(cut), y: -Math.cos(cut) }};
          const a = {{ x: -2 * R * n.x, y: -2 * R * n.y, vx: 0, vy: -v, w: spinAt("in", 10, truth) }};
          const b = {{ x: 0, y: 0, vx: 0, vy: 0, w: 0, struck: true }};
          const d = {{ sid: "g" + (i % 6), touch: {{ id: 1, dt: 0.05, x: a.x, y: a.y }},
                      shooter_v_before: {{ vx: 0, vy: -v, t: 0.05, n: 5 }} }};
          collide(a, b, truth);
          const sa = carry(a, 0.35, ice), sb = carry(b, 0.35, ice);
          d.shooter_v_after = {{ vx: sa.vx, vy: sa.vy, t: 0.35, n: 5 }};
          d.struck = [{{ id: 1, at: {{ x: 0, y: 0 }}, v_after: {{ vx: sb.vx, vy: sb.vy, t: 0.35, n: 5 }} }}];
          rows.push({{ sid: d.sid, d, hit }});
        }}
        const start = {{ ...SEED, ice, contact: {{ eFull: 0.9, eThin: 0.78, kappa: 0.6, mu: 0.5 }} }};
        out(fitContact(rows, start));""", timeout=900)
    assert r["eFull"] == pytest.approx(0.8, abs=0.02)
    assert r["eThin"] == pytest.approx(0.9, abs=0.03)
    assert r["mu"] == pytest.approx(0.3, abs=0.05)


def test_direct_gcs_groups_hits_by_video_in_hits_order():
    spec = importlib.util.spec_from_file_location("hitsim_direct_gcs", SCRIPTS / "direct_gcs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    hits = [{"sid": "a", "rock": 1}, {"sid": "b", "rock": 2}, {"sid": "a", "rock": 3}, {"sid": "c", "rock": 4}]
    got = mod.by_video(hits, {"a": "V1", "b": "V2", "c": "V1"}, {"V1"})
    assert got == {"V1": [hits[0], hits[2], hits[3]]}


@needs_node
def test_draw_check_summarises_target_distances():
    """The draws check: each held-out ice row with a hog crossing is replayed as planDraw and scored
    by how far its target is from the real rest. A row without `hog` is left out; a plan that is
    invalid (too light) is skipped and counted."""
    r = run_mjs(f"""import {{ SEED }} from {SEED_MJS!r};
        import {{ planDraw }} from {(ROOT / 'frontend/core/hitsim-draw.mjs').as_uri()!r};
        import {{ drawCheck, drawDistances }} from {CHECK!r};
        const mk = (i, off, extra = {{}}) => {{
          const split = 13 + 0.3 * i, curl = i % 2 ? "right" : "left", rpm = 12;
          const plan = planDraw({{ color: "red", lineX: 0.1 * i, split, turn: curl === "right" ? "in" : "out", rpm }}, SEED);
          return {{ sid: "g", date: "2026-11-25", split, curl, rpm, hog: {{ x: 0.1 * i, slope: 0 }},
                   rest: {{ x: plan.target.x + off, y: plan.target.y }}, ...extra }};
        }};
        const rows = [0, 0.1, 0.2, 0.3, 0.4].map((off, i) => mk(i, off));
        const noHog = {{ ...mk(5, 0), hog: null }}, tooLight = mk(6, 0, {{ split: 25 }});
        // under this map a split of 25 s stops the stone at the hog line (a throw_draw 'too-light' plan)
        const P = {{ ...SEED, throw: {{ ...SEED.throw, weight: {{ A: 7, B: 5.5, C: 0.042 }} }} }};
        const mixed = [...rows, noHog, tooLight];
        out({{ ok: drawCheck(rows, SEED), all: drawCheck(mixed.slice(0, 6), SEED),
              parts: drawDistances(mixed.slice(0, 6), SEED), light: drawDistances([tooLight], P) }});""")
    assert r["ok"]["n"] == 5 and r["ok"]["median_m"] == pytest.approx(0.2)
    assert r["ok"]["p90_m"] == pytest.approx(0.36)
    assert r["all"] == r["ok"]
    assert r["parts"]["noHog"] == 1 and r["parts"]["invalid"] == 0 and len(r["parts"]["d"]) == 5
    assert r["light"]["invalid"] == 1 and r["light"]["d"] == []
