"""ANSYS Dry Mode -> Wet Mode Modal Projection Bridge (0.1s Wet Modal Prediction).

Given:
- Dry mass-normalized structural modes Phi_dry (n_wet_dofs, n_modes) and dry
  natural frequencies f_dry [Hz] exported from ANY 3D ANSYS dry modal run
  (curved pipes, elbows, brackets, shells, solids — no fluid mesh needed!), AND
- Hydrodynamic added mass matrix M_a (n_wet_dofs, n_wet_dofs) on those wet DOFs,

projects the fluid added mass into the dry modal subspace:
    K_modal = diag((2*pi*f_dry)^2)
    M_modal_wet = I + Phi_dry^T @ M_a @ Phi_dry
and solves the tiny (n_modes x n_modes) symmetric generalized eigenvalue problem
    K_modal * q = omega_wet^2 * M_modal_wet * q
in milliseconds to obtain exact coupled wet frequencies and wet mode shapes
Phi_wet = Phi_dry @ q!
"""

from __future__ import annotations

import csv
from typing import Dict, Tuple
import numpy as np
from scipy.linalg import eigh


def project_dry_to_wet_modes(
    dry_freqs_hz: np.ndarray,
    phi_dry: np.ndarray,
    ma_matrix: np.ndarray,
) -> Dict[str, np.ndarray | float]:
    """Solve wet eigenmodes by projecting M_a onto mass-normalized dry modes.

    Parameters
    ----------
    dry_freqs_hz : (n_modes,) ndarray
        Dry natural frequencies [Hz] (must be > 0).
    phi_dry : (n_wet_dofs, n_modes) ndarray
        Mass-normalized dry mode shape matrix at the wet DOFs
        (standard ANSYS `MODOPT, LANB` output: Phi^T M_s Phi = I).
    ma_matrix : (n_wet_dofs, n_wet_dofs) ndarray
        Symmetric added mass matrix [consistent mass units with phi_dry].
    """
    f_dry = np.asarray(dry_freqs_hz, dtype=float)
    phi = np.asarray(phi_dry, dtype=float)
    ma = 0.5 * (np.asarray(ma_matrix, dtype=float) + np.asarray(ma_matrix, dtype=float).T)

    if phi.ndim != 2 or phi.shape[1] != len(f_dry):
        raise ValueError("phi_dry must have shape (n_wet_dofs, len(dry_freqs_hz)).")
    if ma.shape != (phi.shape[0], phi.shape[0]):
        raise ValueError(f"ma_matrix shape {ma.shape} does not match phi_dry rows {phi.shape[0]}.")

    n_modes = len(f_dry)
    omega_dry = 2.0 * np.pi * f_dry
    K_mod = np.diag(omega_dry**2)
    M_a_mod = phi.T @ ma @ phi
    M_a_mod = 0.5 * (M_a_mod + M_a_mod.T)
    M_wet_mod = np.eye(n_modes) + M_a_mod

    eigvals, q_vecs = eigh(K_mod, M_wet_mod)
    eigvals = np.maximum(eigvals, 0.0)
    f_wet = np.sqrt(eigvals) / (2.0 * np.pi)
    phi_wet = phi @ q_vecs

    return {
        "dry_freqs_hz": f_dry,
        "wet_freqs_hz": f_wet,
        "freq_drop_pct": 100.0 * (1.0 - f_wet / np.maximum(f_dry, 1e-12)),
        "modal_mixing_Q": q_vecs,
        "phi_wet": phi_wet,
        "M_wet_modal": M_wet_mod,
    }


def load_dry_modes_csv(
    freqs_csv: str,
    phi_csv: str,
) -> Tuple[np.ndarray, np.ndarray]:
    """Load dry frequencies (1 column Hz) and mass-normalized mode shapes (n_dofs x n_modes)
    exported from ANSYS POST1."""
    freqs = []
    with open(freqs_csv, "r", encoding="utf-8") as f:
        for row in csv.reader(f):
            if not row or row[0].strip().startswith("#"):
                continue
            try:
                freqs.append(float(row[0]))
            except ValueError:
                continue  # skip header

    rows = []
    with open(phi_csv, "r", encoding="utf-8") as f:
        for row in csv.reader(f):
            if not row or row[0].strip().startswith("#"):
                continue
            try:
                rows.append([float(x) for x in row])
            except ValueError:
                continue  # skip header

    return np.asarray(freqs, dtype=float), np.asarray(rows, dtype=float)
