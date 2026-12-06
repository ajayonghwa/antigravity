"""Benchmark 3: Four Classic Mechanical Component Static Analyses.

Parts covered:
  3A. Lame Shrink/Press-Fit Steel Hub on Solid Steel Shaft
  3B. Hertzian 3D Sphere-on-Flat Static Contact (Steel Ball on Al 6061 Plate)
  3C. Axisymmetric Circular Plate under Uniform Pressure (Clamped vs Simply-Supported)
  3D. Preloaded Bolted Joint Analysis (Shigley M12 Class 10.9, 30-deg Rotscher Frusta)

Generates:
  - outputs/contact_pressfit_plate/pressfit_hertz_stresses.png
  - outputs/contact_pressfit_plate/circular_plate_and_bolt.png
  - outputs/contact_pressfit_plate/pressfit_and_hertz_profiles.csv
  - outputs/contact_pressfit_plate/report.md
"""

from __future__ import annotations

import csv
import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.integrate import quad
from scipy.optimize import minimize_scalar
import sympy as sp

# Ensure eq_static root is on sys.path when executed directly
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.materials import STRUCTURAL_MATERIALS
from core.reporter import generate_static_report
from core.verifier import StaticVerifier


def configure_matplotlib() -> None:
    """Configure clean publication-style typography."""
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "axes.edgecolor": "#333333",
            "axes.linewidth": 0.9,
            "axes.grid": True,
            "grid.alpha": 0.28,
            "grid.linestyle": "--",
            "legend.framealpha": 0.92,
            "figure.dpi": 200,
        }
    )


def solve_part_3a_pressfit(verif: StaticVerifier) -> dict:
    """Part 3A: Lame shrink/press-fit solid steel shaft into steel hub."""
    mat = STRUCTURAL_MATERIALS["steel_1045"]
    E = mat.E
    nu = mat.nu
    sigma_y = mat.sigma_y

    r_i = 25.0e-3       # interface radius [m]
    r_o = 50.0e-3       # hub outer radius [m]
    L = 40.0e-3         # axial contact length [m]
    delta_r = 0.025e-3  # radial interference [m] (50 um diametral)
    mu = 0.15           # friction coefficient [-]

    # 1. Symbolic Lame solution and ODE/BC verification via SymPy
    r_s, ri_s, ro_s, pi_s = sp.symbols("r r_i r_o p_i", positive=True, real=True)
    sigma_r_expr = (pi_s * ri_s**2 / (ro_s**2 - ri_s**2)) * (1 - ro_s**2 / r_s**2)
    sigma_t_expr = (pi_s * ri_s**2 / (ro_s**2 - ri_s**2)) * (1 + ro_s**2 / r_s**2)

    lame_ode_res = sp.diff(sigma_r_expr, r_s) + (sigma_r_expr - sigma_t_expr) / r_s
    verif.check_bvp_residual(
        "Part 3A Lame Radial Equilibrium",
        lame_ode_res,
        detail="d(sigma_r)/dr + (sigma_r - sigma_theta)/r == 0 identically",
    )

    bc_ri_sym = sp.simplify(sigma_r_expr.subs(r_s, ri_s) - (-pi_s))
    bc_ro_sym = sp.simplify(sigma_r_expr.subs(r_s, ro_s))

    # 2. Interface pressure p_i: general dissimilar-material vs same-material closed form
    # General plane-stress radial compatibility: u_hub(r_i) - u_shaft(r_i) = delta_r
    c_hub = ((r_o**2 + r_i**2) / (r_o**2 - r_i**2) + nu) / E
    c_shaft = (1.0 - nu) / E
    p_i = delta_r / (r_i * (c_hub + c_shaft))
    p_i_same_mat = (E * delta_r / (2.0 * r_i)) * (1.0 - (r_i / r_o) ** 2)

    verif.check_quantity_match(
        "Part 3A Press-Fit Interface Pressure Cross-Check",
        measured=p_i / 1e6,
        expected=p_i_same_mat / 1e6,
        rel_tol=1e-12,
        unit="MPa",
        detail="General radial compatibility matches same-material Lame formula",
    )

    # Numeric BC check normalized by p_i
    sigma_r_hub_fn = lambda r: (p_i * r_i**2 / (r_o**2 - r_i**2)) * (1.0 - (r_o / r) ** 2)
    sigma_t_hub_fn = lambda r: (p_i * r_i**2 / (r_o**2 - r_i**2)) * (1.0 + (r_o / r) ** 2)
    verif.check_boundary_conditions(
        "Part 3A Lame Hub BCs",
        {
            "sym_bc_ri": float(bc_ri_sym),
            "sym_bc_ro": float(bc_ro_sym),
            "(sigma_r(r_i)+p_i)/p_i": (sigma_r_hub_fn(r_i) + p_i) / p_i,
            "sigma_r(r_o)/p_i": sigma_r_hub_fn(r_o) / p_i,
        },
        tol=1e-12,
    )

    # 3. Radial stress profiles in hub and shaft
    r_hub = np.linspace(r_i, r_o, 201)
    sr_hub = sigma_r_hub_fn(r_hub)
    st_hub = sigma_t_hub_fn(r_hub)
    svm_hub = np.array([mat.von_mises_3d(sr, st, 0.0) for sr, st in zip(sr_hub, st_hub)])

    # Critical hub inner bore (r = r_i)
    sr_bore = float(sr_hub[0])
    st_bore = float(st_hub[0])
    svm_bore = float(svm_hub[0])
    s1_b, _, s3_b = mat.principal_stresses_3d(sr_bore, st_bore, 0.0)
    sf_vm_bore = mat.safety_factor_vm(svm_bore)
    sf_tresca_bore = mat.safety_factor_tresca(s1_b, s3_b)

    verif.check_safety_factor(
        "Part 3A Hub Inner Bore (von Mises)",
        sf=sf_vm_bore,
        min_sf=1.5,
        detail=f"sigma_vm={svm_bore/1e6:.2f} MPa vs Sy={sigma_y/1e6:.0f} MPa (Tresca SF={sf_tresca_bore:.2f})",
    )

    # 4. Clapeyron elastic strain energy check: U_hub + U_shaft == 0.5 * (2*pi*r_i*L*p_i) * delta_r
    def u_density_hub(r: float) -> float:
        sr = sigma_r_hub_fn(r)
        st = sigma_t_hub_fn(r)
        return 0.5 / E * (sr**2 + st**2 - 2.0 * nu * sr * st) * 2.0 * math.pi * r * L

    U_hub, _ = quad(u_density_hub, r_i, r_o, epsabs=1e-12, epsrel=1e-12)
    # Solid shaft: uniform sigma_r = sigma_theta = -p_i, sigma_z = 0
    U_shaft = (0.5 / E) * (2.0 * (1.0 - nu) * p_i**2) * (math.pi * r_i**2 * L)
    U_total = U_hub + U_shaft
    W_ext = 0.5 * (2.0 * math.pi * r_i * L * p_i) * delta_r

    verif.check_clapeyron_energy(
        U_strain=U_total,
        W_ext_half=W_ext,
        tol=1e-9,
        label="Part 3A Press-Fit Assembly",
    )

    # 5. Torque transmission capacity and axial slip force
    T_max = 2.0 * math.pi * (r_i**2) * L * mu * p_i
    F_axial_max = 2.0 * math.pi * r_i * L * mu * p_i

    # Radial displacement verification
    u_hub_ri = p_i * r_i * c_hub
    u_shaft_ri = -p_i * r_i * c_shaft
    verif.check_quantity_match(
        "Part 3A Radial Interference Compatibility",
        measured=(u_hub_ri - u_shaft_ri) * 1e6,
        expected=delta_r * 1e6,
        rel_tol=1e-12,
        unit="um",
        detail="u_hub(r_i) - u_shaft(r_i) == delta_r",
    )

    verif.add_sanity_line(
        f"[3A Press-Fit] p_i = {p_i/1e6:.2f} MPa, bore sigma_theta = {st_bore/1e6:.2f} MPa, "
        f"sigma_vm = {svm_bore/1e6:.2f} MPa (SF_vm = {sf_vm_bore:.2f}), T_max = {T_max:.1f} N*m"
    )

    return {
        "mat": mat,
        "r_i": r_i,
        "r_o": r_o,
        "L": L,
        "delta_r": delta_r,
        "mu": mu,
        "p_i": p_i,
        "r_hub": r_hub,
        "sr_hub": sr_hub,
        "st_hub": st_hub,
        "svm_hub": svm_hub,
        "sr_bore": sr_bore,
        "st_bore": st_bore,
        "svm_bore": svm_bore,
        "sf_vm_bore": sf_vm_bore,
        "sf_tresca_bore": sf_tresca_bore,
        "T_max": T_max,
        "F_axial_max": F_axial_max,
        "u_hub_ri": u_hub_ri,
        "u_shaft_ri": u_shaft_ri,
        "U_total": U_total,
    }


