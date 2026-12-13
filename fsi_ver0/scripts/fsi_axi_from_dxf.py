"""One-Click SpaceClaim Vertical Section DXF -> 3D Axisymmetric Laplace BEM & MATRIX27 CLI.

Unified default ANSYS unit system: mm, ton(tonne), s, N, MPa (`--ansys-unit mm_ton`).
Computes exact 3D vertical (m=0, UZ) and/or lateral (m=1, UX/UY) added mass matrices
directly from a SpaceClaim vertical section DXF (auto-detecting the rotation axis r=0).
"""

import argparse
import csv
import json
import os
import sys
from typing import Dict, Optional
import numpy as np

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_fsi")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.axi_dxf_reader import load_axisymmetric_dxf, write_sample_axisymmetric_dxf
from fsi_ver0.axisymmetric_3d import Axisymmetric3DBEMSolver, export_axisymmetric_3d_matrix27


def run_axi_dxf_pipeline(
    dxf_path: str,
    dxf_unit: str = "mm",
    ansys_unit: str = "mm_ton",
    rho: float = 998.2,
    sonc: float = 1482.0,
    direction: str = "both",
    axis_x_mm: Optional[float] = None,
    out_dir: str = "",
) -> Dict[str, object]:
    """Run SpaceClaim Vertical Section DXF -> 3D Axisymmetric BEM -> CSV & 3D MATRIX27."""
    if ansys_unit not in ("mm_ton", "si"):
        raise ValueError("ansys_unit must be 'mm_ton' or 'si'.")
    if direction not in ("vertical", "lateral", "both"):
        raise ValueError("direction must be 'vertical', 'lateral', or 'both'.")

    parsed = load_axisymmetric_dxf(dxf_path, unit=dxf_unit, axis_x_mm=axis_x_mm)
    bodies = parsed["bodies"]
    body_names = [b.name for b in bodies]

    solver = Axisymmetric3DBEMSolver(bodies, rho=rho)
    res = solver.solve_added_mass(direction=direction)

    # 3D fluid volume conservation check
    v_fluid = bodies[-1].volume_3d - sum(b.volume_3d for b in bodies[:-1])
    m_fluid_si = rho * v_fluid
    ones = np.ones(len(bodies))
    vol_err_z = (
        100.0 * abs(float(ones @ res["M_a_vertical_Z"] @ ones) - m_fluid_si) / m_fluid_si
        if "M_a_vertical_Z" in res else None
    )
    vol_err_xy = (
        100.0 * abs(float(ones @ res["M_a_lateral_XY"] @ ones) - m_fluid_si) / m_fluid_si
        if "M_a_lateral_XY" in res else None
    )

    # Acoustic validity check
    r_vessel_m = float(np.max(bodies[-1].rz_points[:, 0]))
    h_vessel_m = float(np.ptp(bodies[-1].rz_points[:, 1]))
    f_cavity_hz = sonc / (2.0 * max(2.0 * r_vessel_m, h_vessel_m, 1e-6))

    is_mm = ansys_unit == "mm_ton"
    mass_scale = 1e-3 if is_mm else 1.0  # 1 kg = 1e-3 ton
    mass_label = "ton" if is_mm else "kg"
    len_label = "mm" if is_mm else "m"

    mz_out = res["M_a_vertical_Z"] * mass_scale if "M_a_vertical_Z" in res else None
    mxy_out = res["M_a_lateral_XY"] * mass_scale if "M_a_lateral_XY" in res else None

    base_name = os.path.splitext(os.path.basename(dxf_path))[0]
    if not out_dir:
        out_dir = os.path.dirname(os.path.abspath(dxf_path))
    os.makedirs(out_dir, exist_ok=True)

    # 1. Verification plot (mirrored -r to +r showing detected rotation axis!)
    fig, ax = plt.subplots(figsize=(7.2, 6.4), dpi=150)
    for b in bodies:
        rz_mm = b.rz_points * 1e3
        if b.is_closed:
            ax.add_patch(Polygon(rz_mm, closed=True, facecolor="#63b3ed", edgecolor="black", lw=1.2, zorder=5))
            rz_l = np.column_stack([-rz_mm[:, 0], rz_mm[:, 1]])
            ax.add_patch(Polygon(rz_l, closed=True, facecolor="#63b3ed", edgecolor="black", lw=0.8, alpha=0.35, ls="--"))
            ax.text(float(np.mean(rz_mm[:, 0])), float(np.mean(rz_mm[:, 1])), b.name,
                    ha="center", va="center", fontsize=7.5, fontweight="bold", zorder=6)
        else:
            full_rz = np.vstack([rz_mm, np.column_stack([-rz_mm[::-1, 0], rz_mm[::-1, 1]])])
            if b.is_outer:
                ax.add_patch(Polygon(full_rz, closed=True, fill=False, edgecolor="black", lw=2.2))
            else:
                ax.add_patch(Polygon(full_rz, closed=True, facecolor="#4a5568", edgecolor="black", lw=1.2, alpha=0.85))
                ax.text(0.0, float(np.mean(rz_mm[:, 1])), b.name, ha="center", va="center",
                        color="white", fontsize=8.0, fontweight="bold")
    ax.axvline(0.0, color="red", ls="-.", lw=1.4, label=f"Detected Rotation Axis ($X_c={parsed['axis_x_mm']:.1f}$ mm)")
    ax.autoscale_view()
    ax.set_aspect("equal")
    ax.set_xlabel("Radial Coord. $r$ [mm] (Right half solved; Left dashed = mirror)")
    ax.set_ylabel("Axial Coord. $z$ [mm]")
    ax.set_title(
        f"Axisymmetric 3D DXF Check: {base_name}\n"
        f"Mode={parsed['section_mode']}, Bodies={len(bodies)-1}+Vessel, Ignored={len(parsed['ignored_loops'])}"
    )
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8.2, loc="upper right")
    fig_path = os.path.join(out_dir, f"{base_name}_axi_dxf_check.png")
    fig.savefig(fig_path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    # 2. Export CSVs
    outputs: Dict[str, str] = {"check_plot": fig_path}
    if mz_out is not None:
        csv_z = os.path.join(out_dir, f"{base_name}_Ma_vertical_Z_{mass_label}.csv")
        with open(csv_z, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([f"Body_UZ [{mass_label}]"] + body_names)
            for nm, row in zip(body_names, mz_out):
                w.writerow([nm] + [f"{v:.8e}" for v in row])
        outputs["ma_vertical_csv"] = csv_z

    if mxy_out is not None:
        csv_xy = os.path.join(out_dir, f"{base_name}_Ma_lateral_XY_{mass_label}.csv")
        with open(csv_xy, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([f"Body_UX_UY [{mass_label}]"] + body_names)
            for nm, row in zip(body_names, mxy_out):
                w.writerow([nm] + [f"{v:.8e}" for v in row])
        outputs["ma_lateral_csv"] = csv_xy

    # 3. Export 3D (UX, UY, UZ) ANSYS MATRIX27 macro in chosen unit system
    node_ids = [(k + 1) * 1000 + 1 for k in range(len(bodies))]
    mac_body, mac_summary = export_axisymmetric_3d_matrix27(
        body_names, node_ids, ma_vertical_z=mz_out, ma_lateral_xy=mxy_out
    )
    unit_banner = "mm, ton(tonne), s, N, MPa" if is_mm else "m, kg, s, N, Pa"
    len_scale = 1e3 if is_mm else 1.0
    hdr = [
        "! =========================================================================",
        f"! AXISYMMETRIC 3D FSI MATRIX27 — UNIT SYSTEM: {unit_banner}",
        f"!   Direction={direction}, MATRIX27 masses in [{mass_label}], coords in [{len_label}]",
        f"!   Fluid DENS={rho:.2f} kg/m^3, SONC={sonc:.1f} m/s",
        "! =========================================================================",
        "/PREP7",
    ]
    for b, nid in zip(bodies, node_ids):
        zc = float(np.mean(b.rz_points[:, 1])) * len_scale
        hdr.append(f"N, {nid}, 0.0, 0.0, {zc:.6f}   ! {b.name} representative node")
    hdr.append("")

    mac_path = os.path.join(out_dir, f"{base_name}_axi_matrix27.mac")
    with open(mac_path, "w", encoding="utf-8") as f:
        f.write("\n".join(hdr) + "\n" + mac_body)
    outputs["ansys_macro"] = mac_path

    summary = {
        "dxf_file": dxf_path,
        "section_mode": parsed["section_mode"],
        "detected_axis_x_mm": parsed["axis_x_mm"],
        "unit_system": {"ansys_unit": ansys_unit, "mass": mass_label, "length": len_label, "rho_kg_per_m3": rho, "sonc_m_per_s": sonc},
        "direction": direction,
        "acoustic_cavity_limit_hz": round(float(f_cavity_hz), 1),
        "bodies": parsed["body_meta"],
        "fluid_mass_conservation_err_pct": {
            "vertical_Z": round(vol_err_z, 4) if vol_err_z is not None else None,
            "lateral_XY": round(vol_err_xy, 4) if vol_err_xy is not None else None,
        },
        "matrix27": mac_summary,
        "outputs": outputs,
    }
    json_path = os.path.join(out_dir, f"{base_name}_axi_summary.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    return summary


def main():
    parser = argparse.ArgumentParser(description="SpaceClaim Vertical DXF -> 3D Axisymmetric BEM & MATRIX27 CLI")
    parser.add_argument("--dxf", type=str, default="", help="Input vertical section DXF (if omitted, runs sample)")
    parser.add_argument("--dxf-unit", type=str, default="mm", help="DXF drawing unit (default mm)")
    parser.add_argument("--ansys-unit", type=str, default="mm_ton", choices=["mm_ton", "si"])
    parser.add_argument("--rho", type=float, default=998.2, help="Fluid density DENS [kg/m^3]")
    parser.add_argument("--sonc", type=float, default=1482.0, help="Fluid speed of sound SONC [m/s]")
    parser.add_argument("--direction", type=str, default="both", choices=["vertical", "lateral", "both"])
    parser.add_argument("--axis-x-mm", type=float, default=None, help="Optional explicit rotation axis X [mm]")
    parser.add_argument("--out-dir", type=str, default="", help="Output directory")
    args = parser.parse_args()

    dxf_path = args.dxf
    out_dir = args.out_dir
    if not dxf_path:
        default_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "axi_dxf_demo"))
        os.makedirs(default_dir, exist_ok=True)
        dxf_path = os.path.join(default_dir, "sample_axi_vessel_disk_coil.dxf")
        write_sample_axisymmetric_dxf(dxf_path)
        if not out_dir:
            out_dir = default_dir

    summary = run_axi_dxf_pipeline(
        dxf_path=dxf_path,
        dxf_unit=args.dxf_unit,
        ansys_unit=args.ansys_unit,
        rho=args.rho,
        sonc=args.sonc,
        direction=args.direction,
        axis_x_mm=args.axis_x_mm,
        out_dir=out_dir,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
