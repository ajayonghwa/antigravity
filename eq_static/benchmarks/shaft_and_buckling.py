"""Benchmark 2 of eq_static: 3D Power-Transmission Shaft & Column Buckling Verification.

Part 2A — Power-Transmission AISI 4140 Steel Shaft under 3D Combined Loading:
  - Solid circular shaft (d = 45 mm, L = 0.60 m), simply supported at bearings A (x=0) and B (x=0.60 m).
  - Power P = 35 kW at N = 1500 RPM transmitted from helical Gear 1 (x1=0.20 m) to Gear 2 (x2=0.45 m).
  - Orthogonal gear force planes -> true 3D bending (My, Mz, Mres) + torsion T(x) + axial thrust Fa(x).
  - Exact 3D static equilibrium, 3D principal stresses, von Mises & Tresca static SF, DE-Goodman fatigue SF,
    and 1D Hermite beam FEM deflection/energy cross-check.

Part 2B — Hollow Circular Steel 1045 Column Buckling:
  - Tube strut (OD = 50 mm, ID = 42 mm, pinned-pinned K = 1.0).
  - SymPy symbolic Euler buckling BVP residual check (EI*w'' + P*w == 0) & boundary conditions.
  - 20-element Hermite beam elastic stiffness K_e & geometric stiffness K_g generalized eigenvalue problem
    K_e * phi = P_cr * K_g * phi cross-checked against exact Euler P_cr = pi^2*E*I/L^2 (< 1e-5).
  - Complete Euler vs. J.B. Johnson design curve across L/r in [10, 180] with exact transition S_r,crit,
    plus eccentric Secant Formula curves (ec/r^2 = 0.05, 0.25, 0.50).
"""

from __future__ import annotations

import csv
import os
import sys
from pathlib import Path
from typing import Dict, List, Tuple

# Ensure matplotlib has a writable config dir before importing pyplot
os.environ.setdefault("MPLCONFIGDIR", "/tmp/mplconfig")

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.linalg import eigh
from scipy.optimize import brentq
import sympy as sp

from core.materials import STRUCTURAL_MATERIALS
from core.reporter import generate_static_report
from core.sections import circle_section, hollow_circle_section
from core.verifier import StaticVerifier


# =============================================================================
# Hermite Euler-Bernoulli Beam FEM Helpers (Shared by Part 2A & Part 2B)
# =============================================================================
def hermite_element_ke(EI: float, h: float) -> np.ndarray:
    """Exact 4x4 cubic Hermite Euler-Bernoulli element elastic stiffness matrix."""
    return (EI / h**3) * np.array(
        [
            [12.0, 6.0 * h, -12.0, 6.0 * h],
            [6.0 * h, 4.0 * h**2, -6.0 * h, 2.0 * h**2],
            [-12.0, -6.0 * h, 12.0, -6.0 * h],
            [6.0 * h, 2.0 * h**2, -6.0 * h, 4.0 * h**2],
        ],
        dtype=float,
    )


def hermite_element_kg(h: float) -> np.ndarray:
    """Exact 4x4 cubic Hermite element geometric stiffness matrix for unit compression P=1."""
    return (1.0 / (30.0 * h)) * np.array(
        [
            [36.0, 3.0 * h, -36.0, 3.0 * h],
            [3.0 * h, 4.0 * h**2, -3.0 * h, -1.0 * h**2],
            [-36.0, -3.0 * h, 36.0, -3.0 * h],
            [3.0 * h, -1.0 * h**2, -3.0 * h, 4.0 * h**2],
        ],
        dtype=float,
    )


def assemble_hermite_beam(
    x_nodes: np.ndarray, EI: float, include_kg: bool = False
) -> Tuple[np.ndarray, np.ndarray | None]:
    """Assemble global elastic stiffness K_e (and optionally geometric stiffness K_g)."""
    n_nodes = len(x_nodes)
    n_dof = 2 * n_nodes
    K_e = np.zeros((n_dof, n_dof), dtype=float)
    K_g = np.zeros((n_dof, n_dof), dtype=float) if include_kg else None
    for e in range(n_nodes - 1):
        h = float(x_nodes[e + 1] - x_nodes[e])
        dofs = [2 * e, 2 * e + 1, 2 * e + 2, 2 * e + 3]
        K_e[np.ix_(dofs, dofs)] += hermite_element_ke(EI, h)
        if K_g is not None:
            K_g[np.ix_(dofs, dofs)] += hermite_element_kg(h)
    return K_e, K_g


def analytical_ss_point_load_deflection(
    x: np.ndarray, L: float, a: float, F: float, EI: float
) -> np.ndarray:
    """Exact Euler-Bernoulli deflection of simply-supported beam [0, L] under load F at x=a."""
    b = L - a
    u = np.zeros_like(x, dtype=float)
    left = x <= a
    right = ~left
    xl = x[left]
    xr = x[right]
    u[left] = (F * b * xl / (6.0 * EI * L)) * (L**2 - b**2 - xl**2)
    u[right] = (F * a * (L - xr) / (6.0 * EI * L)) * (L**2 - a**2 - (L - xr) ** 2)
    return u


