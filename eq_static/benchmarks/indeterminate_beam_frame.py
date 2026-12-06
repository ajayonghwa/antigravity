"""Benchmark 1 of eq_static: Statically Indeterminate Stepped Beam & 2D Portal Frame.

Part 1A — Statically Indeterminate Propped Cantilever Stepped Beam:
  - Material: Carbon Steel AISI 1045 (E = 207 GPa, sigma_y = 530 MPa)
  - Geometry: Total length L = 2.0 m, step at x = 1.0 m
      * Left half  [0.0, 1.0] m: Solid rectangular b = 40 mm, h = 80 mm
      * Right half (1.0, 2.0] m: Solid rectangular b = 40 mm, h = 55 mm
  - BCs: Clamped at x = 0 (w = 0, theta = 0), simple roller at x = L (w = 0)
  - Loads: Uniform distributed load q0 = -12 kN/m over [0, L] + point load P = -8 kN at x = 1.0 m
  - Solved by TWO independent methods:
      1. Symbolic SymPy Castigliano's 2nd Theorem + symbolic BVP integration & residual checks
      2. 1D Euler-Bernoulli Direct Stiffness FEM (40 elements, consistent load vector)

Part 1B — 2D Statically Indeterminate Portal Frame (Matrix Stiffness Method):
  - Material: Carbon Steel AISI 1045 (E = 207 GPa, sigma_y = 530 MPa)
  - Geometry: Two fixed-base columns (H = 3.0 m) + horizontal girder (L_f = 4.0 m)
  - Section: Wide-flange Steel I-beam H-150x100x6x9 (h=150, bf=100, tf=9, tw=6 mm)
  - Loads: Lateral force Fx = +15 kN at top-left corner + downward Fy = -40 kN at girder mid-span
  - Exact 6x6 2D frame element assembly (T^T K_loc T), verified against refined 20-element mesh,
    global equilibrium, K_ff symmetry/SPD, and Clapeyron strain-energy balance.
"""

from __future__ import annotations

import csv
import os
import sys
from pathlib import Path
from typing import Dict, List, Tuple

# Ensure eq_static root is importable when script is executed directly
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("MPLCONFIGDIR", "/tmp/mplconfig")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import sympy as sp

from core.materials import STRUCTURAL_MATERIALS, StructuralMaterial
from core.reporter import generate_static_report
from core.sections import SectionProps, i_beam_section, rect_section
from core.verifier import StaticVerifier


OUT_DIR = ROOT / "outputs" / "indeterminate_beam_frame"


# =============================================================================
# PART 1A: STATICALLY INDETERMINATE PROPPED CANTILEVER STEPPED BEAM
# =============================================================================

def solve_stepped_beam_castigliano(
    mat: StructuralMaterial,
    sec1: SectionProps,
    sec2: SectionProps,
    L_val: float,
    q0_val: float,
    P_val: float,
) -> Dict[str, object]:
    """Solve propped cantilever stepped beam symbolically via Castigliano's 2nd Theorem."""
    x = sp.Symbol("x", real=True)
    L, E, I1, I2 = sp.symbols("L E I1 I2", positive=True)
    q0, P, RB = sp.symbols("q0 P R_B", real=True)
    xs = L / 2

    # Internal bending moment M(x) (sagging positive; q0, P positive upward)
    # Free-body cut of right segment [x, L]:
    M2_sym = RB * (L - x) + sp.Rational(1, 2) * q0 * (L - x) ** 2
    M1_sym = M2_sym + P * (xs - x)

    # Strain energy U = int_0^{L/2} M1^2/(2 E I1) dx + int_{L/2}^L M2^2/(2 E I2) dx
    U_sym = (
        sp.integrate(M1_sym**2 / (2 * E * I1), (x, 0, xs))
        + sp.integrate(M2_sym**2 / (2 * E * I2), (x, xs, L))
    )

    # Castigliano's 2nd Theorem: dU / dRB = w(L) = 0
    dU_dRB = sp.simplify(sp.diff(U_sym, RB))
    RB_sol_list = sp.solve(sp.Eq(dU_dRB, 0), RB)
    assert len(RB_sol_list) == 1, "Expected unique symbolic solution for redundant reaction R_B"
    RB_expr = sp.simplify(RB_sol_list[0])

    # Sanity check: uniform beam limit (I1 = I2) must recover RB = -3/8*q0*L - 5/16*P
    RB_uniform_limit = sp.simplify(RB_expr.subs(I2, I1))
    RB_uniform_exact = -sp.Rational(3, 8) * q0 * L - sp.Rational(5, 16) * P
    uniform_limit_residual = sp.simplify(RB_uniform_limit - RB_uniform_exact)

    # Substitute RB_expr into moments and shears
    M1_expr = sp.simplify(M1_sym.subs(RB, RB_expr))
    M2_expr = sp.simplify(M2_sym.subs(RB, RB_expr))
    V1_expr = sp.simplify(sp.diff(M1_expr, x))
    V2_expr = sp.simplify(sp.diff(M2_expr, x))

    # Reactions at clamped support x = 0 (RA upward +, MA counter-clockwise +)
    RA_expr = sp.simplify(-(RB_expr + q0 * L + P))
    MA_expr = sp.simplify(-M1_expr.subs(x, 0))

    # Integrate E*I*w'' = M(x) with w1(0) = 0, w1'(0) = 0, C^1 continuity at x = L/2
    theta1_expr = sp.integrate(M1_expr / (E * I1), (x, 0, x))
    w1_expr = sp.integrate(theta1_expr, (x, 0, x))

    theta_step = theta1_expr.subs(x, xs)
    w_step = w1_expr.subs(x, xs)
    theta2_expr = theta_step + sp.integrate(M2_expr / (E * I2), (x, xs, x))
    w2_expr = w_step + sp.integrate(theta2_expr, (x, xs, x))

    # Symbolic BVP residuals: E*I*w'''' - q0 == 0
    bvp_res_1 = sp.simplify(E * I1 * sp.diff(w1_expr, x, 4) - q0)
    bvp_res_2 = sp.simplify(E * I2 * sp.diff(w2_expr, x, 4) - q0)

    # Symbolic BC & continuity residuals
    w2_at_L_sym = sp.simplify(w2_expr.subs(x, L))
    M2_at_L_sym = sp.simplify(M2_expr.subs(x, L))

    subs_num = {
        L: sp.Float(L_val, 30),
        E: sp.Float(mat.E, 30),
        I1: sp.Float(sec1.I_strong, 30),
        I2: sp.Float(sec2.I_strong, 30),
        q0: sp.Float(q0_val, 30),
        P: sp.Float(P_val, 30),
    }

    RB_num = float(RB_expr.subs(subs_num))
    RA_num = float(RA_expr.subs(subs_num))
    MA_num = float(MA_expr.subs(subs_num))

    # Analytical strain energy and external work
    U_num = float(U_sym.subs(RB, RB_expr).subs(subs_num))
    W_ext_expr = sp.Rational(1, 2) * (
        sp.integrate(q0 * w1_expr, (x, 0, xs))
        + sp.integrate(q0 * w2_expr, (x, xs, L))
        + P * w1_expr.subs(x, xs)
    )
    W_ext_num = float(W_ext_expr.subs(subs_num))

    # Lambdified numerical functions
    M1_fn = sp.lambdify(x, M1_expr.subs(subs_num), "numpy")
    M2_fn = sp.lambdify(x, M2_expr.subs(subs_num), "numpy")
    V1_fn = sp.lambdify(x, V1_expr.subs(subs_num), "numpy")
    V2_fn = sp.lambdify(x, V2_expr.subs(subs_num), "numpy")
    w1_fn = sp.lambdify(x, w1_expr.subs(subs_num), "numpy")
    w2_fn = sp.lambdify(x, w2_expr.subs(subs_num), "numpy")
    th1_fn = sp.lambdify(x, theta1_expr.subs(subs_num), "numpy")
    th2_fn = sp.lambdify(x, theta2_expr.subs(subs_num), "numpy")

    # Find exact maximum downward deflection location via theta(x) = 0
    cand_x = []
    for expr_th, lo, hi in [(theta1_expr.subs(subs_num), 0.0, L_val / 2), (theta2_expr.subs(subs_num), L_val / 2, L_val)]:
        poly = sp.Poly(sp.expand(expr_th), x)
        for r in poly.nroots():
            if abs(sp.im(r)) < 1e-12:
                rv = float(sp.re(r))
                if lo + 1e-9 < rv < hi - 1e-9:
                    cand_x.append(rv)
    cand_x.append(L_val / 2)

    def eval_w(xv: float) -> float:
        return float(w1_fn(xv)) if xv <= L_val / 2 else float(w2_fn(xv))

    w_cands = [(xv, eval_w(xv)) for xv in cand_x]
    x_wmax, w_min = min(w_cands, key=lambda t: t[1])  # downward deflection is negative

    # Exact peak positive sagging moment location (where V(x) = 0)
    x_v0_seg2 = float(sp.solve(sp.Eq(V2_expr.subs(subs_num), 0), x)[0])
    M_pos_max = float(M2_fn(x_v0_seg2)) if (L_val / 2 <= x_v0_seg2 <= L_val) else float(M2_fn(L_val / 2))

    # Boundary condition & interface residuals (numerical)
    bc_res = {
        "w1(0)": float(w1_fn(0.0)),
        "theta1(0)": float(th1_fn(0.0)),
        "w2(L)": float(w2_fn(L_val)),
        "M2(L)": float(M2_fn(L_val)),
        "w_jump(L/2)": float(w2_fn(L_val / 2) - w1_fn(L_val / 2)),
        "th_jump(L/2)": float(th2_fn(L_val / 2) - th1_fn(L_val / 2)),
        "M_jump(L/2)": float(M2_fn(L_val / 2) - M1_fn(L_val / 2)),
        "V_jump(L/2)-P": float((V2_fn(L_val / 2) - V1_fn(L_val / 2)) - P_val),
    }

    return {
        "RB_expr": RB_expr,
        "uniform_limit_residual": uniform_limit_residual,
        "bvp_res_1": bvp_res_1,
        "bvp_res_2": bvp_res_2,
        "w2_at_L_sym": w2_at_L_sym,
        "M2_at_L_sym": M2_at_L_sym,
        "RB": RB_num,
        "RA": RA_num,
        "MA": MA_num,
        "U_strain": U_num,
        "W_ext": W_ext_num,
        "x_wmax": x_wmax,
        "w_max_down": abs(w_min),
        "w_min_signed": w_min,
        "x_Mpos_max": x_v0_seg2,
        "M_pos_max": M_pos_max,
        "M_at_0": float(M1_fn(0.0)),
        "M_at_step": float(M1_fn(L_val / 2)),
        "V_at_0": float(V1_fn(0.0)),
        "V_step_left": float(V1_fn(L_val / 2)),
        "V_step_right": float(V2_fn(L_val / 2)),
        "V_at_L": float(V2_fn(L_val)),
        "bc_residuals": bc_res,
        "M1_fn": M1_fn,
        "M2_fn": M2_fn,
        "V1_fn": V1_fn,
        "V2_fn": V2_fn,
        "w1_fn": w1_fn,
        "w2_fn": w2_fn,
        "th1_fn": th1_fn,
        "th2_fn": th2_fn,
    }


