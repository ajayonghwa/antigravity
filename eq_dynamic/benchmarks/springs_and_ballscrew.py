"""Benchmark 5: Helical Spring, Leaf Spring (3 Support Types), and Compliant Ball Screw Verification.

Verifies exact closed-form analytical formulas:
  1. Helical spring: k = G*d^4/(8*D^3*Na), Rayleigh effective mass m_s/3,
     natural frequency wn = sqrt(k / (m + m_s/3)), and Wahl peak shear stress.
  2. Leaf spring (cantilever, simply_supported, guided): exact stiffness k,
     Rayleigh-Ritz effective mass (33/140, 17/35, 13/35), natural frequency, and bending stress.
  3. Compliant ball screw: series axial stiffness k_eq = (1/k_s + 1/k_n + 1/k_b)^-1,
     exact axial vibration natural frequency wn = sqrt(k_eq * (1/m + (p/2pi)^2 / J_s)).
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


def test_helical_spring() -> None:
    print("\n=== Test 1: Helical Spring + Mass (Rayleigh m_s/3 + Wahl Stress) ===")
    d_w, D_m, N_a, G_mod, rho = 0.004, 0.032, 10.0, 79.3e9, 7850.0
    m_load = 2.0
    y0_val = 0.015  # 15 mm initial compression

    spec = {
        "name": "Helical Spring-Mass Oscillator (Rayleigh Mass + Wahl Stress)",
        "description": "Steel helical coil spring (d=4mm, D=32mm, Na=10) supporting a 2kg mass.",
        "gravity": 0.0,
        "t_span": [0.0, 0.5],
        "coords": [{"name": "y", "q0": y0_val, "u0": 0.0}],
        "joints": [
            {"name": "O", "type": "fixed", "x": 0.0, "y": 0.0},
            {"name": "mass_pt", "type": "slider_y", "parent": "O", "coord": "y"},
        ],
        "bodies": [{"name": "block", "type": "particle", "at": "mass_pt", "mass": m_load}],
        "elements": [
            {
                "type": "helical_spring",
                "coord": "y",
                "wire_diameter": d_w,
                "mean_diameter": D_m,
                "active_coils": N_a,
                "shear_modulus": G_mod,
                "density": rho,
                "include_spring_mass": True,
            }
        ],
    }

    model = compile_dsl_to_model(spec)
    sim = simulate_model(model)
    verif = verify_model(model, sim)
    print(verif.summary_text())
    assert verif.passed

    k_exact = G_mod * d_w**4 / (8.0 * D_m**3 * N_a)
    m_s = rho * (np.pi * d_w**2 / 4.0) * (np.pi * D_m * N_a)
    wn_exact = np.sqrt(k_exact / (m_load + m_s / 3.0))
    modal = linearize_and_modal(model, op_point={model.q[0]: 0.0, model.u[0]: 0.0})
    wn_sim = modal["modes"][0]["wn_rad_s"]
    rel_err = abs(wn_sim - wn_exact) / wn_exact

    C = D_m / d_w
    K_w = (4 * C - 1) / (4 * C - 4) + 0.615 / C
    tau_exact = K_w * 8.0 * (k_exact * y0_val) * D_m / (np.pi * d_w**3)
    tau_sim = float(np.max(sim.observables["tau_wahl_helical_0"]))
    tau_err = abs(tau_sim - tau_exact) / tau_exact

    print(f"  k={k_exact:.2f} N/m, m_s={m_s*1e3:.1f} g | wn_sim={wn_sim:.4f} vs exact={wn_exact:.4f} rad/s (rel_err={rel_err:.2e})")
    print(f"  Peak Wahl shear stress = {tau_sim/1e6:.2f} MPa vs exact {tau_exact/1e6:.2f} MPa (rel_err={tau_err:.2e})")
    assert rel_err < 1e-10 and tau_err < 1e-6

    generate_report(model, sim, verif, ROOT / "outputs" / "helical_spring_test", modal_info=modal)
    print("PASS Test 1 (Helical Spring)!")


def test_leaf_springs() -> None:
    print("\n=== Test 2: Leaf Springs (Cantilever, Simply Supported, Guided) ===")
    L_b, b_w, h_t, E_mod, rho = 0.25, 0.030, 0.004, 207e9, 7850.0
    m_tip = 0.5
    I_rect = b_w * h_t**3 / 12.0
    m_beam = rho * b_w * h_t * L_b

    cases = [
        ("cantilever", 3.0, 33.0 / 140.0, 6.0),
        ("simply_supported", 48.0, 17.0 / 35.0, 1.5),
        ("guided", 12.0, 13.0 / 35.0, 3.0),
    ]

    for support, k_coeff, m_coeff, sig_coeff in cases:
        spec = {
            "name": f"Leaf Spring ({support})",
            "description": f"Spring steel {support} leaf spring (250x30x4 mm) with 0.5 kg tip mass.",
            "gravity": 0.0,
            "t_span": [0.0, 0.2],
            "coords": [{"name": "y", "q0": 0.005, "u0": 0.0}],
            "joints": [
                {"name": "O", "type": "fixed", "x": 0.0, "y": 0.0},
                {"name": "tip", "type": "slider_y", "parent": "O", "coord": "y"},
            ],
            "bodies": [{"name": "tip_mass", "type": "particle", "at": "tip", "mass": m_tip}],
            "elements": [
                {
                    "type": "leaf_spring",
                    "coord": "y",
                    "support": support,
                    "length": L_b,
                    "width": b_w,
                    "thickness": h_t,
                    "num_leaves": 1,
                    "youngs_modulus": E_mod,
                    "density": rho,
                    "include_beam_mass": True,
                }
            ],
        }
        model = compile_dsl_to_model(spec)
        sim = simulate_model(model)
        verif = verify_model(model, sim)
        assert verif.passed

        k_exact = k_coeff * E_mod * I_rect / L_b**3
        wn_exact = np.sqrt(k_exact / (m_tip + m_coeff * m_beam))
        modal = linearize_and_modal(model, op_point={model.q[0]: 0.0, model.u[0]: 0.0})
        wn_sim = modal["modes"][0]["wn_rad_s"]
        rel_err = abs(wn_sim - wn_exact) / wn_exact

        sig_exact = sig_coeff * (k_exact * 0.005) * L_b / (b_w * h_t**2)
        sig_sim = float(np.max(sim.observables["sigma_bend_leaf_0"]))
        sig_err = abs(sig_sim - sig_exact) / sig_exact

        print(
            f"  [{support:16s}] k={k_exact:9.1f} N/m | fn={wn_sim/(2*np.pi):6.2f} Hz (err={rel_err:.2e}) | "
            f"sigma_max={sig_sim/1e6:6.1f} MPa (err={sig_err:.2e})"
        )
        assert rel_err < 1e-10 and sig_err < 1e-6

        if support == "cantilever":
            generate_report(model, sim, verif, ROOT / "outputs" / "leaf_spring_cantilever", modal_info=modal)
    print("PASS Test 2 (All 3 Leaf Spring Boundary Conditions)!")


def test_compliant_ball_screw() -> None:
    print("\n=== Test 3: Compliant Ball Screw Axial Vibration + Positioning ===")
    Js, m_table = 0.002, 25.0
    lead = 0.010  # 10 mm/rev
    d_s, L_s, E_s = 0.020, 0.60, 207e9
    k_nut, k_brg = 2.0e8, 3.0e8
    k_shaft = E_s * (np.pi * d_s**2 / 4.0) / L_s
    k_eq = 1.0 / (1.0 / k_shaft + 1.0 / k_nut + 1.0 / k_brg)

    # First: undamped modal check (eta=1.0, c=0, no applied torque)
    spec_modal = {
        "name": "Compliant Ball Screw Axial Vibration",
        "description": "Elastic ball screw (d=20mm, L=600mm, lead=10mm) driving 25kg table.",
        "gravity": 0.0,
        "t_span": [0.0, 0.05],
        "coords": [
            {"name": "theta", "q0": 0.0, "u0": 0.0},
            {"name": "x", "q0": 0.0001, "u0": 0.0},
        ],
        "joints": [
            {"name": "O", "type": "fixed", "x": 0.0, "y": 0.0},
            {"name": "screw", "type": "shaft", "coord": "theta"},
            {"name": "table_pt", "type": "slider_x", "parent": "O", "coord": "x"},
        ],
        "bodies": [
            {"name": "screw_rotor", "type": "rotor", "joint": "screw", "inertia": Js},
            {"name": "table", "type": "particle", "at": "table_pt", "mass": m_table},
        ],
        "elements": [
            {
                "type": "ball_screw",
                "rot_coord": "theta",
                "trans_coord": "x",
                "lead": lead,
                "mode": "compliant",
                "screw_diameter": d_s,
                "screw_length": L_s,
                "youngs_modulus": E_s,
                "nut_stiffness": k_nut,
                "bearing_stiffness": k_brg,
                "axial_damping": 0.0,
                "efficiency": 1.0,
            }
        ],
    }

    model = compile_dsl_to_model(spec_modal)
    sim = simulate_model(model)
    verif = verify_model(model, sim)
    print(verif.summary_text())
    assert verif.passed

    s = lead / (2.0 * np.pi)
    wn_exact = np.sqrt(k_eq * (1.0 / m_table + s**2 / Js))
    eq_pt = {q: 0.0 for q in model.q}
    eq_pt.update({u: 0.0 for u in model.u})
    modal = linearize_and_modal(model, op_point=eq_pt)
    wn_modes = sorted([m["wn_rad_s"] for m in modal["modes"] if m["wn_rad_s"] > 1.0])
    wn_sim = wn_modes[0]
    rel_err = abs(wn_sim - wn_exact) / wn_exact
    print(
        f"  Series k_eq={k_eq/1e6:.2f} N/um | Axial mode fn_sim={wn_sim/(2*np.pi):.2f} Hz "
        f"vs exact={wn_exact/(2*np.pi):.2f} Hz (rel_err={rel_err:.2e})"
    )
    assert rel_err < 1e-10
    generate_report(model, sim, verif, ROOT / "outputs" / "compliant_ball_screw_modal", modal_info=modal)
    print("PASS Test 3 (Compliant Ball Screw Axial Mode)!")


if __name__ == "__main__":
    test_helical_spring()
    test_leaf_springs()
    test_compliant_ball_screw()
    print("\nALL BENCHMARK 5 SPRING & BALL SCREW TESTS PASSED!")
