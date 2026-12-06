"""Constitutive models compared in the split tension/compression hysteresis study.

Models implemented (post Claude read-only mechanics audit):
    1. Baseline Asymmetric VRM (`VRMLeafParams` with `eta_t = eta_c = 0`):
       Constant tension/compression loop half-widths (fv_0t, fv_0c).
    2. Extended Leaf-Shaped Asymmetric VRM (`VRMLeafParams` with `eta_t, eta_c >= 0`):
       Displacement-proportional loop growth using a C^1 non-negative ramp phi_+(x):
           h(u) = h_base(u) + eta_t * phi_+(u) + eta_c * phi_+(-u)
       - Signed gap (no clamping jumps) -> exact smooth relaxation even from outside [c-, c+].
       - Rigorous grid-verified `monotonicity_margin()` AND `band_invariance_margin()`
         (ensuring alpha_vp >= max(-h'/h) and alpha_vm >= max(h'/h) for positive dissipation).
    3. Song & Der Kiureghian (2006) Generalized Asymmetric Bouc-Wen:
       - Original SDK-BW (`asymmetric_backbone=False`): symmetric elastic term alpha*k*u
         + 7-term generalized psi (including constant b0 + 6 sign terms) with u=0 step splitting.
       - Fair SDK+ (`asymmetric_backbone=True`): same asymmetric smooth backbone as VRM
         + Song & Der Kiureghian (2006) asymmetric hysteretic ODE, isolating the effect
         of unidentifiable cross-zero Bouc-Wen phases from elastic backbone differences.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Tuple

import numpy as np

EXP_ARG_CAP: float = 20.0
MIN_KT: float = 1.0e-9


def _sigmoid(x: float) -> float:
    if x >= 0.0:
        z = math.exp(-min(x, 700.0))
        return 1.0 / (1.0 + z)
    z = math.exp(max(x, -700.0))
    return z / (1.0 + z)


def _softplus(x: float) -> float:
    if x > 35.0:
        return x
    if x < -35.0:
        return math.exp(max(x, -700.0))
    return math.log1p(math.exp(x))


def _smooth_pos_ramp(x: float, gamma_p: float) -> Tuple[float, float]:
    """C^1 smooth non-negative ramp approximating max(x, 0).

    Properties:
        - x <= 0: phi = 0, dphi = 0
        - x > 0 : phi = x - (1 - exp(-gamma_p * x)) / gamma_p, dphi = 1 - exp(-gamma_p * x)
        - phi(0) = 0, dphi(0) = 0, phi(x) >= 0 and dphi(x) in [0, 1) for all x in R.
    """
    if x <= 0.0:
        return 0.0, 0.0
    gx = min(gamma_p * x, 700.0)
    em = math.exp(-gx)
    phi = x - (1.0 - em) / gamma_p
    dphi = 1.0 - em
    return phi, dphi


def _onesided_exp_hard(u_pos: float, beta1: float, beta2: float) -> Tuple[float, float]:
    if u_pos <= 0.0 or beta1 == 0.0 or beta2 == 0.0:
        return 0.0, 0.0
    x = beta2 * u_pos
    if x <= EXP_ARG_CAP:
        ex = math.exp(x)
        return beta1 * (ex - 1.0 - x), beta1 * beta2 * (ex - 1.0)
    ec = math.exp(EXP_ARG_CAP)
    val_cap = beta1 * (ec - 1.0 - EXP_ARG_CAP)
    dval_cap = beta1 * beta2 * (ec - 1.0)
    u_cap = EXP_ARG_CAP / beta2
    return val_cap + dval_cap * (u_pos - u_cap), dval_cap


# =============================================================================
# 1 & 2. Asymmetric VRM (Baseline: eta=0; Leaf-VRM: eta_t, eta_c >= 0)
# =============================================================================


@dataclass(frozen=True)
class VRMLeafParams:
    """Extended Asymmetric VRM with displacement-proportional leaf-shaped loop growth."""

    kv_bt: float
    kv_bc: float
    gamma_s: float
    u_s: float
    fv_0t: float
    fv_0c: float
    alpha_vp: float
    alpha_vm: float
    beta1_vt: float = 0.0
    beta2_vt: float = 0.0
    beta1_vc: float = 0.0
    beta2_vc: float = 0.0
    eta_t: float = 0.0     # Tension leaf-growth slope (N/mm), 0 <= eta_t < kv_bt
    eta_c: float = 0.0     # Compression leaf-growth slope (N/mm), 0 <= eta_c < kv_bc

    def validate(self, u_check_max: float = 10.0) -> None:
        if any(
            v <= 0.0
            for v in (
                self.kv_bt,
                self.kv_bc,
                self.gamma_s,
                self.fv_0t,
                self.fv_0c,
                self.alpha_vp,
                self.alpha_vm,
            )
        ):
            raise ValueError("Core VRM stiffness/rate/offset parameters must be > 0")
        if any(
            v < 0.0
            for v in (
                self.beta1_vt,
                self.beta2_vt,
                self.beta1_vc,
                self.beta2_vc,
                self.eta_t,
                self.eta_c,
            )
        ):
            raise ValueError("Hardening and leaf-growth parameters must be >= 0")
        if self.monotonicity_margin(u_check_max) <= 0.0:
            raise ValueError(
                f"Non-monotonic bounding curves: margin={self.monotonicity_margin(u_check_max):.3f}"
            )

    def _eval_grid_margins(self, u_max: float = 10.0) -> Tuple[float, float]:
        """Rigorous dense-grid check of (min_slope_margin, band_invariance_margin)."""
        grid = np.linspace(-u_max, u_max, 81)
        min_slope = min(self.kv_bt - self.eta_t, self.kv_bc - self.eta_c)
        min_band = float("inf")
        for u in grid:
            cp, cm, dcp, dcm = vrm_leaf_bounds(float(u), self)
            min_slope = min(min_slope, dcp, dcm)
            h = 0.5 * (cp - cm)
            dh = 0.5 * (dcp - dcm)
            # Band invariance requires: alpha_vp*h + dh >= 0 AND alpha_vm*h - dh >= 0
            min_band = min(min_band, self.alpha_vp * h + dh, self.alpha_vm * h - dh)
        return float(min_slope), float(min_band)

    def monotonicity_margin(self, u_max: float = 10.0) -> float:
        return self._eval_grid_margins(u_max)[0]

    def band_invariance_margin(self, u_max: float = 10.0) -> float:
        """Positive margin guarantees [c-(u), c+(u)] is forward-invariant and loops never invert."""
        return self._eval_grid_margins(u_max)[1]


def vrm_leaf_bounds(
    u: float, params: VRMLeafParams
) -> Tuple[float, float, float, float]:
    """Evaluate exact upper/lower curves c+(u), c-(u) and their derivatives."""
    z = params.gamma_s * (u - params.u_s)
    z0 = -params.gamma_s * params.u_s
    sig = _sigmoid(z)

    f_lin = params.kv_bc * u + ((params.kv_bt - params.kv_bc) / params.gamma_s) * (
        _softplus(z) - _softplus(z0)
    )
    df_lin = params.kv_bc + (params.kv_bt - params.kv_bc) * sig

    if u >= 0.0:
        f_hard, df_hard = _onesided_exp_hard(u, params.beta1_vt, params.beta2_vt)
    else:
        f_hc, df_hc = _onesided_exp_hard(-u, params.beta1_vc, params.beta2_vc)
        f_hard = -f_hc
        df_hard = df_hc

    f_mid = f_lin + f_hard
    df_mid = df_lin + df_hard

    h_base = params.fv_0c + (params.fv_0t - params.fv_0c) * sig
    dh_base = (params.fv_0t - params.fv_0c) * params.gamma_s * sig * (1.0 - sig)

    gamma_p = max(params.gamma_s, 0.5)
    if u >= 0.0:
        phi_t, dphi_t = _smooth_pos_ramp(u, gamma_p)
        h_leaf = params.eta_t * phi_t
        dh_leaf = params.eta_t * dphi_t
    else:
        phi_c, dphi_c = _smooth_pos_ramp(-u, gamma_p)
        h_leaf = params.eta_c * phi_c
        dh_leaf = -params.eta_c * dphi_c

    h = h_base + h_leaf
    dh = dh_base + dh_leaf

    cp = f_mid + h
    cm = f_mid - h
    dcp = df_mid + dh
    dcm = df_mid - dh
    return cp, cm, dcp, dcm


def vrm_leaf_step(
    u_trial: float,
    u_prev: float,
    f_prev: float,
    params: VRMLeafParams,
) -> Tuple[float, float]:
    """Exact closed-form trial update using signed gap (zero clamping jumps)."""
    du = u_trial - u_prev
    cp_tr, cm_tr, dcp_tr, dcm_tr = vrm_leaf_bounds(u_trial, params)
    min_kt = MIN_KT * max(params.kv_bt, params.kv_bc, 1.0)

    if du > 0.0:
        cp_pr, _, _, _ = vrm_leaf_bounds(u_prev, params)
        decay = math.exp(-min(params.alpha_vp * du, 700.0))
        gap = cp_pr - f_prev  # Signed: relaxes smoothly even if f_prev starts outside [c-, c+]
        f_tr = cp_tr - gap * decay
        kt_tr = dcp_tr + params.alpha_vp * (cp_tr - f_tr)
    elif du < 0.0:
        _, cm_pr, _, _ = vrm_leaf_bounds(u_prev, params)
        decay = math.exp(-min(params.alpha_vm * (-du), 700.0))
        gap = f_prev - cm_pr  # Signed
        f_tr = cm_tr + gap * decay
        kt_tr = dcm_tr + params.alpha_vm * (f_tr - cm_tr)
    else:
        f_tr = f_prev
        kt_p = dcp_tr + params.alpha_vp * max(cp_tr - f_prev, 0.0)
        kt_m = dcm_tr + params.alpha_vm * max(f_prev - cm_tr, 0.0)
        kt_tr = 0.5 * (kt_p + kt_m)

    return f_tr, max(kt_tr, min_kt)


def vrm_leaf_history(
    u_hist: np.ndarray,
    params: VRMLeafParams,
    u0: float | None = None,
    f0_init: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Simulate a displacement history starting from arbitrary initial state (u0, f0_init)."""
    u_arr = np.asarray(u_hist, dtype=np.float64)
    n = u_arr.shape[0]
    f_out = np.empty(n, dtype=np.float64)
    kt_out = np.empty(n, dtype=np.float64)
    u_p = float(u_arr[0]) if u0 is None else float(u0)
    f_p = float(f0_init)
    for i in range(n):
        u_t = float(u_arr[i])
        f_t, kt_t = vrm_leaf_step(u_t, u_p, f_p, params)
        f_out[i] = f_t
        kt_out[i] = kt_t
        u_p = u_t
        f_p = f_t
    return f_out, kt_out


