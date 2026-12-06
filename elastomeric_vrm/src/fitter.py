"""Experimental parameter identification for Horizontal 2D MSEM & Vertical 1D Asymmetric VRM.

Workflow:
    1. Load cyclic force-displacement test CSV data (uniaxial or biaxial horizontal shear,
       and asymmetric tension-compression vertical test).
    2. Automatically estimate physically sensible initial bounds from data scales
       (tension/compression secant slopes, peak forces, displacement range).
    3. Run a 2-stage hybrid optimizer:
         - Stage 1: Global search via `scipy.optimize.differential_evolution` in log-scaled
           parameter space with monotonicity & energy-dissipation awareness.
         - Stage 2: Local Trust-Region Reflective (`least_squares`, method='trf') polish.
    4. Return calibrated `HorizontalShearParams`, `VerticalAsymmetricParams`, or combined
       `Isolator3DParams`, plus quantitative fit diagnostics (NRMSE, R^2, energy error).
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import differential_evolution, least_squares

from elastomeric_vrm.config import (
    DEFAULT_N_SPRINGS,
    HorizontalShearParams,
    Isolator3DParams,
    VerticalAsymmetricParams,
)
from elastomeric_vrm.src.msem_2d import HorizontalMSEM2D
from elastomeric_vrm.src.vrm_1d import asymmetric_vrm_history


@dataclass(frozen=True)
class FitDiagnostics:
    """Quantitative quality metrics for hysteresis curve identification."""

    rmse: float
    nrmse_pct: float
    r2: float
    energy_exp: float
    energy_pred: float
    energy_err_pct: float
    peak_pos_err_pct: float
    peak_neg_err_pct: float


@dataclass(frozen=True)
class HorizontalFitResult:
    params: HorizontalShearParams
    diagnostics: FitDiagnostics
    f_pred: np.ndarray


@dataclass(frozen=True)
class VerticalFitResult:
    params: VerticalAsymmetricParams
    diagnostics: FitDiagnostics
    f_pred: np.ndarray


@dataclass(frozen=True)
class VerticalSplitFitResult:
    """Result of Multi-Experiment Joint Fitting on separate tension-only & compression-only CSVs."""

    params: VerticalAsymmetricParams
    tension_diagnostics: FitDiagnostics
    compression_diagnostics: FitDiagnostics
    f_tens_pred: np.ndarray
    f_comp_pred: np.ndarray
    skip_tens_pts: int
    skip_comp_pts: int


def estimate_first_cycle_index(u: np.ndarray) -> int:
    """Estimate end index of Cycle 1 for a unidirectional or reversed cyclic waveform.

    Detects the first full cycle return (2nd local extremum / trough after initial peak).
    Falls back cleanly to 0 if the signal appears to be a single cycle (monotonic or 1 cycle).
    """
    arr = np.asarray(u, dtype=np.float64)
    n = arr.shape[0]
    if n < 20:
        return 0
    du = np.diff(arr)
    # Ignore tiny flat/noise steps
    eps = 1.0e-6 * max(float(np.max(arr) - np.min(arr)), 1.0)
    sgn = np.where(du > eps, 1, np.where(du < -eps, -1, 0))
    # Forward-fill zero signs
    for i in range(1, len(sgn)):
        if sgn[i] == 0:
            sgn[i] = sgn[i - 1]
    reversals = [i + 1 for i in range(1, len(sgn)) if sgn[i] != 0 and sgn[i - 1] != 0 and sgn[i] != sgn[i - 1]]
    # Cycle 1 completes at the 2nd reversal (0 -> peak -> 0); require >= 2 cycles total (len >= 3)
    if len(reversals) >= 3 and reversals[1] < int(0.65 * n):
        return int(reversals[1])
    return 0


def load_uniaxial_csv(
    csv_path: Path | str,
    u_col: int = 0,
    f_col: int = 1,
    has_header: bool = True,
) -> Tuple[np.ndarray, np.ndarray]:
    """Load 2-column (displacement, force) cyclic test data from a UTF-8 CSV file."""
    path = Path(csv_path)
    u_list: list[float] = []
    f_list: list[float] = []
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        if has_header:
            next(reader, None)
        for row in reader:
            if not row or len(row) <= max(u_col, f_col):
                continue
            u_list.append(float(row[u_col]))
            f_list.append(float(row[f_col]))
    if len(u_list) < 5:
        raise ValueError(f"Insufficient data points ({len(u_list)}) in {path}")
    return np.asarray(u_list, dtype=np.float64), np.asarray(f_list, dtype=np.float64)


def load_biaxial_csv(
    csv_path: Path | str,
    cols: Tuple[int, int, int, int] = (0, 1, 2, 3),
    has_header: bool = True,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Load 4-column (ux, uy, Fx, Fy) biaxial cyclic shear test data from UTF-8 CSV."""
    path = Path(csv_path)
    data: list[list[float]] = [[], [], [], []]
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        if has_header:
            next(reader, None)
        for row in reader:
            if not row or len(row) <= max(cols):
                continue
            for idx, col in enumerate(cols):
                data[idx].append(float(row[col]))
    if len(data[0]) < 5:
        raise ValueError(f"Insufficient data points ({len(data[0])}) in {path}")
    return tuple(np.asarray(arr, dtype=np.float64) for arr in data)  # type: ignore[return-value]


