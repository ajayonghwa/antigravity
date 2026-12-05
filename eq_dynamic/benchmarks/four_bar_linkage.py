"""Benchmark 2: Planar Closed-Loop 4-Bar Linkage (Kane's Method + All 8 Pin Reactions).

Features verified:
  1. Grashof crank-rocker closed-loop mechanism (Ground L0, Crank L1, Coupler L2, Rocker L3).
  2. Holonomic loop-closure constraints (configuration + velocity constraints in KanesMethod).
  3. Baumgarte stabilization for long-horizon zero-drift loop closure.
  4. All 8 pin reaction force components (ROx, ROy, RAx, RAy, RBx, RBy, RDx, RDy) extracted
     directly via Kane's auxiliary generalized speeds.
  5. Independent Newton-Euler cross-check on all 3 individual rigid links (sum F = m*a_G,
     sum M_G = I*alpha) to verify all 8 pin reactions to machine precision!
  6. Linearized modal analysis around the static hanging equilibrium (natural frequency).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import sympy as sp
from scipy.optimize import root
from sympy.physics.mechanics import (
    KanesMethod,
    Point,
    ReferenceFrame,
    RigidBody,
    dynamicsymbols,
    inertia,
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import (
    DynamicsModel,
    generate_report,
    linearize_and_modal,
    simulate_model,
    verify_model,
)


def _plot_four_bar(model: DynamicsModel, sim, out_dir: Path) -> List[str]:
    """Custom geometry snapshots + coupler curve + pin reaction magnitude plot."""
    params = sim.params_used
    L0, L1, L2, L3 = params["L0"], params["L1"], params["L2"], params["L3"]

    q1 = sim.q[:, 0]
    q2 = sim.q[:, 1]
    q3 = sim.q[:, 2]

    # Joint positions over time
    Ax, Ay = L1 * np.cos(q1), L1 * np.sin(q1)
    Bx, By = Ax + L2 * np.cos(q2), Ay + L2 * np.sin(q2)
    # Coupler midpoint P (CoM of link 2)
    Px, Py = Ax + 0.5 * L2 * np.cos(q2), Ay + 0.5 * L2 * np.sin(q2)

    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2))

    # Left: linkage snapshots + trajectories of A, B, coupler midpoint P
    ax = axes[0]
    snap_idx = np.linspace(0, len(sim.t) - 1, 8, dtype=int)
    alphas = np.linspace(0.25, 1.0, len(snap_idx))
    for k, al in zip(snap_idx, alphas):
        xs = [0.0, Ax[k], Bx[k], L0]
        ys = [0.0, Ay[k], By[k], 0.0]
        ax.plot(xs, ys, "-o", color="#1f77b4", alpha=al, linewidth=1.8, markersize=4)
    ax.plot(Ax, Ay, "--", color="#2ca02c", alpha=0.6, label="Pin A (Crank tip)")
    ax.plot(Bx, By, "--", color="#ff7f0e", alpha=0.7, label="Pin B (Rocker tip)")
    ax.plot(Px, Py, "-", color="#d62728", linewidth=1.6, label="Coupler midpoint G2")
    ax.plot([0.0, L0], [0.0, 0.0], "ks-", linewidth=2.5, markersize=7, label="Ground O-D")
    ax.set_title("4-Bar Linkage Motion & Coupler Curve")
    ax.set_xlabel("X [m]")
    ax.set_ylabel("Y [m]")
    ax.axis("equal")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8, loc="best")

    # Right: pin reaction force magnitudes at all 4 joints
    ax2 = axes[1]
    for jname, (fx_k, fy_k) in [
        ("|R_O| (Ground Crank)", ("R_Ox", "R_Oy")),
        ("|R_A| (Crank-Coupler)", ("R_Ax", "R_Ay")),
        ("|R_B| (Coupler-Rocker)", ("R_Bx", "R_By")),
        ("|R_D| (Ground Rocker)", ("R_Dx", "R_Dy")),
    ]:
        mag = np.hypot(sim.reactions[fx_k], sim.reactions[fy_k])
        ax2.plot(sim.t, mag, label=jname, linewidth=1.5)
    ax2.set_title("Joint Pin Reaction Force Magnitudes (FEM Load Inputs)")
    ax2.set_xlabel("Time [s]")
    ax2.set_ylabel("Reaction Force |R| [N]")
    ax2.grid(True, alpha=0.3)
    ax2.legend(fontsize=8, loc="best")

    fig.tight_layout()
    out_file = out_dir / "four_bar_motion_and_pins.png"
    fig.savefig(out_file, dpi=150)
    plt.close(fig)
    return [str(out_file)]


def build_model() -> DynamicsModel:
    """Build planar closed-loop 4-bar linkage using Kane's method with 8 auxiliary reactions."""
    t = dynamicsymbols._t

    # Generalized coordinates: q1 (crank, independent), q2 (coupler, dep), q3 (rocker, dep)
    q1, q2, q3 = dynamicsymbols("q1 q2 q3")
    u1, u2, u3 = dynamicsymbols("u1 u2 u3")

    # 8 auxiliary generalized speeds for all 4 pin joints (O, A, B, D)
    uOx, uOy, uAx, uAy, uBx, uBy, uDx, uDy = dynamicsymbols(
        "uOx uOy uAx uAy uBx uBy uDx uDy"
    )
    u_aux = [uOx, uOy, uAx, uAy, uBx, uBy, uDx, uDy]

    # Parameters: link lengths, masses, gravity
    L0, L1, L2, L3 = sp.symbols("L0 L1 L2 L3", positive=True)
    m1, m2, m3, g = sp.symbols("m1 m2 m3 g", positive=True)

    # 8 unknown pin reaction force components (expressed in N.x, N.y)
    ROx, ROy, RAx, RAy, RBx, RBy, RDx, RDy = sp.symbols(
        "R_Ox R_Oy R_Ax R_Ay R_Bx R_By R_Dx R_Dy", real=True
    )
    aux_syms = [ROx, ROy, RAx, RAy, RBx, RBy, RDx, RDy]

    # Reference frames (N.x horizontal right, N.y vertical UP, N.z out of plane)
    N = ReferenceFrame("N")
    A = N.orientnew("A", "Axis", [q1, N.z])  # Link 1 (Crank)
    B = N.orientnew("B", "Axis", [q2, N.z])  # Link 2 (Coupler)
    C = N.orientnew("C", "Axis", [q3, N.z])  # Link 3 (Rocker)

    A.set_ang_vel(N, u1 * N.z)
    B.set_ang_vel(N, u2 * N.z)
    C.set_ang_vel(N, u3 * N.z)

    # Points & kinematics (with auxiliary speeds embedded across each pin!)
    O = Point("O")
    O.set_vel(N, uOx * N.x + uOy * N.y)

    G1 = O.locatenew("G1", (L1 / 2) * A.x)
    G1.v2pt_theory(O, N, A)
    A1 = O.locatenew("A1", L1 * A.x)
    A1.v2pt_theory(O, N, A)

    # Pin A virtual separation between Link 1 (A1) and Link 2 (A2)
    A2 = A1.locatenew("A2", 0)
    A2.set_vel(N, A1.vel(N) + uAx * N.x + uAy * N.y)
    G2 = A2.locatenew("G2", (L2 / 2) * B.x)
    G2.v2pt_theory(A2, N, B)
    B2 = A2.locatenew("B2", L2 * B.x)
    B2.v2pt_theory(A2, N, B)

    # Ground pivot D & Link 3 (Rocker)
    D = O.locatenew("D", L0 * N.x)
    D.set_vel(N, uDx * N.x + uDy * N.y)
    G3 = D.locatenew("G3", (L3 / 2) * C.x)
    G3.v2pt_theory(D, N, C)
    B3 = D.locatenew("B3", L3 * C.x)
    B3.v2pt_theory(D, N, C)

    # Holonomic loop-closure constraints: L1*A.x + L2*B.x - L3*C.x - L0*N.x = 0
    h1 = L1 * sp.cos(q1) + L2 * sp.cos(q2) - L3 * sp.cos(q3) - L0
    h2 = L1 * sp.sin(q1) + L2 * sp.sin(q2) - L3 * sp.sin(q3)
    hol_cons = [h1, h2]

    # Velocity loop-closure constraints INCLUDING virtual cut (uBx, uBy) at pin B:
    #   v(B2) - v(B3) = uBx*N.x + uBy*N.y
    v_rel_B = B2.vel(N) - B3.vel(N) - (uBx * N.x + uBy * N.y)
    vel_cons = [v_rel_B.dot(N.x), v_rel_B.dot(N.y)]

    # Uniform slender rod rigid bodies (I_zz = (1/12) m L^2 about CoM)
    I1 = inertia(A, 0, 0, sp.Rational(1, 12) * m1 * L1**2)
    I2 = inertia(B, 0, 0, sp.Rational(1, 12) * m2 * L2**2)
    I3 = inertia(C, 0, 0, sp.Rational(1, 12) * m3 * L3**2)

    body1 = RigidBody("crank", G1, A, m1, (I1, G1))
    body2 = RigidBody("coupler", G2, B, m2, (I2, G2))
    body3 = RigidBody("rocker", G3, C, m3, (I3, G3))

    # Active gravity loads + equal-and-opposite pin reactions
    loads = [
        (G1, -m1 * g * N.y),
        (G2, -m2 * g * N.y),
        (G3, -m3 * g * N.y),
        (O, ROx * N.x + ROy * N.y),
        (A2, RAx * N.x + RAy * N.y),
        (A1, -(RAx * N.x + RAy * N.y)),
        (B2, RBx * N.x + RBy * N.y),
        (B3, -(RBx * N.x + RBy * N.y)),
        (D, RDx * N.x + RDy * N.y),
    ]

    kd_eqs = [q1.diff(t) - u1, q2.diff(t) - u2, q3.diff(t) - u3]

    kane = KanesMethod(
        N,
        q_ind=[q1],
        u_ind=[u1],
        kd_eqs=kd_eqs,
        q_dependent=[q2, q3],
        configuration_constraints=hol_cons,
        u_dependent=[u2, u3],
        velocity_constraints=vel_cons,
        u_auxiliary=u_aux,
    )
    kane.kanes_equations([body1, body2, body3], loads)

    # Exact energies (at u_aux = 0)
    aux_zero = {ua: 0 for ua in u_aux}
    T_expr = sp.simplify(
        (body1.kinetic_energy(N) + body2.kinetic_energy(N) + body3.kinetic_energy(N)).subs(aux_zero)
    )
    V_expr = (
        m1 * g * (L1 / 2) * sp.sin(q1)
        + m2 * g * (L1 * sp.sin(q1) + (L2 / 2) * sp.sin(q2))
        + m3 * g * (L3 / 2) * sp.sin(q3)
    )

    # Grashof crank-rocker parameters (s+l = 0.55 < p+q = 0.65)
    params = {
        L0: 0.40,
        L1: 0.15,
        L2: 0.35,
        L3: 0.30,
        m1: 0.8,
        m2: 1.5,
        m3: 1.2,
        g: 9.81,
    }

    # Initial condition: crank at 60 deg with initial angular speed u1 = 6.0 rad/s
    # (q2, q3, u2, u3 are auto-projected to exact loop closure by simulator!)
    y0 = {
        q1: float(np.deg2rad(60.0)),
        q2: float(np.deg2rad(20.0)),   # initial guess (elbow-up branch)
        q3: float(np.deg2rad(100.0)),  # initial guess
        u1: 6.0,
        u2: 0.0,
        u3: 0.0,
    }

    return DynamicsModel(
        name="Closed-Loop 4-Bar Linkage (Grashof Crank-Rocker, Kane's Method)",
        description=(
            "Planar closed-loop 4-bar linkage (3 moving uniform rigid rods + fixed ground) "
            "under gravity. Uses holonomic loop-closure constraints with Baumgarte stabilization "
            "and extracts all 8 pin reaction force components via Kane's auxiliary speeds."
        ),
        method="kane",
        q=[q1, q2, q3],
        u=[u1, u2, u3],
        q_dep=[q2, q3],
        u_dep=[u2, u3],
        kane=kane,
        params=params,
        y0=y0,
        kinetic_energy=T_expr,
        potential_energy=V_expr,
        is_conservative=True,
        holonomic_constraints=hol_cons,
        nonholonomic_constraints=[eq.subs(aux_zero) for eq in vel_cons],
        auxiliary_symbols=aux_syms,
        observables={
            "x_G2": L1 * sp.cos(q1) + (L2 / 2) * sp.cos(q2),
            "y_G2": L1 * sp.sin(q1) + (L2 / 2) * sp.sin(q2),
        },
        t_span=(0.0, 3.0),
        num_points=1000,
        baumgarte_alpha=15.0,
        baumgarte_beta=15.0,
        custom_plotter=_plot_four_bar,
        notes=(
            "Grashof crank-rocker ($L_0=0.40, L_1=0.15, L_2=0.35, L_3=0.30$ m). "
            "All 8 pin reactions $(R_O, R_A, R_B, R_D)$ independently verified against "
            "per-body Newton-Euler equations $\\sum \\mathbf{F}=m\\mathbf{a}_G, \\sum M_G=I\\alpha$."
        ),
    )