def solve_stepped_beam_fem(
    mat: StructuralMaterial,
    sec1: SectionProps,
    sec2: SectionProps,
    L_val: float,
    q0_val: float,
    P_val: float,
    n_elem: int = 40,
) -> Dict[str, object]:
    """Solve propped cantilever stepped beam via 1D Euler-Bernoulli Direct Stiffness FEM."""
    assert n_elem % 2 == 0, "n_elem must be even so the cross-section step lands exactly on a node."
    n_nodes = n_elem + 1
    n_dof = 2 * n_nodes
    x_nodes = np.linspace(0.0, L_val, n_nodes)
    h_e = L_val / n_elem
    step_node = n_elem // 2

    K = np.zeros((n_dof, n_dof), dtype=float)
    F = np.zeros(n_dof, dtype=float)

    elem_I = np.empty(n_elem, dtype=float)
    elem_Ke: List[np.ndarray] = []
    elem_fe: List[np.ndarray] = []

    for e in range(n_elem):
        sec = sec1 if e < step_node else sec2
        EI = mat.E * sec.I_strong
        elem_I[e] = sec.I_strong

        ke = (EI / h_e**3) * np.array(
            [
                [12.0, 6.0 * h_e, -12.0, 6.0 * h_e],
                [6.0 * h_e, 4.0 * h_e**2, -6.0 * h_e, 2.0 * h_e**2],
                [-12.0, -6.0 * h_e, 12.0, -6.0 * h_e],
                [6.0 * h_e, 2.0 * h_e**2, -6.0 * h_e, 4.0 * h_e**2],
            ],
            dtype=float,
        )
        # Consistent load vector for uniform load q0 (upward +)
        fe = (q0_val * h_e / 12.0) * np.array([6.0, h_e, 6.0, -h_e], dtype=float)

        elem_Ke.append(ke)
        elem_fe.append(fe)

        dofs = [2 * e, 2 * e + 1, 2 * (e + 1), 2 * (e + 1) + 1]
        for i in range(4):
            F[dofs[i]] += fe[i]
            for j in range(4):
                K[dofs[i], dofs[j]] += ke[i, j]

    # Point load P at step node (x = L/2)
    F[2 * step_node] += P_val

    # Essential BCs: w(0) = 0 (0), theta(0) = 0 (1), w(L) = 0 (2*n_elem)
    fixed_dofs = [0, 1, 2 * n_elem]
    free_dofs = [d for d in range(n_dof) if d not in fixed_dofs]

    K_ff = K[np.ix_(free_dofs, free_dofs)]
    F_f = F[free_dofs]
    u = np.zeros(n_dof, dtype=float)
    u[free_dofs] = np.linalg.solve(K_ff, F_f)

    # Reactions: R_vec = K u - F
    R_vec = K @ u - F
    RA = float(R_vec[0])
    MA = float(R_vec[1])
    RB = float(R_vec[2 * n_elem])

    # Clapeyron energy check
    U_strain = 0.5 * float(u @ (K @ u))
    W_ext = 0.5 * float(F @ u)

    # Element end internal shear V and bending moment M from f_end = Ke u_e - fe
    # At left end of element:  V(x1+) = +f_end[0], M(x1+) = -f_end[1]
    # At right end of element: V(x2-) = -f_end[2], M(x2-) = +f_end[3]
    V_elem_L = np.empty(n_elem, dtype=float)
    V_elem_R = np.empty(n_elem, dtype=float)
    M_elem_L = np.empty(n_elem, dtype=float)
    M_elem_R = np.empty(n_elem, dtype=float)

    for e in range(n_elem):
        dofs = [2 * e, 2 * e + 1, 2 * (e + 1), 2 * (e + 1) + 1]
        u_e = u[dofs]
        f_end = elem_Ke[e] @ u_e - elem_fe[e]
        V_elem_L[e] = f_end[0]
        M_elem_L[e] = -f_end[1]
        V_elem_R[e] = -f_end[2]
        M_elem_R[e] = f_end[3]

    # Fine Hermite interpolation for smooth w(x) and exact max deflection capture
    xi_sub = np.linspace(0.0, 1.0, 21)
    N1 = 1.0 - 3.0 * xi_sub**2 + 2.0 * xi_sub**3
    N2 = h_e * (xi_sub - 2.0 * xi_sub**2 + xi_sub**3)
    N3 = 3.0 * xi_sub**2 - 2.0 * xi_sub**3
    N4 = h_e * (-xi_sub**2 + xi_sub**3)

    x_fine_list, w_fine_list, V_fine_list, M_fine_list = [], [], [], []
    for e in range(n_elem):
        dofs = [2 * e, 2 * e + 1, 2 * (e + 1), 2 * (e + 1) + 1]
        w1e, th1e, w2e, th2e = u[dofs]
        x_loc = xi_sub * h_e
        x_g = x_nodes[e] + x_loc
        w_g = N1 * w1e + N2 * th1e + N3 * w2e + N4 * th2e
        V_g = V_elem_L[e] + q0_val * x_loc
        M_g = M_elem_L[e] + V_elem_L[e] * x_loc + 0.5 * q0_val * x_loc**2
        # Keep both sides of step node so shear jump is crisp in CSV/plots
        sl = slice(None) if e == step_node else (slice(None, -1) if e < n_elem - 1 else slice(None))
        if e == step_node - 1:
            sl = slice(None)  # include x = L/2^-
        x_fine_list.append(x_g[sl])
        w_fine_list.append(w_g[sl])
        V_fine_list.append(V_g[sl])
        M_fine_list.append(M_g[sl])

    x_fine = np.concatenate(x_fine_list)
    w_fine = np.concatenate(w_fine_list)
    V_fine = np.concatenate(V_fine_list)
    M_fine = np.concatenate(M_fine_list)

    # Exact extremum of the piecewise Hermite cubic FEM displacement field
    x_wmax = float(x_fine[int(np.argmin(w_fine))])
    w_min_signed = float(np.min(w_fine))
    for e in range(n_elem):
        dofs = [2 * e, 2 * e + 1, 2 * (e + 1), 2 * (e + 1) + 1]
        w1e, th1e, w2e, th2e = u[dofs]
        # w_e(xi) = a3*xi^3 + a2*xi^2 + a1*xi + a0, xi in [0, 1]
        a0 = w1e
        a1 = h_e * th1e
        a2 = -3.0 * w1e - 2.0 * h_e * th1e + 3.0 * w2e - h_e * th2e
        a3 = 2.0 * w1e + h_e * th1e - 2.0 * w2e + h_e * th2e
        # Stationary points: 3*a3*xi^2 + 2*a2*xi + a1 = 0
        roots = np.roots([3.0 * a3, 2.0 * a2, a1]) if abs(a3) > 1e-18 else ([-a1 / (2.0 * a2)] if abs(a2) > 1e-18 else [])
        for r in roots:
            if abs(np.imag(r)) < 1e-12:
                xi_r = float(np.real(r))
                if 0.0 <= xi_r <= 1.0:
                    w_val = ((a3 * xi_r + a2) * xi_r + a1) * xi_r + a0
                    if w_val < w_min_signed:
                        w_min_signed = float(w_val)
                        x_wmax = float(x_nodes[e] + xi_r * h_e)

    # Evaluate peak stresses across full section height at every fine station
    sigma_b_arr = np.empty_like(x_fine)
    tau_max_arr = np.empty_like(x_fine)
    sigma_vm_arr = np.empty_like(x_fine)

    step_idx_split = np.searchsorted(x_fine, L_val / 2, side="right")  # first index strictly in segment 2
    # Wait: x=L/2 appears twice (once at end of seg 1, once at start of seg 2)
    # Identify exact transition index where seg 1 ends and seg 2 begins
    seg1_len = sum(len(arr) for arr in x_fine_list[:step_node])
    y_norm = np.linspace(-1.0, 1.0, 41)

    peak_vm_seg1 = 0.0
    peak_vm_seg2 = 0.0
    peak_b_seg1 = 0.0
    peak_b_seg2 = 0.0

    for k in range(len(x_fine)):
        sec = sec1 if k < seg1_len else sec2
        Mk = M_fine[k]
        Vk = V_fine[k]
        sb_ext = abs(Mk) / sec.S_strong
        tau_na = 1.5 * abs(Vk) / sec.A
        sigma_b_arr[k] = sb_ext
        tau_max_arr[k] = tau_na

        # Check von Mises across section depth y in [-c, c]
        sx_prof = -Mk * (y_norm * sec.c_outer) / sec.I_strong
        txy_prof = tau_na * (1.0 - y_norm**2)
        vm_max_k = max(mat.von_mises_3d(float(sx), 0.0, 0.0, float(txy)) for sx, txy in zip(sx_prof, txy_prof))
        sigma_vm_arr[k] = vm_max_k

        if k < seg1_len:
            peak_vm_seg1 = max(peak_vm_seg1, vm_max_k)
            peak_b_seg1 = max(peak_b_seg1, sb_ext)
        else:
            peak_vm_seg2 = max(peak_vm_seg2, vm_max_k)
            peak_b_seg2 = max(peak_b_seg2, sb_ext)

    idx_vm_peak = int(np.argmax(sigma_vm_arr))
    sigma_vm_max = float(sigma_vm_arr[idx_vm_peak])
    x_vm_peak = float(x_fine[idx_vm_peak])
    sigma_b_max = float(np.max(sigma_b_arr))
    tau_max = float(np.max(tau_max_arr))
    sf_vm = mat.safety_factor_vm(sigma_vm_max)

    return {
        "n_elem": n_elem,
        "x_nodes": x_nodes,
        "w_nodes": u[0::2],
        "theta_nodes": u[1::2],
        "K": K,
        "K_ff": K_ff,
        "F": F,
        "u": u,
        "RA": RA,
        "MA": MA,
        "RB": RB,
        "U_strain": U_strain,
        "W_ext": W_ext,
        "V_elem_L": V_elem_L,
        "V_elem_R": V_elem_R,
        "M_elem_L": M_elem_L,
        "M_elem_R": M_elem_R,
        "x_fine": x_fine,
        "w_fine": w_fine,
        "V_fine": V_fine,
        "M_fine": M_fine,
        "seg1_len": seg1_len,
        "x_wmax": x_wmax,
        "w_max_down": abs(w_min_signed),
        "w_min_signed": w_min_signed,
        "sigma_b_arr": sigma_b_arr,
        "tau_max_arr": tau_max_arr,
        "sigma_vm_arr": sigma_vm_arr,
        "sigma_b_max": sigma_b_max,
        "tau_max": tau_max,
        "sigma_vm_max": sigma_vm_max,
        "x_vm_peak": x_vm_peak,
        "peak_b_seg1": peak_b_seg1,
        "peak_b_seg2": peak_b_seg2,
        "peak_vm_seg1": peak_vm_seg1,
        "peak_vm_seg2": peak_vm_seg2,
        "sf_vm": sf_vm,
    }