# =============================================================================
# Part 2A: 3D Power-Transmission Steel Shaft (Combined Loading + Fatigue)
# =============================================================================
def run_part_2a(verifier: StaticVerifier) -> Dict[str, object]:
    """Solve and verify 3D shaft statics, principal/von Mises stresses, and DE-Goodman fatigue."""
    mat = STRUCTURAL_MATERIALS["steel_4140"]
    d_shaft = 0.045  # 45 mm
    sec = circle_section(d_shaft)
    L = 0.60  # m
    x1 = 0.20  # Gear 1 location [m]
    x2 = 0.45  # Gear 2 location [m]

    # Power & transmitted torque
    P_power = 35_000.0  # 35 kW
    N_rpm = 1500.0
    omega = 2.0 * np.pi * N_rpm / 60.0
    T0 = P_power / omega  # N*m

    # Gear 1 (helical input gear at x1 = 0.20 m)
    d_g1 = 0.180  # 180 mm
    phi_deg = 20.0
    phi_rad = np.deg2rad(phi_deg)
    F_t1 = 2.0 * T0 / d_g1  # magnitude [N], acts in -y
    F_r1 = F_t1 * np.tan(phi_rad)  # magnitude [N], acts in -z
    F_a1 = -1200.0  # helical thrust [N], acts in -x (carried by bearing A at x=0)

    Fx1, Fy1, Fz1 = F_a1, -F_t1, -F_r1

    # Gear 2 (output gear/sprocket at x2 = 0.45 m, orthogonal plane -> true 3D bending)
    d_g2 = 0.120  # 120 mm
    F_t2 = 2.0 * T0 / d_g2  # magnitude [N], acts in +z
    F_r2 = F_t2 * np.tan(phi_rad)  # magnitude [N], acts in -y

    Fx2, Fy2, Fz2 = 0.0, -F_r2, +F_t2

    # Exact 3D bearing reactions (Bearing A at x=0 carries axial thrust + radial; Bearing B at x=L radial only)
    R_Ax = -Fx1
    R_Bx = 0.0

    # x-y plane: sum M_z|_A = x1*Fy1 + x2*Fy2 + L*R_By = 0
    R_By = -(x1 * Fy1 + x2 * Fy2) / L
    R_Ay = -(Fy1 + Fy2 + R_By)

    # x-z plane: sum M_y|_A = -(x1*Fz1 + x2*Fz2 + L*R_Bz) = 0
    R_Bz = -(x1 * Fz1 + x2 * Fz2) / L
    R_Az = -(Fz1 + Fz2 + R_Bz)

    R_A_rad = float(np.hypot(R_Ay, R_Az))
    R_B_rad = float(np.hypot(R_By, R_Bz))

    # Global 3D static equilibrium residuals (all 5 force/moment balances + torque)
    sum_Fx = R_Ax + Fx1 + Fx2 + R_Bx
    sum_Fy = R_Ay + Fy1 + Fy2 + R_By
    sum_Fz = R_Az + Fz1 + Fz2 + R_Bz
    sum_Mz_A = x1 * Fy1 + x2 * Fy2 + L * R_By
    sum_My_A = -(x1 * Fz1 + x2 * Fz2 + L * R_Bz)

    force_scale = max(abs(F_t1), abs(F_t2), abs(F_a1))
    moment_scale = force_scale * L

    verifier.check_global_equilibrium(
        sum_Fx=sum_Fx,
        sum_Fy=sum_Fy,
        sum_Mz=sum_Mz_A,
        force_scale=force_scale,
        moment_scale=moment_scale,
        tol=1e-10,
        label="Shaft 3D x-y Plane (Fx, Fy, Mz)",
    )
    verifier.check_global_equilibrium(
        sum_Fx=sum_Fx,
        sum_Fy=sum_Fz,
        sum_Mz=sum_My_A,
        force_scale=force_scale,
        moment_scale=moment_scale,
        tol=1e-10,
        label="Shaft 3D x-z Plane (Fx, Fz, My)",
    )

    # Fatigue parameters (DE-Goodman infinite life)
    Se = 0.55 * mat.sigma_e  # Marin modified endurance limit [Pa]
    Kf = 1.6  # Fillet fatigue stress concentration factor [-]

    def eval_shaft_point(x_val: float, side: str = "center") -> Dict[str, float]:
        """Evaluate exact internal loads, 3D stresses, and safety factors at x_val."""
        eps = 1e-12
        # Determine whether point loads at x1, x2 are included to the left of the cut
        inc_1 = (x_val > x1 + eps) or (abs(x_val - x1) <= eps and side == "right")
        inc_2 = (x_val > x2 + eps) or (abs(x_val - x2) <= eps and side == "right")

        # Internal shear forces (sum of external forces to the left of cut)
        Vy = R_Ay + (Fy1 if inc_1 else 0.0) + (Fy2 if inc_2 else 0.0)
        Vz = R_Az + (Fz1 if inc_1 else 0.0) + (Fz2 if inc_2 else 0.0)

        # Internal bending moments (right-hand vector M(x) = sum (x - x_i) i_hat x F_i)
        Mz = R_Ay * x_val + (Fy1 * (x_val - x1) if x_val > x1 else 0.0) + (Fy2 * (x_val - x2) if x_val > x2 else 0.0)
        My = -(
            R_Az * x_val
            + (Fz1 * (x_val - x1) if x_val > x1 else 0.0)
            + (Fz2 * (x_val - x2) if x_val > x2 else 0.0)
        )
        Mres = float(np.hypot(My, Mz))

        # Internal torque T(x): active between x1 and x2
        if abs(x_val - x1) <= eps:
            T = T0 if side in ("right", "center") else 0.0
        elif abs(x_val - x2) <= eps:
            T = T0 if side in ("left", "center") else 0.0
        else:
            T = T0 if (x1 < x_val < x2) else 0.0

        # Internal axial force Fa(x): Bearing A pushes +R_Ax at x=0, Gear 1 pushes F_a1=-1200 N at x1
        # Cut in (0, x1): left equilibrium R_Ax + N(x) = 0 => N(x) = -R_Ax = F_a1 = -1200 N (compression)
        if abs(x_val - x1) <= eps:
            Fa = F_a1 if side in ("left", "center") else 0.0
        else:
            Fa = F_a1 if (x_val < x1) else 0.0

        # Extreme-fiber stresses on outer surface (transverse shear Q=0 at extreme bending fiber)
        sigma_b = Mres / sec.S_strong  # bending normal stress magnitude [Pa]
        sigma_ax = Fa / sec.A  # signed axial normal stress [Pa]
        tau_t = T * sec.c_outer / sec.J_torsion  # torsional shear stress [Pa]

        # Worst-case outer fiber normal stress (bending + axial superposed in same sign)
        if sigma_ax < 0.0:
            sx = -(sigma_b + abs(sigma_ax))
        else:
            sx = sigma_b + sigma_ax

        s1, s2, s3 = mat.principal_stresses_3d(sx, 0.0, 0.0, txy=tau_t)
        sigma_vm = mat.von_mises_3d(sx, 0.0, 0.0, txy=tau_t)
        sf_vm = mat.safety_factor_vm(sigma_vm)
        sf_tresca = mat.safety_factor_tresca(s1, s3)

        # DE-Goodman infinite-life fatigue safety factor:
        # Fully reversed bending sigma_a = Kf * sigma_b, steady mean torque + axial (sigma_m, tau_m)
        sigma_a_prime = Kf * sigma_b
        sigma_m_prime = float(np.sqrt(sigma_ax**2 + 3.0 * tau_t**2))
        inv_nf = (sigma_a_prime / Se) + (sigma_m_prime / mat.sigma_u)
        sf_fatigue = float(1.0 / inv_nf) if inv_nf > 1e-12 else float("inf")

        return {
            "x_m": x_val,
            "Vy_N": Vy,
            "Vz_N": Vz,
            "My_Nm": My,
            "Mz_Nm": Mz,
            "Mres_Nm": Mres,
            "Torque_Nm": T,
            "Fa_N": Fa,
            "sigma_b_MPa": sigma_b * 1e-6,
            "sigma_ax_MPa": sigma_ax * 1e-6,
            "tau_t_MPa": tau_t * 1e-6,
            "sigma_1_MPa": s1 * 1e-6,
            "sigma_2_MPa": s2 * 1e-6,
            "sigma_3_MPa": s3 * 1e-6,
            "sigma_vm_MPa": sigma_vm * 1e-6,
            "SF_vm": sf_vm,
            "SF_tresca": sf_tresca,
            "SF_fatigue_goodman": sf_fatigue,
        }

    # Build ordered profile grid including exact left/right discontinuity limits at x1 and x2
    base_xs = np.linspace(0.0, L, 241)
    sample_specs: List[Tuple[float, str]] = []
    for xv in base_xs:
        if abs(xv - x1) < 1e-9:
            sample_specs.append((x1, "left"))
            sample_specs.append((x1, "right"))
        elif abs(xv - x2) < 1e-9:
            sample_specs.append((x2, "left"))
            sample_specs.append((x2, "right"))
        else:
            sample_specs.append((float(xv), "center"))

    profile = [eval_shaft_point(xv, sd) for xv, sd in sample_specs]

    # Exact evaluations at key stations
    st_x1_L = eval_shaft_point(x1, "left")
    st_x1_R = eval_shaft_point(x1, "right")
    st_x1_env = eval_shaft_point(x1, "center")
    st_x2_L = eval_shaft_point(x2, "left")
    st_x2_R = eval_shaft_point(x2, "right")

    # Verify boundary conditions M_y(0) = M_y(L) = M_z(0) = M_z(L) = 0
    st_0 = eval_shaft_point(0.0, "center")
    st_L = eval_shaft_point(L, "center")
    verifier.check_boundary_conditions(
        "Shaft Simply-Supported Zero End Moments",
        {
            "My(0)": st_0["My_Nm"],
            "Mz(0)": st_0["Mz_Nm"],
            "My(L)": st_L["My_Nm"],
            "Mz(L)": st_L["Mz_Nm"],
        },
        tol=1e-10,
    )

    # Identify global critical station (maximum von Mises / minimum fatigue SF)
    crit = max(profile, key=lambda r: r["sigma_vm_MPa"])
    crit_fat = min(profile, key=lambda r: r["SF_fatigue_goodman"])

    # Independent cross-check: 2D Mohr's circle analytical principal stress & von Mises at critical section
    sx_c = (crit["sigma_b_MPa"] + abs(crit["sigma_ax_MPa"])) * (1.0 if crit["sigma_ax_MPa"] >= 0 else -1.0)
    tau_c = crit["tau_t_MPa"]
    vm_analytic = float(np.sqrt(sx_c**2 + 3.0 * tau_c**2))
    s1_analytic = float(0.5 * sx_c + np.sqrt((0.5 * sx_c) ** 2 + tau_c**2))
    s3_analytic = float(0.5 * sx_c - np.sqrt((0.5 * sx_c) ** 2 + tau_c**2))
    verifier.check_quantity_match(
        "Shaft Critical von Mises (3D Tensor vs Analytical)",
        measured=crit["sigma_vm_MPa"],
        expected=vm_analytic,
        rel_tol=1e-10,
        unit="MPa",
        detail=f"Critical section x={crit['x_m']:.2f} m (Gear 2)",
    )
    verifier.check_quantity_match(
        "Shaft Critical Max Shear Stress s1-s3 (3D Tensor vs Mohr)",
        measured=crit["sigma_1_MPa"] - crit["sigma_3_MPa"],
        expected=s1_analytic - s3_analytic,
        rel_tol=1e-10,
        unit="MPa",
        detail="Tresca equivalent stress exact match",
    )

    # Independent 1D Hermite Beam FEM cross-check of 3D shaft deflection & Clapeyron strain energy
    # 24 uniform elements (h = 0.025 m) hits exact nodes at x1=0.20 m (node 8) and x2=0.45 m (node 18)
    n_el_shaft = 24
    x_fem = np.linspace(0.0, L, n_el_shaft + 1)
    idx_1 = int(round(x1 / (L / n_el_shaft)))
    idx_2 = int(round(x2 / (L / n_el_shaft)))
    assert abs(x_fem[idx_1] - x1) < 1e-12 and abs(x_fem[idx_2] - x2) < 1e-12

    EI_shaft = mat.E * sec.I_strong
    K_e_shaft, _ = assemble_hermite_beam(x_fem, EI_shaft, include_kg=False)
    n_dof = 2 * len(x_fem)
    fixed = [0, 2 * n_el_shaft]  # simply-supported w(0)=0, w(L)=0
    free = [i for i in range(n_dof) if i not in fixed]
    K_ff = K_e_shaft[np.ix_(free, free)]

    verifier.check_stiffness_matrix(K_ff, label="Shaft Hermite Beam K_ff (24 elems)")

    # Solve x-y plane (deflection v) and x-z plane (deflection w)
    f_y = np.zeros(n_dof, dtype=float)
    f_y[2 * idx_1] = Fy1
    f_y[2 * idx_2] = Fy2
    u_y = np.zeros(n_dof, dtype=float)
    u_y[free] = np.linalg.solve(K_ff, f_y[free])

    f_z = np.zeros(n_dof, dtype=float)
    f_z[2 * idx_1] = Fz1
    f_z[2 * idx_2] = Fz2
    u_z = np.zeros(n_dof, dtype=float)
    u_z[free] = np.linalg.solve(K_ff, f_z[free])

    # Clapeyron strain energy vs external work (combined 3D bending)
    U_bend = 0.5 * float(u_y[free] @ K_ff @ u_y[free] + u_z[free] @ K_ff @ u_z[free])
    W_bend = 0.5 * float(f_y[free] @ u_y[free] + f_z[free] @ u_z[free])
    verifier.check_clapeyron_energy(U_bend, W_bend, tol=1e-10, label="Shaft 3D Bending FEM")

    # Cross-check FEM deflections against exact analytical Euler-Bernoulli superposition
    v_exact = analytical_ss_point_load_deflection(x_fem, L, x1, Fy1, EI_shaft) + analytical_ss_point_load_deflection(
        x_fem, L, x2, Fy2, EI_shaft
    )
    w_exact = analytical_ss_point_load_deflection(x_fem, L, x1, Fz1, EI_shaft) + analytical_ss_point_load_deflection(
        x_fem, L, x2, Fz2, EI_shaft
    )
    delta_fem = np.hypot(u_y[0::2], u_z[0::2])
    delta_exact = np.hypot(v_exact, w_exact)
    delta_max_fem_mm = float(np.max(delta_fem) * 1e3)
    delta_max_exact_mm = float(np.max(delta_exact) * 1e3)
    theta_A_rad = float(np.hypot(u_y[1], u_z[1]))
    theta_B_rad = float(np.hypot(u_y[-1], u_z[-1]))

    verifier.check_quantity_match(
        "Shaft Max 3D Deflection (Hermite FEM vs Exact Analytical)",
        measured=delta_max_fem_mm,
        expected=delta_max_exact_mm,
        rel_tol=1e-10,
        unit="mm",
        detail="Cubic Hermite elements are nodal-exact for point-loaded beams",
    )

    # Safety factor checks
    verifier.check_safety_factor(
        "Shaft Static Yield (von Mises)",
        sf=crit["SF_vm"],
        min_sf=2.0,
        fail_below_min=True,
        detail=f"AISI 4140 sigma_y={mat.sigma_y*1e-6:.0f} MPa, max sigma_vm={crit['sigma_vm_MPa']:.2f} MPa at x={crit['x_m']:.2f} m",
    )
    verifier.check_safety_factor(
        "Shaft Static Yield (Tresca)",
        sf=crit["SF_tresca"],
        min_sf=2.0,
        fail_below_min=True,
        detail=f"Conservative max-shear criterion at x={crit['x_m']:.2f} m",
    )
    verifier.check_safety_factor(
        "Shaft Infinite-Life Fatigue (DE-Goodman)",
        sf=crit_fat["SF_fatigue_goodman"],
        min_sf=1.5,
        fail_below_min=True,
        detail=f"Se={Se*1e-6:.2f} MPa, Kf={Kf:.1f}, min nf={crit_fat['SF_fatigue_goodman']:.3f} at x={crit_fat['x_m']:.2f} m",
    )

    verifier.add_sanity_line(
        f"[Part 2A Shaft] T={T0:.2f} N*m | R_A={R_A_rad:.1f} N (Fa={R_Ax:.0f} N), R_B={R_B_rad:.1f} N | "
        f"Mres_max={crit['Mres_Nm']:.2f} N*m @ x={crit['x_m']:.2f} m"
    )
    verifier.add_sanity_line(
        f"[Part 2A Stress/SF] sigma_vm={crit['sigma_vm_MPa']:.2f} MPa, SF_vm={crit['SF_vm']:.2f}, "
        f"SF_tresca={crit['SF_tresca']:.2f}, DE-Goodman nf={crit_fat['SF_fatigue_goodman']:.2f} | "
        f"delta_max={delta_max_fem_mm:.4f} mm, theta_B={theta_B_rad*1e3:.3f} mrad"
    )

    return {
        "mat": mat,
        "sec": sec,
        "L": L,
        "x1": x1,
        "x2": x2,
        "P_power": P_power,
        "N_rpm": N_rpm,
        "omega": omega,
        "T0": T0,
        "d_g1": d_g1,
        "d_g2": d_g2,
        "phi_deg": phi_deg,
        "F_t1": F_t1,
        "F_r1": F_r1,
        "F_a1": F_a1,
        "F_t2": F_t2,
        "F_r2": F_r2,
        "R_Ax": R_Ax,
        "R_Ay": R_Ay,
        "R_Az": R_Az,
        "R_A_rad": R_A_rad,
        "R_Bx": R_Bx,
        "R_By": R_By,
        "R_Bz": R_Bz,
        "R_B_rad": R_B_rad,
        "Se": Se,
        "Kf": Kf,
        "profile": profile,
        "st_x1_L": st_x1_L,
        "st_x1_R": st_x1_R,
        "st_x1_env": st_x1_env,
        "st_x2_L": st_x2_L,
        "st_x2_R": st_x2_R,
        "crit": crit,
        "crit_fat": crit_fat,
        "delta_max_mm": delta_max_fem_mm,
        "theta_A_mrad": theta_A_rad * 1e3,
        "theta_B_mrad": theta_B_rad * 1e3,
        "U_bend_J": U_bend,
    }


