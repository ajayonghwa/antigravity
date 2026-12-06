"""Multi-Experiment Joint Fitter for Split Tension-Only + Compression-Only Cyclic Tests.

Supports:
    - Baseline Asymmetric VRM (`allow_leaf=False`)
    - Extended Leaf-Shaped Asymmetric VRM (`allow_leaf=True`)
    - Song & Der Kiureghian (2006) Generalized Asymmetric Bouc-Wen (`fit_split_sdk_bw`)

Key Research Feature:
    - Each experiment (tension-only CSV, compression-only CSV) is initialized directly at
      its ACTUAL recorded starting point (u_exp[0], f_exp[0]) — NO manual zero-shifting!
    - Switchable `loss_mode`:
        * "all"        : minimize residuals across all cycles (1..N)
        * "stabilized" : simulate from (u[0], f[0]) across all cycles (letting fading memory
                         wash out pause-dependent initial residual force), and evaluate loss
                         strictly on the stabilized cycles (2..N).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Tuple

import numpy as np
from scipy.optimize import differential_evolution, least_squares

from elastomeric_split_research.models import (
    SDKBoucWenParams,
    VRMLeafParams,
    sdk_bw_history,
    vrm_leaf_history,
)


@dataclass(frozen=True)
class CurveMetrics:
    nrmse_pct: float
    r2: float
    energy_exp: float
    energy_pred: float
    energy_err_pct: float
    peak_err_pct: float
    diverged: bool = False


def evaluate_curve_metrics(
    u: np.ndarray,
    f_exp: np.ndarray,
    f_pred: np.ndarray,
    start_idx: int = 0,
    diverged: bool = False,
) -> CurveMetrics:
    us = u[start_idx:]
    fe = f_exp[start_idx:]
    fp = f_pred[start_idx:]
    if diverged or not np.all(np.isfinite(fp)):
        return CurveMetrics(
            nrmse_pct=999.0,
            r2=-999.0,
            energy_exp=float(np.trapezoid(fe, us)),
            energy_pred=float("nan"),
            energy_err_pct=999.0,
            peak_err_pct=999.0,
            diverged=True,
        )
    err = fp - fe
    rmse = float(np.sqrt(np.mean(err * err)))
    f_rng = max(float(np.max(fe) - np.min(fe)), 1.0e-9)
    nrmse = 100.0 * rmse / f_rng
    ss_res = float(np.sum(err * err))
    ss_tot = float(np.sum((fe - np.mean(fe)) ** 2))
    r2 = 1.0 - ss_res / max(ss_tot, 1.0e-9)

    e_exp = float(np.trapezoid(fe, us))
    e_pred = float(np.trapezoid(fp, us))
    e_err = 100.0 * abs(e_pred - e_exp) / max(abs(e_exp), 1.0e-9)

    pk_exp = max(abs(float(np.max(fe))), abs(float(np.min(fe))))
    pk_pred = max(abs(float(np.max(fp))), abs(float(np.min(fp))))
    pk_err = 100.0 * abs(pk_pred - pk_exp) / max(pk_exp, 1.0e-9)

    return CurveMetrics(
        nrmse_pct=nrmse,
        r2=r2,
        energy_exp=e_exp,
        energy_pred=e_pred,
        energy_err_pct=e_err,
        peak_err_pct=pk_err,
        diverged=False,
    )


def fit_split_vrm(
    u_tens: np.ndarray,
    f_tens: np.ndarray,
    u_comp: np.ndarray,
    f_comp: np.ndarray,
    allow_leaf: bool = True,
    loss_mode: str = "stabilized",
    skip_first_pts: int = 80,
    maxiter_de: int = 80,
    popsize_de: int = 12,
    seed: int = 42,
) -> VRMLeafParams:
    """Jointly fit Baseline VRM (`allow_leaf=False`) or Leaf-VRM (`allow_leaf=True`) to split CSVs."""
    ut = np.asarray(u_tens, dtype=np.float64)
    ft = np.asarray(f_tens, dtype=np.float64)
    uc = np.asarray(u_comp, dtype=np.float64)
    fc = np.asarray(f_comp, dtype=np.float64)

    u_t_max = max(float(np.max(ut)), 1.0e-3)
    u_c_max = max(float(-np.min(uc)), 1.0e-3)
    u_scale = max(u_t_max, u_c_max)

    f_t_max = max(float(np.max(np.abs(ft))), 1.0e-3)
    f_c_max = max(float(np.max(np.abs(fc))), 1.0e-3)

    kt_est = f_t_max / u_t_max
    kc_est = f_c_max / u_c_max

    sl = slice(skip_first_pts, None) if loss_mode == "stabilized" else slice(None)

    # Parameter vector:
    #   [0] log(kv_bt), [1] log(kv_bc), [2] log(gamma_s), [3] u_s,
    #   [4] log(fv_0t), [5] log(fv_0c), [6] log(alpha_vp), [7] log(alpha_vm),
    #   [8] log(beta1_vt), [9] log(beta2_vt), [10] log(beta1_vc), [11] log(beta2_vc)
    #   (+ [12] eta_t_ratio in [0, 0.75], [13] eta_c_ratio in [0, 0.75] if allow_leaf)
    lb = [
        math.log(0.15 * kt_est),
        math.log(0.15 * kc_est),
        math.log(0.25 / u_scale),
        -0.25 * u_c_max,
        math.log(0.005 * f_t_max),
        math.log(0.005 * f_c_max),
        math.log(0.10 / u_scale),
        math.log(0.10 / u_scale),
        math.log(1.0e-5 * f_t_max),
        math.log(0.05 / u_t_max),
        math.log(1.0e-5 * f_c_max),
        math.log(0.05 / u_c_max),
    ]
    ub = [
        math.log(3.5 * kt_est),
        math.log(3.5 * kc_est),
        math.log(20.0 / u_scale),
        0.25 * u_t_max,
        math.log(0.60 * f_t_max),
        math.log(0.60 * f_c_max),
        math.log(40.0 / u_scale),
        math.log(40.0 / u_scale),
        math.log(1.0 * f_t_max),
        math.log(3.0 / u_t_max),
        math.log(1.5 * f_c_max),
        math.log(3.0 / u_c_max),
    ]
    if allow_leaf:
        lb += [0.0, 0.0]
        ub += [0.70, 0.70]

    lb_arr = np.asarray(lb, dtype=np.float64)
    ub_arr = np.asarray(ub, dtype=np.float64)

    def unpack(x: np.ndarray) -> VRMLeafParams:
        kv_bt = math.exp(float(x[0]))
        kv_bc = math.exp(float(x[1]))
        eta_t = float(x[12]) * kv_bt if allow_leaf else 0.0
        eta_c = float(x[13]) * kv_bc if allow_leaf else 0.0
        return VRMLeafParams(
            kv_bt=kv_bt,
            kv_bc=kv_bc,
            gamma_s=math.exp(float(x[2])),
            u_s=float(x[3]),
            fv_0t=math.exp(float(x[4])),
            fv_0c=math.exp(float(x[5])),
            alpha_vp=math.exp(float(x[6])),
            alpha_vm=math.exp(float(x[7])),
            beta1_vt=math.exp(float(x[8])),
            beta2_vt=math.exp(float(x[9])),
            beta1_vc=math.exp(float(x[10])),
            beta2_vc=math.exp(float(x[11])),
            eta_t=eta_t,
            eta_c=eta_c,
        )

    ut0, ft0 = float(ut[0]), float(ft[0])
    uc0, fc0 = float(uc[0]), float(fc[0])

    def residuals(x: np.ndarray) -> np.ndarray:
        p = unpack(x)
        ft_pred, _ = vrm_leaf_history(ut, p, u0=ut0, f0_init=ft0)
        fc_pred, _ = vrm_leaf_history(uc, p, u0=uc0, f0_init=fc0)
        rt = (ft_pred[sl] - ft[sl]) / f_t_max
        rc = (fc_pred[sl] - fc[sl]) / f_c_max

        # Gentle regularization on weakly-observed origin transition (u_s near 0)
        reg_us = 0.03 * (p.u_s / u_scale)

        # Strict monotonicity + thermodynamic band-invariance penalties
        mono_margin = p.monotonicity_margin(u_scale)
        band_margin = p.band_invariance_margin(u_scale)
        k_ref = max(0.5 * (p.kv_bt + p.kv_bc), 1.0)
        pen_mono = 15.0 * (1.0 - mono_margin / k_ref) if mono_margin <= 0.0 else 0.0
        pen_band = 15.0 * (1.0 - band_margin / k_ref) if band_margin <= 0.0 else 0.0
        return np.concatenate((rt, rc, np.array([reg_us, pen_mono, pen_band], dtype=np.float64)))

    def objective(x: np.ndarray) -> float:
        r = residuals(x)
        return float(np.mean(r * r))

    de_res = differential_evolution(
        objective,
        bounds=list(zip(lb_arr, ub_arr)),
        maxiter=maxiter_de,
        popsize=popsize_de,
        tol=1.0e-5,
        seed=seed,
        polish=False,
    )

    ls_res = least_squares(
        residuals,
        x0=np.clip(de_res.x, lb_arr + 1.0e-9, ub_arr - 1.0e-9),
        bounds=(lb_arr, ub_arr),
        method="trf",
        ftol=1.0e-10,
        xtol=1.0e-10,
        gtol=1.0e-10,
        max_nfev=900,
    )
    return unpack(ls_res.x)


def fit_split_sdk_bw(
    u_tens: np.ndarray,
    f_tens: np.ndarray,
    u_comp: np.ndarray,
    f_comp: np.ndarray,
    asymmetric_backbone: bool = False,
    loss_mode: str = "stabilized",
    skip_first_pts: int = 80,
    maxiter_de: int = 80,
    popsize_de: int = 12,
    seed: int = 42,
) -> SDKBoucWenParams:
    """Jointly fit Song & Der Kiureghian (2006) Original OR Fair SDK+ (with asymmetric backbone)."""
    ut = np.asarray(u_tens, dtype=np.float64)
    ft = np.asarray(f_tens, dtype=np.float64)
    uc = np.asarray(u_comp, dtype=np.float64)
    fc = np.asarray(f_comp, dtype=np.float64)

    u_t_max = max(float(np.max(ut)), 1.0e-3)
    u_c_max = max(float(-np.min(uc)), 1.0e-3)
    f_t_max = max(float(np.max(np.abs(ft))), 1.0e-3)
    f_c_max = max(float(np.max(np.abs(fc))), 1.0e-3)
    kt_est = f_t_max / u_t_max
    kc_est = f_c_max / u_c_max
    k_est = max(kt_est, kc_est)

    sl = slice(skip_first_pts, None) if loss_mode == "stabilized" else slice(None)

    if not asymmetric_backbone:
        # [log(k), alpha, n, b0, b1, b2, b3, b4, b5, b6]
        lb = np.array(
            [math.log(0.1 * k_est), 0.02, 0.5, -2.0, -2.0, -2.0, -2.0, -2.0, -2.0, -2.0],
            dtype=np.float64,
        )
        ub = np.array(
            [math.log(10.0 * k_est), 0.85, 3.0, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0],
            dtype=np.float64,
        )
    else:
        # Fair SDK+: [log(k_hyst), n, b0..b6, log(kv_bt), log(kv_bc), log(gamma_s), log(b1_vc), log(b2_vc)]
        lb = np.array(
            [
                math.log(0.05 * kt_est), 0.5,
                -2.0, -2.0, -2.0, -2.0, -2.0, -2.0, -2.0,
                math.log(0.2 * kt_est), math.log(0.2 * kc_est), math.log(0.3),
                math.log(1.0e-4 * f_c_max), math.log(0.05 / u_c_max),
            ],
            dtype=np.float64,
        )
        ub = np.array(
            [
                math.log(3.0 * kc_est), 3.0,
                2.0, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0,
                math.log(3.0 * kt_est), math.log(3.0 * kc_est), math.log(10.0),
                math.log(1.5 * f_c_max), math.log(3.0 / u_c_max),
            ],
            dtype=np.float64,
        )

    def unpack(x: np.ndarray) -> SDKBoucWenParams:
        if not asymmetric_backbone:
            return SDKBoucWenParams(
                k=math.exp(float(x[0])),
                alpha=float(x[1]),
                A=1.0,
                n=float(x[2]),
                b0=float(x[3]),
                b1=float(x[4]),
                b2=float(x[5]),
                b3=float(x[6]),
                b4=float(x[7]),
                b5=float(x[8]),
                b6=float(x[9]),
                asymmetric_backbone=False,
            )
        return SDKBoucWenParams(
            k=math.exp(float(x[0])),
            alpha=0.0,
            A=1.0,
            n=float(x[1]),
            b0=float(x[2]),
            b1=float(x[3]),
            b2=float(x[4]),
            b3=float(x[5]),
            b4=float(x[6]),
            b5=float(x[7]),
            b6=float(x[8]),
            asymmetric_backbone=True,
            kv_bt=math.exp(float(x[9])),
            kv_bc=math.exp(float(x[10])),
            gamma_s=math.exp(float(x[11])),
            beta1_vc=math.exp(float(x[12])),
            beta2_vc=math.exp(float(x[13])),
        )

    ut0, ft0 = float(ut[0]), float(ft[0])
    uc0, fc0 = float(uc[0]), float(fc[0])

    def residuals(x: np.ndarray) -> np.ndarray:
        p = unpack(x)
        ft_pred, div_t = sdk_bw_history(ut, p, u0=ut0, f0_init=ft0)
        fc_pred, div_c = sdk_bw_history(uc, p, u0=uc0, f0_init=fc0)
        if div_t or div_c:
            return np.full(len(ut[sl]) + len(uc[sl]), 50.0, dtype=np.float64)
        rt = (ft_pred[sl] - ft[sl]) / f_t_max
        rc = (fc_pred[sl] - fc[sl]) / f_c_max
        return np.concatenate((rt, rc))

    def objective(x: np.ndarray) -> float:
        r = residuals(x)
        return float(np.mean(r * r))

    de_res = differential_evolution(
        objective,
        bounds=list(zip(lb, ub)),
        maxiter=maxiter_de,
        popsize=popsize_de,
        tol=1.0e-5,
        seed=seed,
        polish=False,
    )

    ls_res = least_squares(
        residuals,
        x0=np.clip(de_res.x, lb + 1.0e-9, ub - 1.0e-9),
        bounds=(lb, ub),
        method="trf",
        ftol=1.0e-9,
        xtol=1.0e-9,
        gtol=1.0e-9,
        max_nfev=600,
    )
    return unpack(ls_res.x)
