"""Tests for the 3-Stage Multi-Part Reduced Pipeline, Parametric Sections, YAML Sheet & Local LLM Assistant."""

from __future__ import annotations

from pathlib import Path

import pytest

import config
from src.llm_hooks import MockLLMHook, PolyStrataLLMHook, create_llm_hook
from src.mock_ansys import MockMAPDL, create_mapdl
from src.reduced_model import (
    AssemblyBCSpec,
    AssemblyConnectionSpec,
    NodeRef,
    TargetMode,
    TuningSheet,
    TuningVariable,
    apply_tuning_sheet_to_assembly,
    build_assembly_apdl,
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
    save_reduced_assembly,
    save_reduced_part,
    save_tuning_sheet_yaml,
    solve_assembly_modal,
)


def test_independent_ansys_and_llm_mock_switches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify USE_MOCK_ANSYS and USE_MOCK_LLM operate independently while keeping USE_MOCK compat."""
    monkeypatch.setattr(config, "USE_MOCK", True)
    monkeypatch.setattr(config, "USE_MOCK_ANSYS", True)
    monkeypatch.setattr(config, "USE_MOCK_LLM", False)

    # ANSYS stays Mock, while LLM switches to live PolyStrata!
    assert isinstance(create_mapdl(), MockMAPDL)
    assert isinstance(create_llm_hook(), PolyStrataLLMHook)

    # Reverse: LLM stays Mock while ANSYS flag resolves to False
    monkeypatch.setattr(config, "USE_MOCK_ANSYS", False)
    monkeypatch.setattr(config, "USE_MOCK_LLM", True)
    assert config.is_mock_ansys() is False
    assert isinstance(create_llm_hook(), MockLLMHook)


def test_stage1_ctube_multiscan_detects_lug_outlier_and_roundtrips_json(tmp_path: Path) -> None:
    """Stage 1 detects CTUBE bounds on a hollow cylinder with a small side lug and flags the spike."""
    step_path = build_stepped_cylinder_with_lug_step(tmp_path / "vessel_with_lug.step", add_small_lug=True)

    part = build_reduced_part_from_step(
        step_path,
        [400.0],
        part_name="OUTER_VESSEL",
        section_type="CTUBE",
        n_section_samples=15,
        spine_mode="origin",
    )
    assert len(part.slices) == 2

    sl1, sl2 = part.slices[0], part.slices[1]
    assert sl1.section.section_type == "CTUBE"
    assert sl1.section.params["R_in"] == pytest.approx(130.0, abs=1.5)
    assert sl1.section.params["R_out"] == pytest.approx(160.0, abs=2.0)
    # The small lug protrudes past R=190 mm -> raw max spikes well above P90 (~160 mm) and triggers warning!
    assert sl1.section.param_bounds["R_out"][1] > 180.0
    assert len(sl1.section.outlier_warnings) >= 1
    assert "돌출부" in sl1.section.outlier_warnings[0]

    # Upper slice has no lug -> clean bounds around R_in=124, R_out=148
    assert sl2.section.params["R_in"] == pytest.approx(124.0, abs=1.5)
    assert sl2.section.params["R_out"] == pytest.approx(148.0, abs=1.5)
    assert len(sl2.section.outlier_warnings) == 0

    # JSON save/load roundtrip
    json_path = save_reduced_part(part, tmp_path / "outer.reduced.json")
    loaded = load_reduced_part(json_path)
    assert loaded.part_name == "OUTER_VESSEL"
    assert loaded.total_mass_tonne == pytest.approx(part.total_mass_tonne, rel=1e-12)


def test_stage2_multipart_connections_yaml_llm_edit_and_stage3_updating(tmp_path: Path) -> None:
    """Full 3-stage pipeline: 2 parts + CP/COMBIN14/MPC184/RBE3 + YAML + NL LLM Edit + Stage 3."""
    outer_step = build_stepped_cylinder_with_lug_step(tmp_path / "outer.step", add_small_lug=True)
    inner_step = build_inner_barrel_cylinder_step(tmp_path / "inner.step")

    p_outer = build_reduced_part_from_step(
        outer_step, [400.0], part_name="OUTER_VESSEL", section_type="CTUBE", spine_mode="origin"
    )
    p_inner = build_reduced_part_from_step(
        inner_step, [400.0], part_name="INNER_BARREL", section_type="CTUBE", spine_mode="origin"
    )

    # Stage 2: Compose 2 parts with CP (pinned UX/UY/UZ) + tunable COMBIN14 spring
    asm = compose_reduced_assembly(
        [p_outer, p_inner],
        assembly_name="VESSEL_BARREL_ASM",
        connections=[
            AssemblyConnectionSpec(
                connection_id="PIN_CP_100",
                conn_type="CP",
                node_a=NodeRef("OUTER_VESSEL", 100.0),
                node_b=NodeRef("INNER_BARREL", 100.0),
                dofs=("UX", "UY", "UZ"),
            ),
            AssemblyConnectionSpec(
                connection_id="GUIDE_SPR_400",
                conn_type="COMBIN14",
                node_a=NodeRef("OUTER_VESSEL", 400.0),
                node_b=NodeRef("INNER_BARREL", 400.0),
                stiffness={"kx": 2.0e5, "ky": 2.0e5},
                tunable_scale_bounds=(0.2, 5.0),
            ),
        ],
        boundary_conditions=[AssemblyBCSpec("BASE_FIX", NodeRef("OUTER_VESSEL", 0.0))],
    )
    asm_path = save_reduced_assembly(asm, tmp_path / "assembly.reduced.json")
    asm = load_reduced_assembly(asm_path)

    sheet = generate_tuning_sheet(asm)
    yaml_path = save_tuning_sheet_yaml(sheet, tmp_path / "tuning_variables.yaml")
    sheet_reloaded = load_tuning_sheet_yaml(yaml_path)
    assert len(sheet_reloaded.variables) == len(sheet.variables)
    assert any(v.var_id == "CONN.GUIDE_SPR_400.kx" for v in sheet_reloaded.variables)

    # Local LLM Natural-Language Edit 1: Clamp lug spike on R_out and disable R_in tuning
    rep1 = edit_assembly_with_llm(
        asm,
        sheet_reloaded,
        "OUTER_VESSEL SLICE_01은 작은 러그 때문에 외반경이 튀었으니 상한을 166으로 줄이고 내경은 튜닝에서 제외해줘.",
        use_mock_llm=True,
    )
    assert len(rep1.applied_patches) == 2
    r_out_var = rep1.updated_sheet.get("OUTER_VESSEL.SLICE_01.R_out")
    r_in_var = rep1.updated_sheet.get("OUTER_VESSEL.SLICE_01.R_in")
    assert r_out_var.bounds[1] == pytest.approx(166.0)
    assert r_in_var.enabled is False
    frozen_r_in_value = r_in_var.value

    # Local LLM Natural-Language Edit 2: Change INNER_BARREL SLICE_02 to RECT
    rep2 = edit_assembly_with_llm(
        rep1.updated_assembly,
        rep1.updated_sheet,
        "INNER_BARREL SLICE_02를 RECT로 바꾸고 B=120(105~135), H=120(105~135)으로 해줘.",
        use_mock_llm=True,
    )
    assert rep2.updated_assembly.get_part("INNER_BARREL").slices[1].section.section_type == "RECT"
    assert rep2.updated_sheet.get("INNER_BARREL.SLICE_02.B").bounds == pytest.approx((105.0, 135.0))

    # Stage 3: Build shifted target solid modes inside the cleaned physical bounds
    tuned_asm = rep2.updated_assembly
    tuned_sheet = rep2.updated_sheet
    ref_vars: list[TuningVariable] = []
    for v in tuned_sheet.variables:
        lo, hi = v.bounds
        val = v.value
        if v.enabled:
            if v.var_id == "OUTER_VESSEL.SLICE_01.R_out":
                val = min(hi, max(lo, 155.0))
            elif v.var_id == "INNER_BARREL.SLICE_02.B":
                val = 132.0
            elif v.var_id == "INNER_BARREL.SLICE_02.H":
                val = 112.0
            elif v.var_id == "CONN.GUIDE_SPR_400.kx":
                val = 5.5e5
            elif v.var_id == "CONN.GUIDE_SPR_400.ky":
                val = 1.2e5
        ref_vars.append(TuningVariable(**{**v.__dict__, "value": val}))
    ref_asm = apply_tuning_sheet_to_assembly(tuned_asm, TuningSheet(tuned_asm.assembly_name, ref_vars))
    ref_modal = solve_assembly_modal(ref_asm, num_modes=12)

    targets = [
        TargetMode(
            target_id=f"SOLID_M{i + 1}_{m.dominant_dir}",
            freq_hz=m.freq_hz,
            eff_mass_ratio_x=m.eff_mass_ratio[0],
            eff_mass_ratio_y=m.eff_mass_ratio[1],
            eff_mass_ratio_z=m.eff_mass_ratio[2],
            dominant_dir=m.dominant_dir,
        )
        for i, m in enumerate([m for m in ref_modal.modes if max(m.eff_mass_ratio) >= 0.05][:4])
    ]
    assert len(targets) >= 2

    # 1) Eval-only manual check mode
    eval_res = optimize_assembly_with_tuning_sheet(
        tuned_asm, tuned_sheet, targets, eval_only=True, render_snapshot=False
    )
    assert eval_res.eval_only is True
    assert eval_res.max_freq_error_after_pct == pytest.approx(eval_res.max_freq_error_before_pct)

    # 2) Full Stage 3 optimization
    opt_res = optimize_assembly_with_tuning_sheet(
        tuned_asm,
        tuned_sheet,
        targets,
        output_dir=tmp_path / "stage3_out",
        use_mock_ansys=True,
        render_snapshot=True,
    )
    assert opt_res.mass_preserved is True
    assert opt_res.frozen_var_count >= 1
    # Frozen variable MUST NOT move even by 1e-12!
    assert opt_res.optimized_sheet.get("OUTER_VESSEL.SLICE_01.R_in").value == pytest.approx(
        frozen_r_in_value, abs=1e-12
    )
    # Optimized frequency error must shrink sharply
    assert opt_res.max_freq_error_after_pct < 1.5
    assert opt_res.max_freq_error_after_pct < opt_res.max_freq_error_before_pct

    # APDL validation passes with native CTUBE, RECT, CP, MPC184, COMBIN14
    assert opt_res.apdl_validation_valid is True
    apdl_text = opt_res.apdl_script_path.read_text(encoding="utf-8")  # type: ignore[union-attr]
    assert "ET,3,MPC184" in apdl_text
    assert "BEAM,CTUBE" in apdl_text
    assert "BEAM,RECT" in apdl_text
    assert "CP," in apdl_text
    assert "COMBIN14" in apdl_text
    assert "CERIG" not in apdl_text  # Replaced by CSYS-safe MPC184!
    assert opt_res.snapshot_path is not None and opt_res.snapshot_path.exists()


def test_rbe3_mpc184_and_rigid_beam_connections_solve_and_validate_apdl(tmp_path: Path) -> None:
    """Verify RBE3 (1-to-many), MPC184, and RIGID_BEAM connections in both solver and APDL."""
    outer_step = build_stepped_cylinder_with_lug_step(tmp_path / "o.step", add_small_lug=False)
    inner_step = build_inner_barrel_cylinder_step(tmp_path / "i.step")

    p_outer = build_reduced_part_from_step(
        outer_step, [400.0], part_name="OUTER", section_type="CTUBE", spine_mode="origin"
    )
    p_inner = build_reduced_part_from_step(
        inner_step, [400.0], part_name="INNER", section_type="CTUBE", spine_mode="origin"
    )

    asm = compose_reduced_assembly(
        [p_outer, p_inner],
        assembly_name="CONN_VARIETY_TEST",
        connections=[
            AssemblyConnectionSpec(
                connection_id="MPC_BASE",
                conn_type="MPC184",
                node_a=NodeRef("OUTER", 100.0),
                node_b=NodeRef("INNER", 100.0),
            ),
            AssemblyConnectionSpec(
                connection_id="RBE3_TOP",
                conn_type="RBE3",
                node_a=NodeRef("INNER", 750.0),
                slave_nodes=[NodeRef("OUTER", 400.0, 0.5), NodeRef("OUTER", 800.0, 0.5)],
                dofs=("UX", "UY", "UZ"),
            ),
            AssemblyConnectionSpec(
                connection_id="RIGID_MID",
                conn_type="RIGID_BEAM",
                node_a=NodeRef("OUTER", 400.0),
                node_b=NodeRef("INNER", 400.0),
            ),
        ],
        boundary_conditions=[AssemblyBCSpec("FIX", NodeRef("OUTER", 0.0))],
    )

    modal = solve_assembly_modal(asm, num_modes=8)
    assert len(modal.modes) >= 4
    assert modal.modes[0].freq_hz > 10.0

    inp_path, rep = build_assembly_apdl(
        asm, num_modes=8, use_mock_ansys=True, output_inp_path=tmp_path / "conn_variety.inp"
    )
    assert rep is not None and rep.is_valid, rep.summary()
    text = inp_path.read_text(encoding="utf-8")  # type: ignore[union-attr]
    assert "MPC184" in text
    assert "RBE3," in text
    assert "BEAM,CSOLID" in text
