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


# ---------- Task 2: words, spread, stepping, hash ----------

ROW_SHOWN = row("s.2.13", "right", sl=-1.372, rl=-0.711, fi=-0.279, shown=True)
ROW_UNSHOWN = row("s.2.14", "right", sl=-14 * IN, rl=-9 * IN, fi=-4 * IN, shown=False)


def text(w):
    return "".join(s["text"] for s in w["sentence"])


def test_words_for_a_shown_set():
    w = js(f"R.rockWords({json.dumps(ROW_SHOWN)})")
    assert w["title"] == "End 2 · Rock 13"
    assert w["sub"] == "11-29 v Hartung · Draw, in-turn"
    assert text(w) == (
        "The slide was aimed 4 ft 6 in wide. Your release moved it 2 ft 2 in narrower (± 7 in), "
        "closer to the broom, to 2 ft 4 in wide. Past the hog it read 11 in wide: the early curl moved it 1 ft 5 in narrower.")
    assert [(s["text"], s["line"]) for s in w["sentence"] if s.get("line")] == [
        ("4 ft 6 in wide", "slide"), ("2 ft 4 in wide", "release"), ("11 in wide", "final")]
    assert [(t["key"], t["label"], t["value"], t["sub"]) for t in w["three"]] == [
        ("slide", "Slide", "4 ft 6 in wide", "where you aimed"),
        ("release", "Release", "2 ft 4 in wide", "hand 2 ft 2 in narrower ± 7 in"),
        ("final", "Final", "11 in wide", "curl 1 ft 5 in narrower")]
    assert [(s["key"], s["label"], s["words"]) for s in w["steps"]] == [
        ("slide", "Slide", "aimed 4 ft 6 in wide"), ("release", "Set", "hand: 2 ft 2 in narrower ± 7 in"),
        ("final", "After release", "curl: 1 ft 5 in narrower")]
    assert w["faintSet"] is False


def test_words_for_a_set_not_shown():
    w = js(f"R.rockWords({json.dumps(ROW_UNSHOWN)})")
    assert text(w) == (
        "The slide was aimed 1 ft 2 in wide. The release read 9 in wide, too close to the slide's to tell apart "
        "(the cameras' error here is ± 7 in). Past the hog it read 4 in wide: the early curl moved it 5 in narrower.")
    assert w["three"][1]["sub"] == "within ± 7 in of the slide"
    assert w["steps"][1]["words"] == "hand: within ± 7 in, can't tell"
    assert w["faintSet"] is True


def test_further_from_the_broom():
    w = js(f"R.rockWords({json.dumps(row('k', 'right', sl=-4 * IN, rl=-12 * IN, fi=-6 * IN))})")
    assert "Your release moved it 8 in wider (± 7 in), further from the broom, to 1 ft wide. " in text(w)


def test_the_amounts_add_up_from_the_shown_figures():
    rnd = random.Random(4)
    rows = [row(f"k{i}", rnd.choice(["right", "left"]), sl=rnd.uniform(-1.5, 1.5), rl=rnd.uniform(-1, 1),
                fi=rnd.uniform(-0.6, 0.6)) for i in range(50)]
    got = js(f"{json.dumps(rows)}.map(r => R.rockWords(r).amounts)")
    for a in got:
        assert a["sl"] + a["hand"] == a["rl"] and a["rl"] + a["curl"] == a["fi"]


def test_on_the_broom_counts_as_zero():
    w = js(f"R.rockWords({json.dumps(row('k', 'right', sl=0.04, rl=-6 * IN, fi=-3 * IN))})")
    assert w["amounts"]["sl"] == 0 and w["amounts"]["hand"] == -6
    assert text(w).startswith("The slide was aimed on the broom. Your release moved it 6 in wider (± 7 in), "
                              "further from the broom, to 6 in wide.")


