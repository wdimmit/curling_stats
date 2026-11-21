"""The weekly ice report's arithmetic (frontend/core/iceweekly.mjs), in node:
the season's polish, each cell's likely range, the week-over-week changes, the
same-draw counts and the by-night table, on made-up payloads shaped like
GET /api/reports/ice/weekly's."""

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

WEEKLY = Path(__file__).resolve().parents[1] / "frontend/core/iceweekly.mjs"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node is not installed")

IN = 0.0254  # metres in an inch
WEEKS = ["2026-10-25", "2026-11-01", "2026-11-08", "2026-11-15"]


def run_js(body: str):
    script = (f"const A = await import({WEEKLY.as_uri()!r});\nObject.assign(globalThis, A);\n"
              "function out(v){ console.log(JSON.stringify(v)); }\n" + body)
    proc = subprocess.run([node, "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def payload(specs, *, today="2027-01-03", slots=None, left_out=0):
    """A payload from `specs`, one per game: week, sheet, slot, vals (inches),
    and optionally turns, version, input, pending; `notail` leaves the first n rocks' tail_m out. A game's rocks sit
    under it as the endpoint lists them."""
    games = {"sid": [], "sheet": [], "week": [], "slot": [], "version": [], "input": [], "pending": []}
    rocks = {"game": [], "curl_m": [], "tail_m": [], "turns": []}
    for i, s in enumerate(specs):
        games["sid"].append(f"g{i}")
        games["sheet"].append(s.get("sheet"))
        games["week"].append(s["week"])
        games["slot"].append(s["slot"])
        pending = s.get("pending", False)
        games["pending"].append(pending)
        games["version"].append(None if pending else s.get("version", "2026.11.10.1"))
        games["input"].append(None if pending else s.get("input", "youtube"))
        if pending:
            continue
        turns = s.get("turns", 4.0)
        for j, v in enumerate(s["vals"]):
            rocks["game"].append(i)
            rocks["curl_m"].append(round(v * IN, 6))
            rocks["tail_m"].append(None if j < s.get("notail", 0) else round(v * IN * 0.5, 6))
            rocks["turns"].append(turns)
    n = 1 + max(sp["slot"] for sp in specs) if specs else 0
    names = slots or [{"league": "L", "format": "fours", "day": "Tue", "name": f"Draw {k}"} for k in range(n)]
    return {"today_week": today, "season_start": WEEKS[0], "slots": names, "games": games,
            "rocks": rocks, "left_out": left_out}


def season(weeks, slot_effect, week_level, *, games=8, rocks=4, noise=0.4, seed=1, only=None, **extra):
    """Every week x slot filled with `games` games on sheets 1-5 in turn,
    `rocks` each, at week_level + slot_effect inches plus noise."""
    rng = np.random.default_rng(seed)
    specs = []
    for w, week in enumerate(weeks):
        for sl, eff in enumerate(slot_effect):
            if only and week in only and sl not in only[week]:
                continue
            for k in range(games):
                vals = (week_level[w] + eff + rng.normal(0, noise, rocks)).round(3).tolist()
                specs.append({"week": week, "slot": sl, "sheet": 1 + k % 5, "vals": vals, **extra})
    return specs


def weekly(specs, key="curl_m", opts="{}", **kw):
    return run_js(f"out(weekly({json.dumps(payload(specs, **kw))}, {key!r}, {opts}));")


def test_the_polish_recovers_built_in_week_effects():
    # Slots are +0, +5 and -5 in; the weeks 60, 55 and 57. A slot's usual
    # curl is taken out, so each week reads its own level.
    got = weekly(season(WEEKS[:3], [0, 5, -5], [60, 55, 57]))
    levels = [c["level"] for c in got["panels"][0]["cells"]]
    assert levels == pytest.approx([60, 55, 57], abs=0.5)
    # Per sheet too: each sheet-week has 8*3/5 games.
    for panel in got["panels"][1:]:
        assert [c["level"] for c in panel["cells"]] == pytest.approx([60, 55, 57], abs=1.0)


def test_polish_on_exact_data_is_exact_and_leaves_an_empty_cell_out():
    # y = cell + slot, built in, with cell 2 empty.
    got = run_js("""
      const cell = [0,0,0,0,1,1,1,1,3,3,3,3], slot = [0,1,2,0,0,1,2,2,0,1,2,1];
      const eff = [0, 5, -5], lvl = [60, 55, 0, 57];
      const y = cell.map((c, i) => lvl[c] + eff[slot[i]]);
      out(polish(y, cell, slot, 4, 3));""")
    # The effects are found up to a constant; on the usual scale (the
    # median rock's slot is the +0 one) the levels are not.
    se = got["slotEffect"]
    assert [se[1] - se[0], se[2] - se[0]] == pytest.approx([5, -5], abs=0.01)
    assert got["offset"] == pytest.approx(se[0], abs=0.01)
    assert [None if v is None else round(v, 1) for v in got["level"]] == [60, 55, None, 57]


def test_a_change_in_slot_mix_does_not_move_a_week():
    # Week 2 has only the +5 slot. Its raw median is 60; its level stays ~55.
    got = weekly(season(WEEKS[:3], [0, 5, -5], [55, 55, 55], only={WEEKS[1]: [1]}))
    cells = got["panels"][0]["cells"]
    assert cells[1]["median"] == pytest.approx(60, abs=0.5)
    assert cells[1]["level"] == pytest.approx(55, abs=0.7)
    assert cells[0]["level"] == pytest.approx(55, abs=0.7)


def test_a_clear_drop_has_a_range_below_zero_and_repeats():
    specs = season(WEEKS[:2], [0, 5, -5], [60, 55])
    a = weekly(specs)
    b = weekly(specs)
    assert a == b
    ch = a["panels"][0]["changes"][0]
    assert (ch["from"], ch["to"]) == (WEEKS[0], WEEKS[1])
    assert ch["diff"] == pytest.approx(-5, abs=0.5)
    assert ch["hi"] < 0 and ch["lo"] < ch["diff"] < ch["hi"] and ch["clear"] is True
    assert (ch["lower"], ch["higher"], ch["of"]) == (3, 0, 3)
    assert a["summary"]["diff"] == ch["diff"] and a["summary"]["clear"] is True
    assert a["summary"]["lower"] == 3 and a["summary"]["of"] == 3
    assert a["summary"]["higher"] == 0 and a["summary"]["soFar"] is False
    # Another seed gives another resample, not another answer.
    c = weekly(specs, opts="{ seed: 8 }")
    assert c["panels"][0]["changes"][0]["diff"] == ch["diff"]
    assert c["panels"][0]["changes"][0]["lo"] != ch["lo"]


def test_a_change_inside_the_noise_is_not_clear():
    got = weekly(season(WEEKS[:2], [0, 5, -5], [60, 60.05], noise=3.0))
    ch = got["panels"][0]["changes"][0]
    assert ch["lo"] < 0 < ch["hi"] and ch["clear"] is False


def test_a_thin_cell_has_no_figure_and_no_change():
    # Sheet 1 had 2 games in the middle week: it reads nothing there, and
    # the changes into and out of it say nothing. Other sheets are unaffected.
    specs = [s for s in season(WEEKS[:3], [0, 5, -5], [60, 55, 57], games=10)
             if not (s["week"] == WEEKS[1] and s["sheet"] == 1)]
    for slot in (0, 1):
        specs.append({"week": WEEKS[1], "slot": slot, "sheet": 1, "vals": [55.0] * 4})
    got = weekly(specs)
    s1, s2 = got["panels"][1], got["panels"][2]
    mid = s1["cells"][1]
    assert (mid["games"], mid["rocks"]) == (2, 8)
    assert mid["level"] is None and mid["lo"] is None and mid["hi"] is None
    assert mid["median"] == pytest.approx(55)   # still reported
    for ch in s1["changes"]:
        assert ch["diff"] is None and ch["lo"] is None and ch["hi"] is None and ch["clear"] is False
    assert s1["cells"][0]["level"] is not None and s1["cells"][2]["level"] is not None
    assert all(ch["diff"] is not None for ch in s2["changes"])
    # All sheets together are not thin.
    assert got["panels"][0]["cells"][1]["level"] is not None


def test_a_cell_with_enough_games_but_too_few_rocks_has_no_figure():
    specs = [{"week": WEEKS[0], "slot": 0, "sheet": 1, "vals": [60.0]} for _ in range(4)]
    specs += season(WEEKS[1:2], [0], [60])
    got = weekly(specs)
    c = got["panels"][0]["cells"][0]
    assert (c["games"], c["rocks"], c["level"]) == (4, 4, None)


def test_the_same_draw_count_needs_three_rocks_each():
    # Slot 0: 4 rocks in each week, curls less. Slot 1: 3 rocks and then 2, so
    # not counted. Slot 2: exactly 3 and 3, curls more. Slot 3: ties.
    def game(week, slot, vals, sheet=1):
        return {"week": week, "slot": slot, "sheet": sheet, "vals": vals}
    specs = []
    for w, (a, _, c) in zip(WEEKS[:2], [(60, 60, 50), (58, 60, 52)]):
        for k in range(4):
            specs.append(game(w, 0, [a] * 4, sheet=1 + k))
            specs.append(game(w, 3, [57.0] * 4, sheet=1 + k))
        specs.append(game(w, 2, [c] * 3, sheet=2))
    specs.append(game(WEEKS[0], 1, [60.0] * 3, sheet=3))
    specs.append(game(WEEKS[1], 1, [60.0] * 2, sheet=3))
    ch = weekly(specs)["panels"][0]["changes"][0]
    assert (ch["lower"], ch["higher"], ch["of"]) == (1, 1, 3)


def test_the_sheet_panel_counts_draws_on_that_sheet():
    def game(week, slot, vals, sheet):
        return {"week": week, "slot": slot, "sheet": sheet, "vals": vals}
    specs = []
    for w, (x, y) in zip(WEEKS[:2], [(60, 60), (55, 62)]):
        for k in range(3):
            specs.append(game(w, 0, [x] * 4, 1))
            specs.append(game(w, 0, [y] * 4, 2))
    got = weekly(specs)
    c1 = got["panels"][1]["changes"][0]
    c2 = got["panels"][2]["changes"][0]
    assert (c1["lower"], c1["higher"], c1["of"]) == (1, 0, 1)
    assert (c2["lower"], c2["higher"], c2["of"]) == (0, 1, 1)


def test_the_current_week_is_so_far():
    got = weekly(season(WEEKS[:3], [0, 5, -5], [60, 55, 57]), today=WEEKS[2])
    assert [w["soFar"] for w in got["weeks"]] == [False, False, True]
    assert [c["soFar"] for c in got["panels"][0]["cells"]] == [False, False, True]
    assert [c["soFar"] for c in got["panels"][0]["changes"]] == [False, True]
    # The summary is the newest week that is not so far, against the one before.
    assert (got["summary"]["from"], got["summary"]["to"]) == (WEEKS[0], WEEKS[1])
    # A week after the season is not.
    done = weekly(season(WEEKS[:3], [0, 5, -5], [60, 55, 57]), today=WEEKS[3])
    assert not any(w["soFar"] for w in done["weeks"])
    assert (done["summary"]["from"], done["summary"]["to"]) == (WEEKS[1], WEEKS[2])


def test_a_past_week_still_processing_is_so_far_and_skipped_by_the_summary():
    specs = season(WEEKS[:3], [0, 5, -5], [60, 55, 57])
    specs.append({"week": WEEKS[2], "slot": 0, "sheet": 2, "vals": [], "pending": True})
    got = weekly(specs, today=WEEKS[3])
    assert [w["soFar"] for w in got["weeks"]] == [False, False, True]
    assert got["weeks"][2]["pending"] == 1
    assert (got["summary"]["from"], got["summary"]["to"]) == (WEEKS[0], WEEKS[1])
    # The week before the processing one has none pending.
    assert got["weeks"][1]["pending"] == 0
    assert got["panels"][0]["changes"][1]["soFar"] is True


def test_a_week_with_no_games_is_spanned():
    # Weeks Nov 1 and Nov 15, none in between: one change, between those.
    got = weekly(season([WEEKS[1], WEEKS[3]], [0, 5, -5], [60, 55]))
    assert [w["week"] for w in got["weeks"]] == [WEEKS[1], WEEKS[3]]
    (ch,) = got["panels"][0]["changes"]
    assert (ch["from"], ch["to"]) == (WEEKS[1], WEEKS[3])
    assert ch["diff"] == pytest.approx(-5, abs=0.5)
    assert (got["summary"]["from"], got["summary"]["to"]) == (WEEKS[1], WEEKS[3])


def test_a_game_with_no_sheet_counts_only_for_all_sheets():
    specs = season(WEEKS[:2], [0], [60, 55], games=5)   # 5 games, sheets 1-5, per week
    specs.append({"week": WEEKS[0], "slot": 0, "sheet": None, "vals": [60.0] * 4})
    got = weekly(specs)
    allcell = got["panels"][0]["cells"][0]
    assert (allcell["games"], allcell["rocks"]) == (6, 24)
    assert sum(p["cells"][0]["games"] for p in got["panels"][1:]) == 5
    assert sum(p["cells"][0]["rocks"] for p in got["panels"][1:]) == 20
    assert [p["sheet"] for p in got["panels"]] == [None, 1, 2, 3, 4, 5]


def test_one_week_has_no_change_and_no_summary():
    got = weekly(season(WEEKS[:1], [0, 5, -5], [60]))
    assert [w["week"] for w in got["weeks"]] == [WEEKS[0]]
    assert got["panels"][0]["changes"] == [] and got["summary"] is None
    assert got["panels"][0]["cells"][0]["level"] == pytest.approx(60, abs=0.5)
    assert all(d["changes"] == [] for d in got["nights"])


def test_no_games_at_all_does_not_crash():
    got = weekly([])
    assert got["weeks"] == [] and got["summary"] is None and got["leftOut"] == 0
    assert [p["sheet"] for p in got["panels"]] == [None, 1, 2, 3, 4, 5]


def test_the_only_complete_week_has_no_summary():
    got = weekly(season(WEEKS[:2], [0], [60, 55]), today=WEEKS[1])
    assert got["summary"] is None
    assert len(got["panels"][0]["changes"]) == 1


def test_nights_are_the_newest_three_pairs_with_eight_rocks_a_slot():
    slots = [{"league": "L", "format": "fours", "day": "Tue", "name": "Tue 7"},
             {"league": "L", "format": "fours", "day": "Tue", "name": "Tue 9"},
             {"league": "L", "format": "fours", "day": "Sat", "name": "Sat 6"},
             {"league": "L", "format": "fours", "day": "Mon", "name": "Mon thin"}]
    weeks = ["2026-10-04", "2026-10-11", "2026-10-18", "2026-10-25", "2026-11-01"]
    # Tue 7 drops 2, 2, 2, 2 in; Tue 9 rises 6 in the last pair only; Sat
    # has 7 rocks in the last week, so no figure there; Mon never has 8.
    specs = []
    for w, week in enumerate(weeks):
        specs.append({"week": week, "slot": 0, "sheet": 1, "vals": [60.0 - 2 * w] * 8})
        specs.append({"week": week, "slot": 1, "sheet": 2, "vals": [50.0 + (6 if w == 4 else 0)] * 8})
        specs.append({"week": week, "slot": 2, "sheet": 3, "vals": [55.0] * (7 if w == 4 else 8)})
        specs.append({"week": week, "slot": 3, "sheet": 4, "vals": [40.0] * 7})
    got = weekly(specs, slots=slots)
    days = [d["day"] for d in got["nights"]]
    assert days == ["Mon", "Tue", "Sat"]   # Sunday first; only days that have slots
    by = {d["day"]: d["changes"] for d in got["nights"]}
    for ch in by.values():
        assert [(c["from"], c["to"]) for c in ch] == [(weeks[1], weeks[2]), (weeks[2], weeks[3]), (weeks[3], weeks[4])]
    assert [c["of"] for c in by["Mon"]] == [0, 0, 0] and by["Mon"][0]["median"] is None
    # Tuesday's two draws: -2 and 0, then -2 and 0, then -2 and +6.
    assert [c["median"] for c in by["Tue"]] == pytest.approx([-1, -1, 2])
    assert [(c["lower"], c["of"]) for c in by["Tue"]] == [(1, 2), (1, 2), (1, 2)]
    # Saturday: flat, then the last week is too thin.
    assert [(c["lower"], c["of"]) for c in by["Sat"]] == [(0, 1), (0, 1), (0, 0)]
    assert by["Sat"][2]["median"] is None


def test_each_week_says_its_input():
    specs = []
    for week, inputs in zip(WEEKS, [["youtube"] * 2, ["youtube", "cameras"], ["cameras"] * 2, ["cameras", "youtube"]]):
        for k, inp in enumerate(inputs):
            specs.append({"week": week, "slot": 0, "sheet": 1 + k, "vals": [60.0] * 4, "input": inp})
    # Pending games say nothing: a pending youtube copy does not make the week mixed.
    specs.append({"week": WEEKS[2], "slot": 0, "sheet": 5, "vals": [], "pending": True})
    got = weekly(specs)
    assert [w["input"] for w in got["weeks"]] == ["youtube", "mixed", "cameras", "mixed"]
    assert got["weeks"][1]["inputs"] == {"youtube": 1, "cameras": 1}
    assert got["weeks"][2]["inputs"] == {"youtube": 0, "cameras": 2}
    assert [w["games"] for w in got["weeks"]] == [2, 2, 3, 2]


def test_a_week_counts_its_versions():
    specs = [{"week": WEEKS[0], "slot": 0, "sheet": 1, "vals": [60.0] * 4, "version": v}
             for v in ("2026.11.10.1", "2026.11.10.1", "2026.11.04.1")]
    got = weekly(specs)
    assert got["weeks"][0]["versions"] == {"2026.11.10.1": 2, "2026.11.04.1": 1}


def test_the_tail_reading_leaves_out_rocks_without_one():
    specs = season(WEEKS[:2], [0], [60, 55], games=6, rocks=4)
    for s in specs[:3]:
        s["notail"] = 2
    curl = weekly(specs, "curl_m")
    tail = weekly(specs, "tail_m")
    assert curl["panels"][0]["cells"][0]["rocks"] == 24
    assert tail["panels"][0]["cells"][0]["rocks"] == 18
    # tail_m is half curl_m in these payloads.
    assert tail["panels"][0]["cells"][1]["median"] == pytest.approx(curl["panels"][0]["cells"][1]["median"] / 2, abs=0.01)


def test_a_cell_reports_its_median_rocks_games_and_mean_turns():
    specs = [{"week": WEEKS[0], "slot": 0, "sheet": 1, "vals": [50.0, 60.0, 70.0, 80.0], "turns": t}
             for t in (3.0, 5.0, 4.0)]
    got = weekly(specs)
    c = got["panels"][0]["cells"][0]
    assert c["median"] == pytest.approx(65.0, abs=1e-3)
    assert (c["rocks"], c["games"]) == (12, 3)
    assert c["turns"] == pytest.approx(4.0)


def test_a_cell_with_no_turns_read_has_none():
    specs = [{"week": WEEKS[0], "slot": 0, "sheet": 1, "vals": [60.0] * 4} for _ in range(3)]
    p = payload(specs)
    p["rocks"]["turns"] = [None] * len(p["rocks"]["turns"])
    got = run_js(f"out(weekly({json.dumps(p)}, 'curl_m'));")
    assert got["panels"][0]["cells"][0]["turns"] is None


def test_left_out_is_passed_through():
    assert weekly(season(WEEKS[:1], [0], [60]), left_out=12)["leftOut"] == 12


def test_the_range_brackets_the_level():
    got = weekly(season(WEEKS[:3], [0, 5, -5], [60, 55, 57]))
    for panel in got["panels"]:
        for c in panel["cells"]:
            assert c["lo"] <= c["level"] <= c["hi"]


def test_a_summary_across_a_gap_carries_the_earlier_week():
    # The break: weeks Dec 13 and Jan 10, nothing between. The page names the
    # week the change is against, so the summary must say which it was.
    got = weekly(season(["2026-12-13", "2027-01-10"], [0, 5, -5], [60, 55]), today="2027-02-07")
    s = got["summary"]
    assert (s["from"], s["to"]) == ("2026-12-13", "2027-01-10")
    assert s["diff"] == pytest.approx(-5, abs=0.5)


def test_the_summary_counts_the_draws_that_rose_and_says_when_a_week_is_so_far():
    # Slots 0 and 1 rise, slot 2 falls: higher in 2 of 3 draws.
    def games(week, levels):
        return [{"week": week, "slot": sl, "sheet": 1 + k % 5, "vals": [lv] * 4}
                for sl, lv in enumerate(levels) for k in range(5)]
    specs = games(WEEKS[0], [60, 50, 40]) + games(WEEKS[1], [64, 54, 38])
    s = weekly(specs, today=WEEKS[3])["summary"]
    assert (s["higher"], s["lower"], s["of"]) == (2, 1, 3)
    assert s["diff"] > 0 and s["soFar"] is False
    # The earlier week still has a game processing: the summary says so.
    specs.append({"week": WEEKS[0], "slot": 0, "sheet": 2, "vals": [], "pending": True})
    got = weekly(specs, today=WEEKS[3])
    assert got["weeks"][0]["soFar"] is True and got["weeks"][1]["soFar"] is False
    assert got["summary"]["soFar"] is True
    assert (got["summary"]["from"], got["summary"]["to"]) == (WEEKS[0], WEEKS[1])


def test_each_cell_counts_its_own_versions_and_inputs():
    # One week: sheet 1 read from YouTube on one version, sheet 2 from the
    # cameras on another; sheet 3 has a game of each. All sheets is the sum.
    def game(sheet, version, inp):
        return {"week": WEEKS[0], "slot": 0, "sheet": sheet, "vals": [60.0] * 4, "version": version, "input": inp}
    specs = [game(1, "2026.11.04.1", "youtube"), game(1, "2026.11.04.1", "youtube"),
             game(2, "2026.11.10.1", "cameras"),
             game(3, "2026.11.04.1", "youtube"), game(3, "2026.11.10.1", "cameras")]
    got = weekly(specs)
    cell = lambda i: got["panels"][i]["cells"][0]
    assert cell(0)["versions"] == {"2026.11.04.1": 3, "2026.11.10.1": 2}
    assert cell(0)["inputs"] == {"youtube": 3, "cameras": 2}
    assert (cell(1)["versions"], cell(1)["inputs"]) == ({"2026.11.04.1": 2}, {"youtube": 2, "cameras": 0})
    assert (cell(2)["versions"], cell(2)["inputs"]) == ({"2026.11.10.1": 1}, {"youtube": 0, "cameras": 1})
    assert (cell(3)["versions"], cell(3)["inputs"]) == (
        {"2026.11.04.1": 1, "2026.11.10.1": 1}, {"youtube": 1, "cameras": 1})
    assert cell(4)["versions"] == {} and cell(4)["inputs"] == {"youtube": 0, "cameras": 0}
    # The week's own counts are still the whole week's.
    assert got["weeks"][0]["inputs"] == {"youtube": 3, "cameras": 2}


def test_every_game_pending_has_no_summary_and_every_week_so_far():
    # Right after a deploy or a version bump: games, but no rocks read yet.
    specs = [{"week": week, "slot": 0, "sheet": 1 + k, "vals": [], "pending": True}
             for week in WEEKS[:3] for k in range(2)]
    got = weekly(specs, today=WEEKS[3])
    assert got["summary"] is None
    assert [w["soFar"] for w in got["weeks"]] == [True, True, True]
    assert [w["pending"] for w in got["weeks"]] == [2, 2, 2]
    assert [w["games"] for w in got["weeks"]] == [2, 2, 2]
    assert all(c["level"] is None and c["rocks"] == 0 for p in got["panels"] for c in p["cells"])