# =============================================================================
# Part 2B: Column Buckling (Euler vs J.B. Johnson + FEM Eigenvalue + Secant)
# =============================================================================
def solve_secant_stress(Sr: float, ec_over_r2: float, E: float, sigma_y: float) -> float:
    """Solve exact eccentric column Secant Formula for critical average stress P/A [Pa]."""
    sigma_euler = (np.pi**2 * E) / (Sr**2)
    upper = min(sigma_y, sigma_euler * (1.0 - 1e-9))

    def residual(sig: float) -> float:
        arg = 0.5 * Sr * np.sqrt(sig / E)
        return sig * (1.0 + ec_over_r2 / np.cos(arg)) - sigma_y

    # Ensure strictly positive upper bracket
    if residual(upper) <= 0.0:
        upper = sigma_euler * (1.0 - 1e-11)
    return float(brentq(residual, 1e-6, upper, xtol=1e-9, rtol=1e-12))


def run_part_2b(verifier: StaticVerifier) -> Dict[str, object]:
    """Verify symbolic Euler BVP, 20-element FEM buckling eigenvalue, Johnson & Secant curves."""
    mat = STRUCTURAL_MATERIALS["steel_1045"]
    d_out = 0.050  # 50 mm
    d_in = 0.042  # 42 mm
    sec = hollow_circle_section(d_out, d_in)
    K_eff = 1.0  # pinned-pinned
    L_ref = 2.0  # slender verification length [m]

    EI = mat.E * sec.I_strong
    r_min = sec.r_gyration_min
    Sr_ref = K_eff * L_ref / r_min
    Sr_crit = float(np.sqrt(2.0 * np.pi**2 * mat.E / mat.sigma_y))

    # 1. Symbolic SymPy verification of Euler buckling BVP: E*I*w'' + P*w = 0
    x_s = sp.Symbol("x", real=True)
    L_s, E_s, I_s, C_s = sp.symbols("L E I C", positive=True)
    n_s = sp.Symbol("n", integer=True, positive=True)
    w_sym = C_s * sp.sin(n_s * sp.pi * x_s / L_s)
    P_sym = (n_s * sp.pi) ** 2 * E_s * I_s / L_s**2

    bvp_2nd_res = E_s * I_s * sp.diff(w_sym, x_s, 2) + P_sym * w_sym
    bvp_4th_res = E_s * I_s * sp.diff(w_sym, x_s, 4) + P_sym * sp.diff(w_sym, x_s, 2)

    verifier.check_bvp_residual(
        "Euler Buckling ODE (EI*w'' + P*w = 0)",
        bvp_2nd_res,
        detail="Exact symbolic buckling eigenmode w_n(x) = C*sin(n*pi*x/L)",
    )
    verifier.check_bvp_residual(
        "Beam-Column 4th-Order Buckling ODE (EI*w'''' + P*w'' = 0)",
        bvp_4th_res,
        detail="Consistent with Hermitian variational stiffness formulation",
    )

    # Boundary conditions for mode n=1
    w1_expr = w_sym.subs({n_s: 1, C_s: 1.0, L_s: L_ref})
    M1_expr = EI * sp.diff(w1_expr, x_s, 2)
    verifier.check_boundary_conditions(
        "Euler Column Pinned-Pinned BCs (w=0, M=EI*w''=0)",
        {
            "w(0)": float(w1_expr.subs(x_s, 0.0)),
            "w(L)": float(w1_expr.subs(x_s, L_ref)),
            "M(0)": float(M1_expr.subs(x_s, 0.0)),
            "M(L)": float(M1_expr.subs(x_s, L_ref)),
        },
        tol=1e-10,
    )

    # 2. Exact Euler critical loads at L_ref = 2.0 m
    P_cr1_exact = float((np.pi**2 * EI) / (K_eff * L_ref) ** 2)
    P_cr2_exact = float((4.0 * np.pi**2 * EI) / (K_eff * L_ref) ** 2)
    sigma_cr1_exact = P_cr1_exact / sec.A

    # 3. 20-Element Hermite Beam Generalized Eigenvalue Buckling: K_e * phi = P_cr * K_g * phi
    n_el = 20
    x_nodes = np.linspace(0.0, L_ref, n_el + 1)
    K_e, K_g = assemble_hermite_beam(x_nodes, EI, include_kg=True)
    assert K_g is not None

    n_dof = 2 * len(x_nodes)
    fixed_dofs = [0, 2 * n_el]  # w(0) = 0, w(L) = 0 (rotations free -> pinned-pinned)
    free_dofs = [i for i in range(n_dof) if i not in fixed_dofs]
    K_e_ff = K_e[np.ix_(free_dofs, free_dofs)]
    K_g_ff = K_g[np.ix_(free_dofs, free_dofs)]

    verifier.check_stiffness_matrix(K_e_ff, label="Column Elastic K_e_ff (20 Hermite elems)")
    verifier.check_stiffness_matrix(K_g_ff, label="Column Geometric K_g_ff (20 Hermite elems)")

    eigvals, eigvecs = eigh(K_e_ff, K_g_ff)
    P_cr1_fem = float(eigvals[0])
    P_cr2_fem = float(eigvals[1])
    sigma_cr1_fem = P_cr1_fem / sec.A

    verifier.check_quantity_match(
        "Column 1st Buckling Load (20-elem FEM vs Exact Euler)",
        measured=P_cr1_fem,
        expected=P_cr1_exact,
        rel_tol=1e-5,
        unit="N",
        detail=f"L={L_ref:.1f} m, Sr={Sr_ref:.2f} > Sr_crit={Sr_crit:.2f}",
    )
    verifier.check_quantity_match(
        "Column 2nd Buckling Load (20-elem FEM vs Exact 4*P_cr1)",
        measured=P_cr2_fem,
        expected=P_cr2_exact,
        rel_tol=1e-4,
        unit="N",
        detail="Higher-mode bifurcation cross-check",
    )

    # Reconstruct full nodal mode shapes (normalized to max |w| = 1)
    def extract_mode(vec_free: np.ndarray, sign_ref_idx: int) -> Tuple[np.ndarray, np.ndarray]:
        full = np.zeros(n_dof, dtype=float)
        full[free_dofs] = vec_free
        w_nod = full[0::2]
        if w_nod[sign_ref_idx] < 0.0:
            full = -full
            w_nod = -w_nod
        scale = float(np.max(np.abs(w_nod)))
        return full / scale, w_nod / scale

    phi1_full, w1_fem = extract_mode(eigvecs[:, 0], n_el // 2)
    phi2_full, w2_fem = extract_mode(eigvecs[:, 1], n_el // 4)

    # Energy balance at Mode 1 bifurcation: U_e = 0.5 * phi^T K_e phi == P_cr1 * (0.5 * phi^T K_g phi)
    phi1_f = phi1_full[free_dofs]
    U_mode1 = 0.5 * float(phi1_f @ K_e_ff @ phi1_f)
    W_geom1 = P_cr1_fem * 0.5 * float(phi1_f @ K_g_ff @ phi1_f)
    verifier.check_clapeyron_energy(
        U_mode1, W_geom1, tol=1e-10, label="Column Buckling Mode 1 Rayleigh Energy Balance"
    )

    # Mode 1 shape L2 correlation against exact sin(pi*x/L)
    w1_exact = np.sin(np.pi * x_nodes / L_ref)
    w2_exact = np.sin(2.0 * np.pi * x_nodes / L_ref)
    mode1_rel_err = float(np.linalg.norm(w1_fem - w1_exact) / np.linalg.norm(w1_exact))
    verifier.check_quantity_match(
        "Column Mode 1 Shape vs sin(pi*x/L)",
        measured=1.0 - mode1_rel_err,
        expected=1.0,
        rel_tol=1e-6,
        detail=f"L2 mode shape error={mode1_rel_err:.2e}",
    )

    # 4. Euler vs. J.B. Johnson Design Curve across Sr in [10, 180]
    Sr_grid = np.linspace(10.0, 180.0, 341)
    sigma_euler_grid = (np.pi**2 * mat.E) / (Sr_grid**2)
    sigma_johnson_grid = mat.sigma_y * (1.0 - 0.5 * (Sr_grid / Sr_crit) ** 2)
    sigma_design_grid = np.where(Sr_grid < Sr_crit, sigma_johnson_grid, sigma_euler_grid)

    # Verify exact C0/C1 continuity at transition Sr_crit
    sig_e_trans = float((np.pi**2 * mat.E) / (Sr_crit**2))
    sig_j_trans = float(mat.sigma_y * (1.0 - 0.5 * (Sr_crit / Sr_crit) ** 2))
    verifier.check_quantity_match(
        "Euler-Johnson Transition Stress Continuity at Sr_crit",
        measured=sig_j_trans * 1e-6,
        expected=sig_e_trans * 1e-6,
        rel_tol=1e-12,
        unit="MPa",
        detail=f"Exact tangent transition at Sr_crit={Sr_crit:.2f}, sigma_cr=sigma_y/2={0.5*mat.sigma_y*1e-6:.1f} MPa",
    )

    # 5. Eccentric Secant Formula curves for ec/r^2 in {0.05, 0.25, 0.50}
    ecc_ratios = [0.05, 0.25, 0.50]
    secant_curves_MPa: Dict[float, np.ndarray] = {}
    secant_ref_at_2m: Dict[float, Dict[str, float]] = {}

    for ec_r2 in ecc_ratios:
        vals = np.array([solve_secant_stress(float(sr), ec_r2, mat.E, mat.sigma_y) for sr in Sr_grid])
        secant_curves_MPa[ec_r2] = vals * 1e-6

        sig_ref = solve_secant_stress(Sr_ref, ec_r2, mat.E, mat.sigma_y)
        P_ref = sig_ref * sec.A
        knockdown_pct = (1.0 - sig_ref / sigma_cr1_exact) * 100.0
        # Verify Secant Formula residual at L=2.0 m
        arg_ref = 0.5 * Sr_ref * np.sqrt(sig_ref / mat.E)
        sig_max_check = sig_ref * (1.0 + ec_r2 / np.cos(arg_ref))
        verifier.check_quantity_match(
            f"Secant Formula Yield Verification (ec/r^2={ec_r2:.2f}, L=2.0 m)",
            measured=sig_max_check * 1e-6,
            expected=mat.sigma_y * 1e-6,
            rel_tol=1e-9,
            unit="MPa",
            detail=f"P_sec={P_ref*1e-3:.2f} kN (knockdown {knockdown_pct:.1f}% vs Euler)",
        )
        secant_ref_at_2m[ec_r2] = {
            "sigma_MPa": sig_ref * 1e-6,
            "P_kN": P_ref * 1e-3,
            "knockdown_pct": knockdown_pct,
        }

    # Example short/intermediate column check at L = 1.0 m (Sr = 61.26 < Sr_crit -> J.B. Johnson regime!)
    L_short = 1.0
    Sr_short = K_eff * L_short / r_min
    sigma_johnson_short = mat.sigma_y * (1.0 - 0.5 * (Sr_short / Sr_crit) ** 2)
    P_johnson_short = sigma_johnson_short * sec.A

    verifier.add_sanity_line(
        f"[Part 2B Buckling] Tube 50x42 mm (A={sec.A*1e6:.1f} mm^2, r={r_min*1e3:.2f} mm) | "
        f"Sr_crit={Sr_crit:.2f} (sigma_y/2={0.5*mat.sigma_y*1e-6:.1f} MPa)"
    )
    verifier.add_sanity_line(
        f"[Part 2B FEM vs Euler @ L=2.0 m] P_cr_FEM={P_cr1_fem*1e-3:.4f} kN vs Euler={P_cr1_exact*1e-3:.4f} kN "
        f"(rel_err={abs(P_cr1_fem-P_cr1_exact)/P_cr1_exact:.2e}) | Secant ec/r^2=0.25 -> {secant_ref_at_2m[0.25]['P_kN']:.2f} kN "
        f"(-{secant_ref_at_2m[0.25]['knockdown_pct']:.1f}%)"
    )

    return {
        "mat": mat,
        "sec": sec,
        "d_out": d_out,
        "d_in": d_in,
        "K_eff": K_eff,
        "L_ref": L_ref,
        "r_min": r_min,
        "Sr_ref": Sr_ref,
        "Sr_crit": Sr_crit,
        "P_cr1_exact": P_cr1_exact,
        "P_cr1_fem": P_cr1_fem,
        "P_cr2_exact": P_cr2_exact,
        "P_cr2_fem": P_cr2_fem,
        "sigma_cr1_exact_MPa": sigma_cr1_exact * 1e-6,
        "sigma_cr1_fem_MPa": sigma_cr1_fem * 1e-6,
        "x_nodes": x_nodes,
        "w1_fem": w1_fem,
        "w1_exact": w1_exact,
        "w2_fem": w2_fem,
        "w2_exact": w2_exact,
        "Sr_grid": Sr_grid,
        "sigma_euler_MPa": sigma_euler_grid * 1e-6,
        "sigma_johnson_MPa": sigma_johnson_grid * 1e-6,
        "sigma_design_MPa": sigma_design_grid * 1e-6,
        "ecc_ratios": ecc_ratios,
        "secant_curves_MPa": secant_curves_MPa,
        "secant_ref_at_2m": secant_ref_at_2m,
        "L_short": L_short,
        "Sr_short": Sr_short,
        "sigma_johnson_short_MPa": sigma_johnson_short * 1e-6,
        "P_johnson_short_kN": P_johnson_short * 1e-3,
    }


# =============================================================================
# Plotting & CSV Export
# =============================================================================
def export_shaft_csv(profile: List[Dict[str, float]], out_csv: Path) -> None:
    """Export full 3D shaft internal forces, stresses, and safety factors to CSV."""
    fieldnames = [
        "x_m",
        "Vy_N",
        "Vz_N",
        "My_Nm",
        "Mz_Nm",
        "Mres_Nm",
        "Torque_Nm",
        "Fa_N",
        "sigma_b_MPa",
        "sigma_ax_MPa",
        "tau_t_MPa",
        "sigma_1_MPa",
        "sigma_2_MPa",
        "sigma_3_MPa",
        "sigma_vm_MPa",
        "SF_vm",
        "SF_tresca",
        "SF_fatigue_goodman",
    ]
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in profile:
            clean = {
                k: (f"{row[k]:.6f}" if np.isfinite(row[k]) else "inf")
                for k in fieldnames
            }
            writer.writerow(clean)


def plot_shaft_bmd_and_stress(res2a: Dict[str, object], out_path: Path) -> None:
    """Generate crisp 3-panel plot of 3D BMD, Torque/Axial, and von Mises / Fatigue SF."""
    profile: List[Dict[str, float]] = res2a["profile"]  # type: ignore[assignment]
    x = np.array([r["x_m"] for r in profile])
    My = np.array([r["My_Nm"] for r in profile])
    Mz = np.array([r["Mz_Nm"] for r in profile])
    Mres = np.array([r["Mres_Nm"] for r in profile])
    Tq = np.array([r["Torque_Nm"] for r in profile])
    Fa = np.array([r["Fa_N"] for r in profile])
    sig_vm = np.array([r["sigma_vm_MPa"] for r in profile])
    sig_b = np.array([r["sigma_b_MPa"] for r in profile])
    nf = np.array([min(r["SF_fatigue_goodman"], 16.0) for r in profile])

    x1 = float(res2a["x1"])  # type: ignore[arg-type]
    x2 = float(res2a["x2"])  # type: ignore[arg-type]
    L = float(res2a["L"])  # type: ignore[arg-type]
    crit: Dict[str, float] = res2a["crit"]  # type: ignore[assignment]
    crit_fat: Dict[str, float] = res2a["crit_fat"]  # type: ignore[assignment]

    plt.rcParams.update(
        {
            "font.size": 10,
            "axes.titlesize": 11.5,
            "axes.labelsize": 10.5,
            "legend.fontsize": 9,
            "xtick.labelsize": 9.5,
            "ytick.labelsize": 9.5,
        }
    )

    fig, axes = plt.subplots(3, 1, figsize=(10.5, 10.2), sharex=True, dpi=220)
    fig.suptitle(
        "Part 2A: AISI 4140 Power-Transmission Shaft (d = 45 mm, 35 kW @ 1500 RPM) — 3D Combined Loading",
        fontsize=12.5,
        fontweight="bold",
        y=0.985,
    )

    def add_station_guides(ax: plt.Axes) -> None:
        for xp in (0.0, x1, x2, L):
            ax.axvline(xp, color="#888888", linestyle=":", linewidth=0.9, alpha=0.75)
        ax.grid(True, linestyle="--", linewidth=0.5, alpha=0.45)

    # Panel 1: 3D Bending Moments
    ax0 = axes[0]
    add_station_guides(ax0)
    ax0.plot(x, Mz, color="#1f77b4", linewidth=1.8, linestyle="--", label=r"$M_z(x)$ (x-y plane)")
    ax0.plot(x, My, color="#2ca02c", linewidth=1.8, linestyle="-.", label=r"$M_y(x)$ (x-z plane)")
    ax0.plot(x, Mres, color="#d62728", linewidth=2.5, label=r"$M_{\mathrm{res}}(x) = \sqrt{M_y^2 + M_z^2}$")
    ax0.fill_between(x, 0.0, Mres, color="#d62728", alpha=0.08)
    ax0.axhline(0.0, color="#333333", linewidth=0.8)
    ax0.scatter([crit["x_m"]], [crit["Mres_Nm"]], color="#d62728", s=55, zorder=5)
    ax0.annotate(
        f"Peak $M_{{\\mathrm{{res}}}}$ = {crit['Mres_Nm']:.1f} N·m\n@ Gear 2 (x = {x2:.2f} m)",
        xy=(crit["x_m"], crit["Mres_Nm"]),
        xytext=(0.24, 462.0),
        arrowprops=dict(arrowstyle="->", color="#d62728", lw=1.2),
        fontsize=8.8,
        fontweight="bold",
        color="#a61c1c",
        bbox=dict(boxstyle="round,pad=0.3", fc="#fff5f5", ec="#d62728", lw=0.8),
    )
    ax0.text(0.006, 535, "Brg A", fontsize=8.5, color="#444444", fontweight="bold")
    ax0.text(x1 - 0.008, 535, "Gear 1 (Helical)", ha="right", fontsize=8.5, color="#444444", fontweight="bold")
    ax0.text(x2 + 0.008, 535, "Gear 2 (Orthog.)", ha="left", fontsize=8.5, color="#444444", fontweight="bold")
    ax0.text(L - 0.006, 535, "Brg B", ha="right", fontsize=8.5, color="#444444", fontweight="bold")
    ax0.set_ylabel("Bending Moment [N·m]")
    ax0.set_ylim(-40, 580)
    ax0.set_title("3D Bending Moment Diagrams ($M_z$, $M_y$, and Resultant $M_{\\mathrm{res}}$)")
    ax0.legend(loc="lower center", frameon=True, framealpha=0.94, ncol=3)

    # Panel 2: Torque T(x) and Axial Force Fa(x)
    ax1 = axes[1]
    add_station_guides(ax1)
    l1, = ax1.plot(x, Tq, color="#9467bd", linewidth=2.4, label=r"Torque $T(x)$ [N·m]")
    ax1.fill_between(x, 0.0, Tq, color="#9467bd", alpha=0.14)
    ax1.set_ylabel("Internal Torque $T(x)$ [N·m]", color="#6a3d9a")
    ax1.tick_params(axis="y", labelcolor="#6a3d9a")
    ax1.set_ylim(-25, 290)
    ax1.text(
        0.325,
        118.0,
        f"Transmitted Torque\n$T_0 = {float(res2a['T0']):.2f}$ N·m",
        ha="center",
        va="center",
        color="#54278f",
        fontweight="bold",
        fontsize=9.2,
        bbox=dict(boxstyle="round,pad=0.28", fc="#faf6ff", ec="#9467bd", lw=0.7, alpha=0.9),
    )

    ax1_r = ax1.twinx()
    l2, = ax1_r.plot(x, Fa, color="#ff7f0e", linewidth=2.2, linestyle="--", label=r"Axial Load $F_a(x)$ [N]")
    ax1_r.fill_between(x, 0.0, Fa, color="#ff7f0e", alpha=0.12)
    ax1_r.set_ylabel("Internal Axial Force $F_a(x)$ [N]", color="#c85a00")
    ax1_r.tick_params(axis="y", labelcolor="#c85a00")
    ax1_r.set_ylim(-1520, 260)
    ax1_r.text(
        0.10,
        -600.0,
        "Axial Compression\n$F_a = -1200$ N\n(carried by Brg A)",
        ha="center",
        va="center",
        color="#a64b00",
        fontweight="bold",
        fontsize=8.8,
        bbox=dict(boxstyle="round,pad=0.28", fc="#fffaf2", ec="#ff7f0e", lw=0.7, alpha=0.9),
    )
    ax1.set_title("Internal Torque $T(x)$ and Helical Thrust Axial Force $F_a(x)$")
    ax1.legend(handles=[l1, l2], loc="lower right", frameon=True, framealpha=0.94)

    # Panel 3: von Mises Stress & DE-Goodman Fatigue Safety Factor
    ax2 = axes[2]
    add_station_guides(ax2)
    s1, = ax2.plot(x, sig_vm, color="#d62728", linewidth=2.4, label=r"von Mises Stress $\sigma_{\mathrm{vm}}(x)$ [MPa]")
    s2, = ax2.plot(x, sig_b, color="#1f77b4", linewidth=1.5, linestyle=":", label=r"Bending Stress $\sigma_b(x)$ [MPa]")
    ax2.fill_between(x, 0.0, sig_vm, color="#d62728", alpha=0.09)
    ax2.set_ylabel("Stress [MPa]", color="#b22222")
    ax2.tick_params(axis="y", labelcolor="#b22222")
    ax2.set_ylim(0, 78)

    ax2_r = ax2.twinx()
    s3, = ax2_r.plot(x, nf, color="#006d2c", linewidth=2.2, linestyle="-.", label=r"DE-Goodman Fatigue SF $n_f(x)$ (capped @ 16)")
    ax2_r.axhline(1.5, color="#006d2c", linestyle=":", linewidth=1.1, alpha=0.8)
    ax2_r.text(0.325, 0.55, "Target min $n_f = 1.5$", ha="center", color="#006d2c", fontsize=8.5, fontweight="bold")
    ax2_r.set_ylabel("Fatigue Safety Factor $n_f$ [-]", color="#006d2c")
    ax2_r.tick_params(axis="y", labelcolor="#006d2c")
    ax2_r.set_ylim(0, 17.5)

    ax2.scatter([crit["x_m"]], [crit["sigma_vm_MPa"]], color="#d62728", s=55, zorder=5)
    ax2_r.scatter([crit_fat["x_m"]], [crit_fat["SF_fatigue_goodman"]], color="#006d2c", s=55, zorder=5)
    ax2.annotate(
        f"Critical @ x = {crit['x_m']:.2f} m:\n"
        f"$\\sigma_{{\\mathrm{{vm}}}}$ = {crit['sigma_vm_MPa']:.2f} MPa ($SF_{{\\mathrm{{vm}}}}$ = {crit['SF_vm']:.2f})\n"
        f"DE-Goodman $n_f$ = {crit_fat['SF_fatigue_goodman']:.2f} ($K_f$ = 1.6)",
        xy=(crit["x_m"], crit["sigma_vm_MPa"]),
        xytext=(0.225, 22.5),
        arrowprops=dict(arrowstyle="->", color="#333333", lw=1.2),
        fontsize=8.6,
        bbox=dict(boxstyle="round,pad=0.30", fc="#f8fff8", ec="#006d2c", lw=0.9),
    )
    ax2.set_xlabel("Axial Position along Shaft $x$ [m]")
    ax2.set_xlim(0.0, L)
    ax2.set_title("Outer-Fiber Combined von Mises Stress & DE-Goodman Infinite-Life Fatigue Safety Factor")
    ax2.legend(handles=[s1, s2, s3], loc="upper center", frameon=True, framealpha=0.95, fontsize=8.4)

    fig.tight_layout(rect=[0, 0, 1, 0.968])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=220)
    plt.close(fig)


def plot_column_buckling(res2b: Dict[str, object], out_path: Path) -> None:
    """Generate crisp Euler vs J.B. Johnson + Secant curves with FEM mode shape inset."""
    mat = res2b["mat"]
    Sr_grid: np.ndarray = res2b["Sr_grid"]  # type: ignore[assignment]
    sig_euler: np.ndarray = res2b["sigma_euler_MPa"]  # type: ignore[assignment]
    sig_johnson: np.ndarray = res2b["sigma_johnson_MPa"]  # type: ignore[assignment]
    Sr_crit = float(res2b["Sr_crit"])  # type: ignore[arg-type]
    Sr_ref = float(res2b["Sr_ref"])  # type: ignore[arg-type]
    sig_fem_ref = float(res2b["sigma_cr1_fem_MPa"])  # type: ignore[arg-type]
    P_fem_kN = float(res2b["P_cr1_fem"]) * 1e-3  # type: ignore[arg-type]
    P_exact_kN = float(res2b["P_cr1_exact"]) * 1e-3  # type: ignore[arg-type]
    rel_err = abs(P_fem_kN - P_exact_kN) / P_exact_kN
    secant_curves: Dict[float, np.ndarray] = res2b["secant_curves_MPa"]  # type: ignore[assignment]

    x_nodes: np.ndarray = res2b["x_nodes"]  # type: ignore[assignment]
    w1_fem: np.ndarray = res2b["w1_fem"]  # type: ignore[assignment]
    w1_exact: np.ndarray = res2b["w1_exact"]  # type: ignore[assignment]
    w2_fem: np.ndarray = res2b["w2_fem"]  # type: ignore[assignment]
    w2_exact: np.ndarray = res2b["w2_exact"]  # type: ignore[assignment]
    L_ref = float(res2b["L_ref"])  # type: ignore[arg-type]

    sig_y_MPa = mat.sigma_y * 1e-6  # type: ignore[attr-defined]

    plt.rcParams.update(
        {
            "font.size": 10,
            "axes.titlesize": 12,
            "axes.labelsize": 10.8,
            "legend.fontsize": 9.0,
        }
    )

    fig, ax = plt.subplots(figsize=(10.8, 6.8), dpi=220)

    # Shaded Euler vs Johnson regimes
    ax.axvspan(10.0, Sr_crit, color="#fff3e0", alpha=0.45, label="_nolegend_")
    ax.axvspan(Sr_crit, 180.0, color="#e8f4fd", alpha=0.40, label="_nolegend_")

    # Yield line
    ax.axhline(sig_y_MPa, color="#444444", linestyle=":", linewidth=1.3, label=f"Yield Strength $\\sigma_y = {sig_y_MPa:.0f}$ MPa")

    # Euler hyperbola (dashed extension for Sr < Sr_crit, solid for Sr >= Sr_crit)
    mask_j = Sr_grid <= Sr_crit
    mask_e = Sr_grid >= Sr_crit
    ax.plot(
        Sr_grid[mask_j],
        np.minimum(sig_euler[mask_j], 660.0),
        color="#1f77b4",
        linestyle="--",
        linewidth=1.3,
        alpha=0.55,
        label="Euler Elastic Extension ($S_r < S_{r,\\mathrm{crit}}$)",
    )
    ax.plot(
        Sr_grid[mask_e],
        sig_euler[mask_e],
        color="#1f77b4",
        linewidth=2.8,
        label=r"Euler Buckling $\sigma_{\mathrm{cr}} = \pi^2 E / S_r^2$",
    )

    # J.B. Johnson parabola
    ax.plot(
        Sr_grid[mask_j],
        sig_johnson[mask_j],
        color="#d62728",
        linewidth=2.8,
        label=r"J.B. Johnson Inelastic Curve ($S_r \leq S_{r,\mathrm{crit}}$)",
    )

    # Transition marker
    ax.axvline(Sr_crit, color="#666666", linestyle="--", linewidth=1.1)
    ax.scatter([Sr_crit], [0.5 * sig_y_MPa], color="#111111", s=65, zorder=6)
    ax.annotate(
        f"Transition $S_{{r,\\mathrm{{crit}}}} = {Sr_crit:.2f}$\n($\\sigma_y/2 = {0.5*sig_y_MPa:.1f}$ MPa)",
        xy=(Sr_crit, 0.5 * sig_y_MPa),
        xytext=(Sr_crit - 46.0, 200.0),
        arrowprops=dict(arrowstyle="->", color="#222222", lw=1.1),
        fontsize=9.0,
        fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#555555", lw=0.8),
    )

    # Secant Formula eccentric knockdown curves
    sec_styles = {
        0.05: ("#2ca02c", "-.", r"Secant Formula ($ec/r^2 = 0.05$)"),
        0.25: ("#ff7f0e", "--", r"Secant Formula ($ec/r^2 = 0.25$)"),
        0.50: ("#9467bd", ":", r"Secant Formula ($ec/r^2 = 0.50$)"),
    }
    for ec_r2, (col, ls, lbl) in sec_styles.items():
        ax.plot(Sr_grid, secant_curves[ec_r2], color=col, linestyle=ls, linewidth=2.1, label=lbl)

    # 20-element FEM buckling verification point at L = 2.0 m
    ax.scatter([Sr_ref], [sig_fem_ref], color="#e31a1c", marker="*", s=220, edgecolor="#111111", linewidth=0.7, zorder=8,
               label=f"20-Elem Hermite FEM ($L=2.0$ m, $S_r={Sr_ref:.1f}$)")
    ax.annotate(
        f"FEM $P_{{\\mathrm{{cr}},1}} = {P_fem_kN:.3f}$ kN\n"
        f"Euler = {P_exact_kN:.3f} kN (err = {rel_err:.1e})\n"
        f"$\\sigma_{{\\mathrm{{cr}}}} = {sig_fem_ref:.1f}$ MPa",
        xy=(Sr_ref, sig_fem_ref),
        xytext=(Sr_ref - 8.0, 32.0),
        arrowprops=dict(arrowstyle="->", color="#b22222", lw=1.3),
        fontsize=8.8,
        fontweight="bold",
        color="#8b0000",
        bbox=dict(boxstyle="round,pad=0.32", fc="#fff8f8", ec="#d62728", lw=0.9),
    )

    ax.text(14.0, 558.0, "J.B. Johnson\n(Inelastic / Intermediate)", fontsize=9.5, fontweight="bold", color="#a61c1c")
    ax.text(102.0, 255.0, "Euler Elastic\nRegime", fontsize=9.5, fontweight="bold", color="#155a8a")

    ax.set_xlim(10.0, 180.0)
    ax.set_ylim(0.0, 615.0)
    ax.set_xlabel(r"Effective Slenderness Ratio $S_r = KL/r$ [-]")
    ax.set_ylabel(r"Critical / Allowable Average Stress $P/A$ [MPa]")
    ax.set_title(
        "Part 2B: Steel 1045 Hollow Strut (OD 50 / ID 42 mm, Pinned-Pinned) — Euler, J.B. Johnson & Secant Curves",
        fontweight="bold",
        pad=10,
    )
    ax.grid(True, linestyle="--", linewidth=0.5, alpha=0.5)
    ax.legend(loc="lower left", frameon=True, framealpha=0.94, fontsize=8.4)

    # Inset: 20-element Hermite FEM Buckling Mode Shapes (Mode 1 & Mode 2)
    ax_ins = ax.inset_axes([0.56, 0.56, 0.41, 0.38])
    x_fine = np.linspace(0.0, L_ref, 200)
    ax_ins.plot(x_fine / L_ref, np.sin(np.pi * x_fine / L_ref), color="#1f77b4", lw=1.8, label="Exact Mode 1")
    ax_ins.scatter(x_nodes / L_ref, w1_fem, color="#d62728", s=22, zorder=5, label="FEM Mode 1 (20 el)")
    ax_ins.plot(x_fine / L_ref, np.sin(2.0 * np.pi * x_fine / L_ref), color="#2ca02c", lw=1.3, ls="--", label="Exact Mode 2")
    ax_ins.scatter(x_nodes / L_ref, w2_fem, color="#ff7f0e", marker="^", s=18, zorder=5, label="FEM Mode 2")
    ax_ins.axhline(0.0, color="#555555", lw=0.7)
    ax_ins.set_title("FEM Eigenvalue Buckling Modes ($L = 2.0$ m)", fontsize=9.0, fontweight="bold")
    ax_ins.set_xlabel("$x / L$ [-]", fontsize=8.2)
    ax_ins.set_ylabel("Norm. $w(x)$", fontsize=8.2)
    ax_ins.set_xlim(0.0, 1.0)
    ax_ins.set_ylim(-1.18, 1.25)
    ax_ins.tick_params(labelsize=8.0)
    ax_ins.grid(True, linestyle=":", linewidth=0.5, alpha=0.6)
    ax_ins.legend(loc="lower left", fontsize=7.0, frameon=True, framealpha=0.9, ncol=2)

    fig.subplots_adjust(left=0.075, right=0.975, top=0.93, bottom=0.095)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=220)
    plt.close(fig)


