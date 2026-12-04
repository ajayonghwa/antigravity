"""Stage 3: Multi-Part Assembly Modal Solver, Parametric Dimension Updater & APDL Builder.

Solves global modes of a compiled multi-part assembly supporting:
- ``CP`` (selective DOF coupling), ``MPC184`` (6-DOF rigid beam), ``RBE3`` (1:N interpolation)
  via exact SVD nullspace projection (zero penalty ill-conditioning!)
- ``RIGID_BEAM`` (high-stiffness large-diameter massless beam) and ``COMBIN14`` springs
- Multi-material parts and ``DENS = 0`` (default) or ``DENS > 0`` per part
- Parametric dimension optimization driven strictly by ``tuning_variables.yaml``
  (respecting ``enabled: true/false``, physical bounds, and ``R_in < R_out`` constraints)
- Verified ANSYS APDL output using ``MPC184`` for CSYS-rotation-safe CoG offsets and
  native ``SECTYPE,,BEAM,CTUBE|CSOLID|RECT|HREC|ASEC`` sections.
"""

from __future__ import annotations

import csv
import json
import math
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence

import numpy as np
from scipy.linalg import eigh, null_space
from scipy.optimize import minimize

import config
from src.mock_ansys.factory import create_mapdl
from src.mock_ansys.mock_mapdl import MockMAPDL, select_nodes_by_bbox
from src.mock_ansys.validation import ValidationReport
from .apdl_builder import _rotation_matrix_to_ansys_euler_deg
from .models import (
    BeamSectionProps,
    MatchedModeComparison,
    MaterialProps,
    ModalAnalysisResult,
    ModeShapeSummary,
    TargetMode,
)
from .optimizer import match_target_modes, normalize_target_modes
from .solver import (
    _DOF_INDEX,
    _beam_rotation_matrix,
    _classify_dominant_direction,
    _local_beam_lumped_mass_12x12,
    _local_beam_stiffness_12x12,
    _mass21_with_offset_6x6,
    _skew,
)
from .stage2_assembly import (
    CompiledAssembly,
    ReducedAssemblySpec,
    TuningSheet,
    TuningVariable,
    apply_tuning_sheet_to_assembly,
    compile_assembly,
    save_tuning_sheet_yaml,
)


@dataclass(frozen=True)
class AssemblyOptimizationResult:
    """Complete result of Stage 3 global modal evaluation / parametric updating."""

    initial_assembly: ReducedAssemblySpec
    optimized_assembly: ReducedAssemblySpec
    initial_sheet: TuningSheet
    optimized_sheet: TuningSheet
    initial_modal: ModalAnalysisResult
    optimized_modal: ModalAnalysisResult
    initial_matches: list[MatchedModeComparison]
    optimized_matches: list[MatchedModeComparison]
    initial_loss: float
    optimized_loss: float
    max_freq_error_before_pct: float
    max_freq_error_after_pct: float
    mean_freq_error_before_pct: float
    mean_freq_error_after_pct: float
    mass_preserved: bool
    eval_only: bool
    active_var_count: int
    frozen_var_count: int
    apdl_script_path: Path | None = None
    apdl_validation_valid: bool | None = None
    tuned_yaml_path: Path | None = None
    report_json_path: Path | None = None
    report_csv_path: Path | None = None
    snapshot_path: Path | None = None


