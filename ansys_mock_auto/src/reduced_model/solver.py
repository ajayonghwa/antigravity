"""Fast 3D Timoshenko/Euler-Bernoulli Beam + 6-DOF MASS21 + COMBIN14 Modal Solver.

Assembles global stiffness ``K`` and mass ``M`` matrices in consistent
``mm-tonne-s-N-MPa`` units, solves ``K phi = omega^2 M phi`` via SciPy, and
computes natural frequencies (Hz) and directional effective masses (X, Y, Z,
RX, RY, RZ) matching ANSYS Mechanical APDL ``ANTYPE,MODAL`` / ``MODOPT,LANB``.
"""

from __future__ import annotations

import math

import numpy as np
from scipy.linalg import eigh

from .models import (
    BeamSectionProps,
    DominantDirection,
    MaterialProps,
    ModalAnalysisResult,
    ModeShapeSummary,
    StickBeamModel,
)

_DOF_INDEX: dict[str, int] = {
    "UX": 0,
    "UY": 1,
    "UZ": 2,
    "ROTX": 3,
    "ROTY": 4,
    "ROTZ": 5,
}


def _skew(v: np.ndarray) -> np.ndarray:
    """Return 3x3 skew-symmetric matrix [v]_x such that [v]_x w = v x w."""
    vx, vy, vz = float(v[0]), float(v[1]), float(v[2])
    return np.array(
        [
            [0.0, -vz, vy],
            [vz, 0.0, -vx],
            [-vy, vx, 0.0],
        ],
        dtype=float,
    )


def _beam_rotation_matrix(p_i: tuple[float, float, float], p_j: tuple[float, float, float]) -> tuple[float, np.ndarray]:
    """Compute element length and 3x3 rotation matrix R (rows = local x, y, z unit vectors).

    For a vertical (+Z) beam:
      local x = (0, 0, 1), local y = (1, 0, 0), local z = (0, 1, 0)
    so local y aligns with global +X and local z aligns with global +Y.
    """
    vec = np.array([p_j[0] - p_i[0], p_j[1] - p_i[1], p_j[2] - p_i[2]], dtype=float)
    length = float(np.linalg.norm(vec))
    if length <= 1e-12:
        raise ValueError(f"Zero-length beam element between {p_i} and {p_j}.")

    ex = vec / length
    # Choose reference vector for local x-y plane
    if abs(float(ex[2])) > 0.99:
        # Nearly vertical beam -> local y points toward global +X
        ref = np.array([1.0, 0.0, 0.0], dtype=float)
        ez = np.cross(ex, ref)
        ez /= float(np.linalg.norm(ez))
        ey = np.cross(ez, ex)
        ey /= float(np.linalg.norm(ey))
    else:
        # General inclined/horizontal beam -> local z points toward global +Z
        ref = np.array([0.0, 0.0, 1.0], dtype=float)
        ey = np.cross(ref, ex)
        ey /= float(np.linalg.norm(ey))
        ez = np.cross(ex, ey)
        ez /= float(np.linalg.norm(ez))

    rot = np.vstack([ex, ey, ez])
    return length, rot


def _local_beam_stiffness_12x12(
    length: float,
    section: BeamSectionProps,
    material: MaterialProps,
) -> np.ndarray:
    """Build 12x12 local 3D Timoshenko (or Euler-Bernoulli) beam stiffness matrix.

    DOF ordering: [ux1, uy1, uz1, rx1, ry1, rz1, ux2, uy2, uz2, rx2, ry2, rz2].
    """
    E = material.youngs_modulus_mpa
    G = material.shear_modulus_mpa
    A = section.area_mm2
    Iyy = section.iyy_mm4
    Izz = section.izz_mm4
    J = section.j_mm4
    L = length

    K = np.zeros((12, 12), dtype=float)

    # Axial stiffness (x)
    ea_l = E * A / L
    K[0, 0] = K[6, 6] = ea_l
    K[0, 6] = K[6, 0] = -ea_l

    # Torsional stiffness (rx)
    gj_l = G * J / L
    K[3, 3] = K[9, 9] = gj_l
    K[3, 9] = K[9, 3] = -gj_l

    # Bending in local x-y plane (uy, rz) governed by Izz
    phi_y = 0.0
    if section.shear_coeff_y is not None and section.shear_coeff_y > 0.0:
        phi_y = (12.0 * E * Izz) / (G * section.shear_coeff_y * A * (L**2))
    cy = E * Izz / ((1.0 + phi_y) * (L**3))
    k_xy = cy * np.array(
        [
            [12.0, 6.0 * L, -12.0, 6.0 * L],
            [6.0 * L, (4.0 + phi_y) * L * L, -6.0 * L, (2.0 - phi_y) * L * L],
            [-12.0, -6.0 * L, 12.0, -6.0 * L],
            [6.0 * L, (2.0 - phi_y) * L * L, -6.0 * L, (4.0 + phi_y) * L * L],
        ],
        dtype=float,
    )
    idx_xy = [1, 5, 7, 11]
    K[np.ix_(idx_xy, idx_xy)] += k_xy

    # Bending in local x-z plane (uz, ry) governed by Iyy (note right-hand sign: ry = -dw/dx)
    phi_z = 0.0
    if section.shear_coeff_z is not None and section.shear_coeff_z > 0.0:
        phi_z = (12.0 * E * Iyy) / (G * section.shear_coeff_z * A * (L**2))
    cz = E * Iyy / ((1.0 + phi_z) * (L**3))
    k_xz = cz * np.array(
        [
            [12.0, -6.0 * L, -12.0, -6.0 * L],
            [-6.0 * L, (4.0 + phi_z) * L * L, 6.0 * L, (2.0 - phi_z) * L * L],
            [-12.0, 6.0 * L, 12.0, 6.0 * L],
            [-6.0 * L, (2.0 - phi_z) * L * L, 6.0 * L, (4.0 + phi_z) * L * L],
        ],
        dtype=float,
    )
    idx_xz = [2, 4, 8, 10]
    K[np.ix_(idx_xz, idx_xz)] += k_xz

    return K


