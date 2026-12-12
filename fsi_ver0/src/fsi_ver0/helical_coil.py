"""Helical Coil Around Cylinder: 2D Meridional BEM + 3D Frenet Rotation + MATRIX27 Export.

Models a helical tube wrapping around an inner cylindrical structure (e.g., core barrel,
vessel liner, heat-exchanger core) with radial gap `g` and turn pitch `P`:
1. Solves the 2D meridional (r-z) cross-section using Phase 2 `Laplace2DBEMSolver` to
   extract radial self-added mass (m_a,r), binormal/axial self-added mass (m_a,b),
   turn-to-turn coupling, and radial coil-to-cylinder cross-coupling (m_a,r,cyl).
2. Transforms local (n_r, t, b) added mass tensors into global 3D (X, Y, Z) coordinates
   along the helical centerline using the exact Frenet-like orthonormal triad.
3. Exports 3D (UX, UY, UZ) ANSYS MAPDL `MATRIX27` coupling elements connecting each
   helical coil node to the inner cylinder centerline node at the matching elevation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple
import numpy as np

from fsi_ver0.analytical import WATER_20C, added_mass_isolated_cylinder
from fsi_ver0.ansys_bridge import pack_matrix27_constants, unpack_matrix27_constants
from fsi_ver0.laplace_2d import Laplace2DBEMSolver, make_circle_body, make_rectangle_body


@dataclass(frozen=True)
class HelicalCoilSpec:
    """Geometric specification of a helical coil wrapping around an inner cylinder."""

    r_inner_cyl: float       # Inner cylinder outer radius [m]
    r_outer_vessel: float    # Outer confining vessel radius [m]
    tube_od: float           # Coil tube outer diameter D [m]
    radial_gap: float        # Radial gap g between inner cylinder wall and coil inner face [m]
    turn_pitch: float        # Axial center-to-center pitch P between adjacent turns [m]
    n_turns: int = 5         # Number of turns represented in meridional slice

    @property
    def r_tube(self) -> float:
        return 0.5 * self.tube_od

    @property
    def r_coil_center(self) -> float:
        return self.r_inner_cyl + self.radial_gap + self.r_tube

    @property
    def pitch_angle_rad(self) -> float:
        return float(np.arctan2(self.turn_pitch, 2.0 * np.pi * self.r_coil_center))

    @property
    def arc_length_per_turn(self) -> float:
        return float(np.hypot(2.0 * np.pi * self.r_coil_center, self.turn_pitch))


def solve_helical_meridional_2d(
    spec: HelicalCoilSpec,
    rho: float = WATER_20C.density,
    n_panels_tube: int = 48,
) -> Dict[str, np.ndarray | float | Laplace2DBEMSolver]:
    """Solve 2D meridional (r-z) potential flow around `n_turns` coil cross-sections
    positioned next to the inner cylinder wall inside an outer vessel cavity.

    Returns middle-turn representative local added masses [kg/m of arc length]:
        - m_a_radial:       self-added mass normal to inner cylinder wall (n_r)
        - m_a_binormal:     self-added mass along cylinder axis / between turns (b)
        - m_a_turn_adj_r:   radial cross-coupling to adjacent turn (k +/- 1)
        - m_a_turn_adj_b:   axial cross-coupling to adjacent turn (k +/- 1)
        - m_a_cyl_radial:   radial cross-coupling between middle turn and inner cylinder
    """
    if spec.r_coil_center + spec.r_tube >= spec.r_outer_vessel:
        raise ValueError("Helical coil intersects outer vessel wall.")
    if spec.turn_pitch <= spec.tube_od:
        raise ValueError("Turn pitch must exceed tube outer diameter.")

    # Meridional box coordinates: x_merid = r, y_merid = z
    total_h = spec.n_turns * spec.turn_pitch
    z_pad = max(2.5 * spec.turn_pitch, 2.0 * (spec.r_outer_vessel - spec.r_inner_cyl))
    box_h = total_h + 2.0 * z_pad

    # Represent inner cylinder wall as a thick vertical block whose right face is at r = r_inner_cyl
    block_w = max(0.08, 0.5 * spec.r_inner_cyl)
    r_left_outer = spec.r_inner_cyl - block_w - 0.08
    r_right_outer = spec.r_outer_vessel
    outer_w = r_right_outer - r_left_outer
    outer_cx = 0.5 * (r_left_outer + r_right_outer)

    outer = make_rectangle_body(
        "OuterCavity", outer_cx, 0.0, outer_w, box_h, panels_per_side=36, is_outer=True
    )
    inner_cyl = make_rectangle_body(
        "InnerCyl",
        spec.r_inner_cyl - 0.5 * block_w,
        0.0,
        block_w,
        total_h + 1.2 * z_pad,
        panels_per_side=32,
        is_outer=False,
    )

    z_centers = (np.arange(spec.n_turns) - 0.5 * (spec.n_turns - 1)) * spec.turn_pitch
    turns = [
        make_circle_body(
            f"Turn{k+1}", spec.r_coil_center, float(zc), spec.r_tube, n_panels=n_panels_tube
        )
        for k, zc in enumerate(z_centers)
    ]

    bodies = turns + [inner_cyl, outer]
    solver = Laplace2DBEMSolver(bodies, rho=rho)
    res = solver.solve_added_mass()
    ma = res["M_a"]

    mid = spec.n_turns // 2
    idx_cyl = spec.n_turns  # InnerCyl body index
    m1 = added_mass_isolated_cylinder(spec.r_tube, rho)

    m_a_r = float(ma[2 * mid + 0, 2 * mid + 0])
    m_a_b = float(ma[2 * mid + 1, 2 * mid + 1])
    m_a_cyl_r = float(ma[2 * mid + 0, 2 * idx_cyl + 0])
    m_a_adj_r = float(ma[2 * mid + 0, 2 * (mid + 1) + 0]) if mid + 1 < spec.n_turns else 0.0
    m_a_adj_b = float(ma[2 * mid + 1, 2 * (mid + 1) + 1]) if mid + 1 < spec.n_turns else 0.0

    return {
        "solver": solver,
        "M_a_meridional": ma,
        "dof_names": res["dof_names"],
        "m1_isolated": m1,
        "m_a_radial": m_a_r,
        "m_a_binormal": m_a_b,
        "m_a_cyl_radial": m_a_cyl_r,
        "m_a_turn_adj_r": m_a_adj_r,
        "m_a_turn_adj_b": m_a_adj_b,
        "symmetry_error": res["symmetry_error"],
    }


def helical_frenet_frame(theta: float, pitch_angle_rad: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return right-handed orthonormal triad (n_r, t, b) at azimuth `theta` [rad]:
        - n_r: radial outward unit vector perpendicular to cylinder wall
        - t:   unit tangent vector along helical coil centerline
        - b:   binormal unit vector (n_r x t, pointing predominantly along +Z)
    """
    ct, st = np.cos(theta), np.sin(theta)
    ca, sa = np.cos(pitch_angle_rad), np.sin(pitch_angle_rad)

    n_r = np.array([ct, st, 0.0], dtype=float)
    t_vec = np.array([-st * ca, ct * ca, sa], dtype=float)
    b_vec = np.cross(n_r, t_vec)  # (st*sa, -ct*sa, ca)
    return n_r, t_vec, b_vec


