"""CLI runner for 3D Solid -> Reduced Stick Beam (BEAM188 + MASS21) Modal Updater.

Workflow:
  1. Slice ANY 3D STEP/STP model along Z planes to extract exact per-slice
     mass, CoG, 6-component inertia tensors, and initial cross-sections.
  2. Build a reduced Stick Beam model (``DENS = 0`` by default + ``MASS21``
     at slice CoGs with rigid offset ``CERIG``, optional ``--use-beam-density``).
  3. Optimize ONLY beam cross-section stiffness factors (keeping material E/nu
     and mass/CoG strictly frozen) to match target dominant solid modes
     (natural frequencies & directional effective mass ratios).
  4. Export validated ANSYS APDL (``.inp``), CSV/JSON reports, and 3D PNG check.

Usage examples:
  # 1) Built-in asymmetric 900 mm tower demo (auto-generates shifted target modes):
  python scripts/run_beam_modal_updater.py

  # 2) Real STEP/STP + your offline ANSYS solid target modes JSON:
  python scripts/run_beam_modal_updater.py \\
    --step /path/to/model.stp \\
    --z-planes 50 150 500 700 \\
    --targets /path/to/target_modes.json \\
    --density 7850 \\
    --youngs-modulus 210000 \\
    --output output/my_beam_update
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config
from src.reduced_model import (
    TargetMode,
    apply_section_scales,
    build_stick_beam_model_from_step,
    optimize_beam_sections_for_modes,
    solve_stick_modal,
)
from src.workflows.z_slice_inertia import build_sample_asymmetric_step


def _load_target_modes_json(path: Path) -> list[TargetMode]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw["target_modes"] if isinstance(raw, dict) and "target_modes" in raw else raw
    targets: list[TargetMode] = []
    for idx, item in enumerate(items, start=1):
        targets.append(
            TargetMode(
                target_id=str(item.get("target_id", f"TARGET_{idx:02d}")),
                freq_hz=float(item["freq_hz"]),
                eff_mass_ratio_x=float(item.get("eff_mass_ratio_x", 0.0)),
                eff_mass_ratio_y=float(item.get("eff_mass_ratio_y", 0.0)),
                eff_mass_ratio_z=float(item.get("eff_mass_ratio_z", 0.0)),
                dominant_dir=item.get("dominant_dir"),
                weight=float(item.get("weight", 1.0)),
            )
        )
    return targets


def _build_demo_targets_from_perturbed_model(initial_model) -> list[TargetMode]:
    """Synthesize realistic 'offline 3D solid' target modes with perturbed stiffness."""
    # Simulate a real solid whose true bending/torsion stiffness differs noticeably from
    # naive mid-plane beam section estimates (including X/Y stiffness asymmetry)
    pert_scales = []
    for seg in initial_model.segments:
        if seg.z_max_mm <= 160.0:
            pert_scales.append((0.72, 1.30, 0.85, 1.05))
        elif seg.z_max_mm <= 520.0:
            pert_scales.append((0.80, 1.18, 0.90, 0.95))
        else:
            pert_scales.append((0.88, 1.10, 0.80, 1.00))

    ref_model = apply_section_scales(initial_model, pert_scales)
    ref_modal = solve_stick_modal(ref_model, num_modes=12)

    # Pick dominant modes (translational eff mass ratio >= 5% in X/Y/Z, up to 5 modes)
    targets: list[TargetMode] = []
    for m in ref_modal.modes:
        if max(m.eff_mass_ratio) >= 0.05:
            targets.append(
                TargetMode(
                    target_id=f"SOLID_M{len(targets) + 1:02d}_{m.dominant_dir}",
                    freq_hz=round(m.freq_hz, 3),
                    eff_mass_ratio_x=round(m.eff_mass_ratio[0], 4),
                    eff_mass_ratio_y=round(m.eff_mass_ratio[1], 4),
                    eff_mass_ratio_z=round(m.eff_mass_ratio[2], 4),
                    dominant_dir=m.dominant_dir,
                )
            )
        if len(targets) >= 5:
            break
    return targets


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build a DENS=0 Stick Beam + MASS21 model and tune cross-sections to solid target modes."
    )
    parser.add_argument("--step", type=Path, default=None, help="Input .step / .stp CAD file (mm).")
    parser.add_argument(
        "--z-planes",
        type=float,
        nargs="+",
        default=[50.0, 150.0, 500.0, 700.0],
        help="Z slicing elevations in mm (default: 50 150 500 700).",
    )
    parser.add_argument(
        "--targets",
        type=Path,
        default=None,
        help="Path to JSON file containing offline solid target modes (freq_hz, eff_mass_ratio_x/y/z).",
    )
    parser.add_argument("--density", type=float, default=7850.0, help="Solid density in kg/m^3 (default: 7850).")
    parser.add_argument("--youngs-modulus", type=float, default=210000.0, help="Young's modulus in MPa (default: 210000).")
    parser.add_argument("--poissons-ratio", type=float, default=0.3, help="Poisson's ratio (default: 0.3).")
    parser.add_argument(
        "--use-beam-density",
        action="store_true",
        help="Include beam self-density (DENS > 0) instead of default decoupled DENS = 0.",
    )
    parser.add_argument(
        "--spine-mode",
        choices=["global_cog", "origin", "slice_cog"],
        default="global_cog",
        help="Beam spine XY placement mode (default: global_cog).",
    )
    parser.add_argument("--scale-min", type=float, default=0.15, help="Lower bound on section scale factors.")
    parser.add_argument("--scale-max", type=float, default=5.0, help="Upper bound on section scale factors.")
    parser.add_argument(
        "--output",
        type=Path,
        default=config.OUTPUT_DIR / "beam_modal_updater_demo",
        help="Output directory for APDL .inp, CSV/JSON reports, and 3D PNG.",
    )
    parser.add_argument("--no-snapshot", action="store_true", help="Skip PyVista 3D PNG rendering.")
    args = parser.parse_args()

    step_file = args.step
    if step_file is None:
        step_file = args.output / "sample_asymmetric_tower_900mm.step"
        build_sample_asymmetric_step(step_file)
        print(f"Generated sample asymmetric STEP: {step_file}")

    initial_model = build_stick_beam_model_from_step(
        step_file,
        args.z_planes,
        density_kg_m3=args.density,
        youngs_modulus_mpa=args.youngs_modulus,
        poissons_ratio=args.poissons_ratio,
        beam_density_zero=not args.use_beam_density,
        spine_mode=args.spine_mode,
    )

    if args.targets is not None:
        target_modes = _load_target_modes_json(args.targets)
    else:
        target_modes = _build_demo_targets_from_perturbed_model(initial_model)
        demo_target_path = args.output / "demo_target_modes.json"
        demo_target_path.parent.mkdir(parents=True, exist_ok=True)
        demo_target_path.write_text(
            json.dumps(
                {
                    "description": "Auto-generated demo target modes simulating offline 3D solid modal results",
                    "target_modes": [t.__dict__ for t in target_modes],
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        print(f"Generated demo target modes JSON: {demo_target_path}")

    result = optimize_beam_sections_for_modes(
        initial_model,
        target_modes,
        scale_bounds=(args.scale_min, args.scale_max),
        output_dir=args.output,
        render_snapshot=not args.no_snapshot,
    )

    print(f"\nModel:            {result.optimized_model.name} (DENS=0: {result.optimized_model.beam_density_zero})")
    print(
        f"Total Mass:       {result.optimized_modal.total_mass_tonne * 1000.0:.3f} kg "
        f"(mass_preserved={result.mass_preserved})"
    )
    print(
        f"Max Freq Error:   {result.max_freq_error_before_pct:.2f}% -> {result.max_freq_error_after_pct:.3f}%"
    )
    print(
        f"Mean Freq Error:  {result.mean_freq_error_before_pct:.2f}% -> {result.mean_freq_error_after_pct:.3f}%"
    )
    print(f"APDL Validation:  {'PASS' if result.apdl_validation_valid else 'FAIL'}")

    print("\n--- Dominant Mode Matching (Before -> After) ---")
    for m0, m1 in zip(result.initial_matches, result.optimized_matches):
        print(
            f"  {m1.target_id:14s} | Target={m1.target_freq_hz:7.2f} Hz "
            f"| Init={m0.beam_freq_hz:7.2f} Hz ({m0.freq_rel_error_pct:+6.2f}%) "
            f"-> Opt={m1.beam_freq_hz:7.2f} Hz ({m1.freq_rel_error_pct:+6.3f}%) "
            f"| Eff(X,Y,Z)=({m1.beam_eff_ratio_xyz[0]:.2f},{m1.beam_eff_ratio_xyz[1]:.2f},{m1.beam_eff_ratio_xyz[2]:.2f}) "
            f"[{m1.beam_dominant_dir}]"
        )

    print("\n--- Tuned Section Scale Factors (Material & Mass Frozen) ---")
    seen_labels: set[str] = set()
    for sc in result.section_scales:
        base_lbl = sc.label.replace("_LOWER", "").replace("_UPPER", "")
        if base_lbl in seen_labels:
            continue
        seen_labels.add(base_lbl)
        print(
            f"  {base_lbl:10s} | k_Iyy={sc.scale_iyy:.3f} | k_Izz={sc.scale_izz:.3f} "
            f"| k_J={sc.scale_j:.3f} | k_A={sc.scale_a:.3f}"
        )

    print("\nOutputs:")
    print(f"  APDL Script: {result.apdl_script_path}")
    print(f"  CSV Report:  {result.report_csv_path}")
    print(f"  JSON Report: {result.report_json_path}")
    if result.snapshot_path:
        print(f"  3D Visual:   {result.snapshot_path}")


if __name__ == "__main__":
    main()