def _local_beam_lumped_mass_12x12(
    length: float,
    section: BeamSectionProps,
    density_tonne_mm3: float,
) -> np.ndarray:
    """Build 12x12 local lumped mass matrix when ``beam_density_zero=False``."""
    m_elem = density_tonne_mm3 * section.area_mm2 * length
    if m_elem <= 0.0:
        return np.zeros((12, 12), dtype=float)

    m_half = 0.5 * m_elem
    ip = section.iyy_mm4 + section.izz_mm4
    ix_rot = 0.5 * density_tonne_mm3 * ip * length
    i_bend_rot = max(m_elem * (length**2) / 24.0, 1e-12 * m_half)

    diag = np.array(
        [
            m_half,
            m_half,
            m_half,
            ix_rot,
            i_bend_rot,
            i_bend_rot,
            m_half,
            m_half,
            m_half,
            ix_rot,
            i_bend_rot,
            i_bend_rot,
        ],
        dtype=float,
    )
    return np.diag(diag)


def _mass21_with_offset_6x6(
    mass_tonne: float,
    inertia_cog_3x3: np.ndarray,
    offset_vec: np.ndarray,
) -> np.ndarray:
    """Transform a 6-DOF CoG mass/inertia matrix to its attached spine node via rigid offset."""
    M_cog = np.zeros((6, 6), dtype=float)
    M_cog[0:3, 0:3] = mass_tonne * np.eye(3)
    M_cog[3:6, 3:6] = inertia_cog_3x3

    T = np.eye(6, dtype=float)
    T[0:3, 3:6] = -_skew(offset_vec)
    return T.T @ M_cog @ T