# =============================================================================
# Main Execution & 9-Section Korean Engineering Report Generation
# =============================================================================
def main() -> None:
    out_dir = ROOT_DIR / "outputs" / "shaft_and_buckling"
    out_dir.mkdir(parents=True, exist_ok=True)

    verifier = StaticVerifier("Benchmark 2: 3D Power-Transmission Shaft & Column Buckling")

    res2a = run_part_2a(verifier)
    res2b = run_part_2b(verifier)

    # Export CSV & generate both high-DPI plots
    csv_path = out_dir / "shaft_stress_profile.csv"
    export_shaft_csv(res2a["profile"], csv_path)  # type: ignore[arg-type]

    plot_shaft = out_dir / "shaft_3d_bmd_and_stress.png"
    plot_buckling = out_dir / "column_buckling_curves.png"
    plot_shaft_bmd_and_stress(res2a, plot_shaft)
    plot_column_buckling(res2b, plot_buckling)

    # Build 9-section Korean engineering report
    mat2a = res2a["mat"]
    sec2a = res2a["sec"]
    crit = res2a["crit"]
    crit_fat = res2a["crit_fat"]
    mat2b = res2b["mat"]
    sec2b = res2b["sec"]
    sec_ref = res2b["secant_ref_at_2m"]

    parameters = {
        "Part 2A 재질": f"{mat2a.name} (E={mat2a.E*1e-9:.0f} GPa, σ_y={mat2a.sigma_y*1e-6:.0f} MPa, σ_u={mat2a.sigma_u*1e-6:.0f} MPa, σ_e={mat2a.sigma_e*1e-6:.0f} MPa)",
        "Part 2A 축 형상": f"중실 원형축 d = 45 mm, 스팬 L = 0.60 m (A={sec2a.A*1e6:.2f} mm², I={sec2a.I_strong*1e12:.2f} mm⁴, J={sec2a.J_torsion*1e12:.2f} mm⁴)",
        "Part 2A 동력/토크": f"P = 35 kW @ N = 1500 RPM (ω = {res2a['omega']:.2f} rad/s, T₀ = {res2a['T0']:.2f} N·m)",
        "Part 2A 기어 1 (x₁=0.20 m)": f"피치원 d_g1 = 180 mm, 압력각 20°, F_t1 = {res2a['F_t1']:.2f} N (-y), F_r1 = {res2a['F_r1']:.2f} N (-z), F_a1 = -1200 N (-x)",
        "Part 2A 기어 2 (x₂=0.45 m)": f"피치원 d_g2 = 120 mm, 압력각 20°, F_t2 = {res2a['F_t2']:.2f} N (+z), F_r2 = {res2a['F_r2']:.2f} N (-y)",
        "Part 2A 피로 파라미터": f"Marin 수정 내구한도 S_e = 0.55 σ_e = {res2a['Se']*1e-6:.2f} MPa, 필렛 피로 응력집중계수 K_f = {res2a['Kf']:.1f}",
        "Part 2B 재질": f"{mat2b.name} (E={mat2b.E*1e-9:.0f} GPa, σ_y={mat2b.sigma_y*1e-6:.0f} MPa)",
        "Part 2B 기둥 단면": f"중공 원형관 OD = 50 mm, ID = 42 mm (A={sec2b.A*1e6:.2f} mm², I={sec2b.I_strong*1e12:.2f} mm⁴, r={res2b['r_min']*1e3:.3f} mm)",
        "Part 2B 좌굴 경계/검증길이": f"양단 힌지(Pinned-Pinned, K = 1.0), FEM 검증 길이 L = 2.0 m (S_r = {res2b['Sr_ref']:.2f}), 설계 범위 S_r ∈ [10, 180]",
    }

    governing_md = r"""
### Part 2A — 3차원 복합하중 동력전달축 정해석 및 피로 해석

1. **전달 토크 및 3차원 기어 하중 분해**
   $$\omega = \frac{2\pi N}{60}, \qquad T_0 = \frac{P}{\omega}, \qquad F_{t,i} = \frac{2T_0}{d_{g,i}}, \qquad F_{r,i} = F_{t,i}\tan 20^\circ$$

2. **3차원 정적 평형방정식 ($x$-$y$ 및 $x$-$z$ 직교 평면)**
   $$\sum F_x = 0, \quad \sum F_y = 0, \quad \sum F_z = 0, \quad \sum M_y\big|_A = 0, \quad \sum M_z\big|_A = 0$$
   임의 위치 $x$에서의 합성 굽힘모멘트:
   $$M_{\text{res}}(x) = \sqrt{M_y(x)^2 + M_z(x)^2}$$

3. **외표면 임계점 3차원 주응력, von Mises 및 Tresca 정적 안전율**
   $$\sigma_b(x) = \frac{M_{\text{res}}(x) c}{I}, \qquad \sigma_{\text{ax}}(x) = \frac{F_a(x)}{A}, \qquad \tau_t(x) = \frac{T(x) c}{J}$$
   $$\sigma_{\text{vm}} = \sqrt{\sigma_x^2 + 3\tau_t^2}, \qquad SF_{\text{vm}} = \frac{\sigma_y}{\sigma_{\text{vm}}}, \qquad SF_{\text{Tresca}} = \frac{\sigma_y}{\sigma_1 - \sigma_3}$$

4. **DE-Goodman 무한수명 피로 안전율 (회전축 완전 양진 굽힘 + 정상 평균 토크/축력)**
   $$\sigma_a' = K_f \sigma_b, \qquad \sigma_m' = \sqrt{\sigma_{\text{ax}}^2 + 3\tau_t^2}, \qquad \frac{1}{n_f} = \frac{\sigma_a'}{S_e} + \frac{\sigma_m'}{\sigma_u}$$

---

### Part 2B — 기둥 좌굴 (Euler vs. J.B. Johnson + Hermite FEM 고유치 좌굴 + 편심 Secant 공식)

1. **Euler 좌굴 미분방정식 (SymPy 기호 검증)**
   $$EI w''(x) + P w(x) = 0, \qquad w(0)=w(L)=0 \implies P_{\text{cr},n} = \frac{n^2 \pi^2 E I}{L^2}$$

2. **20-요소 3차 Hermite 보 요소 행렬 고유치 좌굴 ($K_e \boldsymbol{\phi} = P_{\text{cr}} K_g \boldsymbol{\phi}$)**
   $$\mathbf{k}_e = \frac{EI}{h^3}\begin{bmatrix}12 & 6h & -12 & 6h \\ 6h & 4h^2 & -6h & 2h^2 \\ -12 & -6h & 12 & -6h \\ 6h & 2h^2 & -6h & 4h^2\end{bmatrix}, \qquad
   \mathbf{k}_g = \frac{1}{30h}\begin{bmatrix}36 & 3h & -36 & 3h \\ 3h & 4h^2 & -3h & -h^2 \\ -36 & -3h & 36 & -3h \\ 3h & -h^2 & -3h & 4h^2\end{bmatrix}$$

3. **Euler vs. J.B. Johnson 설계 곡선 및 전이 세장비**
   $$S_{r,\text{crit}} = \sqrt{\frac{2\pi^2 E}{\sigma_y}}, \qquad
   \sigma_{\text{cr}}(S_r) = \begin{cases}
   \sigma_y \left(1 - \dfrac{S_r^2}{2 S_{r,\text{crit}}^2}\right) & (S_r < S_{r,\text{crit}},\ \text{J.B. Johnson}) \\
   \dfrac{\pi^2 E}{S_r^2} & (S_r \ge S_{r,\text{crit}},\ \text{Euler})
   \end{cases}$$

4. **편심 하중 Secant 공식 (최외곽 섬유 초기 항복 기준)**
   $$\sigma_{\max} = \frac{P}{A}\left[1 + \frac{ec}{r^2}\sec\!\left(\frac{S_r}{2}\sqrt{\frac{P/A}{E}}\right)\right] = \sigma_y$$
"""

    intermediate_notes = (
        f"- **Part 2A 3차원 베어링 반력**: Bearing A ($x=0$)에서 $R_{{Ax}} = {res2a['R_Ax']:+.2f}\\text{{ N}}$, "
        f"$R_{{Ay}} = {res2a['R_Ay']:+.2f}\\text{{ N}}$, $R_{{Az}} = {res2a['R_Az']:+.2f}\\text{{ N}}$ "
        f"(합성 반경방향 반력 $R_{{A,\\text{{rad}}}} = {res2a['R_A_rad']:.2f}\\text{{ N}}$); "
        f"Bearing B ($x=0.60\\text{{ m}}$)에서 $R_{{By}} = {res2a['R_By']:+.2f}\\text{{ N}}$, "
        f"$R_{{Bz}} = {res2a['R_Bz']:+.2f}\\text{{ N}}$ ($R_{{B,\\text{{rad}}}} = {res2a['R_B_rad']:.2f}\\text{{ N}}$).\n"
        f"- **Part 2A 주요 단면 모멘트 비교**: 기어 1 ($x_1=0.20\\text{{ m}}$)에서 "
        f"$M_z = {res2a['st_x1_R']['Mz_Nm']:.2f}\\text{{ N·m}}$, $M_y = {res2a['st_x1_R']['My_Nm']:.2f}\\text{{ N·m}}$, "
        f"$M_{{\\text{{res}}}} = {res2a['st_x1_R']['Mres_Nm']:.2f}\\text{{ N·m}}$; "
        f"기어 2 ($x_2=0.45\\text{{ m}}$)에서 $M_z = {res2a['st_x2_L']['Mz_Nm']:.2f}\\text{{ N·m}}$, "
        f"$M_y = {res2a['st_x2_L']['My_Nm']:.2f}\\text{{ N·m}}$, $M_{{\\text{{res}}}} = {res2a['st_x2_L']['Mres_Nm']:.2f}\\text{{ N·m}}$로 "
        f"기어 2 위치가 축 전체의 지배 임계단면임.\n"
        f"- **Part 2A 24-요소 Hermite FEM 처짐 교차검증**: 최대 3D 합성 처짐 $\\delta_{{\\max}} = {res2a['delta_max_mm']:.4f}\\text{{ mm}}$, "
        f"베어링 경사각 $\\theta_A = {res2a['theta_A_mrad']:.3f}\\text{{ mrad}}$, $\\theta_B = {res2a['theta_B_mrad']:.3f}\\text{{ mrad}}$ "
        f"(볼베어링 일반 허용치 $< 4.0\\text{{ mrad}}$ 대비 여유 충분, Clapeyron 변형에너지 $U = {res2a['U_bend_J']:.5f}\\text{{ J}}$ 일치).\n"
        f"- **Part 2B FEM 고유치 좌굴 교차검증 ($L=2.0\\text{{ m}}$)**: 20-요소 3차 Hermite 보 행렬 고유치 1차 좌굴하중 "
        f"$P_{{\\text{{cr}},1,\\text{{FEM}}}} = {res2b['P_cr1_fem']*1e-3:.5f}\\text{{ kN}}$ 대 이론 Euler 해 "
        f"$P_{{\\text{{cr}},1,\\text{{Euler}}}} = {res2b['P_cr1_exact']*1e-3:.5f}\\text{{ kN}}$ "
        f"(상대오차 `{abs(res2b['P_cr1_fem']-res2b['P_cr1_exact'])/res2b['P_cr1_exact']:.2e}` $\\ll 10^{{-5}}$). "
        f"2차 좌굴모드 역시 $P_{{\\text{{cr}},2,\\text{{FEM}}}} = {res2b['P_cr2_fem']*1e-3:.3f}\\text{{ kN}}$ 대 이론 "
        f"${res2b['P_cr2_exact']*1e-3:.3f}\\text{{ kN}}$로 정확 일치.\n"
        f"- **Part 2B 중간주(Short/Intermediate) 비교 ($L=1.0\\text{{ m}}$, $S_r={res2b['Sr_short']:.2f} < S_{{r,\\text{{crit}}}}$)**: "
        f"J.B. Johnson 임계응력 ${res2b['sigma_johnson_short_MPa']:.2f}\\text{{ MPa}}$ ($P_{{\\text{{cr}}}} = {res2b['P_johnson_short_kN']:.2f}\\text{{ kN}}$)."
    )

    final_results_table = [
        ("Part 2A: 전달 토크 $T_0$", f"{res2a['T0']:.2f} N·m", "35 kW @ 1500 RPM 정상 동력 전달"),
        ("Part 2A: Bearing A / B 반경 반력", f"{res2a['R_A_rad']:.1f} N / {res2a['R_B_rad']:.1f} N", f"Bearing A 축방향 추력 반력 +{res2a['R_Ax']:.0f} N 추가 부담"),
        ("Part 2A: 최대 합성 굽힘모멘트 $M_{\\text{res,max}}$", f"{crit['Mres_Nm']:.2f} N·m @ x={crit['x_m']:.2f} m", "기어 2 직교 3D 합성 굽힘 지배 단면"),
        ("Part 2A: 임계점 3D 주응력 $(\\sigma_1, \\sigma_2, \\sigma_3)$", f"({crit['sigma_1_MPa']:.2f}, {crit['sigma_2_MPa']:.2f}, {crit['sigma_3_MPa']:.2f}) MPa", "외표면 굽힘+비틀림 평면응력 상태"),
        ("Part 2A: 최대 von Mises 응력 / 정적 안전율", f"{crit['sigma_vm_MPa']:.2f} MPa (SF_vm={crit['SF_vm']:.2f}, SF_Tresca={crit['SF_tresca']:.2f})", "항복 대비 충분한 정적 여유 (SF ≥ 2.0 PASS)"),
        ("Part 2A: DE-Goodman 무한수명 피로 안전율 $n_f$", f"{crit_fat['SF_fatigue_goodman']:.3f} @ x={crit_fat['x_m']:.2f} m", "K_f=1.6, S_e=233.75 MPa 기준 무한수명 만족 (n_f ≥ 1.5 PASS)"),
        ("Part 2A: 최대 3D 축 처짐 / 최대 베어링 경사각", f"{res2a['delta_max_mm']:.4f} mm / {max(res2a['theta_A_mrad'], res2a['theta_B_mrad']):.3f} mrad", "24-요소 Hermite FEM vs 해석해 오차 < 1e-10"),
        ("Part 2B: Euler-Johnson 전이 세장비 $S_{r,\\text{crit}}$", f"{res2b['Sr_crit']:.2f} (σ_cr = 265.0 MPa)", "탄성 좌굴과 비탄성 좌굴의 C¹ 연속 전이점"),
        ("Part 2B: 1차 좌굴하중 ($L=2.0$ m, FEM vs Euler)", f"{res2b['P_cr1_fem']*1e-3:.4f} kN vs {res2b['P_cr1_exact']*1e-3:.4f} kN", f"상대오차 {abs(res2b['P_cr1_fem']-res2b['P_cr1_exact'])/res2b['P_cr1_exact']:.2e} (< 1e-5 PASS), σ_cr={res2b['sigma_cr1_fem_MPa']:.2f} MPa"),
        ("Part 2B: 편심 Secant 하중 저감 ($L=2.0$ m, $ec/r^2=0.05$)", f"{sec_ref[0.05]['P_kN']:.2f} kN ({sec_ref[0.05]['sigma_MPa']:.1f} MPa)", f"Euler 대비 -{sec_ref[0.05]['knockdown_pct']:.1f}% 항복 저감"),
        ("Part 2B: 편심 Secant 하중 저감 ($L=2.0$ m, $ec/r^2=0.25$)", f"{sec_ref[0.25]['P_kN']:.2f} kN ({sec_ref[0.25]['sigma_MPa']:.1f} MPa)", f"Euler 대비 -{sec_ref[0.25]['knockdown_pct']:.1f}% 항복 저감"),
        ("Part 2B: 편심 Secant 하중 저감 ($L=2.0$ m, $ec/r^2=0.50$)", f"{sec_ref[0.50]['P_kN']:.2f} kN ({sec_ref[0.50]['sigma_MPa']:.1f} MPa)", f"Euler 대비 -{sec_ref[0.50]['knockdown_pct']:.1f}% 항복 저감"),
    ]

    report_path = generate_static_report(
        title="Benchmark 2: 3D 동력전달축 복합하중·피로 및 중공기둥 좌굴 해석",
        out_dir=out_dir,
        given_summary=(
            "본 벤치마크는 기계 구조 정해석의 두 핵심 문제인 **(Part 2A) 직교 평면 기어 하중을 받는 3차원 동력전달축의 "
            "복합응력·무한수명 피로 해석**과 **(Part 2B) 중공 원형강관 기둥의 탄성/비탄성 좌굴(Euler, J.B. Johnson), "
            "20-요소 행렬 고유치 좌굴(FEM), 그리고 편심 하중 Secant 공식 저감 해석**을 통합 검증합니다."
        ),
        parameters=parameters,
        objectives=[
            "Part 2A: x-y 및 x-z 양 평면의 정확한 3D 베어링 반력 산출 및 5축 정적 평형(< 1e-10) 검증",
            "Part 2A: 축 길이 방향 M_y(x), M_z(x), M_res(x), T(x), F_a(x), 3D 주응력, von Mises/Tresca 안전율 및 DE-Goodman 피로 안전율 분포 도출",
            "Part 2B: SymPy를 통한 Euler 좌굴 지배미분방정식 및 양단 힌지 경계조건 잔차 0 기호 검증",
            "Part 2B: 20-요소 Hermite 보 K_e/K_g 일반화 고유치 문제의 1차 좌굴하중을 이론 Euler 해와 1e-5 이내 교차검증",
            "Part 2B: 세장비 S_r ∈ [10, 180] 구간의 Euler-Johnson 설계 곡선 및 편심비 ec/r² = 0.05, 0.25, 0.50 Secant 저감 곡선 구축",
        ],
        boundary_and_loads=[
            "Part 2A: Bearing A(x=0 m)는 반경(y, z) 및 축방향(x) 구속 지지, Bearing B(x=0.60 m)는 반경(y, z) 단순 지지(축방향 자유)",
            "Part 2A: Gear 1(x=0.20 m) 입력 토크 +T₀, 접선력 -F_t1(y), 반경력 -F_r1(z), 헬리컬 축추력 F_a1=-1200 N(x); Gear 2(x=0.45 m) 출력 토크 -T₀, 접선력 +F_t2(z), 반경력 -F_r2(y)",
            "Part 2B: 중공 원형관 양단 힌지 지지(w(0)=w(L)=0, M(0)=M(L)=0, 유효좌굴길이계수 K=1.0), 중심 압축하중 P 및 편심비 ec/r² = 0.05, 0.25, 0.50 적용",
        ],
        assumptions=[
            "선형 탄성·등방성 재료(AISI 4140 QT 및 AISI 1045 CD)와 미소 변형 Euler-Bernoulli 보 이론 적용",
            "Part 2A: 헬리컬 기어 추력 F_a1은 축 중심선 축하중으로 모델링(기어 피치원 편심 모멘트 F_a1·r_g1은 국부 허브 효과로 분리)",
            "Part 2A: 회전축의 굽힘응력은 완전 양진(σ_a = K_f σ_b), 토크 및 축추력은 정상 평균응력(σ_m, τ_m)으로 DE-Goodman 기준 적용",
            "Part 2B: 관벽 두께비 t/D = 4/50 = 0.08로 국부 관벽 좌굴(local shell buckling)보다 전체 기둥 좌굴(global flexural buckling)이 선행함",
        ],
        governing_equations_md=governing_md,
        verif=verifier.report,
        final_results_table=final_results_table,
        plot_files=[plot_shaft, plot_buckling],
        csv_files=[("Part 2A 3D 축 단면력·응력·안전율 프로파일 (FEM 비교용)", csv_path)],
        intermediate_notes=intermediate_notes,
        limitations=[
            "Part 2A에서 헬리컬 기어 치면 피치반경에 작용하는 축추력 편심 모멘트(F_a1·r_g1 = -108 N·m)와 단차/키홈 3차원 노치 형상은 향후 ANSYS Mechanical 3D 솔리드 정해석으로 보강할 수 있습니다.",
            "Part 2A의 DE-Goodman 피로 해석은 일정 진폭 정상 운전을 가정하므로, 시동/정지 충격 토크가 큰 경우 Miner 누적 피로손상법 및 ASME-Elliptic 기준 병행 검토가 권장됩니다.",
            "Part 2B의 좌굴 해석은 선형 분기(linear bifurcation) 및 탄성 초기항복(Secant) 기준이며, 실제 잔류응력과 초기 처짐이 결합된 비선형 좌굴 후 거동(post-buckling)은 기하·재료 비선형 Arc-Length(Riks) FEM 해석으로 확장할 수 있습니다.",
        ],
    )

    print(verifier.report.summary_text())
    print(f"\nGenerated plots:\n  - {plot_shaft}\n  - {plot_buckling}")
    print(f"Generated CSV:\n  - {csv_path}")
    print(f"Generated report:\n  - {report_path}")

    assert verifier.report.passed, "One or more structural statics verification checks FAILED!"
    assert not verifier.report.warnings, f"Unexpected warnings: {verifier.report.warnings}"


if __name__ == "__main__":
    main()
