"""One-Click SpaceClaim DXF -> FSI Screening, Wet Modes & ANSYS MATRIX27/Dummy-Node CLI.

Usage example:
    MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_from_dxf.py \
        --dxf outputs/data/sample_spaceclaim_section.dxf \
        --unit mm --length 1.20 --tube-thickness-mm 1.5 --bc cantilever \
        --n-stations 11 --ansys-mode shell3d
"""

import argparse
import json
import os
import sys
from typing import Dict
import numpy as np

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_fsi")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.analytical import WATER_20C, WATER_300C_PWR, added_mass_isolated_cylinder
from fsi_ver0.ansys_bridge import export_matrix27_apdl_macro
from fsi_ver0.beam_fsi import MultiTubeBeamFSI, TubeProperties
from fsi_ver0.dxf_reader import load_dxf_cross_section, write_sample_spaceclaim_dxf
from fsi_ver0.laplace_2d import Laplace2DBEMSolver


def _append_dummy_and_rbe3_scaffold(
    macro_text: str,
    bodies,
    n_tubes: int,
    z_stations: np.ndarray,
    node_id_table: np.ndarray,
    ansys_mode: str,
) -> str:
    """Prepend ANSYS APDL Dummy-Node creation (for surrounding heavy structures & vessel)
    and optional RBE3 pilot-node comments/commands for 3D shell/solid tube models."""
    header = [
        "! =========================================================================",
        f"! AUTO-GENERATED DUMMY NODES & FSI COUPLING SCAFFOLD (mode={ansys_mode})",
        "! -------------------------------------------------------------------------",
        "! Usage in ANSYS MAPDL / Mechanical Command Snippet:",
        "!   - Modal Analysis:     D, FSI_DUMMY_NODES, ALL, 0   (fix dummy nodes)",
        "!   - Transient/Harmonic: Apply global u_L(z_k, t) as D BC on dummy nodes",
        "!     -> MATRIX27 automatically applies -M_a,sL * u_ddot_L(z_k, t)!",
        "! =========================================================================",
        "/PREP7",
        "! 1. Create Dummy Nodes for Surrounding Heavy Structures & Vessel",
    ]
    dummy_nids = []
    for b_idx in range(n_tubes, len(bodies)):
        b = bodies[b_idx]
        cx, cy = np.mean(b.vertices, axis=0)
        header.append(f"! --- Surrounding Body: {b.name} (center X={cx:.4f} m, Y={cy:.4f} m) ---")
        for k, zk in enumerate(z_stations):
            nid = int(node_id_table[k, b_idx])
            dummy_nids.append(nid)
            header.append(f"N, {nid}, {cx:.6f}, {cy:.6f}, {zk:.6f}")

    header.append("NSEL, NONE")
    for nid in dummy_nids:
        header.append(f"NSEL, A, NODE, , {nid}")
    header.append("CM, FSI_DUMMY_NODES, NODE")
    header.append("ALLSEL, ALL")
    header.append("")

    if ansys_mode == "shell3d":
        header.extend([
            "! 2. 3D Shell/Solid Tube Pilot Nodes (RBE3 Force-Distributed Coupling)",
            "!    For each axial slice k, tie tube outer surface nodes in [z_k - dz/2, z_k + dz/2]",
            "!    to the pilot node below using RBE3 (Deformable Remote Point, NOT Rigid RBE2):",
        ])
        for t_idx in range(n_tubes):
            b = bodies[t_idx]
            cx, cy = np.mean(b.vertices, axis=0)
            header.append(f"! --- Tube Pilot Nodes: {b.name} (X={cx:.4f} m, Y={cy:.4f} m) ---")
            for k, zk in enumerate(z_stations):
                nid = int(node_id_table[k, t_idx])
                header.append(f"N, {nid}, {cx:.6f}, {cy:.6f}, {zk:.6f}   ! Pilot node for {b.name} slice {k+1}")
        header.extend([
            "! Example APDL RBE3 command for a slice (uncomment and adapt surface selection):",
            "!   NSEL, S, LOC, Z, z_k - dz/2, z_k + dz/2",
            "!   NSEL, R, ...  ! select outer surface nodes of Tube1",
            "!   RBE3, 1001, ALL, ALL   ! Master=pilot 1001, Slaves=selected surface nodes",
            "!   ALLSEL, ALL",
            "",
        ])
    else:
        header.extend([
            "! 2. Beam Model Note: Tube node IDs 1001.. correspond to BEAM188 axial nodes.",
            "!    Edit node IDs or pass --node-map CSV if your existing model uses custom NIDs.",
            "",
        ])

    return "\n".join(header) + "\n" + macro_text


