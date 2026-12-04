"""One rock's three lines on My shots (frontend/core/rocklines.mjs and the row
data it reads from line.mjs, delivery.mjs and myshots.mjs), in node.
Spec: docs/superpowers/specs/2026-12-04-rock-lines-design.md."""

import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[1] / "frontend/core"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node is not installed")

IN = 0.0254


def js(expr: str):
    script = "".join(f"const {k} = await import({(CORE / f).as_uri()!r});\n" for k, f in
                     (("L", "line.mjs"), ("D", "delivery.mjs"), ("M", "myshots.mjs"))) + (
        f"const R = await import({(CORE / 'rocklines.mjs').as_uri()!r}).catch(() => ({{}}));\n"
        f"console.log(JSON.stringify({{v: {expr}}}));")
    proc = subprocess.run([node, "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1]).get("v", "<undefined>")


DOC = {"schema_version": 10}
TEE_Y = 34.747


def shot(*, se=0.1627, slide_shown=True, curl="right", hack="left", path=True):
    """A schema-10 rock thrown from the left hack at a broom 0.3 m right of
    centre, its line read as a stored timeline has it (slide 0.5881 m right
    of the broom, release 0.4798, final 0.3261)."""
    bx = 0.3
    delivery = [[0.1 * i, 38.0 - 0.5 * i, -0.152 + 0.004 * i] for i in range(20)] if path else []
    s = {"color": "red", "number": 1, "hack": {"side": hack}, "target_broom": {"x": bx, "y": 0.0},
         "line": {"curl": curl, "delivery": delivery, "release": [1.5, 32.52, -0.10],
                  "slide": {"at_broom": {"x": bx + 0.5881, "miss_m": 0.5881}, "shown": slide_shown},
                  "release_line": {"at_broom": {"x": bx + 0.4798, "miss_m": 0.4798}, "shown": True},
                  "set": {"m": -0.1083, "shown": False, **({"se_m": se} if se is not None else {})},
                  "at_broom": {"x": bx + 0.3261, "miss_m": 0.3261}, "at_hog": {"x": 0.0564}}}
    return s


S = json.dumps(shot())
D_ = json.dumps(DOC)


def test_set_se_m_is_passed_through():
    assert js(f"L.lineNumbers({S}, {D_}).set_se_m") == pytest.approx(0.1627)
    assert js(f"L.lineNumbers({json.dumps(shot(se=None))}, {D_}).set_se_m") is None


def test_broom_words_match_the_row():
    assert js("L.broomWords(-0.7, 'right')") == "2 ft 4 in wide"
    assert js("L.broomWords(0.04, 'right')") == "On the broom"


def test_aim_lines_end_at_their_misses():
    got = js(f"D.aimLines({S}, {D_})")
    n = js(f"L.lineNumbers({S}, {D_})")
    assert got["broomYp"] == pytest.approx(TEE_Y)
    for k, m in (("slide", "slide_m"), ("release", "release_m"), ("final", "miss_m")):
        assert got[k]["to"]["dx"] == pytest.approx(n[m])
        assert got[k]["to"]["yp"] == pytest.approx(got["broomYp"])
    assert got["slide"]["from"]["yp"] == pytest.approx(-2.7435)
    assert got["release"]["from"]["yp"] == pytest.approx(TEE_Y - 32.52)
    assert got["final"]["from"]["yp"] == pytest.approx(6.401)
    # Each start is off the rock's own hack-to-broom line, as aimFrame measures the path.
    path = js(f"D.aimFrame({S}, {D_})")
    assert got["release"]["from"]["dx"] == pytest.approx(path["release"]["dx"])


def test_a_line_not_shown_is_null_and_no_path_starts_on_the_aim_line():
    got = js(f"D.aimLines({json.dumps(shot(slide_shown=False, path=False))}, {D_})")
    assert got["slide"] is None
    assert got["final"]["from"]["dx"] is not None
    nopath = js(f"D.aimLines({json.dumps(shot(path=False))}, {D_})")
    assert nopath["slide"]["from"] == {"yp": pytest.approx(-2.7435), "dx": 0}


def test_aim_lines_need_a_broom_and_a_hack():
    s = shot()
    del s["target_broom"]
    assert js(f"D.aimLines({json.dumps(s)}, {D_})") is None
    s = shot()
    del s["hack"]
    s["line"].pop("start", None)
    assert js(f"D.aimLines({json.dumps(s)}, {D_})") is None


def test_player_rocks_carry_the_lines():
    """A rock's row carries aimLines' answer for it; one with no line, null."""
    fx = json.loads((Path(__file__).resolve().parent / "fixtures/report/dimmit_grant.json").read_text())
    doc = {**fx["doc"], "schema_version": 10}
    first = next(x for x in doc["games"][0]["ends"][0]["shots"] if x["color"] == "red" and x["thrower_slot"] == 4)
    first.update({k: v for k, v in shot().items() if k in ("hack", "target_broom", "line")})
    play = {"source_id": "s_x", "color": "red", "slot": 4, "teams": {}, "played_at": "2026-11-29"}
    got = js(f"M.playerRocks({json.dumps(play)}, {json.dumps(doc)}).rows.map(r => r.lines === undefined ? 'missing' : r.lines && r.lines.broomYp)")
    assert got[0] == pytest.approx(TEE_Y)
    assert "missing" not in got


def row(key, turn, *, sl, rl, fi, split=14.0, se=0.0889, shown=True, hack="left", group="Draw", lines=True):
    """A My shots row as playerRocks makes it, in metres + right."""
    name = "out-turn" if turn == hack else "in-turn"
    ln = ({"broomYp": TEE_Y,
           "slide": {"from": {"yp": -2.7435, "dx": 0.01}, "to": {"yp": TEE_Y, "dx": sl}},
           "release": {"from": {"yp": 2.2, "dx": 0.02}, "to": {"yp": TEE_Y, "dx": rl}},
           "final": {"from": {"yp": 6.401, "dx": 0.03}, "to": {"yp": TEE_Y, "dx": fi}}} if lines else None)
    return {"key": key, "sourceId": "s_x", "group": group, "turn": turn, "turnName": name,
            "playedAt": "2026-11-29", "end": 2, "number": 13, "game": "11-29 v Hartung",
            "typeName": "Draw", "href": "/g/x/#e=2&s=13",
            "path": {"pts": [{"t": 0, "yp": -3.0, "dx": 0.0}, {"t": 1, "yp": 6.0, "dx": 0.05}],
                     "start": None, "release": {"yp": 2.2, "dx": 0.02}},
            "lines": ln, "figures": [],
            "nums": {"slide_m": sl, "release_m": rl, "miss_m": fi, "split_s": split, "turn": turn,
                     "set_shown": shown, "set_se_m": se, "on_broom": abs(fi) <= 2 * IN,
                     "split_estimated": False, "hack": hack}}


def test_framed_flips_all_three_lines():
    rows = [row("a", "right", sl=-0.3, rl=-0.2, fi=-0.1), row("b", "right", sl=-0.4, rl=-0.3, fi=-0.2),
            row("c", "left", sl=0.5, rl=0.4, fi=0.1, hack="right")]
    g = js(f"M.shotGroups({json.dumps(rows)}).find(g => g.id === 'Draw-in-turn')")
    m = next(r for r in g["drawn"] if r.get("mirrored"))
    raw = next(r for r in g["rows"] if r["key"] == m["key"])
    assert m["nums"]["slide_m"] == -raw["nums"]["slide_m"]
    assert m["nums"]["release_m"] == -raw["nums"]["release_m"]
    assert m["nums"]["miss_m"] == -raw["nums"]["miss_m"]
    for k in ("slide", "release", "final"):
        for end in ("from", "to"):
            assert m["lines"][k][end]["dx"] == -raw["lines"][k][end]["dx"]
            assert m["lines"][k][end]["yp"] == raw["lines"][k][end]["yp"]