def test_no_error_figure():
    shown = js(f"R.rockWords({json.dumps({**ROW_SHOWN, 'nums': {**ROW_SHOWN['nums'], 'set_se_m': None}})})")
    unshown = js(f"R.rockWords({json.dumps({**ROW_UNSHOWN, 'nums': {**ROW_UNSHOWN['nums'], 'set_se_m': None}})})")
    assert "Your release moved it 2 ft 2 in narrower, closer to the broom" in text(shown)
    assert "too close to the slide's to tell apart. Past the hog" in text(unshown)
    assert shown["three"][1]["sub"] == "hand 2 ft 2 in narrower"
    assert unshown["three"][1]["sub"] == "can't tell from the slide"
    assert shown["steps"][1]["words"] == "hand: 2 ft 2 in narrower"
    assert unshown["steps"][1]["words"] == "hand: can't tell"
    blob = json.dumps([shown, unshown])
    assert "NaN" not in blob and "±" not in blob and "null" not in text(shown) + text(unshown)


def test_a_teammates_words():
    w = js(f"R.rockWords({json.dumps(ROW_SHOWN)}, {{yours: false}})")
    assert "The release moved it 2 ft 2 in narrower" in text(w)
    assert w["three"][0]["sub"] == "where they aimed"


def test_words_survive_framing():
    rows = [row("a", "right", sl=-0.3, rl=-0.2, fi=-0.1), row("b", "right", sl=-0.4, rl=-0.3, fi=-0.2),
            row("c", "left", sl=0.5, rl=0.4, fi=0.1, hack="right")]
    got = js(f"(() => {{ const g = M.shotGroups({json.dumps(rows)}).find(g => g.id === 'Draw-in-turn');"
             f" const m = g.drawn.find(r => r.mirrored); const raw = g.rows.find(r => r.key === m.key);"
             f" return [R.rockWords(raw), R.rockWords(m)]; }})()")
    assert got[0] == got[1]


def test_drawable():
    assert js(f"R.drawable({json.dumps(ROW_SHOWN)})") is True
    no_release = {**ROW_SHOWN, "nums": {**ROW_SHOWN["nums"], "release_m": None}}
    assert js(f"R.drawable({json.dumps(no_release)})") is False
    assert js(f"R.drawable({json.dumps({**ROW_SHOWN, 'turn': None})})") is False
    assert js(f"R.drawable({json.dumps({**ROW_SHOWN, 'lines': None})})") is False


def test_group_noun():
    rows = [row("a", "right", sl=-0.3, rl=-0.2, fi=-0.1)]
    assert js(f"R.groupNoun(M.shotGroups({json.dumps(rows)})[0])") == "in-turn draws & guards"


def test_turn_spread():
    import statistics
    ins = [-10, -6, -3, 4, 8]
    rows = [row(f"k{i}", "right", sl=-0.3, rl=-0.2, fi=v * IN) for i, v in enumerate(ins)]
    got = js(f"R.turnSpread({json.dumps(rows)}, {json.dumps(rows[1])}, 'final', {{noun: 'in-turn draws & guards'}})")
    assert got["n"] == 5 and got["wider"] == 1
    assert got["median_m"] == pytest.approx(-3 * IN)
    assert got["sd_m"] == pytest.approx(statistics.stdev(ins) * IN)
    sd = round(statistics.stdev(ins))
    assert got["words"] == (f"Your final line on in-turn draws & guards sits 3 in wide in the middle, two-thirds "
                            f"within ± {sd} in. This rock's: 6 in wide. 1 of your 5 were wider.")
    two = js(f"R.turnSpread({json.dumps(rows[:2])}, {json.dumps(rows[0])}, 'slide', {{noun: 'x', yours: false}})")
    assert two["words"] == "Too few rocks with this line to show a spread."
    rel = js(f"R.turnSpread({json.dumps(rows)}, {json.dumps(rows[0])}, 'release', {{noun: 'x', yours: false}})")
    assert rel["words"].startswith("Their release line on x sits 8 in wide")


def test_step_key_wraps():
    assert js("R.stepKey(['a', 'b', 'c'], 'c', 1)") == "a"
    assert js("R.stepKey(['a', 'b', 'c'], 'a', -1)") == "c"
    assert js("R.stepKey(['a', 'b', 'c'], 'b', 1)") == "c"


def test_find_rock():
    rows = [ROW_SHOWN, {**ROW_UNSHOWN, "nums": {**ROW_UNSHOWN["nums"], "slide_m": None}}]
    groups = f"M.shotGroups({json.dumps(rows)})"
    assert js(f"R.findRock({groups}, 's.2.13')") == {"groupId": "Draw-in-turn", "key": "s.2.13"}
    assert js(f"R.findRock({groups}, 's.2.14')") is None
    assert js(f"R.findRock({groups}, 'gone')") is None