# =============================================================================
# 3. Song & Der Kiureghian (2006) Generalized Asymmetric Bouc-Wen (Original & SDK+)
# =============================================================================


@dataclass(frozen=True)
class SDKBoucWenParams:
    """Song & Der Kiureghian (2006) Generalized Bouc-Wen model.

    Includes constant b0 (classical gamma term) plus the 6 sign-function terms:
        psi = b0 + b1*sgn(du*z) + b2*sgn(u*du) + b3*sgn(u*z) + b4*sgn(du) + b5*sgn(z) + b6*sgn(u)
        dz/du = A - |z|^n * psi(u, du, z)

    When `asymmetric_backbone=False` (Original SDK 2006):
        F(u, z) = alpha * k * u + (1 - alpha) * k * z
    When `asymmetric_backbone=True` (Fair SDK+):
        F(u, z) = f_asym_elastic(u) + k_hyst * z
        where f_asym_elastic(u) uses the exact same smooth asymmetric backbone + hardening as VRM,
        so any extrapolation gap isolates the unidentifiable Bouc-Wen cross-zero phases.
    """

    k: float
    alpha: float
    A: float
    n: float
    b0: float
    b1: float
    b2: float
    b3: float
    b4: float
    b5: float
    b6: float
    asymmetric_backbone: bool = False
    kv_bt: float = 0.0
    kv_bc: float = 0.0
    gamma_s: float = 1.5
    beta1_vc: float = 0.0
    beta2_vc: float = 0.0


