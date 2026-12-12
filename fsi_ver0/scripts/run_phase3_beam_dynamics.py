"""Phase 3 Script: Dry vs Wet Modal Analysis & Global-Local Dynamic FSI Comparison.

Uses the Phase 2 asymmetric cross-section (Vessel + HeavyBlock + 4 Thin Tubes)
added mass matrix M_a to evaluate:
1. Dry vs Wet modal frequencies (Cantilever & Pinned-Pinned) for the 4-tube bundle.
2. Transient dynamic response under seismic base excitation + HeavyBlock bending
   acceleration a_L(z, t), comparing:
   - Case 1: Dry (No FSI)
   - Case 2: Wet Self/Bundle Added Mass ONLY (omitting -M_a,sL * u_ddot_L)
   - Case 3: Full Global-Local FSI (including -M_a,sL * u_ddot_L)
3. Quantifies displacement & ASME Sec. III outer-fiber bending stress differences.
"""

import json
import os
import sys
import numpy as np

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_fsi")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.analytical import WATER_20C
from fsi_ver0.beam_fsi import MultiTubeBeamFSI, TubeProperties
from fsi_ver0.laplace_2d import Laplace2DBEMSolver, make_circle_body, make_rectangle_body

OUT_FIG = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "figures"))
OUT_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "data"))


def build_asymmetric_ma(rho: float = WATER_20C.density):
    """Recompute the Phase 2 asymmetric cross-section M_a (4 tubes + HeavyBlock + Vessel)."""
    r_vessel = 0.20
    r_thin = 0.012
    outer = make_circle_body("Vessel", 0.0, 0.0, r_vessel, n_panels=128, is_outer=True)
    heavy = make_rectangle_body("HeavyBlock", -0.055, 0.0, 0.090, 0.150, panels_per_side=28)
    tubes = [
        make_circle_body("Tube1", 0.022,  0.048, r_thin, n_panels=56),
        make_circle_body("Tube2", 0.022,  0.000, r_thin, n_panels=56),
        make_circle_body("Tube3", 0.022, -0.048, r_thin, n_panels=56),
        make_circle_body("Tube4", 0.075,  0.000, r_thin, n_panels=56),
    ]
    res = Laplace2DBEMSolver(tubes + [heavy, outer], rho=rho).solve_added_mass()
    ma = res["M_a"]
    # Partition: s = 4 tubes (DOFs 0..7), L = HeavyBlock + Vessel (DOFs 8..11)
    ma_ss = ma[:8, :8]
    ma_sL = ma[:8, 8:12]
    return ma_ss, ma_sL, res["dof_names"]


def make_synthetic_seismic_and_global_accel(
    t: np.ndarray,
    z_nodes: np.ndarray,
    length: float,
    bc: str,
    f_global_block_hz: float,
):
    """Generate a realistic multi-frequency seismic base acceleration (1g peak)
    and height-dependent HeavyBlock + Vessel absolute acceleration from a global model."""
    # Enveloped multi-harmonic base excitation in x (PGA ~ 0.5 g = 4.9 m/s^2)
    env = np.sin(np.pi * t / t[-1]) ** 2
    a_base_x = 4.9 * env * (
        0.55 * np.sin(2.0 * np.pi * 8.5 * t)
        + 0.45 * np.sin(2.0 * np.pi * 15.0 * t + 0.7)
        + 0.35 * np.sin(2.0 * np.pi * f_global_block_hz * t + 1.3)
    )
    a_base_xy = np.column_stack([a_base_x, np.zeros_like(a_base_x)])

    # HeavyBlock responds with its own global amplified mode (amplification ~ 3.0x near top/mid)
    # Relative to base: a_block_abs(z, t) = a_base(t) + a_block_rel(z, t)
    if bc == "cantilever":
        phi_L = (z_nodes / length) ** 1.5
    else:
        phi_L = np.sin(np.pi * z_nodes / length)

    a_block_rel_t = 10.0 * env * np.sin(2.0 * np.pi * f_global_block_hz * t + 0.4)
    # Surrounding DOFs L = [HeavyBlock_x, HeavyBlock_y, Vessel_x, Vessel_y]
    # Note: Vessel moves rigidly with base_accel_xy; HeavyBlock has base + relative bending accel.
    n_steps = len(t)
    n_nodes = len(z_nodes)
    a_L = np.zeros((n_steps, n_nodes, 4), dtype=float)
    a_L[:, :, 0] = a_base_x[:, None] + np.outer(a_block_rel_t, phi_L)  # HeavyBlock_x
    a_L[:, :, 2] = a_base_x[:, None]                                   # Vessel_x (rigid with base)
    return a_base_xy, a_L


