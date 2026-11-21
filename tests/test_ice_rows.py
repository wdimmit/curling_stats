"""service/ice_rows.py, the Python port of the browser's ``iceRocks``
(frontend/core/ice.mjs): which rocks it reads, the numbers on each, how a game
stores them -- and, with node, that the port reads exactly what the browser
does, on synthetic rocks for each branch and on real timelines."""

import copy
import gzip
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from curling_score.game.format import DOUBLES
from curling_score.service import ice_rows
from tests.test_ice_js import curved, doc, draw

ICE = Path(__file__).resolve().parents[1] / "frontend/core/ice.mjs"
FIXTURES = sorted((Path(__file__).parent / "fixtures/ice").glob("*.json.gz"))
node = shutil.which("node")
needs_node = pytest.mark.skipif(node is None, reason="node is not installed")

MISMATCH = "ice.mjs and ice_rows.py disagree: fix the port and bump ICE_ROWS_VERSION"


# -- the documents ----------------------------------------------------------
def _removed(x, y):
    return {"added": [], "removed": [{"color": "yellow", "x": x, "y": y}], "moved": []}


def _through_path():
    """A hit where the rock's own path passes: a stone that stood on it."""
    y, x = draw()["line"]["path"][10]
    return _removed(x, y)


def _near_path(gap):
    """A stone gone from `gap` m beside the path's 10th point."""
    y, x = draw()["line"]["path"][10]
    return _removed(x + gap, y)


def _track(kink_y, *, x=0.3, fast=1.0, slow=0.3, y0=3.0):
    """An overhead track of [t, x, y] at 10 a second: down the sheet at `fast`
    m/s, then at `slow` from `kink_y` on."""
    out, t, y = [], 0.0, y0
    for _ in range(36):
        out.append([round(t, 2), x, round(y, 4)])
        y -= (fast if y > kink_y else slow) * 0.1
        t += 0.1
    return out


def _first(**kw):
    """The rock that leaves a stone at (0.3, 0.5)."""
    return draw(1, rest=(0.3, 0.5), curl="right", **kw)


def _second(**kw):
    """A rock that comes down the sheet at 1 m/s and slows to 0.3 beside
    (0.3, 0.5), and moves a stone far from there -- too little for the house
    diff to say it hit, so the track says so."""
    moved = {"added": [], "removed": [],
             "moved": [{"color": "red", "from_x": -1.5, "from_y": 1.2, "x": -1.6, "y": 1.0}]}
    s = draw(2, rest=(-0.5, 0.4), curl="left", hit=moved, **kw)
    s.update(color="yellow", track=_track(0.7),
             stones=[{"color": "red", "x": 0.3, "y": 0.5}, {"color": "yellow", "x": -0.5, "y": 0.4}],
             delivered_stone_index=1)
    return s


def _broomless(**line):
    s = draw()
    s["target_broom"] = None
    s["line"].update({"at_broom": None, "at_tee": {"x": 0.0}, **line})
    return s


def _doubles(shots):
    d = doc(shots)
    d["format"] = DOUBLES.to_json()
    return d


def _with(shot, **kw):
    return {**shot, **kw}


def _no_turn():
    s = draw()
    s["line"]["curl"] = None
    return s


def _schema_5():
    d = doc([draw()])
    d["schema_version"] = 5
    return d


def _unseen_stone_moved_beside(gap):
    return draw(hit=_near_path(gap))


def _short_path():
    # Only past 14 m: too little for a tangent 10 m before rest.
    return draw(path=[p for p in draw()["line"]["path"] if p[0] > 14])


def _with_ends(ends):
    d = doc([])
    d["games"][0]["ends"] = ends
    return d


def _later_shots_before():
    """_second thrown before rock 1: it was never thrown into a house with
    (0.3, 0.5) in it."""
    return doc([_first(), _with(_second(), before=1)])