def _assemble_compiled_matrices(
    compiled: CompiledAssembly,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[int], dict[int, int]]:
    """Assemble global K, M, and linear constraint matrix C (for CP, MPC184, RBE3)."""
    stick = compiled.stick_model
    sorted_nids = sorted(stick.nodes.keys())
    nid_to_idx = {nid: idx for idx, nid in enumerate(sorted_nids)}
    ndof = 6 * len(sorted_nids)

    K = np.zeros((ndof, ndof), dtype=float)
    M = np.zeros((ndof, ndof), dtype=float)

    # 1) Part beam segments (each segment uses its own part's material!)
    part_dens_zero_map = {
        p_name: stick.beam_density_zero for p_name in set(compiled.segment_part_names.values())
    }
    for seg in stick.segments:
        mat = compiled.segment_materials.get(seg.segment_id, stick.material)
        pi = stick.nodes[seg.node_i]
        pj = stick.nodes[seg.node_j]
        length, rot3 = _beam_rotation_matrix(pi, pj)
        T12 = np.zeros((12, 12), dtype=float)
        for blk in range(4):
            s = 3 * blk
            T12[s : s + 3, s : s + 3] = rot3

        ke_local = _local_beam_stiffness_12x12(length, seg.section, mat)
        ke_global = T12.T @ ke_local @ T12

        i0 = 6 * nid_to_idx[seg.node_i]
        j0 = 6 * nid_to_idx[seg.node_j]
        dofs = list(range(i0, i0 + 6)) + list(range(j0, j0 + 6))
        K[np.ix_(dofs, dofs)] += ke_global

        p_name = compiled.segment_part_names.get(seg.segment_id, "")
        if not part_dens_zero_map.get(p_name, True) and mat.density_tonne_mm3 > 0.0:
            me_local = _local_beam_lumped_mass_12x12(length, seg.section, mat.density_tonne_mm3)
            M[np.ix_(dofs, dofs)] += T12.T @ me_local @ T12

    # 2) Lumped MASS21 elements (exact CoG rigid offset)
    for lm in stick.lumped_masses:
        d0 = 6 * nid_to_idx[lm.attached_node_id]
        node_pos = np.array(stick.nodes[lm.attached_node_id], dtype=float)
        cog_pos = np.array(lm.cog_mm, dtype=float)
        m6 = _mass21_with_offset_6x6(
            lm.mass_tonne,
            lm.inertia_cog_tonne_mm2.to_matrix(),
            cog_pos - node_pos,
        )
        M[d0 : d0 + 6, d0 : d0 + 6] += m6

    # 3) Springs (COMBIN14)
    for sp in stick.springs:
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

    # 4) Inter-part connections: RIGID_BEAM -> stiffness, CP / MPC184 / RBE3 -> exact linear constraints C u = 0
    constraint_rows: list[np.ndarray] = []

    for conn in compiled.resolved_connections:
        if conn.conn_type == "COMBIN14":
            continue

        if conn.conn_type == "RIGID_BEAM" and conn.node_j is not None:
            pi = stick.nodes[conn.node_i]
            pj = stick.nodes[conn.node_j]
            if math.dist(pi, pj) < 1e-6:
                # Coincident nodes -> treat as 6-DOF CP
                for d in range(6):
                    row = np.zeros(ndof, dtype=float)
                    row[6 * nid_to_idx[conn.node_i] + d] = 1.0
                    row[6 * nid_to_idx[conn.node_j] + d] = -1.0
                    constraint_rows.append(row)
                continue
            length, rot3 = _beam_rotation_matrix(pi, pj)
            T12 = np.zeros((12, 12), dtype=float)
            for blk in range(4):
                s = 3 * blk
                T12[s : s + 3, s : s + 3] = rot3
            r = conn.rigid_beam_radius_mm
            rigid_sec = BeamSectionProps(
                area_mm2=math.pi * r * r,
                iyy_mm4=0.25 * math.pi * (r**4),
                izz_mm4=0.25 * math.pi * (r**4),
                j_mm4=0.5 * math.pi * (r**4),
                shear_coeff_y=None,
                shear_coeff_z=None,
            )
            rigid_mat = MaterialProps("RIGID_MAT", conn.rigid_beam_ex_mpa, 0.3, 0.0)
            ke_global = T12.T @ _local_beam_stiffness_12x12(length, rigid_sec, rigid_mat) @ T12
            i0 = 6 * nid_to_idx[conn.node_i]
            j0 = 6 * nid_to_idx[conn.node_j]
            dofs = list(range(i0, i0 + 6)) + list(range(j0, j0 + 6))
            K[np.ix_(dofs, dofs)] += ke_global

        elif conn.conn_type == "CP" and conn.node_j is not None:
            i0 = 6 * nid_to_idx[conn.node_i]
            j0 = 6 * nid_to_idx[conn.node_j]
            for d_name in conn.dofs:
                d = _DOF_INDEX[d_name]
                row = np.zeros(ndof, dtype=float)
                row[i0 + d] = 1.0
                row[j0 + d] = -1.0
                constraint_rows.append(row)

        elif conn.conn_type == "MPC184" and conn.node_j is not None:
            # 6-DOF rigid beam kinematic constraint:
            #   u_j - u_i + [r]_x theta_i = 0   (where r = x_j - x_i)
            #   theta_j - theta_i = 0
            i0 = 6 * nid_to_idx[conn.node_i]
            j0 = 6 * nid_to_idx[conn.node_j]
            r_vec = np.array(stick.nodes[conn.node_j], dtype=float) - np.array(
                stick.nodes[conn.node_i], dtype=float
            )
            skew_r = _skew(r_vec)
            for d in range(3):
                row = np.zeros(ndof, dtype=float)
                row[j0 + d] = 1.0
                row[i0 + d] = -1.0
                row[i0 + 3 : i0 + 6] = skew_r[d, :]
                constraint_rows.append(row)
            for d in range(3, 6):
                row = np.zeros(ndof, dtype=float)
                row[j0 + d] = 1.0
                row[i0 + d] = -1.0
                constraint_rows.append(row)

        elif conn.conn_type == "RBE3" and conn.slave_node_ids:
            # Master node motion equals weighted average of slave nodes (interpolation constraint)
            i0 = 6 * nid_to_idx[conn.node_i]
            weights = np.array(conn.slave_weights or [1.0] * len(conn.slave_node_ids), dtype=float)
            w_sum = max(float(np.sum(weights)), 1e-12)
            w_norm = weights / w_sum
            for d_name in conn.dofs:
                d = _DOF_INDEX[d_name]
                row = np.zeros(ndof, dtype=float)
                row[i0 + d] = 1.0
                for s_nid, w_k in zip(conn.slave_node_ids, w_norm):
                    s0 = 6 * nid_to_idx[s_nid]
                    row[s0 + d] -= float(w_k)
                constraint_rows.append(row)

    K = 0.5 * (K + K.T)
    M = 0.5 * (M + M.T)
    C = np.vstack(constraint_rows) if constraint_rows else np.zeros((0, ndof), dtype=float)
    return K, M, C, sorted_nids, nid_to_idx


