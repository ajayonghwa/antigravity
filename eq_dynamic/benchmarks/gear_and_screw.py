"""Benchmark 3: Gear Pair & Lead/Ball Screw Power Transmission Verification (via DSL Compiler).

Verifies all drivetrain building blocks against exact analytical textbook formulas:
  Test A — Motor + Rigid External Gear Pair + Ideal Ball Screw:
           Exact reflected inertia J_eq, angular/linear accelerations, gear mesh torque,
           and axial thrust force F_axial match analytical formulas to < 1e-10!
  Test B — Vertical Trapezoidal Lead Screw (Self-Locking) vs Ball Screw (Backdriving):
           Exact Shigley thread wedge mechanics:
             - Self-locking check (mu > tan(lambda) -> holds load with zero motor torque)
             - Backdriving check (mu < tan(lambda) -> exact downward acceleration)
             - Forward lifting check (exact T_lift = F_a * r_m * tan(lambda + phi))
  Test C — Compliant Gear Mesh Torsional Vibration:
           Exact analytical meshing natural frequency wn = sqrt(k_m * (r1^2/J1 + r2^2/J2))
           verified via modal linearization + energy conservation.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import (
    compile_dsl_to_model,
    generate_report,
    linearize_and_modal,
    simulate_model,
    verify_model,
)


def test_a_motor_gear_ballscrew() -> None:
    print("\n=== Test A: Motor + Rigid Gear (i=3) + Ideal Ball Screw ===")
    Jm, Js, m = 0.001, 0.004, 20.0
    i_ratio = 3.0
    lead = 0.010  # 10 mm/rev
    tau_m = 2.0   # N*m
    F_ext = 200.0 # N opposing -x motion (external mesh moves table in -x for +theta_m)

    spec = {
        "name": "Motor + Gear Reducer (i=3) + Ideal Ball Screw",
        "description": "Motor shaft driving an external 3:1 gear reducer coupled to a 10mm-lead ball screw and 20kg table.",
        "gravity": 0.0,
        "t_span": [0.0, 1.0],
        "coords": [
            {"name": "theta_m", "q0": 0.0, "u0": 0.0},
            {"name": "theta_s", "q0": 0.0, "u0": 0.0},
            {"name": "x", "q0": 0.0, "u0": 0.0},
        ],
        "joints": [
            {"name": "O", "type": "fixed", "x": 0.0, "y": 0.0},
            {"name": "motor_shaft", "type": "shaft", "coord": "theta_m"},
            {"name": "screw_shaft", "type": "shaft", "coord": "theta_s"},
            {"name": "table_pt", "type": "slider_x", "parent": "O", "coord": "x"},
        ],
        "bodies": [
            {"name": "motor", "type": "rotor", "joint": "motor_shaft", "inertia": Jm},
            {"name": "screw", "type": "rotor", "joint": "screw_shaft", "inertia": Js},
            {"name": "table", "type": "particle", "at": "table_pt", "mass": m},
        ],
        "elements": [
            {
                "type": "rigid_gear_pair",
                "coord_1": "theta_m",
                "coord_2": "theta_s",
                "ratio": i_ratio,
                "mesh_type": "external",
                "extract_mesh_torque": True,
            },
            {
                "type": "lead_screw",
                "rot_coord": "theta_s",
                "trans_coord": "x",
                "lead": lead,
                "pitch_radius": 0.012,
                "friction_mu": 0.0,
                "extract_axial_force": True,
            },
            {"type": "applied_torque", "coord": "theta_m", "value": tau_m},
            {"type": "applied_force", "coord": "x", "value": F_ext},
        ],
    }

    model = compile_dsl_to_model(spec)
    sim = simulate_model(model)
    verif = verify_model(model, sim)
    print(verif.summary_text())
    assert verif.passed

    # Exact closed-form analytical comparison
    s = lead / (2.0 * np.pi)
    J_eq = Jm + Js / (i_ratio**2) + m * (s / i_ratio) ** 2
    alpha_m_exact = (tau_m - (s / i_ratio) * F_ext) / J_eq
    a_x_exact = -(s / i_ratio) * alpha_m_exact
    F_axial_exact = m * a_x_exact - F_ext
    T_gear_exact = Jm * alpha_m_exact - tau_m

    err_am = float(np.max(np.abs(sim.u_dot[:, 0] - alpha_m_exact)))
    err_ax = float(np.max(np.abs(sim.u_dot[:, 2] - a_x_exact)))
    err_Fax = float(np.max(np.abs(sim.reactions["F_screw_axial_1"] - F_axial_exact)))
    err_Tg = float(np.max(np.abs(sim.reactions["T_gear_0"] - T_gear_exact)))

    print(f"  Exact J_eq = {J_eq:.6e} kg*m^2 | alpha_m = {alpha_m_exact:.4f} rad/s^2 (err={err_am:.2e})")
    print(f"  Exact a_x  = {a_x_exact:.4f} m/s^2 (err={err_ax:.2e})")
    print(f"  Exact F_axial = {F_axial_exact:.4f} N (err={err_Fax:.2e})")
    print(f"  Exact T_gear  = {T_gear_exact:.4f} N*m (err={err_Tg:.2e})")
    rel_errs = [
        err_am / abs(alpha_m_exact),
        err_ax / abs(a_x_exact),
        err_Fax / abs(F_axial_exact),
        err_Tg / abs(T_gear_exact),
    ]
    print(f"  Max relative error across (alpha_m, a_x, F_axial, T_gear) = {max(rel_errs):.2e}")
    assert max(rel_errs) < 1e-7

    out_dir = ROOT / "outputs" / "gear_ballscrew_drivetrain"
    generate_report(model, sim, verif, out_dir)
    print(f"PASS Test A! Report: {out_dir / 'report.md'}")


def test_b_lead_screw_self_locking_vs_backdriving() -> None:
    print("\n=== Test B: Vertical Lead Screw (Self-Locking) vs Ball Screw (Backdriving) ===")
    Js, m, g = 0.002, 50.0, 9.81
    lead = 0.006  # 6 mm/rev
    rm = 0.012    # 12 mm pitch radius -> tan(lambda) = 0.07958 (4.55 deg)
    Fa = m * g
    tan_lam = lead / (2.0 * np.pi * rm)
    lam = np.arctan(tan_lam)
    s = lead / (2.0 * np.pi)
    J_eq = Js + m * s**2

    def make_vertical_screw(mu: float, tau_motor: float, name: str):
        return {
            "name": name,
            "description": f"Vertical lifting screw (mu={mu}, tau_motor={tau_motor} N*m).",
            "gravity": g,
            "t_span": [0.0, 1.0],
            "coords": [
                {"name": "theta", "q0": 0.0, "u0": 0.0},
                {"name": "y", "q0": 0.0, "u0": 0.0},
            ],
            "joints": [
                {"name": "O", "type": "fixed", "x": 0.0, "y": 0.0},
                {"name": "screw", "type": "shaft", "coord": "theta"},
                {"name": "nut", "type": "slider_y", "parent": "O", "coord": "y"},
            ],
            "bodies": [
                {"name": "screw_rotor", "type": "rotor", "joint": "screw", "inertia": Js},
                {"name": "load", "type": "particle", "at": "nut", "mass": m},
            ],
            "elements": [
                {
                    "type": "lead_screw",
                    "rot_coord": "theta",
                    "trans_coord": "y",
                    "lead": lead,
                    "pitch_radius": rm,
                    "friction_mu": mu,
                    "axial_load_ref": Fa,
                    "w_eps": 0.005,
                    "extract_axial_force": True,
                },
                {"type": "applied_torque", "coord": "theta", "value": tau_motor},
            ],
        }

    # Case 1: ACME Lead Screw (mu = 0.18 > tan(lambda)=0.0796), tau_motor = 0 -> SELF-LOCKING!
    m_lock = compile_dsl_to_model(make_vertical_screw(0.18, 0.0, "ACME Lead Screw (Self-Locking)"))
    sim_lock = simulate_model(m_lock)
    drop_mm = abs(float(sim_lock.q[-1, 1])) * 1e3
    print(f"  [Self-Locking] mu=0.18 > tan(lam)={tan_lam:.4f}, tau=0 -> 1s drop = {drop_mm:.4f} mm (should be ~0)")
    assert drop_mm < 0.05, f"Self-locking failed! Dropped {drop_mm} mm"

    # Case 2: Ball Screw (mu = 0.01 < tan(lambda)=0.0796), tau_motor = 0 -> BACKDRIVES!
    mu_ball = 0.01
    phi_ball = np.arctan(mu_ball)
    m_back = compile_dsl_to_model(make_vertical_screw(mu_ball, 0.0, "Ball Screw (Backdriving)"))
    sim_back = simulate_model(m_back)
    alpha_back_exact = -Fa * rm * np.tan(lam - phi_ball) / J_eq
    alpha_back_sim = float(sim_back.u_dot[-1, 0])
    rel_err_back = abs(alpha_back_sim - alpha_back_exact) / abs(alpha_back_exact)
    print(
        f"  [Backdriving]  mu=0.01 < tan(lam)={tan_lam:.4f}, tau=0 -> "
        f"alpha_sim={alpha_back_sim:.4f} vs exact={alpha_back_exact:.4f} rad/s^2 (rel_err={rel_err_back:.2e})"
    )
    assert rel_err_back < 1e-4

    # Case 3: ACME Screw Forward Lifting with tau = 3.0 N*m > T_lift_threshold
    mu_acme = 0.18
    phi_acme = np.arctan(mu_acme)
    T_lift_req = Fa * rm * np.tan(lam + phi_acme)
    tau_drive = 3.0
    m_lift = compile_dsl_to_model(make_vertical_screw(mu_acme, tau_drive, "ACME Lead Screw (Lifting)"))
    sim_lift = simulate_model(m_lift)
    verif_lift = verify_model(m_lift, sim_lift)
    alpha_lift_exact = (tau_drive - T_lift_req) / J_eq
    alpha_lift_sim = float(sim_lift.u_dot[-1, 0])
    rel_err_lift = abs(alpha_lift_sim - alpha_lift_exact) / abs(alpha_lift_exact)
    print(
        f"  [Forward Lift] T_req={T_lift_req:.4f} N*m, tau={tau_drive} N*m -> "
        f"alpha_sim={alpha_lift_sim:.4f} vs exact={alpha_lift_exact:.4f} rad/s^2 (rel_err={rel_err_lift:.2e})"
    )
    assert verif_lift.passed and rel_err_lift < 1e-4
    out_dir = ROOT / "outputs" / "acme_lead_screw_lifting"
    generate_report(m_lift, sim_lift, verif_lift, out_dir)
    print(f"PASS Test B! Report: {out_dir / 'report.md'}")


def test_c_compliant_gear_mesh_vibration() -> None:
    print("\n=== Test C: Compliant Gear Mesh Torsional Vibration ===")
    J1, J2 = 0.01, 0.04
    r1, r2 = 0.05, 0.10
    km = 5.0e5

    spec = {
        "name": "Compliant Gear Mesh Torsional Vibration",
        "description": "Two spur gears coupled by elastic tooth mesh stiffness km=5e5 N/m (undamped modal check).",
        "gravity": 0.0,
        "t_span": [0.0, 0.05],
        "coords": [
            {"name": "theta1", "q0": 0.01, "u0": 0.0},
            {"name": "theta2", "q0": 0.0, "u0": 0.0},
        ],
        "joints": [
            {"name": "shaft1", "type": "shaft", "coord": "theta1"},
            {"name": "shaft2", "type": "shaft", "coord": "theta2"},
        ],
        "bodies": [
            {"name": "gear1", "type": "rotor", "joint": "shaft1", "inertia": J1},
            {"name": "gear2", "type": "rotor", "joint": "shaft2", "inertia": J2},
        ],
        "elements": [
            {
                "type": "compliant_gear_mesh",
                "coord_1": "theta1",
                "coord_2": "theta2",
                "r1": r1,
                "r2": r2,
                "stiffness": km,
                "damping": 0.0,
                "mesh_type": "external",
            }
        ],
    }

    model = compile_dsl_to_model(spec)
    sim = simulate_model(model)
    verif = verify_model(model, sim)
    print(verif.summary_text())
    assert verif.passed

    eq_pt = {q: 0.0 for q in model.q}
    eq_pt.update({u: 0.0 for u in model.u})
    modal = linearize_and_modal(model, op_point=eq_pt)

    wn_exact = float(np.sqrt(km * (r1**2 / J1 + r2**2 / J2)))
    wn_modes = sorted([m["wn_rad_s"] for m in modal["modes"] if m["wn_rad_s"] > 1.0])
    wn_sim = wn_modes[0]
    rel_err = abs(wn_sim - wn_exact) / wn_exact
    print(
        f"  Exact mesh natural freq = {wn_exact:.4f} rad/s ({wn_exact/(2*np.pi):.2f} Hz) | "
        f"Modal = {wn_sim:.4f} rad/s (rel_err={rel_err:.2e})"
    )
    assert rel_err < 1e-8
    out_dir = ROOT / "outputs" / "compliant_gear_vibration"
    generate_report(model, sim, verif, out_dir, modal_info=modal)
    print(f"PASS Test C! Report: {out_dir / 'report.md'}")


if __name__ == "__main__":
    test_a_motor_gear_ballscrew()
    test_b_lead_screw_self_locking_vs_backdriving()
    test_c_compliant_gear_mesh_vibration()
    print("\nALL BENCHMARK 3 DRIVETRAIN TESTS PASSED!")