CASES = {
    "house_draw": doc([draw(rest=(0.4, 0.3), curl="right")]),
    "left_curl": doc([draw(rest=(-0.4, 0.3), curl="left")]),
    "guard": doc([draw(rest=(0.0, 4.0))]),
    "through": doc([draw(rest=(0.0, -2.5))]),
    "hit_at_the_path": doc([draw(hit=_through_path())]),
    "no_turn": doc([_no_turn()]),
    "missing": doc([_with(draw(), missing=True)]),
    "schema_5": _schema_5(),
    "not_thrown": doc([_with(draw(), shot_type="not_thrown")]),
    "no_line": doc([_with(draw(), line=None)]),
    "no_broom_fours": doc([_broomless()]),
    "edge_in": doc([draw(rest=(0.0, 1.970))]),
    "edge_out": doc([draw(rest=(0.0, 1.972))]),
    "doubles_no_broom": _doubles([_broomless()]),
    "doubles_no_broom_no_tee": _doubles([_broomless(at_tee=None)]),
    "negative_stone_index": doc([_with(draw(), delivered_stone_index=-1)]),
    "no_stone_index": doc([_with(draw(), delivered_stone_index=None)]),
    "track_break_beside_a_standing_stone": doc([_first(), _second()]),
    "track_break_beside_nothing": doc([_with(_first(), stones=[{"color": "red", "x": -1.2, "y": -1.0}]),
                                       _second()]),
    "before_moves_the_chain": _later_shots_before(),
    "placed_stone_in_the_way": _with_ends([{
        "number": 1, "shots": [_second()],
        "placement": {"house": {"color": "red", "x": 0.3, "y": 0.5}, "guard": None}}]),
    "path_contact_just_out_of_reach": doc([_unseen_stone_moved_beside(0.47)]),
    "path_never_that_close": doc([_unseen_stone_moved_beside(0.60)]),
    "track_slows_by_just_over_half": doc([_first(), _with(_second(), track=_track(0.7, slow=0.45))]),
    "track_slows_by_just_under_half": doc([_first(), _with(_second(), track=_track(0.7, slow=0.55))]),
    "track_passes_a_standing_stone_at_speed": doc([_first(), _with(_second(), track=_track(-9.0))]),
    "short_path": doc([_short_path()]),
    "rpm": doc([draw(spin={"rpm": 10, "rpm_range": None})]),
    "rpm_range": doc([draw(spin={"rpm": None, "rpm_range": [8, 12]})]),
    "rpm_bool": doc([draw(spin={"rpm": True, "rpm_range": [6, 8]})]),
    "no_spin": doc([draw(spin=None)]),
    "many_rocks_two_ends": _with_ends([
        {"number": 1, "shots": [draw(1), draw(2, rest=(-0.3, 0.6), curl="left", spin={"rpm": 7.7})]},
        {"number": 2, "shots": [draw(1, rest=(0.9, -0.2)), draw(2, rest=(0.0, 3.0))]}]),
}


def read(name):
    return ice_rows.rows_raw(CASES[name])