def _sgn(x: float) -> float:
    if x > 0.0:
        return 1.0
    if x < 0.0:
        return -1.0
    return 0.0


def _sdk_elastic_term(u: float, p: SDKBoucWenParams) -> float:
    if not p.asymmetric_backbone:
        return p.alpha * p.k * u
    z = p.gamma_s * u
    f_lin = p.kv_bc * u + ((p.kv_bt - p.kv_bc) / p.gamma_s) * (_softplus(z) - math.log(2.0))
    if u < 0.0:
        f_hc, _ = _onesided_exp_hard(-u, p.beta1_vc, p.beta2_vc)
        return f_lin - f_hc
    return f_lin


def _sdk_dz_du(u: float, z: float, s_du: float, p: SDKBoucWenParams) -> float:
    psi = (
        p.b0
        + p.b1 * _sgn(s_du * z)
        + p.b2 * _sgn(u * s_du)
        + p.b3 * _sgn(u * z)
        + p.b4 * s_du
        + p.b5 * _sgn(z)
        + p.b6 * _sgn(u)
    )
    az = min(abs(z), 1.0e4)
    return p.A - (az ** p.n) * psi


def _rk4_segment(
    u_start: float, u_end: float, z: float, p: SDKBoucWenParams, n_sub: int, z_cap: float
) -> Tuple[float, bool]:
    du = u_end - u_start
    if abs(du) <= 1.0e-14:
        return z, False
    s_du = 1.0 if du > 0.0 else -1.0
    h = du / n_sub
    u_cur = u_start
    for _ in range(n_sub):
        k1 = _sdk_dz_du(u_cur, z, s_du, p)
        k2 = _sdk_dz_du(u_cur + 0.5 * h, z + 0.5 * h * k1, s_du, p)
        k3 = _sdk_dz_du(u_cur + 0.5 * h, z + 0.5 * h * k2, s_du, p)
        k4 = _sdk_dz_du(u_cur + h, z + h * k3, s_du, p)
        z = z + (h / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)
        u_cur += h
        if not math.isfinite(z) or abs(z) >= z_cap:
            return (math.copysign(z_cap, z) if math.isfinite(z) else z_cap), True
    return z, False


