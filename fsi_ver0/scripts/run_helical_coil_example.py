"""Helical Coil Around Cylinder Example Script:
1. Solves 2D meridional (r-z) cross-section BEM for a 5-turn helical coil around an inner cylinder.
2. Sweeps radial gap g/D to show radial confinement & cylinder-to-coil cross-coupling sensitivity.
3. Exports 3D Frenet-rotated ANSYS MATRIX27 macro (`outputs/ansys/matrix27_helical_coil.mac`).
4. Generates 3-panel visualization (`outputs/figures/example_helical_coil_fsi.png`).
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

from fsi_ver0.analytical import WATER_20C
from fsi_ver0.helical_coil import (
    HelicalCoilSpec,
    export_helical_coil_matrix27_macro,
    rotate_coil_added_mass_to_global_3d,
    solve_helical_meridional_2d,
)

OUT_FIG = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "figures"))
OUT_ANSYS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "ansys"))
OUT_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "data"))


def main():
    os.makedirs(OUT_FIG, exist_ok=True)
    os.makedirs(OUT_ANSYS, exist_ok=True)
    os.makedirs(OUT_DATA, exist_ok=True)

    rho = WATER_20C.density
    # Reference helical coil: R_cyl = 0.20 m, R_vessel = 0.35 m, D = 20 mm, g = 10 mm (g/D = 0.5), P = 40 mm (P/D = 2.0)
    spec = HelicalCoilSpec(
        r_inner_cyl=0.20,
        r_outer_vessel=0.35,
        tube_od=0.020,
        radial_gap=0.010,
        turn_pitch=0.040,
        n_turns=5,
    )
    res = solve_helical_meridional_2d(spec, rho=rho, n_panels_tube=48)
    m1 = res["m1_isolated"]

    # Gap ratio sweep (g/D from 0.15 to 3.0)
    gd_sweep = [0.15, 0.25, 0.50, 1.0, 1.5, 2.0, 3.0]
    mr_norm, mb_norm, mcyl_norm = [], [], []
    for gd in gd_sweep:
        sp_g = HelicalCoilSpec(
            r_inner_cyl=0.20,
            r_outer_vessel=0.35,
            tube_od=0.020,
            radial_gap=gd * 0.020,
            turn_pitch=0.040,
            n_turns=5,
        )
        rg = solve_helical_meridional_2d(sp_g, rho=rho, n_panels_tube=40)
        mr_norm.append(rg["m_a_radial"] / m1)
        mb_norm.append(rg["m_a_binormal"] / m1)
        mcyl_norm.append(abs(rg["m_a_cyl_radial"]) / m1)

    # Export 3D rotated MATRIX27 macro for 2 turns
    mac_text, mac_summary = export_helical_coil_matrix27_macro(
        spec,
        res["m_a_radial"],
        res["m_a_binormal"],
        res["m_a_cyl_radial"],
        n_stations_per_turn=12,
        n_turns_export=2,
    )
    mac_path = os.path.join(OUT_ANSYS, "matrix27_helical_coil.mac")
    with open(mac_path, "w", encoding="utf-8") as f:
        f.write(mac_text)

    # Evaluate meridional dynamic pressure field when InnerCyl accelerates in +r (toward coil)
    solver = res["solver"]
    r_min_p, r_max_p = spec.r_inner_cyl - 0.03, spec.r_outer_vessel
    z_lim = 0.15
    rr = np.linspace(r_min_p, r_max_p, 110)
    zz = np.linspace(-z_lim, z_lim, 120)
    RR, ZZ = np.meshgrid(rr, zz)
    pts = np.column_stack([RR.ravel(), ZZ.ravel()])
    mask = solver.is_inside_fluid(pts)

    w_cyl_r = np.zeros(len(res["dof_names"]))
    w_cyl_r[res["dof_names"].index("InnerCyl_x")] = 1.0  # +r direction
    p_grid = np.full(pts.shape[0], np.nan)
    p_grid[mask] = -rho * solver.evaluate_interior_potential(pts[mask], w_cyl_r)
    P2D = p_grid.reshape(RR.shape)

    # --- Plot 3-panel Figure ---
    fig = plt.figure(figsize=(16.5, 5.2), dpi=150)

    # (a) Meridional (r-z) pressure contour
    ax1 = fig.add_subplot(1, 3, 1)
    vmax = np.nanpercentile(np.abs(P2D), 99)
    cf = ax1.contourf(RR, ZZ, P2D, levels=26, cmap="RdBu_r", vmin=-vmax, vmax=vmax)
    plt.colorbar(cf, ax=ax1, shrink=0.82, label="Dynamic Pressure $p$ [Pa / (m/s²)]")
    for b in solver.bodies:
        if b.is_outer:
            ax1.add_patch(Polygon(b.vertices, closed=True, fill=False, edgecolor="black", lw=1.8))
        else:
            fc = "#4a5568" if b.name == "InnerCyl" else "#cbd5e0"
            ax1.add_patch(Polygon(b.vertices, closed=True, facecolor=fc, edgecolor="black", lw=1.1, zorder=5))
    ax1.set_xlim(r_min_p, r_max_p)
    ax1.set_ylim(-z_lim, z_lim)
    ax1.set_aspect("equal")
    ax1.set_xlabel("Radial Coord. $r$ [m]")
    ax1.set_ylabel("Axial Coord. $z$ [m]")
    ax1.set_title(f"(a) Meridional $(r,z)$ Slice ($g/D=0.5, P/D=2.0$)\nInnerCyl $+r$ Accel. Pressure Field")

    # (b) Gap ratio g/D sensitivity
    ax2 = fig.add_subplot(1, 3, 2)
    ax2.plot(gd_sweep, mr_norm, "r-o", lw=2.2, label="Radial Self $m_{a,r} / M_1$ (Wall Confinement)")
    ax2.plot(gd_sweep, mb_norm, "b-s", lw=2.0, label="Binormal/Axial Self $m_{a,b} / M_1$ (Pitch)")
    ax2.plot(gd_sweep, mcyl_norm, "g--^", lw=2.0, label="Cyl–Coil Cross $|m_{a,r,\\mathrm{cyl}}| / M_1$")
    ax2.axhline(1.0, color="gray", ls=":", lw=1.2, label="Isolated Cylinder ($1.0$)")
    ax2.set_xlabel("Radial Gap Ratio $g / D$ (at fixed $P/D = 2.0$)")
    ax2.set_ylabel("Normalized Added Mass $m_a / M_1$")
    ax2.set_title("(b) Helical Coil Added Mass & Cylinder Coupling vs $g/D$")
    ax2.grid(True, alpha=0.3)
    ax2.legend(fontsize=8.2)

    # (c) 3D Helix colored by global M_{a,XX}(theta) / M1
    ax3 = fig.add_subplot(1, 3, 3, projection="3d")
    th_3d = np.linspace(0.0, 2.0 * np.pi * 3.0, 300)
    x_h = spec.r_coil_center * np.cos(th_3d)
    y_h = spec.r_coil_center * np.sin(th_3d)
    z_h = (spec.turn_pitch / (2.0 * np.pi)) * th_3d
    m_xx_norm = np.array([
        rotate_coil_added_mass_to_global_3d(
            float(th), spec.pitch_angle_rad, res["m_a_radial"], res["m_a_binormal"], res["m_a_cyl_radial"]
        )[0][0, 0] / m1
        for th in th_3d
    ])
    # Draw translucent inner cylinder
    th_c = np.linspace(0, 2 * np.pi, 40)
    zc_c = np.linspace(0, z_h[-1], 10)
    TH_C, ZC_C = np.meshgrid(th_c, zc_c)
    ax3.plot_surface(
        spec.r_inner_cyl * np.cos(TH_C), spec.r_inner_cyl * np.sin(TH_C), ZC_C,
        color="#a0aec0", alpha=0.28, linewidth=0,
    )
    sc = ax3.scatter(x_h, y_h, z_h, c=m_xx_norm, cmap="viridis", s=10)
    plt.colorbar(sc, ax=ax3, shrink=0.75, pad=0.1, label="Global $M_{a,XX}(\\theta) / M_1$")
    ax3.set_xlabel("X [m]")
    ax3.set_ylabel("Y [m]")
    ax3.set_zlabel("Z [m]")
    ax3.set_title("(c) 3D Helical Coil Global $M_{a,XX}(\\theta)$\n(Anisotropic Frenet Rotation)")

    fig.suptitle(
        "Bonus Example: Helical Coil Wrapping Around Cylinder — 2D Meridional BEM & 3D Rotated MATRIX27",
        fontsize=12.0, fontweight="bold",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig_path = os.path.join(OUT_FIG, "example_helical_coil_fsi.png")
    fig.savefig(fig_path, dpi=150)
    plt.close(fig)

    summary = {
        "spec": {
            "r_inner_cyl_m": spec.r_inner_cyl,
            "r_coil_center_m": spec.r_coil_center,
            "tube_od_m": spec.tube_od,
            "g_over_D": spec.radial_gap / spec.tube_od,
            "P_over_D": spec.turn_pitch / spec.tube_od,
            "pitch_angle_deg": round(float(np.rad2deg(spec.pitch_angle_rad)), 3),
        },
        "middle_turn_normalized": {
            "m_a_radial_over_M1": round(res["m_a_radial"] / m1, 4),
            "m_a_binormal_over_M1": round(res["m_a_binormal"] / m1, 4),
            "m_a_cyl_radial_over_M1": round(res["m_a_cyl_radial"] / m1, 4),
            "m_a_turn_adj_r_over_M1": round(res["m_a_turn_adj_r"] / m1, 4),
            "m_a_turn_adj_b_over_M1": round(res["m_a_turn_adj_b"] / m1, 4),
        },
        "matrix27_export": mac_summary,
    }
    data_path = os.path.join(OUT_DATA, "helical_coil_summary.json")
    with open(data_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(f"Saved figure: {fig_path}")
    print(f"Saved macro:  {mac_path}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