def _compute_diagnostics_1d(
    u: np.ndarray, f_exp: np.ndarray, f_pred: np.ndarray
) -> FitDiagnostics:
    err = f_pred - f_exp
    rmse = float(np.sqrt(np.mean(err * err)))
    f_range = max(float(np.max(f_exp) - np.min(f_exp)), 1.0e-12)
    nrmse_pct = 100.0 * rmse / f_range

    ss_res = float(np.sum(err * err))
    ss_tot = float(np.sum((f_exp - np.mean(f_exp)) ** 2))
    r2 = 1.0 - ss_res / max(ss_tot, 1.0e-12)

    e_exp = float(np.trapezoid(f_exp, u))
    e_pred = float(np.trapezoid(f_pred, u))
    e_err = 100.0 * abs(e_pred - e_exp) / max(abs(e_exp), 1.0e-9)

    p_exp = float(np.max(f_exp))
    p_pred = float(np.max(f_pred))
    n_exp = float(np.min(f_exp))
    n_pred = float(np.min(f_pred))
    p_err = 100.0 * abs(p_pred - p_exp) / max(abs(p_exp), 1.0e-9)
    n_err = 100.0 * abs(n_pred - n_exp) / max(abs(n_exp), 1.0e-9)

    return FitDiagnostics(
        rmse=rmse,
        nrmse_pct=nrmse_pct,
        r2=r2,
        energy_exp=e_exp,
        energy_pred=e_pred,
        energy_err_pct=e_err,
        peak_pos_err_pct=p_err,
        peak_neg_err_pct=n_err,
    )


def _compute_diagnostics_2d(
    ux: np.ndarray,
    uy: np.ndarray,
    f_exp: np.ndarray,
    f_pred: np.ndarray,
) -> FitDiagnostics:
    err = f_pred - f_exp
    rmse = float(np.sqrt(np.mean(err * err)))
    f_mag_exp = np.linalg.norm(f_exp, axis=1)
    f_mag_pred = np.linalg.norm(f_pred, axis=1)
    f_range = max(2.0 * float(np.max(f_mag_exp)), 1.0e-12)
    nrmse_pct = 100.0 * rmse / f_range

    ss_res = float(np.sum(err * err))
    ss_tot = float(np.sum((f_exp - np.mean(f_exp, axis=0)) ** 2))
    r2 = 1.0 - ss_res / max(ss_tot, 1.0e-12)

    e_exp = float(np.trapezoid(f_exp[:, 0], ux) + np.trapezoid(f_exp[:, 1], uy))
    e_pred = float(np.trapezoid(f_pred[:, 0], ux) + np.trapezoid(f_pred[:, 1], uy))
    e_err = 100.0 * abs(e_pred - e_exp) / max(abs(e_exp), 1.0e-9)

    p_err = 100.0 * abs(float(np.max(f_mag_pred)) - float(np.max(f_mag_exp))) / max(
        float(np.max(f_mag_exp)), 1.0e-9
    )
    n_err = 100.0 * abs(float(np.min(f_pred)) - float(np.min(f_exp))) / max(
        abs(float(np.min(f_exp))), 1.0e-9
    )

    return FitDiagnostics(
        rmse=rmse,
        nrmse_pct=nrmse_pct,
        r2=r2,
        energy_exp=e_exp,
        energy_pred=e_pred,
        energy_err_pct=e_err,
        peak_pos_err_pct=p_err,
        peak_neg_err_pct=n_err,
    )