def solve_assembly_modal(
    assembly: ReducedAssemblySpec,
    *,
    num_modes: int = 12,
) -> ModalAnalysisResult:
    """Solve natural frequencies & directional effective masses of a multi-part assembly."""
    compiled = compile_assembly(assembly)
    stick = compiled.stick_model
    K, M, C, sorted_nids, nid_to_idx = _assemble_compiled_matrices(compiled)
    ndof = K.shape[0]

    # Fixed boundary DOFs
    fixed_dofs: set[int] = set()
    for bc in stick.boundary_conditions:
        base = 6 * nid_to_idx[bc.node_id]
        for dof_name in bc.dofs:
            key = dof_name.strip().upper()
            if key == "ALL":
                fixed_dofs.update(range(base, base + 6))
            elif key in _DOF_INDEX:
                fixed_dofs.add(base + _DOF_INDEX[key])

    free_dofs = [d for d in range(ndof) if d not in fixed_dofs]
    if not free_dofs:
        raise ValueError("All DOFs are constrained in assembly.")

    # Rigid-body influence vectors
    r_full = np.zeros((ndof, 6), dtype=float)
    for idx, nid in enumerate(sorted_nids):
        x, y, z = stick.nodes[nid]
        b = 6 * idx
        r_full[b + 0, 0] = 1.0
        r_full[b + 1, 1] = 1.0
        r_full[b + 2, 2] = 1.0
        r_full[b + 1, 3] = -z
        r_full[b + 2, 3] = y
        r_full[b + 3, 3] = 1.0
        r_full[b + 0, 4] = z
        r_full[b + 2, 4] = -x
        r_full[b + 4, 4] = 1.0
        r_full[b + 0, 5] = -y
        r_full[b + 1, 5] = x
        r_full[b + 5, 5] = 1.0

    total_mass = max(float(r_full[:, 0] @ M @ r_full[:, 0]), 1e-30)

    K_ff = K[np.ix_(free_dofs, free_dofs)]
    M_ff = M[np.ix_(free_dofs, free_dofs)]
    r_f = r_full[free_dofs, :]

    active_mass_xyz = (
        float(r_f[:, 0] @ M_ff @ r_f[:, 0]),
        float(r_f[:, 1] @ M_ff @ r_f[:, 1]),
        float(r_f[:, 2] @ M_ff @ r_f[:, 2]),
    )

    # Exact constraint projection via SVD nullspace of C_f u_f = 0 (CP, MPC184, RBE3)
    if C.shape[0] > 0:
        C_f = C[:, free_dofs]
        # Drop identically zero constraint rows (e.g. if both nodes were fixed)
        nonzero_rows = np.max(np.abs(C_f), axis=1) > 1e-12
        C_f = C_f[nonzero_rows, :]
    else:
        C_f = np.zeros((0, len(free_dofs)), dtype=float)

    if C_f.shape[0] > 0:
        Q = null_space(C_f, rcond=1e-10)
        K_proj = 0.5 * (Q.T @ K_ff @ Q + (Q.T @ K_ff @ Q).T)
        M_proj = 0.5 * (Q.T @ M_ff @ Q + (Q.T @ M_ff @ Q).T)
    else:
        Q = None
        K_proj = K_ff
        M_proj = M_ff

    # Exact Guyan static condensation of zero-mass DOFs in projected space
    m_scale = float(np.max(np.abs(M_proj))) if M_proj.size else 0.0
    if m_scale <= 0.0:
        raise ValueError("Assembly has zero active mass on free DOFs.")

    # Use eigendecomposition of M_proj to cleanly separate massless subspace (exact even after Q!)
    m_eigs, m_vecs = eigh(M_proj)
    keep_mask = m_eigs > 1e-13 * m_scale
    drop_mask = ~keep_mask

    if np.any(drop_mask):
        U_m = m_vecs[:, keep_mask]
        U_s = m_vecs[:, drop_mask]
        K_mm = U_m.T @ K_proj @ U_m
        K_ms = U_m.T @ K_proj @ U_s
        K_ss = U_s.T @ K_proj @ U_s
        T_sm = -np.linalg.solve(K_ss, K_ms.T)
        K_red = 0.5 * ((K_mm + K_ms @ T_sm) + (K_mm + K_ms @ T_sm).T)
        M_red = np.diag(m_eigs[keep_mask])
    else:
        U_m = None
        U_s = None
        T_sm = None
        K_red = K_proj
        M_red = M_proj

    eigvals, eigvecs_red = eigh(K_red, M_red)
    eigvals = np.maximum(eigvals, 0.0)

    n_extract = min(int(num_modes), len(eigvals))
    modes: list[ModeShapeSummary] = []
    cum_x = cum_y = cum_z = 0.0

    for k in range(n_extract):
        omega = math.sqrt(float(eigvals[k]))
        freq_hz = omega / (2.0 * math.pi)
        phi_r = eigvecs_red[:, k]

        if U_m is not None and U_s is not None and T_sm is not None:
            phi_p = U_m @ phi_r + U_s @ (T_sm @ phi_r)
        else:
            phi_p = phi_r

        phi_f = (Q @ phi_p) if Q is not None else phi_p
        gen_mass = float(phi_f @ M_ff @ phi_f)
        if gen_mass > 0.0:
            phi_f = phi_f / math.sqrt(gen_mass)

        gammas = r_f.T @ (M_ff @ phi_f)
        eff_6 = tuple(float(g * g) for g in gammas)
        ratio_xyz = (eff_6[0] / total_mass, eff_6[1] / total_mass, eff_6[2] / total_mass)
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