# -- Python only ------------------------------------------------------------
class TestWhichRocks:
    def test_an_untouched_house_draw_is_read(self):
        (r,) = ice_rows.rows_raw(doc([draw(rest=(0.4, 0.3), curl="right")]))
        assert r["end"] == 1 and r["curl_m"] > 0
        # 0.4 at rest against a line at -0.5: 0.9 m the way it was turned.
        assert r["curl_m"] == pytest.approx(0.9)

    def test_a_left_curl_reads_positive_too(self):
        (r,) = read("left_curl")
        assert r["curl_m"] == pytest.approx(0.9)

    def test_a_guard_a_rock_through_and_a_hit_are_not(self):
        assert read("guard") == []
        assert read("through") == []
        assert read("hit_at_the_path") == []

    def test_no_turn_and_missing_are_not(self):
        assert read("no_turn") == []
        assert read("missing") == []

    def test_a_chart_before_line_schema_is_not(self):
        assert read("schema_5") == []
        assert len(ice_rows.rows_raw(doc([draw()]))) == 1

    def test_a_rock_never_thrown_or_with_no_line_is_not(self):
        assert read("not_thrown") == []
        assert read("no_line") == []

    def test_a_rock_whose_stone_the_house_does_not_name_is_not(self):
        # -1 is no index here, as in JS, not the last stone.
        assert read("negative_stone_index") == []
        assert read("no_stone_index") == []

    def test_the_house_edge(self):
        assert len(read("edge_in")) == 1
        assert read("edge_out") == []
        assert ice_rows.IN_HOUSE_M == 1.971            # constants.mjs R.inHouse, not geometry's sum
        assert len(ice_rows.rows_raw(doc([draw(rest=(0.0, 1.971))]))) == 1

    def test_a_fours_rock_with_no_broom_is_not_but_a_doubles_one_reads_from_the_tee_line(self):
        assert read("no_broom_fours") == []
        (r,) = read("doubles_no_broom")
        # Read to rest from the line through the hog line and the tee, not the broom.
        assert r["curl_m"] > 0
        assert read("doubles_no_broom_no_tee") == []

    def test_a_track_break_beside_a_stone_already_there_is_a_hit(self):
        # The control: the same rock 2, and nothing of rock 1's stands where it slowed.
        assert len(read("track_break_beside_nothing")) == 2
        (r,) = read("track_break_beside_a_standing_stone")
        assert r["curl_m"] == pytest.approx(0.8)         # rock 1's, not rock 2's (1.0)

    def test_a_placed_stone_counts_as_standing_for_rock_one(self):
        assert read("placed_stone_in_the_way") == []

    def test_a_rock_thrown_first_by_before_is_not_thrown_into_the_stone_it_precedes(self):
        # In order 1, 2 rock 2 hit the stone rock 1 left; moved before rock 1, it never could have.
        rows = read("before_moves_the_chain")
        assert [round(r["curl_m"], 3) for r in rows] == [1.0, 0.8]

    def test_the_path_that_nearly_reaches_a_stone_is_a_hit_and_one_that_never_does_is_not(self):
        assert read("path_contact_just_out_of_reach") == []
        assert len(read("path_never_that_close")) == 1

    def test_a_track_must_slow_by_half_to_break(self):
        assert len(read("track_slows_by_just_over_half")) == 1
        assert len(read("track_slows_by_just_under_half")) == 2

    def test_a_rock_that_passes_a_standing_stone_without_slowing_is_not_a_hit(self):
        assert len(read("track_passes_a_standing_stone_at_speed")) == 2

    def test_every_game_of_the_document_counts_in_order(self):
        two = {**CASES["house_draw"], "games": CASES["house_draw"]["games"] + CASES["left_curl"]["games"]}
        assert [round(r["curl_m"], 3) for r in ice_rows.rows_raw(two)] == [0.9, 0.9]
        assert [r["end"] for r in read("many_rocks_two_ends")] == [1, 1, 2]

    def test_the_document_is_left_as_it_was(self):
        before = copy.deepcopy(CASES["before_moves_the_chain"])
        ice_rows.rows_raw(CASES["before_moves_the_chain"])
        assert CASES["before_moves_the_chain"] == before

    def test_no_games_is_no_rows(self):
        assert ice_rows.rows_raw({}) == []
        assert ice_rows.rows_raw({"schema_version": 9, "games": [{"ends": [{"number": 1}]}]}) == []


class TestTurnsAndTail:
    def test_turns_are_rpm_over_two_and_a_half_and_a_range_its_middle(self):
        assert read("rpm")[0]["turns"] == pytest.approx(4.0)
        assert read("rpm_range")[0]["turns"] == pytest.approx(4.0)
        assert read("no_spin")[0]["turns"] is None
        # A bool is no rate, as typeof true is not "number": the range is used.
        assert read("rpm_bool")[0]["turns"] == pytest.approx(7 / 2.5)

    def test_a_path_that_stops_short_has_no_tail(self):
        (r,) = read("short_path")
        assert r["tail_m"] is None and r["curl_m"] == pytest.approx(0.9)

    def test_a_path_the_whole_way_has_a_tail_signed_by_its_turn(self):
        (r,) = read("left_curl")
        assert r["tail_m"] > 0
        assert read("house_draw")[0]["tail_m"] > 0

    def test_the_last_ten_metres_agree_with_numpy(self):
        np = pytest.importorskip("numpy")
        path = curved(0.4, 0.3, 0.6)
        pts = np.array([(y, x) for y, x in path if abs(y - 10.3) <= 2.0])
        c = np.polyfit(pts[:, 0] - 10.3, pts[:, 1], 2)
        want = 0.4 - (c[2] - c[1] * 10)
        assert ice_rows._tail_bend(path, {"x": 0.4, "y": 0.3}) == pytest.approx(want, abs=1e-9)

    def test_lstsq_gives_up_on_a_singular_fit(self):
        assert ice_rows._lstsq([[1, 2], [2, 4], [3, 6]], [1, 2, 3]) is None
        assert ice_rows._lstsq([[1], [1], [1]], [2, 4, 6]) == [4.0]
        assert ice_rows._lstsq([[1e-7], [0]], [1, 0]) is None        # 1e-14 on the diagonal: under 1e-12
        assert ice_rows._lstsq([[1e-5], [0]], [1, 0]) == pytest.approx([1e5])   # 1e-10: over it


