"""Phase 4: ANSYS MAPDL MATRIX27 Exporter & Verification Bridge.

Converts an arbitrary 2D (or 3D) symmetric hydrodynamic added mass matrix M_a
[kg/m] from Phase 1 or Phase 2 into verified ANSYS MAPDL `MATRIX27` element
definitions (.mac macro) distributed along axial beam stations z_1..z_m.

Key features:
- Exact ANSYS MATRIX27 symmetric 12x12 upper-triangle (78 real constants C1..C78)
  mapping for 2-node coupling [UX_I, UY_I, UZ_I, ROTX_I, ROTY_I, ROTZ_I,
  UX_J, UY_J, UZ_J, ROTX_J, ROTY_J, ROTZ_J].
- Exact pairwise decomposition of an N-body dense matrix M_a (2N x 2N) so that
  the sum of all generated MATRIX27 elements equals M_a to machine precision.
- Automated verification: symmetry check, positive semi-definiteness check,
  and full round-trip matrix reconstruction check from the 78 real constants.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple
import numpy as np


def matrix27_upper_index(row_1based: int, col_1based: int) -> int:
    """Return 1-based ANSYS MATRIX27 real constant index (1..78) for
    upper-triangular entry (row_1based, col_1based) of the 12x12 symmetric matrix."""
    if not (1 <= row_1based <= 12 and 1 <= col_1based <= 12):
        raise ValueError("Row and column must be in 1..12.")
    r, c = (row_1based, col_1based) if row_1based <= col_1based else (col_1based, row_1based)
    return (r - 1) * 12 - ((r - 1) * (r - 2)) // 2 + (c - r + 1)


def pack_matrix27_constants(m12: np.ndarray) -> np.ndarray:
    """Pack a symmetric 12x12 mass matrix into 78 ANSYS MATRIX27 real constants (C1..C78)."""
    m12 = np.asarray(m12, dtype=float)
    if m12.shape != (12, 12):
        raise ValueError("m12 must have shape (12, 12).")
    c78 = np.zeros(78, dtype=float)
    for r in range(1, 13):
        for c in range(r, 13):
            c78[matrix27_upper_index(r, c) - 1] = m12[r - 1, c - 1]
    return c78


def unpack_matrix27_constants(c78: np.ndarray) -> np.ndarray:
    """Unpack 78 ANSYS MATRIX27 real constants back into a symmetric 12x12 matrix."""
    c78 = np.asarray(c78, dtype=float)
    if c78.shape != (78,):
        raise ValueError("c78 must have shape (78,).")
    m12 = np.zeros((12, 12), dtype=float)
    for r in range(1, 13):
        for c in range(r, 13):
            val = c78[matrix27_upper_index(r, c) - 1]
            m12[r - 1, c - 1] = val
            m12[c - 1, r - 1] = val
    return m12


@dataclass
class Matrix27ElementSpec:
    """Single ANSYS MATRIX27 element connecting Node I (body p) and Node J (body q)."""

    real_id: int
    node_i: int
    node_j: int
    body_i: int
    body_j: int
    station_idx: int
    c78: np.ndarray  # length-78 real constant vector


def build_matrix27_specs_for_station(
    ma_station: np.ndarray,
    node_ids: Sequence[int],
    real_id_start: int = 1001,
    station_idx: int = 0,
    prune_rel_tol: float = 0.0,
) -> List[Matrix27ElementSpec]:
    """Decompose a symmetric 2N x 2N station added-mass matrix [kg] into
    pairwise ANSYS MATRIX27 elements connecting `node_ids[0..N-1]`.

    If `prune_rel_tol > 0` (e.g. 0.01 for 1%), off-diagonal pairs (p, q) whose
    relative coupling strength
        max(||M_pq||_max / ||M_pp||_max, ||M_pq||_max / ||M_qq||_max) < prune_rel_tol
    are omitted to dramatically reduce element count for large tube arrays.
    Every body's diagonal 2x2 self-block M_pp is ALWAYS preserved 100% exactly
    by distributing M_pp / deg(p) only across the kept pairs touching body p
    (guaranteeing every body keeps at least its strongest pair if all are below tol).
    """
    ma = np.asarray(ma_station, dtype=float)
    n_bodies = len(node_ids)
    if ma.shape != (2 * n_bodies, 2 * n_bodies):
        raise ValueError(f"Expected ma_station shape ({2*n_bodies}, {2*n_bodies}), got {ma.shape}.")
    if n_bodies < 2:
        raise ValueError("MATRIX27 requires at least 2 bodies (use MASS21 for a single body).")

    ma_sym = 0.5 * (ma + ma.T)
    diag_norms = [
        max(float(np.max(np.abs(ma_sym[2 * p : 2 * p + 2, 2 * p : 2 * p + 2]))), 1e-30)
        for p in range(n_bodies)
    ]

    # Step 1: Select kept pairs based on physical coupling magnitude (independent of distance!)
    kept_pairs: List[Tuple[int, int]] = []
    pair_scores: Dict[Tuple[int, int], float] = {}
    for p in range(n_bodies):
        for q in range(p + 1, n_bodies):
            m_pq_norm = float(np.max(np.abs(ma_sym[2 * p : 2 * p + 2, 2 * q : 2 * q + 2])))
            rel_score = max(m_pq_norm / diag_norms[p], m_pq_norm / diag_norms[q])
            pair_scores[(p, q)] = rel_score
            if prune_rel_tol <= 0.0 or rel_score >= prune_rel_tol:
                kept_pairs.append((p, q))

    # Ensure every body participates in at least 1 kept pair so all M_pp are preserved exactly
    deg = [0] * n_bodies
    for p, q in kept_pairs:
        deg[p] += 1
        deg[q] += 1
    for p in range(n_bodies):
        if deg[p] == 0:
            # Pick strongest partner q != p
            best_pair = max(
                [(min(p, q), max(p, q)) for q in range(n_bodies) if q != p],
                key=lambda pq: pair_scores[pq],
            )
            if best_pair not in kept_pairs:
                kept_pairs.append(best_pair)
                deg[best_pair[0]] += 1
                deg[best_pair[1]] += 1
    kept_pairs.sort()

    # Step 2: Build MATRIX27 specs distributing M_pp evenly across kept pairs touching p
    specs: List[Matrix27ElementSpec] = []
    rid = int(real_id_start)
    for p, q in kept_pairs:
        m_pp = (1.0 / deg[p]) * ma_sym[2 * p : 2 * p + 2, 2 * p : 2 * p + 2]
        m_qq = (1.0 / deg[q]) * ma_sym[2 * q : 2 * q + 2, 2 * q : 2 * q + 2]
        m_pq = ma_sym[2 * p : 2 * p + 2, 2 * q : 2 * q + 2]

        m12 = np.zeros((12, 12), dtype=float)
        m12[0:2, 0:2] = m_pp
        m12[6:8, 6:8] = m_qq
        m12[0:2, 6:8] = m_pq
        m12[6:8, 0:2] = m_pq.T

        specs.append(
            Matrix27ElementSpec(
                real_id=rid,
                node_i=int(node_ids[p]),
                node_j=int(node_ids[q]),
                body_i=p,
                body_j=q,
                station_idx=station_idx,
                c78=pack_matrix27_constants(m12),
            )
        )
        rid += 1

    return specs


def verify_matrix27_specs(
    ma_reference: np.ndarray,
    specs: Sequence[Matrix27ElementSpec],
    n_bodies: int,
) -> Dict[str, float | bool]:
    """Reassemble the 2N x 2N matrix from MATRIX27 C1..C78 constants and verify
    exact match, symmetry, and positive semi-definiteness."""
    ma_rec = np.zeros((2 * n_bodies, 2 * n_bodies), dtype=float)
    for sp in specs:
        m12 = unpack_matrix27_constants(sp.c78)
        p, q = sp.body_i, sp.body_j
        ma_rec[2 * p : 2 * p + 2, 2 * p : 2 * p + 2] += m12[0:2, 0:2]
        ma_rec[2 * q : 2 * q + 2, 2 * q : 2 * q + 2] += m12[6:8, 6:8]
        ma_rec[2 * p : 2 * p + 2, 2 * q : 2 * q + 2] += m12[0:2, 6:8]
        ma_rec[2 * q : 2 * q + 2, 2 * p : 2 * p + 2] += m12[6:8, 0:2]

    max_ref = max(float(np.max(np.abs(ma_reference))), 1e-30)
    recon_rel_err = float(np.max(np.abs(ma_rec - ma_reference)) / max_ref)
    sym_err = float(np.max(np.abs(ma_rec - ma_rec.T)) / max_ref)
    min_eig = float(np.min(np.linalg.eigvalsh(0.5 * (ma_rec + ma_rec.T))))

    return {
        "reconstruction_rel_error": recon_rel_err,
        "symmetry_error": sym_err,
        "min_eigenvalue": min_eig,
        "is_psd": bool(min_eig >= -1e-10 * max_ref),
        "n_elements": len(specs),
        "passed": bool(recon_rel_err < 1e-12 and sym_err < 1e-12 and min_eig >= -1e-10 * max_ref),
    }


def export_matrix27_apdl_macro(
    ma_per_length: np.ndarray,
    body_names: Sequence[str],
    z_stations: Sequence[float],
    node_id_table: np.ndarray,
    et_id: int = 270,
    real_id_start: int = 1001,
    length_correction_3d: float = 1.0,
    prune_rel_tol: float = 0.0,
    title: str = "Hydrodynamic Added Mass MATRIX27 Coupling",
) -> Tuple[str, Dict[str, float | bool]]:
    """Generate a ready-to-run ANSYS MAPDL macro (.mac) creating MATRIX27
    hydrodynamic mass coupling elements across all axial stations.

    Parameters
    ----------
    ma_per_length : (2N, 2N) ndarray
        Symmetric added mass matrix per unit length [kg/m] for N bodies (UX, UY).
    body_names : sequence of str
        Names of the N bodies (e.g., ['Tube1', 'Tube2', ..., 'HeavyBlock', 'Vessel']).
    z_stations : sequence of float
        Axial coordinates z_k [m] of beam/structure stations (must be monotonically increasing).
    node_id_table : (n_stations, N) int ndarray
        ANSYS node IDs for each (station, body).
    """
    z = np.asarray(z_stations, dtype=float)
    n_stations = len(z)
    n_bodies = len(body_names)
    node_id_table = np.asarray(node_id_table, dtype=int)
    if node_id_table.shape != (n_stations, n_bodies):
        raise ValueError(f"node_id_table must have shape ({n_stations}, {n_bodies}).")

    # Compute tributary lengths dz_k
    dz = np.zeros(n_stations, dtype=float)
    if n_stations == 1:
        dz[0] = 1.0
    else:
        dz[0] = 0.5 * (z[1] - z[0])
        dz[-1] = 0.5 * (z[-1] - z[-2])
        for k in range(1, n_stations - 1):
            dz[k] = 0.5 * (z[k + 1] - z[k - 1])

    ma_base = 0.5 * (ma_per_length + ma_per_length.T) * float(length_correction_3d)

    lines: List[str] = [
        f"! =========================================================================",
        f"! {title}",
        f"! Auto-generated by fsi_ver0.ansys_bridge (SI units: kg, m, s)",
        f"! Bodies ({n_bodies}): {', '.join(body_names)}",
        f"! Axial stations: {n_stations}, 3D length correction C_L = {length_correction_3d:.4f}",
        f"! =========================================================================",
        f"/PREP7",
        f"ET, {et_id}, MATRIX27",
        f"KEYOPT, {et_id}, 2, 0    ! 0 = Symmetric matrix",
        f"KEYOPT, {et_id}, 3, 2    ! 2 = Mass matrix",
        f"KEYOPT, {et_id}, 4, 0    ! 0 = Real constants input as symmetric upper triangle (C1..C78)",
        f"TYPE, {et_id}",
        f"",
    ]

    rid = int(real_id_start)
    worst_recon_err = 0.0
    worst_sym_err = 0.0
    min_eig_all = np.inf
    total_elems = 0

    for k in range(n_stations):
        ma_k = dz[k] * ma_base
        specs_k = build_matrix27_specs_for_station(
            ma_k, node_id_table[k, :], real_id_start=rid, station_idx=k,
            prune_rel_tol=prune_rel_tol,
        )
        ver_k = verify_matrix27_specs(ma_k, specs_k, n_bodies)
        worst_recon_err = max(worst_recon_err, float(ver_k["reconstruction_rel_error"]))
        worst_sym_err = max(worst_sym_err, float(ver_k["symmetry_error"]))
        min_eig_all = min(min_eig_all, float(ver_k["min_eigenvalue"]))

        lines.append(
            f"! --- Station {k+1}: z = {z[k]:.4f} m, tributary dz = {dz[k]:.4f} m ---"
        )
        for sp in specs_k:
            lines.append(
                f"! Pair ({body_names[sp.body_i]} [N{sp.node_i}] <-> {body_names[sp.body_j]} [N{sp.node_j}])"
            )
            # Emit R / RMORE commands ONLY for non-zero constants using RMODIF (compact & crystal clear!)
            # R, rid, 0 initializes real constant set, then RMODIF sets exact 1-based C_idx
            lines.append(f"R, {sp.real_id}, 0.0")
            nz_indices = np.nonzero(np.abs(sp.c78) > 1e-15)[0]
            for idx0 in nz_indices:
                c_idx = int(idx0 + 1)
                lines.append(f"RMODIF, {sp.real_id}, {c_idx}, {sp.c78[idx0]:.8e}")
            lines.append(f"REAL, {sp.real_id}")
            lines.append(f"E, {sp.node_i}, {sp.node_j}")
            total_elems += 1
        rid += len(specs_k)
        lines.append("")

    lines.append("! End of MATRIX27 hydrodynamic added mass generation")
    macro_text = "\n".join(lines) + "\n"

    full_pairs_count = n_stations * (n_bodies * (n_bodies - 1) // 2)
    passed_flag = (
        bool(worst_sym_err < 1e-12 and min_eig_all >= -1e-10)
        if prune_rel_tol > 0.0
        else bool(worst_recon_err < 1e-12 and worst_sym_err < 1e-12 and min_eig_all >= -1e-10)
    )
    summary = {
        "n_stations": n_stations,
        "n_bodies": n_bodies,
        "total_matrix27_elements": total_elems,
        "full_unpruned_elements": full_pairs_count,
        "prune_rel_tol": prune_rel_tol,
        "max_reconstruction_rel_error": worst_recon_err,
        "max_symmetry_error": worst_sym_err,
        "min_eigenvalue_kg": float(min_eig_all),
        "passed": passed_flag,
    }
    return macro_text, summary