def assemble_global_matrices(
    model: StickBeamModel,
) -> tuple[np.ndarray, np.ndarray, list[int], dict[int, int]]:
    """Assemble global ``K`` and ``M`` matrices for a ``StickBeamModel``."""
    sorted_nids = sorted(model.nodes.keys())
    nid_to_idx = {nid: idx for idx, nid in enumerate(sorted_nids)}
    ndof = 6 * len(sorted_nids)

    K = np.zeros((ndof, ndof), dtype=float)
    M = np.zeros((ndof, ndof), dtype=float)

    # 1) Beam elements
    for seg in model.segments:
        pi = model.nodes[seg.node_i]
        pj = model.nodes[seg.node_j]
        length, rot3 = _beam_rotation_matrix(pi, pj)
        T12 = np.zeros((12, 12), dtype=float)
        for blk in range(4):
            s = 3 * blk
            T12[s : s + 3, s : s + 3] = rot3

        ke_local = _local_beam_stiffness_12x12(length, seg.section, model.material)
        ke_global = T12.T @ ke_local @ T12

        i0 = 6 * nid_to_idx[seg.node_i]
        j0 = 6 * nid_to_idx[seg.node_j]
        dofs = list(range(i0, i0 + 6)) + list(range(j0, j0 + 6))
        K[np.ix_(dofs, dofs)] += ke_global

        if not model.beam_density_zero and model.material.density_tonne_mm3 > 0.0:
            me_local = _local_beam_lumped_mass_12x12(
                length, seg.section, model.material.density_tonne_mm3
            )
            me_global = T12.T @ me_local @ T12
            M[np.ix_(dofs, dofs)] += me_global

    # 2) Lumped 6-DOF MASS21 elements (with exact CoG rigid offset)
    for lm in model.lumped_masses:
        n_idx = nid_to_idx[lm.attached_node_id]
        d0 = 6 * n_idx
        node_pos = np.array(model.nodes[lm.attached_node_id], dtype=float)
        cog_pos = np.array(lm.cog_mm, dtype=float)
        offset = cog_pos - node_pos
        m6 = _mass21_with_offset_6x6(
            lm.mass_tonne,
            lm.inertia_cog_tonne_mm2.to_matrix(),
            offset,
        )
        M[d0 : d0 + 6, d0 : d0 + 6] += m6

    # 3) Springs (COMBIN14: grounded or node-to-node)
    for sp in model.springs:
        stiffs = (sp.kx, sp.ky, sp.kz, sp.krx, sp.kry, sp.krz)
        i0 = 6 * nid_to_idx[sp.node_i]
        if sp.node_j is None:
            for d, kval in enumerate(stiffs):
                if kval != 0.0:
                    K[i0 + d, i0 + d] += kval
        else:
            j0 = 6 * nid_to_idx[sp.node_j]
            for d, kval in enumerate(stiffs):
                if kval != 0.0:
                    K[i0 + d, i0 + d] += kval
                    K[j0 + d, j0 + d] += kval
                    K[i0 + d, j0 + d] -= kval
                    K[j0 + d, i0 + d] -= kval

    # Symmetrize to remove floating-point roundoff
    K = 0.5 * (K + K.T)
    M = 0.5 * (M + M.T)
    return K, M, sorted_nids, nid_to_idx


def _classify_dominant_direction(
    eff_ratios_xyz: tuple[float, float, float],
    eff_rot_xyz: tuple[float, float, float],
) -> DominantDirection:
    rx, ry, rz = eff_ratios_xyz
    max_trans = max(rx, ry, rz)
    if max_trans >= 0.03:
        ranked = sorted([("X", rx), ("Y", ry), ("Z", rz)], key=lambda x: x[1], reverse=True)
        if ranked[1][1] > 0.6 * ranked[0][1] and ranked[1][1] >= 0.05:
            return "COUPLED"
        return ranked[0][0]  # type: ignore[return-value]
    # Pure torsional / rotational mode (very small translational effective mass)
    rot_labels: list[tuple[DominantDirection, float]] = [
        ("RX", eff_rot_xyz[0]),
        ("RY", eff_rot_xyz[1]),
        ("RZ", eff_rot_xyz[2]),
    ]
    return max(rot_labels, key=lambda x: x[1])[0]


