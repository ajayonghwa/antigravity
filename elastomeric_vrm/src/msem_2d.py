"""2D Horizontal Biaxial Multiple Springs Exponential Model (MSEM).

Reference:
    Vaiana, N., Losanno, D., & Ravichandran, N. (2021).
    "A novel family of multiple springs models suitable for biaxial rate-independent
    hysteretic behavior." Computers & Structures, 244, 106403.

Kinematics & Assembly:
    N uniformly distributed 1D symmetric VRM springs at angles:
        theta_m = (m - 1) * pi / N,   m = 1, ..., N
    Local spring displacement:
        u_m = u_x * cos(theta_m) + u_y * sin(theta_m)
    Restoring force vector & exact consistent 2x2 symmetric tangent stiffness:
        F_x = sum_m f_m * cos(theta_m)
        F_y = sum_m f_m * sin(theta_m)
        K_xx = sum_m k_{t,m} * cos^2(theta_m)
        K_xy = sum_m k_{t,m} * cos(theta_m) * sin(theta_m)
        K_yy = sum_m k_{t,m} * sin^2(theta_m)

Macroscopic-to-per-spring scaling (exact linear isotropy for all N >= 3):
    k_b_s   = (2 / N) * kh_b
    f_0_s   = (pi / (2 * N)) * fh_0    (angular mean radial yield force == fh_0)
    alpha_s = alpha_h
    beta1_s = (2 / N) * beta1_h
    beta2_s = beta2_h
"""

from __future__ import annotations

import math
from typing import Tuple

import numpy as np

from elastomeric_vrm.config import HorizontalShearParams
from elastomeric_vrm.src.vrm_1d import _safe_sinh_hardening, symmetric_vrm_step


def radial_hardening_2d(
    ux: float, uy: float, beta1_h: float, beta2_h: float
) -> Tuple[float, float, float, float, float]:
    """Exact isotropic radial large-strain S-hardening f_H(r) = 2*beta1_h*sinh(beta2_h*r).

    Returns (fx_h, fy_h, kxx_h, kxy_h, kyy_h) with smooth r -> 0 limit k = 2*beta1_h*beta2_h*I.
    """
    if beta1_h == 0.0 or beta2_h == 0.0:
        return 0.0, 0.0, 0.0, 0.0, 0.0

    r = math.hypot(ux, uy)
    if r <= 1.0e-12:
        k0 = 2.0 * beta1_h * beta2_h
        return k0 * ux, k0 * uy, k0, 0.0, k0

    fh, dfh = _safe_sinh_hardening(r, beta1_h, beta2_h)
    nx = ux / r
    ny = uy / r
    sec = fh / r
    diff = dfh - sec
    fx_h = fh * nx
    fy_h = fh * ny
    kxx_h = sec + diff * nx * nx
    kxy_h = diff * nx * ny
    kyy_h = sec + diff * ny * ny
    return fx_h, fy_h, kxx_h, kxy_h, kyy_h


class HorizontalMSEM2D:
    """Biaxial horizontal shear element using N radial Vaiana-Rosati springs + exact isotropic radial hardening."""

    def __init__(self, params: HorizontalShearParams) -> None:
        params.validate()
        self.params = params
        self.n = int(params.n_springs)

        # Precompute radial spring orientations
        self.theta = np.array(
            [m * math.pi / self.n for m in range(self.n)], dtype=np.float64
        )
        self.cos_t = np.cos(self.theta)
        self.sin_t = np.sin(self.theta)

        # Per-spring scaled parameters (pure linear + hysteretic; S-hardening applied radially)
        self.k_b_s = (2.0 / self.n) * params.kh_b
        self.f_0_s = (math.pi / (2.0 * self.n)) * params.fh_0
        self.alpha_s = params.alpha_h

        # Converged state arrays (each spring stores (u_prev, f_prev))
        self.u_prev = np.zeros(self.n, dtype=np.float64)
        self.f_prev = np.zeros(self.n, dtype=np.float64)

        # Latest trial state (committed only on commit())
        self._u_trial = np.zeros(self.n, dtype=np.float64)
        self._f_trial = np.zeros(self.n, dtype=np.float64)

    def reset(self) -> None:
        self.u_prev.fill(0.0)
        self.f_prev.fill(0.0)
        self._u_trial.fill(0.0)
        self._f_trial.fill(0.0)

    def trial_state(
        self, ux: float, uy: float
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Compute trial restoring force (2,) and exact 2x2 tangent stiffness without modifying converged state."""
        fx = 0.0
        fy = 0.0
        kxx = 0.0
        kxy = 0.0
        kyy = 0.0

        for m in range(self.n):
            cm = float(self.cos_t[m])
            sm = float(self.sin_t[m])
            um = ux * cm + uy * sm
            fm, ktm = symmetric_vrm_step(
                um,
                float(self.u_prev[m]),
                float(self.f_prev[m]),
                self.k_b_s,
                self.f_0_s,
                self.alpha_s,
                0.0,
                0.0,
            )
            self._u_trial[m] = um
            self._f_trial[m] = fm

            fx += fm * cm
            fy += fm * sm
            kxx += ktm * cm * cm
            kxy += ktm * cm * sm
            kyy += ktm * sm * sm

        # Exact isotropic radial large-strain S-hardening
        fx_h, fy_h, kxx_h, kxy_h, kyy_h = radial_hardening_2d(
            ux, uy, self.params.beta1_h, self.params.beta2_h
        )
        fx += fx_h
        fy += fy_h
        kxx += kxx_h
        kxy += kxy_h
        kyy += kyy_h

        f_vec = np.array([fx, fy], dtype=np.float64)
        k_mat = np.array([[kxx, kxy], [kxy, kyy]], dtype=np.float64)
        return f_vec, k_mat

    def commit(self) -> None:
        """Commit the most recent trial state (mirrors ANSYS keyHisUpd == 1)."""
        self.u_prev[:] = self._u_trial
        self.f_prev[:] = self._f_trial

    def step(self, ux: float, uy: float) -> Tuple[np.ndarray, np.ndarray]:
        """Evaluate trial state and immediately commit (for displacement-controlled histories)."""
        f_vec, k_mat = self.trial_state(ux, uy)
        self.commit()
        return f_vec, k_mat

    def run_history(
        self, ux_hist: np.ndarray, uy_hist: np.ndarray | None = None
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Run a full 2D displacement history from rest.

        Returns:
            F_hist: shape (T, 2) restoring force [Fx, Fy]
            K_hist: shape (T, 2, 2) consistent tangent stiffness
        """
        self.reset()
        ux = np.asarray(ux_hist, dtype=np.float64)
        uy = np.zeros_like(ux) if uy_hist is None else np.asarray(uy_hist, dtype=np.float64)
        n_steps = ux.shape[0]
        f_hist = np.empty((n_steps, 2), dtype=np.float64)
        k_hist = np.empty((n_steps, 2, 2), dtype=np.float64)
        for i in range(n_steps):
            f_v, k_m = self.step(float(ux[i]), float(uy[i]))
            f_hist[i] = f_v
            k_hist[i] = k_m
        return f_hist, k_hist