def hertz_axis_stress_ratios(zeta: np.ndarray | float, nu: float) -> tuple:
    """Exact Hertzian on-axis (r=0) stress ratios (sigma_r/p0, sigma_z/p0, tau_max/p0, sigma_vm/p0)."""
    z_arr = np.asarray(zeta, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        z_atan = np.where(z_arr > 0.0, z_arr * np.arctan(1.0 / z_arr), 0.0)
    sr_over_p0 = -(1.0 + nu) * (1.0 - z_atan) + 0.5 / (1.0 + z_arr**2)
    sz_over_p0 = -1.0 / (1.0 + z_arr**2)
    tau_over_p0 = 0.5 * np.abs(sr_over_p0 - sz_over_p0)
    svm_over_p0 = np.abs(sr_over_p0 - sz_over_p0)
    return sr_over_p0, sz_over_p0, tau_over_p0, svm_over_p0


def solve_part_3b_hertz(verif: StaticVerifier) -> dict:
    """Part 3B: 3D Hertzian sphere-on-flat contact (steel ball on Al 6061 plate)."""
    ball_mat = STRUCTURAL_MATERIALS["steel_4140"]
    plate_mat = STRUCTURAL_MATERIALS["aluminum_6061"]

    R = 12.5e-3   # sphere radius [m]
    F = 2000.0    # normal contact force [N]

    E_star = ball_mat.hertz_effective_modulus(plate_mat)
    a = (3.0 * F * R / (4.0 * E_star)) ** (1.0 / 3.0)
    p_0 = 3.0 * F / (2.0 * math.pi * a**2)
    p_mean = F / (math.pi * a**2)
    delta_approach = a**2 / R

    # Verify exact contact pressure integral == F (vertical equilibrium)
    F_integrated, _ = quad(lambda r: p_0 * math.sqrt(max(1.0 - (r / a) ** 2, 0.0)) * 2.0 * math.pi * r, 0.0, a)
    verif.check_global_equilibrium(
        sum_Fx=0.0,
        sum_Fy=F_integrated - F,
        sum_Mz=0.0,
        force_scale=F,
        moment_scale=F * a,
        tol=1e-10,
        label="Part 3B Hertz Contact Pressure Integral",
    )

    # Subsurface stress profile along z/a in [0, 3] for Al 6061 (nu = 0.33)
    nu_plate = plate_mat.nu
    zeta_grid = np.linspace(0.0, 3.0, 201)
    sr_r, sz_r, tau_r, svm_r = hertz_axis_stress_ratios(zeta_grid, nu_plate)
    sr = sr_r * p_0
    sz = sz_r * p_0
    tau = tau_r * p_0
    svm = svm_r * p_0

    # Exact subsurface shear peak via continuous optimization for Al 6061 (nu=0.33)
    res_al = minimize_scalar(
        lambda z: -float(hertz_axis_stress_ratios(z, nu_plate)[2]),
        bounds=(0.1, 1.5),
        method="bounded",
    )
    z_peak_over_a = float(res_al.x)
    tau_peak_over_p0 = float(-res_al.fun)
    tau_peak = tau_peak_over_p0 * p_0
    svm_peak = 2.0 * tau_peak

    # Also verify classic nu=0.30 textbook benchmark (tau_max = 0.3100 p0 at z/a = 0.4809)
    res_030 = minimize_scalar(
        lambda z: -float(hertz_axis_stress_ratios(z, 0.30)[2]),
        bounds=(0.1, 1.5),
        method="bounded",
    )
    verif.check_quantity_match(
        "Part 3B Hertz Peak Shear Ratio (nu=0.30 Benchmark)",
        measured=float(-res_030.fun),
        expected=0.3100,
        rel_tol=1e-3,
        detail=f"nu=0.30 peak tau_max/p0={-res_030.fun:.4f} at z/a={res_030.x:.4f}; Al 6061 (nu=0.33) gives {tau_peak_over_p0:.4f} at z/a={z_peak_over_a:.4f}",
    )
    verif.check_quantity_match(
        "Part 3B Hertz Peak Depth Ratio z/a (nu=0.30 Benchmark)",
        measured=float(res_030.x),
        expected=0.4809,
        rel_tol=1e-3,
        detail=f"Classic Hertz peak depth z/a ~ 0.481 (nu=0.30); Al 6061 (nu=0.33) peak at z/a={z_peak_over_a:.4f}",
    )

    # Plate static yield safety factor & elastic yield-onset load F_y
    sf_vm_plate = plate_mat.safety_factor_vm(svm_peak)
    F_yield_onset = F * (sf_vm_plate**3)  # since p_0 ~ F^(1/3)
    verif.check_safety_factor(
        "Part 3B Al 6061 Subsurface Contact Yield (von Mises)",
        sf=sf_vm_plate,
        min_sf=1.0,
        fail_below_min=False,
        detail=f"Subsurface sigma_vm={svm_peak/1e6:.1f} MPa > Al 6061 Sy={plate_mat.sigma_y/1e6:.0f} MPa (local brinelling above F_y={F_yield_onset:.1f} N)",
    )

    # Elastic Hertz work-energy check: U = int_0^delta F(d) dd = (2/5) * F * delta
    U_hertz = (2.0 / 5.0) * F * delta_approach
    U_hertz_num, _ = quad(
        lambda d: (4.0 / 3.0) * E_star * math.sqrt(R) * (d**1.5),
        0.0,
        delta_approach,
        epsabs=1e-14,
        epsrel=1e-13,
    )
    verif.check_quantity_match(
        "Part 3B Nonlinear Hertz Elastic Energy",
        measured=U_hertz_num,
        expected=U_hertz,
        rel_tol=1e-9,
        unit="J",
        detail="U = integral F(delta) d(delta) == (2/5) F * delta",
    )

    verif.add_sanity_line(
        f"[3B Hertz Contact] E* = {E_star/1e9:.2f} GPa, a = {a*1e3:.3f} mm, p_0 = {p_0/1e6:.1f} MPa, "
        f"tau_max = {tau_peak/1e6:.1f} MPa ({tau_peak_over_p0:.4f}*p_0) at z = {z_peak_over_a:.3f}*a (Al SF_vm = {sf_vm_plate:.3f})"
    )

    return {
        "ball_mat": ball_mat,
        "plate_mat": plate_mat,
        "R": R,
        "F": F,
        "E_star": E_star,
        "a": a,
        "p_0": p_0,
        "p_mean": p_mean,
        "delta_approach": delta_approach,
        "zeta": zeta_grid,
        "z_m": zeta_grid * a,
        "sr": sr,
        "sz": sz,
        "tau": tau,
        "svm": svm,
        "tau_over_p0": tau_r,
        "z_peak_over_a": z_peak_over_a,
        "tau_peak_over_p0": tau_peak_over_p0,
        "tau_peak": tau_peak,
        "svm_peak": svm_peak,
        "sf_vm_plate": sf_vm_plate,
        "F_yield_onset": F_yield_onset,
        "U_hertz": U_hertz,
    }


def solve_part_3c_circular_plate(verif: StaticVerifier) -> dict:
    """Part 3C: Axisymmetric Al 6061 circular plate under uniform pressure (clamped vs simply supported)."""
    mat = STRUCTURAL_MATERIALS["aluminum_6061"]
    E = mat.E
    nu = mat.nu
    sigma_y = mat.sigma_y

    a_p = 150.0e-3   # plate radius [m]
    h = 8.0e-3       # plate thickness [m]
    p_0 = 0.40e6     # uniform pressure [Pa]
    D = E * h**3 / (12.0 * (1.0 - nu**2))

    # 1. Symbolic Kirchhoff biharmonic PDE & BC verification via SymPy
    r_s, a_s, p_s, D_s, nu_s = sp.symbols("r a p_0 D nu", positive=True, real=True)

    def biharmonic_op(w_expr: sp.Expr) -> sp.Expr:
        lap = (1 / r_s) * sp.diff(r_s * sp.diff(w_expr, r_s), r_s)
        return (1 / r_s) * sp.diff(r_s * sp.diff(lap, r_s), r_s)

    def moment_r_op(w_expr: sp.Expr) -> sp.Expr:
        return -D_s * (sp.diff(w_expr, r_s, 2) + (nu_s / r_s) * sp.diff(w_expr, r_s))

    w_c_sym = (p_s / (64 * D_s)) * (a_s**2 - r_s**2) ** 2
    w_ss_sym = (p_s / (64 * D_s)) * (a_s**2 - r_s**2) * (((5 + nu_s) / (1 + nu_s)) * a_s**2 - r_s**2)

    verif.check_bvp_residual(
        "Part 3C Circular Plate Clamped Biharmonic PDE",
        D_s * biharmonic_op(w_c_sym) - p_s,
        detail="D * nabla^4 w_clamped - p_0 == 0 identically",
    )
    verif.check_bvp_residual(
        "Part 3C Circular Plate Simply-Supported Biharmonic PDE",
        D_s * biharmonic_op(w_ss_sym) - p_s,
        detail="D * nabla^4 w_ss - p_0 == 0 identically",
    )

    bc_c_w = sp.simplify(w_c_sym.subs(r_s, a_s))
    bc_c_dw = sp.simplify(sp.diff(w_c_sym, r_s).subs(r_s, a_s))
    bc_ss_w = sp.simplify(w_ss_sym.subs(r_s, a_s))
    bc_ss_Mr = sp.simplify(moment_r_op(w_ss_sym).subs(r_s, a_s))

    verif.check_boundary_conditions(
        "Part 3C Plate Edge BCs (Clamped & Simply-Supported)",
        {
            "w_c(a)": float(bc_c_w),
            "w_c'(a)": float(bc_c_dw),
            "w_ss(a)": float(bc_ss_w),
            "M_r,ss(a)": float(bc_ss_Mr),
        },
        tol=1e-12,
    )

    # 2. Numerical profiles on r in [0, a_p]
    r_grid = np.linspace(0.0, a_p, 201)

    # Clamped
    w_c = (p_0 / (64.0 * D)) * (a_p**2 - r_grid**2) ** 2
    Mr_c = (p_0 / 16.0) * ((1.0 + nu) * a_p**2 - (3.0 + nu) * r_grid**2)
    Mt_c = (p_0 / 16.0) * ((1.0 + nu) * a_p**2 - (1.0 + 3.0 * nu) * r_grid**2)
    sr_c = 6.0 * Mr_c / h**2
    st_c = 6.0 * Mt_c / h**2
    svm_c = np.sqrt(sr_c**2 - sr_c * st_c + st_c**2)

    # Simply supported
    w_ss = (p_0 / (64.0 * D)) * (a_p**2 - r_grid**2) * (((5.0 + nu) / (1.0 + nu)) * a_p**2 - r_grid**2)
    Mr_ss = ((3.0 + nu) / 16.0) * p_0 * (a_p**2 - r_grid**2)
    Mt_ss = (p_0 / 16.0) * ((3.0 + nu) * a_p**2 - (1.0 + 3.0 * nu) * r_grid**2)
    sr_ss = 6.0 * Mr_ss / h**2
    st_ss = 6.0 * Mt_ss / h**2
    svm_ss = np.sqrt(sr_ss**2 - sr_ss * st_ss + st_ss**2)

    # Rim shear equilibrium check: Q_r(r) = -D d/dr(nabla^2 w) = -p_0*r/2
    Qr_a = -0.5 * p_0 * a_p
    F_total_p = p_0 * math.pi * a_p**2
    R_edge_total = -Qr_a * 2.0 * math.pi * a_p
    verif.check_global_equilibrium(
        sum_Fx=0.0,
        sum_Fy=R_edge_total - F_total_p,
        sum_Mz=0.0,
        force_scale=F_total_p,
        moment_scale=F_total_p * a_p,
        tol=1e-12,
        label="Part 3C Plate Rim Shear Balance",
    )

    # Clapeyron bending strain energy vs pressure work for both BCs
    def plate_energies(case: str) -> tuple[float, float]:
        if case == "clamped":
            w_fn = lambda r: (p_0 / (64.0 * D)) * (a_p**2 - r**2) ** 2
            dw_r = lambda r: (p_0 / (16.0 * D)) * (-a_p**2 + r**2)
            d2w = lambda r: (p_0 / (16.0 * D)) * (-a_p**2 + 3.0 * r**2)
        else:
            c = (5.0 + nu) / (1.0 + nu)
            w_fn = lambda r: (p_0 / (64.0 * D)) * (a_p**2 - r**2) * (c * a_p**2 - r**2)
            dw_r = lambda r: (p_0 / (32.0 * D)) * (-(c + 1.0) * a_p**2 + 2.0 * r**2)
            d2w = lambda r: (p_0 / (32.0 * D)) * (-(c + 1.0) * a_p**2 + 6.0 * r**2)

        U_b, _ = quad(
            lambda r: 0.5 * D * ((d2w(r) + dw_r(r)) ** 2 - 2.0 * (1.0 - nu) * d2w(r) * dw_r(r)) * 2.0 * math.pi * r,
            0.0,
            a_p,
        )
        W_e, _ = quad(lambda r: 0.5 * p_0 * w_fn(r) * 2.0 * math.pi * r, 0.0, a_p)
        return U_b, W_e

    U_c, W_c = plate_energies("clamped")
    U_ss, W_ss = plate_energies("ss")
    verif.check_clapeyron_energy(U_c, W_c, tol=1e-9, label="Part 3C Clamped Plate")
    verif.check_clapeyron_energy(U_ss, W_ss, tol=1e-9, label="Part 3C Simply-Supported Plate")

    w_max_c = float(w_c[0])
    w_max_ss = float(w_ss[0])
    svm_max_c = float(np.max(svm_c))
    svm_max_ss = float(np.max(svm_ss))
    sr_max_c = float(np.max(np.abs(sr_c)))
    sr_max_ss = float(np.max(np.abs(sr_ss)))
    sf_c = mat.safety_factor_vm(svm_max_c)
    sf_ss = mat.safety_factor_vm(svm_max_ss)

    verif.check_safety_factor(
        "Part 3C Clamped Plate Edge (von Mises)",
        sf=sf_c,
        min_sf=1.5,
        detail=f"sigma_vm={svm_max_c/1e6:.2f} MPa (|sigma_r|={sr_max_c/1e6:.2f} MPa) at r=a",
    )
    verif.check_safety_factor(
        "Part 3C Simply-Supported Plate Center (von Mises)",
        sf=sf_ss,
        min_sf=1.5,
        detail=f"sigma_vm={svm_max_ss/1e6:.2f} MPa at r=0",
    )

    verif.add_sanity_line(
        f"[3C Circular Plate] Clamped: w_max = {w_max_c*1e3:.3f} mm, sigma_vm = {svm_max_c/1e6:.1f} MPa (SF = {sf_c:.2f}) | "
        f"Simply-Supported: w_max = {w_max_ss*1e3:.3f} mm ({w_max_ss/w_max_c:.2f}x), sigma_vm = {svm_max_ss/1e6:.1f} MPa (SF = {sf_ss:.2f})"
    )

    return {
        "mat": mat,
        "a_p": a_p,
        "h": h,
        "p_0": p_0,
        "D": D,
        "r_grid": r_grid,
        "w_c": w_c,
        "w_ss": w_ss,
        "Mr_c": Mr_c,
        "Mt_c": Mt_c,
        "Mr_ss": Mr_ss,
        "Mt_ss": Mt_ss,
        "sr_c": sr_c,
        "st_c": st_c,
        "svm_c": svm_c,
        "sr_ss": sr_ss,
        "st_ss": st_ss,
        "svm_ss": svm_ss,
        "w_max_c": w_max_c,
        "w_max_ss": w_max_ss,
        "sr_max_c": sr_max_c,
        "sr_max_ss": sr_max_ss,
        "svm_max_c": svm_max_c,
        "svm_max_ss": svm_max_ss,
        "sf_c": sf_c,
        "sf_ss": sf_ss,
        "U_c": U_c,
        "U_ss": U_ss,
    }


def solve_part_3d_bolted_joint(verif: StaticVerifier) -> dict:
    """Part 3D: Shigley preloaded bolted joint (M12 Class 10.9 clamping two 20 mm steel plates)."""
    steel = STRUCTURAL_MATERIALS["steel_1045"]
    E_b = steel.E
    E_m = steel.E

    d = 12.0e-3        # nominal bolt diameter [m]
    A_t = 84.3e-6      # tensile stress area [m^2]
    A_d = 0.25 * math.pi * d**2
    S_p = 830.0e6      # Class 10.9 proof strength [Pa]
    L_g = 40.0e-3      # grip length (two 20 mm plates) [m]
    L_bolt = 55.0e-3   # standard ISO 4014 M12x55 bolt length [m]
    L_T = 2.0 * d + 6.0e-3  # ISO metric thread length = 30 mm
    l_d = L_bolt - L_T      # unthreaded shank in grip = 25 mm
    l_t = L_g - l_d         # threaded length in grip = 15 mm
    P = 25.0e3         # external tensile joint load [N]
    alpha_deg = 30.0
    tan_a = math.tan(math.radians(alpha_deg))
    d_w = 1.5 * d      # standard hex washer-face diameter = 18 mm

    # 1. Bolt stiffness k_b (Shigley Eq. 8-17)
    k_b = (A_d * A_t * E_b) / (A_d * l_t + A_t * l_d)

    # 2. Member stiffness k_m: two symmetric 20 mm 30-deg Rotscher frusta in series (Shigley Eq. 8-20)
    t_frustum = 0.5 * L_g
    num = (2.0 * t_frustum * tan_a + d_w - d) * (d_w + d)
    den = (2.0 * t_frustum * tan_a + d_w + d) * (d_w - d)
    k_single_frustum = (math.pi * E_m * d * tan_a) / math.log(num / den)
    k_m = 0.5 * k_single_frustum

    # Cross-check against Shigley Eq. 8-22 closed form for symmetric steel joint with D = 1.5*d
    k_m_eq822 = (tan_a * math.pi * E_m * d) / (
        2.0 * math.log(5.0 * (tan_a * L_g + 0.5 * d) / (tan_a * L_g + 2.5 * d))
    )
    verif.check_quantity_match(
        "Part 3D Rotscher Frusta Member Stiffness Cross-Check",
        measured=k_m / 1e6,
        expected=k_m_eq822 / 1e6,
        rel_tol=1e-12,
        unit="MN/m",
        detail="Two-frustum series formula matches Shigley Eq. 8-22",
    )

    # 3. Joint stiffness constant C and loads
    C = k_b / (k_b + k_m)
    F_p = A_t * S_p
    F_i = 0.75 * F_p
    F_b = F_i + C * P
    F_m = F_i - (1.0 - C) * P

    # Exact axial joint equilibrium: F_b - F_m == P
    verif.check_global_equilibrium(
        sum_Fx=0.0,
        sum_Fy=(F_b - F_m) - P,
        sum_Mz=0.0,
        force_scale=P,
        moment_scale=P * d,
        tol=1e-12,
        label="Part 3D Bolted Joint Axial Equilibrium (F_b - F_m = P)",
    )

    # Incremental stiffness matrix & Clapeyron energy check for external load P
    # 1-DOF joint separation displacement delta_P = P / (k_b + k_m)
    K_joint = np.array([[k_b + k_m]], dtype=float)
    verif.check_stiffness_matrix(K_joint, label="Part 3D Parallel Joint Stiffness (k_b + k_m)")
    delta_P = P / (k_b + k_m)
    U_inc = 0.5 * k_b * delta_P**2 + 0.5 * k_m * delta_P**2
    W_inc = 0.5 * P * delta_P
    verif.check_clapeyron_energy(U_inc, W_inc, tol=1e-12, label="Part 3D Bolted Joint Incremental Energy")

    # 4. Safety factors (Shigley Eq. 8-28, 8-29, 8-30)
    sigma_b = F_b / A_t
    n_p = S_p / sigma_b
    n_L = (F_p - F_i) / (C * P)
    n_0 = F_i / ((1.0 - C) * P)
    P_sep = F_i / (1.0 - C)
    P_proof = (F_p - F_i) / C

    verif.check_safety_factor(
        "Part 3D Bolt Proof-Load Yield Factor n_p",
        sf=n_p,
        min_sf=1.1,
        detail=f"sigma_b={sigma_b/1e6:.1f} MPa vs S_p={S_p/1e6:.0f} MPa (n_L={n_L:.2f}, n_0={n_0:.2f})",
    )
    verif.check_safety_factor(
        "Part 3D Joint Separation Factor n_0",
        sf=n_0,
        min_sf=1.5,
        detail=f"Separation load P_sep={P_sep/1e3:.2f} kN vs P={P/1e3:.1f} kN",
    )

    verif.add_sanity_line(
        f"[3D M12 10.9 Bolt] k_b = {k_b/1e6:.1f}, k_m = {k_m/1e6:.1f} MN/m (C = {C:.4f}), "
        f"F_i = {F_i/1e3:.2f} kN -> F_b = {F_b/1e3:.2f} kN, F_m = {F_m/1e3:.2f} kN | "
        f"n_p = {n_p:.2f}, n_L = {n_L:.2f}, n_0 = {n_0:.2f}"
    )

    return {
        "d": d,
        "A_t": A_t,
        "A_d": A_d,
        "S_p": S_p,
        "L_g": L_g,
        "L_bolt": L_bolt,
        "l_d": l_d,
        "l_t": l_t,
        "d_w": d_w,
        "P": P,
        "k_b": k_b,
        "k_m": k_m,
        "C": C,
        "F_p": F_p,
        "F_i": F_i,
        "F_b": F_b,
        "F_m": F_m,
        "sigma_b": sigma_b,
        "n_p": n_p,
        "n_L": n_L,
        "n_0": n_0,
        "P_sep": P_sep,
        "P_proof": P_proof,
        "delta_P": delta_P,
    }


def make_plots(out_dir: Path, p3a: dict, p3b: dict, p3c: dict, p3d: dict) -> list[Path]:
    """Generate the two high-resolution engineering figures."""
    configure_matplotlib()

    # --- Figure 1: Press-Fit (3A) & Hertz Subsurface Stresses (3B) ---
    fig1, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 5.2), constrained_layout=True)

    # Panel 1: Part 3A Lame Press-Fit (Shaft + Hub)
    r_shaft_mm = np.linspace(0.0, p3a["r_i"] * 1e3, 80)
    r_hub_mm = p3a["r_hub"] * 1e3
    sr_shaft_MPa = np.full_like(r_shaft_mm, -p3a["p_i"] / 1e6)
    svm_shaft_MPa = np.full_like(r_shaft_mm, p3a["p_i"] / 1e6)

    ax1.axvspan(0.0, p3a["r_i"] * 1e3, color="#e8eef5", alpha=0.55, label="Solid Steel Shaft")
    ax1.plot(r_shaft_mm, sr_shaft_MPa, color="#1f77b4", ls="--", lw=1.8)
    ax1.plot(r_shaft_mm, svm_shaft_MPa, color="#d62728", ls="--", lw=1.8)

    ax1.plot(r_hub_mm, p3a["st_hub"] / 1e6, color="#2ca02c", lw=2.3, label=r"Hub Hoop $\sigma_\theta(r)$")
    ax1.plot(r_hub_mm, p3a["sr_hub"] / 1e6, color="#1f77b4", lw=2.3, label=r"Radial $\sigma_r(r)$")
    ax1.plot(r_hub_mm, p3a["svm_hub"] / 1e6, color="#d62728", lw=2.5, label=r"von Mises $\sigma_{\mathrm{vm}}(r)$")
    ax1.axvline(p3a["r_i"] * 1e3, color="#222222", ls=":", lw=1.4)
    ax1.axhline(0.0, color="#666666", lw=0.8)

    ax1.scatter(
        [p3a["r_i"] * 1e3, p3a["r_i"] * 1e3, p3a["r_i"] * 1e3],
        [p3a["svm_bore"] / 1e6, p3a["st_bore"] / 1e6, p3a["sr_bore"] / 1e6],
        color=["#d62728", "#2ca02c", "#1f77b4"],
        s=42,
        zorder=5,
    )
    ax1.annotate(
        f"Bore $\\sigma_{{\\mathrm{{vm}}}}$ = {p3a['svm_bore']/1e6:.1f} MPa\n"
        f"(SF = {p3a['sf_vm_bore']:.2f}, $T_{{\\max}}$ = {p3a['T_max']:.0f} N·m)",
        xy=(p3a["r_i"] * 1e3, p3a["svm_bore"] / 1e6),
        xytext=(31.0, p3a["svm_bore"] / 1e6 - 18.0),
        fontsize=8.8,
        bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#d62728", alpha=0.92),
        arrowprops=dict(arrowstyle="->", color="#d62728", lw=1.1),
    )
    ax1.annotate(
        f"$-p_i$ = {-p3a['p_i']/1e6:.1f} MPa",
        xy=(p3a["r_i"] * 1e3, -p3a["p_i"] / 1e6),
        xytext=(31.5, -p3a["p_i"] / 1e6 - 22.0),
        fontsize=8.5,
        arrowprops=dict(arrowstyle="->", color="#1f77b4", lw=1.0),
    )
    ax1.set_title("Part 3A: Lamé Shrink/Press-Fit Stress Profile (Steel-on-Steel)", fontsize=11, fontweight="bold")
    ax1.set_xlabel("Radial Position $r$ [mm]")
    ax1.set_ylabel("Stress [MPa]")
    ax1.set_xlim(0, p3a["r_o"] * 1e3)
    ax1.set_ylim(-115, 220)
    ax1.legend(loc="upper left", fontsize=8.5)

    # Panel 2: Part 3B Hertzian Subsurface Stresses
    zeta = p3b["zeta"]
    p0 = p3b["p_0"]
    ax2.plot(zeta, p3b["sz"] / p0, color="#1f77b4", lw=2.3, label=r"$\sigma_z / p_0$ (Axial)")
    ax2.plot(zeta, p3b["sr"] / p0, color="#2ca02c", lw=2.3, label=r"$\sigma_r / p_0 = \sigma_\theta / p_0$ (Radial)")
    ax2.plot(zeta, p3b["tau"] / p0, color="#d62728", lw=2.5, label=r"$\tau_{\max} / p_0$ (Max Shear)")
    ax2.plot(zeta, p3b["svm"] / p0, color="#9467bd", lw=2.0, ls="--", label=r"$\sigma_{\mathrm{vm}} / p_0$ (von Mises)")
    ax2.axhline(0.0, color="#666666", lw=0.8)

    zp = p3b["z_peak_over_a"]
    tp = p3b["tau_peak_over_p0"]
    ax2.scatter([zp], [tp], color="#d62728", s=55, zorder=6)
    ax2.axvline(zp, color="#d62728", ls=":", lw=1.1, alpha=0.8)
    ax2.annotate(
        f"Peak $\\tau_{{\\max}}/p_0$ = {tp:.4f} at $z/a$ = {zp:.3f}\n"
        f"($\\tau_{{\\max}}$ = {p3b['tau_peak']/1e6:.0f} MPa, $p_0$ = {p0/1e6:.0f} MPa)",
        xy=(zp, tp),
        xytext=(0.95, 0.42),
        fontsize=8.6,
        bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#d62728", alpha=0.92),
        arrowprops=dict(arrowstyle="->", color="#d62728", lw=1.1),
    )
    ax2.set_title("Part 3B: Hertz 3D Subsurface Stresses (Steel Ball on Al 6061)", fontsize=11, fontweight="bold")
    ax2.set_xlabel("Normalized Depth $z / a$ [-]")
    ax2.set_ylabel("Normalized Stress $\\sigma / p_0$ [-]")
    ax2.set_xlim(0.0, 3.0)
    ax2.set_ylim(-1.08, 0.72)
    ax2.legend(loc="lower right", fontsize=8.5)

    p1 = out_dir / "pressfit_hertz_stresses.png"
    fig1.savefig(p1)
    plt.close(fig1)

    # --- Figure 2: Circular Plate (3C) & Preloaded Bolted Joint (3D) ---
    fig2, axes = plt.subplots(2, 2, figsize=(13.4, 8.6), constrained_layout=True)
    ax_w, ax_bm = axes[0, 0], axes[0, 1]
    ax_s, ax_bt = axes[1, 0], axes[1, 1]

    r_mm = p3c["r_grid"] * 1e3

    # Top-Left: Circular Plate Deflection w(r)
    ax_w.plot(r_mm, p3c["w_c"] * 1e3, color="#1f77b4", lw=2.4, label=f"Clamped ($w_{{\\max}}$={p3c['w_max_c']*1e3:.3f} mm)")
    ax_w.plot(r_mm, p3c["w_ss"] * 1e3, color="#d62728", lw=2.4, ls="--", label=f"Simply-Supported ($w_{{\\max}}$={p3c['w_max_ss']*1e3:.3f} mm)")
    ax_w.set_title("Part 3C: Circular Plate Deflection $w(r)$ ($p_0 = 0.40$ MPa)", fontsize=10.8, fontweight="bold")
    ax_w.set_xlabel("Radial Position $r$ [mm]")
    ax_w.set_ylabel("Transverse Deflection $w$ [mm]")
    ax_w.set_xlim(0, p3c["a_p"] * 1e3)
    ax_w.legend(loc="upper right", fontsize=8.6)
    ax_w.annotate(
        f"Ratio $w_{{\\mathrm{{ss}}}}/w_{{\\mathrm{{clamped}}}}$ = {p3c['w_max_ss']/p3c['w_max_c']:.2f}x",
        xy=(15.0, p3c["w_max_ss"] * 1e3 * 0.85),
        xytext=(42.0, p3c["w_max_ss"] * 1e3 * 0.65),
        fontsize=8.8,
        bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#444444", alpha=0.9),
    )

    # Bottom-Left: Circular Plate Radial & von Mises Stress
    ax_s.plot(r_mm, p3c["sr_c"] / 1e6, color="#1f77b4", lw=2.0, label=r"Clamped $\sigma_r(r)$")
    ax_s.plot(r_mm, p3c["svm_c"] / 1e6, color="#1f77b4", lw=2.2, ls=":", label=f"Clamped $\\sigma_{{\\mathrm{{vm}}}}$ (max {p3c['svm_max_c']/1e6:.1f} MPa)")
    ax_s.plot(r_mm, p3c["sr_ss"] / 1e6, color="#d62728", lw=2.0, label=r"Simply-Sup $\sigma_r(r)$")
    ax_s.plot(r_mm, p3c["svm_ss"] / 1e6, color="#d62728", lw=2.2, ls="--", label=f"Simply-Sup $\\sigma_{{\\mathrm{{vm}}}}$ (max {p3c['svm_max_ss']/1e6:.1f} MPa)")
    ax_s.axhline(p3c["mat"].sigma_y / 1e6, color="#222222", ls="-.", lw=1.2, label="Al 6061 $S_y$ = 276 MPa")
    ax_s.axhline(0.0, color="#666666", lw=0.8)
    ax_s.set_title("Part 3C: Plate Surface Bending & von Mises Stress", fontsize=10.8, fontweight="bold")
    ax_s.set_xlabel("Radial Position $r$ [mm]")
    ax_s.set_ylabel("Stress [MPa]")
    ax_s.set_xlim(0, p3c["a_p"] * 1e3)
    ax_s.set_ylim(-125, 300)
    ax_s.legend(loc="upper right", fontsize=8.0, ncol=1)

    # Top-Right: Part 3D Bolted Joint Load-Sharing Diagram (F_b, F_m vs P)
    P_max_plot = p3d["P_sep"] * 1.15
    P_vec = np.linspace(0.0, P_max_plot, 250)
    Fb_vec = np.where(P_vec <= p3d["P_sep"], p3d["F_i"] + p3d["C"] * P_vec, P_vec)
    Fm_vec = np.maximum(0.0, p3d["F_i"] - (1.0 - p3d["C"]) * P_vec)

    ax_bm.plot(P_vec / 1e3, Fb_vec / 1e3, color="#d62728", lw=2.5, label=r"Bolt Tension $F_b(P)$")
    ax_bm.plot(P_vec / 1e3, Fm_vec / 1e3, color="#1f77b4", lw=2.5, label=r"Member Clamp $F_m(P)$")
    ax_bm.axhline(p3d["F_p"] / 1e3, color="#8c564b", ls="-.", lw=1.4, label=f"Proof Load $F_p$ = {p3d['F_p']/1e3:.2f} kN")
    ax_bm.axvline(p3d["P"] / 1e3, color="#2ca02c", ls="--", lw=1.5, label=f"Operating $P$ = {p3d['P']/1e3:.0f} kN")
    ax_bm.axvline(p3d["P_sep"] / 1e3, color="#555555", ls=":", lw=1.4, label=f"Separation $P_0$ = {p3d['P_sep']/1e3:.1f} kN")
    ax_bm.scatter([p3d["P"] / 1e3, p3d["P"] / 1e3], [p3d["F_b"] / 1e3, p3d["F_m"] / 1e3], color=["#d62728", "#1f77b4"], s=50, zorder=6)
    ax_bm.annotate(
        f"$F_b$ = {p3d['F_b']/1e3:.2f} kN\n$F_m$ = {p3d['F_m']/1e3:.2f} kN\n"
        f"$n_p$={p3d['n_p']:.2f}, $n_L$={p3d['n_L']:.2f}, $n_0$={p3d['n_0']:.2f}",
        xy=(p3d["P"] / 1e3, p3d["F_b"] / 1e3),
        xytext=(p3d["P"] / 1e3 + 7.5, p3d["F_b"] / 1e3 - 15.0),
        fontsize=8.5,
        bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#2ca02c", alpha=0.92),
        arrowprops=dict(arrowstyle="->", color="#2ca02c", lw=1.0),
    )
    ax_bm.set_title("Part 3D: Preloaded M12 (Class 10.9) Bolt & Clamp Loads", fontsize=10.8, fontweight="bold")
    ax_bm.set_xlabel("External Tensile Joint Load $P$ [kN]")
    ax_bm.set_ylabel("Internal Force [kN]")
    ax_bm.set_xlim(0.0, P_max_plot / 1e3)
    ax_bm.set_ylim(0.0, max(p3d["F_p"], P_max_plot) / 1e3 * 1.12)
    ax_bm.legend(loc="lower left", fontsize=8.0)

    # Bottom-Right: Classic Shigley Joint Stiffness Triangle (Force vs Elongation/Compression)
    db_i = p3d["F_i"] / p3d["k_b"]          # bolt preload elongation [m]
    dm_i = p3d["F_i"] / p3d["k_m"]          # member preload compression [m]
    dP = p3d["delta_P"]                     # additional elongation under P [m]

    # Bolt stiffness line from (0, 0) to (db_i + dP, F_b)
    x_bolt = np.array([0.0, db_i, db_i + dP]) * 1e6
    y_bolt = np.array([0.0, p3d["F_i"], p3d["F_b"]]) / 1e3
    # Member stiffness line from (db_i + dm_i, 0) through (db_i, F_i) to (db_i + dP, F_m)
    x_mem = np.array([db_i + dm_i, db_i + dP, db_i]) * 1e6
    y_mem = np.array([0.0, p3d["F_m"], p3d["F_i"]]) / 1e3

    ax_bt.plot(x_bolt, y_bolt, color="#d62728", lw=2.5, label=f"Bolt ($k_b$ = {p3d['k_b']/1e6:.1f} MN/m)")
    ax_bt.plot(x_mem, y_mem, color="#1f77b4", lw=2.5, label=f"Member ($k_m$ = {p3d['k_m']/1e6:.1f} MN/m)")
    ax_bt.vlines(db_i * 1e6, 0.0, p3d["F_i"] / 1e3, color="#555555", ls=":", lw=1.3, label=f"Preload $F_i$ = {p3d['F_i']/1e3:.2f} kN")
    ax_bt.annotate(
        "",
        xy=((db_i + dP) * 1e6, p3d["F_b"] / 1e3),
        xytext=((db_i + dP) * 1e6, p3d["F_m"] / 1e3),
        arrowprops=dict(arrowstyle="<->", color="#2ca02c", lw=2.2),
    )
    ax_bt.text(
        (db_i + dP) * 1e6 + 2.5,
        0.5 * (p3d["F_b"] + p3d["F_m"]) / 1e3,
        f"$P = F_b - F_m$\n= {p3d['P']/1e3:.0f} kN\n($C$ = {p3d['C']:.4f})",
        fontsize=8.6,
        color="#1b7a1b",
        va="center",
    )
    ax_bt.set_title("Part 3D: Shigley Joint Stiffness Triangle ($\\Delta\\delta$ Diagram)", fontsize=10.8, fontweight="bold")
    ax_bt.set_xlabel("Deformation Coordinate [$\\mu$m]")
    ax_bt.set_ylabel("Force [kN]")
    ax_bt.set_xlim(0.0, (db_i + dm_i) * 1e6 * 1.18)
    ax_bt.set_ylim(0.0, p3d["F_p"] / 1e3 * 1.05)
    ax_bt.legend(loc="upper left", fontsize=8.2)

    p2 = out_dir / "circular_plate_and_bolt.png"
    fig2.savefig(p2)
    plt.close(fig2)

    return [p1, p2]


