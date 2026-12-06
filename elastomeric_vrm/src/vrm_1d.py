"""Closed-form 1D Vaiana-Rosati Models (Symmetric S-hardening & Asymmetric/Leaf Tension-Compression).

References:
    - Vaiana, N., Sessa, S., Marmo, F., & Rosati, L. (2018). Nonlinear Dynamics, 93(3), 1647-1669.
    - Vaiana, N., Sessa, S., & Rosati, L. (2021). Mechanical Systems and Signal Processing, 146, 106984.
    - Vaiana, N., & Rosati, L. (2023). Mechanical Systems and Signal Processing, 182, 109539.

Exact Closed-Form Evolution (Semigroup / Step-Size Invariant, Signed Gap):
    Given converged state (u_prev, f_prev) and trial displacement u (du = u - u_prev):
      - Loading   (du > 0):
            f(u)  = c+(u) - [c+(u_prev) - f_prev] * exp(-alpha_p * du)
            kt(u) = dc+/du(u) + alpha_p * [c+(u) - f(u)]
      - Unloading (du < 0):
            f(u)  = c-(u) + [f_prev - c-(u_prev)] * exp(+alpha_m * du)
            kt(u) = dc-/du(u) + alpha_m * [f(u) - c-(u)]
      - Stationary (du == 0):
            f(u)  = f_prev
            kt(u) = 0.5 * (kt_load_limit + kt_unload_limit)  (positive SPD tangent)

Leaf-Shaped Vertical Extension (backward-compatible when eta_t = eta_c = 0):
    h(u) = h_base(u) + eta_t * phi_+(u) + eta_c * phi_+(-u)
    where phi_+(x) = x - (1 - exp(-gamma_p * x)) / gamma_p for x > 0 (0 for x <= 0)
    is a C^1 smooth non-negative ramp enabling narrow residual width near u = 0
    combined with wider leaf-shaped hysteresis at larger tension/compression strains.
"""

from __future__ import annotations

import math
from typing import Tuple

import numpy as np

from elastomeric_vrm.config import (
    EXP_ARG_CAP,
    MIN_TANGENT_REL,
    VerticalAsymmetricParams,
)


def _sigmoid(x: float) -> float:
    """Overflow-safe logistic sigmoid 1 / (1 + exp(-x))."""
    if x >= 0.0:
        z = math.exp(-min(x, 700.0))
        return 1.0 / (1.0 + z)
    z = math.exp(max(x, -700.0))
    return z / (1.0 + z)


def _softplus(x: float) -> float:
    """Overflow-safe softplus ln(1 + exp(x))."""
    if x > 35.0:
        return x
    if x < -35.0:
        return math.exp(max(x, -700.0))
    return math.log1p(math.exp(x))


def _smooth_pos_ramp(x: float, gamma_p: float) -> Tuple[float, float]:
    """C^1 smooth non-negative ramp approximating max(x, 0).

    phi(0) = 0, dphi(0) = 0, phi(x) >= 0 and dphi(x) in [0, 1) for all x in R.
    """
    if x <= 0.0:
        return 0.0, 0.0
    gx = min(gamma_p * x, 700.0)
    em = math.exp(-gx)
    return x - (1.0 - em) / gamma_p, 1.0 - em


def _safe_sinh_hardening(u: float, beta1: float, beta2: float) -> Tuple[float, float]:
    """C1-smooth symmetric exponential hardening 2*beta1*sinh(beta2*u) with overflow guard."""
    if beta1 == 0.0 or beta2 == 0.0:
        return 0.0, 0.0

    x = beta2 * u
    ax = abs(x)
    if ax <= EXP_ARG_CAP:
        ep = math.exp(x)
        em = 1.0 / ep
        f = beta1 * (ep - em)
        df = beta1 * beta2 * (ep + em)
        return f, df

    sgn = 1.0 if x > 0.0 else -1.0
    ec = math.exp(EXP_ARG_CAP)
    emc = 1.0 / ec
    f_cap = sgn * beta1 * (ec - emc)
    df_cap = beta1 * beta2 * (ec + emc)
    u_cap = sgn * (EXP_ARG_CAP / beta2)
    return f_cap + df_cap * (u - u_cap), df_cap