# =============================================================================
# 1. Horizontal 2D MSEM Parameter Identification (uniaxial OR biaxial test)
# =============================================================================


def fit_horizontal_msem(
    ux_exp: np.ndarray,
    fx_exp: np.ndarray,
    uy_exp: Optional[np.ndarray] = None,
    fy_exp: Optional[np.ndarray] = None,
    n_springs: int = DEFAULT_N_SPRINGS,
    include_hardening: bool = True,
    maxiter_de: int = 80,
    popsize_de: int = 12,
    seed: int = 42,
) -> HorizontalFitResult:
    """Identify HorizontalShearParams directly against the MSEM forward model.

    Supports both:
        - Uniaxial cyclic shear test: pass `ux_exp, fx_exp` (uy_exp=None, fy_exp=None)
        - Biaxial cyclic shear test:  pass `ux_exp, fx_exp, uy_exp, fy_exp`
    """
    ux = np.asarray(ux_exp, dtype=np.float64)
    fx = np.asarray(fx_exp, dtype=np.float64)
    is_biaxial = uy_exp is not None and fy_exp is not None
    if is_biaxial:
        uy = np.asarray(uy_exp, dtype=np.float64)
        fy = np.asarray(fy_exp, dtype=np.float64)
        f_target = np.column_stack((fx, fy))
        u_scale = max(float(np.max(np.hypot(ux, uy))), 1.0e-6)
        f_scale = max(float(np.max(np.hypot(fx, fy))), 1.0e-6)
    else:
        uy = np.zeros_like(ux)
        f_target = fx
        u_scale = max(float(np.max(np.abs(ux))), 1.0e-6)
        f_scale = max(float(np.max(np.abs(fx))), 1.0e-6)

    k_est = f_scale / u_scale

    # Optimization vector in log-space for scale-invariance:
    #   [log(kh_b), log(fh_0), log(alpha_h)] (+ [log(beta1_h), log(beta2_h)] if include_hardening)
    if include_hardening:
        lb = np.array(
            [
                math.log(1.0e-3 * k_est),
                math.log(1.0e-3 * f_scale),
                math.log(0.05 / u_scale),
                math.log(1.0e-5 * f_scale),
                math.log(0.05 / u_scale),
            ],
            dtype=np.float64,
        )
        ub = np.array(
            [
                math.log(5.0 * k_est),
                math.log(1.5 * f_scale),
                math.log(80.0 / u_scale),
                math.log(2.0 * f_scale),
                math.log(6.0 / u_scale),
            ],
            dtype=np.float64,
        )
    else:
        lb = np.array(
            [
                math.log(1.0e-3 * k_est),
                math.log(1.0e-3 * f_scale),
                math.log(0.05 / u_scale),
            ],
            dtype=np.float64,
        )
        ub = np.array(
            [
                math.log(5.0 * k_est),
                math.log(1.5 * f_scale),
                math.log(80.0 / u_scale),
            ],
            dtype=np.float64,
        )

    def unpack(x: np.ndarray) -> HorizontalShearParams:
        kh_b = math.exp(float(x[0]))
        fh_0 = math.exp(float(x[1]))
        alpha_h = math.exp(float(x[2]))
        if include_hardening:
            beta1_h = math.exp(float(x[3]))
            beta2_h = math.exp(float(x[4]))
        else:
            beta1_h = 0.0
            beta2_h = 0.0
        return HorizontalShearParams(
            kh_b=kh_b,
            fh_0=fh_0,
            alpha_h=alpha_h,
            beta1_h=beta1_h,
            beta2_h=beta2_h,
            n_springs=n_springs,
        )

    def residuals(x: np.ndarray) -> np.ndarray:
        p = unpack(x)
        msem = HorizontalMSEM2D(p)
        f_pred_2d, _ = msem.run_history(ux, uy)
        if is_biaxial:
            return ((f_pred_2d - f_target) / f_scale).ravel()
        return (f_pred_2d[:, 0] - f_target) / f_scale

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
        ftol=1.0e-10,
        xtol=1.0e-10,
        gtol=1.0e-10,
        max_nfev=600,
    )

    best_params = unpack(ls_res.x)
    msem_best = HorizontalMSEM2D(best_params)
    f_pred_2d, _ = msem_best.run_history(ux, uy)

    if is_biaxial:
        diag = _compute_diagnostics_2d(ux, uy, f_target, f_pred_2d)
        f_out = f_pred_2d
    else:
        diag = _compute_diagnostics_1d(ux, fx, f_pred_2d[:, 0])
        f_out = f_pred_2d[:, 0]

    return HorizontalFitResult(params=best_params, diagnostics=diag, f_pred=f_out)


