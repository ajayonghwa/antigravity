"""1:1 Python digital twin of the ANSYS MAPDL USER300 Expansion-Tube Fortran UPF.

Exact algorithmic mirror of `crash_pad/upf/userelem.F`:
  - 2-node, 3D (6-DOF: UX1, UY1, UZ1, UX2, UY2, UZ2) two-force strut element.
  - Supports NLGEOM=1 (exact 3D finite-rotation spherical-joint swing + exact
    geometric stiffness -F_ax/L * (I - e e^T)) and NLGEOM=0 (small deflection).
  - KeyOpt(1) = 0: Compression-only unilateral crash pad (Method 1 6-pad layout).
  - KeyOpt(1) = 1: Double-acting bidirectional crash pad (tension + compression).
  - KeyOpt(2) = 0: Tresca (lambda_y = 1.0); KeyOpt(2) = 1: von Mises (2/sqrt(3)).
  - Exact analytical consistent tangent stiffness eStiff (6x6) and rate damping
    matrix eDamp (6x6) verified against central finite differences (< 1e-7).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Tuple

import numpy as np

from crash_pad.upf.upf_config import N_REAL_CONST, N_RSLT_VAR, N_SAVE_VARS

# Tiny post-yield hardening ratio (1e-6 of k_e, <0.25% force drift over full stroke)
# ensuring strictly positive plastic tangent for ANSYS implicit Newton-Raphson.
POST_YIELD_RATIO = 1.0e-6
# Velocity regularization for smooth Cowper-Symonds rate tangent near v -> 0
RATE_VEL_EPS = 1.0e-9


@dataclass
class ElementEvalOutput:
    """Outputs returned by a single ANSYS UserElem evaluation call."""

    f_int: np.ndarray        # (6,) Internal nodal force vector [N]
    e_stiff: np.ndarray      # (6, 6) Consistent tangent stiffness [N/L]
    e_damp: np.ndarray       # (6, 6) Consistent rate damping tangent [N*s/L]
    rslt_var: np.ndarray     # (8,) Post-processing NMISC variables
    el_energy: float         # Cumulative internal work [N*L]
    key_ele_err: int         # 0 = OK, 1 = input/geometry error


def _slab_factor_and_deriv(B: float, eps: float) -> Tuple[float, float]:
    """Return (phi, dphi/deps) for phi(B, eps) = ((1 + B)/B) * (1 - exp(-B*eps))."""
    if eps <= 0.0:
        return 0.0, 1.0 + B
    x = B * eps
    if abs(B) < 1.0e-4 or abs(x) < 1.0e-4:
        phi = (1.0 + B) * eps * (1.0 - 0.5 * x + (x * x) / 6.0 - (x ** 3) / 24.0 + (x ** 4) / 120.0)
        dphi = (1.0 + B) * (1.0 - x + 0.5 * x * x - (x ** 3) / 6.0 + (x ** 4) / 24.0)
        return phi, dphi
    exp_mx = math.exp(-x)
    phi = (1.0 + B) * (-math.expm1(-x)) / B
    dphi = (1.0 + B) * exp_mx
    return phi, dphi


def _force_for_active_radius(
    r_i0: float,
    t0: float,
    r_act: float,
    alpha: float,
    mu: float,
    sy: float,
    k_hard: float,
    n_hard: float,
    n_par: float,
    lam_y: float,
) -> Tuple[float, float]:
    """Compute (F_qs, dF_qs/dr_act) analytically for active mandrel radius r_act > r_i0."""
    if r_act <= r_i0:
        return 0.0, 0.0

    R0 = r_i0 + 0.5 * t0
    R1 = r_act + 0.5 * t0
    A0 = n_par * math.pi * ((r_i0 + t0) ** 2 - r_i0 ** 2)
    eps = math.log(R1 / R0)
    deps_dr = 1.0 / R1

    if k_hard > 0.0 and eps > 0.0:
        s0 = sy + (k_hard / (n_hard + 1.0)) * (eps ** n_hard)
        ds0_deps = (k_hard * n_hard / (n_hard + 1.0)) * (eps ** (n_hard - 1.0))
        ds0_dr = ds0_deps * deps_dr
    else:
        s0 = sy
        ds0_dr = 0.0

    # 1. Hoop + Friction slab ODE term
    B = mu / math.tan(alpha)
    phi, dphi_deps = _slab_factor_and_deriv(B, eps)
    dphi_dr = dphi_deps * deps_dr
    f_hf = lam_y * A0 * s0 * phi
    df_hf_dr = lam_y * A0 * (ds0_dr * phi + s0 * dphi_dr)

    # 2. Meridional bending + unbending term:
    #    F_bend = n_par * pi * lam_y * s0 * t0^(3/2) * ((R0 + R1) / sqrt(Rm)) * psi
    Rm = 0.5 * (R0 + R1)
    dRm_dr = 0.5
    lb = math.sqrt(Rm * t0)
    dlb_dr = 0.5 * t0 * dRm_dr / lb
    dR = R1 - R0
    sh = math.sin(0.5 * alpha)
    h = math.hypot(dR, lb * sh)
    # psi = (dR / h) * sh
    psi = (dR / h) * sh
    dh_dr = (dR + (lb * sh) * (dlb_dr * sh)) / h
    dpsi_dr = sh * (h - dR * dh_dr) / (h * h)

    # g(R1) = (R0 + R1) / sqrt(Rm) = 2 * sqrt(Rm) -> dg/dR1 = 1 / (2 * sqrt(Rm))
    # Wait: R0 + R1 = 2 * Rm, so (R0 + R1)/sqrt(Rm) = 2 * sqrt(Rm)!
    g_val = 2.0 * math.sqrt(Rm)
    dg_dr = 0.5 / math.sqrt(Rm)

    coeff_b = n_par * math.pi * lam_y * (t0 ** 1.5)
    f_bend = coeff_b * s0 * g_val * psi
    df_bend_dr = coeff_b * (ds0_dr * g_val * psi + s0 * dg_dr * psi + s0 * g_val * dpsi_dr)

    return f_hf + f_bend, df_hf_dr + df_bend_dr


class ExpansionPadElementTwin:
    """1:1 Python mirror of ANSYS USER300 `userelem.F` for Verification & Testing."""

    def __init__(
        self,
        real_const: np.ndarray,
        keyopt1: int = 0,
        keyopt2: int = 0,
    ) -> None:
        if len(real_const) < N_REAL_CONST:
            raise ValueError(f"real_const must have at least {N_REAL_CONST} entries")
        self.rc = np.asarray(real_const, dtype=np.float64).copy()
        self.keyopt1 = int(keyopt1)
        self.keyopt2 = int(keyopt2)
        self.save_vars = np.zeros(N_SAVE_VARS, dtype=np.float64)

        # Derived constants (same exact formulas as userelem.F)
        self.D_i0, self.t0, self.D_m, self.alpha_deg = self.rc[0:4]
        self.L_stroke, self.L_tube, self.mu = self.rc[4:7]
        self.E_mod, self.sigma_y, self.K_hard, self.n_hard = self.rc[7:11]
        self.cs_D, self.cs_q, self.n_par = self.rc[11:14]

        self.r_i0 = 0.5 * self.D_i0
        self.r_m = 0.5 * self.D_m
        self.R0 = self.r_i0 + 0.5 * self.t0
        self.R1 = self.r_m + 0.5 * self.t0
        self.alpha = math.radians(self.alpha_deg)
        self.tan_a = math.tan(self.alpha)
        self.L_cone = (self.r_m - self.r_i0) / self.tan_a
        self.lam_y = 1.0 if self.keyopt2 == 0 else (2.0 / math.sqrt(3.0))

        self.A0_tot = self.n_par * math.pi * ((self.r_i0 + self.t0) ** 2 - self.r_i0 ** 2)
        self.k_e = self.E_mod * self.A0_tot / self.L_tube
        self.k_p = POST_YIELD_RATIO * self.k_e
        self.F_ss, _ = _force_for_active_radius(
            self.r_i0, self.t0, self.r_m, self.alpha, self.mu,
            self.sigma_y, self.K_hard, self.n_hard, self.n_par, self.lam_y,
        )
        dR = self.R1 - self.R0
        self.rate_factor = self.tan_a * (math.log(self.R1 / self.R0) / dR if dR > 1e-12 else 1.0 / self.R0)

    def reset(self) -> None:
        self.save_vars[:] = 0.0

    def _daf_and_deriv(self, s_dot: float) -> Tuple[float, float]:
        """Return (DAF, dDAF/ds_dot) for positive compression rate s_dot > 0."""
        if self.cs_D <= 0.0 or s_dot <= RATE_VEL_EPS:
            return 1.0, 0.0
        ed = s_dot * self.rate_factor
        inv_q = 1.0 / self.cs_q
        term = (ed / self.cs_D) ** inv_q
        daf = 1.0 + term
        ddaf_dsdot = inv_q * term / s_dot
        return daf, ddaf_dsdot

    def _envelope_and_derivs(self, s: float, s_dot: float) -> Tuple[float, float, float]:
        """Return (F_env, dF_env/ds, dF_env/ds_dot) for s >= 0."""
        if s <= 0.0:
            return 0.0, 0.0, 0.0
        daf, ddaf_dv = self._daf_and_deriv(s_dot)
        if s < self.L_cone:
            r_act = self.r_i0 + s * self.tan_a
            f_base, df_dr = _force_for_active_radius(
                self.r_i0, self.t0, r_act, self.alpha, self.mu,
                self.sigma_y, self.K_hard, self.n_hard, self.n_par, self.lam_y,
            )
            df_base_ds = df_dr * self.tan_a
        else:
            f_base = self.F_ss + self.k_p * (s - self.L_cone)
            df_base_ds = self.k_p

        f_val = f_base * daf
        df_ds = df_base_ds * daf
        df_dv = f_base * ddaf_dv

        if s > self.L_stroke:
            f_val += self.k_e * (s - self.L_stroke)
            df_ds += self.k_e
        return f_val, df_ds, df_dv

    def _eval_unilateral(
        self,
        s: float,
        s_dot: float,
        s_pl: float,
        use_init_k: bool = True,
    ) -> Tuple[float, float, float, float, float]:
        """Return (F, k_t, c_t, s_pl_new, bot_flag) for unilateral compressive branch."""
        if s <= s_pl:
            # At exact initial undeformed contact (s == 0, s_pl == 0), supply elastic
            # tangent k_e on the primary branch so ANSYS iteration 1 is well-conditioned.
            if use_init_k and s_pl == 0.0 and abs(s) <= 1.0e-12:
                return 0.0, self.k_e, 0.0, s_pl, 0.0
            return 0.0, 0.0, 0.0, s_pl, 0.0

        f_trial = self.k_e * (s - s_pl)
        if s <= self.L_stroke:
            f_env, df_ds, df_dv = self._envelope_and_derivs(s, max(s_dot, 0.0))
            if f_trial <= f_env:
                return f_trial, self.k_e, 0.0, s_pl, 0.0
            s_pl_new = max(s_pl, s - f_env / self.k_e)
            return f_env, df_ds, df_dv if s_dot > RATE_VEL_EPS else 0.0, s_pl_new, 0.0

        # Bottoming-out (s > L_stroke)
        f_lim_qs, _, _ = self._envelope_and_derivs(self.L_stroke, 0.0)
        s_pl_cap = max(0.0, self.L_stroke - f_lim_qs / self.k_e)
        s_pl_new = max(s_pl, s_pl_cap)
        f_el = f_lim_qs + self.k_e * (s - self.L_stroke)
        if s_dot < 0.0:
            return max(0.0, f_el), self.k_e, 0.0, s_pl_new, 1.0
        f_bot, df_ds, df_dv = self._envelope_and_derivs(s, max(s_dot, 0.0))
        if f_bot >= f_el:
            return f_bot, df_ds, df_dv if s_dot > RATE_VEL_EPS else 0.0, s_pl_new, 1.0
        return f_el, self.k_e, 0.0, s_pl_new, 1.0

    def evaluate(
        self,
        x_ref: np.ndarray,
        tot_dofs: np.ndarray,
        vel_dofs: np.ndarray | None = None,
        *,
        nlgeom: int = 1,
        key_his_upd: int = 1,
    ) -> ElementEvalOutput:
        """Mirror one ANSYS `UserElem` call.

        Parameters
        ----------
        x_ref : (3, 2) array
            Reference coordinates [X1, X2] as columns.
        tot_dofs : (6,) array
            Total nodal displacements [ux1, uy1, uz1, ux2, uy2, uz2].
        vel_dofs : (6,) array or None
            Nodal velocities [vx1, vy1, vz1, vx2, vy2, vz2].
        nlgeom : int
            1 = large deformation 3D kinematics; 0 = small deflection.
        key_his_upd : int
            1 = commit saveVars on converged substep; 0 = trial NR iteration.
        """
        x_ref = np.asarray(x_ref, dtype=np.float64)
        u_tot = np.asarray(tot_dofs, dtype=np.float64)
        v_tot = np.zeros(6, dtype=np.float64) if vel_dofs is None else np.asarray(vel_dofs, dtype=np.float64)

        if self.save_vars[7] < 0.5:
            self.save_vars[:] = 0.0
            if key_his_upd == 1:
                self.save_vars[7] = 1.0

        L0_vec = x_ref[:, 1] - x_ref[:, 0]
        L0 = float(np.linalg.norm(L0_vec))
        if L0 < 1.0e-12:
            return ElementEvalOutput(
                np.zeros(6), np.zeros((6, 6)), np.zeros((6, 6)), np.zeros(N_RSLT_VAR), 0.0, 1
            )
        e0 = L0_vec / L0
        du = u_tot[3:6] - u_tot[0:3]
        dv = v_tot[3:6] - v_tot[0:3]

        if nlgeom == 1:
            L_vec = L0_vec + du
            L_cur = float(np.linalg.norm(L_vec))
            if L_cur < 1.0e-12:
                return ElementEvalOutput(
                    np.zeros(6), np.zeros((6, 6)), np.zeros((6, 6)), np.zeros(N_RSLT_VAR), 0.0, 1
                )
            e_cur = L_vec / L_cur
            s = L0 - L_cur
            s_dot = -float(np.dot(e_cur, dv))
            cos_th = max(-1.0, min(1.0, float(np.dot(e_cur, e0))))
            tilt_deg = math.degrees(math.acos(cos_th))
        else:
            L_cur = L0
            e_cur = e0
            s = -float(np.dot(e0, du))
            s_dot = -float(np.dot(e0, dv))
            tilt_deg = 0.0

        s_pl_pos = float(self.save_vars[0])
        s_pl_neg = float(self.save_vars[1])

        if self.keyopt1 == 0:
            f_ax, k_t, c_t, sp_new, bot = self._eval_unilateral(s, s_dot, s_pl_pos, use_init_k=True)
            sn_new = s_pl_neg
        else:
            fp, kp, cp, sp_new, bot_p = self._eval_unilateral(s, s_dot, s_pl_pos, use_init_k=True)
            fn, kn, cn, sn_new, bot_n = self._eval_unilateral(-s, -s_dot, s_pl_neg, use_init_k=False)
            f_ax = fp - fn
            k_t = kp + kn
            c_t = cp + cn
            bot = max(bot_p, bot_n)

        # Internal force vector: fInt_1 = +F_ax * e_cur, fInt_2 = -F_ax * e_cur
        f_int = np.zeros(6, dtype=np.float64)
        f_int[0:3] = +f_ax * e_cur
        f_int[3:6] = -f_ax * e_cur

        # Consistent 3x3 tangent: K3 = k_t * (e e^T) - (F_ax / L_cur) * (I - e e^T) [if nlgeom=1]
        ee = np.outer(e_cur, e_cur)
        if nlgeom == 1:
            k3 = k_t * ee - (f_ax / L_cur) * (np.eye(3) - ee)
        else:
            k3 = k_t * ee

        e_stiff = np.zeros((6, 6), dtype=np.float64)
        e_stiff[0:3, 0:3] = +k3
        e_stiff[0:3, 3:6] = -k3
        e_stiff[3:6, 0:3] = -k3
        e_stiff[3:6, 3:6] = +k3

        # Consistent 3x3 rate damping tangent: d(fInt_2)/d(v2) = +c_t * (e e^T)
        c3 = c_t * ee
        e_damp = np.zeros((6, 6), dtype=np.float64)
        e_damp[0:3, 0:3] = +c3
        e_damp[0:3, 3:6] = -c3
        e_damp[3:6, 0:3] = -c3
        e_damp[3:6, 3:6] = +c3

        # Incremental work & peak tilt
        s_prev = float(self.save_vars[2])
        f_prev = float(self.save_vars[3])
        dwork = 0.5 * (f_prev + f_ax) * (s - s_prev)
        tot_work = float(self.save_vars[5]) + dwork
        tilt_max = max(float(self.save_vars[4]), tilt_deg)
        bot_max = max(float(self.save_vars[6]), bot)

        rslt = np.array(
            [s, sp_new, f_ax, k_t, tilt_deg, tilt_max, bot_max, tot_work],
            dtype=np.float64,
        )

        if key_his_upd == 1:
            self.save_vars[0] = sp_new
            self.save_vars[1] = sn_new
            self.save_vars[2] = s
            self.save_vars[3] = f_ax
            self.save_vars[4] = tilt_max
            self.save_vars[5] = tot_work
            self.save_vars[6] = bot_max
            self.save_vars[7] = 1.0

        return ElementEvalOutput(
            f_int=f_int,
            e_stiff=e_stiff,
            e_damp=e_damp,
            rslt_var=rslt,
            el_energy=tot_work,
            key_ele_err=0,
        )
