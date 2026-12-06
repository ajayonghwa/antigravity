"""3D 2-node 6-DOF Elastomeric Isolator Element (1:1 reference twin of ANSYS USER300 userelem.F).

Degrees of Freedom (per ANSYS USRDOF, DEFINE, UX, UY, UZ on 2 nodes):
    TotValDofs = [u1x, u1y, u1z, u2x, u2y, u2z]  (global Cartesian)

Orientation modes (KeyOpt(1)):
    KeyOpt(1) == 0 (default):
        Local axes == Global Cartesian axes (X, Y = horizontal shear plane, Z = vertical).
        Supports zero-length coincident-node isolator elements (xRef_2 == xRef_1).
    KeyOpt(1) == 1:
        Local Z axis aligned with node1 -> node2 vector (xRef_2 - xRef_1).
        Local X, Y form a right-handed orthonormal shear plane.

Internal Force Vector fInt(6) and Stiffness Matrix eStiff(6, 6):
    Relative displacement: u_rel = u2 - u1
    Local displacement:    u_loc = T^T @ u_rel
    Global force:          F_g   = T @ F_loc
    fInt   = [-F_g; +F_g]
    eStiff = [[+K_g, -K_g], [-K_g, +K_g]]  where K_g = T @ K_loc @ T^T
"""

from __future__ import annotations

import math
from typing import Tuple

import numpy as np

from elastomeric_vrm.config import (
    Isolator3DParams,
    MAX_RADIAL_SPRINGS,
    N_RSLT_VAR,
    N_SAVE_VARS,
)
from elastomeric_vrm.src.msem_2d import radial_hardening_2d
from elastomeric_vrm.src.vrm_1d import asymmetric_vrm_step, symmetric_vrm_step


def build_local_basis(
    x_node1: np.ndarray, x_node2: np.ndarray, keyopt1: int = 0
) -> np.ndarray:
    """Build 3x3 orthonormal rotation matrix T whose columns are local [e_x, e_y, e_z] in global coords."""
    if keyopt1 == 0:
        return np.eye(3, dtype=np.float64)

    d = np.asarray(x_node2, dtype=np.float64) - np.asarray(x_node1, dtype=np.float64)
    length = float(np.linalg.norm(d))
    if length < 1.0e-12:
        raise ValueError(
            "KeyOpt(1)=1 requires non-zero distance between Node 1 and Node 2; "
            "use KeyOpt(1)=0 for zero-length isolators."
        )
    ez = d / length
    # Choose reference vector not parallel to ez
    ref = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    if abs(float(np.dot(ez, ref))) > 0.9:
        ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    ex = ref - float(np.dot(ref, ez)) * ez
    ex /= float(np.linalg.norm(ex))
    ey = np.cross(ez, ex)
    return np.column_stack((ex, ey, ez))