def _safe_onesided_exp_hardening(
    u_pos: float, beta1: float, beta2: float
) -> Tuple[float, float]:
    """C1-smooth one-sided hardening beta1 * (exp(beta2*u_pos) - 1 - beta2*u_pos) for u_pos >= 0."""
    if u_pos <= 0.0 or beta1 == 0.0 or beta2 == 0.0:
        return 0.0, 0.0

    x = beta2 * u_pos
    if x <= EXP_ARG_CAP:
        ex = math.exp(x)
        val = beta1 * (ex - 1.0 - x)
        dval = beta1 * beta2 * (ex - 1.0)
        return val, dval

    ec = math.exp(EXP_ARG_CAP)
    val_cap = beta1 * (ec - 1.0 - EXP_ARG_CAP)
    dval_cap = beta1 * beta2 * (ec - 1.0)
    u_cap = EXP_ARG_CAP / beta2
    return val_cap + dval_cap * (u_pos - u_cap), dval_cap


# =============================================================================
# 1. Symmetric 1D VRM (building block for horizontal 2D MSEM radial springs)
# =============================================================================


def symmetric_vrm_bounds(
    u: float,
    k_b: float,
    f_0: float,
    beta1: float = 0.0,
    beta2: float = 0.0,
) -> Tuple[float, float, float, float]:
    """Evaluate upper/lower bounding curves c+(u), c-(u) and their derivatives."""
    f_h, df_h = _safe_sinh_hardening(u, beta1, beta2)
    f_mid = k_b * u + f_h
    df_mid = k_b + df_h
    return f_mid + f_0, f_mid - f_0, df_mid, df_mid


def symmetric_vrm_step(
    u_trial: float,
    u_prev: float,
    f_prev: float,
    k_b: float,
    f_0: float,
    alpha: float,
    beta1: float = 0.0,
    beta2: float = 0.0,
) -> Tuple[float, float]:
    """Exact closed-form trial update for a single symmetric 1D VRM spring (signed gap)."""
    du = u_trial - u_prev
    cp_tr, cm_tr, dcp_tr, dcm_tr = symmetric_vrm_bounds(u_trial, k_b, f_0, beta1, beta2)
    min_kt = MIN_TANGENT_REL * max(k_b, 1.0)

    if du > 0.0:
        cp_pr, _, _, _ = symmetric_vrm_bounds(u_prev, k_b, f_0, beta1, beta2)
        decay = math.exp(-min(alpha * du, 700.0))
        gap = cp_pr - f_prev
        f_tr = cp_tr - gap * decay
        kt_tr = dcp_tr + alpha * (cp_tr - f_tr)
    elif du < 0.0:
        _, cm_pr, _, _ = symmetric_vrm_bounds(u_prev, k_b, f_0, beta1, beta2)
        decay = math.exp(-min(alpha * (-du), 700.0))
        gap = f_prev - cm_pr
        f_tr = cm_tr + gap * decay
        kt_tr = dcm_tr + alpha * (f_tr - cm_tr)
    else:
        f_tr = f_prev
        kt_p = dcp_tr + alpha * max(cp_tr - f_prev, 0.0)
        kt_m = dcm_tr + alpha * max(f_prev - cm_tr, 0.0)
        kt_tr = 0.5 * (kt_p + kt_m)

    return f_tr, max(kt_tr, min_kt)