def rotate_coil_added_mass_to_global_3d(
    theta: float,
    pitch_angle_rad: float,
    m_a_radial: float,
    m_a_binormal: float,
    m_a_cyl_radial: float,
    m_a_tangential: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Transform local (n_r, t, b) added mass per unit arc length into global 3D (X, Y, Z):
    Returns:
        - m_coil_3x3:     (3, 3) symmetric global self-added mass of coil [kg/m]
        - m_coil_cyl_3x3: (3, 3) global cross-coupling between coil and inner cylinder [kg/m]
    """
    n_r, t_vec, b_vec = helical_frenet_frame(theta, pitch_angle_rad)
    Q = np.column_stack([n_r, t_vec, b_vec])  # columns are local basis in global coords
    m_loc = np.diag([m_a_radial, m_a_tangential, m_a_binormal])
    m_coil_3x3 = Q @ m_loc @ Q.T
    # Radial coupling along n_r between coil and inner cylinder
    m_coil_cyl_3x3 = m_a_cyl_radial * np.outer(n_r, n_r)
    return m_coil_3x3, m_coil_cyl_3x3


def export_helical_coil_matrix27_macro(
    spec: HelicalCoilSpec,
    m_a_radial: float,
    m_a_binormal: float,
    m_a_cyl_radial: float,
    n_stations_per_turn: int = 12,
    n_turns_export: int = 2,
    et_id: int = 271,
    real_id_start: int = 2001,
) -> Tuple[str, Dict[str, float | int | bool]]:
    """Export 3D rotated (UX, UY, UZ) ANSYS MATRIX27 macro coupling each helical
    coil node to the inner cylinder centerline node at matching elevation."""
    n_total = n_stations_per_turn * n_turns_export + 1
    thetas = np.linspace(0.0, 2.0 * np.pi * n_turns_export, n_total)
    ds_total = spec.arc_length_per_turn * n_turns_export
    ds = ds_total / (n_total - 1)
    ds_weights = np.full(n_total, ds, dtype=float)
    ds_weights[0] = 0.5 * ds
    ds_weights[-1] = 0.5 * ds

    alpha = spec.pitch_angle_rad
    lines: List[str] = [
        "! =========================================================================",
        "! Helical Coil Around Cylinder — 3D Rotated Hydrodynamic MATRIX27 Macro",
        f"! R_cyl={spec.r_inner_cyl:.4f}m, R_coil={spec.r_coil_center:.4f}m, D={spec.tube_od:.4f}m",
        f"! Gap g={spec.radial_gap:.4f}m (g/D={spec.radial_gap/spec.tube_od:.2f}), Pitch P={spec.turn_pitch:.4f}m, alpha={np.rad2deg(alpha):.2f} deg",
        f"! Local m_a,r={m_a_radial:.4f} kg/m, m_a,b={m_a_binormal:.4f} kg/m, m_a,r_cyl={m_a_cyl_radial:.4f} kg/m",
        "! =========================================================================",
        "/PREP7",
        f"ET, {et_id}, MATRIX27",
        f"KEYOPT, {et_id}, 2, 0    ! Symmetric",
        f"KEYOPT, {et_id}, 3, 2    ! Mass matrix",
        f"KEYOPT, {et_id}, 4, 0    ! Symmetric upper triangle (C1..C78)",
        f"TYPE, {et_id}",
        "",
    ]

    max_recon_err = 0.0
    rid = int(real_id_start)

    for k in range(n_total):
        th = float(thetas[k])
        w_ds = float(ds_weights[k])
        m_cc, m_cL = rotate_coil_added_mass_to_global_3d(
            th, alpha, m_a_radial, m_a_binormal, m_a_cyl_radial
        )
        # 12x12 element matrix: Node I = Coil node (UX,UY,UZ = 0..2), Node J = InnerCyl node (6..8)
        m12 = np.zeros((12, 12), dtype=float)
        m12[0:3, 0:3] = w_ds * m_cc
        m12[0:3, 6:9] = w_ds * m_cL
        m12[6:9, 0:3] = w_ds * m_cL.T
        # Note: inner cylinder self-added mass is already in the global model;
        # only coil self + coil-cylinder cross terms are attached here.
        c78 = pack_matrix27_constants(m12)
        m12_back = unpack_matrix27_constants(c78)
        err = float(np.max(np.abs(m12_back - m12)) / max(np.max(np.abs(m12)), 1e-30))
        max_recon_err = max(max_recon_err, err)

        coil_nid = 5000 + k + 1
        cyl_nid = 6000 + k + 1
        lines.append(f"! Station {k+1}: theta={np.rad2deg(th):.1f} deg, ds={w_ds:.4f} m")
        lines.append(f"R, {rid}, 0.0")
        for idx0 in np.nonzero(np.abs(c78) > 1e-15)[0]:
            lines.append(f"RMODIF, {rid}, {int(idx0 + 1)}, {c78[idx0]:.8e}")
        lines.append(f"REAL, {rid}")
        lines.append(f"E, {coil_nid}, {cyl_nid}")
        rid += 1

    lines.append("! End of Helical Coil MATRIX27 export")
    summary = {
        "n_stations": n_total,
        "pitch_angle_deg": round(float(np.rad2deg(alpha)), 3),
        "total_arc_length_m": round(ds_total, 4),
        "max_reconstruction_rel_error": max_recon_err,
        "passed": bool(max_recon_err < 1e-12),
    }
    return "\n".join(lines) + "\n", summary