class TestStored:
    def test_rows_are_columnar_and_rounded(self):
        d = doc([draw(1, rest=(0.41234, 0.3), curl="right", spin={"rpm": 10.01}),
                 draw(2, rest=(-0.3, 0.6), curl="left", spin=None)])
        raw = ice_rows.rows_raw(d)
        got = ice_rows.rows(d)
        assert list(got) == ["end", "curl_m", "tail_m", "turns"]
        assert {len(v) for v in got.values()} == {2}
        assert got["end"] == [1, 1]
        assert raw[0]["curl_m"] == pytest.approx(0.91234) and got["curl_m"][0] == 0.912
        assert raw[0]["turns"] == pytest.approx(4.004) and got["turns"] == [4.0, None]
        assert got["curl_m"][1] == round(raw[1]["curl_m"], 3)
        assert got["tail_m"][0] == round(raw[0]["tail_m"], 3)

    def test_nothing_non_finite_is_stored(self, monkeypatch):
        nan, inf = float("nan"), float("inf")
        fake = [{"end": 1, "curl_m": 0.5, "tail_m": inf, "turns": 4.0},
                {"end": 1, "curl_m": nan, "tail_m": 0.2, "turns": 4.0},
                {"end": 2, "curl_m": -inf, "tail_m": 0.2, "turns": 4.0},
                {"end": 2, "curl_m": 0.25, "tail_m": -inf, "turns": nan},
                {"end": 2, "curl_m": 0.75, "tail_m": 0.1234, "turns": inf}]
        monkeypatch.setattr(ice_rows, "rows_raw", lambda d: fake)
        got = ice_rows.rows({})
        assert got == {"end": [1, 2, 2], "curl_m": [0.5, 0.25, 0.75],
                       "tail_m": [None, None, 0.123], "turns": [4.0, None, None]}
        json.dumps(got, allow_nan=False)   # strict JSON takes it

    def test_a_game_with_no_rocks_has_four_empty_columns(self):
        assert ice_rows.rows(CASES["guard"]) == {"end": [], "curl_m": [], "tail_m": [], "turns": []}

    def test_summarize_names_its_input_and_version(self):
        d = dict(CASES["house_draw"], processing_version="2026.11.10.1+abc")
        s = ice_rows.summarize(d, "run1", 12.5, "cameras")
        assert s["input"] == "cameras" and s["version"] == "2026.11.10.1"
        assert (s["run_id"], s["play_start_s"], s["v"]) == ("run1", 12.5, ice_rows.ICE_ROWS_VERSION)
        assert s["rows"] == ice_rows.rows(d) and len(s["rows"]["end"]) == 1
        assert ice_rows.summarize(d, "r", None, None)["input"] == "youtube"
        assert ice_rows.summarize(d, "r", None, "youtube")["input"] == "youtube"
        assert ice_rows.summarize(dict(d, processing_version="2026.11.10.1"), "r", None, None)["version"] \
            == "2026.11.10.1"
        assert ice_rows.summarize(CASES["house_draw"], "r", None, None)["version"] is None

    def test_summarize_without_a_timeline_is_all_empty(self):
        s = ice_rows.summarize(None, None, None, "cameras")
        assert s == {"run_id": None, "play_start_s": None, "v": ice_rows.ICE_ROWS_VERSION, "version": None,
                     "input": "cameras", "rows": {"end": [], "curl_m": [], "tail_m": [], "turns": []}}

    def test_current_goes_stale_on_run_start_or_version(self):
        ice = {"run_id": "r1", "play_start_s": 30.0, "v": ice_rows.ICE_ROWS_VERSION, "rows": {}}
        src = SimpleNamespace(ice=ice, current_run_id="r1", play_start_s=30.0)
        assert ice_rows.current(src) is ice
        assert ice_rows.current(SimpleNamespace(ice=ice, current_run_id="r2", play_start_s=30.0)) is None
        assert ice_rows.current(SimpleNamespace(ice=ice, current_run_id="r1", play_start_s=31.0)) is None
        assert ice_rows.current(SimpleNamespace(ice=ice, current_run_id="r1", play_start_s=None)) is None
        assert ice_rows.current(SimpleNamespace(ice=dict(ice, v=ice_rows.ICE_ROWS_VERSION + 1),
                                                current_run_id="r1", play_start_s=30.0)) is None
        assert ice_rows.current(SimpleNamespace(ice=None, current_run_id="r1", play_start_s=30.0)) is None