# =============================================================================
# 2. Vertical 1D Asymmetric VRM Parameter Identification (tension + compression)
# =============================================================================


def fit_vertical_asymmetric_vrm(
    uz_exp: np.ndarray,
    fz_exp: np.ndarray,
    include_hardening: bool = True,
    allow_leaf: bool = False,
    balance_tension_compression: bool = True,
    loss_mode: str = "all",
    skip_first_pts: int = 0,
    maxiter_de: int = 100,
    popsize_de: int = 12,
    seed: int = 42,
) -> VerticalFitResult:
    """Identify VerticalAsymmetricParams from a combined tension-compression cyclic test.

    Args:
        uz_exp: Vertical displacement array (u > 0 tension, u < 0 compression).
        fz_exp: Vertical force array (F > 0 tension, F < 0 compression).
        include_hardening: Whether to include independent tension/compression exponential hardening.
        allow_leaf: If True, also fit displacement-proportional leaf-loop slopes (eta_t, eta_c).
        balance_tension_compression: If True, weight tension & compression regions equally.
        loss_mode: "all" (score all points) or "stabilized" (simulate from index 0, score from skip_first_pts).
        skip_first_pts: Starting index for loss evaluation when loss_mode == "stabilized".
    """
    uz = np.asarray(uz_exp, dtype=np.float64)
    fz = np.asarray(fz_exp, dtype=np.float64)

    u_pos_max = max(float(np.max(uz)), 1.0e-3)
    u_neg_max = max(float(-np.min(uz)), 1.0e-3)
    u_scale = max(u_pos_max, u_neg_max)

    f_pos_max = max(float(np.max(fz)), 1.0e-3)
    f_neg_max = max(float(-np.min(fz)), 1.0e-3)
    f_scale = max(f_pos_max, f_neg_max)

    kt_est = f_pos_max / u_pos_max
    kc_est = f_neg_max / u_neg_max

    if balance_tension_compression:
        weights = np.where(uz >= 0.0, 1.0 / f_pos_max, 1.0 / f_neg_max)
    else:
        weights = np.full_like(uz, 1.0 / f_scale)

    skip = skip_first_pts if loss_mode == "stabilized" else 0
    sl = slice(skip, None)

    base_lb = [
        math.log(0.05 * kt_est),
        math.log(0.05 * kc_est),
        math.log(0.1 / u_scale),
        -0.35 * u_neg_max,
        math.log(0.005 * f_pos_max),
        math.log(0.005 * f_neg_max),
        math.log(0.05 / u_scale),
        math.log(0.05 / u_scale),
    ]
    base_ub = [
        math.log(4.0 * kt_est),
        math.log(4.0 * kc_est),
        math.log(40.0 / u_scale),
        0.35 * u_pos_max,
        math.log(1.2 * f_pos_max),
        math.log(1.2 * f_neg_max),
        math.log(50.0 / u_scale),
        math.log(50.0 / u_scale),
    ]

    if include_hardening:
        base_lb += [
            math.log(1.0e-5 * f_pos_max),
            math.log(0.05 / u_pos_max),
            math.log(1.0e-5 * f_neg_max),
            math.log(0.05 / u_neg_max),
        ]
        base_ub += [
            math.log(1.5 * f_pos_max),
            math.log(4.0 / u_pos_max),
            math.log(1.5 * f_neg_max),
            math.log(4.0 / u_neg_max),
        ]

    if allow_leaf:
        base_lb += [0.0, 0.0]
        base_ub += [0.70, 0.70]

    lb = np.asarray(base_lb, dtype=np.float64)
    ub = np.asarray(base_ub, dtype=np.float64)

    def unpack(x: np.ndarray) -> VerticalAsymmetricParams:
        kv_bt = math.exp(float(x[0]))
        kv_bc = math.exp(float(x[1]))
        gamma_s = math.exp(float(x[2]))
        u_s = float(x[3])
        fv_0t = math.exp(float(x[4]))
        fv_0c = math.exp(float(x[5]))
        alpha_vp = math.exp(float(x[6]))
        alpha_vm = math.exp(float(x[7]))
        cursor = 8
        if include_hardening:
            b1t = math.exp(float(x[cursor]))
            b2t = math.exp(float(x[cursor + 1]))
            b1c = math.exp(float(x[cursor + 2]))
            b2c = math.exp(float(x[cursor + 3]))
            cursor += 4
        else:
            b1t = b2t = b1c = b2c = 0.0
        if allow_leaf:
            eta_t = float(x[cursor]) * kv_bt
            eta_c = float(x[cursor + 1]) * kv_bc
        else:
            eta_t = eta_c = 0.0
        return VerticalAsymmetricParams(
            kv_bt=kv_bt,
            kv_bc=kv_bc,
            gamma_s=gamma_s,
            u_s=u_s,
            fv_0t=fv_0t,
            fv_0c=fv_0c,
            alpha_vp=alpha_vp,
            alpha_vm=alpha_vm,
            beta1_vt=b1t,
            beta2_vt=b2t,
            beta1_vc=b1c,
            beta2_vc=b2c,
            eta_t=eta_t,
            eta_c=eta_c,
        )

    u0 = float(uz[0])
    f0_init = float(fz[0])

    def residuals(x: np.ndarray) -> np.ndarray:
        p = unpack(x)
        f_pred, _ = asymmetric_vrm_history(uz, p, u0=u0, f0_init=f0_init)
        r = (f_pred[sl] - fz[sl]) * weights[sl]
        mono_m, band_m = p.grid_margins(u_scale)
        k_ref = max(0.5 * (p.kv_bt + p.kv_bc), 1.0)
        pen_mono = 12.0 * (1.0 - mono_m / k_ref) if mono_m <= 0.0 else 0.0
        pen_band = 12.0 * (1.0 - band_m / k_ref) if band_m <= 0.0 else 0.0
        return np.concatenate((r, np.array([pen_mono, pen_band], dtype=np.float64)))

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
        ftol=1.0e-10,
        xtol=1.0e-10,
        gtol=1.0e-10,
        max_nfev=800,
    )

    best_params = unpack(ls_res.x)
    f_pred, _ = asymmetric_vrm_history(uz, best_params, u0=u0, f0_init=f0_init)
    diag = _compute_diagnostics_1d(uz[sl], fz[sl], f_pred[sl])
    return VerticalFitResult(params=best_params, diagnostics=diag, f_pred=f_pred)


