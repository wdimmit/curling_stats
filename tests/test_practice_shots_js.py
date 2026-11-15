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


def test_a_throw_from_before_the_slide_lines():
    old = {"id": "o", "curl": "right", "hand": "right", "split_s": 14.0,
           "line": {"miss_m": 0.05, "side": "wide"}}
    s = js(f"P.groupSummary({json.dumps([old, throw(6, 3)])})")
    assert (s["count"], s["noSlide"]) == (2, 1)
    assert js("P.summaryWords(P.groupSummary([]), 'turn').slide") == "–"