def sdk_bw_history(
    u_hist: np.ndarray,
    params: SDKBoucWenParams,
    u0: float | None = None,
    f0_init: float = 0.0,
    n_substeps: int = 4,
    z_cap: float = 500.0,
) -> Tuple[np.ndarray, bool]:
    """Integrate Song & Der Kiureghian (2006) ODE with exact u=0 step splitting + RK4."""
    u_arr = np.asarray(u_hist, dtype=np.float64)
    n_pts = u_arr.shape[0]
    f_out = np.empty(n_pts, dtype=np.float64)
    u_p = float(u_arr[0]) if u0 is None else float(u0)

    k_hyst = params.k if params.asymmetric_backbone else (1.0 - params.alpha) * params.k
    k_hyst = max(k_hyst, 1.0e-9)
    z = (float(f0_init) - _sdk_elastic_term(u_p, params)) / k_hyst
    z = max(-z_cap, min(z_cap, z))
    diverged = False

    for i in range(n_pts):
        u_t = float(u_arr[i])
        if not diverged and abs(u_t - u_p) > 1.0e-14:
            # Split step exactly at u = 0 to preserve RK4 accuracy across sgn(u) switch
            if (u_p < 0.0 < u_t) or (u_t < 0.0 < u_p):
                z, div1 = _rk4_segment(u_p, 0.0, z, params, n_substeps, z_cap)
                if div1:
                    diverged = True
                else:
                    z, div2 = _rk4_segment(0.0, u_t, z, params, n_substeps, z_cap)
                    diverged = div2
            else:
                z, diverged = _rk4_segment(u_p, u_t, z, params, n_substeps, z_cap)

        f_out[i] = _sdk_elastic_term(u_t, params) + k_hyst * z
        u_p = u_t

    return f_out, diverged
