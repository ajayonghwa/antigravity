"""Axisymmetric 3D Laplace Demo:
Different-Diameter Stacked Circular Disks + Hemispherical Dome inside a Cylindrical Vessel.
Computes BOTH:
  - Vertical (UZ, m=0) 3D hydrodynamic added mass & squeeze-coupling
  - Lateral  (UX/UY, m=1) 3D hydrodynamic added mass & coupling
and exports a verified 3D (UX, UY, UZ) ANSYS MATRIX27 macro!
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
from fsi_ver0.axisymmetric_3d import (
    Axisymmetric3DBEMSolver,
    export_axisymmetric_3d_matrix27,
    make_axi_cylindrical_vessel,
    make_axi_disk,
    make_axi_hemisphere_dome,
)

OUT_FIG = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "figures"))
OUT_ANSYS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "ansys"))
OUT_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "data"))


def main():
    os.makedirs(OUT_FIG, exist_ok=True)
    os.makedirs(OUT_ANSYS, exist_ok=True)
    os.makedirs(OUT_DATA, exist_ok=True)
    rho = WATER_20C.density

    vessel = make_axi_cylindrical_vessel("Vessel", r_vessel=0.30, z_bottom=-0.32, z_top=0.35)
    disk_lo = make_axi_disk("DiskLower (R=180mm)", z_center=-0.10, radius=0.18, thickness=0.02)
    disk_hi = make_axi_disk("DiskUpper (R=140mm)", z_center=0.00, radius=0.14, thickness=0.02)
    dome = make_axi_hemisphere_dome("TopDome (R=120mm)", z_base=0.09, radius=0.12, facing_up=True)

    bodies = [disk_lo, disk_hi, dome, vessel]
    short_names = ["DiskLo", "DiskHi", "Dome", "Vessel"]
    res = Axisymmetric3DBEMSolver(bodies, rho=rho).solve_added_mass(direction="both")
    mz = res["M_a_vertical_Z"]
    mx = res["M_a_lateral_XY"]

    # Export 3D (UX, UY, UZ) MATRIX27 macro
    mac, mac_summary = export_axisymmetric_3d_matrix27(
        short_names, [1001, 2001, 3001, 4001], ma_vertical_z=mz, ma_lateral_xy=mx
    )
    mac_path = os.path.join(OUT_ANSYS, "matrix27_axisymmetric_disks_dome.mac")
    with open(mac_path, "w", encoding="utf-8") as f:
        f.write(mac)

    # Vertical gap sweep between DiskLower and DiskUpper (h/D_upper from 0.1 to 1.5)
    gaps_h = [0.02, 0.04, 0.08, 0.14, 0.22, 0.35]
    m_z_self_hi, m_z_cross_lo_hi, m_x_self_hi = [], [], []
    m_disk_iso = (8.0 / 3.0) * rho * (0.14**3)
    for h in gaps_h:
        v_s = make_axi_cylindrical_vessel("V", 0.30, -0.30, 0.35 + h)
        d1 = make_axi_disk("D1", -0.05, 0.18, 0.02, n_radial=18, n_edge=4)
        d2 = make_axi_disk("D2", -0.05 + 0.02 + h, 0.14, 0.02, n_radial=18, n_edge=4)
        rs = Axisymmetric3DBEMSolver([d1, d2, v_s], rho=rho).solve_added_mass(direction="both")
        m_z_self_hi.append(rs["M_a_vertical_Z"][1, 1] / m_disk_iso)
        m_z_cross_lo_hi.append(abs(rs["M_a_vertical_Z"][0, 1]) / m_disk_iso)
        m_x_self_hi.append(rs["M_a_lateral_XY"][1, 1] / m_disk_iso)

    # --- Plot 3-panel Figure ---
    fig, axes = plt.subplots(1, 3, figsize=(16.5, 5.2), dpi=150)

    # (a) Meridian cross-section (mirrored -r to +r for intuitive 3D view)
    ax = axes[0]
    for b, sname in zip(bodies, short_names):
        rz = b.rz_points
        full_rz = np.vstack([rz, np.column_stack([-rz[::-1, 0], rz[::-1, 1]])])
        if b.is_outer:
            ax.add_patch(Polygon(full_rz * 1e3, closed=True, fill=False, edgecolor="black", lw=2.0))
        else:
            fc = "#4299e1" if "Dome" in sname else "#718096"
            ax.add_patch(Polygon(full_rz * 1e3, closed=True, facecolor=fc, edgecolor="black", lw=1.2, alpha=0.85))
            zc = float(np.mean(rz[:, 1])) * 1e3
            ax.text(0.0, zc, sname, ha="center", va="center", color="white", fontweight="bold", fontsize=8.5)
    ax.axvline(0.0, color="gray", ls="--", lw=1.0)
    ax.set_xlim(-330, 330)
    ax.set_ylim(-350, 380)
    ax.set_aspect("equal")
    ax.set_xlabel("Radius $r$ [mm]")
    ax.set_ylabel("Elevation $z$ [mm]")
    ax.set_title("(a) Axisymmetric 3D Geometry\n(Different-Diameter Disks + Dome)")
    ax.grid(True, alpha=0.25)

    # (b) Vertical (UZ) vs Lateral (UX/UY) Added Mass Matrix Comparison (3 internal bodies)
    ax = axes[1]
    sub_z = mz[:3, :3]
    vmax = np.max(np.abs(sub_z))
    im = ax.imshow(sub_z, cmap="coolwarm", vmin=-vmax, vmax=vmax)
    plt.colorbar(im, ax=ax, shrink=0.82, label="3D Vertical $M_{a,ij}^{(Z)}$ [kg]")
    ax.set_xticks(range(3))
    ax.set_xticklabels(short_names[:3])
    ax.set_yticks(range(3))
    ax.set_yticklabels(short_names[:3])
    for i in range(3):
        for j in range(3):
            v = sub_z[i, j]
            ax.text(j, i, f"{v:+.2f}\n(X:{mx[i,j]:+.2f})", ha="center", va="center", fontsize=8.0,
                    color="white" if abs(v) > 0.55 * vmax else "black", fontweight="bold")
    ax.set_title("(b) 3D Added Mass [kg]: Vertical $M_a^{(Z)}$\n(with Lateral $M_a^{(X)}$ in parentheses)")

    # (c) Vertical squeeze-coupling vs gap h/D_upper
    ax = axes[2]
    h_over_d = np.array(gaps_h) / (2.0 * 0.14)
    ax.plot(h_over_d, m_z_self_hi, "r-o", lw=2.2, label="Vertical Self $M_{22}^{(Z)} / M_{\\mathrm{disk,iso}}$")
    ax.plot(h_over_d, m_z_cross_lo_hi, "b--s", lw=2.0, label="Vertical Cross $|M_{12}^{(Z)}| / M_{\\mathrm{disk,iso}}$")
    ax.plot(h_over_d, m_x_self_hi, "g:^", lw=1.8, label="Lateral Self $M_{22}^{(X)} / M_{\\mathrm{disk,iso}}$")
    ax.axhline(1.0, color="gray", ls=":", lw=1.2, label="Isolated Disk $(8/3)\\rho R^3$")
    ax.set_xlabel("Vertical Gap Ratio $h / D_{\\mathrm{upper}}$")
    ax.set_ylabel("Normalized 3D Added Mass")
    ax.set_title("(c) Vertical Squeeze Coupling Between Stacked Disks")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8.0)

    fig.suptitle(
        "Axisymmetric 3D Laplace BEM — Vertical (m=0, UZ) & Lateral (m=1, UX/UY) Coupling",
        fontsize=12.0, fontweight="bold",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig_path = os.path.join(OUT_FIG, "example_axisymmetric_3d_disks_dome.png")
    fig.savefig(fig_path, dpi=150)
    plt.close(fig)

    summary = {
        "bodies": short_names,
        "M_a_vertical_Z_kg": np.round(mz, 4).tolist(),
        "M_a_lateral_XY_kg": np.round(mx, 4).tolist(),
        "symmetry_error_Z": res["symmetry_error_Z"],
        "symmetry_error_XY": res["symmetry_error_XY"],
        "matrix27_export": mac_summary,
    }
    with open(os.path.join(OUT_DATA, "axisymmetric_3d_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(f"Saved figure: {fig_path}")
    print(f"Saved macro:  {mac_path}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
