"""Phase 5 Script: 3D Axial End-Leakage Verification (2D Strip vs Dong 3D vs 3D Laplace FEM).

Compares across L/D = 1 to 20:
1. 2D Strip Theory (C_L = 1.0 baseline)
2. R. G. Dong (1978) isolated 3D correction factor C_L(L/D)
3. Exact 3D coaxial open-ends Bessel-Fourier series
4. 3D Laplace FEM for:
   - Submerged cantilever (open fluid cap above free tip, 1st bending mode & rigid)
   - Confined coaxial cylinder (tight gap g/D = 0.30, open ends)
5. Axial added-mass drop-off profile m_a(z)/m_a,2D near the cantilever free tip!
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

from fsi_ver0.analytical import (
    WATER_20C,
    coaxial_3d_open_ends_correction,
    dong_3d_length_correction_isolated,
)
from fsi_ver0.laplace_3d import solve_3d_axisymmetric_laplace

OUT_FIG = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "figures"))
OUT_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "data"))


def main():
    os.makedirs(OUT_FIG, exist_ok=True)
    os.makedirs(OUT_DATA, exist_ok=True)

    r1 = 0.025  # D = 50 mm
    d = 2.0 * r1
    r_large = 0.25   # R2/R1 = 10 (effectively open pool)
    r_tight = 0.040  # g/D = 0.30 (tight annular confinement)

    ld_list = [1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 7.0, 10.0, 15.0, 20.0]

    dong_iso = []
    coax_exact = []
    fem_coax_open = []
    fem_cant_pool = []
    fem_cant_tight = []
    fem_pinned_tight = []

    for ld in ld_list:
        L = ld * d
        dong_iso.append(dong_3d_length_correction_isolated(ld))
        coax_exact.append(coaxial_3d_open_ends_correction(r1, r_tight, L, n_modes=30))

        # 3D FEM: Tight coaxial open ends (rigid) — benchmarks against exact Bessel-Fourier
        r_coax = solve_3d_axisymmetric_laplace(
            r1, r_tight, L, mode_profile="rigid",
            top_bc="open_pressure_zero", bottom_bc="open_pressure_zero",
            nr_annulus=22, nz_tube=36,
        )
        fem_coax_open.append(r_coax["C_L_3D"])

        # 3D FEM: Cantilever in large pool with water cap above free tip (1st bending mode)
        r_cp = solve_3d_axisymmetric_laplace(
            r1, r_large, L, mode_profile="cantilever",
            top_bc="fluid_cap", bottom_bc="closed_lid",
            nr_annulus=24, nz_tube=36,
        )
        fem_cant_pool.append(r_cp["C_L_3D"])

        # 3D FEM: Cantilever in tight annulus with water cap above free tip (1st bending mode)
        r_ct = solve_3d_axisymmetric_laplace(
            r1, r_tight, L, mode_profile="cantilever",
            top_bc="fluid_cap", bottom_bc="closed_lid",
            nr_annulus=22, nz_tube=36,
        )
        fem_cant_tight.append(r_ct["C_L_3D"])

        # 3D FEM: Pinned-pinned in tight annulus (open ends, 1st bending mode)
        r_pt = solve_3d_axisymmetric_laplace(
            r1, r_tight, L, mode_profile="pinned-pinned",
            top_bc="open_pressure_zero", bottom_bc="open_pressure_zero",
            nr_annulus=22, nz_tube=36,
        )
        fem_pinned_tight.append(r_pt["C_L_3D"])

    # Also capture axial drop-off profile m_a(z)/m_a,2D for L/D = 3, 6, 15 (Cantilever in tight annulus)
    profiles = {}
    for ld_p in (3.0, 6.0, 15.0):
        rp = solve_3d_axisymmetric_laplace(
            r1, r_tight, ld_p * d, mode_profile="cantilever",
            top_bc="fluid_cap", bottom_bc="closed_lid",
            nr_annulus=24, nz_tube=48,
        )
        profiles[ld_p] = (rp["z_tube"] / (ld_p * d), rp["local_added_mass_ratio"], rp["C_L_3D"])

    # --- Plot Figure 4: 3D End-Leakage Verification ---
    fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.4), dpi=150)

    # (a) C_L vs L/D comparison
    ax = axes[0]
    ax.axhline(1.0, color="black", ls=":", lw=1.4, label="2D Strip Theory ($C_L = 1.00$)")
    ax.plot(ld_list, dong_iso, "k--", lw=2.0, label="Dong (1978) Isolated Cylinder $C_L(L/D)$")
    ax.plot(ld_list, fem_cant_pool, "b-o", ms=5, lw=1.8, label="3D FEM: Cantilever in Pool (Fluid Cap, Mode 1)")
    ax.plot(ld_list, coax_exact, "r-", lw=2.2, label="Exact 3D Bessel: Tight Annulus ($g/D=0.3$, Open Ends)")
    ax.plot(ld_list, fem_coax_open, "ro", ms=5.5, mfc="none", mew=1.5, label="3D FEM: Tight Annulus (Verifies Bessel < 1%)")
    ax.plot(ld_list, fem_cant_tight, "g-s", ms=5, lw=1.8, label="3D FEM: Cantilever Tight Annulus (Fluid Cap, Mode 1)")
    ax.plot(ld_list, fem_pinned_tight, "m-^", ms=5, lw=1.6, label="3D FEM: Pinned-Pinned Tight Annulus (Mode 1)")
    ax.set_xlabel("Slenderness Ratio $L / D$")
    ax.set_ylabel("3D / 2D Effective Added Mass Ratio $C_L = M_{a,3D} / M_{a,2D}$")
    ax.set_title("(a) 3D Axial End-Leakage Correction vs Slenderness $L/D$")
    ax.set_xlim(0.5, 21)
    ax.set_ylim(0.15, 1.06)
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=7.6, loc="lower right")

    # (b) Local axial added-mass drop-off near cantilever free tip
    ax = axes[1]
    colors = ["#e53e3e", "#3182ce", "#38a169"]
    for (ld_p, (zn, ratio, cl_val)), col in zip(profiles.items(), colors):
        # Skip z=0 node where v(0)=0
        valid = np.isfinite(ratio) & (zn >= 0.08)
        ax.plot(zn[valid], ratio[valid], color=col, lw=2.2,
                label=f"Cantilever $L/D = {ld_p:.0f}$ (Modal $C_L = {cl_val:.3f}$)")
    ax.axhline(1.0, color="black", ls=":", lw=1.4, label="2D Strip Theory Local Value (1.0)")
    ax.set_xlabel("Normalized Height along Tube $z / L$ (0 = Fixed Base, 1 = Free Tip)")
    ax.set_ylabel("Local Added Mass Ratio $m_{a,3D}(z) / m_{a,2D}$")
    ax.set_title("(b) Axial End-Leakage Profile near Cantilever Free Tip ($g/D=0.3$)")
    ax.set_xlim(0.05, 1.02)
    ax.set_ylim(0.0, 1.15)
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8.5, loc="lower left")

    fig.suptitle(
        "Phase 5: Lightweight 3D Laplace FEM Verification — 2D Strip Theory vs Dong (1978) vs 3D End-Leakage",
        fontsize=12.0, fontweight="bold",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig_path = os.path.join(OUT_FIG, "phase5_3d_end_leakage.png")
    fig.savefig(fig_path, dpi=150)
    plt.close(fig)

    max_bessel_err_pct = 100.0 * float(
        np.max(np.abs(np.array(fem_coax_open) - np.array(coax_exact)) / np.array(coax_exact))
    )

    summary = {
        "fem_vs_exact_3d_bessel_max_rel_error_pct": round(max_bessel_err_pct, 4),
        "table": [
            {
                "L_over_D": ld,
                "dong_isolated_CL": round(d_v, 4),
                "cantilever_pool_3d_CL": round(cp_v, 4),
                "coaxial_open_exact_CL": round(ce_v, 4),
                "coaxial_open_fem_CL": round(cf_v, 4),
                "cantilever_tight_3d_CL": round(ct_v, 4),
                "pinned_tight_3d_CL": round(pt_v, 4),
            }
            for ld, d_v, cp_v, ce_v, cf_v, ct_v, pt_v in zip(
                ld_list, dong_iso, fem_cant_pool, coax_exact, fem_coax_open, fem_cant_tight, fem_pinned_tight
            )
        ],
    }

    data_path = os.path.join(OUT_DATA, "phase5_summary.json")
    with open(data_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(f"Saved Phase 5 figure: {fig_path}")
    print(f"Saved Phase 5 summary: {data_path}")
    print(f"3D FEM vs Exact Bessel max rel error: {max_bessel_err_pct:.4f}%")
    for row in summary["table"]:
        if row["L_over_D"] in (1.0, 2.0, 5.0, 10.0, 20.0):
            print(row)


if __name__ == "__main__":
    main()