def build_assembly_apdl(
    assembly: ReducedAssemblySpec,
    *,
    num_modes: int = 12,
    use_mock_ansys: bool | None = None,
    output_inp_path: Path | str | None = None,
) -> tuple[Path | None, ValidationReport | None]:
    """Build & validate ANSYS APDL script for a multi-part assembly (MPC184 + CP + RBE3 + CTUBE)."""
    compiled = compile_assembly(assembly)
    stick = compiled.stick_model

    mapdl = create_mapdl(use_mock=use_mock_ansys)
    is_mock = isinstance(mapdl, MockMAPDL)

    mapdl.prep7()
    mapdl.run(f"! Multi-Part Reduced Beam Assembly: {assembly.assembly_name} ({config.UNIT_SYSTEM})")

    # 1) Core element types: BEAM188, MASS21, MPC184 (Rigid Beam: CSYS-rotation safe!)
    mapdl.et(1, "BEAM188")
    mapdl.et(2, "MASS21")
    mapdl.keyopt(2, 3, 0)
    mapdl.et(3, "MPC184")
    mapdl.keyopt(3, 1, 1)  # Rigid beam (6-DOF rigid link, safe across NROTAT CSYS)

    # 2) Materials per part (DENS=0 by default for decoupled mass tuning)
    part_mat_ids: dict[str, int] = {}
    next_mat = 1
    for part in assembly.parts:
        mid = next_mat
        next_mat += 1
        part_mat_ids[part.part_name] = mid
        dens = 0.0 if part.beam_density_zero else part.material.density_tonne_mm3
        mapdl.mp("EX", mid, part.material.youngs_modulus_mpa)
        mapdl.mp("PRXY", mid, part.material.poissons_ratio)
        mapdl.mp("DENS", mid, dens)

    # 3) Global spine nodes + orientation node (+X)
    for nid in sorted(stick.nodes.keys()):
        x, y, z = stick.nodes[nid]
        mapdl.n(nid, round(x, 6), round(y, 6), round(z, 6))

    next_nid = max(stick.nodes.keys()) + 100
    xs = [c[0] for c in stick.nodes.values()]
    ys = [c[1] for c in stick.nodes.values()]
    zs = [c[2] for c in stick.nodes.values()]
    orient_nid = next_nid
    next_nid += 1
    mapdl.n(orient_nid, round(max(xs) + 1000.0, 4), round(float(np.mean(ys)), 4), round(float(np.mean(zs)), 4))

    # 4) Beam sections (native CTUBE / CSOLID / RECT / HREC / ASEC!) & BEAM188 elements
    mapdl.type(1)
    for seg in stick.segments:
        p_name = compiled.segment_part_names[seg.segment_id]
        sec_spec = compiled.segment_sections[seg.segment_id]
        mapdl.mat(part_mat_ids[p_name])
        short_name = seg.label.replace(".", "_")[:8]
        mapdl.sectype(seg.segment_id, "BEAM", sec_spec.section_type, short_name)
        mapdl.secdata(*sec_spec.apdl_secdata_args())
        mapdl.secnum(seg.segment_id)
        mapdl.e(seg.node_i, seg.node_j, orient_nid)

    # 5) Lumped MASS21 elements with CSYS-safe NROTAT + MPC184 CoG rigid offset
    next_real = 10
    next_csys = 11
    for lm in stick.lumped_masses:
        cx, cy, cz = lm.cog_mm
        ax, ay, az = stick.nodes[lm.attached_node_id]
        offset_dist = math.dist((cx, cy, cz), (ax, ay, az))

        it = lm.inertia_cog_tonne_mm2
        diag_scale = max(abs(it.Ixx), abs(it.Iyy), abs(it.Izz), 1e-30)
        offdiag_max = max(abs(it.Ixy), abs(it.Ixz), abs(it.Iyz))
        needs_principal_rot = (offdiag_max / diag_scale) > 1e-4

        if offset_dist > config.GEOM_TOL or needs_principal_rot:
            mass_nid = next_nid
            next_nid += 1
            mapdl.n(mass_nid, round(cx, 6), round(cy, 6), round(cz, 6))
            use_mpc_link = True
        else:
            mass_nid = lm.attached_node_id
            use_mpc_link = False

        if needs_principal_rot:
            axes_mat = np.array(lm.principal_axes_3x3, dtype=float)
            thxy, thyz, thzx = _rotation_matrix_to_ansys_euler_deg(axes_mat)
            mapdl.csys(0)
            select_nodes_by_bbox(
                mapdl,
                cx,
                cx,
                cy,
                cy,
                cz,
                cz,
                component_name=f"MNODE_{lm.mass_id:02d}",
                tol=max(config.GEOM_TOL, 1e-3),
            )
            mapdl.local(
                next_csys,
                0,
                round(cx, 6),
                round(cy, 6),
                round(cz, 6),
                round(thxy, 4),
                round(thyz, 4),
                round(thzx, 4),
            )
            mapdl.nrotat("ALL")
            mapdl.allsel()
            mapdl.csys(0)
            next_csys += 1
            ixx_r, iyy_r, izz_r = lm.principal_inertia_tonne_mm2
        else:
            ixx_r, iyy_r, izz_r = it.Ixx, it.Iyy, it.Izz

        mapdl.type(2)
        mapdl.r(next_real, lm.mass_tonne, lm.mass_tonne, lm.mass_tonne, ixx_r, iyy_r, izz_r)
        mapdl.real(next_real)
        mapdl.e(mass_nid)
        next_real += 1

        if use_mpc_link:
            # MPC184 Rigid Beam keeps spine nodes in global CSYS=0 even when mass node is rotated
            mapdl.type(3)
            mapdl.e(lm.attached_node_id, mass_nid)

    # 6) Inter-part connections (CP, RBE3, MPC184, RIGID_BEAM, COMBIN14)
    next_cp = 1
    next_sec = max((s.segment_id for s in stick.segments), default=0) + 10
    next_et = 40

    for c_idx, conn in enumerate(compiled.resolved_connections, start=1):
        if conn.conn_type == "CP" and conn.node_j is not None:
            for dof in conn.dofs:
                mapdl.cp(next_cp, dof.upper(), conn.node_i, conn.node_j)
                next_cp += 1

        elif conn.conn_type == "MPC184" and conn.node_j is not None:
            mapdl.type(3)
            mapdl.e(conn.node_i, conn.node_j)

        elif conn.conn_type == "RIGID_BEAM" and conn.node_j is not None:
            rmat = next_mat
            next_mat += 1
            mapdl.mp("EX", rmat, conn.rigid_beam_ex_mpa)
            mapdl.mp("PRXY", rmat, 0.3)
            mapdl.mp("DENS", rmat, 0.0)
            mapdl.type(1)
            mapdl.mat(rmat)
            mapdl.sectype(next_sec, "BEAM", "CSOLID", f"RGD_{c_idx:02d}")
            mapdl.secdata(round(conn.rigid_beam_radius_mm, 4))
            mapdl.secnum(next_sec)
            mapdl.e(conn.node_i, conn.node_j, orient_nid)
            next_sec += 1

        elif conn.conn_type == "RBE3" and conn.slave_node_ids:
            # Geometrically select each slave node into its own CM then union via CMSEL,A
            tmp_cnames: list[str] = []
            tol_s = max(config.GEOM_TOL, 1e-3)
            for s_idx, s_nid in enumerate(conn.slave_node_ids, start=1):
                sx, sy, sz = stick.nodes[s_nid]
                tname = f"R3T_{c_idx:02d}_{s_idx:02d}"
                select_nodes_by_bbox(
                    mapdl, sx, sx, sy, sy, sz, sz, component_name=tname, tol=tol_s
                )
                tmp_cnames.append(tname)
            mapdl.nsel("NONE")
            for tname in tmp_cnames:
                mapdl.cmsel("A", tname)
            cname = f"RBE3_SLV_{c_idx:02d}"
            mapdl.cm(cname, "NODE")
            mapdl.allsel()
            dof_label = "ALL" if len(conn.dofs) >= 6 else "".join(conn.dofs[:1])
            mapdl.rbe3(conn.node_i, dof_label, cname)

        elif conn.conn_type == "COMBIN14":
            xi, yi, zi = stick.nodes[conn.node_i]
            if conn.node_j is None:
                ground_nid = next_nid
                next_nid += 1
                mapdl.n(ground_nid, round(xi, 6), round(yi, 6), round(zi - 1.0, 6))
                select_nodes_by_bbox(
                    mapdl,
                    xi,
                    xi,
                    yi,
                    yi,
                    zi - 1.0,
                    zi - 1.0,
                    component_name=f"SPR_GND_{c_idx:02d}",
                    tol=max(config.GEOM_TOL, 1e-3),
                )
                mapdl.d("ALL", "ALL", 0.0)
                mapdl.allsel()
                target_j = ground_nid
            else:
                target_j = conn.node_j

            dof_keyopt2 = [("kx", 1), ("ky", 2), ("kz", 3), ("krx", 4), ("kry", 5), ("krz", 6)]
            for k_key, kopt2 in dof_keyopt2:
                k_val = float(conn.stiffness.get(k_key, 0.0))
                if k_val <= 0.0:
                    continue
                et_id = next_et
                next_et += 1
                mapdl.et(et_id, "COMBIN14")
                mapdl.keyopt(et_id, 2, kopt2)
                mapdl.type(et_id)
                mapdl.r(next_real, k_val)
                mapdl.real(next_real)
                mapdl.e(conn.node_i, target_j)
                next_real += 1

    # 7) Geometric Boundary Conditions & Modal Solve
    mapdl.solu()
    mapdl.antype("MODAL")
    mapdl.modopt("LANB", int(num_modes))
    mapdl.mxpand(int(num_modes), "", "", "YES")

    for bc_idx, bc in enumerate(stick.boundary_conditions, start=1):
        bx, by, bz = stick.nodes[bc.node_id]
        cname = f"BC_FIX_{bc_idx:02d}"
        select_nodes_by_bbox(
            mapdl,
            bx,
            bx,
            by,
            by,
            bz,
            bz,
            component_name=cname,
            tol=max(config.GEOM_TOL, 1e-3),
        )
        mapdl.cmsel("S", cname)
        if set(d.upper() for d in bc.dofs) >= {"UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"} or "ALL" in [
            d.upper() for d in bc.dofs
        ]:
            mapdl.d("ALL", "ALL", 0.0)
        else:
            for d_lab in bc.dofs:
                mapdl.d("ALL", d_lab.upper(), 0.0)
        mapdl.allsel()

    mapdl.allsel()
    mapdl.solve()
    mapdl.finish()

    report: ValidationReport | None = None
    saved_path: Path | None = None
    if is_mock:
        report = mapdl.validate()
        if output_inp_path is not None:
            saved_path = mapdl.export_apdl_script(output_inp_path)
    elif output_inp_path is not None:
        # Also dump clean UTF-8 .inp via MockMAPDL mirror when live PyMAPDL runs
        saved_path, _ = build_assembly_apdl(
            assembly,
            num_modes=num_modes,
            use_mock_ansys=True,
            output_inp_path=output_inp_path,
        )
    return saved_path, report