# =============================================================================
# 3. Multi-Experiment Joint Vertical Fitting (Case 1: Split Tension + Comp CSVs)
# =============================================================================


def fit_vertical_split_vrm(
    uz_tens: np.ndarray,
    fz_tens: np.ndarray,
    uz_comp: np.ndarray,
    fz_comp: np.ndarray,
    include_hardening: bool = True,
    allow_leaf: bool = True,
    loss_mode: str = "stabilized",
    skip_tens_pts: Optional[int] = None,
    skip_comp_pts: Optional[int] = None,
    maxiter_de: int = 85,
    popsize_de: int = 12,
    seed: int = 42,
) -> VerticalSplitFitResult:
    """Jointly identify VerticalAsymmetricParams from separate tension-only & compression-only CSVs.

    Starts each test directly at its actual recorded (u[0], F[0]) without manual zero-shifting.
    In `loss_mode="stabilized"` (recommended for re-tests with non-zero relaxed initial force),
    forward simulation runs from index 0 through all cycles so VRM fading memory washes out F[0],
    while fit residuals are scored strictly on the stabilized cycles (2..N).
    """
    ut = np.asarray(uz_tens, dtype=np.float64)
    ft = np.asarray(fz_tens, dtype=np.float64)
    uc = np.asarray(uz_comp, dtype=np.float64)
    fc = np.asarray(fz_comp, dtype=np.float64)

    u_t_max = max(float(np.max(ut)), 1.0e-3)
    u_c_max = max(float(-np.min(uc)), 1.0e-3)
    u_scale = max(u_t_max, u_c_max)

    f_t_max = max(float(np.max(np.abs(ft))), 1.0e-3)
    f_c_max = max(float(np.max(np.abs(fc))), 1.0e-3)
    kt_est = f_t_max / u_t_max
    kc_est = f_c_max / u_c_max

    if loss_mode == "stabilized":
        sk_t = estimate_first_cycle_index(ut) if skip_tens_pts is None else int(skip_tens_pts)
        sk_c = estimate_first_cycle_index(uc) if skip_comp_pts is None else int(skip_comp_pts)
    else:
        sk_t = 0
        sk_c = 0
    sl_t = slice(sk_t, None)
    sl_c = slice(sk_c, None)

    lb = [
        math.log(0.15 * kt_est),
        math.log(0.15 * kc_est),
        math.log(0.25 / u_scale),
        -0.25 * u_c_max,
        math.log(0.005 * f_t_max),
        math.log(0.005 * f_c_max),
        math.log(0.10 / u_scale),
        math.log(0.10 / u_scale),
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
    ]
    if include_hardening:
        lb += [
            math.log(1.0e-5 * f_t_max),
            math.log(0.05 / u_t_max),
            math.log(1.0e-5 * f_c_max),
            math.log(0.05 / u_c_max),
        ]
        ub += [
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

    def unpack(x: np.ndarray) -> VerticalAsymmetricParams:
        kv_bt = math.exp(float(x[0]))
        kv_bc = math.exp(float(x[1]))
        gamma_s = math.exp(float(x[2]))
        u_s = float(x[3])
        fv_0t = math.exp(float(x[4]))
        fv_0c = math.exp(float(x[5]))
        alpha_vp = math.exp(float(x[6]))
        alpha_vm = math.exp(float(x[7]))
        cursor = 8
        if include_hardening:
            b1t = math.exp(float(x[cursor]))
            b2t = math.exp(float(x[cursor + 1]))
            b1c = math.exp(float(x[cursor + 2]))
            b2c = math.exp(float(x[cursor + 3]))
            cursor += 4
        else:
            b1t = b2t = b1c = b2c = 0.0
        if allow_leaf:
            eta_t = float(x[cursor]) * kv_bt
            eta_c = float(x[cursor + 1]) * kv_bc
        else:
            eta_t = eta_c = 0.0
        return VerticalAsymmetricParams(
            kv_bt=kv_bt,
            kv_bc=kv_bc,
            gamma_s=gamma_s,
            u_s=u_s,
            fv_0t=fv_0t,
            fv_0c=fv_0c,
            alpha_vp=alpha_vp,
            alpha_vm=alpha_vm,
            beta1_vt=b1t,
            beta2_vt=b2t,
            beta1_vc=b1c,
            beta2_vc=b2c,
            eta_t=eta_t,
            eta_c=eta_c,
        )

    ut0, ft0 = float(ut[0]), float(ft[0])
    uc0, fc0 = float(uc[0]), float(fc[0])

    def residuals(x: np.ndarray) -> np.ndarray:
        p = unpack(x)
        ft_p, _ = asymmetric_vrm_history(ut, p, u0=ut0, f0_init=ft0)
        fc_p, _ = asymmetric_vrm_history(uc, p, u0=uc0, f0_init=fc0)
        rt = (ft_p[sl_t] - ft[sl_t]) / f_t_max
        rc = (fc_p[sl_c] - fc[sl_c]) / f_c_max
        reg_us = 0.03 * (p.u_s / u_scale)
        mono_m, band_m = p.grid_margins(u_scale)
        k_ref = max(0.5 * (p.kv_bt + p.kv_bc), 1.0)
        pen_mono = 15.0 * (1.0 - mono_m / k_ref) if mono_m <= 0.0 else 0.0
        pen_band = 15.0 * (1.0 - band_m / k_ref) if band_m <= 0.0 else 0.0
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

    best_p = unpack(ls_res.x)
    ft_pred, _ = asymmetric_vrm_history(ut, best_p, u0=ut0, f0_init=ft0)
    fc_pred, _ = asymmetric_vrm_history(uc, best_p, u0=uc0, f0_init=fc0)
    diag_t = _compute_diagnostics_1d(ut[sl_t], ft[sl_t], ft_pred[sl_t])
    diag_c = _compute_diagnostics_1d(uc[sl_c], fc[sl_c], fc_pred[sl_c])
    return VerticalSplitFitResult(
        params=best_p,
        tension_diagnostics=diag_t,
        compression_diagnostics=diag_c,
        f_tens_pred=ft_pred,
        f_comp_pred=fc_pred,
        skip_tens_pts=sk_t,
        skip_comp_pts=sk_c,
    )


def fit_isolator_3d_from_csv(
    horizontal_csv: Path | str,
    vertical_csv: Path | str,
    horizontal_biaxial: bool = False,
    n_springs: int = DEFAULT_N_SPRINGS,
    include_hardening_h: bool = True,
    include_hardening_v: bool = True,
    allow_leaf: bool = False,
    loss_mode: str = "all",
) -> Tuple[Isolator3DParams, HorizontalFitResult, VerticalFitResult]:
    """End-to-end pipeline (combined vertical CSV): CSV test files -> calibrated Isolator3DParams."""
    if horizontal_biaxial:
        ux, uy, fx, fy = load_biaxial_csv(horizontal_csv)
        h_res = fit_horizontal_msem(
            ux, fx, uy_exp=uy, fy_exp=fy, n_springs=n_springs, include_hardening=include_hardening_h
        )
    else:
        ux, fx = load_uniaxial_csv(horizontal_csv)
        h_res = fit_horizontal_msem(
            ux, fx, n_springs=n_springs, include_hardening=include_hardening_h
        )

    uz, fz = load_uniaxial_csv(vertical_csv)
    v_res = fit_vertical_asymmetric_vrm(
        uz, fz, include_hardening=include_hardening_v, allow_leaf=allow_leaf, loss_mode=loss_mode
    )

    params_3d = Isolator3DParams(horizontal=h_res.params, vertical=v_res.params)
    params_3d.validate()
    return params_3d, h_res, v_res


def fit_isolator_3d_from_split_csv(
    horizontal_csv: Path | str,
    vertical_tension_csv: Path | str,
    vertical_compression_csv: Path | str,
    horizontal_biaxial: bool = False,
    n_springs: int = DEFAULT_N_SPRINGS,
    include_hardening_h: bool = True,
    include_hardening_v: bool = True,
    allow_leaf: bool = True,
    loss_mode: str = "stabilized",
) -> Tuple[Isolator3DParams, HorizontalFitResult, VerticalSplitFitResult]:
    """End-to-end pipeline (Case 1 split vertical CSVs): shear + tension + compression -> Isolator3DParams."""
    if horizontal_biaxial:
        ux, uy, fx, fy = load_biaxial_csv(horizontal_csv)
        h_res = fit_horizontal_msem(
            ux, fx, uy_exp=uy, fy_exp=fy, n_springs=n_springs, include_hardening=include_hardening_h
        )
    else:
        ux, fx = load_uniaxial_csv(horizontal_csv)
        h_res = fit_horizontal_msem(
            ux, fx, n_springs=n_springs, include_hardening=include_hardening_h
        )

    ut, ft = load_uniaxial_csv(vertical_tension_csv)
    uc, fc = load_uniaxial_csv(vertical_compression_csv)
    v_res = fit_vertical_split_vrm(
        ut, ft, uc, fc,
        include_hardening=include_hardening_v,
        allow_leaf=allow_leaf,
        loss_mode=loss_mode,
    )

    params_3d = Isolator3DParams(horizontal=h_res.params, vertical=v_res.params)
    params_3d.validate()
    return params_3d, h_res, v_res