# =============================================================================
# PART 1B: 2D STATICALLY INDETERMINATE PORTAL FRAME (MATRIX STIFFNESS METHOD)
# =============================================================================

def frame2d_element_matrices(
    E: float, A: float, I: float, x1: float, y1: float, x2: float, y2: float
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Return (K_glob, K_loc, T, Le) for an exact 6-DOF 2D Euler-Bernoulli frame element."""
    dx = x2 - x1
    dy = y2 - y1
    Le = float(np.hypot(dx, dy))
    c = dx / Le
    s = dy / Le

    EA_L = E * A / Le
    EI_L3 = E * I / Le**3
    EI_L2 = E * I / Le**2
    EI_L = E * I / Le

    K_loc = np.array(
        [
            [EA_L, 0.0, 0.0, -EA_L, 0.0, 0.0],
            [0.0, 12.0 * EI_L3, 6.0 * EI_L2, 0.0, -12.0 * EI_L3, 6.0 * EI_L2],
            [0.0, 6.0 * EI_L2, 4.0 * EI_L, 0.0, -6.0 * EI_L2, 2.0 * EI_L],
            [-EA_L, 0.0, 0.0, EA_L, 0.0, 0.0],
            [0.0, -12.0 * EI_L3, -6.0 * EI_L2, 0.0, 12.0 * EI_L3, -6.0 * EI_L2],
            [0.0, 6.0 * EI_L2, 2.0 * EI_L, 0.0, -6.0 * EI_L2, 4.0 * EI_L],
        ],
        dtype=float,
    )

    R = np.array(
        [
            [c, s, 0.0],
            [-s, c, 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=float,
    )
    T = np.zeros((6, 6), dtype=float)
    T[:3, :3] = R
    T[3:, 3:] = R

    K_glob = T.T @ K_loc @ T
    return K_glob, K_loc, T, Le


def solve_portal_frame(
    mat: StructuralMaterial,
    sec_col: SectionProps,
    sec_girder: SectionProps,
    H: float,
    Lf: float,
    Fx_top_left: float,
    Fy_mid_girder: float,
    subdiv: int = 1,
    flange_thick: float = 0.009,
    web_thick: float = 0.006,
    depth_h: float = 0.150,
    flange_w: float = 0.100,
) -> Dict[str, object]:
    """Assemble and solve 2D fixed-base portal frame via direct stiffness method."""
    # Macro topology: 4 straight segments
    # 0: Left column (0,0)->(0,H), 1: Girder left (0,H)->(Lf/2,H),
    # 2: Girder right (Lf/2,H)->(Lf,H), 3: Right column (Lf,H)->(Lf,0)
    macro_pts = [
        (0.0, 0.0),
        (0.0, H),
        (0.5 * Lf, H),
        (Lf, H),
        (Lf, 0.0),
    ]
    macro_secs = [sec_col, sec_girder, sec_girder, sec_col]
    macro_names = ["Left Column", "Girder (Left)", "Girder (Right)", "Right Column"]

    coords: List[Tuple[float, float]] = [macro_pts[0]]
    elems: List[Tuple[int, int, SectionProps, str]] = []

    key_node_ids = [0]
    for seg_i in range(4):
        x0, y0 = macro_pts[seg_i]
        x1, y1 = macro_pts[seg_i + 1]
        for k in range(1, subdiv + 1):
            frac = k / subdiv
            n_prev = len(coords) - 1
            coords.append((x0 + frac * (x1 - x0), y0 + frac * (y1 - y0)))
            n_curr = len(coords) - 1
            elems.append((n_prev, n_curr, macro_secs[seg_i], macro_names[seg_i]))
        key_node_ids.append(len(coords) - 1)

    n_nodes = len(coords)
    n_dof = 3 * n_nodes
    K = np.zeros((n_dof, n_dof), dtype=float)
    F = np.zeros(n_dof, dtype=float)

    elem_data = []
    for n1, n2, sec, mname in elems:
        x1, y1 = coords[n1]
        x2, y2 = coords[n2]
        K_glob, K_loc, T, Le = frame2d_element_matrices(mat.E, sec.A, sec.I_strong, x1, y1, x2, y2)
        dofs = [3 * n1, 3 * n1 + 1, 3 * n1 + 2, 3 * n2, 3 * n2 + 1, 3 * n2 + 2]
        for i in range(6):
            for j in range(6):
                K[dofs[i], dofs[j]] += K_glob[i, j]
        elem_data.append((n1, n2, sec, mname, K_loc, T, Le, dofs))

    # Apply nodal loads
    node_base_L, node_top_L, node_mid, node_top_R, node_base_R = key_node_ids
    F[3 * node_top_L + 0] += Fx_top_left
    F[3 * node_mid + 1] += Fy_mid_girder

    # Fixed base supports at left base and right base
    fixed_dofs = [
        3 * node_base_L, 3 * node_base_L + 1, 3 * node_base_L + 2,
        3 * node_base_R, 3 * node_base_R + 1, 3 * node_base_R + 2,
    ]
    free_dofs = [d for d in range(n_dof) if d not in fixed_dofs]

    K_ff = K[np.ix_(free_dofs, free_dofs)]
    F_f = F[free_dofs]
    u = np.zeros(n_dof, dtype=float)
    u[free_dofs] = np.linalg.solve(K_ff, F_f)

    # Support reactions
    R_vec = K @ u - F
    Rx_L, Ry_L, Mz_L = [float(R_vec[3 * node_base_L + k]) for k in range(3)]
    Rx_R, Ry_R, Mz_R = [float(R_vec[3 * node_base_R + k]) for k in range(3)]

    # Global 2D equilibrium about left base (0, 0)
    sum_Fx = Rx_L + Rx_R + Fx_top_left
    sum_Fy = Ry_L + Ry_R + Fy_mid_girder
    sum_Mz = Mz_L + Mz_R + Ry_R * Lf - Fx_top_left * H + Fy_mid_girder * (0.5 * Lf)

    # Clapeyron energy check
    U_strain = 0.5 * float(u @ (K @ u))
    W_ext = 0.5 * float(F @ u)

    # Recover member end forces & stresses
    member_results = []
    max_bending_stress = 0.0
    max_combined_stress = 0.0
    max_vm_stress = 0.0
    max_vm_member = ""
    max_M_abs = 0.0
    max_M_member = ""

    # First moment of area Q at flange-web junction for I-beam shear stress check
    Q_fw = (flange_w * flange_thick) * (0.5 * depth_h - 0.5 * flange_thick)

    for idx, (n1, n2, sec, mname, K_loc, T, Le, dofs) in enumerate(elem_data):
        u_glob_e = u[dofs]
        u_loc_e = T @ u_glob_e
        f_loc = K_loc @ u_loc_e  # [fu1, fv1, m1, fu2, fv2, m2]

        # Internal sign convention: N tension +, V = +fv1, M(0) = -m1, M(Le) = +m2
        N_int = float(-f_loc[0])
        V_int = float(f_loc[1])
        M_start = float(-f_loc[2])
        M_end = float(f_loc[5])
        M_peak = max(abs(M_start), abs(M_end))

        sigma_a = abs(N_int) / sec.A
        sigma_b = M_peak / sec.S_strong
        sigma_comb = sigma_a + sigma_b

        # Check flange-web junction von Mises (normal + shear) vs extreme-fiber normal stress
        y_fw = 0.5 * depth_h - flange_thick
        sigma_x_fw = sigma_a + M_peak * y_fw / sec.I_strong
        tau_fw = abs(V_int) * Q_fw / (sec.I_strong * web_thick)
        vm_fw = mat.von_mises_3d(sigma_x_fw, 0.0, 0.0, tau_fw)
        vm_ext = mat.von_mises_3d(sigma_comb, 0.0, 0.0, 0.0)
        vm_member = max(vm_ext, vm_fw)

        if sigma_b > max_bending_stress:
            max_bending_stress = sigma_b
        if sigma_comb > max_combined_stress:
            max_combined_stress = sigma_comb
        if vm_member > max_vm_stress:
            max_vm_stress = vm_member
            max_vm_member = mname
        if M_peak > max_M_abs:
            max_M_abs = M_peak
            max_M_member = mname

        member_results.append(
            {
                "elem_id": idx,
                "name": mname,
                "n1": n1,
                "n2": n2,
                "p1": coords[n1],
                "p2": coords[n2],
                "Le": Le,
                "T": T,
                "u_loc": u_loc_e,
                "f_loc": f_loc,
                "N": N_int,
                "V": V_int,
                "M_start": M_start,
                "M_end": M_end,
                "sigma_a": sigma_a,
                "sigma_b": sigma_b,
                "sigma_comb": sigma_comb,
                "sigma_vm": vm_member,
            }
        )

    sf_vm = mat.safety_factor_vm(max_vm_stress)

    return {
        "coords": coords,
        "key_node_ids": key_node_ids,
        "K": K,
        "K_ff": K_ff,
        "F": F,
        "u": u,
        "Rx_L": Rx_L,
        "Ry_L": Ry_L,
        "Mz_L": Mz_L,
        "Rx_R": Rx_R,
        "Ry_R": Ry_R,
        "Mz_R": Mz_R,
        "sum_Fx": sum_Fx,
        "sum_Fy": sum_Fy,
        "sum_Mz": sum_Mz,
        "U_strain": U_strain,
        "W_ext": W_ext,
        "ux_top_L": float(u[3 * node_top_L + 0]),
        "uy_top_L": float(u[3 * node_top_L + 1]),
        "th_top_L": float(u[3 * node_top_L + 2]),
        "ux_mid": float(u[3 * node_mid + 0]),
        "uy_mid": float(u[3 * node_mid + 1]),
        "th_mid": float(u[3 * node_mid + 2]),
        "ux_top_R": float(u[3 * node_top_R + 0]),
        "uy_top_R": float(u[3 * node_top_R + 1]),
        "th_top_R": float(u[3 * node_top_R + 2]),
        "members": member_results,
        "max_M_abs": max_M_abs,
        "max_M_member": max_M_member,
        "max_bending_stress": max_bending_stress,
        "max_combined_stress": max_combined_stress,
        "max_vm_stress": max_vm_stress,
        "max_vm_member": max_vm_member,
        "sf_vm": sf_vm,
    }


# =============================================================================
# PLOTTING & CSV EXPORT
# =============================================================================

def export_beam_csv(
    out_path: Path,
    L_val: float,
    cast: Dict[str, object],
    fem: Dict[str, object],
) -> Path:
    """Export fine SFD, BMD, deflection, and stress profiles for FEM comparison."""
    x_fine = np.asarray(fem["x_fine"])
    V_fem = np.asarray(fem["V_fine"])
    M_fem = np.asarray(fem["M_fine"])
    w_fem = np.asarray(fem["w_fine"])
    sb_arr = np.asarray(fem["sigma_b_arr"])
    tau_arr = np.asarray(fem["tau_max_arr"])
    vm_arr = np.asarray(fem["sigma_vm_arr"])
    seg1_len = int(fem["seg1_len"])

    V1_fn, V2_fn = cast["V1_fn"], cast["V2_fn"]
    M1_fn, M2_fn = cast["M1_fn"], cast["M2_fn"]
    w1_fn, w2_fn = cast["w1_fn"], cast["w2_fn"]

    csv_path = out_path / "beam_sfd_bmd.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "x_m",
                "segment",
                "V_castigliano_N",
                "V_fem_N",
                "M_castigliano_Nm",
                "M_fem_Nm",
                "w_castigliano_mm",
                "w_fem_mm",
                "sigma_b_MPa",
                "tau_max_MPa",
                "sigma_vm_MPa",
            ]
        )
        for k in range(len(x_fine)):
            xv = float(x_fine[k])
            if k < seg1_len:
                seg_id = 1
                Vc = float(V1_fn(xv))
                Mc = float(M1_fn(xv))
                wc = float(w1_fn(xv))
            else:
                seg_id = 2
                Vc = float(V2_fn(xv))
                Mc = float(M2_fn(xv))
                wc = float(w2_fn(xv))
            writer.writerow(
                [
                    f"{xv:.6f}",
                    seg_id,
                    f"{Vc:.6f}",
                    f"{V_fem[k]:.6f}",
                    f"{Mc:.6f}",
                    f"{M_fem[k]:.6f}",
                    f"{wc * 1e3:.6f}",
                    f"{w_fem[k] * 1e3:.6f}",
                    f"{sb_arr[k] * 1e-6:.6f}",
                    f"{tau_arr[k] * 1e-6:.6f}",
                    f"{vm_arr[k] * 1e-6:.6f}",
                ]
            )
    return csv_path


def plot_stepped_beam(
    out_path: Path,
    L_val: float,
    cast: Dict[str, object],
    fem: Dict[str, object],
) -> Path:
    """Create crisp 3-panel plot: SFD V(x), BMD M(x), Deflection w(x) (FEM vs Castigliano)."""
    x1 = np.linspace(0.0, L_val / 2, 200)
    x2 = np.linspace(L_val / 2, L_val, 200)
    x_an = np.concatenate([x1, x2])

    V_an = np.concatenate([cast["V1_fn"](x1), cast["V2_fn"](x2)]) * 1e-3  # kN
    M_an = np.concatenate([cast["M1_fn"](x1), cast["M2_fn"](x2)]) * 1e-3  # kN*m
    w_an = np.concatenate([cast["w1_fn"](x1), cast["w2_fn"](x2)]) * 1e3   # mm

    x_fem = np.asarray(fem["x_fine"])
    V_fem = np.asarray(fem["V_fine"]) * 1e-3
    M_fem = np.asarray(fem["M_fine"]) * 1e-3
    w_fem_nodes = np.asarray(fem["w_nodes"]) * 1e3
    x_nodes = np.asarray(fem["x_nodes"])

    # Subsample FEM markers for visual clarity on V and M
    n_e = int(fem["n_elem"])
    x_mkr = np.concatenate([x_nodes[:-1:2], [L_val / 2, L_val]])
    V_mkr = np.concatenate([fem["V_elem_L"][::2], [fem["V_elem_L"][n_e // 2], fem["V_elem_R"][-1]]]) * 1e-3
    M_mkr = np.concatenate([fem["M_elem_L"][::2], [fem["M_elem_L"][n_e // 2], fem["M_elem_R"][-1]]]) * 1e-3

    fig, axes = plt.subplots(3, 1, figsize=(10.5, 9.6), sharex=True, dpi=220)
    plt.rcParams["axes.grid"] = True

    # --- Panel 1: Shear Force V(x) ---
    ax = axes[0]
    ax.plot(x_an, V_an, color="#1f4e79", lw=2.2, label="Analytical (Castigliano)")
    ax.plot(x_mkr, V_mkr, "o", color="#d95f02", ms=4.5, mfc="none", mew=1.4, label="1D Beam FEM (40 elems)")
    ax.fill_between(x_an, 0.0, V_an, where=(V_an >= 0), color="#1f4e79", alpha=0.14)
    ax.fill_between(x_an, 0.0, V_an, where=(V_an < 0), color="#c0392b", alpha=0.14)
    ax.axhline(0.0, color="black", lw=0.8)
    ax.axvline(L_val / 2, color="#555555", ls="--", lw=1.1, label="Step x = 1.0 m (80 -> 55 mm)")
    ax.set_ylabel("Shear Force V(x) [kN]", fontsize=10.5, fontweight="bold")
    ax.set_title(
        "Part 1A: Stepped Propped Cantilever Beam — SFD, BMD & Deflection (FEM vs. Castigliano)",
        fontsize=12.0,
        fontweight="bold",
        pad=10,
    )
    ax.grid(True, ls=":", alpha=0.6)
    ax.legend(loc="upper right", fontsize=9.0, framealpha=0.92)
    ax.annotate(
        f"$R_A = {cast['RA']*1e-3:.2f}$ kN",
        xy=(0.0, cast["V_at_0"] * 1e-3),
        xytext=(0.14, 10.5),
        fontsize=8.8,
        fontweight="bold",
        color="#1f4e79",
        bbox=dict(boxstyle="round,pad=0.22", fc="white", ec="#1f4e79", alpha=0.88),
        arrowprops=dict(arrowstyle="->", color="#1f4e79", lw=1.0),
    )
    ax.annotate(
        f"Jump $P = -8.0$ kN\n({cast['V_step_left']*1e-3:.2f} -> {cast['V_step_right']*1e-3:.2f} kN)",
        xy=(L_val / 2, 0.5 * (cast["V_step_left"] + cast["V_step_right"]) * 1e-3),
        xytext=(1.10, 5.5),
        fontsize=8.5,
        color="#333333",
        bbox=dict(boxstyle="round,pad=0.22", fc="white", ec="#888888", alpha=0.88),
        arrowprops=dict(arrowstyle="->", color="#333333", lw=0.9),
    )
    ax.annotate(
        f"$-R_B = {-cast['RB']*1e-3:.2f}$ kN",
        xy=(L_val, cast["V_at_L"] * 1e-3),
        xytext=(1.42, -11.2),
        fontsize=8.8,
        fontweight="bold",
        color="#c0392b",
        bbox=dict(boxstyle="round,pad=0.22", fc="white", ec="#c0392b", alpha=0.88),
        arrowprops=dict(arrowstyle="->", color="#c0392b", lw=1.0),
    )
    ax.set_ylim(-13.5, 25.0)

    # --- Panel 2: Bending Moment M(x) ---
    ax = axes[1]
    ax.plot(x_an, M_an, color="#0b6e4f", lw=2.2, label="Analytical (Castigliano)")
    ax.plot(x_mkr, M_mkr, "s", color="#e67e22", ms=4.5, mfc="none", mew=1.4, label="1D Beam FEM (40 elems)")
    ax.fill_between(x_an, 0.0, M_an, where=(M_an >= 0), color="#0b6e4f", alpha=0.16)
    ax.fill_between(x_an, 0.0, M_an, where=(M_an < 0), color="#8e44ad", alpha=0.16)
    ax.axhline(0.0, color="black", lw=0.8)
    ax.axvline(L_val / 2, color="#555555", ls="--", lw=1.1)
    ax.set_ylabel("Bending Moment M(x) [kN·m]", fontsize=10.5, fontweight="bold")
    ax.set_ylim(-13.8, 7.6)
    ax.grid(True, ls=":", alpha=0.6)
    ax.legend(loc="lower right", fontsize=9.0, framealpha=0.92)
    ax.annotate(
        f"$M(0) = {cast['M_at_0']*1e-3:.3f}$ kN·m\n($M_A = {cast['MA']*1e-3:.3f}$ kN·m)",
        xy=(0.0, cast["M_at_0"] * 1e-3),
        xytext=(0.18, cast["M_at_0"] * 1e-3 + 0.5),
        fontsize=8.6,
        fontweight="bold",
        color="#6c3483",
        bbox=dict(boxstyle="round,pad=0.22", fc="white", ec="#6c3483", alpha=0.88),
        arrowprops=dict(arrowstyle="->", color="#6c3483", lw=0.9),
    )
    ax.annotate(
        f"$M(1.0) = {cast['M_at_step']*1e-3:.3f}$ kN·m\n(Peak $\\sigma_b$ in 55 mm seg: {fem['peak_b_seg2']*1e-6:.1f} MPa)",
        xy=(L_val / 2, cast["M_at_step"] * 1e-3),
        xytext=(0.16, 3.6),
        fontsize=8.4,
        color="#0b6e4f",
        bbox=dict(boxstyle="round,pad=0.22", fc="white", ec="#0b6e4f", alpha=0.88),
        arrowprops=dict(arrowstyle="->", color="#0b6e4f", lw=0.9),
    )
    if cast["M_pos_max"] > cast["M_at_step"] + 1e-3:
        ax.annotate(
            f"$M_{{max}}^+ = {cast['M_pos_max']*1e-3:.3f}$ kN·m\n@ x = {cast['x_Mpos_max']:.3f} m",
            xy=(cast["x_Mpos_max"], cast["M_pos_max"] * 1e-3),
            xytext=(1.32, -4.2),
            fontsize=8.5,
            fontweight="bold",
            color="#0b6e4f",
            bbox=dict(boxstyle="round,pad=0.22", fc="white", ec="#0b6e4f", alpha=0.88),
            arrowprops=dict(arrowstyle="->", color="#0b6e4f", lw=0.9),
        )

    # --- Panel 3: Deflection w(x) ---
    ax = axes[2]
    ax.plot(x_an, w_an, color="#1a5276", lw=2.2, label="Analytical (Castigliano)")
    ax.plot(x_nodes[::2], w_fem_nodes[::2], "^", color="#c0392b", ms=4.8, mfc="none", mew=1.4, label="1D Beam FEM (nodal)")
    ax.axhline(0.0, color="black", lw=0.8)
    ax.axvline(L_val / 2, color="#555555", ls="--", lw=1.1)
    ax.set_xlabel("Axial Position x [m]", fontsize=10.5, fontweight="bold")
    ax.set_ylabel("Deflection w(x) [mm]", fontsize=10.5, fontweight="bold")
    ax.grid(True, ls=":", alpha=0.6)
    ax.legend(loc="lower left", fontsize=9.0, framealpha=0.92)
    ax.annotate(
        f"$w_{{max}} = {cast['w_min_signed']*1e3:.4f}$ mm\n@ x = {cast['x_wmax']:.4f} m",
        xy=(cast["x_wmax"], cast["w_min_signed"] * 1e3),
        xytext=(cast["x_wmax"] - 0.52, cast["w_min_signed"] * 1e3 * 0.55),
        fontsize=8.8,
        fontweight="bold",
        color="#c0392b",
        arrowprops=dict(arrowstyle="->", color="#c0392b", lw=1.0),
    )

    fig.tight_layout()
    plot_path = out_path / "beam_sfd_bmd_deflection.png"
    fig.savefig(plot_path, dpi=220, bbox_inches="tight")
    plt.close(fig)
    return plot_path


def plot_portal_frame(
    out_path: Path,
    H: float,
    Lf: float,
    Fx_top_left: float,
    Fy_mid_girder: float,
    frame: Dict[str, object],
) -> Path:
    """Create 2-panel plot: exaggerated deformed portal frame + member bending moment diagram."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 5.8), dpi=220)

    members = frame["members"]
    # Choose visually clear displacement magnification factor (~10% of frame height)
    max_disp = max(abs(frame["ux_top_L"]), abs(frame["uy_mid"]), abs(frame["ux_top_R"]), 1e-9)
    scale_disp = 0.42 / max_disp

    # --- Panel 1: Deformed vs Undeformed Portal Frame ---
    xi = np.linspace(0.0, 1.0, 41)
    for m in members:
        x1, y1 = m["p1"]
        x2, y2 = m["p2"]
        Le = m["Le"]
        T = m["T"]
        u_loc = m["u_loc"]

        # Undeformed centerline
        ax1.plot([x1, x2], [y1, y2], color="#7f8c8d", ls="--", lw=1.5, zorder=2)

        # Cubic Hermite local displacement interpolation
        u_ax = (1.0 - xi) * u_loc[0] + xi * u_loc[3]
        N1 = 1.0 - 3.0 * xi**2 + 2.0 * xi**3
        N2 = Le * (xi - 2.0 * xi**2 + xi**3)
        N3 = 3.0 * xi**2 - 2.0 * xi**3
        N4 = Le * (-xi**2 + xi**3)
        v_tr = N1 * u_loc[1] + N2 * u_loc[2] + N3 * u_loc[4] + N4 * u_loc[5]

        # Transform local displacements back to global coordinates
        R_inv = T[:2, :2].T
        disp_glob = R_inv @ np.vstack([u_ax, v_tr])
        xg = x1 + xi * (x2 - x1) + scale_disp * disp_glob[0]
        yg = y1 + xi * (y2 - y1) + scale_disp * disp_glob[1]
        ax1.plot(xg, yg, color="#1f4e79", lw=2.8, zorder=4)

    # Legend proxies
    ax1.plot([], [], color="#7f8c8d", ls="--", lw=1.5, label="Undeformed Frame")
    ax1.plot([], [], color="#1f4e79", lw=2.8, label=f"Deformed Shape ({scale_disp:.0f}x scale)")

    # Fixed base hatching
    for bx in [0.0, Lf]:
        ax1.plot([bx - 0.35, bx + 0.35], [0.0, 0.0], color="black", lw=2.5, zorder=5)
        for hx in np.linspace(bx - 0.30, bx + 0.30, 6):
            ax1.plot([hx, hx - 0.12], [0.0, -0.18], color="black", lw=1.0, zorder=5)

    # Load arrows
    ax1.annotate(
        "",
        xy=(-0.02, H),
        xytext=(-0.95, H),
        arrowprops=dict(arrowstyle="-|>", color="#c0392b", lw=2.4, mutation_scale=15),
    )
    ax1.text(
        -0.55,
        H + 0.22,
        f"$F_x = {Fx_top_left*1e-3:+.0f}$ kN",
        fontsize=9.2,
        fontweight="bold",
        color="#c0392b",
        ha="center",
    )
    ax1.annotate(
        f"$F_y = {Fy_mid_girder*1e-3:.0f}$ kN",
        xy=(0.5 * Lf, H),
        xytext=(0.5 * Lf, H + 0.72),
        fontsize=9.2,
        fontweight="bold",
        color="#c0392b",
        ha="center",
        arrowprops=dict(arrowstyle="-|>", color="#c0392b", lw=2.2, mutation_scale=14),
    )

    # Key displacement callouts
    ax1.text(
        0.5 * Lf,
        0.95,
        (
            f"Top-left sway $\\delta_x = {frame['ux_top_L']*1e3:+.3f}$ mm (H/{H/abs(frame['ux_top_L']):.0f})\n"
            f"Girder mid-span $\\delta_y = {frame['uy_mid']*1e3:+.3f}$ mm\n"
            f"Top-right sway $\\delta_x = {frame['ux_top_R']*1e3:+.3f}$ mm"
        ),
        ha="center",
        va="center",
        fontsize=8.8,
        bbox=dict(boxstyle="round,pad=0.4", fc="#f8f9fa", ec="#1f4e79", lw=1.0),
    )

    ax1.set_xlim(-1.25, Lf + 1.05)
    ax1.set_ylim(-0.45, H + 1.05)
    ax1.set_aspect("equal", adjustable="box")
    ax1.set_xlabel("X [m]", fontsize=10.0, fontweight="bold")
    ax1.set_ylabel("Y [m]", fontsize=10.0, fontweight="bold")
    ax1.set_title("Deformed Shape (Exaggerated)", fontsize=11.2, fontweight="bold")
    ax1.grid(True, ls=":", alpha=0.55)
    ax1.legend(loc="lower center", bbox_to_anchor=(0.5, 0.02), fontsize=8.8, framealpha=0.92)

    # --- Panel 2: Member Bending Moment Diagram (BMD) ---
    max_M = max(max(abs(m["M_start"]), abs(m["M_end"])) for m in members)
    scale_M = 0.75 / max(max_M, 1e-6)  # max perpendicular offset = 0.75 m

    for m in members:
        x1, y1 = m["p1"]
        x2, y2 = m["p2"]
        Le = m["Le"]
        c = (x2 - x1) / Le
        s = (y2 - y1) / Le
        # Local +v' unit normal is (-s, c)
        nx, ny = -s, c

        ax2.plot([x1, x2], [y1, y2], color="#2c3e50", lw=2.4, zorder=4)

        # Linear BMD along unloaded straight member (M plotted on tension side = -M along +v')
        # Using +M along local +v' for standard positive-side consistency; label exact signed values clearly
        t_arr = np.linspace(0.0, 1.0, 50)
        M_arr = (1.0 - t_arr) * m["M_start"] + t_arr * m["M_end"]
        bx = x1 + t_arr * (x2 - x1)
        by = y1 + t_arr * (y2 - y1)
        mx = bx - scale_M * M_arr * nx  # plot on tension side (sagging below girder)
        my = by - scale_M * M_arr * ny

        ax2.plot(mx, my, color="#b03a2e", lw=1.8, zorder=3)
        poly_x = np.concatenate([bx, mx[::-1]])
        poly_y = np.concatenate([by, my[::-1]])
        ax2.fill(poly_x, poly_y, color="#e74c3c", alpha=0.20, zorder=2)

    # Annotate exact member end moments [kN*m]
    m_col_L, m_gir_L, m_gir_R, m_col_R = members
    # Left column base & top (offset left of shaded polygon)
    x_colL_base = scale_M * m_col_L["M_start"]
    x_colL_top = scale_M * m_col_L["M_end"]
    ax2.text(
        x_colL_base - 0.14,
        0.10,
        f"{m_col_L['M_start']*1e-3:+.2f}",
        fontsize=8.5,
        fontweight="bold",
        color="#922b21",
        ha="right",
    )
    ax2.text(
        x_colL_top - 0.14,
        H - 0.18,
        f"{m_col_L['M_end']*1e-3:+.2f}",
        fontsize=8.5,
        fontweight="bold",
        color="#922b21",
        ha="right",
    )
    # Girder ends & mid-span
    ax2.text(
        0.12,
        H - scale_M * m_gir_L["M_start"] + 0.14,
        f"{m_gir_L['M_start']*1e-3:+.2f}",
        fontsize=8.5,
        fontweight="bold",
        color="#1f618d",
        ha="left",
    )
    ax2.text(
        0.5 * Lf,
        H - scale_M * m_gir_L["M_end"] - 0.25,
        f"{m_gir_L['M_end']*1e-3:+.2f} kN·m",
        fontsize=9.0,
        fontweight="bold",
        color="#1f618d",
        ha="center",
    )
    ax2.text(
        Lf - 0.12,
        H - scale_M * m_gir_R["M_end"] + 0.14,
        f"{m_gir_R['M_end']*1e-3:+.2f}",
        fontsize=8.5,
        fontweight="bold",
        color="#1f618d",
        ha="right",
    )
    # Right column top & base (offset cleanly outside shaded polygon)
    x_colR_top = Lf - scale_M * m_col_R["M_start"]
    x_colR_base = Lf - scale_M * m_col_R["M_end"]
    ax2.text(
        x_colR_top + 0.10,
        H - 0.08,
        f"{m_col_R['M_start']*1e-3:+.2f}",
        fontsize=8.5,
        fontweight="bold",
        color="#922b21",
        ha="left",
    )
    ax2.text(
        x_colR_base - 0.10,
        0.08,
        f"{m_col_R['M_end']*1e-3:+.2f}",
        fontsize=8.5,
        fontweight="bold",
        color="#922b21",
        ha="right",
    )

    # Fixed bases
    for bx in [0.0, Lf]:
        ax2.plot([bx - 0.35, bx + 0.35], [0.0, 0.0], color="black", lw=2.5, zorder=5)

    ax2.text(
        0.5 * Lf,
        0.90,
        (
            f"Peak $|M| = {frame['max_M_abs']*1e-3:.2f}$ kN·m ({frame['max_M_member']})\n"
            f"Max bending $\\sigma_b = {frame['max_bending_stress']*1e-6:.1f}$ MPa\n"
            f"Max combined $\\sigma_{{comb}} = {frame['max_combined_stress']*1e-6:.1f}$ MPa\n"
            f"Yield SF (von Mises) = {frame['sf_vm']:.2f}"
        ),
        ha="center",
        va="center",
        fontsize=8.8,
        bbox=dict(boxstyle="round,pad=0.4", fc="#fef9e7", ec="#b03a2e", lw=1.0),
    )

    ax2.set_xlim(-1.35, Lf + 1.55)
    ax2.set_ylim(-0.45, H + 1.15)
    ax2.set_aspect("equal", adjustable="box")
    ax2.set_xlabel("X [m]", fontsize=10.0, fontweight="bold")
    ax2.set_ylabel("Y [m]", fontsize=10.0, fontweight="bold")
    ax2.set_title("Bending Moment Diagram [kN·m] (Tension Side)", fontsize=11.2, fontweight="bold")
    ax2.grid(True, ls=":", alpha=0.55)

    fig.suptitle(
        "Part 1B: 2D Statically Indeterminate Steel Portal Frame (H-150x100x6x9, Matrix Stiffness Method)",
        fontsize=12.5,
        fontweight="bold",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    plot_path = out_path / "portal_frame_deformed_bmd.png"
    fig.savefig(plot_path, dpi=220, bbox_inches="tight")
    plt.close(fig)
    return plot_path


# =============================================================================
# MAIN DRIVER & VERIFICATION SUITE
# =============================================================================

def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    mat = STRUCTURAL_MATERIALS["steel_1045"]

    # --- Part 1A setup ---
    L_beam = 2.0
    sec_left = rect_section(b=0.040, h=0.080)
    sec_right = rect_section(b=0.040, h=0.055)
    q0 = -12_000.0  # N/m (downward)
    P_step = -8_000.0  # N (downward at x = 1.0 m)

    cast = solve_stepped_beam_castigliano(mat, sec_left, sec_right, L_beam, q0, P_step)
    fem = solve_stepped_beam_fem(mat, sec_left, sec_right, L_beam, q0, P_step, n_elem=40)

    # --- Part 1B setup ---
    H_frame = 3.0
    Lf_frame = 4.0
    # KS/JIS H-150x100x6x9 wide-flange steel I-beam
    h_ib, bf_ib, tf_ib, tw_ib = 0.150, 0.100, 0.009, 0.006
    sec_frame = i_beam_section(h=h_ib, bf=bf_ib, tf=tf_ib, tw=tw_ib)
    Fx_frame = 15_000.0    # N (rightward at top-left corner)
    Fy_frame = -40_000.0   # N (downward at girder mid-span)

    frame_exact = solve_portal_frame(
        mat, sec_frame, sec_frame, H_frame, Lf_frame, Fx_frame, Fy_frame,
        subdiv=1, flange_thick=tf_ib, web_thick=tw_ib, depth_h=h_ib, flange_w=bf_ib,
    )
    # Independent mesh-refinement cross-check (5 sub-elements per member = 20 elements)
    frame_ref = solve_portal_frame(
        mat, sec_frame, sec_frame, H_frame, Lf_frame, Fx_frame, Fy_frame,
        subdiv=5, flange_thick=tf_ib, web_thick=tw_ib, depth_h=h_ib, flange_w=bf_ib,
    )

    # =========================================================================
    # AUTOMATED VERIFICATION ENGINE (StaticVerifier)
    # =========================================================================
    verifier = StaticVerifier("Benchmark 1: Stepped Beam & 2D Portal Frame")

    # Part 1A checks
    verifier.check_bvp_residual(
        "Beam Seg 1: EI1*w1'''' - q0",
        cast["bvp_res_1"],
        detail="Exact Euler-Bernoulli ODE on [0, L/2]",
    )
    verifier.check_bvp_residual(
        "Beam Seg 2: EI2*w2'''' - q0",
        cast["bvp_res_2"],
        detail="Exact Euler-Bernoulli ODE on [L/2, L]",
    )
    verifier.check_bvp_residual(
        "Castigliano Uniform Limit (I1=I2)",
        cast["uniform_limit_residual"],
        detail="Recovers exact RB = -3/8*q0*L - 5/16*P when I1 = I2",
    )
    verifier.check_boundary_conditions("Stepped Beam Castigliano BCs & Interface", cast["bc_residuals"], tol=1e-10)

    verifier.check_stiffness_matrix(fem["K_ff"], label="1A Beam K_ff (79x79)")
    verifier.check_clapeyron_energy(fem["U_strain"], fem["W_ext"], tol=1e-10, label="1A Beam FEM")
    verifier.check_clapeyron_energy(cast["U_strain"], cast["W_ext"], tol=1e-10, label="1A Beam Castigliano")

    sum_Fy_1a = fem["RA"] + fem["RB"] + q0 * L_beam + P_step
    sum_Mz_1a = fem["MA"] + fem["RB"] * L_beam + q0 * L_beam * (0.5 * L_beam) + P_step * (0.5 * L_beam)
    verifier.check_global_equilibrium(
        sum_Fx=0.0,
        sum_Fy=sum_Fy_1a,
        sum_Mz=sum_Mz_1a,
        force_scale=abs(q0 * L_beam) + abs(P_step),
        moment_scale=(abs(q0 * L_beam) + abs(P_step)) * L_beam,
        tol=1e-10,
        label="1A Stepped Beam FEM",
    )

    verifier.check_quantity_match(
        "1A Cross-Check: Roller Reaction R_B (FEM vs Castigliano)",
        measured=fem["RB"],
        expected=cast["RB"],
        rel_tol=1e-6,
        unit="N",
    )
    verifier.check_quantity_match(
        "1A Cross-Check: Clamped Reaction R_A (FEM vs Castigliano)",
        measured=fem["RA"],
        expected=cast["RA"],
        rel_tol=1e-6,
        unit="N",
    )
    verifier.check_quantity_match(
        "1A Cross-Check: Clamped Moment M_A (FEM vs Castigliano)",
        measured=fem["MA"],
        expected=cast["MA"],
        rel_tol=1e-6,
        unit="N·m",
    )
    verifier.check_quantity_match(
        "1A Cross-Check: Max Deflection |w_max| (FEM vs Castigliano)",
        measured=fem["w_max_down"],
        expected=cast["w_max_down"],
        rel_tol=1e-6,
        unit="m",
    )
    verifier.check_safety_factor(
        "1A Stepped Beam Yield (von Mises)",
        sf=fem["sf_vm"],
        min_sf=1.5,
        fail_below_min=False,
        detail=f"sigma_vm_max={fem['sigma_vm_max']*1e-6:.2f} MPa @ x={fem['x_vm_peak']:.3f} m vs sigma_y={mat.sigma_y*1e-6:.0f} MPa",
    )

    # Part 1B checks
    verifier.check_stiffness_matrix(frame_exact["K_ff"], label="1B Portal Frame K_ff (9x9)")
    verifier.check_global_equilibrium(
        sum_Fx=frame_exact["sum_Fx"],
        sum_Fy=frame_exact["sum_Fy"],
        sum_Mz=frame_exact["sum_Mz"],
        force_scale=abs(Fx_frame) + abs(Fy_frame),
        moment_scale=abs(Fx_frame) * H_frame + abs(Fy_frame) * (0.5 * Lf_frame),
        tol=1e-9,
        label="1B Portal Frame",
    )
    verifier.check_clapeyron_energy(
        frame_exact["U_strain"], frame_exact["W_ext"], tol=1e-9, label="1B Portal Frame"
    )
    verifier.check_quantity_match(
        "1B Cross-Check: Top-Left Sway ux (4-elem vs 20-elem)",
        measured=frame_exact["ux_top_L"],
        expected=frame_ref["ux_top_L"],
        rel_tol=1e-9,
        unit="m",
    )
    verifier.check_quantity_match(
        "1B Cross-Check: Girder Mid-Span uy (4-elem vs 20-elem)",
        measured=frame_exact["uy_mid"],
        expected=frame_ref["uy_mid"],
        rel_tol=1e-9,
        unit="m",
    )
    verifier.check_quantity_match(
        "1B Cross-Check: Strain Energy U (4-elem vs 20-elem)",
        measured=frame_exact["U_strain"],
        expected=frame_ref["U_strain"],
        rel_tol=1e-9,
        unit="J",
    )
    verifier.check_safety_factor(
        "1B Portal Frame Yield (von Mises)",
        sf=frame_exact["sf_vm"],
        min_sf=1.5,
        fail_below_min=False,
        detail=f"sigma_vm_max={frame_exact['max_vm_stress']*1e-6:.2f} MPa ({frame_exact['max_vm_member']}) vs sigma_y={mat.sigma_y*1e-6:.0f} MPa",
    )

    # 5-second sanity card lines
    verifier.add_sanity_line(
        f"[Part 1A Beam] R_A = {cast['RA']*1e-3:.3f} kN, R_B = {cast['RB']*1e-3:.3f} kN, M_A = {cast['MA']*1e-3:.3f} kN·m (sum Fy = {sum_Fy_1a:.2e} N)"
    )
    verifier.add_sanity_line(
        f"[Part 1A Beam] w_max = {cast['w_min_signed']*1e3:.4f} mm @ x = {cast['x_wmax']:.4f} m (FEM err = {abs(fem['w_max_down']-cast['w_max_down'])/cast['w_max_down']:.2e})"
    )
    verifier.add_sanity_line(
        f"[Part 1A Beam] sigma_vm_max = {fem['sigma_vm_max']*1e-6:.2f} MPa @ x = {fem['x_vm_peak']:.3f} m -> Yield SF = {fem['sf_vm']:.2f}"
    )
    verifier.add_sanity_line(
        f"[Part 1B Frame] Base Reactions: L=({frame_exact['Rx_L']*1e-3:+.2f}, {frame_exact['Ry_L']*1e-3:+.2f} kN, {frame_exact['Mz_L']*1e-3:+.2f} kN·m), "
        f"R=({frame_exact['Rx_R']*1e-3:+.2f}, {frame_exact['Ry_R']*1e-3:+.2f} kN, {frame_exact['Mz_R']*1e-3:+.2f} kN·m)"
    )
    verifier.add_sanity_line(
        f"[Part 1B Frame] Max sway ux = {frame_exact['ux_top_L']*1e3:+.3f} mm, Girder sag uy = {frame_exact['uy_mid']*1e3:+.3f} mm"
    )
    verifier.add_sanity_line(
        f"[Part 1B Frame] Max |M| = {frame_exact['max_M_abs']*1e-3:.2f} kN·m, sigma_comb = {frame_exact['max_combined_stress']*1e-6:.2f} MPa -> Yield SF = {frame_exact['sf_vm']:.2f}"
    )

    # =========================================================================
    # GENERATE PLOTS, CSV, AND 9-SECTION KOREAN REPORT
    # =========================================================================
    csv_path = export_beam_csv(OUT_DIR, L_beam, cast, fem)
    plot_beam_path = plot_stepped_beam(OUT_DIR, L_beam, cast, fem)
    plot_frame_path = plot_portal_frame(OUT_DIR, H_frame, Lf_frame, Fx_frame, Fy_frame, frame_exact)

    rb_latex = sp.latex(cast["RB_expr"])
    governing_md = f"""### Part 1A — 부정정 단차 보 (Castigliano 제2정리 & 1D Hermite FEM)

1. **오일러-베르누이 보 지배방정식 및 단면 내력** ($q_0 = -12\\,\\text{{kN/m}}$, $P = -8\\,\\text{{kN}}$):
   $$E I_k \\frac{{d^4 w_k}}{{dx^4}} = q_0, \\qquad M_k(x) = E I_k w_k''(x), \\qquad V_k(x) = \\frac{{dM_k}}{{dx}}$$
   우측 롤러 반력 $R_B$를 부정정 잉여력(redundant force)으로 선정하면 각 구간의 굽힘모멘트는 다음과 같습니다.
   $$M_2(x) = R_B (L - x) + \\frac{{1}}{{2}} q_0 (L - x)^2 \\quad (L/2 < x \\le L)$$
   $$M_1(x) = R_B (L - x) + P\\left(\\frac{{L}}{{2}} - x\\right) + \\frac{{1}}{{2}} q_0 (L - x)^2 \\quad (0 \\le x \\le L/2)$$

2. **Castigliano 제2정리 (변형에너지 최소화)**:
   $$U = \\int_0^{{L/2}} \\frac{{M_1(x)^2}}{{2 E I_1}}\\,dx + \\int_{{L/2}}^{{L}} \\frac{{M_2(x)^2}}{{2 E I_2}}\\,dx, \\qquad \\frac{{\\partial U}}{{\\partial R_B}} = w(L) = 0$$
   SymPy 기호 해법으로 도출된 단차 보 반력 폐형해는 다음과 같습니다.
   $$R_B = {rb_latex}$$
   ($I_1 = I_2$ 균일단면 극한에서 $R_B = -\\frac{{3}}{{8}} q_0 L - \\frac{{5}}{{16}} P$로 정확히 환원됨을 기호적으로 검증함.)

3. **1D Direct Stiffness FEM (40요소, 일치하중벡터)**:
   요소 강성행렬 $K_e \\in \\mathbb{{R}}^{{4\\times 4}}$ 및 등분포 일치하중벡터 $f_e = \\frac{{q_0 h_e}}{{12}}[6, h_e, 6, -h_e]^T$를 조립하여 $K_{{ff}} u_f = F_f$를 풀고, $R = K u - F$로 지점 반력과 절점 단면력을 복원합니다.

### Part 1B — 2D 부정정 문형 라멘 (Matrix Stiffness Method)

1. **6-DOF 2D 프레임 요소 (축력 + 굽힘 결합) 및 좌표 변환**:
   각 부재의 국부 강성행렬 $K_{{\\text{{loc}}}} \\in \\mathbb{{R}}^{{6\\times 6}}$을 직교 변환행렬 $T(\\alpha)$로 전역 좌표계로 변환하여 조립합니다.
   $$K_{{\\text{{glob}}}} = T^T K_{{\\text{{loc}}}} T, \\qquad K_{{ff}} u_f = F_f, \\qquad U = \\frac{{1}}{{2}} u^T K u = \\frac{{1}}{{2}} F^T u = W_{{\\text{{ext}}}}$$
2. **부재 내력 및 조합 응력**:
   각 부재 국부 단부력 $f_{{\\text{{loc}}}} = K_{{\\text{{loc}}}} T u_e$로부터 축력 $N$, 전단력 $V$, 단부 모멘트 $M$을 추출하고, 최외단 섬유 조합응력 $\\sigma_{{\\text{{comb}}}} = \\frac{{|N|}}{{A}} + \\frac{{|M|}}{{S_z}}$ 및 플랜지-웨브 접합부 von Mises 응력을 평가하여 항복 안전율 $SF = \\sigma_y / \\sigma_{{vm}}$을 산출합니다.
"""

    m_col_L, m_gir_L, m_gir_R, m_col_R = frame_exact["members"]
    intermediate_md = f"""#### Part 1A 교차검증 (SymPy Castigliano vs 40-Element 1D Beam FEM)
- **지점 반력 일치도**:
  - $R_B$: Castigliano `{cast['RB']:.6f} N` vs FEM `{fem['RB']:.6f} N` (상대오차 `{abs(fem['RB']-cast['RB'])/abs(cast['RB']):.2e}`)
  - $R_A$: Castigliano `{cast['RA']:.6f} N` vs FEM `{fem['RA']:.6f} N` (상대오차 `{abs(fem['RA']-cast['RA'])/abs(cast['RA']):.2e}`)
  - $M_A$: Castigliano `{cast['MA']:.6f} N·m` vs FEM `{fem['MA']:.6f} N·m` (상대오차 `{abs(fem['MA']-cast['MA'])/abs(cast['MA']):.2e}`)
- **최대 처짐 일치도**:
  - $|w_{{\\max}}|$: Castigliano `{cast['w_max_down']*1e3:.6f} mm` (`x = {cast['x_wmax']:.4f} m`) vs FEM `{fem['w_max_down']*1e3:.6f} mm` (상대오차 `{abs(fem['w_max_down']-cast['w_max_down'])/cast['w_max_down']:.2e}`)
- **구간별 응력 비교 (단차 효과)**:
  - 좌측 굵은 구간 ($h=80\\,\\text{{mm}}$): 최대 굽힘응력 `{fem['peak_b_seg1']*1e-6:.2f} MPa` (고정단 $x=0$에서 발생), 최대 von Mises `{fem['peak_vm_seg1']*1e-6:.2f} MPa`
  - 우측 얇은 구간 ($h=55\\,\\text{{mm}}$): 최대 굽힘응력 `{fem['peak_b_seg2']*1e-6:.2f} MPa` (단차/정모멘트 구간), 최대 von Mises `{fem['peak_vm_seg2']*1e-6:.2f} MPa`

#### Part 1B 부재별 내력 요약 (2D Portal Frame, H-150×100×6×9)
| 부재 (Member) | 축력 $N$ [kN] (+인장) | 전단력 $V$ [kN] | 시작단 모멘트 $M_1$ [kN·m] | 끝단 모멘트 $M_2$ [kN·m] | 최대 조합응력 [MPa] |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Left Column (0→1) | `{m_col_L['N']*1e-3:+.3f}` | `{m_col_L['V']*1e-3:+.3f}` | `{m_col_L['M_start']*1e-3:+.3f}` | `{m_col_L['M_end']*1e-3:+.3f}` | `{m_col_L['sigma_comb']*1e-6:.2f}` |
| Girder Left (1→2) | `{m_gir_L['N']*1e-3:+.3f}` | `{m_gir_L['V']*1e-3:+.3f}` | `{m_gir_L['M_start']*1e-3:+.3f}` | `{m_gir_L['M_end']*1e-3:+.3f}` | `{m_gir_L['sigma_comb']*1e-6:.2f}` |
| Girder Right (2→3) | `{m_gir_R['N']*1e-3:+.3f}` | `{m_gir_R['V']*1e-3:+.3f}` | `{m_gir_R['M_start']*1e-3:+.3f}` | `{m_gir_R['M_end']*1e-3:+.3f}` | `{m_gir_R['sigma_comb']*1e-6:.2f}` |
| Right Column (3→4) | `{m_col_R['N']*1e-3:+.3f}` | `{m_col_R['V']*1e-3:+.3f}` | `{m_col_R['M_start']*1e-3:+.3f}` | `{m_col_R['M_end']*1e-3:+.3f}` | `{m_col_R['sigma_comb']*1e-6:.2f}` |
"""

    report_path = generate_static_report(
        title="Benchmark 1: 부정정 단차 보 & 2D 문형 라멘 정해석",
        out_dir=OUT_DIR,
        given_summary=(
            "탄소강 AISI 1045 ($E = 207\\,\\text{GPa}$, $\\sigma_y = 530\\,\\text{MPa}$)로 제작된 두 가지 대표 정정/부정정 구조물 — "
            "(Part 1A) 단면이 급변하는 1차 부정정 고정-롤러 지지 단차 보와 "
            "(Part 1B) 3차 부정정 2D 고정단 문형 라멘(Portal Frame)에 대해 해석적 에너지법과 직접강성 행렬해법(FEM)을 병행 수행하고 교차검증합니다."
        ),
        parameters={
            "Material": f"{mat.name} (E={mat.E*1e-9:.0f} GPa, nu={mat.nu}, sigma_y={mat.sigma_y*1e-6:.0f} MPa)",
            "1A Beam Length L": f"{L_beam:.2f} m (step at x = 1.00 m)",
            "1A Left Section [0, 1m]": f"{sec_left.name} (I1={sec_left.I_strong*1e6:.4f}e-6 m^4, S1={sec_left.S_strong*1e6:.2f} cm^3)",
            "1A Right Section (1, 2m]": f"{sec_right.name} (I2={sec_right.I_strong*1e6:.4f}e-6 m^4, S2={sec_right.S_strong*1e6:.2f} cm^3)",
            "1A Beam Loads": f"q0 = {q0*1e-3:.1f} kN/m (full span), P = {P_step*1e-3:.1f} kN at x = 1.0 m",
            "1B Frame Geometry": f"Column H = {H_frame:.2f} m, Girder span L_f = {Lf_frame:.2f} m",
            "1B Frame Section": f"{sec_frame.name} (tf={tf_ib*1e3:.0f} mm, tw={tw_ib*1e3:.0f} mm, A={sec_frame.A*1e4:.2f} cm^2, Iz={sec_frame.I_strong*1e8:.1f} cm^4)",
            "1B Frame Loads": f"Fx = {Fx_frame*1e-3:+.1f} kN (top-left), Fy = {Fy_frame*1e-3:.1f} kN (girder mid-span)",
        },
        objectives=[
            "Part 1A: Castigliano 제2정리(SymPy 기호적분)와 40요소 1D 오일러-베르누이 FEM으로 단차 보의 반력($R_A, M_A, R_B$), 전단력도(SFD), 굽힘모멘트도(BMD), 최대 처짐 및 항복 안전율을 교차검증(상대오차 $< 10^{-6}$).",
            "Part 1B: 6×6 2D 프레임 직접강성법으로 문형 라멘의 지점 반력, 횡변위(sway), 중앙 처짐, 부재별 모멘트/축력 분포, 최대 조합응력 및 항복 안전율을 산출하고 평형·에너지·메시 수렴 검증($< 10^{-9}$).",
        ],
        boundary_and_loads=[
            "Part 1A 경계조건: 좌단 $x=0$ 완전고정($w=0, \\theta=0$), 우단 $x=2.0\\,\\text{m}$ 단순 롤러 지지($w=0$).",
            "Part 1A 하중조건: 전 구간 등분포 하중 $q_0 = -12\\,\\text{kN/m}$ + 단차 위치 $x=1.0\\,\\text{m}$ 하향 집중하중 $P = -8\\,\\text{kN}$.",
            "Part 1B 경계조건: 좌·우 기둥 하단 $(0,0)$ 및 $(4.0,0)$ 완전고정($u_x = u_y = \\theta_z = 0$).",
            "Part 1B 하중조건: 좌상단 절점 $(0, 3.0)$ 수평 횡하중 $F_x = +15\\,\\text{kN}$, 거더 중앙 $(2.0, 3.0)$ 수직 집중하중 $F_y = -40\\,\\text{kN}$.",
        ],
        assumptions=[
            "선형 탄성, 등방성, 균질 재료 및 미소 변형/미소 회전 이론 적용.",
            "Part 1A는 세장비($L/h \\ge 25$)가 충분하므로 전단변형을 무시한 오일러-베르누이 보 이론을 적용하며, 단차부 국부 필렛 응력집중($K_t$)은 명목응력 산출 후 별도 한계 항목에 명시함.",
            "Part 1B는 강접합(rigid moment connection) 2D 프레임이며, 기하학적 P-Δ 2차 효과 및 면외 횡좌굴(LTB)은 선형 정해석 범위에서 제외함.",
        ],
        governing_equations_md=governing_md,
        verif=verifier.report,
        final_results_table=[
            ("1A 고정단 수직 반력 $R_A$", f"{cast['RA']*1e-3:.4f} kN", "상향 (+y), FEM 일치 (오차 < 1e-12)"),
            ("1A 고정단 모멘트 반력 $M_A$", f"{cast['MA']*1e-3:.4f} kN·m", "반시계 (+z, 고정단 부모멘트 $M(0) = -M_A$)"),
            ("1A 우측 롤러 반력 $R_B$", f"{cast['RB']*1e-3:.4f} kN", "Castigliano 기호해 vs FEM 완전 일치"),
            ("1A 최대 하향 처짐 $w_{\\max}$", f"{cast['w_min_signed']*1e3:.4f} mm (@ x={cast['x_wmax']:.4f} m)", f"L/|w_max| = {L_beam/cast['w_max_down']:.0f} (충분한 강성)"),
            ("1A 최대 굽힘 / von Mises 응력", f"{fem['sigma_b_max']*1e-6:.2f} / {fem['sigma_vm_max']*1e-6:.2f} MPa", f"@ x={fem['x_vm_peak']:.3f} m, 항복 안전율 SF = {fem['sf_vm']:.2f} (안전)"),
            ("1B 좌·우 지점 수평 반력 $R_{xL}, R_{xR}$", f"{frame_exact['Rx_L']*1e-3:+.3f} / {frame_exact['Rx_R']*1e-3:+.3f} kN", f"합력 = {(frame_exact['Rx_L']+frame_exact['Rx_R'])*1e-3:+.3f} kN = -Fx"),
            ("1B 좌·우 지점 수직 반력 $R_{yL}, R_{yR}$", f"{frame_exact['Ry_L']*1e-3:+.3f} / {frame_exact['Ry_R']*1e-3:+.3f} kN", f"합력 = {(frame_exact['Ry_L']+frame_exact['Ry_R'])*1e-3:+.3f} kN = -Fy"),
            ("1B 좌·우 지점 고정 모멘트 $M_{zL}, M_{zR}$", f"{frame_exact['Mz_L']*1e-3:+.3f} / {frame_exact['Mz_R']*1e-3:+.3f} kN·m", "전역 모멘트 평형 오차 < 1e-15"),
            ("1B 프레임 최대 횡변위 / 거더 중앙 처짐", f"{frame_exact['ux_top_L']*1e3:+.3f} mm / {frame_exact['uy_mid']*1e3:+.3f} mm", f"층간변위비 H/{H_frame/abs(frame_exact['ux_top_L']):.0f}, 거더 L/{Lf_frame/abs(frame_exact['uy_mid']):.0f}"),
            ("1B 프레임 최대 굽힘 / 조합(축+굽힘) 응력", f"{frame_exact['max_bending_stress']*1e-6:.2f} / {frame_exact['max_combined_stress']*1e-6:.2f} MPa", f"항복 안전율 SF = {frame_exact['sf_vm']:.2f} ({frame_exact['max_vm_member']})"),
        ],
        plot_files=[plot_beam_path, plot_frame_path],
        csv_files=[("Part 1A Stepped Beam SFD / BMD / Deflection / Stress Profile", csv_path)],
        intermediate_notes=intermediate_md,
        limitations=[
            "Part 1A 단차 위치($x = 1.0\\,\\text{m}$, $80\\,\\text{mm} \\to 55\\,\\text{mm}$)에는 기하학적 급변에 따른 국부 응력집중계수($K_t \\approx 1.4\\text{--}2.0$, 필렛 반경 의존)가 발생하므로, 실제 피로/정적 상세 설계 시 필렛 반경을 반영한 3D FEM 검증이 필요합니다.",
            "Part 1B 문형 라멘의 기둥 압축축력($N \\approx -24\\,\\text{kN}$)은 Euler 좌굴 임계하중 대비 매우 작으나, 횡하중이 커질 경우 P-Δ 기하 비선형성 및 접합부 패널존 변형을 추가로 검토해야 합니다.",
        ],
    )

    print(verifier.report.summary_text())
    print("\n--- Generated Outputs ---")
    print(f"  Beam plot : {plot_beam_path}")
    print(f"  Frame plot: {plot_frame_path}")
    print(f"  Beam CSV  : {csv_path}")
    print(f"  Report MD : {report_path}")

    # Hard assertions verifying every required criterion
    assert verifier.report.passed, "StaticVerifier reported one or more FAIL checks!"
    assert not verifier.report.warnings, f"Unexpected warnings: {verifier.report.warnings}"
    assert plot_beam_path.exists() and plot_beam_path.stat().st_size > 10_000
    assert plot_frame_path.exists() and plot_frame_path.stat().st_size > 10_000
    assert csv_path.exists() and csv_path.stat().st_size > 1_000
    assert report_path.exists() and report_path.stat().st_size > 1_000


if __name__ == "__main__":
    main()