def test_hash_round_trip():
    assert js("R.rockHash('s_x.2.13')") == "#rock=s_x.2.13"
    assert js("R.rockFromHash(R.rockHash('s_x.2.13'))") == "s_x.2.13"
    assert js("R.rockFromHash('#e=1&s=2')") is None
    assert js("R.rockFromHash('')") is None


def test_side_swipe():
    assert js("[R.sideSwipe(-60, 10), R.sideSwipe(60, 10), R.sideSwipe(-60, 40), R.sideSwipe(-40, 0)]") == [1, -1, 0, 0]


# ---------- Task 3: geometry ----------

def finite(blob):
    s = json.dumps(blob)
    return "NaN" not in s and "Infinity" not in s


def test_ice_lines_end_on_the_broom_row():
    g = js(f"R.iceGeometry({json.dumps(ROW_SHOWN)})")
    cx = 358 / 2
    assert [l["key"] for l in g["lines"]] == ["slide", "release", "final"]
    scales = []
    for l, k in zip(g["lines"], ("slide", "release", "final")):
        assert l["y2"] == pytest.approx(g["broom"]["y"])
        scales.append((l["x2"] - cx) / ROW_SHOWN["lines"][k]["to"]["dx"])
    # one scale across, to the 0.1 px the shapes are rounded to
    for l, k in zip(g["lines"], ("slide", "release", "final")):
        assert l["x2"] == pytest.approx(cx + ROW_SHOWN["lines"][k]["to"]["dx"] * scales[0], abs=0.15)
    along = (286 - 50) / (TEE_Y + 3.8)
    assert g["stretch"] == round(scales[0] / along)
    assert g["broom"]["y"] == pytest.approx(50) and g["aim"]["x1"] == g["aim"]["x2"] == pytest.approx(cx)
    assert [r["label"] for r in g["rungs"]] == ["hack", "tee", "hog", "far hog"]
    assert g["caption"] == (f"From above, as you see it from the hack: hack at the foot, broom at the top. "
                            f"Across is stretched {g['stretch']}× so the lines show apart. Grey is the rock's tracked path.")


def test_ice_labels_never_touch():
    close = row("k", "right", sl=-0.10, rl=-0.105, fi=-0.11)
    g = js(f"R.iceGeometry({json.dumps(close)})")
    xs = sorted(l["x"] for l in g["labels"])
    assert [l["key"] for l in sorted(g["labels"], key=lambda l: l["x"])].count("broom") == 1
    assert all(b - a >= 46 - 1e-6 for a, b in zip(xs, xs[1:]))
    assert 24 <= xs[0] and xs[-1] <= 358 - 24


def test_ice_without_a_path():
    nopath = {**ROW_SHOWN, "path": None,
              "lines": {**ROW_SHOWN["lines"], "slide": {**ROW_SHOWN["lines"]["slide"],
                                                         "from": {"yp": -2.7435, "dx": 0}}}}
    g = js(f"R.iceGeometry({json.dumps(nopath)})")
    assert g["path"] is None and finite(g)
    assert g["lines"][0]["x1"] == pytest.approx(358 / 2)
    assert "Grey" not in g["caption"]


def test_ice_sides_follow_the_turn():
    assert js(f"R.iceGeometry({json.dumps(ROW_SHOWN)}).sides") == ["wide", "narrow"]
    left = row("k", "left", sl=0.3, rl=0.2, fi=0.1, hack="right")
    assert js(f"R.iceGeometry({json.dumps(left)}).sides") == ["narrow", "wide"]


