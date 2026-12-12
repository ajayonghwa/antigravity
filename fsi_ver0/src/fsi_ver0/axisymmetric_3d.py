"""Axisymmetric 3D Laplace BEM Solver (m=0 Vertical UZ & m=1 Lateral UX/UY).

Solves the EXACT 3D Laplace equation ∇²φ = 0 for arbitrary axisymmetric bodies
revolved around the Z-axis (circular disks of different diameters, spheres,
hemispherical domes, cones, coaxial cylinders, stacked disks inside a vessel)
using Ring-Source Boundary Element Method (complete elliptic integrals K, E).

Supports:
- direction='vertical' (m=0): Exact 3D vertical added mass matrix M_a^(Z) [kg]
  for UZ motion (captures 360-degree radial squeeze flow between stacked disks!).
- direction='lateral'  (m=1): Exact 3D lateral added mass matrix M_a^(X) = M_a^(Y) [kg]
  for UX / UY motion.
- direction='both': Computes both M_a^(Z) and M_a^(X) and exports full 3D
  (UX, UY, UZ) ANSYS MAPDL `MATRIX27` coupling elements!
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Sequence, Tuple
import numpy as np
from scipy.special import ellipe, ellipk

from fsi_ver0.analytical import WATER_20C
from fsi_ver0.ansys_bridge import pack_matrix27_constants, unpack_matrix27_constants


@dataclass
class AxisymmetricBody:
    """Meridian generator curve in the (r >= 0, z) half-plane for an axisymmetric body.

    The curve runs along the wet surface in (r, z). If the body touches the symmetry
    axis r = 0 (like a solid disk, sphere, or dome), the endpoints lie on r = 0 and
    no panels are placed on the axis r = 0 itself.
    Orientation is standardized automatically:
    - Inner body  (is_outer=False): CW around solid -> right-hand normal (+tz, -tr) points INTO solid.
    - Outer vessel (is_outer=True): CCW around fluid -> right-hand normal (+tz, -tr) points OUT of fluid.
    """

    name: str
    rz_points: np.ndarray  # shape (N, 2) ordered open or closed curve in (r >= 0, z) [m]
    is_outer: bool = False
    is_closed: bool = False  # True if off-axis torus/annulus; False if endpoints on r=0

    def __post_init__(self) -> None:
        pts = np.asarray(self.rz_points, dtype=float)
        if pts.ndim != 2 or pts.shape[1] != 2 or pts.shape[0] < 2:
            raise ValueError(f"AxisymmetricBody '{self.name}' requires (N>=2, 2) rz_points.")
        if np.any(pts[:, 0] < -1e-12):
            raise ValueError(f"AxisymmetricBody '{self.name}' has negative r coordinate.")
        pts[:, 0] = np.maximum(pts[:, 0], 0.0)

        # Compute signed area in (r, z) closing back along r = 0 if open
        if self.is_closed:
            poly = pts
        else:
            poly = np.vstack([pts, [[0.0, pts[-1, 1]], [0.0, pts[0, 1]]]])
        r = poly[:, 0]
        z = poly[:, 1]
        signed_area = 0.5 * float(np.sum(r * np.roll(z, -1) - np.roll(r, -1) * z))

        # Standardize orientation: outer = CCW (area > 0), inner = CW (area < 0)
        if self.is_outer and signed_area < 0.0:
            pts = pts[::-1].copy()
        elif (not self.is_outer) and signed_area > 0.0:
            pts = pts[::-1].copy()
        self.rz_points = pts

    @property
    def volume_3d(self) -> float:
        """Exact 3D volume of revolution [m^3] via Pappus / divergence theorem."""
        p0 = self.rz_points[:-1] if not self.is_closed else self.rz_points
        p1 = self.rz_points[1:] if not self.is_closed else np.roll(self.rz_points, -1, axis=0)
        # V = pi * int r^2 dz (signed)
        r0, z0 = p0[:, 0], p0[:, 1]
        r1, z1 = p1[:, 0], p1[:, 1]
        dz = z1 - z0
        vol = (np.pi / 3.0) * float(np.sum((r0**2 + r0 * r1 + r1**2) * dz))
        return abs(vol)


def make_axi_sphere(name: str, z_center: float, radius: float, n_panels: int = 40, is_outer: bool = False) -> AxisymmetricBody:
    """Create a sphere of radius R centered at (0, z_center)."""
    # Angle from bottom (-pi/2) to top (+pi/2)
    th = np.linspace(-0.5 * np.pi, 0.5 * np.pi, n_panels + 1)
    pts = np.column_stack([radius * np.cos(th), z_center + radius * np.sin(th)])
    return AxisymmetricBody(name=name, rz_points=pts, is_outer=is_outer, is_closed=False)


def make_axi_disk(
    name: str,
    z_center: float,
    radius: float,
    thickness: float,
    n_radial: int = 20,
    n_edge: int = 6,
    is_outer: bool = False,
) -> AxisymmetricBody:
    """Create a circular disk/cylinder of radius R and thickness t centered at z_center."""
    z_bot = z_center - 0.5 * thickness
    z_top = z_center + 0.5 * thickness
    # Bottom face (0 -> R) with mild clustering near outer rim
    s_r = np.linspace(0.0, 1.0, n_radial + 1)
    r_bot = radius * (1.0 - (1.0 - s_r) ** 1.4)
    # Outer rim (z_bot -> z_top)
    z_rim = np.linspace(z_bot, z_top, n_edge + 1)
    # Top face (R -> 0)
    r_top = r_bot[::-1]

    pts = np.vstack([
        np.column_stack([r_bot[:-1], np.full(n_radial, z_bot)]),
        np.column_stack([np.full(n_edge, radius), z_rim[:-1]]),
        np.column_stack([r_top, np.full(n_radial + 1, z_top)]),
    ])
    return AxisymmetricBody(name=name, rz_points=pts, is_outer=is_outer, is_closed=False)


def make_axi_hemisphere_dome(
    name: str,
    z_base: float,
    radius: float,
    facing_up: bool = True,
    n_arc: int = 24,
    n_base: int = 16,
) -> AxisymmetricBody:
    """Create a solid hemispherical dome (flat base at z_base, dome cap of radius R)."""
    r_flat = np.linspace(0.0, radius, n_base + 1)
    if facing_up:
        th = np.linspace(0.0, 0.5 * np.pi, n_arc + 1)
        arc = np.column_stack([radius * np.cos(th), z_base + radius * np.sin(th)])
        pts = np.vstack([
            np.column_stack([r_flat[:-1], np.full(n_base, z_base)]),
            arc,
        ])
    else:
        th = np.linspace(-0.5 * np.pi, 0.0, n_arc + 1)
        arc = np.column_stack([radius * np.cos(th), z_base + radius * np.sin(th)])
        pts = np.vstack([
            arc[:-1],
            np.column_stack([r_flat[::-1], np.full(n_base + 1, z_base)]),
        ])
    return AxisymmetricBody(name=name, rz_points=pts, is_outer=False, is_closed=False)


def make_axi_cylindrical_vessel(
    name: str,
    r_vessel: float,
    z_bottom: float,
    z_top: float,
    n_radial: int = 24,
    n_wall: int = 36,
) -> AxisymmetricBody:
    """Create an outer cylindrical vessel enclosing r in [0, r_vessel], z in [z_bottom, z_top]."""
    r_bot = np.linspace(0.0, r_vessel, n_radial + 1)
    z_wall = np.linspace(z_bottom, z_top, n_wall + 1)
    r_top = r_bot[::-1]
    pts = np.vstack([
        np.column_stack([r_bot[:-1], np.full(n_radial, z_bottom)]),
        np.column_stack([np.full(n_wall, r_vessel), z_wall[:-1]]),
        np.column_stack([r_top, np.full(n_radial + 1, z_top)]),
    ])
    return AxisymmetricBody(name=name, rz_points=pts, is_outer=True, is_closed=False)


def _axi_ring_kernels(
    r: np.ndarray,
    z: np.ndarray,
    rho: np.ndarray,
    zeta: np.ndarray,
    n_rho: np.ndarray,
    n_zeta: np.ndarray,
    mode_m: int,
) -> Tuple[np.ndarray, np.ndarray]:
    """Evaluate exact axisymmetric ring-source Green's function K_m^G and normal
    derivative K_m^H = n_rho * dK_m^G/drho + n_zeta * dK_m^G/dzeta.

    All inputs are broadcastable NumPy arrays (r, z = field; rho, zeta = source).
    """
    rp = r + rho
    rm = r - rho
    dz = z - zeta
    d2 = np.maximum(rp * rp + dz * dz, 1e-300)
    d = np.sqrt(d2)
    m = np.clip(4.0 * r * rho / d2, 0.0, 1.0 - 1e-14)
    mp = np.maximum(1.0 - m, 1e-14)

    K_val = ellipk(m)
    E_val = ellipe(m)

    dD_drho = rp / d
    dD_dzeta = -dz / d
    dm_drho = 4.0 * r * (r * r - rho * rho + dz * dz) / (d2 * d2)
    dm_dzeta = 2.0 * m * dz / d2  # since d(z-zeta)^2/dzeta = -2*(z-zeta) -> dm/dzeta = +8*r*rho*dz/d2^2

    inv_pi_d = 1.0 / (np.pi * d)

    if mode_m == 0:
        G = inv_pi_d * K_val
        # dK/dm = (E - (1-m)K) / (2 m (1-m)); smooth limit as m -> 0 is pi/8
        dK_dm = np.where(
            m > 1e-6,
            (E_val - mp * K_val) / (2.0 * np.maximum(m, 1e-12) * mp),
            np.pi / 8.0,
        )
        dG_drho = inv_pi_d * (dK_dm * dm_drho - (K_val / d) * dD_drho)
        dG_dzeta = inv_pi_d * (dK_dm * dm_dzeta - (K_val / d) * dD_dzeta)
    elif mode_m == 1:
        # F1(m) = (2/m - 1)*K(m) - (2/m)*E(m); smooth limit as m -> 0 is (pi/16)*m
        F1 = np.where(
            m > 1e-5,
            (2.0 / np.maximum(m, 1e-12) - 1.0) * K_val - (2.0 / np.maximum(m, 1e-12)) * E_val,
            (np.pi / 16.0) * m,
        )
        dF1_dm = np.where(
            m > 1e-4,
            ((4.0 - 3.0 * m) * E_val - mp * (4.0 - m) * K_val)
            / (2.0 * np.maximum(m, 1e-12) ** 2 * mp),
            np.pi / 16.0,
        )
        G = inv_pi_d * F1
        dG_drho = inv_pi_d * (dF1_dm * dm_drho - (F1 / d) * dD_drho)
        dG_dzeta = inv_pi_d * (dF1_dm * dm_dzeta - (F1 / d) * dD_dzeta)
    else:
        raise ValueError("mode_m must be 0 (vertical) or 1 (lateral).")

    H = n_rho * dG_drho + n_zeta * dG_dzeta
    return G, H


class Axisymmetric3DBEMSolver:
    """Exact 3D Axisymmetric Potential-Flow BEM Solver (m=0 Vertical & m=1 Lateral)."""

    def __init__(self, bodies: Sequence[AxisymmetricBody], rho: float = WATER_20C.density) -> None:
        if len(bodies) == 0:
            raise ValueError("At least one AxisymmetricBody is required.")
        self.bodies = list(bodies)
        self.rho = float(rho)
        self.has_outer = any(b.is_outer for b in self.bodies)

        p0_list, p1_list, b_idx_list = [], [], []
        for idx, b in enumerate(self.bodies):
            if b.is_closed:
                v0 = b.rz_points
                v1 = np.roll(b.rz_points, -1, axis=0)
            else:
                v0 = b.rz_points[:-1]
                v1 = b.rz_points[1:]
            p0_list.append(v0)
            p1_list.append(v1)
            b_idx_list.append(np.full(v0.shape[0], idx, dtype=int))

        self.p0 = np.vstack(p0_list)
        self.p1 = np.vstack(p1_list)
        self.body_idx = np.concatenate(b_idx_list)
        self.n_panels = self.p0.shape[0]

        dp = self.p1 - self.p0
        self.lengths = np.hypot(dp[:, 0], dp[:, 1])
        self.midpoints = 0.5 * (self.p0 + self.p1)
        self.tangents = dp / self.lengths[:, None]
        # Right-hand normal (+tz, -tr): points OUT of fluid for CCW outer, INTO solid for CW inner
        self.normals = np.column_stack([self.tangents[:, 1], -self.tangents[:, 0]])

    def _assemble_gh(self, mode_m: int) -> Tuple[np.ndarray, np.ndarray]:
        """Assemble BEM matrices G and H for harmonic mode_m in {0, 1} using
        4-point Gauss-Legendre off-diagonal and 2x8 split Gauss-Legendre on self-panels."""
        n = self.n_panels
        r_i = self.midpoints[:, 0:1]  # (n, 1)
        z_i = self.midpoints[:, 1:2]  # (n, 1)

        # Off-diagonal 8-point Gauss-Legendre on [-1, 1] (high accuracy even for thin disks!)
        xi_gl, w_gl = np.polynomial.legendre.leggauss(8)
        G_mat = np.zeros((n, n), dtype=float)
        H_mat = np.zeros((n, n), dtype=float)

        for xi, w in zip(xi_gl, w_gl):
            # Panel j quadrature point: mid_j + 0.5 * L_j * xi * tan_j
            rho_q = self.midpoints[:, 0] + 0.5 * xi * self.lengths * self.tangents[:, 0]
            zeta_q = self.midpoints[:, 1] + 0.5 * xi * self.lengths * self.tangents[:, 1]
            jac = 0.5 * w * self.lengths * rho_q  # rho * ds quadrature weight

            Gk, Hk = _axi_ring_kernels(
                r_i, z_i,
                rho_q[None, :], zeta_q[None, :],
                self.normals[None, :, 0], self.normals[None, :, 1],
                mode_m,
            )
            G_mat += Gk * jac[None, :]
            H_mat += Hk * jac[None, :]

        # Accurate self-panel integration: split [-1, 0] and [0, +1] with 8-point Gauss-Legendre
        # mapped via u^2 clustering toward the midpoint singularity u = 0!
        xi_s, w_s = np.polynomial.legendre.leggauss(8)
        t_half = 0.5 * (xi_s + 1.0)     # in [0, 1]
        wt_half = 0.5 * w_s
        # Nonlinear clustering s = t^2, ds = 2 t dt removes log-singularity cleanly
        s_pos = t_half**2
        ws_pos = 2.0 * t_half * wt_half
        s_nodes = np.concatenate([-s_pos, s_pos])
        ws_nodes = np.concatenate([ws_pos, ws_pos])

        G_diag = np.zeros(n, dtype=float)
        H_diag = np.full(n, 0.5, dtype=float)
        r_self = self.midpoints[:, 0]
        z_self = self.midpoints[:, 1]
        for s_val, ws_val in zip(s_nodes, ws_nodes):
            rho_q = r_self + 0.5 * s_val * self.lengths * self.tangents[:, 0]
            zeta_q = z_self + 0.5 * s_val * self.lengths * self.tangents[:, 1]
            jac = 0.5 * ws_val * self.lengths * rho_q
            Gk, Hk = _axi_ring_kernels(
                r_self, z_self, rho_q, zeta_q,
                self.normals[:, 0], self.normals[:, 1], mode_m,
            )
            G_diag += Gk * jac
            H_diag += Hk * jac

        idx = np.arange(n)
        G_mat[idx, idx] = G_diag
        H_mat[idx, idx] = H_diag
        return G_mat, H_mat

    def solve_added_mass(
        self,
        direction: Literal["vertical", "lateral", "both"] = "both",
    ) -> Dict[str, np.ndarray | List[str] | float]:
        """Solve 3D axisymmetric added mass matrix [kg] for requested direction(s)."""
        n_bodies = len(self.bodies)
        body_names = [b.name for b in self.bodies]
        out: Dict[str, np.ndarray | List[str] | float] = {"body_names": body_names}

        if direction in ("vertical", "both"):
            G0, H0 = self._assemble_gh(mode_m=0)
            q0 = np.zeros((self.n_panels, n_bodies), dtype=float)
            for b in range(n_bodies):
                mask = self.body_idx == b
                q0[mask, b] = self.normals[mask, 1]  # n_z
            rhs0 = G0 @ q0
            if self.has_outer:
                # Pure Neumann bounded m=0 problem: 1D constant nullspace -> gauge constraint
                n = self.n_panels
                H_aug = np.zeros((n + 1, n + 1), dtype=float)
                H_aug[:n, :n] = H0
                H_aug[:n, n] = 1.0
                area_w = self.lengths * self.midpoints[:, 0]
                H_aug[n, :n] = area_w / np.sum(area_w)
                rhs_aug = np.vstack([rhs0, np.zeros((1, n_bodies), dtype=float)])
                phi0 = np.linalg.solve(H_aug, rhs_aug)[:n, :]
            else:
                phi0 = np.linalg.solve(H0, rhs0)

            # M_a^(Z) = 2 * pi * rho * int phi * n_z * r ds
            w_r = self.lengths * self.midpoints[:, 0]
            ma_z_raw = 2.0 * np.pi * self.rho * ((q0 * w_r[:, None]).T @ phi0)
            sym_z = float(np.max(np.abs(ma_z_raw - ma_z_raw.T)) / max(np.max(np.abs(ma_z_raw)), 1e-30))
            out["M_a_vertical_Z"] = 0.5 * (ma_z_raw + ma_z_raw.T)
            out["symmetry_error_Z"] = sym_z

        if direction in ("lateral", "both"):
            G1, H1 = self._assemble_gh(mode_m=1)
            q1 = np.zeros((self.n_panels, n_bodies), dtype=float)
            for b in range(n_bodies):
                mask = self.body_idx == b
                q1[mask, b] = self.normals[mask, 0]  # n_r
            rhs1 = G1 @ q1
            # For m=1, phi ~ cos(theta) has NO constant nullspace even in bounded domains!
            phi1 = np.linalg.solve(H1, rhs1)

            # M_a^(X) = M_a^(Y) = pi * rho * int phi * n_r * r ds
            w_r = self.lengths * self.midpoints[:, 0]
            ma_x_raw = np.pi * self.rho * ((q1 * w_r[:, None]).T @ phi1)
            sym_x = float(np.max(np.abs(ma_x_raw - ma_x_raw.T)) / max(np.max(np.abs(ma_x_raw)), 1e-30))
            out["M_a_lateral_XY"] = 0.5 * (ma_x_raw + ma_x_raw.T)
            out["symmetry_error_XY"] = sym_x

        return out


def export_axisymmetric_3d_matrix27(
    body_names: Sequence[str],
    node_ids: Sequence[int],
    ma_vertical_z: Optional[np.ndarray] = None,
    ma_lateral_xy: Optional[np.ndarray] = None,
    et_id: int = 272,
    real_id_start: int = 3001,
) -> Tuple[str, Dict[str, float | int | bool]]:
    """Export 3D axisymmetric added mass matrices (UX, UY from lateral m=1,
    UZ from vertical m=0) directly to ANSYS MAPDL `MATRIX27` elements."""
    n = len(body_names)
    if n < 2:
        raise ValueError("MATRIX27 requires at least 2 bodies.")
    mz = np.zeros((n, n)) if ma_vertical_z is None else 0.5 * (ma_vertical_z + ma_vertical_z.T)
    mxy = np.zeros((n, n)) if ma_lateral_xy is None else 0.5 * (ma_lateral_xy + ma_lateral_xy.T)

    lines = [
        "! =========================================================================",
        "! Axisymmetric 3D Hydrodynamic Added Mass MATRIX27 (UX, UY, UZ)",
        f"! Bodies ({n}): {', '.join(body_names)}",
        "! =========================================================================",
        "/PREP7",
        f"ET, {et_id}, MATRIX27",
        f"KEYOPT, {et_id}, 2, 0    ! Symmetric",
        f"KEYOPT, {et_id}, 3, 2    ! Mass matrix",
        f"KEYOPT, {et_id}, 4, 0    ! Symmetric upper triangle (C1..C78)",
        f"TYPE, {et_id}",
        "",
    ]

    rid = int(real_id_start)
    w_diag = 1.0 / (n - 1)
    max_err = 0.0
    n_elems = 0

    for p in range(n):
        for q in range(p + 1, n):
            m12 = np.zeros((12, 12), dtype=float)
            # UX=0, UY=1, UZ=2 for Node I; UX=6, UY=7, UZ=8 for Node J
            m12[0, 0] = m12[1, 1] = w_diag * mxy[p, p]
            m12[2, 2] = w_diag * mz[p, p]
            m12[6, 6] = m12[7, 7] = w_diag * mxy[q, q]
            m12[8, 8] = w_diag * mz[q, q]
            m12[0, 6] = m12[6, 0] = m12[1, 7] = m12[7, 1] = mxy[p, q]
            m12[2, 8] = m12[8, 2] = mz[p, q]

            c78 = pack_matrix27_constants(m12)
            m12_back = unpack_matrix27_constants(c78)
            err = float(np.max(np.abs(m12_back - m12)) / max(np.max(np.abs(m12)), 1e-30))
            max_err = max(max_err, err)

            lines.append(f"! Pair ({body_names[p]} [N{node_ids[p]}] <-> {body_names[q]} [N{node_ids[q]}])")
            lines.append(f"R, {rid}, 0.0")
            for idx0 in np.nonzero(np.abs(c78) > 1e-15)[0]:
                lines.append(f"RMODIF, {rid}, {int(idx0 + 1)}, {c78[idx0]:.8e}")
            lines.append(f"REAL, {rid}")
            lines.append(f"E, {node_ids[p]}, {node_ids[q]}")
            rid += 1
            n_elems += 1

    lines.append("! End of Axisymmetric 3D MATRIX27 export")
    return "\n".join(lines) + "\n", {
        "n_elements": n_elems,
        "max_reconstruction_rel_error": max_err,
        "passed": bool(max_err < 1e-12),
    }