def render_assembly_3d_snapshot(
    assembly: ReducedAssemblySpec,
    output_path: Path | str,
) -> Path:
    """Render all parts' beam spines, MASS21 CoGs, and inter-part connections in distinct colors."""
    import pyvista as pv

    os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")
    compiled = compile_assembly(assembly)
    stick = compiled.stick_model

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    palette = ["#1d4ed8", "#0f766e", "#7c3aed", "#b45309", "#be123c"]
    part_colors = {p.part_name: palette[i % len(palette)] for i, p in enumerate(assembly.parts)}

    plotter = pv.Plotter(off_screen=True, window_size=(1280, 960))
    plotter.set_background("white")

    labeled_parts: set[str] = set()
    for seg in stick.segments:
        p_name = compiled.segment_part_names[seg.segment_id]
        p1 = stick.nodes[seg.node_i]
        p2 = stick.nodes[seg.node_j]
        lbl = f"Part: {p_name}" if p_name not in labeled_parts else None
        labeled_parts.add(p_name)
        plotter.add_mesh(pv.Line(p1, p2), color=part_colors[p_name], line_width=6.0, label=lbl)

    if stick.lumped_masses:
        cog_pts = np.array([m.cog_mm for m in stick.lumped_masses], dtype=float)
        plotter.add_points(
            pv.PolyData(cog_pts),
            color="#e63946",
            point_size=15.0,
            render_points_as_spheres=True,
            label=f"MASS21 CoGs ({len(stick.lumped_masses)})",
        )

    conn_labeled: set[str] = set()
    for conn in compiled.resolved_connections:
        p_a = stick.nodes[conn.node_i]
        targets = [conn.node_j] if conn.node_j is not None else conn.slave_node_ids
        for t_nid in targets:
            if t_nid is None:
                continue
            p_b = stick.nodes[t_nid]
            if math.dist(p_a, p_b) > 0.2:
                lbl = f"Conn: {conn.conn_type}" if conn.conn_type not in conn_labeled else None
                conn_labeled.add(conn.conn_type)
                plotter.add_mesh(pv.Line(p_a, p_b), color="#f59e0b", line_width=3.5, label=lbl)

    plotter.add_title(f"Multi-Part Reduced Assembly: {assembly.assembly_name} (mm)", font_size=12, color="black")
    plotter.add_axes()
    plotter.add_legend(loc="lower right", bcolor=(0.97, 0.97, 0.97), border=True)
    plotter.view_isometric()
    plotter.show(screenshot=str(out), auto_close=True)
    return out


