"""The hit simulator's pure-JS engine (frontend/core/hitsim-*.mjs), in node.
Task 1: the seed parameters and the contact model (equal stones, normal
restitution that falls with the cut, Coulomb-capped friction with the gear
effect). Sheet frame: x right, y up-sheet; w > 0 turns x toward y."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[1] / "frontend/core"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node is not installed")

CONTACT = ["hitsim-params.mjs", "hitsim-contact.mjs"]


def run_js(modules, body: str):
    """Import each named frontend/core module onto globalThis, run `body`
    (which calls out(value)), and return the JSON it printed last."""
    imports = "".join(
        f"Object.assign(globalThis, await import({(CORE / m).as_uri()!r}));\n" for m in modules)
    script = imports + "function out(v){ console.log(JSON.stringify(v)); }\n" + body
    proc = subprocess.run([node, "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_e_for_cut():
    out = run_js(CONTACT, "out([0, Math.PI/6, Math.PI/2].map(c => eFor(c, PARAMS.contact)))")
    assert out == pytest.approx([0.90, 0.84, 0.78])


def test_params_seed_shape():
    p = run_js(CONTACT, "out(PARAMS)")
    assert p["version"] == "seed" and p["fitted"] is False and p["data"] is None and p["check"] is None
    assert p["stone"] == {"R": 0.142}
    assert p["ice"] == {"c0": 0.075, "c1": 0.012, "v1": 0.05, "k1": 0.004, "v2": 0.15,
                        "wSat": 0.5, "spinDecay": 0}
    assert p["contact"] == {"eFull": 0.90, "eThin": 0.78, "kappa": 0.5, "mu": 0.3}
    assert p["throw"] == {"spinFactor": 1.0, "weight": {"c0": -0.45, "c1": 1.0, "c2": 0.04},
                          "heading": {"h0": 1.5, "h1": 0}}


def test_head_on_shooter_keeps_one_minus_e_over_two():
    out = run_js(CONTACT, """const a={x:0,y:0.284,vx:0,vy:-2,w:0}, b={x:0,y:0,vx:0,vy:0,w:0};
                             const r = collide(a,b,PARAMS); out({a,b,r});""")
    assert out["a"]["vy"] == pytest.approx(-0.1)      # -2 * (1 - 0.9) / 2
    assert out["b"]["vy"] == pytest.approx(-1.9)
    assert out["a"]["vx"] == pytest.approx(0) and out["b"]["vx"] == pytest.approx(0)
    assert out["r"]["Jn"] == pytest.approx(1.9) and out["r"]["Jt"] == pytest.approx(0)
    assert out["r"]["slipped"] is False


def test_momentum_and_angular_momentum_conserved():
    out = run_js(CONTACT, """
      let s = 12345;
      const rnd = () => { s = (s * 1664525 + 1013904223) % 4294967296; return s / 4294967296; };
      const { R } = PARAMS.stone, { kappa } = PARAMS.contact;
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
        const r = collide(a, b, PARAMS);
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
                             const r = collide(a,b,PARAMS); out({a,b,r,R:PARAMS.stone.R,k:PARAMS.contact.kappa});""")
    a, b, r = out["a"], out["b"], out["r"]
    assert b["vx"] > 0                                  # dragged toward +x by the shooter's front edge
    assert a["vx"] < 0
    dwa, dwb = a["w"] - 1.0, b["w"] - 0.0
    assert dwa == pytest.approx(dwb) and dwa < 0
    assert abs(dwa) == pytest.approx(abs(r["Jt"]) / (out["k"] * out["R"]))
    assert r["slipped"] is False and r["Jt"] > 0


def test_slip_caps_at_mu_jn():
    out = run_js(CONTACT, """const a={x:0,y:0.284,vx:0,vy:-2,w:50}, b={x:0,y:0,vx:0,vy:0,w:0};
                             out({r: collide(a,b,PARAMS)});""")
    r = out["r"]
    assert r["slipped"] is True
    assert abs(r["Jt"]) == pytest.approx(0.3 * r["Jn"])


def test_separating_stones_do_not_collide():
    out = run_js(CONTACT, """const a={x:0,y:0.284,vx:0.1,vy:-0.2,w:1}, b={x:0,y:0,vx:0,vy:-1,w:-2};
                             const before = JSON.stringify([a,b]);
                             const r = collide(a,b,PARAMS);
                             out({r, same: JSON.stringify([a,b]) === before});""")
    assert out["r"] is None and out["same"] is True


# An oblique hit with a known answer. b sits at the origin at rest; a comes
# straight down-sheet (vy = -2) from b's -x side, offset R in x (a 30 degree
# cut, sin cut = R / 2R). So n (a to b) = (0.5, -sqrt(3)/2), pointing at -60
# degrees, and t = (-n.y, n.x) = (sqrt(3)/2, 0.5). The shooter's velocity along
# t is -2 * 0.5 = -1, so the slide (w = 0) is negative: Jt < 0, and b is
# dragged along -t, toward the shooter's path (-90 degrees).
OBLIQUE = """const R = PARAMS.stone.R, c = Math.sqrt(3);
  const hit = (wa) => { const a={x:-R,y:c*R,vx:0,vy:-2,w:wa}, b={x:0,y:0,vx:0,vy:0,w:0};
                        const r = collide(a,b,PARAMS); return {a,b,r}; };"""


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
  while ((s.vx !== 0 || s.vy !== 0) && n++ < 5e6) { iceStep(s, dt, PARAMS.ice); t += dt; }
  return {s, t};
};"""


def test_no_spin_runs_straight_and_stops_where_the_law_says():
    import numpy as np
    ice = run_js(ICE, "out(PARAMS.ice)")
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
      const before = JSON.stringify(s); iceStep(s, 0.002, PARAMS.ice);
      out({s, again: JSON.stringify(s) === before, V_STOP});""")
    assert out["V_STOP"] == 0.005
    assert out["s"]["vx"] == 0 and out["s"]["vy"] == 0 and out["s"]["w"] == 0
    assert out["again"] is True


def test_curl_is_a_quarter_turn_from_the_heading_for_any_heading():
    # For heading u, w > 0 pushes toward (-uy, ux) (u = -y gives +x, as above):
    # +x heading curls to +y, +y heading to -x, a diagonal to its left-hand side.
    out = run_js(ICE, """
      const run = (ang, w) => {
        const u = {x: Math.cos(ang), y: Math.sin(ang)};
        const s = {x: 0, y: 0, vx: 2 * u.x, vy: 2 * u.y, w};
        let n = 0;
        while ((s.vx !== 0 || s.vy !== 0) && n++ < 5e6) iceStep(s, 0.002, PARAMS.ice);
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