def verify_newton_euler_reactions(model: DynamicsModel, sim) -> None:
    """Independently verify all 8 Kane auxiliary pin reactions against Newton-Euler F=ma, M=Ia
    on each of the 3 rigid links across the entire simulated trajectory!
    """
    p = sim.params_used
    L1, L2, L3 = p["L1"], p["L2"], p["L3"]
    m1, m2, m3, g = p["m1"], p["m2"], p["m3"], p["g"]
    I1 = m1 * L1**2 / 12.0
    I2 = m2 * L2**2 / 12.0
    I3 = m3 * L3**2 / 12.0

    q1, q2, q3 = sim.q[:, 0], sim.q[:, 1], sim.q[:, 2]
    u1, u2, u3 = sim.u[:, 0], sim.u[:, 1], sim.u[:, 2]
    a1, a2, a3 = sim.u_dot[:, 0], sim.u_dot[:, 1], sim.u_dot[:, 2]

    # CoM accelerations from direct kinematics:
    # G1 = (L1/2)[cos q1, sin q1]
    aG1x = -(L1 / 2) * (a1 * np.sin(q1) + u1**2 * np.cos(q1))
    aG1y = (L1 / 2) * (a1 * np.cos(q1) - u1**2 * np.sin(q1))
    # A = L1[cos q1, sin q1]
    aAx = -L1 * (a1 * np.sin(q1) + u1**2 * np.cos(q1))
    aAy = L1 * (a1 * np.cos(q1) - u1**2 * np.sin(q1))
    # G2 = A + (L2/2)[cos q2, sin q2]
    aG2x = aAx - (L2 / 2) * (a2 * np.sin(q2) + u2**2 * np.cos(q2))
    aG2y = aAy + (L2 / 2) * (a2 * np.cos(q2) - u2**2 * np.sin(q2))
    # G3 = D + (L3/2)[cos q3, sin q3]
    aG3x = -(L3 / 2) * (a3 * np.sin(q3) + u3**2 * np.cos(q3))
    aG3y = (L3 / 2) * (a3 * np.cos(q3) - u3**2 * np.sin(q3))

    ROx, ROy = sim.reactions["R_Ox"], sim.reactions["R_Oy"]
    RAx, RAy = sim.reactions["R_Ax"], sim.reactions["R_Ay"]
    RBx, RBy = sim.reactions["R_Bx"], sim.reactions["R_By"]
    RDx, RDy = sim.reactions["R_Dx"], sim.reactions["R_Dy"]

    # Check 9 scalar Newton-Euler residuals (3 bodies x (Fx, Fy, M_G)):
    # Body 1: forces R_O at O, -R_A at A, -m1*g at G1
    res_1Fx = (ROx - RAx) - m1 * aG1x
    res_1Fy = (ROy - RAy - m1 * g) - m1 * aG1y
    # Moment about G1: r_{O/G1} x R_O + r_{A/G1} x (-R_A)
    # r_{O/G1} = -(L1/2)[c1, s1], r_{A/G1} = +(L1/2)[c1, s1]
    res_1M = (
        (-(L1 / 2) * np.cos(q1) * ROy + (L1 / 2) * np.sin(q1) * ROx)
        + ((L1 / 2) * np.cos(q1) * (-RAy) - (L1 / 2) * np.sin(q1) * (-RAx))
        - I1 * a1
    )

    # Body 2: forces +R_A at A, +R_B at B, -m2*g at G2
    res_2Fx = (RAx + RBx) - m2 * aG2x
    res_2Fy = (RAy + RBy - m2 * g) - m2 * aG2y
    res_2M = (
        (-(L2 / 2) * np.cos(q2) * RAy + (L2 / 2) * np.sin(q2) * RAx)
        + ((L2 / 2) * np.cos(q2) * RBy - (L2 / 2) * np.sin(q2) * RBx)
        - I2 * a2
    )

    # Body 3: forces R_D at D, -R_B at B, -m3*g at G3
    res_3Fx = (RDx - RBx) - m3 * aG3x
    res_3Fy = (RDy - RBy - m3 * g) - m3 * aG3y
    res_3M = (
        (-(L3 / 2) * np.cos(q3) * RDy + (L3 / 2) * np.sin(q3) * RDx)
        + ((L3 / 2) * np.cos(q3) * (-RBy) - (L3 / 2) * np.sin(q3) * (-RBx))
        - I3 * a3
    )

    all_res = {
        "Body1_Fx": float(np.max(np.abs(res_1Fx))),
        "Body1_Fy": float(np.max(np.abs(res_1Fy))),
        "Body1_M": float(np.max(np.abs(res_1M))),
        "Body2_Fx": float(np.max(np.abs(res_2Fx))),
        "Body2_Fy": float(np.max(np.abs(res_2Fy))),
        "Body2_M": float(np.max(np.abs(res_2M))),
        "Body3_Fx": float(np.max(np.abs(res_3Fx))),
        "Body3_Fy": float(np.max(np.abs(res_3Fy))),
        "Body3_M": float(np.max(np.abs(res_3M))),
    }
    max_err = max(all_res.values())
    print("\n=== Independent Newton-Euler Cross-Check (All 8 Pin Reactions) ===")
    for k, v in all_res.items():
        print(f"  {k}: max |residual| = {v:.3e}")
    assert max_err < 1e-8, f"Newton-Euler reaction mismatch: {max_err}"
    print(f"PASS: All 9 Newton-Euler balance equations satisfied to {max_err:.3e}!")


