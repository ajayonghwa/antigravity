"""Phase 1 Screening Script:
Generates publication-quality engineering screening charts for:
1. Concentric cylinder confinement amplification & natural frequency reduction vs g/D.
2. Two-cylinder & 7-cylinder bundle (Chung & Chen 1977) coupling ratios |M12|/M11
   and cluster frequency splitting vs pitch-to-diameter ratio (P/D) / gap ratio (g/D).
3. ASME Sec. III screening thresholds: when fluid cross-coupling can be neglected (<5% error).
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
    CylinderSpec,
    added_mass_isolated_cylinder,
    chung_chen_cylinder_group,
    coaxial_3d_open_ends_correction,
    dong_3d_length_correction_isolated,
    fritz_concentric_cylinders,
)

OUT_FIG = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "figures"))
OUT_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "data"))


def main():
    os.makedirs(OUT_FIG, exist_ok=True)
    os.makedirs(OUT_DATA, exist_ok=True)

    rho_w = WATER_20C.density
    r1 = 0.025  # D = 50 mm representative thin tube
    d_tube = 2.0 * r1
    m_disp = added_mass_isolated_cylinder(r1, rho_w)

    # --- 1. Concentric gap ratio g/D sweep ---
    gd_vals = np.geomspace(0.05, 5.0, 80)
    alpha_vals = []
    cross_ratio_vals = []
    # Thin steel tube (OD=50mm, t=2mm, water-filled inside):
    # m_steel = 7850 * pi * (0.025^2 - 0.023^2) = 2.368 kg/m
    # m_inner_water = 998.2 * pi * 0.023^2 = 1.659 kg/m
    # m_struct_total = 4.027 kg/m -> mass ratio m_disp / m_s ~ 0.49
    # Also plot lighter/heavier mass ratios: m_disp/m_s = 0.25, 0.50, 1.00
    mass_ratios = [0.25, 0.50, 1.00]
    freq_ratios = {mr: [] for mr in mass_ratios}

    for gd in gd_vals:
        r2 = r1 + gd * d_tube
        res = fritz_concentric_cylinders(r1, r2, rho_w)
        alpha = res["confinement_alpha"]
        alpha_vals.append(alpha)
        # Coupling ratio |M12| / M11 (indicates relative strength of outer-wall acceleration load)
        cross_ratio_vals.append(abs(res["M12"]) / res["M11"])
        for mr in mass_ratios:
            # f_wet / f_dry = 1 / sqrt(1 + alpha * (m_disp / m_s))
            freq_ratios[mr].append(1.0 / np.sqrt(1.0 + alpha * mr))

    # --- 2. Two-tube parallel array in large container: coupling vs g/D ---
    gd_pair = np.geomspace(0.05, 4.0, 35)
    m11_pair_norm = []
    m12_pair_x_norm = []
    m12_pair_y_norm = []
    f_inphase_over_iso = []
    f_outphase_over_iso = []
    mr_ref = 0.50  # m_disp / m_s

    for gd in gd_pair:
        sep = d_tube * (1.0 + gd)
        cyls = [
            CylinderSpec(-0.5 * sep, 0.0, r1, "t1"),
            CylinderSpec(+0.5 * sep, 0.0, r1, "t2"),
        ]
        res = chung_chen_cylinder_group(cyls, r_outer=None, rho=rho_w, n_harmonics=14)
        ma = res["M_a"]
        m11 = ma[0, 0]
        m12x = ma[0, 2]  # along line of centers (in-line)
        m12y = ma[1, 3]  # perpendicular to line of centers
        m11_pair_norm.append(m11 / m_disp)
        m12_pair_x_norm.append(abs(m12x) / m11)
        m12_pair_y_norm.append(abs(m12y) / m11)

        # Frequency splitting relative to isolated wet tube (f_iso = 1/sqrt(1 + mr_ref))
        # In-line modes: m_eff = m_s + m11 +/- m12x (note m12x < 0 for in-line motion)
        f_iso = 1.0 / np.sqrt(1.0 + mr_ref)
        m_eff_in = 1.0 + mr_ref * (m11 + m12x) / m_disp
        m_eff_out = 1.0 + mr_ref * (m11 - m12x) / m_disp
        f_inphase_over_iso.append((1.0 / np.sqrt(m_eff_in)) / f_iso)
        f_outphase_over_iso.append((1.0 / np.sqrt(m_eff_out)) / f_iso)

    # --- Plot Figure 1: Screening Chart ---
    fig, axes = plt.subplots(2, 2, figsize=(12.5, 9.2), dpi=150)

    # (a) Confinement factor alpha vs g/D
    ax = axes[0, 0]
    ax.semilogx(gd_vals, alpha_vals, "b-", lw=2.2, label=r"Concentric $\alpha = M_{11}/M_1$ (Fritz 1972)")
    ax.semilogx(gd_pair, m11_pair_norm, "r--", lw=2.0, label=r"Two-Tube $M_{11}/M_1$ (Chung & Chen)")
    ax.axhline(1.05, color="gray", ls=":", lw=1.2, label="5% Confinement Threshold (1.05)")
    ax.set_xlabel("Gap Ratio $g / D$")
    ax.set_ylabel("Self-Added Mass Amplification $M_{11} / M_1$")
    ax.set_title("(a) Self-Added Mass Confinement Amplification")
    ax.set_ylim(0.9, 6.5)
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(fontsize=8.5)

    # (b) Wet/Dry natural frequency ratio vs g/D
    ax = axes[0, 1]
    styles = ["-", "--", "-."]
    for mr, st in zip(mass_ratios, styles):
        ax.semilogx(
            gd_vals, freq_ratios[mr], ls=st, lw=2.2,
            label=f"$m_d / m_s = {mr:.2f}$ (iso: {1/np.sqrt(1+mr):.2f})",
        )
    ax.set_xlabel("Concentric Gap Ratio $g / D$")
    ax.set_ylabel("Frequency Ratio $f_{\\mathrm{wet}} / f_{\\mathrm{dry}}$")
    ax.set_title("(b) Wet-to-Dry Natural Frequency Drop (Concentric)")
    ax.set_ylim(0.2, 1.02)
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(fontsize=8.5)

    # (c) Cross-coupling ratio |M12|/M11 vs g/D
    ax = axes[1, 0]
    ax.semilogx(gd_pair, np.array(m12_pair_x_norm) * 100, "r-", lw=2.2, label="2-Tube In-line $|M_{12,x}|/M_{11}$")
    ax.semilogx(gd_pair, np.array(m12_pair_y_norm) * 100, "g--", lw=2.0, label="2-Tube Transverse $|M_{12,y}|/M_{11}$")
    ax.axhline(5.0, color="k", ls=":", lw=1.3, label="5% Neglect Criterion")
    ax.axvline(1.5, color="orange", ls="--", lw=1.2, alpha=0.8, label="$g/D = 1.5$ Screening Line")
    ax.set_xlabel("Tube-to-Tube Gap Ratio $g / D$")
    ax.set_ylabel("Cross-Coupling Ratio $|M_{12}| / M_{11}$ [%]")
    ax.set_title("(c) Tube-to-Tube Hydrodynamic Cross-Coupling")
    ax.set_ylim(0, 65)
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(fontsize=8.5)

    # (d) 2-Tube Cluster Frequency Splitting & 3D Length Correction
    ax = axes[1, 1]
    ax.semilogx(gd_pair, f_inphase_over_iso, "b-", lw=2.2, label="In-phase mode $f_{\\mathrm{in}} / f_{\\mathrm{iso}}$")
    ax.semilogx(gd_pair, f_outphase_over_iso, "m--", lw=2.2, label="Out-of-phase mode $f_{\\mathrm{out}} / f_{\\mathrm{iso}}$")
    ax.axhspan(0.95, 1.05, color="green", alpha=0.12, label=r"$\pm 5\%$ band around isolated wet $f_n$")
    ax.set_xlabel("Tube-to-Tube Gap Ratio $g / D$")
    ax.set_ylabel("Frequency Ratio $f_{\\mathrm{coupled}} / f_{\\mathrm{isolated,wet}}$")
    ax.set_title(f"(d) Tube-Pair Mode Splitting ($m_d / m_s = {mr_ref:.2f}$)")
    ax.set_ylim(0.75, 1.20)
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(fontsize=8.5)

    fig.suptitle(
        "Phase 1: Hydrodynamic Added Mass & Coupling Screening Charts (Fritz 1972 & Chung-Chen 1977)",
        fontsize=12.5, fontweight="bold",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    fig_path = os.path.join(OUT_FIG, "phase1_screening_charts.png")
    fig.savefig(fig_path, dpi=150)
    plt.close(fig)

    # --- Save numerical summary JSON ---
    # Find g/D where concentric confinement alpha <= 1.05 and where 2-tube |M12|/M11 <= 0.05
    gd_concentric_5pct = float(gd_vals[np.argmax(np.array(alpha_vals) <= 1.05)])
    gd_pair_5pct = float(gd_pair[np.argmax(np.array(m12_pair_x_norm) <= 0.05)])

    # 7-cylinder hexagonal bundle benchmark (classic Chung & Chen 1977 case)
    r_b = 0.015
    pitch = 2.5 * r_b  # g/D = 0.25
    r_vessel = 5.0 * r_b
    bundle_cyls = [CylinderSpec(0.0, 0.0, r_b, "center")]
    for k in range(6):
        ang = k * np.pi / 3.0
        bundle_cyls.append(
            CylinderSpec(pitch * np.cos(ang), pitch * np.sin(ang), r_b, f"ring{k+1}")
        )
    res_7 = chung_chen_cylinder_group(bundle_cyls, r_outer=r_vessel, rho=rho_w, n_harmonics=14)
    m1_b = added_mass_isolated_cylinder(r_b, rho_w)
    ma_7 = res_7["M_a"]

    summary = {
        "screening_thresholds": {
            "concentric_alpha_5pct_g_over_D": round(gd_concentric_5pct, 3),
            "two_tube_coupling_5pct_g_over_D": round(gd_pair_5pct, 3),
        },
        "concentric_samples": [
            {
                "g_over_D": float(g),
                "alpha": round(float(fritz_concentric_cylinders(r1, r1 + g * d_tube, rho_w)["confinement_alpha"]), 4),
                "M12_over_M11": round(
                    abs(float(fritz_concentric_cylinders(r1, r1 + g * d_tube, rho_w)["M12"]))
                    / float(fritz_concentric_cylinders(r1, r1 + g * d_tube, rho_w)["M11"]),
                    4,
                ),
            }
            for g in [0.1, 0.25, 0.5, 1.0, 2.0, 3.0]
        ],
        "seven_cylinder_bundle_benchmark": {
            "r_tube_m": r_b,
            "pitch_over_D": pitch / (2.0 * r_b),
            "R_vessel_over_r_tube": r_vessel / r_b,
            "center_self_M11_over_M1": round(float(ma_7[0, 0] / m1_b), 4),
            "ring_self_M_xx_over_M1": round(float(ma_7[2, 2] / m1_b), 4),
            "center_to_outer_M_over_M1": round(float(ma_7[0, 14] / m1_b), 4),
            "symmetry_error": res_7["symmetry_error"],
        },
        "dong_3d_isolated_CL": {
            f"L/D={ld}": round(dong_3d_length_correction_isolated(ld), 4)
            for ld in [1, 2, 5, 10, 20]
        },
        "coaxial_3d_CL_g_over_D_0.25": {
            f"L/D={ld}": round(coaxial_3d_open_ends_correction(r1, r1 + 0.25 * d_tube, ld * d_tube), 4)
            for ld in [1, 2, 5, 10, 20]
        },
    }

    data_path = os.path.join(OUT_DATA, "phase1_summary.json")
    with open(data_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(f"Saved screening chart: {fig_path}")
    print(f"Saved Phase 1 summary: {data_path}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
