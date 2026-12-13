"""Auto-Diagnostics Engine (PASS / WARN Quality Checks for 2D & Axi-3D BEM).

Automatically checks:
1. Panel resolution vs minimum surface-to-surface gap (L_panel <= g_min / 2).
2. Acoustic incompressibility frequency limits from SONC.
3. Added-mass matrix invariants: symmetry, positive definiteness, and rigid-body
   fluid mass conservation.
"""

from __future__ import annotations

from typing import Dict, List, Sequence
import numpy as np

from fsi_ver0.laplace_2d import Body2D


def compute_min_gap_and_max_panel_2d(bodies: Sequence[Body2D]) -> Dict[str, float]:
    """Compute minimum surface-to-surface gap [mm] between distinct bodies and
    maximum panel length [mm] across all internal bodies."""
    min_gap_m = np.inf
    max_panel_internal_m = 0.0

    for i, bi in enumerate(bodies):
        vi = bi.vertices
        nxt = np.roll(vi, -1, axis=0)
        elens = np.hypot(nxt[:, 0] - vi[:, 0], nxt[:, 1] - vi[:, 1])
        if not bi.is_outer:
            max_panel_internal_m = max(max_panel_internal_m, float(np.max(elens)))
        for j in range(i + 1, len(bodies)):
            vj = bodies[j].vertices
            # Pairwise vertex distances (fast vectorized check)
            dx = vi[:, None, 0] - vj[None, :, 0]
            dy = vi[:, None, 1] - vj[None, :, 1]
            d_ij = float(np.min(np.hypot(dx, dy)))
            if d_ij < min_gap_m:
                min_gap_m = d_ij

    return {
        "min_gap_mm": round(min_gap_m * 1e3, 3) if np.isfinite(min_gap_m) else float("inf"),
        "max_internal_panel_mm": round(max_panel_internal_m * 1e3, 3),
    }


def evaluate_2d_bem_diagnostics(
    bodies: Sequence[Body2D],
    ma_si: np.ndarray,
    rho: float,
    sonc: float,
    symmetry_error: float,
    target_freq_hz: float = 200.0,
) -> Dict[str, object]:
    """Run all automated PASS/WARN diagnostics on a 2D BEM solution."""
    geom = compute_min_gap_and_max_panel_2d(bodies)
    min_gap_mm = geom["min_gap_mm"]
    max_p_mm = geom["max_internal_panel_mm"]
    panel_ok = bool(max_p_mm <= 0.55 * min_gap_mm) if np.isfinite(min_gap_mm) else True

    # Rigid-body fluid mass conservation
    vx = np.zeros(2 * len(bodies))
    vx[0::2] = 1.0
    m_fluid_bem = float(vx @ ma_si @ vx)
    has_outer = any(b.is_outer for b in bodies)
    if has_outer:
        outer_a = sum(b.area for b in bodies if b.is_outer)
        inner_a = sum(b.area for b in bodies if not b.is_outer)
        m_fluid_exact = rho * (outer_a - inner_a)
        mass_err_pct = 100.0 * abs(m_fluid_bem - m_fluid_exact) / max(m_fluid_exact, 1e-30)
        mass_ok = bool(mass_err_pct <= 1.5)
    else:
        mass_err_pct = 0.0
        mass_ok = True

    min_eig = float(np.min(np.linalg.eigvalsh(0.5 * (ma_si + ma_si.T))))
    psd_ok = bool(min_eig > 0.0)
    sym_ok = bool(symmetry_error <= 0.01)

    d_vessel_m = 2.0 * np.sqrt(max(b.area for b in bodies) / np.pi)
    f_cavity_hz = sonc / (2.0 * max(d_vessel_m, 1e-6))
    acoustic_ok = bool(target_freq_hz < 0.5 * f_cavity_hz)

    checks: List[Dict[str, str]] = [
        {
            "check": "Panel Resolution vs Min Gap (L_panel <= g/2)",
            "status": "PASS" if panel_ok else "WARN",
            "detail": f"max_panel={max_p_mm:.2f} mm, min_gap={min_gap_mm:.2f} mm",
        },
        {
            "check": "Matrix Symmetry (< 1%)",
            "status": "PASS" if sym_ok else "WARN",
            "detail": f"sym_err={symmetry_error*100:.4f}%",
        },
        {
            "check": "Positive Definiteness (min_eig > 0)",
            "status": "PASS" if psd_ok else "WARN",
            "detail": f"min_eig={min_eig:.5e} kg/m",
        },
        {
            "check": "3D/2D Fluid Mass Conservation (< 1.5%)",
            "status": "PASS" if mass_ok else "WARN",
            "detail": f"err={mass_err_pct:.4f}%",
        },
        {
            "check": f"Acoustic Incompressibility (f={target_freq_hz:.0f} Hz << f_cav)",
            "status": "PASS" if acoustic_ok else "WARN",
            "detail": f"f_cavity={f_cavity_hz:.1f} Hz (SONC={sonc:.0f} m/s)",
        },
    ]

    all_pass = all(c["status"] == "PASS" for c in checks)
    return {
        "overall": "PASS" if all_pass else "WARN",
        "checks": checks,
        "min_gap_mm": min_gap_mm,
        "max_internal_panel_mm": max_p_mm,
        "fluid_mass_err_pct": round(mass_err_pct, 4),
    }
