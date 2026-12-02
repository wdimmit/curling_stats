"""The hit simulator's pure-JS engine (frontend/core/hitsim-*.mjs), in node.
Task 1: the seed parameters and the contact model (equal stones, normal
restitution that falls with the cut, Coulomb-capped friction with the gear
effect). Sheet frame: x right, y up-sheet; w > 0 turns x toward y."""

import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[1] / "frontend/core"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node is not installed")

# Tests that pin a value derived from the parameters read SEED, a frozen copy of the seed
# (tests/js/hitsim_seed.mjs): the live hitsim-params.mjs is rewritten by every fit.
SEED_FILE = Path(__file__).resolve().parent / "js" / "hitsim_seed.mjs"

CONTACT = ["hitsim-params.mjs", "hitsim-contact.mjs"]


def run_js(modules, body: str):
    """Import each named frontend/core module onto globalThis, run `body`
    (which calls out(value)), and return the JSON it printed last. `SEED` is in scope too."""
    imports = "".join(
        f"Object.assign(globalThis, await import({(CORE / m).as_uri()!r}));\n" for m in modules)
    imports += f"globalThis.SEED = (await import({SEED_FILE.as_uri()!r})).SEED;\n"
    script = imports + "function out(v){ console.log(JSON.stringify(v)); }\n" + body
    proc = subprocess.run([node, "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_e_for_cut():
    out = run_js(CONTACT, "out([0, Math.PI/6, Math.PI/2].map(c => eFor(c, SEED.contact)))")
    assert out == pytest.approx([0.90, 0.84, 0.78])


def test_live_params_have_the_right_shape():
    """The module the fits write: keys and types, never values (a fit rewrites those)."""
    p = run_js(CONTACT, "out(PARAMS)")
    num = lambda d, keys: all(isinstance(d[k], (int, float)) and not isinstance(d[k], bool) for k in keys)
    assert isinstance(p["version"], str) and isinstance(p["fitted"], bool)
    # Ruling R25: fit_ice writes weightRows, fit_contact games and hits (R17)
    assert p["data"] is None or set(p["data"]) == {"from", "to", "games", "hits", "rocks", "weightRows"}
    # Ruling R23: the check carries the in-play figures and the left-play counts
    assert p["check"] is None or set(p["check"]) == {"median_m", "p90_m", "n", "date", "beatsBaselines", "inPlay", "leftPlay", "draws"}
    if p["check"] is not None:
        assert set(p["check"]["draws"]) == {"median_m", "p90_m", "n"}
        assert set(p["check"]["inPlay"]) == {"median_m", "p90_m", "n"}
        assert set(p["check"]["leftPlay"]) == {"agree", "really", "sim"}
    assert set(p["stone"]) == {"R"} and num(p["stone"], ["R"])
    # fit_direct writes ice.struck and ice.struckTau, the struck stones' factor and its fade (0: none)
    assert set(p["ice"]) == {"c0", "c1", "v1", "k1", "v2", "wSat", "spinDecay", "struck", "struckTau"} and num(p["ice"], p["ice"])
    assert set(p["contact"]) == {"eFull", "eThin", "kappa", "mu"} and num(p["contact"], p["contact"])
    t = p["throw"]
    assert set(t) == {"spinFactor", "weight", "heading", "hogHeading"} and isinstance(t["spinFactor"], (int, float))
    assert set(t["weight"]) == {"A", "B", "C"} and num(t["weight"], t["weight"])
    assert set(t["heading"]) == {"h0", "h1"} and num(t["heading"], t["heading"])
    assert set(t["hogHeading"]) == {"h0", "h1"} and num(t["hogHeading"], t["hogHeading"])


def test_seed_is_frozen_and_is_what_the_tests_pin():
    p = run_js(CONTACT, "out({seed: SEED, frozen: Object.isFrozen(SEED) && Object.isFrozen(SEED.throw.weight)})")
    assert p["frozen"] and p["seed"]["version"] == "seed"
    assert p["seed"]["ice"]["c0"] == 0.075 and p["seed"]["throw"]["heading"] == {"h0": 1.5, "h1": 0}


def test_head_on_shooter_keeps_one_minus_e_over_two():
    out = run_js(CONTACT, """const a={x:0,y:0.284,vx:0,vy:-2,w:0}, b={x:0,y:0,vx:0,vy:0,w:0};
                             const r = collide(a,b,SEED); out({a,b,r});""")
    assert out["a"]["vy"] == pytest.approx(-0.1)      # -2 * (1 - 0.9) / 2
    assert out["b"]["vy"] == pytest.approx(-1.9)
    assert out["a"]["vx"] == pytest.approx(0) and out["b"]["vx"] == pytest.approx(0)
    assert out["r"]["Jn"] == pytest.approx(1.9) and out["r"]["Jt"] == pytest.approx(0)
    assert out["r"]["slipped"] is False


def test_momentum_and_angular_momentum_conserved():
    out = run_js(CONTACT, """
      let s = 12345;
      const rnd = () => { s = (s * 1664525 + 1013904223) % 4294967296; return s / 4294967296; };
      const { R } = SEED.stone, { kappa } = SEED.contact;
      const tot = (a, b) => ({
        px: a.vx + b.vx, py: a.vy + b.vy,
        L: (a.x*a.vy - a.y*a.vx) + (b.x*b.vy - b.y*b.vx) + kappa*R*R*(a.w + b.w),
      });
      const worst = { p: 0, L: 0 };
      let hits = 0, slips = 0;
      for (let i = 0; i < 20; i++) {
        const ang = rnd() * 2 * Math.PI;                        // direction a -> b
        const b = { x: rnd() - 0.5, y: rnd() - 0.5, vx: 0, vy: 0, w: (rnd() - 0.5) * 4 };
        const a = { x: b.x - 2 * R * Math.cos(ang), y: b.y - 2 * R * Math.sin(ang),
                    vx: 0, vy: 0, w: (rnd() - 0.5) * 6 };
        // a approaches b, off the line of centres by up to ~57 degrees
        const cut = (rnd() - 0.5) * 2, sp = 0.5 + rnd() * 2.5;
        a.vx = sp * Math.cos(ang + cut); a.vy = sp * Math.sin(ang + cut);
        const before = tot(a, b);
        const r = collide(a, b, SEED);
        const after = tot(a, b);
        if (r) { hits++; if (r.slipped) slips++; }
        worst.p = Math.max(worst.p, Math.abs(after.px - before.px), Math.abs(after.py - before.py));
        worst.L = Math.max(worst.L, Math.abs(after.L - before.L));
      }
      out({ ...worst, hits, slips });""")
    assert out["hits"] == 20
    assert out["p"] < 1e-9 and out["L"] < 1e-9


def test_gear_effect_full_hit_in_turn():
    out = run_js(CONTACT, """const a={x:0,y:0.284,vx:0,vy:-2,w:1.0}, b={x:0,y:0,vx:0,vy:0,w:0};
                             const r = collide(a,b,SEED); out({a,b,r,R:SEED.stone.R,k:SEED.contact.kappa});""")
    a, b, r = out["a"], out["b"], out["r"]
    assert b["vx"] > 0                                  # dragged toward +x by the shooter's front edge
    assert a["vx"] < 0
    dwa, dwb = a["w"] - 1.0, b["w"] - 0.0
    assert dwa == pytest.approx(dwb) and dwa < 0
    assert abs(dwa) == pytest.approx(abs(r["Jt"]) / (out["k"] * out["R"]))
    assert r["slipped"] is False and r["Jt"] > 0


def test_slip_caps_at_mu_jn():
    out = run_js(CONTACT, """const a={x:0,y:0.284,vx:0,vy:-2,w:50}, b={x:0,y:0,vx:0,vy:0,w:0};
                             out({r: collide(a,b,SEED)});""")
    r = out["r"]
    assert r["slipped"] is True
    assert abs(r["Jt"]) == pytest.approx(0.3 * r["Jn"])


def test_separating_stones_do_not_collide():
    out = run_js(CONTACT, """const a={x:0,y:0.284,vx:0.1,vy:-0.2,w:1}, b={x:0,y:0,vx:0,vy:-1,w:-2};
                             const before = JSON.stringify([a,b]);
                             const r = collide(a,b,SEED);
                             out({r, same: JSON.stringify([a,b]) === before});""")
    assert out["r"] is None and out["same"] is True


# An oblique hit with a known answer. b sits at the origin at rest; a comes
# straight down-sheet (vy = -2) from b's -x side, offset R in x (a 30 degree
# cut, sin cut = R / 2R). So n (a to b) = (0.5, -sqrt(3)/2), pointing at -60
# degrees, and t = (-n.y, n.x) = (sqrt(3)/2, 0.5). The shooter's velocity along
# t is -2 * 0.5 = -1, so the slide (w = 0) is negative: Jt < 0, and b is
# dragged along -t, toward the shooter's path (-90 degrees).
OBLIQUE = """const R = SEED.stone.R, c = Math.sqrt(3);
  const hit = (wa) => { const a={x:-R,y:c*R,vx:0,vy:-2,w:wa}, b={x:0,y:0,vx:0,vy:0,w:0};
                        const r = collide(a,b,SEED); return {a,b,r}; };"""


def test_oblique_cut_drags_the_struck_stone_toward_the_shooters_path():
    out = run_js(CONTACT, OBLIQUE + """
      const {a,b,r} = hit(0);
      out({r, bh: Math.atan2(b.vy, b.vx) * 180 / Math.PI, ah: Math.atan2(a.vy, a.vx) * 180 / Math.PI,
           bvx: b.vx, avx: a.vx});""")
    r = out["r"]
    assert r["slipped"] is False
    assert r["Jt"] < 0                       # slide s = v.t = -1; Jt = s / k, k = 6
    assert r["Jt"] == pytest.approx(-1 / 6)
    # b leaves between the line of centres (-60 deg) and the shooter's path (-90 deg),
    # not outside it: the sideways push drags b toward the shooter's path.
    assert -90 < out["bh"] < -60
    # The shooter keeps v - (Jn n + Jt t), so its vx is -(Jn * 0.5 + Jt * sqrt(3)/2).
    assert out["avx"] == pytest.approx(-(r["Jn"] * 0.5 + r["Jt"] * 0.8660254037844386))


def test_spin_turning_with_the_slide_raises_jt_and_against_it_lowers_it():
    out = run_js(CONTACT, OBLIQUE + """
      out({ none: hit(0).r.Jt, withSlide: hit(-1).r.Jt, against: hit(1).r.Jt, R });""")
    # s = -1 + R * w_a (b at rest, no spin): w_a < 0 adds to the negative slide.
    assert out["withSlide"] < out["none"] < out["against"] < 0
    assert out["withSlide"] == pytest.approx((-1 - out["R"]) / 6)
    assert out["against"] == pytest.approx((-1 + out["R"]) / 6)


# ---- Task 2: the ice ----

ICE = ["hitsim-params.mjs", "hitsim-ice.mjs"]

# Throw a stone from the origin down-sheet and step it with iceStep until it stops.
SLIDE = """const slide = (vy, w, dt = 0.002) => {
  const s = {x: 0, y: 0, vx: 0, vy, w}; let t = 0, n = 0;
  while ((s.vx !== 0 || s.vy !== 0) && n++ < 5e6) { iceStep(s, dt, SEED.ice); t += dt; }
  return {s, t};
};"""


def test_no_spin_runs_straight_and_stops_where_the_law_says():
    import numpy as np
    ice = run_js(ICE, "out(SEED.ice)")
    v = np.linspace(0, 2, 20001)
    trapz = getattr(np, "trapezoid", None) or np.trapz
    expect = trapz(v / (ice["c0"] + ice["c1"] / (v + ice["v1"])), v)
    out = run_js(ICE, SLIDE + "out(slide(-2, 0).s)")
    assert abs(out["x"]) < 1e-9
    assert -out["y"] == pytest.approx(expect, abs=0.01)


def test_curls_toward_its_spin_and_mirrors():
    out = run_js(ICE, SLIDE + "out([slide(-2, 1).s, slide(-2, -1).s])")
    pos, neg = out
    assert pos["x"] > 0.05
    assert neg["x"] == pytest.approx(-pos["x"], abs=1e-9)
    assert neg["y"] == pytest.approx(pos["y"], abs=1e-9)


def test_low_spin_curls_in_proportion():
    out = run_js(ICE, SLIDE + "out([slide(-2, 0.05).s.x, slide(-2, 1.0).s.x])")
    assert out[0] == pytest.approx(0.1 * out[1], abs=0.02 * out[1])


def test_stopped_stone_has_no_spin():
    out = run_js(ICE, SLIDE + """
      const {s} = slide(-2, 1.0);
      const before = JSON.stringify(s); iceStep(s, 0.002, SEED.ice);
      out({s, again: JSON.stringify(s) === before, V_STOP});""")
    assert out["V_STOP"] == 0.005
    assert out["s"]["vx"] == 0 and out["s"]["vy"] == 0 and out["s"]["w"] == 0
    assert out["again"] is True


def test_struck_stone_slows_by_the_struck_factor():
    """A stone set moving by a hit (struck) slows by ice.struck times the along-path law: from the
    same speed it stops in 1/struck of the distance. Unmarked stones, and an ice with no struck
    factor, slide as before."""
    out = run_js(ICE, """
      const run = (struck, ice) => {
        const s = {x: 0, y: 0, vx: 0, vy: -0.8, w: 0, struck};
        while (s.vx || s.vy) iceStep(s, 0.002, ice);
        return -s.y;
      };
      const twice = {...SEED.ice, struck: 2};
      out({plain: run(false, SEED.ice), unmarked: run(false, twice), marked: run(true, twice),
           noFactor: run(true, SEED.ice)});""")
    assert out["unmarked"] == out["plain"] and out["noFactor"] == out["plain"]
    assert out["marked"] == pytest.approx(out["plain"] / 2, rel=0.02)


def test_struck_factor_fades_with_struck_tau():
    """With ice.struckTau the factor starts at ice.struck and fades to 1 with the stone's age since
    its hit; a struck stone then stops between the plain distance and the constant factor's. The
    age is counted while it slides."""
    out = run_js(ICE, """
      const fade = {...SEED.ice, struck: 2.5, struckTau: 1};
      const run = ice => {
        const s = {x: 0, y: 0, vx: 0, vy: -0.8, w: 0, struck: true, struckAge: 0};
        let t = 0;
        while (s.vx || s.vy) { iceStep(s, 0.002, ice); t += 0.002; }
        return {d: -s.y, age: s.struckAge, t};
      };
      out({k0: struckFactor(0, fade), k1: struckFactor(1, fade), late: struckFactor(30, fade),
           flat: struckFactor(5, {...SEED.ice, struck: 2.5}), none: struckFactor(0, SEED.ice),
           plain: run(SEED.ice), faded: run(fade), constant: run({...SEED.ice, struck: 2.5})});""")
    assert out["k0"] == pytest.approx(2.5)
    assert out["k1"] == pytest.approx(1 + 1.5 * math.exp(-1))
    assert out["late"] == pytest.approx(1, abs=1e-9)
    assert out["flat"] == 2.5 and out["none"] == 1
    assert out["constant"]["d"] < out["faded"]["d"] < out["plain"]["d"]
    assert out["faded"]["age"] == pytest.approx(out["faded"]["t"], abs=0.003)


def test_curl_is_a_quarter_turn_from_the_heading_for_any_heading():
    # For heading u, w > 0 pushes toward (-uy, ux) (u = -y gives +x, as above):
    # +x heading curls to +y, +y heading to -x, a diagonal to its left-hand side.
    out = run_js(ICE, """
      const run = (ang, w) => {
        const u = {x: Math.cos(ang), y: Math.sin(ang)};
        const s = {x: 0, y: 0, vx: 2 * u.x, vy: 2 * u.y, w};
        let n = 0;
        while ((s.vx !== 0 || s.vy !== 0) && n++ < 5e6) iceStep(s, 0.002, SEED.ice);
        return {side: -u.y * s.x + u.x * s.y, along: u.x * s.x + u.y * s.y, x: s.x, y: s.y};
      };
      const o = {};
      for (const deg of [0, 90, 45, -135, 200]) {
        const a = deg * Math.PI / 180;
        o[deg] = {pos: run(a, 1), neg: run(a, -1)};
      }
      out(o);""")
    for deg, r in out.items():
        assert r["pos"]["side"] > 0.05, deg
        assert r["neg"]["side"] == pytest.approx(-r["pos"]["side"], abs=1e-9), deg
        assert r["neg"]["along"] == pytest.approx(r["pos"]["along"], abs=1e-9), deg
    assert out["0"]["pos"]["y"] > 0.05                      # +x heading curls toward +y
    assert out["90"]["pos"]["x"] < -0.05                    # +y heading curls toward -x
    # the straight-line distance is heading-independent
    assert out["45"]["pos"]["along"] == pytest.approx(out["0"]["pos"]["along"], abs=1e-6)


# ---- Task 3: the engine (simulate) -------------------------------------------------------

ENGINE = ["hitsim.mjs"]


def test_three_stone_chain():
    # A (0,1.0) vy=-2 onto B (0,0) onto C (0,-0.5): A-B then B-C. At 2 m/s the struck stone
    # would slide ~20 m, so C leaves through the back line; a slow shot (0.65 m/s) leaves C
    # at rest in play, past y=-0.8.
    out = run_js(ENGINE, """
      const mk = vy => [{id:'A',color:'r',x:0,y:1.0,vy}, {id:'B',color:'y',x:0,y:0}, {id:'C',color:'y',x:0,y:-0.5}];
      out({fast: simulate(mk(-2), SEED), slow: simulate(mk(-0.65), SEED)});""")
    for k in ("fast", "slow"):
        pairs = [[c["a"], c["b"]] for c in out[k]["contacts"]]
        assert pairs[0] == ["A", "B"] and ["B", "C"] in pairs, k
        ts = [c["t"] for c in out[k]["contacts"]]
        assert ts == sorted(ts)
    assert [r["id"] for r in out["fast"]["removed"]] == ["C"]
    assert out["fast"]["removed"][0]["y"] < -1.971
    cs = {s["id"]: s for s in out["slow"]["final"]}
    assert out["slow"]["removed"] == [] and cs["C"]["y"] < -0.8


def test_frozen_pair_hit_together_gains_no_energy():
    out = run_js(ENGINE, """
      const R = SEED.stone.R;
      const mk = () => [{id:'A',color:'r',x:0,y:1.0,vy:-2}, {id:'B',color:'y',x:0,y:0},
                        {id:'C',color:'y',x:0,y:-2*R}];
      const r = simulate(mk(), SEED);
      const first = r.contacts[0].t;
      // stop 30 ms after first contact (the chain has settled) and read the stones' speeds
      // from the two last frames, one step (0.002 s) apart
      const r2 = simulate(mk(), SEED, {tMax: first + 0.03, frameEvery: 0.002});
      let maxOverlap = 0;
      for (const f of r.frames) for (let i = 0; i < f.stones.length; i++) for (let j = i + 1; j < f.stones.length; j++) {
        const a = f.stones[i], b = f.stones[j];
        maxOverlap = Math.max(maxOverlap, 2 * R - Math.hypot(a.x - b.x, a.y - b.y));
      }
      const last = r2.frames.at(-1), prev = r2.frames.at(-2);
      let ke1 = 0;
      for (const s of last.stones) {
        const p = prev.stones.find(q => q.id === s.id);
        ke1 += 0.5 * (((s.x - p.x) ** 2 + (s.y - p.y) ** 2) / 0.002 ** 2);
      }
      out({ke0: 2, ke1, maxOverlap, n: r.contacts.length});""")
    assert out["n"] >= 2
    assert out["ke1"] <= out["ke0"] * 1.001
    assert out["maxOverlap"] < 0.001


def test_leaving_play():
    out = run_js(ENGINE, """
      const side = simulate([{id:'S',color:'r',x:2.0,y:0,vx:1}], SEED);
      const back = simulate([{id:'B',color:'r',x:0,y:-1.5,vy:-1}], SEED);
      // a stone stopping at y=-1.95: bisect the launch speed from y=-1 to the edge of leaving
      let lo = 0.1, hi = 2;
      for (let k = 0; k < 60; k++) {
        const mid = (lo + hi) / 2;
        const r = simulate([{id:'Z',color:'r',x:0,y:-1.0,vy:-mid}], SEED);
        if (r.removed.length || r.final[0].y < -1.95) hi = mid; else lo = mid;
      }
      const stay = simulate([{id:'Z',color:'r',x:0,y:-1.0,vy:-lo}], SEED);
      out({side, back, stay});""")
    assert [r["id"] for r in out["side"]["removed"]] == ["S"] and out["side"]["final"] == []
    assert out["side"]["removed"][0]["x"] > 2.233
    assert [r["id"] for r in out["back"]["removed"]] == ["B"] and out["back"]["final"] == []
    assert out["back"]["removed"][0]["y"] < -1.971
    z = out["stay"]["final"][0]
    assert out["stay"]["removed"] == [] and z["y"] == pytest.approx(-1.95, abs=1e-3) and z["id"] == "Z"
    assert set(z) == {"id", "color", "x", "y"}


def test_out_of_play_and_dist_to_out():
    out = run_js(ENGINE, """out({
      a: outOfPlay({x: 2.234, y: 0}), b: outOfPlay({x: -2.234, y: 0}), c: outOfPlay({x: 2.233, y: -1.971}),
      d: outOfPlay({x: 0, y: -1.972}), e: outOfPlay({x: 0, y: 5}),
      d0: distToOut({x: 0, y: 0}), d1: distToOut({x: 2.0, y: 0}), d2: distToOut({x: 0, y: -1.9}),
      d3: distToOut({x: 3, y: 0}), d4: distToOut({x: 0, y: -3})});""")
    assert [out[k] for k in "abcde"] == [True, True, False, True, False]
    assert out["d0"] == pytest.approx(1.971) and out["d1"] == pytest.approx(0.233)
    assert out["d2"] == pytest.approx(0.071) and out["d3"] == 0 and out["d4"] == 0


def test_halving_the_step_changes_little():
    # Shooter onto a stone at (0, 5), full to thin cuts (offset b), slow to fast, with and
    # without spin. Colliding at the detected overlap (rather than at touching) tilts the line
    # of centres by ~v*dt/2R, so a thin cut moved the struck stone by centimetres when dt halved.
    out = run_js(ENGINE, """
      const cases = [];
      for (const v of [0.8, 1.2, 2, 3]) for (const b of [0.02, 0.1, 0.18, 0.26]) for (const w of [0, 1.2, -1.2]) {
        const mk = () => [{id:'A',color:'r',x:b,y:7.5,vy:-v,w}, {id:'T',color:'y',x:0,y:5}];
        const a = simulate(mk(), SEED, {dt: 0.002}), c = simulate(mk(), SEED, {dt: 0.001});
        cases.push({v, b, w, a: a.final, c: c.final, ra: a.removed.map(r => r.id), rc: c.removed.map(r => r.id),
                    na: a.contacts.length > 0, nc: c.contacts.length > 0});
      }
      out(cases);""")
    both = hits = 0
    for case in out:
        tag = (case["v"], case["b"], case["w"])
        assert case["na"] == case["nc"], tag          # a curling shot may miss; both steps agree
        hits += case["na"]
        assert case["ra"] == case["rc"], tag
        A = {s["id"]: s for s in case["a"]}
        B = {s["id"]: s for s in case["c"]}
        assert set(A) == set(B), tag
        for k in A:
            both += 1
            assert abs(A[k]["x"] - B[k]["x"]) < 0.01 and abs(A[k]["y"] - B[k]["y"]) < 0.01, (tag, k)
    assert hits >= 40 and both >= 50      # most cases really hit, and in-play stones are compared


def test_overlapping_start_is_separated_without_motion():
    out = run_js(ENGINE, """
      out(simulate([{id:'A',color:'r',x:0,y:0}, {id:'B',color:'y',x:0.2,y:0}], SEED));""")
    f = {s["id"]: s for s in out["final"]}
    assert ((f["A"]["x"] - f["B"]["x"]) ** 2 + (f["A"]["y"] - f["B"]["y"]) ** 2) ** 0.5 >= 0.284 - 1e-9
    assert f["A"]["x"] == pytest.approx(-0.042) and f["B"]["x"] == pytest.approx(0.242)   # equal and opposite
    assert out["contacts"] == [] and out["removed"] == []


def test_inputs_not_mutated_and_deterministic():
    out = run_js(ENGINE, """
      const mk = () => [{id:'A',color:'r',x:0.03,y:1.5,vx:0.01,vy:-2.1,w:-0.8}, {id:'B',color:'y',x:0,y:0},
                        {id:'C',color:'y',x:0.2,y:-0.3}, {id:'D',color:'y',x:-0.3,y:-0.5}];
      const inp = mk(), before = JSON.stringify(inp);
      const r1 = JSON.stringify(simulate(inp, SEED)), r2 = JSON.stringify(simulate(inp, SEED));
      out({same: r1 === r2, untouched: JSON.stringify(inp) === before, n: JSON.parse(r1).contacts.length});""")
    assert out["same"] and out["untouched"] and out["n"] >= 1


def test_handle_turns_with_the_spin():
    """Frames carry the handle angle a: it starts where given, turns by the spin while the
    stone slides (the spin decays, so by less than w0 * t) and stops with it."""
    out = run_js(ENGINE, """
      const turn = w => simulate([{id:'S',color:'r',x:0,y:5,vy:-0.8,w,a:0.4}], SEED);
      const cw = turn(1.2), ccw = turn(-1.2), none = turn(0);
      const a = r => r.frames.map(f => f.stones[0].a);
      out({cw: a(cw), ccw: a(ccw), none: a(none), t: cw.t, left: cw.removed.length + ccw.removed.length});""")
    assert out["left"] == 0                   # both stay in play, so every frame has the stone
    assert out["cw"][0] == out["ccw"][0] == 0.4
    assert set(out["none"]) == {0.4}
    assert out["cw"] == sorted(out["cw"]) and 0 < out["cw"][-1] - 0.4 < 1.2 * out["t"]
    assert out["ccw"][-1] - 0.4 == pytest.approx(-(out["cw"][-1] - 0.4))


def test_struck_stone_handle_turns_the_way_the_hit_spins_it():
    """A cut hit with no spin: the struck stone's handle turns, the way collide() spins it."""
    out = run_js(ENGINE, """
      let w = null;
      const r = simulate([{id:'A',color:'r',x:0.15,y:1.0,vy:-2}, {id:'B',color:'y',x:0,y:0}], SEED,
                         {onContact: ({a, b}) => { const B = {...b}; collide({...a}, B, SEED); w ??= B.w; }});
      const head = simulate([{id:'A',color:'r',x:0,y:1.0,vy:-2}, {id:'B',color:'y',x:0,y:0}], SEED);
      // B's handle in the last frame B is in (a fast cut can run it out of play)
      const end = (res, id) => res.frames.map(f => f.stones.find(s => s.id === id)).filter(Boolean).at(-1).a;
      out({w, b: end(r, 'B'), headB: end(head, 'B')});""")
    assert out["w"] != 0 and out["b"] != 0
    assert (out["b"] > 0) == (out["w"] > 0)
    assert out["headB"] == 0                  # a head-on hit gives no spin


def test_a_hit_marks_the_stones_it_sets_moving_struck():
    """Stones at rest that a collision sets moving slide on the struck law; the thrown stone,
    moving when it hits, keeps its own. With ice.struck 2 the struck stone stops short, and the
    shooter finishes where it did with no factor."""
    out = run_js(ENGINE, """
      const mk = () => [{id:'A',color:'r',x:0.12,y:1.0,vy:-0.7}, {id:'B',color:'y',x:0,y:0}];
      const at = (r, id) => r.final.find(s => s.id === id) ?? r.removed.find(s => s.id === id);
      const plain = simulate(mk(), SEED), twice = simulate(mk(), {...SEED, ice: {...SEED.ice, struck: 2}});
      out({bPlain: at(plain, "B"), bTwice: at(twice, "B"), aPlain: at(plain, "A"), aTwice: at(twice, "A"),
           out: plain.removed.length + twice.removed.length});""")
    assert out["out"] == 0                    # everything stays in play, so the distances compare
    d = lambda s: (s["x"] ** 2 + s["y"] ** 2) ** 0.5
    assert d(out["bTwice"]) < 0.7 * d(out["bPlain"])
    assert out["aTwice"]["x"] == pytest.approx(out["aPlain"]["x"], abs=1e-9)
    assert out["aTwice"]["y"] == pytest.approx(out["aPlain"]["y"], abs=1e-9)


def test_engine_reexports_the_parts():
    out = run_js(ENGINE, "out([typeof collide, typeof eFor, typeof iceStep, V_STOP, SEED.stone.R, typeof simulate])")
    assert out == ["function", "function", "function", 0.005, 0.142, "function"]


# ---- Task 4: from the player's inputs to a throw --------------------------------------------

THROW = ["hitsim.mjs", "hitsim-throw.mjs"]
# SEED with the heading forced to straight down-sheet.
STRAIGHT = "const P0 = {...SEED, throw: {...SEED.throw, heading: {h0: 0, h1: 0}}};\n"


def test_rock_covered():
    out = run_js(THROW, "out([0, Math.PI/6, Math.PI/2].map(rockCovered))")
    assert out == pytest.approx([1, 0.5, 0])


def test_full_hit_geometry():
    out = run_js(THROW, STRAIGHT + """
      const p = planThrow({color:'r', targetId:'T', impactAngle: Math.PI/2, split: 10, turn:'in', rpm: 0},
                          [{id:'T', color:'y', x:0, y:0}], P0);
      out({p, v: speedAt(10, 0.284, P0)});""")
    p = out["p"]
    assert p["shooter"]["x"] == pytest.approx(0) and p["shooter"]["y"] == pytest.approx(0.284)
    assert p["cut"] == pytest.approx(0, abs=1e-9) and p["rockCovered"] == pytest.approx(1)
    assert p["shooter"]["vx"] == pytest.approx(0, abs=1e-9)
    assert p["shooter"]["vy"] == pytest.approx(-out["v"])
    assert p["shooter"]["id"] == "shooter" and p["shooter"]["color"] == "r"
    assert p["approach"][0][1] == pytest.approx(6.401) and p["approach"][-1] == pytest.approx([0, 0.284])
    assert p["start"]["y"] == pytest.approx(6.401)
    # points are 0.1 m apart (the last gap to the hog line may be shorter)
    pts = p["approach"]
    gaps = [((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for a, b in zip(pts, pts[1:])]
    assert all(g == pytest.approx(0.1, abs=1e-3) for g in gaps[1:]) and gaps[0] <= 0.1 + 1e-3


def test_faster_for_shorter_split_and_higher_up():
    out = run_js(THROW, "out([speedAt(9,0,SEED), speedAt(11,0,SEED), speedAt(10,4.0,SEED), speedAt(10,3.0,SEED)])")
    assert out[0] > out[1] and out[2] > out[3]


def test_rest_y_is_the_weight_maps_formula():
    """restY = A - B (D/T - C T)^2, D = 21.945; a split so light the far-hog term goes negative
    rests at A."""
    out = run_js(THROW, """
      const w = SEED.throw.weight;
      out({r: restY(10, SEED), f: w.A - w.B * (21.945 / 10 - w.C * 10) ** 2, light: restY(60, SEED), A: w.A,
           order: [restY(8, SEED), restY(11, SEED), restY(14, SEED)]});""")
    assert out["r"] == pytest.approx(out["f"])
    assert out["light"] == out["A"]
    assert out["order"][0] < out["order"][1] < out["order"][2]          # lighter stops higher up


def test_speed_is_the_ice_run_back_from_the_rest():
    """speedAt is 0 at and past the map's rest, rises up the sheet from it, and is what the engine's
    own ice (iceStep, straight, no spin) carries from any higher point: run forward from y0 at
    speedAt(T, y0), the stone passes each lower y at speedAt(T, y) and stops at restY(T)."""
    out = run_js(THROW, """
      const fwd = (y0, v0, yTo) => {
        const s = {x: 0, y: y0, vx: 0, vy: -v0, w: 0};
        for (let i = 0; i < 2e6 && s.vy !== 0; i++) {
          const py = s.y, pv = -s.vy;
          iceStep(s, 0.0005, SEED.ice);
          if (s.y <= yTo) return {v: pv + (yTo - py) / (s.y - py) * (-s.vy - pv), rest: null};
        }
        return {v: 0, rest: s.y};
      };
      const cells = [];
      for (const split of [9, 12, 13.5, 14.5])
        for (const y of [0.9, 0, -0.8, -1.6]) {
          const r = fwd(3.0, speedAt(split, 3.0, SEED), y);
          cells.push({split, y, model: speedAt(split, y, SEED), ice: r.v});
        }
      const stop = fwd(3.0, speedAt(14, 3.0, SEED), -30).rest;
      out({cells, stop, rest14: restY(14, SEED), at: speedAt(14, restY(14, SEED), SEED),
           past: speedAt(14, restY(14, SEED) - 0.5, SEED), above: [0.5, 1, 2].map(d => speedAt(14, restY(14, SEED) + d, SEED))});""")
    for c in out["cells"]:
        assert c["model"] == pytest.approx(c["ice"], abs=2e-3), c
    assert any(c["ice"] == 0 for c in out["cells"]) and any(c["ice"] > 1.0 for c in out["cells"])   # both kinds
    assert out["stop"] == pytest.approx(out["rest14"], abs=0.01)
    assert out["at"] == 0 and out["past"] == 0
    assert 0 < out["above"][0] < out["above"][1] < out["above"][2]


def test_stop_distance_inverts_the_speed():
    out = run_js(THROW, "out([1.2, 0.5, 0.1].map(v => [stopDistance(v, SEED.ice), speedAt(13, restY(13, SEED) + stopDistance(v, SEED.ice), SEED)]))")
    for (d, v), want in zip(out, [1.2, 0.5, 0.1]):
        assert v == pytest.approx(want, rel=1e-2) and d > 0    # 1 cm steps from rest: ~0.6% at 0.1 m/s


def test_a_light_split_onto_a_deep_stone_is_too_light():
    """A 13.8 s split rests at about 0.2 m on the seed map: it reaches a stone near the top of the
    house, and the same split is too light for one at the back."""
    out = run_js(THROW, STRAIGHT + """
      const inp = {color:'r', targetId:'T', impactAngle: Math.PI/2, split: 13.8, turn:'in', rpm: 0};
      out({deep: planThrow(inp, [{id:'T', color:'y', x:0, y:-1.6}], P0),
           top: planThrow(inp, [{id:'T', color:'y', x:0, y:0.3}], P0).invalid ?? null, rest: restY(13.8, P0)});""")
    assert -1.316 < out["rest"] < 0.584
    assert out["deep"] == {"invalid": "too-light"}
    assert out["top"] is None


def test_spin_and_heading_signs():
    out = run_js(THROW, """
      out({i: spinAt('in', 30, SEED), o: spinAt('out', 30, SEED), z: spinAt('in', 0, SEED),
           hp: headingAt(10, 2, SEED), hn: headingAt(10, -2, SEED), h0: headingAt(10, 0, SEED),
           hs: headingAt(10, 0.25, SEED)});""")
    import math
    assert out["i"] == pytest.approx(30 * 2 * math.pi / 60) and out["o"] == pytest.approx(-out["i"])
    assert out["z"] == 0
    assert out["hp"] == pytest.approx(math.radians(1.5)) and out["hn"] == pytest.approx(-math.radians(1.5))
    assert out["h0"] == 0 and out["hs"] == pytest.approx(math.radians(1.5) / 2)


def test_in_turn_velocity_leans_toward_plus_x():
    out = run_js(THROW, """
      const mk = turn => planThrow({color:'r', targetId:'T', impactAngle: Math.PI/2, split: 10, turn, rpm: 30},
                                   [{id:'T', color:'y', x:0, y:0}], SEED);
      const a = mk('in'), b = mk('out');
      out({ai: a.shooter.vx, bo: b.shooter.vx, aw: a.shooter.w, bw: b.shooter.w,
           ax: a.approach[0][0], bx: b.approach[0][0]});""")
    assert out["ai"] > 0 > out["bo"] and out["aw"] > 0 > out["bw"]
    # an in-turn curls toward +x, so it started further toward -x than it ends
    assert out["ax"] < 0 < out["bx"]


def test_guard_blocks_the_approach():
    out = run_js(THROW, STRAIGHT + """
      const inp = {color:'r', targetId:'T', impactAngle: Math.PI/2, split: 10, turn:'in', rpm: 0};
      const g = {id:'g', color:'y', x:0, y:2.5};
      out([planThrow(inp, [{id:'T', color:'y', x:0, y:0}, g], P0).blockedBy,
           planThrow(inp, [{id:'T', color:'y', x:1.0, y:0}, g], P0).blockedBy,
           planThrow(inp, [{id:'T', color:'y', x:0, y:0}], P0).blockedBy]);""")
    assert out == ["g", None, None]


def test_impact_behind_target_is_invalid():
    out = run_js(THROW, """
      out(planThrow({color:'r', targetId:'T', impactAngle: -Math.PI/2, split: 10, turn:'in', rpm: 0},
                    [{id:'T', color:'y', x:0, y:0}], SEED));""")
    assert out == {"invalid": "behind"}


def test_too_light_is_invalid():
    out = run_js(THROW, """
      out(planThrow({color:'r', targetId:'T', impactAngle: Math.PI/2, split: 60, turn:'in', rpm: 0},
                    [{id:'T', color:'y', x:0, y:0}], SEED));""")
    assert out == {"invalid": "too-light"}


def test_no_spin_goes_straight():
    out = run_js(THROW, """
      const p = planThrow({color:'r', targetId:'T', impactAngle: Math.PI/2, split: 10, turn:'in', rpm: 0},
                          [{id:'T', color:'y', x:0, y:0}], SEED);
      out({w: p.shooter.w, h: headingAt(10, 0, SEED), xs: p.approach.map(a => a[0]),
           bad: [p.cut, p.rockCovered, ...Object.values(p.shooter).filter(v => typeof v === 'number'),
                 ...p.approach.flat(), ...Object.values(p.start).filter(v => typeof v === 'number')]
                .some(v => !Number.isFinite(v))});""")
    assert out["w"] == 0 and out["h"] == 0 and not out["bad"]
    assert all(x == pytest.approx(0, abs=1e-9) for x in out["xs"])


def test_full_hit_runs_the_target_out():
    out = run_js(THROW, STRAIGHT + """
      const r = throwAndRun({color:'r', targetId:'T', impactAngle: Math.PI/2, split: 10, turn:'in', rpm: 0},
                            [{id:'T', color:'y', x:0, y:0}], P0);
      out({T: r.result.final.find(s => s.id === 'T') || null, removed: r.result.removed.map(s => s.id),
           S: r.result.final.find(s => s.id === 'shooter') || null, c: [r.plan.shooter.x, r.plan.shooter.y]});""")
    assert out["T"] is None or out["T"]["y"] < -1 or "T" in out["removed"]
    if out["S"] is not None:
        d = ((out["S"]["x"] - out["c"][0]) ** 2 + (out["S"]["y"] - out["c"][1]) ** 2) ** 0.5
        assert d < 0.15


def test_throw_and_run_starts_at_the_hog_line():
    """Spec 2026-12-01: every hit is played from the hog line, blocked or not."""
    out = run_js(THROW, STRAIGHT + """
      const inp = {color:'r', targetId:'T', impactAngle: Math.PI/2, split: 10, turn:'in', rpm: 0};
      const clear = throwAndRun(inp, [{id:'T', color:'y', x:0, y:0}], P0);
      const st = [{id:'T', color:'y', x:0, y:0}, {id:'g', color:'y', x:0, y:2.5}];
      const blocked = throwAndRun(inp, st, P0);
      const first = (r, id) => r.result.frames.findIndex(f => {
        const s = f.stones.find(s => s.id === id), s0 = r.result.frames[0].stones.find(s => s.id === id);
        return !s || Math.hypot(s.x - s0.x, s.y - s0.y) > 0.001; });
      const bad = throwAndRun({...inp, split: 60}, st, P0);
      out({c0: clear.result.frames[0].stones.find(s => s.id === 'shooter').y,
           b0: blocked.result.frames[0].stones.find(s => s.id === 'shooter').y,
           by: blocked.plan.blockedBy, gFirst: first(blocked, 'g'), tFirst: first(blocked, 'T'), bad});""")
    assert out["c0"] == pytest.approx(6.401, abs=1e-3) and out["b0"] == pytest.approx(6.401, abs=1e-3)
    assert out["by"] == "g"
    assert out["gFirst"] >= 0 and (out["tFirst"] == -1 or out["gFirst"] < out["tFirst"])
    assert out["bad"] == {"plan": {"invalid": "too-light"}, "result": None}


def test_a_hit_from_the_hog_line_ends_as_one_from_the_contact():
    """The approach is the contact state run backwards, so playing it forwards lands on the planned
    contact: full to thin, both sides, both turns, the target within 5 mm of a run from the contact."""
    out = run_js(THROW, """
      const d = [];
      for (const turn of ['in', 'out']) for (const deg of [90, 45, 20, 12, 168, 160, 135]) {
        const st = [{id:'T', color:'y', x:0.3, y:0.2}];
        const inp = {color:'r', targetId:'T', impactAngle: deg * Math.PI / 180, split: 9.5, turn, rpm: 10};
        const r = throwAndRun(inp, st, SEED);
        if (!r.result) continue;
        const ref = simulate([...st, r.plan.shooter], SEED);
        const end = x => [...x.final, ...x.removed].find(s => s.id === 'T');
        d.push(Math.hypot(end(r.result).x - end(ref).x, end(r.result).y - end(ref).y));
      }
      out(d);""")
    assert len(out) >= 12 and max(out) < 0.005


def test_a_hit_that_would_start_off_the_sheet_is_invalid():
    """Final review 12/01: the run starts at the hog line, and the engine takes a stone past the
    side line out of play before it moves, so a hit whose approach crosses the side line is
    'off-sheet' rather than a run where nothing happens. Heading forced to 20° toward the curl
    side: from a target at x = -1.8 the approach runs back 6.4 m * tan 20° = 2.3 m further left."""
    out = run_js(THROW, """
      const P = {...SEED, throw: {...SEED.throw, heading: {h0: 20, h1: 0}}};
      const inp = x => ({color:'r', targetId:'T', impactAngle: Math.PI/2, split: 10, turn:'in', rpm: 10});
      const side = planThrow(inp(), [{id:'T', color:'y', x:-1.8, y:0}], P);
      const ok = planThrow(inp(), [{id:'T', color:'y', x:1.0, y:0}], P);
      const run = throwAndRun(inp(), [{id:'T', color:'y', x:-1.8, y:0}], P);
      out({side, okInvalid: ok.invalid ?? null, okStartX: ok.start?.x, run});""")
    assert out["side"] == {"invalid": "off-sheet"}
    assert out["okInvalid"] is None and -2.233 < out["okStartX"] < 2.233
    assert out["run"] == {"plan": {"invalid": "off-sheet"}, "result": None}


def test_a_contact_above_the_hog_line_plays_from_the_contact():
    out = run_js(THROW, STRAIGHT + """
      const r = throwAndRun({color:'r', targetId:'T', impactAngle: Math.PI/2, split: 10, turn:'in', rpm: 0},
                            [{id:'T', color:'y', x:0, y:6.2}], P0);
      out(r.result.frames[0].stones.find(s => s.id === 'shooter').y);""")
    assert out == pytest.approx(6.2 + 0.284, abs=1e-3)


def test_on_contact_hook_sees_both_stones_as_they_touch():
    """opts.onContact({t, a, b}) is called for each collision that happened, with copies of both
    stones' state at touching, before the impulse (the replay check reads the shooter's velocity)."""
    out = run_js(ENGINE, """
      const R = SEED.stone.R;
      const stones = [{id:'A',color:'r',x:0.03,y:1.0,vy:-1.5}, {id:'B',color:'y',x:0,y:0}];
      const seen = [];
      const r = simulate(stones, SEED, {frameEvery: 1e9, onContact: c => seen.push(c)});
      const plain = simulate(stones, SEED, {frameEvery: 1e9});
      out({n: seen.length, nContacts: r.contacts.length, first: seen[0], same: JSON.stringify(r) === JSON.stringify(plain), R});""")
    assert out["n"] == out["nContacts"] >= 1
    a, b = out["first"]["a"], out["first"]["b"]
    assert (a["id"], b["id"]) == ("A", "B")
    assert -1.5 < a["vy"] < -1.0                                    # the ice has slowed it a little: still the approach speed
    assert b["vx"] == 0 and b["vy"] == 0                           # the target is at rest before the impulse
    assert ((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2) ** 0.5 == pytest.approx(2 * out["R"], abs=1e-6)
    assert out["same"]


# The page's pure logic (frontend/core/hitsim-ui.mjs): the set-up, the guard note and the
# accuracy note.
UI = ["hitsim.mjs", "hitsim-throw.mjs", "hitsim-ui.mjs"]


def test_ui_constants():
    out = run_js(UI, "out({CHECKED_Y, GUARD_NOTE, WEIGHT_MARKS})")
    assert out["CHECKED_Y"] == 1.0                    # Ruling R22: the check covers contacts below 1 m
    assert out["GUARD_NOTE"] == "Hits this far up the house aren't checked against real ones yet."
    assert out["WEIGHT_MARKS"] == [{"name": "Peel", "split": 7.5}, {"name": "Firm", "split": 8.5},
                                   {"name": "Normal", "split": 9.5}, {"name": "Control", "split": 10.5},
                                   {"name": "Board", "split": 11.5}, {"name": "Hack", "split": 12.5}]


def test_edit_house_refuses_overlap():
    """Review Focus 1: a stone dropped overlapping another is nudged out to touching along
    their line of centres, whether added or moved there; the other stone stays put."""
    out = run_js(UI, """
      const a = editHouse([], {add: true, color: 'red', x: 0, y: 0});
      const b = editHouse(a, {add: true, color: 'yellow', x: 0.1, y: 0});
      const c = editHouse(b, {move: true, id: b[1].id, x: 0.06, y: 0.08});   // 0.1 m away on a slant
      out({a, b, c});""")
    a, b, c = out["a"], out["b"], out["c"]
    assert len(a) == 1 and a[0]["color"] == "red" and (a[0]["x"], a[0]["y"]) == (0, 0)
    assert len(b) == 2 and b[0] == a[0] and b[1]["color"] == "yellow" and b[1]["id"] != b[0]["id"]
    assert b[1]["x"] == pytest.approx(0.284) and b[1]["y"] == pytest.approx(0)
    assert c[0] == a[0] and c[1]["id"] == b[1]["id"]
    assert c[1]["x"] == pytest.approx(0.6 * 0.284) and c[1]["y"] == pytest.approx(0.8 * 0.284)


def test_edit_house_removes_dragged_off():
    out = run_js(UI, """
      const a = editHouse(editHouse([], {add: true, color: 'red', x: 0, y: 0}),
                          {add: true, color: 'yellow', x: 1, y: 1});
      out({a, off: editHouse(a, {move: true, id: a[0].id, x: 3.0, y: 0}),
           gone: editHouse(a, {remove: true, id: a[1].id}), clear: editHouse(a, {clear: true}),
           offAdd: editHouse(a, {add: true, color: 'red', x: 3.0, y: 0})});""")
    a = out["a"]
    assert out["off"] == [a[1]] and out["gone"] == [a[0]] and out["clear"] == []
    assert out["offAdd"] == a                       # a tap off the sheet adds nothing


def test_edit_house_clamps_up_to_the_hog_line():
    """Guards go out to a stone's width short of the hog line (HOGGED_Y_M)."""
    out = run_js(UI, "out(editHouse([], {add: true, color: 'red', x: 2.2, y: 6.35}));")
    assert out[0]["y"] == pytest.approx(6.259) and out[0]["x"] == pytest.approx(2.2)


def test_edit_house_out_of_play_is_off_the_sheet():
    """Ruling R19: a drop out of play (hitsim.mjs outOfPlay: |x| > 2.233 or y < -1.971) is a drag
    off the sheet -- not clamped back into play -- and no nudge pushes a stone out of play."""
    out = run_js(UI, """
      const a = editHouse([], {add: true, color: 'red', x: 0, y: 0});
      const id = a[0].id;
      const deep = editHouse([], {add: true, color: 'red', x: 0, y: -1.8});
      const b = editHouse(deep, {add: true, color: 'yellow', x: 1, y: 0});
      out({a, addBack: editHouse(a, {add: true, color: 'red', x: 0, y: -2.0}),
           addSide: editHouse(a, {add: true, color: 'red', x: 2.3, y: 1.0}),
           moveBack: editHouse(a, {move: true, id, x: 0, y: -2.0}),
           moveSide: editHouse(a, {move: true, id, x: -2.3, y: 1.0}),
           keep: editHouse(a, {move: true, id, x: 0, y: -1.9}),
           b, nudged: editHouse(b, {move: true, id: b[1].id, x: 0, y: -1.95})});""")
    a = out["a"]
    assert out["addBack"] == a and out["addSide"] == a
    assert out["moveBack"] == [] and out["moveSide"] == []
    assert out["keep"] == [{**a[0], "y": pytest.approx(-1.9)}]
    # Pushed out to touching from the stone at y = -1.8 would put it past the back line: it stays
    # where it was instead.
    assert out["nudged"] == out["b"]


def test_needs_note_where_the_check_stops():
    """Ruling R22: the note shows when the target or the contact is above CHECKED_Y (1 m), before
    the throw and after it, and not for a hit below it."""
    out = run_js(UI, """
      const inp = {color: 'red', targetId: 'T', impactAngle: Math.PI / 2, split: 10, turn: 'in', rpm: 10};
      const run = st => { const r = throwAndRun(inp, st, SEED); return needsNote(r.plan, r.result, st); };
      const plan = st => needsNote(planThrow(inp, st, SEED), null, st);
      const guard = [{id: 'T', color: 'yellow', x: 0, y: 4.0}];
      // a target at the top of the 8-foot
      const high = [{id: 'T', color: 'yellow', x: 0, y: 1.2}];
      // a full hit on the tee, with a guard up the sheet off to the side that nothing touches
      const house = [{id: 'T', color: 'yellow', x: 0, y: 0}, {id: 'g', color: 'red', x: -1.8, y: 5.0}];
      // the target below 1 m, the contact (the shooter's centre, 2R up-sheet of it) above
      const top = [{id: 'T', color: 'yellow', x: 0, y: 0.8}];
      const bad = planThrow({...inp, split: 60}, house, SEED);
      out({run: [run(guard), run(high), run(house), run(top)], plan: [plan(guard), plan(high), plan(house), plan(top)],
           bad: needsNote(bad, null, house)});""")
    assert out["run"] == [True, True, False, True]
    assert out["plan"] == [True, True, False, True]
    assert out["bad"] is False


def test_needs_note_for_a_moved_stone_above_1_m():
    """The after-the-throw branch: target and contact below 1 m, but a stone that moved more than
    1 cm started or finished above it (the thrown stone too, from its contact point)."""
    out = run_js(UI, """
      const inp = {color: 'red', targetId: 'T', impactAngle: Math.PI / 2, split: 10, turn: 'in', rpm: 10};
      const st = [{id: 'T', color: 'yellow', x: 0, y: 0}, {id: 'g', color: 'red', x: 0.6, y: 1.5},
                  {id: 'h', color: 'red', x: -0.6, y: 0.5}];
      const plan = planThrow(inp, st, SEED);
      const S = plan.shooter;
      // a result: every stone where `to` puts it ({x, y}, or {out: true, ...} for one that left play)
      const result = to => {
        const all = [...st, {id: 'shooter', color: 'red', x: S.x, y: S.y - 0.4}, {id: 'T', color: 'yellow', x: 0, y: -1.2}]
          .reduce((m, s) => m.set(s.id, s), new Map());
        for (const [id, p] of Object.entries(to)) all.set(id, {...all.get(id), ...p});
        const v = [...all.values()];
        return {final: v.filter(s => !s.out).map(({out, ...s}) => s), removed: v.filter(s => s.out).map(({out, ...s}) => ({...s, t: 1}))};
      };
      const note = to => needsNote(plan, result(to), st);
      out({contact: S.y, quiet: note({}),
           gStarted: note({g: {x: 0.6, y: 1.4}}), gLeft: note({g: {x: 2.3, y: 1.5, out: true}}),
           hEnded: note({h: {x: -0.6, y: 1.2}}), shooterEnded: note({shooter: {x: S.x, y: 1.1}}),
           gNudged: note({g: {x: 0.605, y: 1.5}})});""")
    assert out["contact"] < 1.0
    assert out["quiet"] is False                       # g sits above 1 m but nothing moved it
    assert out["gStarted"] and out["gLeft"] and out["hEnded"] and out["shooterEnded"]
    assert out["gNudged"] is False                     # under 1 cm is not a move


IN_PLAY = "{median_m: 0.184, p90_m: 0.705, n: 767}"


def test_accuracy_note_copy():
    """Ruling R23: the note is about stones that really stayed in play; with no check, it says so."""
    out = run_js(UI, f"""
      const c = {{median_m: .098, p90_m: .686, n: 468, date: "2026-12-01", beatsBaselines: true,
                 inPlay: {IN_PLAY}, leftPlay: {{agree: 50, really: 70, sim: 60}}}};
      out([accuracyNote({{check: c}}), accuracyNote({{check: {{...c, n: 2341}}}}), accuracyNote({{check: null}}),
           accuracyNote(SEED), accuracyNote({{check: {{...c, beatsBaselines: false}}}})]);""")
    assert out[0] == ("Checked on 468 real hits near the tee: a stone that stays in play typically finishes "
                      "within 18 cm of where the real one did (9 in 10 within 71 cm).")
    assert out[1].startswith("Checked on 2,341 real hits near the tee: ")
    assert out[2] == out[3] == "Not yet checked against real hits."
    assert out[4] == ("Checked on 468 real hits near the tee (no better than a textbook collision yet): a stone "
                      "that stays in play typically finishes within 18 cm of where the real one did "
                      "(9 in 10 within 71 cm).")


def test_accuracy_note_quotes_draws():
    """The draws line follows the hits sentence when the check has draws, and only then."""
    out = run_js(UI, f"""
      const c = {{median_m: .098, p90_m: .686, n: 468, date: "2026-12-01", beatsBaselines: true,
                 inPlay: {IN_PLAY}, leftPlay: {{agree: 50, really: 70, sim: 60}}}};
      out([accuracyNote({{check: {{...c, draws: {{median_m: 0.42, p90_m: 1.3, n: 900}}}}}}), accuracyNote({{check: c}})]);""")
    assert out[0] == out[1] + " Draws: an untouched draw typically stops within 42 cm of where the real one did (9 in 10 within 130 cm)."
    assert out[0].endswith("(9 in 10 within 130 cm).")


# Draws: a stone thrown from the far hog line on a line, with the weight map's speed.
DRAW = ["hitsim.mjs", "hitsim-throw.mjs", "hitsim-draw.mjs"]
LINE = ["line.mjs"]


def test_hog_crossing_interpolates():
    out = run_js(LINE, """
      out([hogCrossing([[8, 0.10], [6, 0.20], [4, 0.40]]),
           hogCrossing([[5, 0.10], [3, 0.20]]), hogCrossing([[9, 0.10], [7, 0.20]])]);""")
    assert out[0]["x"] == pytest.approx(0.10 + (8 - 6.401) / 2 * 0.10)
    assert out[0]["slope"] == pytest.approx(0.05)
    assert out[1] is None and out[2] is None


def test_hog_heading_follows_the_spin():
    out = run_js(DRAW, """
      const w = 2 * SEED.ice.wSat;
      out([hogHeadingAt(14, w, SEED), hogHeadingAt(14, -w, SEED), hogHeadingAt(14, 0, SEED)]);""")
    assert out[0] == pytest.approx((-1.0 + 0.3 * 14) * math.pi / 180)
    assert out[1] == pytest.approx(-out[0])
    assert out[2] == 0


PLAN = "planDraw({color:'r', lineX: 0.2, split: 14, turn:'in', rpm: 10}, SEED)"


def test_untouched_draw_stops_near_the_weight_maps_rest():
    out = run_js(DRAW, f"const p = {PLAN}; out([p, restY(14, SEED)]);")
    plan, rest = out
    assert plan["shooter"]["y"] == 6.401 and plan["shooter"]["x"] == 0.2
    assert abs(plan["target"]["y"] - rest) < 0.15
    assert plan["target"]["x"] > 0.2
    assert plan["out"] is False
    assert plan["approach"][0] == pytest.approx([0.2, 6.401])


def test_draw_from_target_round_trips():
    out = run_js(DRAW, f"const p = {PLAN}; out(drawFromTarget(p.target, 'in', 10, SEED));")
    assert out["split"] == pytest.approx(14, abs=0.01)
    assert out["lineX"] == pytest.approx(0.2, abs=0.005)


def test_draw_target_beyond_reach_clamps():
    # under SEED the heaviest split (7 s) rests near -38.6 m, so -20 is reachable; -60 is not
    out = run_js(DRAW, """out([drawFromTarget({x: 0, y: -60}, 'in', 10, SEED).split,
                              drawFromTarget({x: 0, y: 6.0}, 'in', 10, SEED).split]);""")
    assert out == [7, 17]


def test_line_x_from_a_point_puts_the_path_through_it():
    out = run_js(DRAW, """
      const lx = lineXFrom({x: 0.5, y: 3.0}, 14, 'out', 12, SEED);
      const p = planDraw({color:'r', lineX: lx, split: 14, turn:'out', rpm: 12}, SEED);
      out([p.approach.map(([x, y]) => Math.hypot(x - 0.5, y - 3.0)).reduce((a, b) => Math.min(a, b)),
           lineXFrom({x: 0.5, y: -10}, 14, 'out', 12, SEED)]);""")
    assert out[0] < 0.01
    assert out[1] is None


def test_a_draw_meets_a_stone_in_its_way():
    out = run_js(DRAW, f"""
      const p = {PLAN};
      const at = p.approach.reduce((b, q) => Math.abs(q[1] - 1.0) < Math.abs(b[1] - 1.0) ? q : b);
      const hit = throwDraw({{color:'r', lineX: 0.2, split: 14, turn:'in', rpm: 10}},
                            [{{id: 'g', color: 'y', x: at[0], y: 1.0}}], SEED);
      const free = throwDraw({{color:'r', lineX: 0.2, split: 14, turn:'in', rpm: 10}}, [], SEED);
      out([hit.result.contacts.length, free.result.final[0], free.plan.target]);""")
    assert out[0] >= 1
    assert math.hypot(out[1]["x"] - out[2]["x"], out[1]["y"] - out[2]["y"]) < 0.01


def test_too_light_draw_is_invalid():
    out = run_js(DRAW, """
      const P = {...SEED, throw: {...SEED.throw, weight: {A: 7, B: 5.5, C: 0.042}}};
      out(throwDraw({color:'r', lineX: 0, split: 25, turn:'in', rpm: 10}, [], P));""")
    assert out["plan"] == {"invalid": "too-light"} and out["result"] is None


# ---- Task 3 of "Try this shot": the hand-over state from a played rock (tryshot.mjs) ----

TRY = ["timeline.mjs", "line.mjs", "tryshot.mjs"]
TRY_FIXTURE = Path(__file__).resolve().parent / "fixtures/hitsim/s_06Qlhcjg3LYXwnvF5.json.gz"
# A doubles game: end 0's first rock is thrown into the two placed stones.
TRY_PRELUDE = f"""
import fs from 'fs';
import zlib from 'zlib';
const doc = JSON.parse(zlib.gunzipSync(fs.readFileSync({str(TRY_FIXTURE)!r})).toString());
const gv = buildGameView(doc, 0, {{}});
const rocks = gv.ends.flatMap((e, ei) => e.shots.map((s, i) => ({{ s, ei, i }})));
const r2 = v => Math.round(v * 100) / 100;
const rt = s => s.stones.map(t => [t.color === 'red' ? 'r' : 'y', r2(t.x), r2(t.y)]);
const hitRock = () => rocks.find(({{ s }}) => !s.missing && struckStones(s).length);
const drawRock = () => rocks.find(({{ s }}) => !s.missing && !struckStones(s).length && hogCrossing(s.line?.path));
"""


def test_try_state_for_a_hit():
    out = run_js(TRY, TRY_PRELUDE + """
      const { s } = hitRock();
      const st = shotToTry(s, { fromUrl: '/g/x/#e=1&s=1', label: 'End 1 \\u00b7 Rock 1 (red)', houseKnown: true });
      const c = curlEnd(s);
      const t = st.house[st.shot.target];
      const before = struckStones(s).map(p => ({ ...p, d: Math.hypot(p.x - t[1], p.y - t[2]) }));
      out({ st, c, before, rt: rt(s), colours: [...(s.house_delta.removed || []), ...(s.house_delta.moved || [])].map(d => d.color) });""")
    st = out["st"]
    assert st["v"] == 1 and st["from"] == {"url": "/g/x/#e=1&s=1", "label": "End 1 · Rock 1 (red)"}
    assert st["shot"]["kind"] == "hit"
    tgt = st["house"][st["shot"]["target"]]
    assert min(b["d"] for b in out["before"]) <= 0.10
    assert {"r": "red", "y": "yellow"}[tgt[0]] in out["colours"]
    c = out["c"]
    want = math.atan2(c["y"] - tgt[2], c["x"] - tgt[1])
    assert st["shot"]["impact"] == pytest.approx(want, abs=0.02)
    assert st["after"] == out["rt"]
    assert "lineX" not in st["shot"] and st["shot"]["color"] in ("red", "yellow")


def test_try_state_for_a_draw():
    out = run_js(TRY, TRY_PRELUDE + """
      const { s } = drawRock();
      const st = shotToTry(s, { houseKnown: true });
      out({ st, x: r2(hogCrossing(s.line.path).x), turn: turnOf(s), rpm: s.spin.rpm, split: s.long_split_s });""")
    st = out["st"]
    assert st["shot"]["kind"] == "draw" and st["shot"]["lineX"] == out["x"]
    assert "through" not in st["shot"] and st["from"] is None
    assert st["shot"]["turn"] == {"right": "in", "left": "out"}[out["turn"]]
    assert st["shot"]["rpm"] == out["rpm"] and st["shot"]["split"] == out["split"]
    assert st["notes"] == []


def test_try_state_falls_back_to_the_track():
    out = run_js(TRY, TRY_PRELUDE + """
      const { s } = drawRock();
      const noLine = { ...s, line: undefined };
      const a = shotToTry(noLine, { houseKnown: true });
      const first = s.track.find(p => p[2] <= 3.0);
      const b = shotToTry({ ...noLine, track: [] }, { houseKnown: true });
      out({ a, b, first });""")
    assert out["a"]["shot"]["through"] == [round(out["first"][1], 2), round(out["first"][2], 2)]
    assert "lineX" not in out["a"]["shot"] and "Line not recorded." not in out["a"]["notes"]
    assert "through" not in out["b"]["shot"] and "lineX" not in out["b"]["shot"]
    assert out["b"]["shot"]["kind"] == "draw"
    assert "Line not recorded." in out["b"]["notes"]


def test_try_state_for_the_first_rock():
    out = run_js(TRY, TRY_PRELUDE + """
      const { s } = rocks[0];
      const st = shotToTry(s, { houseKnown: true });
      out({ st, placed: s.stones_before.map(t => [t.color === 'red' ? 'r' : 'y', r2(t.x), r2(t.y)]) });""")
    assert out["st"]["house"] == out["placed"] and len(out["placed"]) == 2
    assert not any("house" in n for n in out["st"]["notes"])


RPM_NOTE = "Spin rate not recorded: 10 rpm."
TURN_NOTE = "Turn not recorded: in-turn."
HACK_NOTE = "Split not recorded: Hack weight."
NORMAL_NOTE = "Split not recorded: Normal weight."
HOUSE_NOTE = "The house before this rock isn't known."


def test_try_state_notes():
    """One note per field not recorded (final review I2: a rock with a turn but no rpm kept its
    turn beside a note that said neither was recorded). No split: a draw opens at Hack weight, a
    hit at Normal (the user, 12/01), and the note says which."""
    out = run_js(TRY, TRY_PRELUDE + """
      const { s } = drawRock();
      const bare = { ...s, spin: undefined, long_split_s: null };
      const h = hitRock().s;
      out({ a: shotToTry(bare, { houseKnown: true }), b: shotToTry(bare, { houseKnown: false }),
            c: shotToTry({ ...s, missing: true }, {}),
            d: shotToTry({ ...s, spin: { rpm: null } }, { houseKnown: true }),
            e: shotToTry({ ...s, line: { ...s.line, curl: null } }, { houseKnown: true }),
            hit: shotToTry({ ...h, long_split_s: null }, { houseKnown: true }),
            gone: shotToTry({ ...h, long_split_s: null, stones_before: [] }, { houseKnown: true }),
            known: [...TRY_NOTES] });""")
    assert out["a"]["notes"] == [RPM_NOTE, HACK_NOTE]
    assert out["a"]["shot"]["rpm"] is None and out["a"]["shot"]["split"] is None
    assert out["a"]["shot"]["turn"] in ("in", "out")         # the turn it has is kept, and not noted
    assert out["b"]["notes"] == [RPM_NOTE, HOUSE_NOTE, HACK_NOTE]
    assert out["c"] is None
    assert out["d"]["notes"] == [RPM_NOTE]
    assert out["e"]["notes"] == [TURN_NOTE] and out["e"]["shot"]["turn"] is None
    assert "played" not in out["e"]["shot"]
    assert out["hit"]["shot"]["kind"] == "hit" and out["hit"]["notes"] == [NORMAL_NOTE]
    assert out["gone"]["shot"]["kind"] == "draw" and HACK_NOTE in out["gone"]["notes"]
    assert NORMAL_NOTE not in out["gone"]["notes"]
    assert sorted(out["known"]) == sorted([
        RPM_NOTE, TURN_NOTE, HACK_NOTE, NORMAL_NOTE, HOUSE_NOTE, "Line not recorded.",
        "The stone this rock hit isn't in the house before it: shown as a draw along its line.",
        "Thrown left-handed: set as a right-hander's in-turn, which curls the same way.",
        "Thrown left-handed: set as a right-hander's out-turn, which curls the same way."])


def test_try_state_names_the_turn_as_the_game_page_does():
    """Final review M6: `played` is line.mjs turnName, from the thrower's hack; `turn` stays the
    curl's, as a right-hander would throw it."""
    out = run_js(TRY, TRY_PRELUDE + """
      const { s } = drawRock();
      const flip = { left: 'right', right: 'left' };
      out({ curl: turnOf(s), right: shotToTry(s, {}).shot,
            left: shotToTry({ ...s, hack: { ...s.hack, side: flip[hackOf(s)] } }, {}).shot });""")
    rh = {"right": "in", "left": "out"}[out["curl"]]
    assert out["right"]["turn"] == rh and out["right"]["played"] == f"{rh}-turn"
    assert out["left"]["turn"] == rh and out["left"]["played"] == f"{ {'in': 'out', 'out': 'in'}[rh]}-turn"


def test_try_state_for_a_hit_whose_target_is_not_in_the_house():
    out = run_js(TRY, TRY_PRELUDE + """
      const { s } = hitRock();
      out(shotToTry({ ...s, stones_before: [] }, { houseKnown: true }));""")
    assert out["shot"]["kind"] == "draw" and "target" not in out["shot"] and "impact" not in out["shot"]
    assert "The stone this rock hit isn't in the house before it: shown as a draw along its line." in out["notes"]


def test_try_link_round_trips_and_refuses_junk():
    out = run_js(TRY, TRY_PRELUDE + """
      const { s } = hitRock();
      const st = shotToTry(s, { fromUrl: '/g/x/#e=1&s=1', label: 'End 1 \\u00b7 Rock 1 (r\\u00e9d)', houseKnown: true });
      const enc = encodeTry(st);
      const b64 = o => Buffer.from(JSON.stringify(o)).toString('base64url');
      out({ ok: decodeTry('#shot=' + enc), same: JSON.stringify(decodeTry('#shot=' + enc)) === JSON.stringify(st),
            bare: decodeTry(enc), key: decodeTry('shot=' + enc), enc,
            junk: [decodeTry('#shot=%%%'), decodeTry('#shot='), decodeTry(''), decodeTry(undefined),
                   decodeTry('#shot=' + b64({ ...st, v: 2 })), decodeTry(b64({ v: 1, house: [] })),
                   decodeTry(b64({ v: 1, shot: {} })), decodeTry(b64([1])), decodeTry('#e=1&s=2')] });""")
    assert out["same"] and out["ok"] and out["bare"] == out["ok"] == out["key"]
    assert out["ok"]["from"]["label"].endswith("(réd)")
    assert set(out["enc"]) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
    assert out["junk"] == [None] * 9


# ---- Task 5 of "Try this shot": the simulator page opened from a hand-over (hitsim-ui.mjs) ----

SETUP = ["hitsim.mjs", "hitsim-throw.mjs", "hitsim-draw.mjs", "hitsim-ui.mjs"]
LEFT_OUT = "A stone outside the area that can be set up was left out."
TRY_HIT = {"v": 1, "from": {"url": "/g/s_1/#e=3&s=6", "label": "End 4 · Rock 7 (red)"},
           "house": [["r", 0.12, -0.31], ["y", -0.84, 1.02], ["y", 0.9, 2.5]],
           "shot": {"color": "red", "split": 12.54, "turn": "in", "rpm": 11.4,
                    "kind": "hit", "target": 1, "impact": 1.274},
           "after": [["y", -1.1, -1.5], ["r", -0.5, 0.6], ["y", 0.9, 2.5]],
           "notes": ["The house before this rock isn't known."]}


def setup(state):
    return run_js(SETUP, f"out(setupFromTry({json.dumps(state)}, SEED));")


def test_setup_from_try_for_a_hit():
    s = setup(TRY_HIT)
    assert s["mode"] == "hit"
    assert [(t["color"], t["x"], t["y"]) for t in s["stones"]] == [
        ("red", 0.12, -0.31), ("yellow", -0.84, 1.02), ("yellow", 0.9, 2.5)]
    assert len({t["id"] for t in s["stones"]}) == 3
    assert s["targetId"] == s["stones"][1]["id"] and s["impactAngle"] == 1.274
    assert s["ghosts"] == [{"color": "yellow", "x": -1.1, "y": -1.5}, {"color": "red", "x": -0.5, "y": 0.6},
                           {"color": "yellow", "x": 0.9, "y": 2.5}]
    assert (s["color"], s["split"], s["turn"], s["rpm"]) == ("red", 12.54, "in", 11.4)
    assert s["from"] == TRY_HIT["from"]
    assert s["notes"] == TRY_HIT["notes"]
    assert s["asPlayed"] == "The shot as played: red, 12.5 s, in-turn 11 rpm."


def test_setup_from_try_drops_what_cannot_be_set_up():
    """Review Focus 3: a stone past the hog and one of two overlapping stones are left out, the rest
    kept where they were, with one note; a hit on a stone left out becomes a draw on its line."""
    st = {**TRY_HIT, "house": [["r", 0.3, 7.0], ["y", 0.0, 0.0], ["r", 0.1, 0.0], ["y", 1.0, 1.0]],
          "shot": {**TRY_HIT["shot"], "target": 2, "lineX": 0.31}, "notes": []}
    s = setup(st)
    assert [(t["color"], t["x"], t["y"]) for t in s["stones"]] == [("yellow", 0.0, 0.0), ("yellow", 1.0, 1.0)]
    assert s["notes"].count(LEFT_OUT) == 1
    assert s["mode"] == "draw" and s["targetId"] is None and s["lineX"] == 0.31
    # the first of the pair is kept; touching stones measured a little inside 2R both stay
    touching = setup({**st, "house": [["y", 0.0, 0.0], ["r", 0.27, 0.0]],
                      "shot": {**TRY_HIT["shot"], "target": 1}})
    assert len(touching["stones"]) == 2 and LEFT_OUT not in touching["notes"]
    assert touching["mode"] == "hit" and touching["targetId"] == touching["stones"][1]["id"]
    # final review M1: a frozen pair read 12 cm too close (2R is 0.284 m) stays, the later stone
    # nudged out to touching; 15 cm is the limit, so the pair above (18 cm) still loses one
    frozen = setup({**st, "house": [["y", 0.0, 0.0], ["r", 0.164, 0.0]],
                    "shot": {**TRY_HIT["shot"], "target": 1}})
    assert LEFT_OUT not in frozen["notes"] and frozen["mode"] == "hit"
    assert [(t["x"], t["y"]) for t in frozen["stones"]] == [(0.0, 0.0), (pytest.approx(0.284), 0.0)]


def test_setup_from_try_resolves_a_through_point():
    st = {**TRY_HIT, "shot": {"color": "yellow", "split": 14, "turn": "out", "rpm": 12, "kind": "draw",
                              "through": [0.5, 3.0]}}
    out = run_js(SETUP, f"""const st = {json.dumps(st)};
      const s = setupFromTry(st, SEED);
      out({{s, want: lineXFrom({{x: 0.5, y: 3.0}}, 14, 'out', 12, SEED),
            beyond: setupFromTry({{...st, shot: {{...st.shot, through: [0.5, -40]}}}}, SEED).lineX,
            given: setupFromTry({{...st, shot: {{...st.shot, through: undefined, lineX: -0.4}}}}, SEED).lineX,
            none: setupFromTry({{...st, shot: {{...st.shot, through: undefined}}}}, SEED).lineX}});""")
    s = out["s"]
    assert s["mode"] == "draw" and s["targetId"] is None
    assert s["lineX"] == pytest.approx(out["want"]) and s["lineX"] != 0.5
    assert out["beyond"] == 0.5          # the run never gets that deep: its x
    assert out["given"] == -0.4 and out["none"] == 0


def test_setup_from_try_fills_in_what_was_not_recorded():
    """No split: a draw opens at Hack (12.5 s), a hit at Normal (9.5 s), the user's call of 12/01,
    and the page's own split note says which; one it was handed (here a stale Normal on a draw) is
    dropped. A hit whose target is left out opens as a draw, so at Hack."""
    st = {"v": 1, "house": [], "shot": {"color": "yellow", "split": None, "turn": None, "rpm": None, "kind": "draw"},
          "after": [], "notes": [TURN_NOTE, RPM_NOTE, NORMAL_NOTE]}
    s = setup(st)
    assert (s["color"], s["split"], s["turn"], s["rpm"]) == ("yellow", 12.5, "in", 10)
    assert s["mode"] == "draw" and s["lineX"] == 0 and s["from"] is None and s["stones"] == []
    assert s["notes"] == [TURN_NOTE, RPM_NOTE, HACK_NOTE] and s["ghosts"] == []
    hit = setup({**TRY_HIT, "shot": {**TRY_HIT["shot"], "split": None}, "notes": []})
    assert hit["mode"] == "hit" and hit["split"] == 9.5 and hit["notes"] == [NORMAL_NOTE]
    assert hit["asPlayed"] == "The shot as played: red, in-turn 11 rpm."
    gone = setup({**TRY_HIT, "house": [["y", 0.3, 7.0]], "shot": {**TRY_HIT["shot"], "split": None, "target": 0},
                  "notes": [NORMAL_NOTE]})
    assert gone["mode"] == "draw" and gone["split"] == 12.5
    assert HACK_NOTE in gone["notes"] and NORMAL_NOTE not in gone["notes"]


def test_setup_from_try_bounds_a_crafted_link():
    """Final review I1: the link can be crafted, and a split of 0 or near it put the weight map's
    rest at -inf or billions of metres, which froze the page in planDraw, planThrow or (through a
    `through` point) setupFromTry itself. Each case is set up and planned well inside a second."""
    draw = {**TRY_HIT, "shot": {"color": "red", "split": 14, "turn": "in", "rpm": 10, "kind": "draw", "lineX": 0.2},
            "notes": []}
    hit = {**TRY_HIT, "notes": []}
    cases = {f"hit-{v}": {**hit, "shot": {**hit["shot"], "split": v}} for v in (0, 0.001, -5, 1e9)}
    cases.update({f"draw-{v}": {**draw, "shot": {**draw["shot"], "split": v}} for v in (0, 0.001, -5, 1e9)})
    cases.update({
        "through-split-0": {**draw, "shot": {**draw["shot"], "split": 0, "lineX": None, "through": [0.5, 3.0]}},
        "rpm": {**draw, "shot": {**draw["shot"], "rpm": 1e6}},
        "lineX": {**draw, "shot": {**draw["shot"], "lineX": 1e6}},
        "lineX-neg": {**draw, "shot": {**draw["shot"], "lineX": -1e6}},
        "through-off": {**draw, "shot": {**draw["shot"], "lineX": None, "through": [1e6, 3.0]},
                        "notes": ["Line not recorded."]},
    })
    # 20,000 rows (built in node: too long for a command line), 30 cm apart and 14 to a row, so
    # the first 16 all fit
    out = run_js(SETUP, f"""const cases = {json.dumps(cases)};
      const rows = Array.from({{ length: 20000 }}, (_, i) =>
        [i % 2 ? 'r' : 'y', Math.round((-2 + (i % 14) * 0.3) * 100) / 100, Math.round((-1.5 + Math.floor(i / 14) * 0.3) * 100) / 100]);
      cases.rows = {{ ...cases['hit-0'], shot: {json.dumps(hit["shot"])}, house: rows, after: rows }};
      const res = {{}};
      for (const [k, st] of Object.entries(cases)) {{
        const t0 = performance.now();
        const s = setupFromTry(st, SEED);
        const plan = s.mode === 'draw'
          ? planDraw({{ color: s.color, lineX: s.lineX, split: s.split, turn: s.turn, rpm: s.rpm }}, SEED)
          : planThrow({{ color: s.color, targetId: s.targetId, impactAngle: s.impactAngle, split: s.split,
                        turn: s.turn, rpm: s.rpm }}, s.stones, SEED);
        res[k] = {{ ms: performance.now() - t0, s, invalid: plan.invalid ?? null }};
      }}
      out(res);""")
    for k, r in out.items():
        assert r["ms"] < 1000, (k, r["ms"])
    for v in ("0", "0.001", "-5", "1000000000.0"):
        h, d = out[f"hit-{v}"]["s"], out[f"draw-{v}"]["s"]
        assert h["mode"] == "hit" and h["split"] == 9.5 and h["notes"] == [NORMAL_NOTE], v
        assert d["mode"] == "draw" and d["split"] == 12.5 and d["notes"] == [HACK_NOTE], v
        assert h["asPlayed"] == "The shot as played: red, in-turn 11 rpm.", v
    t = out["through-split-0"]["s"]
    assert t["split"] == 12.5 and abs(t["lineX"]) <= 2.4 and t["lineX"] != 0.5 and t["notes"] == [HACK_NOTE]
    assert out["rpm"]["s"]["rpm"] == 30 and out["rpm"]["s"]["asPlayed"].endswith("in-turn 30 rpm.")
    assert out["lineX"]["s"]["lineX"] == 2.4 and out["lineX-neg"]["s"]["lineX"] == -2.4
    off = out["through-off"]["s"]
    assert off["lineX"] == 0 and off["notes"] == ["Line not recorded."]
    many = out["rows"]["s"]
    assert len(many["stones"]) == 16 and len(many["ghosts"]) == 16 and many["notes"] == [LEFT_OUT]
    assert many["mode"] == "hit"


def test_speed_after_is_bounded():
    """Final review I1, belt and braces: a distance that isn't finite is 0, and an absurd one
    still finishes."""
    out = run_js(THROW, """const t0 = performance.now();
      const far = speedAfter(0, -2.6e9, SEED.ice);
      out({ ms: performance.now() - t0, far: typeof far,
            bad: [speedAfter(NaN, 1, SEED.ice), speedAfter(1, NaN, SEED.ice), speedAfter(Infinity, 1, SEED.ice),
                  speedAfter(1, -Infinity, SEED.ice)],
            zero: speedAt(0, 6.4, SEED) });""")
    assert out["ms"] < 1000 and out["far"] == "number"
    assert out["bad"] == [0, 0, 0, 0] and out["zero"] == 0


def test_setup_from_try_back_link_stays_on_the_site():
    """The hand-over travels in a shareable link: a back link off this site is dropped."""
    out = run_js(SETUP, f"""const st = {json.dumps(TRY_HIT)};
      const at = url => setupFromTry({{...st, from: {{url, label: 'x'}}}}, SEED, 'https://curling.example').from;
      out([at('/g/s_1/#e=3&s=6'), at('https://curling.example/s/abc/#e=1&s=2'), at('https://evil.example/s/abc/'),
           at('//evil.example/x'), at('/\\\\evil.example'), at('javascript:alert(1)'), at('/\\t/evil.example'), at(7),
           setupFromTry({{...st, from: null}}, SEED).from]);""")
    assert out[0] == {"url": "/g/s_1/#e=3&s=6", "label": "x"}
    assert out[1] == {"url": "https://curling.example/s/abc/#e=1&s=2", "label": "x"}
    assert out[2:] == [None] * 7


def test_setup_from_try_shows_only_its_own_words():
    """Final review M3: the notes and the label come from a link anyone can write. Only tryshot.mjs's
    notes are shown (each once), and the label is cut to 80 characters (whole ones)."""
    label = "é" * 79 + "\U0001F600" + "x" * 50
    s = setup({**TRY_HIT, "from": {"url": "/g/s_1/", "label": label},
               "notes": ["Call 555-0100 to claim your prize", "Line not recorded.", "Line not recorded.", 7,
                         HOUSE_NOTE, "Spin not recorded: in-turn, 10 rpm."]})
    assert s["notes"] == ["Line not recorded.", HOUSE_NOTE]
    assert s["from"]["label"] == "é" * 79 + "\U0001F600"


def test_setup_from_try_for_a_left_hander():
    """Final review M6: the as-played line names the turn as the game page does (from the hack);
    the page's turn stays the curl's, and a left-hander's rock says so in a note."""
    out = run_js(TRY + SETUP, TRY_PRELUDE + """
      const { s } = drawRock();
      const flip = { left: 'right', right: 'left' };
      const rh = shotToTry(s, {}), lh = shotToTry({ ...s, hack: { ...s.hack, side: flip[hackOf(s)] } }, {});
      const bare = { ...rh, shot: { ...rh.shot, played: undefined } };
      out({ rh: setupFromTry(rh, SEED), lh: setupFromTry(lh, SEED), bare: setupFromTry(bare, SEED),
            rhShot: rh.shot, lhShot: lh.shot });""")
    turn = out["rhShot"]["turn"]
    other = {"in": "out", "out": "in"}[turn]
    assert out["rh"]["asPlayed"] == out["bare"]["asPlayed"] and f" {turn}-turn " in out["rh"]["asPlayed"]
    assert not any(n.startswith("Thrown left-handed") for n in out["rh"]["notes"])
    assert out["lhShot"]["played"] == f"{other}-turn" and f" {other}-turn " in out["lh"]["asPlayed"]
    assert out["lh"]["turn"] == out["rh"]["turn"] == turn
    assert f"Thrown left-handed: set as a right-hander's {turn}-turn, which curls the same way." in out["lh"]["notes"]


def test_as_played_line():
    out = run_js(SETUP, """out([asPlayedLine({color: 'red', split: 12.54, turn: 'in', rpm: 11.4, kind: 'hit'}),
                               asPlayedLine({color: 'yellow', split: null, turn: null, rpm: null, kind: 'draw'}),
                               asPlayedLine({color: 'yellow', split: 14, turn: 'out', rpm: null, kind: 'draw'})]);""")
    assert out[0] == "The shot as played: red, 12.5 s, in-turn 11 rpm."
    assert out[1] == "The shot as played: yellow."
    assert out[2] == "The shot as played: yellow, 14.0 s, out-turn."


SIGNIN = Path(__file__).resolve().parents[1] / "frontend/site/signinState.mjs"


def test_sign_in_keeps_the_shot():
    """Review Focus 1: the emailed-link flow stores pathname + search + hash through safeNext."""
    proc = subprocess.run([node, "--input-type=module", "-e",
                           f"const S = await import({SIGNIN.as_uri()!r});"
                           "console.log(JSON.stringify(S.safeNext('/hits/try#shot=abc_-')));"],
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout.strip()) == "/hits/try#shot=abc_-"


# ---- Task 6 of "Try this shot": the back link from the game page ----

def test_try_back_link_never_carries_edit_access():
    """An edit-access chart (/c/) goes back to its view-only /s/ address, as a path (the
    simulator keeps a site path or a same-origin URL, and the server's public base can differ
    from the origin it is served on); a game or share page goes back to itself."""
    out = run_js(["line.mjs", "tryshot.mjs"], """
      const h = '#e=3&s=6';
      out([
        tryFromUrl('/c/abc/', h, { share_url: 'https://x/s/def/' }),
        tryFromUrl('/c/abc/', h, { share_url: '/s/def/' }),
        tryFromUrl('/c/abc/', h, {}),
        tryFromUrl('/c/abc/', h, null),
        tryFromUrl('/c/abc/', '', { share_url: 'https://x/s/def/#e=1&s=1' }),
        tryFromUrl('/g/s_1/', h, {}),
        tryFromUrl('/s/def/', h, { share_url: 'https://x/s/def/' }),
      ]);""")
    assert out == ["/s/def/#e=3&s=6", "/s/def/#e=3&s=6", None, None, "/s/def/",
                   "/g/s_1/#e=3&s=6", "/s/def/#e=3&s=6"]


# ---- The rock slider (spec 2026-12-02): the strike point as a signed rock value (hitsim-ui.mjs) ----
# 100 - |value| is how much rock; a negative value strikes the target's left side.

AIM_LINES = "const LINES = [{split: 9.5, turn: 'in', rpm: 10}, {split: 7.5, turn: 'out', rpm: 10}, {split: 12.5, turn: 'in', rpm: 0}];\n"


def test_aim_round_trips_every_step():
    out = run_js(UI, AIM_LINES + """
      let bad = 0;
      for (const line of LINES) for (let v = -99; v <= 99; v++) {
        if (aimOf({impactAngle: impactFor(v, line, SEED), ...line}, SEED).value !== v) bad++;
      }
      out(bad);""")
    assert out == 0


def test_aim_agrees_with_plan_throw():
    out = run_js(UI, """
      const line = {split: 9.5, turn: 'in', rpm: 10}, T = [{id: 'T', color: 'yellow', x: 0.2, y: 0.3}];
      out([-99, -50, -26, -1, 0, 1, 26, 50, 99].map(v => {
        const p = planThrow({color: 'red', targetId: 'T', impactAngle: impactFor(v, line, SEED), ...line}, T, SEED);
        return {v, invalid: p.invalid ?? null, rock: p.invalid ? null : Math.round(p.rockCovered * 100)};
      }));""")
    for r in out:
        assert r["invalid"] is None, r
        assert r["rock"] == 100 - abs(r["v"]), r


def test_aim_sides():
    out = run_js(UI, AIM_LINES + """
      const line = LINES[0], at = v => impactFor(v, line, SEED), aim = v => aimOf({impactAngle: at(v), ...line}, SEED);
      out({left: Math.cos(at(-40)), right: Math.cos(at(40)), l: aim(-40), r: aim(40), full: aim(0), AIM_MAX});""")
    assert out["left"] < 0 < out["right"]
    assert out["l"] == {"value": -40, "pct": 60, "side": "left"}
    assert out["r"] == {"value": 40, "pct": 60, "side": "right"}
    assert out["full"] == {"value": 0, "pct": 100, "side": None}
    assert out["AIM_MAX"] == 99


def test_aim_of_the_far_side_is_null():
    out = run_js(UI, AIM_LINES + "out(aimOf({impactAngle: -Math.PI / 2, ...LINES[0]}, SEED));")
    assert out is None


def test_keep_cut_keeps_rock_and_side():
    out = run_js(UI, """
      const from = {split: 9.5, turn: 'in', rpm: 10}, to = {split: 12.5, turn: 'out', rpm: 15};
      const kept = [-80, -26, 0, 26, 80].map(v =>
        aimOf({impactAngle: keepCut(impactFor(v, from, SEED), from, to, SEED), ...to}, SEED).value);
      const a = impactFor(-26, from, SEED);
      out({kept, moved: Math.abs(keepCut(a, from, to, SEED) - a)});""")
    assert out["kept"] == [-80, -26, 0, 26, 80]
    assert out["moved"] > 0.01          # in-turn to out-turn flips the heading: the point turns
