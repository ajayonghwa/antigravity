"""CLI runner for the Universal LLM-Guided Solid Decomposer.

Usage:
  # 1) Test on built-in complex multi-feature STEP (step + boss + Z-hole + Y-cross-hole):
  python scripts/run_solid_decomposer.py

  # 2) Run on ANY real .step / .stp file (switch USE_MOCK=False for live PolyStrata Gemma 4 26B Q4):
  python scripts/run_solid_decomposer.py --step /path/to/model.stp --output output/my_decomp
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config
from src.decomposer import build_complex_multifeature_step, decompose_solid_with_llm


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Iteratively decompose any 3D STEP/STP solid into Hex/Sweep-meshable sub-bodies."
    )
    parser.add_argument("--step", type=Path, default=None, help="Input .step or .stp file.")
    parser.add_argument(
        "--output",
        type=Path,
        default=config.OUTPUT_DIR / "solid_decomposer_demo",
        help="Output directory for decomposed STEP sub-bodies, trace JSON, script, and 3D PNG.",
    )
    parser.add_argument("--max-cuts", type=int, default=10, help="Maximum total plane cuts.")
    parser.add_argument("--min-thickness", type=float, default=3.0, help="Minimum non-sliver thickness (mm).")
    parser.add_argument("--live-llm", action="store_true", help="Use live PolyStrata Gemma 4 26B Q4 instead of MockLLMHook.")
    args = parser.parse_args()

    step_file = args.step
    if step_file is None:
        step_file = args.output / "complex_multifeature_part.step"
        build_complex_multifeature_step(step_file)
        print(f"Generated complex multi-feature STEP: {step_file}")

    result = decompose_solid_with_llm(
        step_file,
        max_cuts=args.max_cuts,
        min_thickness_mm=args.min_thickness,
        output_dir=args.output,
        use_mock=not args.live_llm,
        verify_gmsh=True,
        render_snapshot=True,
    )

    print(f"\nInitial Sweepable:   {result.initial_report.is_sweepable} (reasons={result.initial_report.reasons})")
    print(
        f"Final Sub-Bodies:    {len(result.final_solids)} "
        f"(all_sweepable={result.all_sweepable}, ratio={result.sweepable_ratio:.0%})"
    )
    print(f"Volume Conservation: rel_err={result.volume_rel_error:.2e}")
    print(
        f"Gmsh Conformal Mesh: {'PASS' if result.gmsh_conformal_ok else 'FAIL'} "
        f"(nodes={result.gmsh_node_count}, elements={result.gmsh_element_count})"
    )
    print(f"PyMechanical v261:   {'PASS' if result.pymechanical_validation_valid else 'FAIL'}")

    print("\n--- LLM Decision Trace ---")
    for step in result.decision_trace:
        print(
            f"  Step {step.step_index}: {step.body_id} -> {step.chosen_action} "
            f"({step.plane_axis}={step.plane_offset_mm} mm) | children={step.children_created} | {step.rationale}"
        )

    print("\n--- Final Sub-Bodies ---")
    for idx, rep in enumerate(result.final_reports, start=1):
        print(
            f"  SUB_{idx:02d}: sweepable={rep.is_sweepable} (axis={rep.sweep_axis}) | "
            f"score={rep.score} | holes={rep.hole_count} ({rep.hole_axes}) | "
            f"concave_edges={rep.concave_edge_count} | vol={rep.volume_mm3:.1f} mm^3"
        )

    if result.snapshot_path:
        print(f"\n3D Visual: {result.snapshot_path}")
    if result.pymechanical_script_path:
        print(f"Script:    {result.pymechanical_script_path}")


if __name__ == "__main__":
    main()