def find_static_equilibrium_and_modal(model: DynamicsModel):
    """Find hanging static equilibrium (dV/dq1 = 0, h1 = h2 = 0) and compute natural frequency."""
    q1, q2, q3 = model.q
    u1, u2, u3 = model.u
    p = model.params
    L0_v, L1_v, L2_v, L3_v = [p[s] for s in list(p.keys())[:4]]

    # Solve forcing_ind(q1, q2, q3, u=0) = 0 together with h1=0, h2=0
    zero_r = {sym: 0 for sym in model.auxiliary_symbols}
    f_ind = model.kane.forcing[0].xreplace(zero_r).subs(p).subs({u1: 0, u2: 0, u3: 0})
    h1_n = model.holonomic_constraints[0].subs(p)
    h2_n = model.holonomic_constraints[1].subs(p)
    eq_fn = sp.lambdify([q1, q2, q3], [f_ind, h1_n, h2_n], "numpy")

    # Guess hanging downward (q1 ~ -pi/2, q2 ~ -0.3, q3 ~ -2.0)
    sol = root(lambda x: np.asarray(eq_fn(*x), dtype=float), [-1.6, -0.3, -2.0], tol=1e-12)
    if not sol.success:
        return None
    eq_pt = {
        q1: float(sol.x[0]),
        q2: float(sol.x[1]),
        q3: float(sol.x[2]),
        u1: 0.0,
        u2: 0.0,
        u3: 0.0,
    }
    print("\n=== Static Equilibrium & Linearized Modal Analysis ===")
    print(
        f"Equilibrium angles [deg]: q1={np.rad2deg(sol.x[0]):.2f}, "
        f"q2={np.rad2deg(sol.x[1]):.2f}, q3={np.rad2deg(sol.x[2]):.2f}"
    )
    modal = linearize_and_modal(model, op_point=eq_pt)
    for m_info in modal["modes"]:
        print(
            f"  eig={m_info['eigenvalue'].real:+.4g}{m_info['eigenvalue'].imag:+.4g}j | "
            f"wn={m_info['wn_rad_s']:.4f} rad/s ({m_info['fn_hz']:.4f} Hz)"
        )
    return modal


if __name__ == "__main__":
    model = build_model()
    sim = simulate_model(model)
    verif = verify_model(model, sim)
    print(verif.summary_text())
    verify_newton_euler_reactions(model, sim)
    modal = find_static_equilibrium_and_modal(model)

    out_dir = ROOT / "outputs" / "four_bar_linkage"
    report_path = generate_report(model, sim, verif, out_dir, modal_info=modal)
    print(f"\nReport generated: {report_path}")
    assert verif.passed, "4-bar linkage verification failed!"
