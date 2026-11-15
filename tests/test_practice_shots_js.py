"""The Practice shots report's groups, summaries and words (frontend/core/practiceshots.mjs), in node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / "frontend/core/practiceshots.mjs"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node is not installed")

IN = 0.0254
SLIDE = [9, 4, 12, 6, -2, 8, 15, 5, 3, 10, 6, -5, 11, 6, 2, 8]
RELEASE = [5, -1, 6, 3, -4, 2, 8, 4, 1, 4, 3, -6, 7, 2, -2, 5]


def js(expr: str):
    script = (f"const P = await import({MODULE.as_uri()!r});\n"
              f"console.log(JSON.stringify({expr}));")
    proc = subprocess.run([node, "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def aim(v):
    return {"at_broom": {"x": 0.0, "miss_m": abs(v) * IN}, "shown": True,
            "side": "wide" if v > 0 else "narrow", "fit": {"n": 30, "n_eff": 9.0}}


def throw(slide, release, curl="right", hand="right", split=13.8, rpm=8.0):
    return {"id": "t", "curl": curl, "hand": hand, "split_s": split, "spin": {"rpm": rpm},
            "line": {"slide": aim(slide), "release_line": aim(release),
                     "set": {"m": (release - slide) * IN, "shown": True}}}


def test_turn_groups():
    ts = [throw(1, 1), throw(1, 1, curl="right", hand="left"), {**throw(1, 1), "curl": None},
          {"id": "x", "curl": None, "hand": "right", "line": None}]
    got = js(f"P.turnGroups({json.dumps(ts)}).map(g => [g.id, g.label, g.sides, g.throws.length])")
    assert got == [["in-turn", "In-turn", "turn", 1], ["out-turn", "Out-turn", "turn", 1],
                   ["unknown", "Turn not known", "hand", 2]]


def test_across_at_the_broom():
    assert js(f"P.acrossAt({json.dumps(aim(6))})") == pytest.approx(6 * IN)
    assert js(f"P.acrossAt({json.dumps(aim(-6))})") == pytest.approx(-6 * IN)
    assert js(f"P.acrossAt({json.dumps({**aim(6), 'shown': False})})") is None
    assert js("P.acrossAt({at_broom: {miss_m: -0.1}, side: null, shown: true})") == -0.1


def test_a_groups_summary_in_words():
    ts = [throw(s, r, split=round(13.5 + i * 0.05, 2), rpm=7 + i % 3)
          for i, (s, r) in enumerate(zip(SLIDE, RELEASE))]
    words = js(f"P.summaryWords(P.groupSummary({json.dumps(ts)}), 'turn')")
    assert words == {"count": "16 throws", "weight": "13.9 s (13.5–14.3)", "slide": '6" wide',
                     "release": '3" wide', "set": '−4"', "rotation": "8 rpm"}
    sp = js(f"P.groupSummary({json.dumps(ts)}).slide")
    assert js(f"P.halfWords({json.dumps(sp)}, 'turn')") == 'half 4"–9" wide'


def test_half_words_across_the_broom():
    assert js(f"P.halfWords({{median: 0, lo: {-3 * IN}, hi: {5 * IN}}}, 'turn')") == 'half 3" narrow to 5" wide'
    assert js(f"P.halfWords({{median: 0, lo: {-1 * IN}, hi: {5 * IN}}}, 'turn')") == 'half the broom to 5" wide'
    assert js(f"P.halfWords({{median: 0, lo: {2.5 * IN}, hi: {6 * IN}}}, 'hand')") == 'half 3"–6" right'


def test_half_words_when_both_ends_read_the_same():
    # a one-throw panel: lo == hi, one figure rather than '4"–4"'
    assert js(f"P.halfWords({{median: 0, lo: {4 * IN}, hi: {4 * IN}}}, 'hand')") == 'half 4" right'
    assert js(f"P.halfWords({{median: 0, lo: {-4 * IN}, hi: {-4.2 * IN}}}, 'turn')") == 'half 4" narrow'
    assert js(f"P.halfWords({{median: 0, lo: {4 * IN}, hi: {4.4 * IN}}}, 'turn')") == 'half 4" wide'
    assert js(f"P.halfWords({{median: 0, lo: {4 * IN}, hi: {5 * IN}}}, 'turn')") == 'half 4"–5" wide'
    assert js(f"P.halfWords({{median: 0, lo: 0, hi: 0}}, 'turn')") == "half on the broom"


def test_sessions_that_share_a_day_need_the_time():
    def at(day, hour):
        return f"new Date(2026, 10, {day}, {hour}, 5).toISOString()"
    same = f"[{{id: 'a', started_at: {at(14, 9)}}}, {{id: 'b', started_at: {at(14, 18)}}}, {{id: 'c', started_at: {at(12, 9)}}}]"
    assert js(f"P.sessionsNeedingTime({same})") == ["a", "b"]
    apart = f"[{{id: 'a', started_at: {at(14, 9)}}}, {{id: 'b', started_at: {at(13, 18)}}}]"
    assert js(f"P.sessionsNeedingTime({apart})") == []
    assert js("P.sessionsNeedingTime([])") == []


def test_a_throw_from_before_the_slide_lines():
    old = {"id": "o", "curl": "right", "hand": "right", "split_s": 14.0,
           "line": {"miss_m": 0.05, "side": "wide"}}
    s = js(f"P.groupSummary({json.dumps([old, throw(6, 3)])})")
    assert (s["count"], s["noSlide"]) == (2, 1)
    assert js("P.summaryWords(P.groupSummary([]), 'turn').slide") == "–"


K = 72 / (18 * IN)


def panel(ts, kind):
    return js(f"P.spreadPanel({json.dumps(ts)}, {kind!r})")


def test_slide_lines_from_the_hack_to_their_miss_at_the_broom():
    g = panel([throw(0, 0), throw(6, 3), throw(24, 3)], "slide")
    straight, wide, far = g["lines"]
    assert (straight["x1"], straight["y1"], straight["x2"], straight["y2"]) == (78, 420, 78, 30)
    assert wide["x2"] == pytest.approx(78 + 6 * IN * K, abs=0.1)
    assert (far["x2"], far["clipped"]) == (150, True)
    assert g["median"]["x2"] == pytest.approx(wide["x2"], abs=0.1)


def test_a_release_line_starts_on_its_slide_line_at_the_release():
    t = throw(6, 3)
    t["broom"] = {"x": 0.0, "y": 0.0}
    t["line"]["release"] = [1.0, 34.747 - 6.401 + 2.0, 0.0]
    f = (38.405 - (34.747 - 6.401 + 2.0)) / 38.405
    g = panel([t], "release")
    (line,), (lead,) = g["lines"], g["leads"]
    assert line["x1"] == pytest.approx(78 + 6 * IN * K * f, abs=0.1)
    assert line["y1"] == pytest.approx(420 - f * 390, abs=0.1)
    assert line["x2"] == pytest.approx(78 + 3 * IN * K, abs=0.1)
    assert (lead["x2"], lead["y2"]) == (line["x1"], line["y1"])


def test_throws_with_no_line_of_that_kind_are_counted_not_drawn():
    no_slide = throw(6, 3)
    del no_slide["line"]["slide"]
    ts = [no_slide, {"id": "n", "curl": None, "hand": "right", "line": None}, throw(2, 1)]
    assert (len(panel(ts, "slide")["lines"]), panel(ts, "slide")["missing"]) == (1, 2)
    rel = panel(ts, "release")
    assert (len(rel["lines"]), rel["missing"], len(rel["leads"])) == (2, 1, 1)


def test_the_stretch_says_how_much_across_is_widened():
    assert panel([throw(1, 1)], "slide")["stretch"] == round(K / (390 / 38.405))


def test_line_keys_are_unique_across_sessions_that_share_a_throw_id():
    a, b = throw(6, 3), throw(2, 1)
    a["session_id"], b["session_id"] = "s1", "s2"
    for kind in ("slide", "release"):
        g = panel([a, b], kind)
        assert len({line["key"] for line in g["lines"]}) == 2
    g = panel([a, b], "release")
    assert len({lead["key"] for lead in g["leads"]}) == 2
    assert [lead["key"] for lead in g["leads"]] == [line["key"] for line in g["lines"]]
