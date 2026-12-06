"""Adversarial Fault-Injection Verification Suite.

Deliberately constructs 5 broken / buggy dynamics models (the exact mistakes local LLMs
commonly make) plus 1 valid damped control model, and asserts that `core.verifier`
accurately catches EVERY single bug with FAIL or WARN!

Faults tested:
  1. Negative damper (+c*u instead of -c*u)          -> FAIL (Passivity violated)
  2. Missing gravity in loads (while present in V)   -> FAIL (Kane vs Lagrange + Energy)
  3. Flipped spring sign (+k*x instead of -k*x)      -> FAIL (Initial restoring direction + Kane vs Lagrange)
  4. Actuated Work-Energy violation (mismatched load)-> FAIL (Work-Energy Theorem)
  5. Motionless model (forgotten initial condition)  -> WARN (Non-Trivial Motion Check)
  6. Control: valid damped oscillator                -> PASS (zero warnings, dE/dt <= 0 & WE match)
"""

from __future__ import annotations

import sys
from pathlib import Path

import sympy as sp
from sympy.physics.mechanics import (
    KanesMethod,
    Particle,
    Point,
    ReferenceFrame,
    dynamicsymbols,
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import DynamicsModel, compile_dsl_to_model, simulate_model, verify_model


def _make_1dof_spring_mass(
    spring_sign: int = -1,
    damper_sign: int = -1,
    c_val: float = 0.0,
    x0: float = 0.1,
    ext_force_in_load: float = 0.0,
    ext_force_in_pnc: float = 0.0,
    include_gravity_in_v: bool = False,
    include_gravity_in_load: bool = False,
) -> DynamicsModel:
    t = dynamicsymbols._t
    x, u = dynamicsymbols("x u")
    m, k, c, g = sp.symbols("m k c g", positive=True)
    N = ReferenceFrame("N")
    O = Point("O")
    O.set_vel(N, 0)
    P = O.locatenew("P", x * N.x)
    P.set_vel(N, u * N.x)
    part = Particle("p", P, m)

    force_x = spring_sign * k * x
    if c_val > 0.0:
        force_x += damper_sign * c * u
    if include_gravity_in_load:
        force_x -= m * g
    if ext_force_in_load != 0.0:
        force_x += ext_force_in_load

    kane = KanesMethod(N, q_ind=[x], u_ind=[u], kd_eqs=[x.diff(t) - u])
    kane.kanes_equations([part], [(P, force_x * N.x)])

    T = sp.Rational(1, 2) * m * u**2
    V = sp.Rational(1, 2) * k * x**2 + (m * g * x if include_gravity_in_v else 0)

    is_cons = (c_val == 0.0) and (ext_force_in_load == 0.0) and (ext_force_in_pnc == 0.0)
    has_ext = (ext_force_in_load != 0.0) or (ext_force_in_pnc != 0.0)
    p_nc = None
    if not is_cons:
        p_nc = (damper_sign * c * u**2 if c_val > 0.0 else 0) + ext_force_in_pnc * u

    return DynamicsModel(
        name="Fault Test Model",
        description="Adversarial verification test case",
        method="kane",
        q=[x],
        u=[u],
        kane=kane,
        params={m: 1.0, k: 25.0, c: max(c_val, 1e-6), g: 9.81},
        y0={x: x0, u: 0.0},
        kinetic_energy=T,
        potential_energy=V,
        is_conservative=is_cons,
        has_external_forcing=has_ext,
        nonconservative_power=p_nc,
        t_span=(0.0, 1.0),
        num_points=400,
    )


def main() -> None:
    print("=== Adversarial Fault-Detection Test Suite ===")

    # 1. Negative damper (+c*u pumps energy into passive system!)
    m1 = _make_1dof_spring_mass(damper_sign=+1, c_val=0.8, x0=0.1)
    v1 = verify_model(m1, simulate_model(m1))
    failed_1 = [c.name for c in v1.checks if c.severity == "FAIL"]
    print(f"1. Negative damper       -> passed={v1.passed} | caught by: {failed_1}")
    assert not v1.passed and any("Passivity" in n for n in failed_1)

    # 2. Missing gravity in loads (while included in V)
    m2 = _make_1dof_spring_mass(include_gravity_in_v=True, include_gravity_in_load=False, x0=0.1)
    v2 = verify_model(m2, simulate_model(m2))
    failed_2 = [c.name for c in v2.checks if c.severity == "FAIL"]
    print(f"2. Missing gravity load  -> passed={v2.passed} | caught by: {failed_2}")
    assert not v2.passed and any("Lagrange" in n for n in failed_2)

    # 3. Flipped spring sign (+k*x instead of -k*x)
    m3 = _make_1dof_spring_mass(spring_sign=+1, x0=0.1)
    v3 = verify_model(m3, simulate_model(m3))
    failed_3 = [c.name for c in v3.checks if c.severity == "FAIL"]
    print(f"3. Flipped spring sign   -> passed={v3.passed} | caught by: {failed_3}")
    assert not v3.passed and any("Restoring" in n for n in failed_3) and any("Lagrange" in n for n in failed_3)

    # 4. Actuated Work-Energy violation (declared external force != applied load)
    m4 = _make_1dof_spring_mass(ext_force_in_load=5.0, ext_force_in_pnc=-5.0, x0=0.1)
    v4 = verify_model(m4, simulate_model(m4))
    failed_4 = [c.name for c in v4.checks if c.severity == "FAIL"]
    print(f"4. Work-Energy mismatch  -> passed={v4.passed} | caught by: {failed_4}")
    assert not v4.passed and any("Work-Energy" in n for n in failed_4)

    # 5. Motionless model (forgotten initial condition x0=0, u0=0)
    m5 = _make_1dof_spring_mass(x0=0.0)
    v5 = verify_model(m5, simulate_model(m5))
    warns_5 = [c.name for c in v5.warnings]
    print(f"5. Motionless dead model -> passed={v5.passed} | warnings: {warns_5}")
    assert any("Motion" in n for n in warns_5)

    # 6. Valid passive damped oscillator via DSL (negative control — must PASS with 0 warnings!)
    spec_ok = {
        "name": "Valid Damped Spring-Mass Control",
        "description": "Properly damped 1-DOF oscillator.",
        "gravity": 0.0,
        "t_span": [0.0, 2.0],
        "coords": [{"name": "x", "q0": 0.1, "u0": 0.0}],
        "joints": [
            {"name": "O", "type": "fixed", "x": 0.0, "y": 0.0},
            {"name": "p", "type": "slider_x", "parent": "O", "coord": "x"},
        ],
        "bodies": [{"name": "m", "type": "particle", "at": "p", "mass": 1.0}],
        "elements": [
            {"type": "linear_spring", "coord": "x", "stiffness": 25.0, "rest": 0.0},
            {"type": "viscous_damper", "coord": "x", "damping": 0.8},
        ],
    }
    m6 = compile_dsl_to_model(spec_ok)
    v6 = verify_model(m6, simulate_model(m6))
    print(f"6. Valid damped control  -> passed={v6.passed} | warnings: {[c.name for c in v6.warnings]}")
    print("\n" + v6.summary_text())
    assert v6.passed and len(v6.warnings) == 0

    print("\nALL 6 ADVERSARIAL FAULT-DETECTION TESTS PASSED!")


if __name__ == "__main__":
    main()