class Isolator3DElement:
    """Exact Python mirror of ANSYS USER300 (`userelem.F`) with explicit `saveVars` and `keyHisUpd`."""

    def __init__(
        self,
        params: Isolator3DParams,
        x_node1: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        x_node2: Tuple[float, float, float] = (0.0, 0.0, 100.0),
        keyopt1: int = 0,
    ) -> None:
        params.validate()
        self.params = params
        self.rc = params.to_real_constants()
        self.keyopt1 = int(keyopt1)
        self.T = build_local_basis(
            np.asarray(x_node1, dtype=np.float64),
            np.asarray(x_node2, dtype=np.float64),
            keyopt1=self.keyopt1,
        )
        self.save_vars = np.zeros(N_SAVE_VARS, dtype=np.float64)
        self.rslt_var = np.zeros(N_RSLT_VAR, dtype=np.float64)

    def reset(self) -> None:
        self.save_vars.fill(0.0)
        self.rslt_var.fill(0.0)

    def evaluate(
        self,
        tot_val_dofs: np.ndarray,
        key_his_upd: int = 1,
        kfstps: int = 0,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Mirror of ANSYS `UserElem` call.

        Args:
            tot_val_dofs: length-6 array [u1x, u1y, u1z, u2x, u2y, u2z] in global Cartesian coords.
            key_his_upd:  1 to commit history into `save_vars` (converged substep), 0 for trial NR iteration.
            kfstps:       1 on very first call to zero-initialize `save_vars`.

        Returns:
            f_int:   length-6 internal nodal force vector in global coordinates.
            e_stiff: (6, 6) symmetric tangent stiffness matrix in global coordinates.
        """
        if kfstps == 1 or self.save_vars[35] < 0.5:
            self.save_vars.fill(0.0)
            if key_his_upd == 1:
                self.save_vars[35] = 1.0

        u = np.asarray(tot_val_dofs, dtype=np.float64)
        if u.shape != (6,):
            raise ValueError(f"Expected 6 DOFs, got shape {u.shape}")

        u_rel_g = u[3:6] - u[0:3]
        u_loc = self.T.T @ u_rel_g
        ux, uy, uz = float(u_loc[0]), float(u_loc[1]), float(u_loc[2])

        # --- Horizontal 2D MSEM + exact isotropic radial hardening ---
        h = self.params.horizontal
        n = int(h.n_springs)
        k_b_s = (2.0 / n) * h.kh_b
        f_0_s = (math.pi / (2.0 * n)) * h.fh_0
        alpha_s = h.alpha_h

        fx = 0.0
        fy = 0.0
        kxx = 0.0
        kxy = 0.0
        kyy = 0.0
        dwork = 0.0

        u_trial_h = np.zeros(n, dtype=np.float64)
        f_trial_h = np.zeros(n, dtype=np.float64)

        for m in range(n):
            theta = m * math.pi / n
            cm = math.cos(theta)
            sm = math.sin(theta)
            um = ux * cm + uy * sm

            idx_u = 2 * m
            idx_f = 2 * m + 1
            um_prev = float(self.save_vars[idx_u])
            fm_prev = float(self.save_vars[idx_f])

            fm, ktm = symmetric_vrm_step(
                um, um_prev, fm_prev, k_b_s, f_0_s, alpha_s, 0.0, 0.0
            )
            u_trial_h[m] = um
            f_trial_h[m] = fm

            fx += fm * cm
            fy += fm * sm
            kxx += ktm * cm * cm
            kxy += ktm * cm * sm
            kyy += ktm * sm * sm
            dwork += 0.5 * (fm_prev + fm) * (um - um_prev)

        fx_h, fy_h, kxx_h, kxy_h, kyy_h = radial_hardening_2d(
            ux, uy, h.beta1_h, h.beta2_h
        )
        fx += fx_h
        fy += fy_h
        kxx += kxx_h
        kxy += kxy_h
        kyy += kyy_h

        # --- Vertical 1D Asymmetric VRM ---
        uz_prev = float(self.save_vars[2 * MAX_RADIAL_SPRINGS])
        fz_prev = float(self.save_vars[2 * MAX_RADIAL_SPRINGS + 1])
        fz, kzz = asymmetric_vrm_step(uz, uz_prev, fz_prev, self.params.vertical)
        dwork += 0.5 * (fz_prev + fz) * (uz - uz_prev)

        # --- Local to Global assembly ---
        f_loc = np.array([fx, fy, fz], dtype=np.float64)
        k_loc = np.array(
            [
                [kxx, kxy, 0.0],
                [kxy, kyy, 0.0],
                [0.0, 0.0, kzz],
            ],
            dtype=np.float64,
        )

        f_g = self.T @ f_loc
        k_g = self.T @ k_loc @ self.T.T

        f_int = np.empty(6, dtype=np.float64)
        f_int[0:3] = -f_g
        f_int[3:6] = +f_g

        e_stiff = np.empty((6, 6), dtype=np.float64)
        e_stiff[0:3, 0:3] = +k_g
        e_stiff[0:3, 3:6] = -k_g
        e_stiff[3:6, 0:3] = -k_g
        e_stiff[3:6, 3:6] = +k_g

        total_work = float(self.save_vars[34]) + dwork

        # Store post-processing results
        self.rslt_var[0:3] = u_loc
        self.rslt_var[3:6] = f_loc
        self.rslt_var[6] = kxx
        self.rslt_var[7] = kyy
        self.rslt_var[8] = kzz
        self.rslt_var[9] = total_work

        # Commit history ONLY when ANSYS signals convergence (keyHisUpd == 1)
        if key_his_upd == 1:
            for m in range(n):
                self.save_vars[2 * m] = u_trial_h[m]
                self.save_vars[2 * m + 1] = f_trial_h[m]
            self.save_vars[2 * MAX_RADIAL_SPRINGS] = uz
            self.save_vars[2 * MAX_RADIAL_SPRINGS + 1] = fz
            self.save_vars[34] = total_work
            self.save_vars[35] = 1.0

        return f_int, e_stiff