def solve_stick_modal(
    model: StickBeamModel,
    *,
    num_modes: int = 12,
) -> ModalAnalysisResult:
    """Solve natural frequencies (Hz) and directional effective masses of a StickBeamModel."""
    K, M, sorted_nids, nid_to_idx = assemble_global_matrices(model)
    ndof = K.shape[0]

    # Collect constrained DOFs
    fixed_dofs: set[int] = set()
    for bc in model.boundary_conditions:
        if bc.node_id not in nid_to_idx:
            raise KeyError(f"Boundary condition references unknown node {bc.node_id}.")
        base = 6 * nid_to_idx[bc.node_id]
        for dof_name in bc.dofs:
            key = dof_name.strip().upper()
            if key == "ALL":
                fixed_dofs.update(range(base, base + 6))
            elif key in _DOF_INDEX:
                fixed_dofs.add(base + _DOF_INDEX[key])
            else:
                raise ValueError(f"Unsupported DOF label in BoundaryConditionSpec: {dof_name!r}")

    free_dofs = [d for d in range(ndof) if d not in fixed_dofs]
    if not free_dofs:
        raise ValueError("All DOFs are constrained; cannot perform modal analysis.")

    # Compute total model translational mass (before BC elimination) and active mass (after BC)
    r_full = np.zeros((ndof, 6), dtype=float)
    for idx, nid in enumerate(sorted_nids):
        x, y, z = model.nodes[nid]
        b = 6 * idx
        r_full[b + 0, 0] = 1.0  # X translation
        r_full[b + 1, 1] = 1.0  # Y translation
        r_full[b + 2, 2] = 1.0  # Z translation
        # Rigid-body rotations about global origin
        r_full[b + 1, 3] = -z
        r_full[b + 2, 3] = y
        r_full[b + 3, 3] = 1.0
        r_full[b + 0, 4] = z
        r_full[b + 2, 4] = -x
        r_full[b + 4, 4] = 1.0
        r_full[b + 0, 5] = -y
        r_full[b + 1, 5] = x
        r_full[b + 5, 5] = 1.0

    total_mass_x = float(r_full[:, 0] @ M @ r_full[:, 0])
    total_mass = max(total_mass_x, 1e-30)

    K_ff = K[np.ix_(free_dofs, free_dofs)]
    M_ff = M[np.ix_(free_dofs, free_dofs)]
    r_f = r_full[free_dofs, :]

    active_mass_xyz = (
        float(r_f[:, 0] @ M_ff @ r_f[:, 0]),
        float(r_f[:, 1] @ M_ff @ r_f[:, 1]),
        float(r_f[:, 2] @ M_ff @ r_f[:, 2]),
    )

    # Guyan static condensation of massless DOFs (e.g., intermediate boundary spine nodes
    # when beam_density_zero=True so M_ff stays strictly positive-definite without fake mass!)
    m_diag = np.diag(M_ff)
    m_scale = float(np.max(np.abs(m_diag))) if len(m_diag) else 0.0
    if m_scale <= 0.0:
        raise ValueError("Model has zero mass on all free DOFs; add MASS21 or set beam_density_zero=False.")

    # Detect DOFs belonging to zero-mass rows (entire row of M_ff is ~0)
    row_norms = np.max(np.abs(M_ff), axis=1)
    master_local = np.where(row_norms > 1e-14 * m_scale)[0]
    slave_local = np.where(row_norms <= 1e-14 * m_scale)[0]

    if len(slave_local) > 0:
        # Exact static condensation (zero approximation error because M_ss = 0, M_ms = 0!)
        K_mm = K_ff[np.ix_(master_local, master_local)]
        K_ms = K_ff[np.ix_(master_local, slave_local)]
        K_ss = K_ff[np.ix_(slave_local, slave_local)]
        T_sm = -np.linalg.solve(K_ss, K_ms.T)
        K_red = K_mm + K_ms @ T_sm
        K_red = 0.5 * (K_red + K_red.T)
        M_red = M_ff[np.ix_(master_local, master_local)]
        M_red = 0.5 * (M_red + M_red.T)
    else:
        K_red = K_ff
        M_red = M_ff
        T_sm = None

    # Tiny SPD jitter on M_red only if an inertial block is near-singular (e.g., 1D point mass)
    min_eig_m = float(np.min(np.linalg.eigvalsh(M_red)))
    if min_eig_m <= 1e-15 * m_scale:
        M_red = M_red + (1e-12 * m_scale) * np.eye(M_red.shape[0])

    eigvals, eigvecs_red = eigh(K_red, M_red)
    # Clamp numerical noise slightly below 0
    eigvals = np.maximum(eigvals, 0.0)

    n_extract = min(int(num_modes), len(eigvals))
    modes: list[ModeShapeSummary] = []
    cum_x = 0.0
    cum_y = 0.0
    cum_z = 0.0

    for k in range(n_extract):
        omega = math.sqrt(float(eigvals[k]))
        freq_hz = omega / (2.0 * math.pi)
        phi_m = eigvecs_red[:, k]

        # Reconstruct full free-DOF eigenvector (mass-normalized: phi^T M phi = 1)
        phi_f = np.zeros(len(free_dofs), dtype=float)
        phi_f[master_local] = phi_m
        if T_sm is not None and len(slave_local) > 0:
            phi_f[slave_local] = T_sm @ phi_m

        # Re-normalize explicitly against M_ff
        gen_mass = float(phi_f @ M_ff @ phi_f)
        if gen_mass > 0.0:
            phi_f /= math.sqrt(gen_mass)

        # Participation factors & effective masses for all 6 rigid-body directions
        m_phi = M_ff @ phi_f
        gammas = r_f.T @ m_phi
        eff_6 = tuple(float(g * g) for g in gammas)
        ratio_xyz = (
            eff_6[0] / total_mass,
            eff_6[1] / total_mass,
            eff_6[2] / total_mass,
        )
        cum_x += ratio_xyz[0]
        cum_y += ratio_xyz[1]
        cum_z += ratio_xyz[2]

        dom = _classify_dominant_direction(ratio_xyz, (eff_6[3], eff_6[4], eff_6[5]))
        modes.append(
            ModeShapeSummary(
                mode_index=k + 1,
                freq_hz=freq_hz,
                eff_mass_tonne=eff_6,
                eff_mass_ratio=ratio_xyz,
                dominant_dir=dom,
                eigenvector=tuple(float(v) for v in phi_f),
            )
        )

    return ModalAnalysisResult(
        total_mass_tonne=total_mass,
        active_mass_xyz_tonne=active_mass_xyz,
        modes=modes,
        cumulative_eff_ratio_xyz=(cum_x, cum_y, cum_z),
    )
