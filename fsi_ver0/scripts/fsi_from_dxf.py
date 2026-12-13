"""Clean SpaceClaim DXF -> 2D Laplace BEM Added Mass & ANSYS MATRIX27 CLI.

Unified default ANSYS unit system: mm, ton(tonne), s, N, MPa (`--ansys-unit mm_ton`).
(Optional `--ansys-unit si` for m, kg, s, N, Pa.)

Outputs:
1. `*_dxf_check.png`: Cross-section verification plot with Body IDs (B1, B2, ...).
2. `*_Ma_per_unit_length.csv`: Pure 2D added mass matrix per unit length
   ([ton/mm] for mm_ton, [kg/m] for si) — independent of length, BC, or element type.
3. `*_matrix27.mac`: Pure ANSYS MAPDL MATRIX27 + Dummy Nodes macro.
4. `*_fsi_summary.json`: Coupling strength table, acoustic incompressibility limit,
   and MATRIX27 verification metrics.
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

from fsi_ver0.analytical import added_mass_isolated_cylinder
from fsi_ver0.ansys_bridge import export_matrix27_apdl_macro
from fsi_ver0.diagnostics import evaluate_2d_bem_diagnostics
from fsi_ver0.dxf_reader import load_dxf_cross_section, write_sample_spaceclaim_dxf
from fsi_ver0.laplace_2d import Laplace2DBEMSolver


def _prepend_dummy_nodes_header(
    macro_text: str,
    bodies,
    n_targets: int,
    stations_out: np.ndarray,
    node_id_table: np.ndarray,
    ansys_unit: str,
    rho_si: float,
    sonc_si: float,
) -> str:
    """Prepend unit banner and ANSYS Dummy Node creation for surrounding structures."""
    is_mm = ansys_unit == "mm_ton"
    len_scale = 1e3 if is_mm else 1.0
    len_label = "mm" if is_mm else "m"
    mass_label = "ton" if is_mm else "kg"
    unit_banner = "mm, ton(tonne), s, N, MPa" if is_mm else "m, kg, s, N, Pa"
    rho_disp = f"{rho_si * 1e-12:.4e} ton/mm^3 ({rho_si:.2f} kg/m^3)" if is_mm else f"{rho_si:.2f} kg/m^3"
    sonc_disp = f"{sonc_si * 1e3:.1f} mm/s ({sonc_si:.1f} m/s)" if is_mm else f"{sonc_si:.1f} m/s"

    header = [
        "! =========================================================================",
        f"! ANSYS UNIT SYSTEM: {unit_banner}",
        f"!   Node coords in [{len_label}], MATRIX27 mass entries in [{mass_label}]",
        f"!   Fluid DENS = {rho_disp}, SONC = {sonc_disp}",
        "! -------------------------------------------------------------------------",
        "! Usage in ANSYS MAPDL / Mechanical Command Snippet:",
        "!   - Uses *GET, FSI_NOFF / FSI_ETOFF / FSI_ROFF so IDs NEVER collide",
        "!     with existing nodes, element types, or real constants in your model!",
        "!   - Target nodes: connect to BEAM188 nodes OR RBE3 pilot nodes",
        "!   - Modal Analysis:     D, FSI_DUMMY_NODES, ALL, 0   (fix dummy nodes)",
        "!   - Transient/Harmonic: Apply global u_L(z_k, t) as D BC on dummy nodes",
        "!     -> MATRIX27 automatically applies -M_a,sL * u_ddot_L(z_k, t)!",
        "! =========================================================================",
        "/PREP7",
        "*GET, FSI_NOFF, NODE, 0, NUM, MAX   ! Collision-free node ID offset",
        f"! Dummy Nodes for Surrounding Structures & Vessel (coords in {len_label})",
    ]
    dummy_nids = []
    for b_idx in range(n_targets, len(bodies)):
        b = bodies[b_idx]
        cx, cy = np.mean(b.vertices, axis=0) * len_scale
        header.append(f"! --- Surrounding Body: {b.name} (X={cx:.3f} {len_label}, Y={cy:.3f} {len_label}) ---")
        for k, zk in enumerate(stations_out):
            nid = int(node_id_table[k, b_idx])
            dummy_nids.append(nid)
            header.append(f"N, FSI_NOFF+{nid}, {cx:.6f}, {cy:.6f}, {float(zk):.6f}")

    header.append("NSEL, NONE")
    for nid in dummy_nids:
        header.append(f"NSEL, A, NODE, , FSI_NOFF+{nid}")
    header.append("CM, FSI_DUMMY_NODES, NODE")
    header.append("ALLSEL, ALL")
    header.append("")

    # Apply FSI_NOFF+ offset to dummy node references inside E, NodeI, NodeJ lines
    dummy_set = set(dummy_nids)
    patched_lines = []
    for line in macro_text.splitlines():
        if line.startswith("E, "):
            parts = [p.strip() for p in line[3:].split(",")]
            if len(parts) == 2:
                ni, nj = int(parts[0]), int(parts[1])
                si = f"FSI_NOFF+{ni}" if ni in dummy_set else f"{ni}"
                sj = f"FSI_NOFF+{nj}" if nj in dummy_set else f"{nj}"
                patched_lines.append(f"E, {si}, {sj}")
                continue
        patched_lines.append(line)

    return "\n".join(header) + "\n" + "\n".join(patched_lines) + "\n"


def run_dxf_pipeline(
    dxf_path: str,
    dxf_unit: str = "mm",
    ansys_unit: str = "mm_ton",
    rho: float = 998.2,
    sonc: float = 1482.0,
    dz: Optional[float] = None,
    length: float = 1200.0,
    n_stations: int = 11,
    target_bodies: str = "",
    prune_tol: float = 0.0,
    out_dir: str = "",
) -> Dict[str, object]:
    """Run SpaceClaim DXF -> 2D BEM -> Pure M_a CSV & ANSYS MATRIX27 macro.

    Parameters
    ----------
    dxf_path : str
        Input ASCII DXF cross-section path.
    dxf_unit : {'mm', 'm', 'cm', 'inch'}
        Drawing unit of the DXF file (default 'mm').
    ansys_unit : {'mm_ton', 'si'}
        Consistent ANSYS output unit system:
        - 'mm_ton' (default): mm, ton, s, N, MPa (MATRIX27 in ton, dz/length in mm)
        - 'si':               m, kg, s, N, Pa    (MATRIX27 in kg, dz/length in m)
    rho : float
        Fluid density in SI [kg/m^3] (default 998.2; auto-converted to ton/mm^3 if mm_ton).
    sonc : float
        Fluid speed of sound in SI [m/s] (default 1482.0; used for acoustic validity limit).
    dz : float, optional
        Single representative slice thickness (in mm if mm_ton, m if si).
        If provided, generates 1 station of MATRIX27 for that exact slice length.
    length : float
        Total submerged length (in mm if mm_ton [default 1200.0], m if si),
        used when `dz is None`.
    n_stations : int
        Number of uniform axial stations along `length` (used when `dz is None`).
    target_bodies : str
        Optional comma-separated 1-based Body IDs (e.g. '1,3') to mark as local targets.
    prune_tol : float
        Relative coupling magnitude cutoff (e.g. 0.01 = 1%) for weak MATRIX27 pairs.
    """
    if ansys_unit not in ("mm_ton", "si"):
        raise ValueError("ansys_unit must be 'mm_ton' or 'si'.")

    target_ids = (
        [int(tok.strip()) for tok in target_bodies.split(",") if tok.strip()]
        if target_bodies.strip()
        else None
    )
    parsed = load_dxf_cross_section(dxf_path, unit=dxf_unit, target_indices_1based=target_ids)
    bodies = parsed["bodies"]
    n_targets = parsed["n_tubes"]
    n_heavy = parsed["n_heavy"]

    # Solve 2D Laplace BEM internally in SI (m, kg) -> ma_si [kg/m]
    solver = Laplace2DBEMSolver(bodies, rho=rho)
    bem_res = solver.solve_added_mass()
    ma_si = bem_res["M_a"]  # [kg/m]
    dof_names = bem_res["dof_names"]

    # Acoustic incompressibility validity check based on SONC and characteristic vessel diameter
    d_vessel_m = 2.0 * np.sqrt(bodies[-1].area / np.pi)
    f_cavity_hz = sonc / (2.0 * max(d_vessel_m, 1e-6))
    if parsed["tube_meta"]:
        d_local_m = float(np.max([tm["od_mm"] for tm in parsed["tube_meta"]])) * 1e-3
    else:
        d_local_m = 0.25 * d_vessel_m
    f_incomp_local_hz = sonc / (8.0 * max(d_local_m, 1e-6))

    # Unit conversion for ANSYS outputs
    is_mm = ansys_unit == "mm_ton"
    # 1 kg/m = 1e-3 ton / 1e3 mm = 1e-6 ton/mm
    ma_per_len_out = ma_si * 1e-6 if is_mm else ma_si
    ma_unit_str = "ton/mm" if is_mm else "kg/m"
    mass_unit_str = "ton" if is_mm else "kg"
    len_unit_str = "mm" if is_mm else "m"

    base_name = os.path.splitext(os.path.basename(dxf_path))[0]
    if not out_dir:
        out_dir = os.path.dirname(os.path.abspath(dxf_path))
    os.makedirs(out_dir, exist_ok=True)

    # 1. Cross-section verification plot
    fig, ax = plt.subplots(figsize=(6.8, 6.4), dpi=150)
    for _, lp in parsed["ignored_loops"]:
        pts_mm = lp.vertices * 1e3
        ax.add_patch(Polygon(pts_mm, closed=True, fill=False, edgecolor="orange", ls="--", lw=1.1))
    for b in bodies:
        pts_mm = b.vertices * 1e3
        if b.is_outer:
            ax.add_patch(Polygon(pts_mm, closed=True, fill=False, edgecolor="black", lw=2.2))
        else:
            is_tgt = b.name.startswith(("Tube", "Target"))
            fc = "#63b3ed" if is_tgt else "#4a5568"
            ax.add_patch(Polygon(pts_mm, closed=True, facecolor=fc, edgecolor="black", lw=1.2, alpha=0.85))
            cx, cy = np.mean(pts_mm, axis=0)
            ax.text(cx, cy, b.name, ha="center", va="center", fontsize=8, fontweight="bold",
                    color="black" if is_tgt else "white")

    ax.autoscale_view()
    ax.set_aspect("equal")
    ax.set_xlabel("X [mm]")
    ax.set_ylabel("Y [mm]")
    ax.set_title(
        f"DXF Verification: {base_name}\n"
        f"Targets={n_targets}, Surrounding={n_heavy}, Auto-Ignored={len(parsed['ignored_loops'])}"
    )
    ax.grid(True, alpha=0.3)
    fig_path = os.path.join(out_dir, f"{base_name}_dxf_check.png")
    fig.savefig(fig_path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    # 2. Pure per-unit-length added mass matrix CSV (independent of length/BC/element type!)
    csv_path = os.path.join(out_dir, f"{base_name}_Ma_per_{len_unit_str}.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([f"DOF [{ma_unit_str}]"] + dof_names)
        for name, row in zip(dof_names, ma_per_len_out):
            writer.writerow([name] + [f"{val:.8e}" for val in row])

    # 3. ANSYS MATRIX27 macro
    if dz is not None:
        stations_out = np.array([0.0], dtype=float)
        # Single station with exact slice thickness `dz`
        ma_for_export = ma_per_len_out * float(dz)
    elif n_stations <= 1:
        stations_out = np.array([0.0], dtype=float)
        ma_for_export = ma_per_len_out * float(length)
    else:
        stations_out = np.linspace(0.0, float(length), int(n_stations))
        ma_for_export = ma_per_len_out

    node_id_table = np.array(
        [[(b + 1) * 1000 + (k + 1) for b in range(len(bodies))] for k in range(len(stations_out))],
        dtype=int,
    )
    raw_mac, mac_summary = export_matrix27_apdl_macro(
        ma_per_length=ma_for_export,
        body_names=[b.name for b in bodies],
        z_stations=stations_out,
        node_id_table=node_id_table,
        prune_rel_tol=prune_tol,
        title=f"DXF-Derived FSI MATRIX27 ({base_name}, unit={ansys_unit})",
    )
    full_mac = _prepend_dummy_nodes_header(
        raw_mac, bodies, n_targets, stations_out, node_id_table, ansys_unit, rho, sonc
    )
    mac_path = os.path.join(out_dir, f"{base_name}_matrix27.mac")
    with open(mac_path, "w", encoding="utf-8") as f:
        f.write(full_mac)

    # 4. Target coupling ratios summary (dimensionless, unit-independent!)
    coupling_table = []
    for i, tm in enumerate(parsed["tube_meta"]):
        m1_si = added_mass_isolated_cylinder(0.5 * tm["od_mm"] * 1e-3, rho)
        row = {
            "target": tm["name"],
            "self_Mxx_over_M1": round(float(ma_si[2 * i, 2 * i] / m1_si), 4),
            "self_Myy_over_M1": round(float(ma_si[2 * i + 1, 2 * i + 1] / m1_si), 4),
        }
        for h_i in range(n_heavy):
            b_idx = n_targets + h_i
            row[f"to_{bodies[b_idx].name}_x_over_M1"] = round(float(ma_si[2 * i, 2 * b_idx] / m1_si), 4)
        coupling_table.append(row)

    diag = evaluate_2d_bem_diagnostics(
        bodies=bodies, ma_si=ma_si, rho=rho, sonc=sonc, symmetry_error=bem_res["symmetry_error"]
    )

    summary = {
        "dxf_file": dxf_path,
        "diagnostics": diag,
        "unit_system": {
            "ansys_unit": ansys_unit,
            "length": len_unit_str,
            "mass": mass_unit_str,
            "ma_per_length": ma_unit_str,
            "rho_kg_per_m3": rho,
            "sonc_m_per_s": sonc,
        },
        "acoustic_validity": {
            "f_incomp_local_hz": round(float(f_incomp_local_hz), 1),
            "f_vessel_cavity_hz": round(float(f_cavity_hz), 1),
        },
        "detected": {
            "n_targets": n_targets,
            "n_surrounding": n_heavy,
            "n_ignored_inner_or_outer": len(parsed["ignored_loops"]),
            "targets": parsed["tube_meta"],
            "surrounding": parsed["heavy_meta"],
        },
        "bem_symmetry_error": bem_res["symmetry_error"],
        "target_coupling_ratios": coupling_table,
        "ansys_matrix27": mac_summary,
        "outputs": {
            "check_plot": fig_path,
            "ma_csv": csv_path,
            "ansys_macro": mac_path,
        },
    }
    json_path = os.path.join(out_dir, f"{base_name}_fsi_summary.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    return summary


def main():
    parser = argparse.ArgumentParser(
        description="SpaceClaim DXF -> 2D Laplace BEM Added Mass & ANSYS MATRIX27 CLI (Default: mm, ton, N, MPa)"
    )
    parser.add_argument("--dxf", type=str, default="", help="Input ASCII DXF file (if omitted, generates & runs sample)")
    parser.add_argument("--dxf-unit", type=str, default="mm", help="DXF drawing unit: mm (default), m, cm, inch")
    parser.add_argument(
        "--ansys-unit", type=str, default="mm_ton", choices=["mm_ton", "si"],
        help="ANSYS consistent unit system: mm_ton (default: mm, ton, s, N, MPa) or si (m, kg, s, N, Pa)",
    )
    parser.add_argument("--rho", type=float, default=998.2, help="Fluid density DENS [kg/m^3] (default 998.2; auto-converted to ton/mm^3)")
    parser.add_argument("--sonc", type=float, default=1482.0, help="Fluid speed of sound SONC [m/s] (default 1482.0; for acoustic limit check)")
    parser.add_argument("--dz", type=float, default=None, help="Single slice thickness (mm for mm_ton, m for si) to generate 1 representative MATRIX27 set")
    parser.add_argument("--length", type=float, default=1200.0, help="Total length (mm for mm_ton [default 1200], m for si) when --dz is not set")
    parser.add_argument("--n-stations", type=int, default=11, help="Number of uniform axial stations along --length")
    parser.add_argument("--target-bodies", type=str, default="", help="Comma-separated 1-based Body IDs (e.g. '1,3') to mark as local targets")
    parser.add_argument("--prune-tol", type=float, default=0.0, help="Relative coupling cutoff (e.g. 0.01 = 1%%) to omit weak MATRIX27 pairs")
    parser.add_argument("--out-dir", type=str, default="", help="Output directory")
    args = parser.parse_args()

    dxf_path = args.dxf
    out_dir = args.out_dir
    if not dxf_path:
        default_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "dxf_demo"))
        os.makedirs(default_dir, exist_ok=True)
        dxf_path = os.path.join(default_dir, "sample_spaceclaim_L_baffle.dxf")
        write_sample_spaceclaim_dxf(dxf_path)
        if not out_dir:
            out_dir = default_dir

    summary = run_dxf_pipeline(
        dxf_path=dxf_path,
        dxf_unit=args.dxf_unit,
        ansys_unit=args.ansys_unit,
        rho=args.rho,
        sonc=args.sonc,
        dz=args.dz,
        length=args.length,
        n_stations=args.n_stations,
        target_bodies=args.target_bodies,
        prune_tol=args.prune_tol,
        out_dir=out_dir,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
