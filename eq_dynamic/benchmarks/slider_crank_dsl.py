"""Benchmark 4: Closed-Loop Planar Slider-Crank Mechanism Compiled Purely from JSON DSL.

Verifies:
  1. Closed-loop `loop_closure` constraint inside `core/dsl_compiler.py`.
  2. Exact kinematic piston displacement x_P(q1) = L1*cos(q1) + sqrt(L2^2 - (L1*sin(q1))^2).
  3. Energy conservation (dE/dt = 0) and zero loop-closure drift over full crank revolutions.
  4. Automatic extraction of wrist-pin & crank-pin reaction forces + FEM CSV export.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import compile_dsl_to_model, generate_report, simulate_model, verify_model


def main() -> None:
    L1, L2 = 0.12, 0.30
    spec = {
        "name": "Closed-Loop Slider-Crank Mechanism (DSL)",
        "description": "Planar crank (L1=0.12m) + connecting rod (L2=0.30m) + reciprocating piston (m=2.0kg) compiled from JSON DSL.",
        "gravity": 9.81,
        "t_span": [0.0, 2.0],
        "coords": [
            {"name": "q1", "q0": 0.5, "u0": 10.0},
            {"name": "q2", "q0": -0.2, "u0": 0.0},
            {"name": "x_p", "q0": 0.38, "u0": 0.0},
        ],
        "joints": [
            {"name": "O", "type": "fixed", "x": 0.0, "y": 0.0},
            {"name": "crank", "type": "pin_rod", "parent": "O", "coord": "q1", "length": L1, "angle_zero": "right"},
            {"name": "conrod", "type": "pin_rod", "parent": "crank", "coord": "q2", "length": L2, "angle_zero": "right"},
            {"name": "piston_pt", "type": "slider_x", "parent": "O", "coord": "x_p"},
        ],
        "bodies": [
            {"name": "crank_body", "type": "rod", "joint": "crank", "mass": 0.6},
            {"name": "conrod_body", "type": "rod", "joint": "conrod", "mass": 1.0},
            {"name": "piston", "type": "particle", "at": "piston_pt", "mass": 2.0},
        ],
        "elements": [
            {
                "type": "loop_closure",
                "point_a": "conrod",
                "point_b": "piston_pt",
                "dependent_coords": ["q2", "x_p"],
                "axes": ["x", "y"],
                "extract_reaction": True,
            }
        ],
        "extract_pin_reactions": ["crank", "conrod"],
    }

    model = compile_dsl_to_model(spec)
    sim = simulate_model(model)
    verif = verify_model(model, sim)
    print(verif.summary_text())
    assert verif.passed

    # Exact closed-form piston kinematics check: x_p = L1*cos(q1) + sqrt(L2^2 - (L1*sin(q1))^2)
    q1 = sim.q[:, 0]
    x_p_sim = sim.q[:, 2]
    x_p_exact = L1 * np.cos(q1) + np.sqrt(L2**2 - (L1 * np.sin(q1)) ** 2)
    max_kin_err = float(np.max(np.abs(x_p_sim - x_p_exact)))
    print(f"\n=== Exact Slider-Crank Piston Kinematics Cross-Check ===")
    print(f"  max |x_p(sim) - x_p(exact)| = {max_kin_err:.3e} m")
    assert max_kin_err < 1e-8

    out_dir = ROOT / "outputs" / "slider_crank_dsl"
    report_path = generate_report(model, sim, verif, out_dir)
    csv_path = out_dir / "reactions_and_motion.csv"
    assert csv_path.exists()
    print(f"PASS Benchmark 4! Report: {report_path}")
    print(f"FEM CSV exported: {csv_path}")


if __name__ == "__main__":
    main()
