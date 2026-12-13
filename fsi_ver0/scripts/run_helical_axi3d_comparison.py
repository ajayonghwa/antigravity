"""Technical Review Example 2: Helical Coil Around Inner Cylinder —
2D Meridional BEM vs Exact 3D Axisymmetric Ring-Stack (Torus) BEM (m=0 UZ & m=1 UX/UY).

Models a small-pitch-angle helical coil (5 turns, R_cyl=200mm, R_vessel=350mm,
D=20mm, g=10mm -> g/D=0.5, P=40mm -> P/D=2.0, pitch angle alpha=1.66 deg) as
5 coaxial toroidal rings around an inner cylinder inside an outer cylindrical vessel,
and compares:
1. 3D Axisymmetric m=0 (Vertical UZ) added mass per unit arc length vs 2D meridional m_a,b.
2. 3D Axisymmetric m=1 (Lateral UX/UY) added mass & cylinder-to-coil cross-coupling
   vs 2D meridional m_a,r (explicitly quantifying 3D circumferential fluid bypass!).
"""

import json
import os
import sys
import numpy as np

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_fsi")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.analytical import WATER_20C, added_mass_isolated_cylinder
from fsi_ver0.axisymmetric_3d import (
    Axisymmetric3DBEMSolver,
    AxisymmetricBody,
    make_axi_cylindrical_vessel,
    make_axi_disk,
)
from fsi_ver0.helical_coil import HelicalCoilSpec, solve_helical_meridional_2d

OUT_FIG = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "figures"))
OUT_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "data"))


def make_axi_torus_ring(name: str, r_center: float, z_center: float, r_tube: float, n_panels: int = 32) -> AxisymmetricBody:
    """Create a closed toroidal ring (revolved circle at r = r_center, z = z_center)."""
    th = np.linspace(0.0, 2.0 * np.pi, n_panels, endpoint=False)
    dth = 2.0 * np.pi / n_panels
    r_eff = r_tube * np.sqrt(dth / np.sin(dth))
    pts = np.column_stack([r_center + r_eff * np.cos(th), z_center + r_eff * np.sin(th)])
    return AxisymmetricBody(name=name, rz_points=pts, is_outer=False, is_closed=True)


