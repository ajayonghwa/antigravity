"""CLI runner for Z-plane slicing and mass/CoG/inertia extraction.

Usage examples:
  # 1) Run with auto-generated asymmetric sample STEP (Z = 0..900 mm):
  python scripts/run_z_slice_inertia.py --z-planes 50 150 500 700

  # 2) Run with ANY real .step / .stp file and custom Z planes & density:
  python scripts/run_z_slice_inertia.py \
    --step /path/to/your_model.stp \
    --z-planes 50 150 500 700 \
    --density 7850 \
    --output output/my_model_inertia
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config
from src.workflows.z_slice_inertia import (
    build_sample_asymmetric_step,
    run_z_slice_inertia_workflow,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Slice any 3D STEP/STP model at Z planes and compute Mass, CoG, and 6-component Inertia Tensors."
    )
    parser.add_argument(
        "--step",
        type=Path,
        default=None,
        help="Path to input .step or .stp file. If omitted, generates an asymmetric 0..900 mm sample STEP.",
    )
    parser.add_argument(
        "--z-planes",
        type=float,
        nargs="+",
        default=[50.0, 150.0, 500.0, 700.0],
        help="List of Z cutting planes in mm (default: 50 150 500 700).",
    )
    parser.add_argument(
        "--density",
        type=float,
        default=7850.0,
        help="Material density in kg/m^3 (default: 7850 for structural steel).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=config.OUTPUT_DIR / "z_slice_inertia_demo",
        help="Output directory for sliced STEP files, CSV/JSON reports, script, and PNG.",
    )
    parser.add_argument(
        "--no-snapshot",
        action="store_true",
        help="Skip PyVista 3D PNG snapshot rendering.",
    )
    args = parser.parse_args()

    step_file = args.step
    if step_file is None:
        step_file = args.output / "sample_asymmetric_tower_900mm.step"
        build_sample_asymmetric_step(step_file)
        print(f"Generated sample asymmetric STEP: {step_file}")

    report = run_z_slice_inertia_workflow(
        step_path=step_file,
        z_planes_mm=args.z_planes,
        density_kg_m3=args.density,
        output_dir=args.output,
        render_snapshot=not args.no_snapshot,
    )

    print(f"\nInput STEP:      {report.input_step}")
    print(f"Applied Z cuts:  {report.applied_z_planes_mm} mm  ->  {len(report.slices)} slices")
    print(f"Density:         {report.density_kg_m3:g} kg/m^3 ({report.total.density_tonne_mm3:.3e} tonne/mm^3)")
    print(
        f"Conservation:    {'PASS' if report.conservation.passed else 'FAIL'} "
        f"(mass_err={report.conservation.mass_rel_error:.2e}, "
        f"cog_err={report.conservation.cog_max_abs_error_mm:.2e} mm, "
        f"I_origin_err={report.conservation.origin_inertia_max_rel_error:.2e})"
    )
    print(f"PyMechanical v261 validation: {'PASS' if report.pymechanical_validation_valid else 'FAIL'}")

    print("\n--- Per-Slice Summary (kg, mm, kg*mm^2) ---")
    for s in [*report.slices, report.total]:
        ic = s.inertia_cog_kg_mm2
        io = s.inertia_origin_kg_mm2
        print(
            f"{s.label:8s} | Z=[{s.z_min_mm:6.1f}, {s.z_max_mm:6.1f}] | "
            f"Mass={s.mass_kg:8.3f} kg | CoG=({s.cog_mm[0]:7.2f}, {s.cog_mm[1]:7.2f}, {s.cog_mm[2]:7.2f}) mm"
        )
        print(
            f"           CoG    I (kg*mm^2): Ixx={ic.Ixx:12.1f}, Iyy={ic.Iyy:12.1f}, Izz={ic.Izz:12.1f}, "
            f"Ixy={ic.Ixy:11.1f}, Ixz={ic.Ixz:11.1f}, Iyz={ic.Iyz:11.1f}"
        )
        print(
            f"           Origin I (kg*mm^2): Ixx={io.Ixx:12.1f}, Iyy={io.Iyy:12.1f}, Izz={io.Izz:12.1f}, "
            f"Ixy={io.Ixy:11.1f}, Ixz={io.Ixz:11.1f}, Iyz={io.Iyz:11.1f}"
        )

    print("\nOutputs:")
    print(f"  CSV:        {report.csv_path}")
    print(f"  JSON:       {report.json_path}")
    print(f"  Script:     {report.pymechanical_script_path}")
    if report.snapshot_path:
        print(f"  3D Visual:  {report.snapshot_path}")


if __name__ == "__main__":
    main()