def symmetric_vrm_history(
    u_hist: np.ndarray,
    k_b: float,
    f_0: float,
    alpha: float,
    beta1: float = 0.0,
    beta2: float = 0.0,
    u0: float = 0.0,
    f0_init: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Evaluate a displacement history on the symmetric 1D VRM."""
    u_arr = np.asarray(u_hist, dtype=np.float64)
    n = u_arr.shape[0]
    f_out = np.empty(n, dtype=np.float64)
    kt_out = np.empty(n, dtype=np.float64)
    u_p = float(u0)
    f_p = float(f0_init)
    for i in range(n):
        u_t = float(u_arr[i])
        f_t, kt_t = symmetric_vrm_step(u_t, u_p, f_p, k_b, f_0, alpha, beta1, beta2)
        f_out[i] = f_t
        kt_out[i] = kt_t
        u_p = u_t
        f_p = f_t
    return f_out, kt_out


# =============================================================================
# 2. Asymmetric / Leaf-Shaped 1D VRM (for vertical Z axis)
# =============================================================================


def asymmetric_vrm_bounds(
    u: float, params: VerticalAsymmetricParams
) -> Tuple[float, float, float, float]:
    """Evaluate asymmetric/leaf upper & lower bounding curves c+(u), c-(u) and exact derivatives.

    Skeleton curve (exact f_mid(0) = 0, C^1 smooth everywhere):
        f_mid(u) = kv_bc * u
                   + ((kv_bt - kv_bc) / gamma_s) * [softplus(gamma_s*(u - u_s)) - softplus(-gamma_s*u_s)]
                   + f_hard_t(max(u, 0)) - f_hard_c(max(-u, 0))

    Half-width (reduces to constant h_base when eta_t = eta_c = 0):
        h(u) = h_base(u) + eta_t * phi_+(u) + eta_c * phi_+(-u)
    """
    z = params.gamma_s * (u - params.u_s)
    z0 = -params.gamma_s * params.u_s
    sig = _sigmoid(z)

    f_lin = params.kv_bc * u + (
        (params.kv_bt - params.kv_bc) / params.gamma_s
    ) * (_softplus(z) - _softplus(z0))
    df_lin = params.kv_bc + (params.kv_bt - params.kv_bc) * sig

    if u >= 0.0:
        f_hard, df_hard = _safe_onesided_exp_hardening(u, params.beta1_vt, params.beta2_vt)
    else:
        f_hc, df_hc = _safe_onesided_exp_hardening(-u, params.beta1_vc, params.beta2_vc)
        f_hard = -f_hc
        df_hard = df_hc

    f_mid = f_lin + f_hard
    df_mid = df_lin + df_hard

    h_base = params.fv_0c + (params.fv_0t - params.fv_0c) * sig
    dh_base = (params.fv_0t - params.fv_0c) * params.gamma_s * sig * (1.0 - sig)

    if params.eta_t > 0.0 or params.eta_c > 0.0:
        gamma_p = max(params.gamma_s, 0.5)
        if u >= 0.0:
            phi_t, dphi_t = _smooth_pos_ramp(u, gamma_p)
            h_leaf = params.eta_t * phi_t
            dh_leaf = params.eta_t * dphi_t
        else:
            phi_c, dphi_c = _smooth_pos_ramp(-u, gamma_p)
            h_leaf = params.eta_c * phi_c
            dh_leaf = -params.eta_c * dphi_c
    else:
        h_leaf = 0.0
        dh_leaf = 0.0

    h = h_base + h_leaf
    dh = dh_base + dh_leaf

    cp = f_mid + h
    cm = f_mid - h
    dcp = df_mid + dh
    dcm = df_mid - dh
    return cp, cm, dcp, dcm


def asymmetric_vrm_step(
    u_trial: float,
    u_prev: float,
    f_prev: float,
    params: VerticalAsymmetricParams,
) -> Tuple[float, float]:
    """Exact closed-form trial update for vertical asymmetric/leaf 1D VRM (signed gap)."""
    du = u_trial - u_prev
    cp_tr, cm_tr, dcp_tr, dcm_tr = asymmetric_vrm_bounds(u_trial, params)
    min_kt = MIN_TANGENT_REL * max(params.kv_bt, params.kv_bc, 1.0)

    if du > 0.0:
        cp_pr, _, _, _ = asymmetric_vrm_bounds(u_prev, params)
        decay = math.exp(-min(params.alpha_vp * du, 700.0))
        gap = cp_pr - f_prev
        f_tr = cp_tr - gap * decay
        kt_tr = dcp_tr + params.alpha_vp * (cp_tr - f_tr)
    elif du < 0.0:
        _, cm_pr, _, _ = asymmetric_vrm_bounds(u_prev, params)
        decay = math.exp(-min(params.alpha_vm * (-du), 700.0))
        gap = f_prev - cm_pr
        f_tr = cm_tr + gap * decay
        kt_tr = dcm_tr + params.alpha_vm * (f_tr - cm_tr)
    else:
        f_tr = f_prev
        kt_p = dcp_tr + params.alpha_vp * max(cp_tr - f_prev, 0.0)
        kt_m = dcm_tr + params.alpha_vm * max(f_prev - cm_tr, 0.0)
        kt_tr = 0.5 * (kt_p + kt_m)

    return f_tr, max(kt_tr, min_kt)


def asymmetric_vrm_history(
    u_hist: np.ndarray,
    params: VerticalAsymmetricParams,
    u0: float | None = None,
    f0_init: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Evaluate a displacement history on the vertical asymmetric/leaf 1D VRM."""
    u_arr = np.asarray(u_hist, dtype=np.float64)
    n = u_arr.shape[0]
    f_out = np.empty(n, dtype=np.float64)
    kt_out = np.empty(n, dtype=np.float64)
    u_p = float(u_arr[0]) if u0 is None else float(u0)
    f_p = float(f0_init)
    for i in range(n):
        u_t = float(u_arr[i])
        f_t, kt_t = asymmetric_vrm_step(u_t, u_p, f_p, params)
        f_out[i] = f_t
        kt_out[i] = kt_t
        u_p = u_t
        f_p = f_t
    return f_out, kt_out