def export_csv(out_dir: Path, p3a: dict, p3b: dict) -> Path:
    """Export press-fit radial stress profile and Hertz subsurface depth profile to CSV."""
    csv_path = out_dir / "pressfit_and_hertz_profiles.csv"
    headers = [
        "r_hub_mm",
        "pressfit_sigma_r_MPa",
        "pressfit_sigma_theta_MPa",
        "pressfit_sigma_vm_MPa",
        "hertz_z_over_a",
        "hertz_z_mm",
        "hertz_sigma_r_MPa",
        "hertz_sigma_z_MPa",
        "hertz_tau_max_MPa",
        "hertz_sigma_vm_MPa",
        "hertz_tau_over_p0",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        n_rows = len(p3a["r_hub"])
        for i in range(n_rows):
            writer.writerow(
                [
                    f"{p3a['r_hub'][i]*1e3:.6f}",
                    f"{p3a['sr_hub'][i]/1e6:.6f}",
                    f"{p3a['st_hub'][i]/1e6:.6f}",
                    f"{p3a['svm_hub'][i]/1e6:.6f}",
                    f"{p3b['zeta'][i]:.6f}",
                    f"{p3b['z_m'][i]*1e3:.6f}",
                    f"{p3b['sr'][i]/1e6:.6f}",
                    f"{p3b['sz'][i]/1e6:.6f}",
                    f"{p3b['tau'][i]/1e6:.6f}",
                    f"{p3b['svm'][i]/1e6:.6f}",
                    f"{p3b['tau_over_p0'][i]:.6f}",
                ]
            )
    return csv_path


def main() -> None:
    out_dir = REPO_ROOT / "outputs" / "contact_pressfit_plate"
    out_dir.mkdir(parents=True, exist_ok=True)

    verif = StaticVerifier("Benchmark 3: Press-Fit, Hertz Contact, Circular Plate & Bolted Joint")

    p3a = solve_part_3a_pressfit(verif)
    p3b = solve_part_3b_hertz(verif)
    p3c = solve_part_3c_circular_plate(verif)
    p3d = solve_part_3d_bolted_joint(verif)

    plot_files = make_plots(out_dir, p3a, p3b, p3c, p3d)
    csv_path = export_csv(out_dir, p3a, p3b)

    governing_eq_md = r"""
### Part 3A — Lamé 축대칭 억지끼워맞춤 (Press-Fit)
후육 원통 평형방정식 및 경계조건 ($\sigma_r(r_i)=-p_i,\ \sigma_r(r_o)=0$):
$$\frac{d\sigma_r}{dr} + \frac{\sigma_r - \sigma_\theta}{r} = 0, \qquad \sigma_r(r) = \frac{p_i r_i^2}{r_o^2 - r_i^2}\left(1 - \frac{r_o^2}{r^2}\right), \qquad \sigma_\theta(r) = \frac{p_i r_i^2}{r_o^2 - r_i^2}\left(1 + \frac{r_o^2}{r^2}\right)$$
동일 재질 중실축-허브 반경 방향 적합조건($u_{\text{hub}}(r_i) - u_{\text{shaft}}(r_i) = \delta_r$)과 전달 토크:
$$p_i = \frac{E\delta_r}{2 r_i}\left(1 - \frac{r_i^2}{r_o^2}\right), \qquad T_{\max} = 2\pi r_i^2 L \mu p_i$$

### Part 3B — Hertz 3D 구-평판 정적 접촉 (Sphere-on-Flat)
등가 탄성계수, 접촉 반경 및 최대 접촉압력:
$$\frac{1}{E^*} = \frac{1-\nu_1^2}{E_1} + \frac{1-\nu_2^2}{E_2}, \qquad a = \left(\frac{3 F R}{4 E^*}\right)^{1/3}, \qquad p_0 = \frac{3 F}{2\pi a^2}$$
대칭축($r=0$, $\zeta=z/a$) 하부 응력 분포:
$$\frac{\sigma_r(\zeta)}{p_0} = \frac{\sigma_\theta(\zeta)}{p_0} = -(1+\nu)\left[1 - \zeta\arctan\!\left(\frac{1}{\zeta}\right)\right] + \frac{1}{2(1+\zeta^2)}, \qquad \frac{\sigma_z(\zeta)}{p_0} = -\frac{1}{1+\zeta^2}, \qquad \tau_{\max} = \frac{|\sigma_r - \sigma_z|}{2}$$

### Part 3C — 균일 압력 원형 평판 (Kirchhoff Biharmonic PDE)
축대칭 박판 지배방정식 ($D = \frac{E h^3}{12(1-\nu^2)}$):
$$D \frac{1}{r}\frac{d}{dr}\!\left(r \frac{d}{dr}\!\left[\frac{1}{r}\frac{d}{dr}\!\left(r \frac{dw}{dr}\right)\right]\right) = p_0$$
고정단(Clamped) 및 단순지지(Simply-Supported) 해석해:
$$w_{\text{clamped}}(r) = \frac{p_0}{64 D}(a_p^2 - r^2)^2, \qquad w_{\text{ss}}(r) = \frac{p_0}{64 D}(a_p^2 - r^2)\left(\frac{5+\nu}{1+\nu}a_p^2 - r^2\right)$$

### Part 3D — 예압 볼트 체결부 (Shigley)
볼트 및 30° Rotscher 원뿔대 부재 강성 ($D = 1.5 d$):
$$k_b = \frac{A_d A_t E_b}{A_d l_t + A_t l_d}, \qquad k_m = \frac{\pi E_m d \tan 30^\circ}{2\ln\!\left(5\frac{L_g \tan 30^\circ + 0.5 d}{L_g \tan 30^\circ + 2.5 d}\right)}, \qquad C = \frac{k_b}{k_b + k_m}$$
하중 분담 및 안전율:
$$F_b = F_i + C P, \qquad F_m = F_i - (1-C)P \quad (F_b - F_m = P), \qquad n_p = \frac{S_p A_t}{F_b}, \quad n_L = \frac{S_p A_t - F_i}{C P}, \quad n_0 = \frac{F_i}{(1-C)P}$$
"""

    intermediate_notes = (
        f"- **Part 3A (Lamé 억지끼워맞춤)**: SymPy로 반경 방향 평형 ODE 잔차 `0` 및 양단 경계조건 $\\sigma_r(r_i)=-p_i,\\ \\sigma_r(r_o)=0$을 엄밀 검증하였으며, "
        f"허브+축 총 변형에너지 $U={p3a['U_total']:.4f}\\,\\text{{J}}$가 계면압력 외력일 $W=\\frac{{1}}{{2}}(2\\pi r_i L p_i)\\delta_r$와 일치함을 확인했습니다.\n"
        f"- **Part 3B (Hertz 3D 접촉)**: 접촉압력 적분 $\\int_0^a p(r)2\\pi r\\,dr = {p3b['F']:.1f}\\,\\text{{N}}$이 인가하중과 완벽히 일치하며, "
        f"강구-Al 6061($\\nu=0.33$)에서 최대 전단응력은 $z/a={p3b['z_peak_over_a']:.4f}$ 깊이에서 $\\tau_{{\\max}}/p_0={p3b['tau_peak_over_p0']:.4f}$ "
        f"(표준 $\\nu=0.30$ 기준 $0.3100\\,p_0$ at $z/a=0.4809$ 교차검증 완료)로 나타났습니다. 다만 $F=2000\\,\\text{{N}}$에서는 Al 6061 국부 항복개시 하중 $F_y={p3b['F_yield_onset']:.1f}\\,\\text{{N}}$을 크게 초과하여 표면하 국부 소성(Brinelling) 경고가 정상 검출되었습니다.\n"
        f"- **Part 3C (원형 평판)**: SymPy로 고정단/단순지지 해 모두 축대칭 4계 쌍조화 PDE 잔차 `0` 및 경계조건($w(a)=0$, $w'(a)=0$ 또는 $M_r(a)=0$), "
        f"가장자리 전단력 평형, Clapeyron 변형에너지-외력일 일치를 검증했습니다. 단순지지는 고정단 대비 처짐이 {p3c['w_max_ss']/p3c['w_max_c']:.2f}배, 최대 von Mises 응력이 {p3c['svm_max_ss']/p3c['svm_max_c']:.2f}배 증가합니다.\n"
        f"- **Part 3D (M12 10.9 예압 볼트)**: ISO 4014 M12x55 볼트($l_d=25\\,\\text{{mm}},\\ l_t=15\\,\\text{{mm}}$)와 대칭 20 mm 강판 30° Rotscher 원뿔대 강성으로부터 "
        f"강성상수 $C={p3d['C']:.4f}$를 도출했으며, 외력 $P=25\\,\\text{{kN}}$의 {p3d['C']*100:.1f}%만 볼트가 부담하고 나머지 {(1-p3d['C'])*100:.1f}%는 피체결물 압축력 감소로 흡수됨을 확인했습니다."
    )

    final_results_table = [
        ("3A 계면압력 $p_i$", f"{p3a['p_i']/1e6:.2f} MPa", "동일재질/일반 적합조건 공식 완전 일치"),
        ("3A 허브 내경 최대 원주응력 $\\sigma_\\theta(r_i)$", f"{p3a['st_bore']/1e6:.2f} MPa", "인장 원주응력 지배 (r = 25 mm)"),
        ("3A 허브 내경 von Mises 응력 / 안전율", f"{p3a['svm_bore']/1e6:.2f} MPa (SF = {p3a['sf_vm_bore']:.2f})", f"AISI 1045 ($S_y=530$ MPa) 탄성 안전 (Tresca SF={p3a['sf_tresca_bore']:.2f})"),
        ("3A 최대 전달 토크 $T_{\\max}$", f"{p3a['T_max']:.1f} N·m", f"마찰계수 $\\mu=0.15$ 기준 (축방향 미끄럼 하중 {p3a['F_axial_max']/1e3:.2f} kN)"),
        ("3B Hertz 등가 탄성계수 $E^*$ / 접촉반경 $a$", f"{p3b['E_star']/1e9:.2f} GPa / {p3b['a']*1e3:.3f} mm", f"탄성 접근량 $\\delta = {p3b['delta_approach']*1e3:.4f}$ mm"),
        ("3B 최대 접촉압력 $p_0$", f"{p3b['p_0']/1e6:.1f} MPa", f"평균압력 $p_m = {p3b['p_mean']/1e6:.1f}$ MPa ($2/3\\,p_0$)"),
        ("3B 최대 표면하 전단응력 $\\tau_{\\max}$ & 깊이", f"{p3b['tau_peak']/1e6:.1f} MPa ({p3b['tau_peak_over_p0']:.4f} p_0) at z = {p3b['z_peak_over_a']:.3f} a", f"Al 6061 $SF_{{\\mathrm{{vm}}}}={p3b['sf_vm_plate']:.3f}$ (경고: $F_y={p3b['F_yield_onset']:.1f}$ N 초과로 국부 소성)"),
        ("3C 고정단 원형판 최대 처짐 / $\\sigma_{\\mathrm{vm}}$", f"{p3c['w_max_c']*1e3:.3f} mm / {p3c['svm_max_c']/1e6:.2f} MPa", f"최대응력 외주부($r=a$), $SF_{{\\mathrm{{vm}}}}={p3c['sf_c']:.2f}$ (안전)"),
        ("3C 단순지지 원형판 최대 처짐 / $\\sigma_{\\mathrm{vm}}$", f"{p3c['w_max_ss']*1e3:.3f} mm / {p3c['svm_max_ss']/1e6:.2f} MPa", f"최대응력 중심부($r=0$), $SF_{{\\mathrm{{vm}}}}={p3c['sf_ss']:.2f}$ (안전, $w/h=0.48$)"),
        ("3D 볼트/부재 강성 ($k_b, k_m$) & 상수 $C$", f"{p3d['k_b']/1e6:.1f} / {p3d['k_m']/1e6:.1f} MN/m (C = {p3d['C']:.4f})", "30° Rotscher 원뿔대 해석해"),
        ("3D 예압 $F_i$, 볼트하중 $F_b$, 체결압력 $F_m$", f"{p3d['F_i']/1e3:.2f} / {p3d['F_b']/1e3:.2f} / {p3d['F_m']/1e3:.2f} kN", "평형 $F_b - F_m = 25.00$ kN 엄밀 만족"),
        ("3D 볼트 안전율 ($n_p, n_L, n_0$)", f"n_p = {p3d['n_p']:.2f}, n_L = {p3d['n_L']:.2f}, n_0 = {p3d['n_0']:.2f}", f"분리하중 $P_0={p3d['P_sep']/1e3:.1f}$ kN, 보증하중 초과 $P_L={p3d['P_proof']/1e3:.1f}$ kN"),
    ]

    report_path = generate_static_report(
        title="Benchmark 3: 억지끼워맞춤·Hertz 접촉·원형 평판·예압 볼트 정해석",
        out_dir=out_dir,
        given_summary=(
            "기계요소 설계에서 대표적으로 등장하는 4종의 정적 탄성역학 문제—(3A) 강축-강허브 Lamé 억지끼워맞춤, "
            "(3B) 강구-Al 6061 평판 Hertz 3D 정적 접촉, (3C) 균일 압력 Al 6061 원형 압력용기 덮개(고정단 vs 단순지지), "
            "(3D) M12 Class 10.9 예압 볼트 체결부—에 대해 엄밀 해석해, 심볼릭 지배방정식 잔차, 경계조건, 에너지 정합성 및 안전율을 일괄 검증합니다."
        ),
        parameters={
            "3A Shaft & Hub": "AISI 1045 Steel (E=207 GPa, nu=0.29, Sy=530 MPa), r_i=25 mm, r_o=50 mm, L=40 mm, delta_r=0.025 mm, mu=0.15",
            "3B Ball & Plate": "AISI 4140 Steel Ball (R=12.5 mm) on Al 6061-T6 Plate (E=69 GPa, nu=0.33, Sy=276 MPa), F=2000 N",
            "3C Circular Plate": "Al 6061-T6 (E=69 GPa, nu=0.33, Sy=276 MPa), a_p=150 mm, h=8 mm, p_0=0.40 MPa",
            "3D Bolted Joint": "ISO 4014 M12x55 Class 10.9 (At=84.3 mm^2, Sp=830 MPa, l_d=25 mm, l_t=15 mm), Grip L_g=40 mm (2x20 mm steel), F_i=0.75 At Sp, P=25 kN",
        },
        objectives=[
            "Part 3A: Lamé 평형방정식·경계조건 검증, 계면압력 $p_i$, 허브 응력분포, 내경 항복안전율 및 최대 전달토크 $T_{\\max}$ 산출",
            "Part 3B: Hertz 3D 접촉반경 $a$, 최대 접촉압력 $p_0$, 깊이별 표면하 응력($z/a\\in[0,3]$) 및 최대 전단응력 위치/크기 검증",
            "Part 3C: 원형 평판 고정단 vs 단순지지 쌍조화 PDE·경계조건 검증 및 처짐·굽힘응력·안전율 정량 비교",
            "Part 3D: 30° Rotscher 원뿔대 기반 $k_b, k_m, C$, 볼트/부재 하중($F_b, F_m$), 평형($F_b-F_m=P$) 및 안전율($n_p, n_L, n_0$) 계산",
        ],
        boundary_and_loads=[
            "Part 3A: 허브 내경 $r=25\\,\\text{mm}$에 계면압력 $\\sigma_r=-p_i$, 외경 $r=50\\,\\text{mm}$에 자유표면 $\\sigma_r=0$, 반경 간섭량 $\\delta_r=25\\,\\mu\\text{m}$",
            "Part 3B: 반경 $12.5\\,\\text{mm}$ 강구에 수직하중 $F=2000\\,\\text{N}$ 작용, 평판은 반무한 탄성체로 가정",
            "Part 3C: 반경 $150\\,\\text{mm}$ 원형판 전면 균일압력 $p_0=0.40\\,\\text{MPa}$; 고정단($w(a)=w'(a)=0$) 및 단순지지($w(a)=M_r(a)=0$) 비교",
            "Part 3D: 예압 $F_i=0.75 A_t S_p=52.48\\,\\text{kN}$ 인가 후 외부 인장하중 $P=25\\,\\text{kN}$ 작용",
        ],
        assumptions=[
            "모든 부품은 등방성·균질 선형 탄성체이며(Part 3B의 Al 6061 국부 항복 초과는 경고로 별도 판정), 정적 평형 상태입니다.",
            "Part 3A는 평면응력(축방향 $\\sigma_z=0$) 및 축방향 균일 계면압력 분포를 가정하며, 허브 양단 모서리 응력집중은 제외합니다.",
            "Part 3B는 마찰 없는 매끄러운 비적합(non-conforming) Hertz 접촉 및 반무한체 가정을 따릅니다.",
            "Part 3C는 Kirchhoff-Love 얇은 판 이론($h/(2a_p)=0.0267\\ll 0.1$, 미소처짐, 전단변형 무시)을 적용합니다.",
            "Part 3D는 Shigley 30° Rotscher 원뿔대 유효 압축영역과 와셔면 직경 $d_w=1.5d$를 가정합니다.",
        ],
        governing_equations_md=governing_eq_md,
        verif=verif.report,
        final_results_table=final_results_table,
        plot_files=plot_files,
        csv_files=[("Part 3A 억지끼워맞춤 반경 응력 및 Part 3B Hertz 표면하 응력 프로파일", csv_path)],
        intermediate_notes=intermediate_notes,
        limitations=[
            "Part 3A: 실제 압입 단부(hub edge)에서는 국부 접촉 응력집중($K_t\\approx 1.3\\text{--}1.8$)과 프레팅 피로가 발생하므로 필요 시 축대칭 접촉 FEM으로 보완해야 합니다.",
            f"Part 3B: 2 kN 하중에서 Al 6061 평판은 탄성 항복개시 하중($F_y={p3b['F_yield_onset']:.1f}\\,\\text{{N}}$)을 크게 넘어 소성 압흔(Brinelling)이 발생합니다. 탄성 운전이 목적이면 강재 인서트/경화 처리 또는 더 큰 곡률반경이 필요합니다.",
            "Part 3C: 단순지지 원형판의 최대 처짐비 $w_{\\max}/h=0.48$은 선형 Kirchhoff 이론의 상한($\\approx 0.5$)에 근접하므로, 압력이 더 증가하면 von Kármán 대변형 막응력 효과를 포함해야 합니다.",
            "Part 3D: 볼트 나사산 골의 피로 응력집중($K_f$), 체결 토크에 의한 초기 비틀림 전단응력, 편심 하중에 의한 프라잉(prying) 효과는 별도 피로/3D 접촉해석으로 검토해야 합니다.",
        ],
    )

    print(verif.report.summary_text())
    print(f"\nReport written to: {report_path}")
    print(f"CSV written to:    {csv_path}")
    for pf in plot_files:
        print(f"Plot written to:   {pf}")

    if not verif.report.passed:
        raise SystemExit("ERROR: One or more hard verification checks FAILED!")


if __name__ == "__main__":
    main()
