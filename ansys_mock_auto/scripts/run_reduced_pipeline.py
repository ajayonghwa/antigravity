"""Staged CLI for Multi-Part Reduced Beam Modeling, LLM-Assisted Editing, and Modal Updating.

Subcommands:
  stage1    Build one parametric reduced part JSON from a 3D STEP/STP file (no modal solve).
  stage2    Assemble multiple Stage 1 part JSONs + connections (CP/RBE3/MPC184/RIGID_BEAM/COMBIN14)
            and export central commented ``tuning_variables.yaml``.
  llm-edit  Edit ``assembly.reduced.json`` and ``tuning_variables.yaml`` via natural language
            using Local LLM (PolyStrata Gemma 4 26B Q4 with ``--live-llm``, or deterministic Mock).
  stage3    Run global assembly modal evaluation (``--eval-only``) or parametric optimization
            respecting ``tuning_variables.yaml`` bounds & ``enabled`` flags, and export APDL ``.inp``.
  demo      Run a full 2-part hollow-cylinder assembly demo (Stage 1 -> Stage 2 -> LLM Edit -> Stage 3).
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
    AssemblyBCSpec,
    AssemblyConnectionSpec,
    NodeRef,
    TargetMode,
    apply_tuning_sheet_to_assembly,
    build_inner_barrel_cylinder_step,
    build_reduced_part_from_step,
    build_stepped_cylinder_with_lug_step,
    compose_reduced_assembly,
    edit_assembly_with_llm,
    generate_tuning_sheet,
    load_reduced_assembly,
    load_reduced_part,
    load_tuning_sheet_yaml,
    optimize_assembly_with_tuning_sheet,
    render_assembly_3d_snapshot,
    save_reduced_assembly,
    save_reduced_part,
    save_tuning_sheet_yaml,
    solve_assembly_modal,
)


def _load_targets(path: Path) -> list[TargetMode]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw["target_modes"] if isinstance(raw, dict) and "target_modes" in raw else raw
    return [
        TargetMode(
            target_id=str(it.get("target_id", f"TARGET_{i:02d}")),
            freq_hz=float(it["freq_hz"]),
            eff_mass_ratio_x=float(it.get("eff_mass_ratio_x", 0.0)),
            eff_mass_ratio_y=float(it.get("eff_mass_ratio_y", 0.0)),
            eff_mass_ratio_z=float(it.get("eff_mass_ratio_z", 0.0)),
            dominant_dir=it.get("dominant_dir"),
            weight=float(it.get("weight", 1.0)),
        )
        for i, it in enumerate(items, start=1)
    ]


def cmd_stage1(args: argparse.Namespace) -> None:
    part = build_reduced_part_from_step(
        args.step,
        args.z_planes,
        part_name=args.part_name,
        density_kg_m3=args.density,
        youngs_modulus_mpa=args.youngs_modulus,
        poissons_ratio=args.poissons_ratio,
        beam_density_zero=not args.use_beam_density,
        section_type=args.section_type,
        n_section_samples=args.samples,
        spine_mode=args.spine_mode,
    )
    saved = save_reduced_part(part, args.output)
    print(f"[Stage 1] Saved part {part.part_name!r} -> {saved}")
    print(f"  Total mass: {part.total_mass_tonne * 1000.0:.3f} kg | Slices: {len(part.slices)}")
    for sl in part.slices:
        print(
            f"  - {sl.label} [Z={sl.z_min_mm:g}..{sl.z_max_mm:g}] {sl.section.section_type}: "
            f"params={sl.section.params} | bounds={sl.section.param_bounds}"
        )
        for w in sl.section.outlier_warnings:
            print(f"      ! {w}")


def cmd_stage2(args: argparse.Namespace) -> None:
    parts = [load_reduced_part(p) for p in args.parts]
    connections: list[AssemblyConnectionSpec] = []
    bcs: list[AssemblyBCSpec] = []
    if args.connections:
        raw = json.loads(Path(args.connections).read_text(encoding="utf-8"))
        connections = [AssemblyConnectionSpec.from_dict(c) for c in raw.get("connections", [])]
        bcs = [AssemblyBCSpec.from_dict(b) for b in raw.get("boundary_conditions", [])]

    asm = compose_reduced_assembly(
        parts,
        assembly_name=args.name,
        connections=connections,
        boundary_conditions=bcs,
    )
    out_dir = Path(args.output)
    asm_path = save_reduced_assembly(asm, out_dir / "assembly.reduced.json")
    sheet = generate_tuning_sheet(asm)
    yaml_path = save_tuning_sheet_yaml(sheet, out_dir / "tuning_variables.yaml")
    snap = None
    if not args.no_snapshot:
        snap = render_assembly_3d_snapshot(asm, out_dir / "assembly_initial_3d.png")

    print(f"[Stage 2] Composed assembly {asm.assembly_name!r} ({len(parts)} parts, {len(connections)} connections)")
    print(f"  Assembly JSON:       {asm_path}")
    print(f"  Tuning Sheet (YAML): {yaml_path} ({len(sheet.variables)} variables)")
    if snap:
        print(f"  3D Preview:          {snap}")


def cmd_llm_edit(args: argparse.Namespace) -> None:
    asm = load_reduced_assembly(args.assembly)
    sheet = load_tuning_sheet_yaml(args.tuning_sheet)
    report = edit_assembly_with_llm(
        asm,
        sheet,
        args.instruction,
        use_mock_llm=False if args.live_llm else None,
    )
    save_reduced_assembly(report.updated_assembly, args.assembly)
    save_tuning_sheet_yaml(report.updated_sheet, args.tuning_sheet)
    print(f"[LLM Edit] Source={report.llm_source} | Applied {len(report.applied_patches)} patch(es)")
    print(f"  Rationale: {report.rationale}")
    for p in report.applied_patches:
        print(f"  - {p}")


def cmd_stage3(args: argparse.Namespace) -> None:
    asm = load_reduced_assembly(args.assembly)
    sheet = load_tuning_sheet_yaml(args.tuning_sheet)
    targets = _load_targets(args.targets)
    res = optimize_assembly_with_tuning_sheet(
        asm,
        sheet,
        targets,
        eval_only=args.eval_only,
        output_dir=args.output,
        use_mock_ansys=False if args.live_ansys else None,
        render_snapshot=not args.no_snapshot,
    )
    mode_tag = "EVAL-ONLY" if res.eval_only else "OPTIMIZED"
    print(
        f"[Stage 3: {mode_tag}] Active vars={res.active_var_count}, Frozen vars={res.frozen_var_count} "
        f"| Mass preserved={res.mass_preserved}"
    )
    print(f"  Max Freq Error:  {res.max_freq_error_before_pct:.2f}% -> {res.max_freq_error_after_pct:.3f}%")
    print(f"  Mean Freq Error: {res.mean_freq_error_before_pct:.2f}% -> {res.mean_freq_error_after_pct:.3f}%")
    print(f"  APDL Validation: {'PASS' if res.apdl_validation_valid else 'FAIL'}")
    print(f"  APDL Script:     {res.apdl_script_path}")
    print(f"  Tuned YAML:      {res.tuned_yaml_path}")
    print(f"  CSV Report:      {res.report_csv_path}")


def cmd_demo(args: argparse.Namespace) -> None:
    out_root = Path(args.output)
    out_root.mkdir(parents=True, exist_ok=True)

    # Stage 1: Build two concentric hollow-cylinder parts (OUTER_VESSEL has a small side lug!)
    outer_step = build_stepped_cylinder_with_lug_step(out_root / "outer_vessel.step", add_small_lug=True)
    inner_step = build_inner_barrel_cylinder_step(out_root / "inner_barrel.step")

    p_outer = build_reduced_part_from_step(
        outer_step, [400.0], part_name="OUTER_VESSEL", section_type="CTUBE", spine_mode="origin"
    )
    p_inner = build_reduced_part_from_step(
        inner_step, [400.0], part_name="INNER_BARREL", section_type="CTUBE", spine_mode="origin"
    )
    save_reduced_part(p_outer, out_root / "outer_vessel.reduced.json")
    save_reduced_part(p_inner, out_root / "inner_barrel.reduced.json")

    print("[Demo Stage 1] Extracted OUTER_VESSEL (with lug) & INNER_BARREL:")
    for sl in p_outer.slices:
        print(f"  OUTER_VESSEL.{sl.label}: params={sl.section.params}, bounds={sl.section.param_bounds}")
        for w in sl.section.outlier_warnings:
            print(f"    ! {w}")

    # Stage 2: Assemble with pinned CP (UX/UY/UZ) at Z=100mm + tunable COMBIN14 at Z=400mm
    asm = compose_reduced_assembly(
        [p_outer, p_inner],
        assembly_name="TWO_PART_VESSEL_DEMO",
        connections=[
            AssemblyConnectionSpec(
                connection_id="LOWER_PIN_CP",
                conn_type="CP",
                node_a=NodeRef("OUTER_VESSEL", 100.0),
                node_b=NodeRef("INNER_BARREL", 100.0),
                dofs=("UX", "UY", "UZ"),
                note="하부 가이드 핀 연결 (병진 3자유도만 CP로 묶고 회전 자유)",
            ),
            AssemblyConnectionSpec(
                connection_id="MID_SPRING_GUIDE",
                conn_type="COMBIN14",
                node_a=NodeRef("OUTER_VESSEL", 400.0),
                node_b=NodeRef("INNER_BARREL", 400.0),
                stiffness={"kx": 2.0e5, "ky": 2.0e5},
                tunable_scale_bounds=(0.2, 5.0),
                note="중간부 스페이서 탄성 지지 스프링",
            ),
        ],
        boundary_conditions=[
            AssemblyBCSpec(bc_id="VESSEL_BASE_FIX", target=NodeRef("OUTER_VESSEL", 0.0)),
        ],
    )
    sheet = generate_tuning_sheet(asm)
    save_reduced_assembly(asm, out_root / "assembly.reduced.json")
    save_tuning_sheet_yaml(sheet, out_root / "tuning_variables.yaml")

    # Local LLM Natural-Language Edit: clamp lug spike on OUTER_VESSEL.SLICE_01 & freeze R_in
    inst = "OUTER_VESSEL SLICE_01은 작은 러그 때문에 외반경이 튀었으니 상한을 165로 줄이고 내경은 튜닝에서 제외해줘."
    llm_rep = edit_assembly_with_llm(asm, sheet, inst, use_mock_llm=False if args.live_llm else True)
    asm = llm_rep.updated_assembly
    sheet = llm_rep.updated_sheet
    save_reduced_assembly(asm, out_root / "assembly_after_llm.reduced.json")
    save_tuning_sheet_yaml(sheet, out_root / "tuning_variables_after_llm.yaml")
    print(f"\n[Demo LLM Edit] {inst}")
    for p in llm_rep.applied_patches:
        print(f"  Applied: {p}")

    # Synthesize realistic target solid modes within cleaned bounds
    ref_vars = []
    for v in sheet.variables:
        lo, hi = v.bounds
        new_val = v.value
        if v.enabled:
            if v.var_id == "OUTER_VESSEL.SLICE_01.R_out":
                new_val = min(hi, max(lo, 156.0))
            elif v.var_id == "OUTER_VESSEL.SLICE_02.R_out":
                new_val = min(hi, max(lo, 145.0))
            elif v.var_id == "CONN.MID_SPRING_GUIDE.kx":
                new_val = 4.5e5
            elif v.var_id == "CONN.MID_SPRING_GUIDE.ky":
                new_val = 3.2e5
        ref_vars.append(type(v)(**{**v.__dict__, "value": new_val}))
    ref_asm = apply_tuning_sheet_to_assembly(asm, type(sheet)(asm.assembly_name, ref_vars))
    ref_modal = solve_assembly_modal(ref_asm, num_modes=12)
    targets = [
        TargetMode(
            target_id=f"SOLID_M{i + 1}_{m.dominant_dir}",
            freq_hz=round(m.freq_hz, 3),
            eff_mass_ratio_x=round(m.eff_mass_ratio[0], 4),
            eff_mass_ratio_y=round(m.eff_mass_ratio[1], 4),
            eff_mass_ratio_z=round(m.eff_mass_ratio[2], 4),
            dominant_dir=m.dominant_dir,
        )
        for i, m in enumerate([m for m in ref_modal.modes if max(m.eff_mass_ratio) >= 0.05][:4])
    ]

    # Stage 3: Optimize ONLY enabled variables inside physical bounds
    res = optimize_assembly_with_tuning_sheet(
        asm,
        sheet,
        targets,
        output_dir=out_root / "stage3_out",
        use_mock_ansys=True,
        render_snapshot=not args.no_snapshot,
    )
    print(f"\n[Demo Stage 3] Active vars={res.active_var_count}, Frozen={res.frozen_var_count}")
    print(f"  Max Freq Error:  {res.max_freq_error_before_pct:.2f}% -> {res.max_freq_error_after_pct:.3f}%")
    print(f"  APDL Validation: {'PASS' if res.apdl_validation_valid else 'FAIL'}")
    print(f"  APDL Script:     {res.apdl_script_path}")
    print(f"  Tuned YAML:      {res.tuned_yaml_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Staged 3D Solid -> Multi-Part Reduced Beam Modal Pipeline.")
    sub = parser.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("stage1", help="Build one reduced part JSON from STEP (no modal solve).")
    p1.add_argument("--step", type=Path, required=True)
    p1.add_argument("--part-name", type=str, required=True)
    p1.add_argument("--z-planes", type=float, nargs="+", default=[])
    p1.add_argument("--section-type", choices=["auto", "CTUBE", "CSOLID", "RECT", "HREC", "ASEC"], default="auto")
    p1.add_argument("--samples", type=int, default=12)
    p1.add_argument("--density", type=float, default=7850.0)
    p1.add_argument("--youngs-modulus", type=float, default=210000.0)
    p1.add_argument("--poissons-ratio", type=float, default=0.3)
    p1.add_argument("--use-beam-density", action="store_true")
    p1.add_argument("--spine-mode", choices=["global_cog", "origin", "slice_cog"], default="global_cog")
    p1.add_argument("--output", type=Path, required=True)
    p1.set_defaults(func=cmd_stage1)

    p2 = sub.add_parser("stage2", help="Compose multiple Stage 1 parts & generate tuning_variables.yaml.")
    p2.add_argument("--parts", type=Path, nargs="+", required=True)
    p2.add_argument("--name", type=str, default="REDUCED_ASSEMBLY")
    p2.add_argument("--connections", type=Path, default=None, help="JSON defining connections & BCs.")
    p2.add_argument("--output", type=Path, required=True)
    p2.add_argument("--no-snapshot", action="store_true")
    p2.set_defaults(func=cmd_stage2)

    pe = sub.add_parser("llm-edit", help="Apply natural-language edits via Local LLM (PolyStrata or Mock).")
    pe.add_argument("--assembly", type=Path, required=True)
    pe.add_argument("--tuning-sheet", type=Path, required=True)
    pe.add_argument("--instruction", type=str, required=True)
    pe.add_argument("--live-llm", action="store_true", help="Call live PolyStrata Gemma 4 26B Q4.")
    pe.set_defaults(func=cmd_llm_edit)

    p3 = sub.add_parser("stage3", help="Run global assembly modal evaluation or parametric optimization.")
    p3.add_argument("--assembly", type=Path, required=True)
    p3.add_argument("--tuning-sheet", type=Path, required=True)
    p3.add_argument("--targets", type=Path, required=True)
    p3.add_argument("--output", type=Path, required=True)
    p3.add_argument("--eval-only", action="store_true", help="Evaluate current YAML values without optimizing.")
    p3.add_argument("--live-ansys", action="store_true", help="Run APDL via live PyMAPDL (offline Windows 11).")
    p3.add_argument("--no-snapshot", action="store_true")
    p3.set_defaults(func=cmd_stage3)

    pd = sub.add_parser("demo", help="Run full 2-part hollow-cylinder staged demo.")
    pd.add_argument("--output", type=Path, default=config.OUTPUT_DIR / "staged_assembly_demo")
    pd.add_argument("--live-llm", action="store_true")
    pd.add_argument("--no-snapshot", action="store_true")
    pd.set_defaults(func=cmd_demo)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