def run_dxf_pipeline(
    dxf_path: str,
    unit: str = "mm",
    water_mode: str = "20C",
    length_m: float = 1.20,
    tube_thickness_mm: float = 1.5,
    bc: str = "cantilever",
    n_stations: int = 11,
    ansys_mode: str = "shell3d",
    out_dir: str = "",
    target_bodies: str = "",
    prune_tol: float = 0.0,
) -> Dict[str, object]:
    fluid = WATER_300C_PWR if water_mode.upper() in ("300C", "PWR") else WATER_20C
    rho = fluid.density

    target_ids = (
        [int(tok.strip()) for tok in target_bodies.split(",") if tok.strip()]
        if target_bodies.strip()
        else None
    )
    parsed = load_dxf_cross_section(dxf_path, unit=unit, target_indices_1based=target_ids)
    bodies = parsed["bodies"]
    n_tubes = parsed["n_tubes"]
    n_heavy = parsed["n_heavy"]

    solver = Laplace2DBEMSolver(bodies, rho=rho)
    bem_res = solver.solve_added_mass()
    ma = bem_res["M_a"]

    # Export verification plot of detected DXF loops
    base_name = os.path.splitext(os.path.basename(dxf_path))[0]
    if not out_dir:
        out_dir = os.path.dirname(os.path.abspath(dxf_path))
    os.makedirs(out_dir, exist_ok=True)

    fig, ax = plt.subplots(figsize=(6.8, 6.4), dpi=150)
    for reason, lp in parsed["ignored_loops"]:
        pts_mm = lp.vertices * 1e3
        ax.add_patch(Polygon(pts_mm, closed=True, fill=False, edgecolor="orange", ls="--", lw=1.1))
    for b in bodies:
        pts_mm = b.vertices * 1e3
        if b.is_outer:
            ax.add_patch(Polygon(pts_mm, closed=True, fill=False, edgecolor="black", lw=2.2))
        else:
            is_tube = b.name.startswith(("Tube", "Target"))
            fc = "#63b3ed" if is_tube else "#4a5568"
            ax.add_patch(Polygon(pts_mm, closed=True, facecolor=fc, edgecolor="black", lw=1.2, alpha=0.85))
            cx, cy = np.mean(pts_mm, axis=0)
            ax.text(cx, cy, b.name, ha="center", va="center", fontsize=8, fontweight="bold",
                    color="black" if is_tube else "white")

    ax.autoscale_view()
    ax.set_aspect("equal")
    ax.set_xlabel("X [mm]")
    ax.set_ylabel("Y [mm]")
    ax.set_title(
        f"DXF Auto-Detection Check: {base_name}\n"
        f"Tubes={n_tubes}, Heavy={n_heavy}, Auto-Ignored Bores/Outer={len(parsed['ignored_loops'])}"
    )
    ax.grid(True, alpha=0.3)
    fig_path = os.path.join(out_dir, f"{base_name}_dxf_check.png")
    fig.savefig(fig_path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    # Dry vs Wet modal screening for detected tubes
    modal_summary = {}
    if n_tubes > 0:
        avg_od_m = float(np.mean([tm["od_mm"] for tm in parsed["tube_meta"]])) * 1e-3
        tube_prop = TubeProperties(
            outer_diameter=avg_od_m,
            wall_thickness=tube_thickness_mm * 1e-3,
            length=length_m,
            internal_fluid_density=rho,
        )
        ma_ss = ma[: 2 * n_tubes, : 2 * n_tubes]
        beam = MultiTubeBeamFSI(tube_prop, n_tubes=n_tubes, n_elem=max(n_stations - 1, 8), bc=bc, ma_ss_per_length=ma_ss)
        dry_f = beam.solve_modal(wet=False, n_modes=min(6, 2 * n_tubes))["freqs_hz"]
        wet_f = beam.solve_modal(wet=True, n_modes=min(6, 2 * n_tubes))["freqs_hz"]
        modal_summary = {
            "bc": bc,
            "tube_od_mm": round(avg_od_m * 1e3, 2),
            "dry_f1_hz": round(float(dry_f[0]), 3),
            "wet_cluster_min_hz": round(float(wet_f[0]), 3),
            "wet_cluster_max_hz": round(float(wet_f[-1]), 3),
            "freq_drop_pct": round(100.0 * (1.0 - float(wet_f[0]) / float(dry_f[0])), 2),
        }

    # Export ANSYS MATRIX27 macro with Dummy Nodes (+ optional RBE3 scaffold)
    z_stations = np.linspace(0.0, length_m, n_stations)
    node_id_table = np.array(
        [[(b + 1) * 1000 + (k + 1) for b in range(len(bodies))] for k in range(n_stations)],
        dtype=int,
    )
    raw_mac, mac_summary = export_matrix27_apdl_macro(
        ma_per_length=ma,
        body_names=[b.name for b in bodies],
        z_stations=z_stations,
        node_id_table=node_id_table,
        prune_rel_tol=prune_tol,
        title=f"DXF-Derived FSI MATRIX27 ({base_name})",
    )
    full_mac = _append_dummy_and_rbe3_scaffold(
        raw_mac, bodies, n_tubes, z_stations, node_id_table, ansys_mode
    )
    mac_path = os.path.join(out_dir, f"{base_name}_matrix27.mac")
    with open(mac_path, "w", encoding="utf-8") as f:
        f.write(full_mac)

    # Tube coupling ratios summary
    coupling_table = []
    for i, tm in enumerate(parsed["tube_meta"]):
        m1 = added_mass_isolated_cylinder(0.5 * tm["od_mm"] * 1e-3, rho)
        row = {
            "tube": tm["name"],
            "self_Mxx_over_M1": round(float(ma[2 * i, 2 * i] / m1), 4),
            "self_Myy_over_M1": round(float(ma[2 * i + 1, 2 * i + 1] / m1), 4),
        }
        for h_i in range(n_heavy):
            b_idx = n_tubes + h_i
            row[f"to_{bodies[b_idx].name}_x_over_M1"] = round(float(ma[2 * i, 2 * b_idx] / m1), 4)
        coupling_table.append(row)

    summary = {
        "dxf_file": dxf_path,
        "fluid": fluid.name,
        "detected": {
            "n_tubes": n_tubes,
            "n_heavy": n_heavy,
            "n_ignored_inner_or_outer": len(parsed["ignored_loops"]),
            "tubes": parsed["tube_meta"],
            "heavy": parsed["heavy_meta"],
        },
        "bem_symmetry_error": bem_res["symmetry_error"],
        "tube_coupling_ratios": coupling_table,
        "modal_screening": modal_summary,
        "ansys_matrix27": mac_summary,
        "outputs": {"check_plot": fig_path, "ansys_macro": mac_path},
    }
    json_path = os.path.join(out_dir, f"{base_name}_fsi_summary.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    return summary


def main():
    parser = argparse.ArgumentParser(description="SpaceClaim DXF -> 2D FSI BEM & ANSYS MATRIX27 CLI")
    parser.add_argument("--dxf", type=str, default="", help="Input ASCII DXF file (if omitted, generates & runs sample)")
    parser.add_argument("--unit", type=str, default="mm", help="DXF unit: mm (default), m, cm, inch")
    parser.add_argument("--water", type=str, default="20C", help="Water condition: 20C (default) or 300C")
    parser.add_argument("--length", type=float, default=1.20, help="Submerged tube length [m]")
    parser.add_argument("--tube-thickness-mm", type=float, default=1.5, help="Tube wall thickness [mm]")
    parser.add_argument("--bc", type=str, default="cantilever", choices=["cantilever", "pinned-pinned", "fixed-fixed"])
    parser.add_argument("--n-stations", type=int, default=11, help="Number of axial stations for MATRIX27")
    parser.add_argument("--ansys-mode", type=str, default="shell3d", choices=["beam", "shell3d"])
    parser.add_argument("--target-bodies", type=str, default="", help="Comma-separated 1-based Body IDs (e.g. '1,3') to treat as local targets (works for plates/brackets too, no layers needed)")
    parser.add_argument("--prune-tol", type=float, default=0.0, help="Relative coupling magnitude cutoff (e.g. 0.01 = 1%%) to omit weak MATRIX27 pairs while preserving exact diagonal self-mass")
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
        unit=args.unit,
        water_mode=args.water,
        length_m=args.length,
        tube_thickness_mm=args.tube_thickness_mm,
        bc=args.bc,
        n_stations=args.n_stations,
        ansys_mode=args.ansys_mode,
        out_dir=out_dir,
        target_bodies=args.target_bodies,
        prune_tol=args.prune_tol,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