# -- the stored rows are pinned to the version --------------------------------
# What rows() makes of the committed fixtures and the synthetic CASES, hashed.
# A change to the stored rows without a bump of ICE_ROWS_VERSION leaves games
# on stale rows that still look current: bump the version, then update the pin.
ROWS_PIN = (1, "1491208afea2b093ad173f1bae5227776faa6c7d42ff9eb8499254ba66f5e04e")


def rows_hash():
    docs = {f.name: json.loads(gzip.decompress(f.read_bytes())) for f in FIXTURES}
    docs.update({f"case:{n}": d for n, d in CASES.items()})
    stored = {n: ice_rows.rows(d) for n, d in sorted(docs.items())}
    canon = json.dumps(stored, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canon.encode()).hexdigest()


def test_changed_rows_force_a_version_bump():
    assert FIXTURES, "no real timelines in tests/fixtures/ice"
    assert (ice_rows.ICE_ROWS_VERSION, rows_hash()) == ROWS_PIN, \
        "rows changed: bump ICE_ROWS_VERSION and update the hash"


# -- with node --------------------------------------------------------------
def js_rows(docs, tmp_path):
    """`iceRocks` over each of `docs`, as the port's rows: one node, one file
    (a real timeline is far past what a command line holds)."""
    data = tmp_path / "docs.json"
    data.write_text(json.dumps(docs))
    script = (f"import {{ readFileSync }} from 'node:fs';\n"
              f"const {{ iceRocks }} = await import({ICE.as_uri()!r});\n"
              f"const docs = JSON.parse(readFileSync({str(data)!r}, 'utf8'));\n"
              "console.log(JSON.stringify(docs.map(d => iceRocks(d).map(r => "
              "({end: r.end, curl_m: r.curl_m, tail_m: r.tail_m, turns: r.turns})))));")
    proc = subprocess.run([node, "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def same(name, js, py):
    assert len(js) == len(py), f"{MISMATCH}: {name} reads {len(js)} rocks in JS, {len(py)} in Python"
    for i, (a, b) in enumerate(zip(js, py)):
        assert a["end"] == b["end"], f"{MISMATCH}: {name} rock {i} end {a['end']} vs {b['end']}"
        for k in ("curl_m", "tail_m", "turns"):
            if a[k] is None or b[k] is None:
                assert a[k] is None and b[k] is None, f"{MISMATCH}: {name} rock {i} {k} {a[k]} vs {b[k]}"
            else:
                assert abs(a[k] - b[k]) <= 1e-6, f"{MISMATCH}: {name} rock {i} {k} {a[k]} vs {b[k]}"


@needs_node
class TestParity:
    def test_synthetic_rocks_match_ice_mjs(self, tmp_path):
        names = list(CASES)
        got = js_rows([CASES[n] for n in names], tmp_path)
        for n, js in zip(names, got):
            same(n, js, ice_rows.rows_raw(CASES[n]))
        # The cases are no use if they all read nothing, or all read something.
        counts = [len(js) for js in got]
        assert min(counts) == 0 and max(counts) >= 2 and sum(counts) > 10

    def test_real_timelines_match_ice_mjs(self, tmp_path):
        assert FIXTURES, "no real timelines in tests/fixtures/ice"
        docs = [json.loads(gzip.decompress(f.read_bytes())) for f in FIXTURES]
        got = js_rows(docs, tmp_path)
        for f, d, js in zip(FIXTURES, docs, got):
            py = ice_rows.rows_raw(d)
            same(f.name, js, py)
            assert py, f"{f.name} reads no rocks: a fixture that cannot catch anything"
