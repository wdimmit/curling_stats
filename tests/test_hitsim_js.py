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