def main():
    os.makedirs(OUT_FIG, exist_ok=True)
    os.makedirs(OUT_DATA, exist_ok=True)

    ma_ss, ma_sL, _ = build_asymmetric_ma(WATER_20C.density)

    # Representative thin stainless steel instrumentation tube (OD=24mm, t=1.5mm, L=1.20m)
    tube = TubeProperties(
        outer_diameter=0.024,
        wall_thickness=0.0015,
        length=1.20,
        youngs_modulus=195e9,
        steel_density=7900.0,
        internal_fluid_density=WATER_20C.density,
    )

    results_all = {}
    cases_plot = {}

    for bc in ("cantilever", "pinned-pinned"):
        model = MultiTubeBeamFSI(
            tube=tube, n_tubes=4, n_elem=16, bc=bc, ma_ss_per_length=ma_ss
        )
        dry_m = model.solve_modal(wet=False, n_modes=8)
        wet_m = model.solve_modal(wet=True, n_modes=8)

        # Pick HeavyBlock global frequency moderately close to tube wet fundamental frequency
        f_wet1 = float(wet_m["freqs_hz"][0])
        f_block = f_wet1 * 1.08  # realistic near-resonance coupling scenario

        t = np.linspace(0.0, 1.2, 1201)  # dt = 1 ms
        a_base_xy, a_L = make_synthetic_seismic_and_global_accel(
            t, model.z_nodes, tube.length, bc, f_block
        )

        # Case 1: Dry (No FSI)
        r_dry = model.solve_transient_global_local(
            t, a_base_xy, a_L, ma_sL, wet=False, include_fluid_cross_load=False, damping_ratio=0.02
        )
        # Case 2: Wet Self/Bundle Added Mass ONLY (omitting -M_a,sL * a_L)
        r_wet_nocross = model.solve_transient_global_local(
            t, a_base_xy, a_L, ma_sL, wet=True, include_fluid_cross_load=False, damping_ratio=0.02
        )
        # Case 3: Full Global-Local Hydrodynamic Coupling (including -M_a,sL * a_L)
        r_wet_full = model.solve_transient_global_local(
            t, a_base_xy, a_L, ma_sL, wet=True, include_fluid_cross_load=True, damping_ratio=0.02
        )

        # Per-tube peak stresses [MPa]
        stresses_dry = [round(float(np.max(r_dry["stress_mpa_by_tube"][k])), 3) for k in range(4)]
        stresses_nocross = [round(float(np.max(r_wet_nocross["stress_mpa_by_tube"][k])), 3) for k in range(4)]
        stresses_full = [round(float(np.max(r_wet_full["stress_mpa_by_tube"][k])), 3) for k in range(4)]

        # Underprediction error if cross-coupling is omitted on Tube2 (closest to HeavyBlock)
        err_omit_cross_pct = 100.0 * (stresses_full[1] - stresses_nocross[1]) / max(stresses_full[1], 1e-12)

        results_all[bc] = {
            "dry_freqs_hz": [round(float(x), 3) for x in dry_m["freqs_hz"]],
            "wet_freqs_hz": [round(float(x), 3) for x in wet_m["freqs_hz"]],
            "freq_drop_mode1_pct": round(100.0 * (1.0 - wet_m["freqs_hz"][0] / dry_m["freqs_hz"][0]), 2),
            "heavy_block_drive_freq_hz": round(f_block, 3),
            "peak_disp_mm": {
                "dry": round(r_dry["peak_disp_mm"], 3),
                "wet_self_only": round(r_wet_nocross["peak_disp_mm"], 3),
                "wet_full_coupled": round(r_wet_full["peak_disp_mm"], 3),
            },
            "peak_stress_mpa_by_tube": {
                "dry": stresses_dry,
                "wet_self_only": stresses_nocross,
                "wet_full_coupled": stresses_full,
            },
            "tube2_stress_underprediction_if_cross_omitted_pct": round(err_omit_cross_pct, 2),
        }
        cases_plot[bc] = (t, r_dry, r_wet_nocross, r_wet_full, dry_m["freqs_hz"], wet_m["freqs_hz"])

    # --- Plot Figure 3: Modal & Global-Local Dynamic Comparison ---
    fig, axes = plt.subplots(2, 2, figsize=(13.5, 9.0), dpi=150)

    # (a) Cantilever Tube2 tip displacement time history
    t, r_dry, r_nc, r_full, f_dry_c, f_wet_c = cases_plot["cantilever"]
    ax = axes[0, 0]
    ax.plot(t, r_dry["disp_x_monitor_m"][1] * 1e3, color="gray", ls=":", lw=1.4, label="Dry (No FSI)")
    ax.plot(t, r_nc["disp_x_monitor_m"][1] * 1e3, "b--", lw=1.6, label="Wet Self-Mass Only (No $-M_{a,sL}\\ddot{u}_L$)")
    ax.plot(t, r_full["disp_x_monitor_m"][1] * 1e3, "r-", lw=1.8, label="Full Global-Local FSI (With $-M_{a,sL}\\ddot{u}_L$)")
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Tube2 Tip Rel. Disp. $u_x$ [mm]")
    ax.set_title("(a) Cantilever Tube2 Tip Displacement Response")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8.2)

    # (b) Cantilever Peak Bending Stress by Tube
    ax = axes[0, 1]
    x_pos = np.arange(4)
    w = 0.26
    s_c = results_all["cantilever"]["peak_stress_mpa_by_tube"]
    ax.bar(x_pos - w, s_c["dry"], width=w, color="#a0aec0", label="Dry (No FSI)")
    ax.bar(x_pos, s_c["wet_self_only"], width=w, color="#4299e1", label="Wet Self-Mass Only")
    ax.bar(x_pos + w, s_c["wet_full_coupled"], width=w, color="#e53e3e", label="Full Global-Local FSI")
    ax.set_xticks(x_pos)
    ax.set_xticklabels(["Tube1\n(Near Block)", "Tube2\n(Closest)", "Tube3\n(Near Block)", "Tube4\n(2nd Row)"])
    ax.set_ylabel("Peak Bending Stress $\\sigma_b$ [MPa]")
    ax.set_title("(b) Cantilever Peak Bending Stress Comparison")
    ax.grid(True, axis="y", alpha=0.3)
    ax.legend(fontsize=8.2)

    # (c) Pinned-Pinned Tube2 midspan displacement time history
    t_p, r_dry_p, r_nc_p, r_full_p, f_dry_p, f_wet_p = cases_plot["pinned-pinned"]
    ax = axes[1, 0]
    ax.plot(t_p, r_dry_p["disp_x_monitor_m"][1] * 1e3, color="gray", ls=":", lw=1.4, label="Dry (No FSI)")
    ax.plot(t_p, r_nc_p["disp_x_monitor_m"][1] * 1e3, "b--", lw=1.6, label="Wet Self-Mass Only")
    ax.plot(t_p, r_full_p["disp_x_monitor_m"][1] * 1e3, "r-", lw=1.8, label="Full Global-Local FSI")
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Tube2 Midspan Rel. Disp. $u_x$ [mm]")
    ax.set_title("(c) Pinned-Pinned Tube2 Midspan Displacement Response")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8.2)

    # (d) Dry vs Wet 8 Cluster Modes (Cantilever & Pinned-Pinned)
    ax = axes[1, 1]
    modes_idx = np.arange(1, 9)
    ax.plot(modes_idx, f_dry_c, "o--", color="#718096", label="Cantilever Dry (4-tube)")
    ax.plot(modes_idx, f_wet_c, "o-", color="#e53e3e", label="Cantilever Wet (4-tube cluster)")
    ax.plot(modes_idx, f_dry_p, "s--", color="#a0aec0", label="Pinned-Pinned Dry (4-tube)")
    ax.plot(modes_idx, f_wet_p, "s-", color="#3182ce", label="Pinned-Pinned Wet (4-tube cluster)")
    ax.set_xlabel("Cluster Mode Index (1st Bending Group)")
    ax.set_ylabel("Natural Frequency [Hz]")
    ax.set_title("(d) Dry vs Wet Frequency Drop & Bundle Mode Splitting")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8.2)

    fig.suptitle(
        "Phase 3: Thin-Tube Bundle Dry vs Wet Modes & Global-Local Hydrodynamic Coupling Impact",
        fontsize=12.5, fontweight="bold",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    fig_path = os.path.join(OUT_FIG, "phase3_beam_global_local_fsi.png")
    fig.savefig(fig_path, dpi=150)
    plt.close(fig)

    data_path = os.path.join(OUT_DATA, "phase3_summary.json")
    with open(data_path, "w", encoding="utf-8") as f:
        json.dump(results_all, f, indent=2)

    print(f"Saved Phase 3 figure: {fig_path}")
    print(f"Saved Phase 3 summary: {data_path}")
    print(json.dumps(results_all, indent=2))


if __name__ == "__main__":
    main()
