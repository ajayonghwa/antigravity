"""Tests for the Universal LLM-Guided Solid Decomposer (no shape hardcoding)."""

from __future__ import annotations

from pathlib import Path

import cadquery as cq
import pytest

from src.decomposer import (
    build_complex_multifeature_step,
    create_decomposer_mock_llm,
    decompose_solid_with_llm,
    detect_concave_edges,
    detect_holes,
    evaluate_sweepability,
    extract_geometry_digest,
)
from src.llm_hooks import GeometryDecisionRequest, GeometryDecisionResponse, MockLLMHook


def test_simple_extruded_plate_with_aligned_hole_is_already_sweepable() -> None:
    """A plate with a single Z-aligned through hole needs 0 cuts (already sweepable along Z)."""
    plate = (
        cq.Workplane("XY")
        .box(100.0, 80.0, 20.0, centered=(True, True, False))
        .faces(">Z")
        .workplane()
        .hole(20.0, 20.0)
        .val()
    )
    rep = evaluate_sweepability(plate)
    assert rep.is_sweepable is True
    assert rep.sweep_axis == "Z"
    assert rep.hole_count == 1
    assert rep.concave_edge_count == 0

    result = decompose_solid_with_llm(plate, verify_gmsh=False, render_snapshot=False)
    assert result.all_sweepable is True
    assert len(result.final_solids) == 1
    assert len(result.decision_trace) == 0


def test_complex_multifeature_solid_decomposes_into_100pct_sweepable_conformal_subbodies(
    tmp_path: Path,
) -> None:
    """Complex part (stepped base + offset column + side boss + Z-hole + Y-cross-hole) decomposes cleanly."""
    step_file = build_complex_multifeature_step(tmp_path / "complex_part.step")

    result = decompose_solid_with_llm(
        step_file,
        llm_hook=create_decomposer_mock_llm(),
        max_cuts=10,
        output_dir=tmp_path / "decomp_out",
        use_mock=True,
        verify_gmsh=True,
        render_snapshot=True,
    )

    # Initial part is NOT sweepable due to multi-axis holes + concave edges + cross-section jumps
    assert result.initial_report.is_sweepable is False
    assert result.initial_report.hole_count == 2
    assert set(result.initial_report.hole_axes) == {"Y", "Z"}
    assert result.initial_report.concave_edge_count > 0

    # After parsimony-aware LLM-guided decomposition, ALL sub-bodies must be 100% sweepable
    # with minimal cuts (strictly 3 bodies via 2 cuts: base flange + main column + side boss)!
    assert result.all_sweepable is True
    assert len(result.final_solids) == 3
    assert len(result.decision_trace) == 2
    assert result.volume_rel_error < 1e-6

    # Verify zero holes were destroyed (total holes across sub-bodies >= 2, each aligned with its sweep axis)
    total_holes_after = sum(r.hole_count for r in result.final_reports)
    assert total_holes_after >= 2
    for r in result.final_reports:
        assert r.is_sweepable is True
        assert r.is_sliver is False
        assert len(r.hole_axes) <= 1

    # Gmsh conformal multi-body mesh & PyMechanical v261 validation & PyVista PNG all succeed
    assert result.gmsh_conformal_ok is True
    assert result.gmsh_node_count > 50
    assert result.gmsh_element_count > 50
    assert result.pymechanical_validation_valid is True
    assert result.snapshot_path is not None and result.snapshot_path.exists()
    assert result.snapshot_path.stat().st_size > 1000


def test_semantic_digest_is_compact_and_respects_llm_stop_action() -> None:
    """Verify SemanticGeometryDigest fits cleanly for text-only Gemma 4 26B Q4 and honors STOP."""
    # True 3D non-sweepable stepped block (base Y=60, top Y=40 -> non-constant cross-section on all axes)
    base = cq.Workplane("XY").box(100.0, 60.0, 30.0, centered=(True, True, False))
    top = cq.Workplane("XY").transformed(offset=(20.0, 0.0, 30.0)).box(60.0, 40.0, 40.0, centered=(True, True, False))
    stepped_3d = base.union(top).val()

    assert len(detect_concave_edges(stepped_3d)) >= 1
    assert len(detect_holes(stepped_3d)) == 0

    digest = extract_geometry_digest(stepped_3d, body_id="STEP_3D")
    compact = digest.to_compact_dict()
    assert len(compact["cut_candidates"]) >= 2
    assert any(c["sweepable_children"] == 2 for c in compact["cut_candidates"])

    # Custom LLM that immediately chooses STOP
    stop_llm = MockLLMHook(
        handler=lambda req: GeometryDecisionResponse(
            selected_action="STOP", rationale="User requested halt.", source="test_stop"
        )
    )
    res = decompose_solid_with_llm(stepped_3d, llm_hook=stop_llm, verify_gmsh=False, render_snapshot=False)
    assert len(res.final_solids) == 1
    assert res.decision_trace[0].chosen_action == "STOP"