def test_steps_bars_chain():
    g = js(f"R.stepsGeometry({json.dumps(ROW_SHOWN)})")
    b = g["bars"]
    assert [x["key"] for x in b] == ["slide", "release", "final"]
    assert [x["label"] for x in b] == ["Slide", "Set", "After release"]
    assert b[1]["words"] == "hand: 2 ft 2 in narrower ± 7 in"
    zero = next(t["x"] for t in g["ticks"] if t["label"] == "broom")
    sl, rl, fi = b[0]["end"], b[1]["end"], b[2]["end"]
    assert {b[0]["x1"], b[0]["x2"]} == {min(zero, sl), max(zero, sl)}
    assert {b[1]["x1"], b[1]["x2"]} == {min(sl, rl), max(sl, rl)}
    assert {b[2]["x1"], b[2]["x2"]} == {min(rl, fi), max(rl, fi)}
    assert sl < rl < fi < zero          # thrower's frame: wide is left on a right turn
    assert [x["faint"] for x in b] == [False, False, False]
    assert all(x["width"] == pytest.approx(max(3, x["x2"] - x["x1"])) for x in b)
    # the band spans the release figure ± 2 se
    px_per_m = (rl - sl) / (ROW_SHOWN["nums"]["release_m"] - ROW_SHOWN["nums"]["slide_m"])
    assert g["band"]["x2"] - g["band"]["x1"] == pytest.approx(4 * 0.0889 * px_per_m, rel=1e-3)
    assert (g["band"]["x1"] + g["band"]["x2"]) / 2 == pytest.approx(rl, abs=0.2)
    assert js(f"R.stepsGeometry({json.dumps(ROW_UNSHOWN)}).bars.map(b => b.faint)") == [False, True, False]
    nose = {**ROW_SHOWN, "nums": {**ROW_SHOWN["nums"], "set_se_m": None}}
    assert js(f"R.stepsGeometry({json.dumps(nose)}).band") is None


def scatter_rows():
    return [row(f"k{i}", "right", sl=s, rl=r, fi=f, split=sp) for i, (s, r, f, sp) in
            enumerate([(-0.3, -0.2, -0.1, 13.6), (0.2, 0.1, 0.05, 14.1), (-0.5, -0.3, 0.2, 14.4)])]


def test_scatter_by_key_and_place():
    rows = json.dumps(scatter_rows())
    g = js(f"(() => {{ const g = M.missScatter({rows}, 'right', undefined, 'slide_m');"
           f" return {{points: g.points, placed: {rows}.map(r => g.place(r.nums.slide_m, r.nums.split_s))}}; }})()")
    assert [(p["cx"], p["cy"]) for p in g["points"]] == [(q["x"], q["y"]) for q in g["placed"]]
    today = js(f"M.missScatter({rows}, 'right').points.map(p => p.cx)")
    assert today != [p["cx"] for p in g["points"]]       # slide, not the final line


def test_place_clamps():
    rows = json.dumps(scatter_rows())
    got = js(f"(() => {{ const g = M.missScatter({rows}, 'right'); return [g.plot, g.place(3.0, 14.0), g.place(-3.0, 14.0)]; }})()")
    plot, right, left = got
    assert right["x"] == pytest.approx(plot["x"] + plot["w"]) and right["clipped"] is True
    assert left["x"] == pytest.approx(plot["x"]) and left["clipped"] is True


def test_overlay_place():
    paths = [{"key": "a", "pts": [{"t": 0, "yp": -3.0, "dx": 0.0}, {"t": 1, "yp": 6.0, "dx": 0.05}]}]
    got = js(f"(() => {{ const g = D.deliveryOverlay({json.dumps(paths)}, 'right'); return [g.aim, g.place(0, -4.0), g.place(0, 8.05)]; }})()")
    aim, lo, hi = got
    assert (lo["x"], lo["y"]) == pytest.approx((aim["x1"], aim["y1"]))
    assert (hi["x"], hi["y"]) == pytest.approx((aim["x2"], aim["y2"]))


def test_line_glyph():
    g = js(f"R.lineGlyph({json.dumps(ROW_SHOWN)})")
    assert (g["w"], g["h"], g["c"]) == (46, 14, 23)
    xs = [d["x"] for d in g["dots"]]
    assert [d["key"] for d in g["dots"]] == ["slide", "release", "final"]
    assert xs[0] <= xs[1] <= xs[2] and all(4 <= x <= 42 for x in xs)
    assert g["x1"] == min(xs) and g["x2"] == max(xs)
    small = row("k", "right", sl=-4 * IN, rl=-2 * IN, fi=3 * IN)
    assert js(f"R.lineGlyph({json.dumps(small)}).dots.map(d => d.x)") == pytest.approx([23 - 2.2, 23 - 1.1, 23 + 1.65], abs=0.06)


# ---------- final review fixes ----------