def main():
    os.makedirs(OUT_FIG, exist_ok=True)
    os.makedirs(OUT_DATA, exist_ok=True)
    rho = WATER_20C.density

    # Same geometry as helical_coil.py demo
    r_cyl = 0.20
    r_vessel = 0.35
    d_tube = 0.020
    r_tube = 0.5 * d_tube
    gap = 0.010       # g/D = 0.5
    pitch = 0.040     # P/D = 2.0
    n_turns = 5
    r_coil = r_cyl + gap + r_tube  # 0.22 m
    circ = 2.0 * np.pi * r_coil    # 1.3823 m per turn
    m1_per_m = added_mass_isolated_cylinder(r_tube, rho)  # kg/m
    m1_ring = m1_per_m * circ      # isolated ring displaced mass [kg]

    # 1. 2D Meridional BEM reference
    spec = HelicalCoilSpec(r_cyl, r_vessel, d_tube, gap, pitch, n_turns)
    res_2d = solve_helical_meridional_2d(spec, rho=rho, n_panels_tube=48)

    # 2. Exact 3D Axisymmetric BEM (5 toroidal rings + tall inner cylinder + outer cylindrical vessel)
    z_centers = (np.arange(n_turns) - 0.5 * (n_turns - 1)) * pitch
    rings = [
        make_axi_torus_ring(f"Ring{k+1}", r_coil, float(zc), r_tube, n_panels=32)
        for k, zc in enumerate(z_centers)
    ]
    inner_cyl = make_axi_disk("InnerCyl", 0.0, r_cyl, thickness=0.44, n_radial=14, n_edge=32)
    vessel = make_axi_cylindrical_vessel("Vessel", r_vessel, -0.32, 0.32, n_radial=16, n_wall=36)

    bodies = rings + [inner_cyl, vessel]
    res_3d = Axisymmetric3DBEMSolver(bodies, rho=rho).solve_added_mass(direction="both")
    mz = res_3d["M_a_vertical_Z"]
    mx = res_3d["M_a_lateral_XY"]

    mid = n_turns // 2      # Ring3 (middle turn)
    idx_cyl = n_turns       # InnerCyl

    # Exact 3D fluid volume conservation check
    v_fluid = vessel.volume_3d - inner_cyl.volume_3d - sum(rg.volume_3d for rg in rings)
    m_fluid_exact = rho * v_fluid
    ones = np.ones(len(bodies))
    err_vol_z_pct = 100.0 * abs(float(ones @ mz @ ones) - m_fluid_exact) / m_fluid_exact
    err_vol_x_pct = 100.0 * abs(float(ones @ mx @ ones) - m_fluid_exact) / m_fluid_exact

    # Compare middle turn (Ring3) normalized by isolated ring mass:
    # - Vertical (m=0, UZ): entire ring moves uniformly along Z -> compares directly to 2D m_a,b / M1!
    # - Lateral  (m=1, UX): ring translates rigidly in X -> radial velocity is cos(theta),
    #   integral of cos^2(theta) over [0, 2pi] is 1/2 of full circumference!
    #   So 2D Strip Theory predicts for rigid X-translation of a ring:
    #     M_{X, 2D-strip} = (1/2) * m_{a,r}^{2D} * (2*pi*R_coil) = 0.5 * (m_{a,r}/M1) * m1_ring!
    #   Therefore effective radial added mass ratio from 3D m=1 is: 2 * M_{3D, X} / m1_ring!
    c_z_3d = float(mz[mid, mid] / m1_ring)
    c_z_2d = float(res_2d["m_a_binormal"] / m1_per_m)

    c_r_3d_eff = float(2.0 * mx[mid, mid] / m1_ring)
    c_r_2d = float(res_2d["m_a_radial"] / m1_per_m)

    c_cyl_r_3d_eff = float(2.0 * mx[mid, idx_cyl] / m1_ring)
    c_cyl_r_2d = float(res_2d["m_a_cyl_radial"] / m1_per_m)

    c_adj_z_3d = float(mz[mid, mid + 1] / m1_ring)
    c_adj_z_2d = float(res_2d["m_a_turn_adj_b"] / m1_per_m)

    # --- Plot 2-panel comparison figure ---
    fig, axes = plt.subplots(1, 2, figsize=(13.0, 5.2), dpi=150)

    # (a) Axisymmetric meridian cross-section (mirrored -r to +r)
    ax = axes[0]
    for b in bodies:
        rz = b.rz_points
        if b.is_closed:
            ax.add_patch(Polygon(rz * 1e3, closed=True, facecolor="#63b3ed", edgecolor="black", lw=1.0, zorder=5))
            rz_l = np.column_stack([-rz[:, 0], rz[:, 1]])
            ax.add_patch(Polygon(rz_l * 1e3, closed=True, facecolor="#63b3ed", edgecolor="black", lw=1.0, zorder=5))
        else:
            full_rz = np.vstack([rz, np.column_stack([-rz[::-1, 0], rz[::-1, 1]])])
            if b.is_outer:
                ax.add_patch(Polygon(full_rz * 1e3, closed=True, fill=False, edgecolor="black", lw=2.0))
            else:
                ax.add_patch(Polygon(full_rz * 1e3, closed=True, facecolor="#4a5568", edgecolor="black", lw=1.2, alpha=0.88))
                ax.text(0.0, 0.0, "Inner\nCylinder\n(R=200mm)", ha="center", va="center", color="white", fontweight="bold", fontsize=9)
    ax.axvline(0.0, color="gray", ls="--", lw=1.0)
    ax.annotate("5 Helical Turns\n(Torus Rings,\ng/D=0.5, P/D=2.0)", xy=(220, 40), xytext=(248, 165),
                arrowprops=dict(arrowstyle="->", color="#2b6cb0", lw=1.4), fontsize=8.5, fontweight="bold", color="#2b6cb0")
    ax.set_xlim(-380, 380)
    ax.set_ylim(-350, 350)
    ax.set_aspect("equal")
    ax.set_xlabel("Radius $r$ [mm]")
    ax.set_ylabel("Elevation $z$ [mm]")
    ax.set_title("(a) Axisymmetric 3D Model of Inner Cylinder + Helical Coil")
    ax.grid(True, alpha=0.25)

    # (b) Bar chart comparing 2D Meridional Strip vs Exact 3D Axisymmetric BEM
    ax = axes[1]
    labels = [
        "Vertical Self\n$m_{a,z} / M_1$\n(m=0, UZ)",
        "Radial Self\n$m_{a,r} / M_1$\n(m=1, UX/UY)",
        "Cyl→Coil Cross\n$|m_{a,r,\\mathrm{cyl}}| / M_1$\n(m=1, UX/UY)",
        "Adj. Turn Cross\n$|m_{a,z,\\mathrm{adj}}| / M_1$\n(m=0, UZ)",
    ]
    vals_2d = [c_z_2d, c_r_2d, abs(c_cyl_r_2d), abs(c_adj_z_2d)]
    vals_3d = [c_z_3d, c_r_3d_eff, abs(c_cyl_r_3d_eff), abs(c_adj_z_3d)]
    x = np.arange(len(labels))
    w = 0.35
    b1 = ax.bar(x - w / 2, vals_2d, width=w, color="#4299e1", label="2D Meridional Strip BEM (No Circumferential Flow)")
    b2 = ax.bar(x + w / 2, vals_3d, width=w, color="#e53e3e", label="3D Axisymmetric Ring BEM (Exact 3D Curvature & Bypass)")
    for bars in (b1, b2):
        for bar in bars:
            h_v = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2, h_v + 0.04, f"{h_v:.2f}", ha="center", va="bottom", fontsize=8.5, fontweight="bold")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.5)
    ax.set_ylabel("Normalized Hydrodynamic Mass ($m_a / M_1$)")
    ax.set_ylim(0, max(vals_2d + vals_3d) * 1.22)
    ax.set_title("(b) 2D Meridional vs Exact 3D Axisymmetric Comparison")
    ax.grid(True, axis="y", alpha=0.3)
    ax.legend(fontsize=8.2)

    fig.suptitle(
        "Technical Review Example 2: Helical Coil Around Cylinder — 2D Meridional vs 3D Axisymmetric BEM",
        fontsize=12.0, fontweight="bold",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig_path = os.path.join(OUT_FIG, "review_helical_2d_vs_axi3d.png")
    fig.savefig(fig_path, dpi=150)
    plt.close(fig)

    summary = {
        "geometry": {
            "r_cyl_mm": r_cyl * 1e3,
            "r_vessel_mm": r_vessel * 1e3,
            "r_coil_mm": r_coil * 1e3,
            "tube_od_mm": d_tube * 1e3,
            "g_over_D": gap / d_tube,
            "P_over_D": pitch / d_tube,
            "pitch_angle_deg": round(float(np.rad2deg(spec.pitch_angle_rad)), 2),
            "m1_ring_kg": round(m1_ring, 4),
        },
        "fluid_mass_conservation_error_pct": {
            "m0_vertical": round(err_vol_z_pct, 4),
            "m1_lateral": round(err_vol_x_pct, 4),
        },
        "comparison_normalized_by_M1": {
            "vertical_self_2d": round(c_z_2d, 4),
            "vertical_self_3d_axi": round(c_z_3d, 4),
            "radial_self_2d": round(c_r_2d, 4),
            "radial_self_3d_axi_eff": round(c_r_3d_eff, 4),
            "cyl_to_coil_cross_2d": round(c_cyl_r_2d, 4),
            "cyl_to_coil_cross_3d_axi_eff": round(c_cyl_r_3d_eff, 4),
            "adj_turn_vertical_cross_2d": round(c_adj_z_2d, 4),
            "adj_turn_vertical_cross_3d_axi": round(c_adj_z_3d, 4),
        },
        "raw_3d_ring3_kg": {
            "M_zz_self_kg": round(float(mz[mid, mid]), 4),
            "M_xx_self_kg": round(float(mx[mid, mid]), 4),
            "M_xx_to_InnerCyl_kg": round(float(mx[mid, idx_cyl]), 4),
            "M_zz_to_InnerCyl_kg": round(float(mz[mid, idx_cyl]), 4),
        },
    }
    with open(os.path.join(OUT_DATA, "review_helical_2d_vs_axi3d.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(f"Saved figure: {fig_path}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