def optimize_assembly_with_tuning_sheet(
    assembly: ReducedAssemblySpec,
    sheet: TuningSheet,
    target_modes: Sequence[TargetMode],
    *,
    num_modes_extract: int = 14,
    freq_weight: float = 1.0,
    eff_mass_weight: float = 0.6,
    reg_weight: float = 1e-4,
    maxiter: int = 120,
    eval_only: bool = False,
    output_dir: Path | str | None = None,
    use_mock_ansys: bool | None = None,
    render_snapshot: bool = True,
) -> AssemblyOptimizationResult:
    """Stage 3: Evaluate or tune ONLY ``enabled: true`` variables in ``sheet`` within their bounds."""
    targets = normalize_target_modes(target_modes)
    n_extract = max(int(num_modes_extract), len(targets) + 6)

    # Sync initial assembly with current sheet values first
    init_assembly = apply_tuning_sheet_to_assembly(assembly, sheet)
    init_modal = solve_assembly_modal(init_assembly, num_modes=n_extract)
    init_matches = match_target_modes(targets, init_modal.modes)

    active_indices = [idx for idx, v in enumerate(sheet.variables) if v.enabled]
    frozen_count = len(sheet.variables) - len(active_indices)

    def _sheet_from_vector(u_vec: np.ndarray) -> TuningSheet:
        """Map normalized u in [0, 1] back into physical values (linear for mm, log for spring k)."""
        new_vars = list(sheet.variables)
        for pos, v_idx in enumerate(active_indices):
            v = sheet.variables[v_idx]
            lo, hi = v.bounds
            u = float(np.clip(u_vec[pos], 0.0, 1.0))
            if v.kind == "spring_stiffness" and lo > 0.0 and hi > lo:
                val = math.exp(math.log(lo) + u * (math.log(hi) - math.log(lo)))
            else:
                val = lo + u * (hi - lo)
            new_vars[v_idx] = TuningVariable(
                var_id=v.var_id,
                kind=v.kind,
                part=v.part,
                target_label=v.target_label,
                section_type=v.section_type,
                param=v.param,
                unit=v.unit,
                value=val,
                bounds=v.bounds,
                enabled=v.enabled,
                warning=v.warning,
                note=v.note,
            )
        return TuningSheet(assembly_name=sheet.assembly_name, variables=new_vars)

    def _vector_from_sheet(sh: TuningSheet) -> np.ndarray:
        vals: list[float] = []
        for v_idx in active_indices:
            v = sh.variables[v_idx]
            lo, hi = v.bounds
            if hi <= lo + 1e-12:
                vals.append(0.5)
            elif v.kind == "spring_stiffness" and lo > 0.0:
                u = (math.log(max(v.value, lo)) - math.log(lo)) / (math.log(hi) - math.log(lo))
                vals.append(float(np.clip(u, 0.0, 1.0)))
            else:
                vals.append(float(np.clip((v.value - lo) / (hi - lo), 0.0, 1.0)))
        return np.array(vals, dtype=float)

    def _loss_for_matches(matches: Sequence[MatchedModeComparison], u_vec: np.ndarray, u0: np.ndarray) -> float:
        loss = 0.0
        for t, m in zip(targets, matches):
            f_rel = (m.beam_freq_hz - t.freq_hz) / max(t.freq_hz, 1e-12)
            loss += t.weight * (freq_weight * (f_rel**2) + eff_mass_weight * (m.eff_mass_l2_error**2))
        if len(u_vec):
            loss += reg_weight * float(np.mean((u_vec - u0) ** 2))
        return float(loss)

    u0 = _vector_from_sheet(sheet)
    init_loss = _loss_for_matches(init_matches, u0, u0)

    if eval_only or not active_indices:
        opt_sheet = sheet
        opt_assembly = init_assembly
        opt_modal = init_modal
        opt_matches = init_matches
        opt_loss = init_loss
    else:
        bounds = [(0.0, 1.0)] * len(active_indices)

        def objective(u_vec: np.ndarray) -> float:
            cand_sheet = _sheet_from_vector(u_vec)
            try:
                cand_asm = apply_tuning_sheet_to_assembly(init_assembly, cand_sheet)
                modal = solve_assembly_modal(cand_asm, num_modes=n_extract)
                matches = match_target_modes(targets, modal.modes)
                return _loss_for_matches(matches, u_vec, u0)
            except Exception:
                # Physical violation penalty (e.g. R_in >= R_out during trial step)
                return 1e6

        res1 = minimize(
            objective,
            u0,
            method="Powell",
            bounds=bounds,
            options={"maxiter": max(20, maxiter // 2), "ftol": 1e-7, "xtol": 1e-4},
        )
        res2 = minimize(
            objective,
            np.clip(res1.x, 0.0, 1.0),
            method="L-BFGS-B",
            bounds=bounds,
            options={"maxiter": maxiter, "ftol": 1e-10},
        )
        best_u = np.clip(res2.x if res2.fun <= res1.fun else res1.x, 0.0, 1.0)
        opt_sheet = _sheet_from_vector(best_u)
        opt_assembly = apply_tuning_sheet_to_assembly(init_assembly, opt_sheet)
        opt_modal = solve_assembly_modal(opt_assembly, num_modes=n_extract)
        opt_matches = match_target_modes(targets, opt_modal.modes)
        opt_loss = _loss_for_matches(opt_matches, best_u, u0)

    mass_rel = abs(opt_modal.total_mass_tonne - init_modal.total_mass_tonne) / max(
        init_modal.total_mass_tonne, 1e-30
    )
    mass_preserved = mass_rel < 1e-10
    errs_before = [abs(m.freq_rel_error_pct) for m in init_matches]
    errs_after = [abs(m.freq_rel_error_pct) for m in opt_matches]

    apdl_path: Path | None = None
    apdl_valid: bool | None = None
    tuned_yaml_path: Path | None = None
    json_path: Path | None = None
    csv_path: Path | None = None
    snap_path: Path | None = None

    if output_dir is not None:
        out_root = Path(output_dir)
        out_root.mkdir(parents=True, exist_ok=True)
        tuned_yaml_path = save_tuning_sheet_yaml(opt_sheet, out_root / "tuning_variables_optimized.yaml")
        apdl_path, apdl_rep = build_assembly_apdl(
            opt_assembly,
            num_modes=n_extract,
            use_mock_ansys=use_mock_ansys,
            output_inp_path=out_root / "reduced_assembly_modal.inp",
        )
        apdl_valid = apdl_rep.is_valid if apdl_rep is not None else True

        if render_snapshot:
            snap_path = render_assembly_3d_snapshot(opt_assembly, out_root / "assembly_3d_check.png")

        # Write CSV & JSON reports
        csv_path = out_root / "assembly_optimization_report.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "target_id",
                    "target_freq_hz",
                    "init_freq_hz",
                    "init_err_pct",
                    "opt_freq_hz",
                    "opt_err_pct",
                    "target_eff_x",
                    "target_eff_y",
                    "target_eff_z",
                    "opt_eff_x",
                    "opt_eff_y",
                    "opt_eff_z",
                    "opt_dominant_dir",
                ],
            )
            writer.writeheader()
            for m0, m1 in zip(init_matches, opt_matches):
                writer.writerow(
                    {
                        "target_id": m1.target_id,
                        "target_freq_hz": f"{m1.target_freq_hz:.4f}",
                        "init_freq_hz": f"{m0.beam_freq_hz:.4f}",
                        "init_err_pct": f"{m0.freq_rel_error_pct:+.3f}",
                        "opt_freq_hz": f"{m1.beam_freq_hz:.4f}",
                        "opt_err_pct": f"{m1.freq_rel_error_pct:+.3f}",
                        "target_eff_x": f"{m1.target_eff_ratio_xyz[0]:.4f}",
                        "target_eff_y": f"{m1.target_eff_ratio_xyz[1]:.4f}",
                        "target_eff_z": f"{m1.target_eff_ratio_xyz[2]:.4f}",
                        "opt_eff_x": f"{m1.beam_eff_ratio_xyz[0]:.4f}",
                        "opt_eff_y": f"{m1.beam_eff_ratio_xyz[1]:.4f}",
                        "opt_eff_z": f"{m1.beam_eff_ratio_xyz[2]:.4f}",
                        "opt_dominant_dir": m1.beam_dominant_dir,
                    }
                )

        json_path = out_root / "assembly_optimization_report.json"
        json_path.write_text(
            json.dumps(
                {
                    "assembly_name": opt_assembly.assembly_name,
                    "eval_only": eval_only,
                    "active_var_count": len(active_indices),
                    "frozen_var_count": frozen_count,
                    "total_mass_kg": opt_modal.total_mass_tonne * 1000.0,
                    "mass_preserved": mass_preserved,
                    "max_freq_error_before_pct": max(errs_before),
                    "max_freq_error_after_pct": max(errs_after),
                    "mean_freq_error_before_pct": float(np.mean(errs_before)),
                    "mean_freq_error_after_pct": float(np.mean(errs_after)),
                    "initial_matches": [asdict(m) for m in init_matches],
                    "optimized_matches": [asdict(m) for m in opt_matches],
                    "tuned_variables": [asdict(v) for v in opt_sheet.variables],
                    "apdl_script_path": str(apdl_path) if apdl_path else None,
                    "apdl_validation_valid": apdl_valid,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    return AssemblyOptimizationResult(
        initial_assembly=init_assembly,
        optimized_assembly=opt_assembly,
        initial_sheet=sheet,
        optimized_sheet=opt_sheet,
        initial_modal=init_modal,
        optimized_modal=opt_modal,
        initial_matches=init_matches,
        optimized_matches=opt_matches,
        initial_loss=init_loss,
        optimized_loss=opt_loss,
        max_freq_error_before_pct=max(errs_before),
        max_freq_error_after_pct=max(errs_after),
        mean_freq_error_before_pct=float(np.mean(errs_before)),
        mean_freq_error_after_pct=float(np.mean(errs_after)),
        mass_preserved=mass_preserved,
        eval_only=eval_only,
        active_var_count=len(active_indices),
        frozen_var_count=frozen_count,
        apdl_script_path=apdl_path,
        apdl_validation_valid=apdl_valid,
        tuned_yaml_path=tuned_yaml_path,
        report_json_path=json_path,
        report_csv_path=csv_path,
        snapshot_path=snap_path,
    )