def test_half_inches_round_the_way_the_words_do():
    r = row("k", "right", sl=-1.4859, rl=-0.71, fi=-0.279)          # 58.5 in: the words say 4 ft 11 in
    w = js(f"R.rockWords({json.dumps(r)})")
    assert w["amounts"]["sl"] == -59
    assert "aimed 4 ft 11 in wide. Your release moved it 2 ft 7 in narrower (± 7 in)" in text(w)
    assert js("L.signedInches(-0.0127 * 117)") == -59 and js("L.signedInches(0.0127 * 117)") == 59


def test_a_release_onto_the_broom():
    r = row("k", "right", sl=-6 * IN, rl=0.5 * IN, fi=3 * IN)
    assert "Your release moved it 6 in narrower (± 7 in), onto the broom. " in text(js(f"R.rockWords({json.dumps(r)})"))


def test_a_malformed_hash_is_no_rock():
    assert js("R.rockFromHash('#rock=%E0')") is None


CHAR_PX = 5.6        # rocklines.mjs's estimate of an 11.5 px label's width per character


def boxes(g):
    for b in g["bars"]:
        for t in (b["label"], b["words"]):
            wpx = len(t) * CHAR_PX
            lo = b["tx"] if b["anchor"] == "start" else b["tx"] - wpx
            yield t, lo, lo + wpx


@pytest.mark.parametrize("sl,rl,fi", [(-54, -28, -11), (-42, -20, -6), (-6, -36, -20), (20, -20, -10), (-60, 40, 12)])
def test_step_labels_stay_inside_the_picture(sl, rl, fi):
    r = row("k", "right", sl=sl * IN, rl=rl * IN, fi=fi * IN)
    for t, lo, hi in boxes(js(f"R.stepsGeometry({json.dumps(r)})")):
        assert 0 <= lo and hi <= 358, (t, lo, hi)


# ---------- second review fixes ----------

def test_far_hog_stays_put_when_the_broom_is_short():
    r = {**ROW_SHOWN, "lines": {**ROW_SHOWN["lines"], "broomYp": 30.75}}
    g = js(f"R.iceGeometry({json.dumps(r)})")
    k = (286 - 50) / (30.75 + 3.8)
    far = next(x for x in g["rungs"] if x["label"] == "far hog")
    assert far["y"] == pytest.approx(286 - (TEE_Y - 6.401 + 3.8) * k, abs=0.1)


def test_an_unread_release_point_is_not_drawn():
    s = shot()
    s["line"]["release"] = [1.5, float("nan"), -0.1]        # read as no release point
    got = js(f"D.aimLines({json.dumps(s).replace('NaN', 'null')}, {D_})")
    assert got["release"]["estimated"] is True and got["slide"].get("estimated") is not True
    r = {**ROW_SHOWN, "lines": {**ROW_SHOWN["lines"], "release": {**ROW_SHOWN["lines"]["release"], "estimated": True}}}
    assert js(f"R.iceGeometry({json.dumps(r)}).release") is None
    rows = [r, row("b", "right", sl=-0.4, rl=-0.3, fi=-0.2), {**row("c", "left", sl=0.5, rl=0.4, fi=0.1, hack="right"),
            "lines": r["lines"]}]
    m = js(f"M.shotGroups({json.dumps(rows)})[0].drawn.find(r => r.mirrored).lines.release.estimated")
    assert m is True


def test_on_the_scatter_needs_a_split():
    assert js(f"R.onScatter({json.dumps(ROW_SHOWN)})") is True
    nosplit = {**ROW_SHOWN, "nums": {**ROW_SHOWN["nums"], "split_s": None}}
    assert js(f"R.onScatter({json.dumps(nosplit)})") is False


def test_step_bars_use_the_figures_as_shown():
    r = row("k", "right", sl=0.03, rl=-6 * IN, fi=-2.6 * IN)       # slide reads "on the broom"
    g = js(f"R.stepsGeometry({json.dumps(r)})")
    zero = next(t["x"] for t in g["ticks"] if t["label"] == "broom")
    assert g["bars"][0]["end"] == pytest.approx(zero)
    assert g["bars"][1]["x2"] == pytest.approx(zero)


def test_rocklines_shares_the_sheet_distances():
    src = (CORE / "rocklines.mjs").read_text()
    assert "const HACK_PAST" not in src and "HOG_PAST" in src
    assert 'from "./delivery.mjs"' in src
