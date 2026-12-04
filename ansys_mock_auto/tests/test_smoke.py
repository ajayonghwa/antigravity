"""Minimal smoke tests verifying CadQuery slicing, MockMAPDL, MockMechanical, and LLM hooks."""

from __future__ import annotations

from pathlib import Path

import cadquery as cq
import pytest

import config
from src.geometry import export_step, slice_solid_equal_z
from src.llm_hooks import (
    GeometryDecisionRequest,
    MockLLMHook,
    OllamaLLMHook,
    PolyStrataLLMHook,
    create_llm_hook,
)
from src.llm_hooks.fallback import _extract_json_object
from src.mock_ansys import (
    MockMAPDL,
    MockMechanical,
    create_mapdl,
    create_mechanical,
    select_nodes_by_z,
)


def test_cadquery_box_equal_z_slicing(tmp_path: Path) -> None:
    """Create a 100x50x40 mm box and slice it into 2 equal Z layers without topology IDs."""
    box = cq.Workplane("XY").box(100.0, 50.0, 40.0, centered=(True, True, False))
    total_volume = float(box.val().Volume())
    assert total_volume == pytest.approx(100.0 * 50.0 * 40.0, rel=1e-6)

    slices = slice_solid_equal_z(box, num_slices=2)
    assert len(slices) == 2

    lower, upper = slices
    assert lower.z_min == pytest.approx(0.0, abs=config.GEOM_TOL)
    assert lower.z_max == pytest.approx(20.0, abs=config.GEOM_TOL)
    assert upper.z_min == pytest.approx(20.0, abs=config.GEOM_TOL)
    assert upper.z_max == pytest.approx(40.0, abs=config.GEOM_TOL)

    assert lower.volume == pytest.approx(total_volume / 2.0, rel=1e-5)
    assert upper.volume == pytest.approx(total_volume / 2.0, rel=1e-5)
    assert lower.solid.isValid()
    assert upper.solid.isValid()

    step_path = export_step(lower.solid, tmp_path / "lower_slice.step")
    assert step_path.exists()
    assert step_path.stat().st_size > 0


def test_mock_mapdl_command_log_and_selection_state(tmp_path: Path) -> None:
    """Verify APDL command logging and geometric NSEL/ESEL/CM/CMSEL/ALLSEL state tracking."""
    mapdl = create_mapdl(use_mock=True)
    assert isinstance(mapdl, MockMAPDL)

    # Seed 6 nodes across 3 Z elevations (0, 20, 40 mm) and 2 elements
    mapdl.load_nodes(
        {
            1: (0.0, 0.0, 0.0),
            2: (10.0, 0.0, 0.0),
            3: (0.0, 0.0, 20.0),
            4: (10.0, 0.0, 20.0),
            5: (0.0, 0.0, 40.0),
            6: (10.0, 0.0, 40.0),
        }
    )
    mapdl.load_elements({1: (1, 2, 3, 4), 2: (3, 4, 5, 6)})

    mapdl.prep7()
    assert mapdl.processor == "PREP7"

    # Geometric selection wrapper (no hardcoded node IDs)
    select_nodes_by_z(mapdl, z_min=0.0, z_max=0.0, component_name="BASE_NODES")
    assert mapdl.selected_nodes == {1, 2}
    assert mapdl.components["BASE_NODES"] == ("NODE", {1, 2})

    # Select upper half elements by centroid Z
    mapdl.esel("S", "LOC", "Z", 20.0, 40.0)
    assert mapdl.selected_elements == {2}
    mapdl.cm("TOP_ELEMS", "ELEM")
    assert mapdl.components["TOP_ELEMS"] == ("ELEM", {2})

    # Restore all selections, then re-select saved component via CMSEL
    mapdl.allsel()
    assert mapdl.selected_nodes == {1, 2, 3, 4, 5, 6}
    assert mapdl.selected_elements == {1, 2}

    mapdl.cmsel("S", "BASE_NODES")
    assert mapdl.selected_nodes == {1, 2}

    mapdl.finish()
    assert mapdl.processor == "BEGIN"

    # Verify APDL command log order and UTF-8 script export
    assert "/PREP7" in mapdl.command_log
    assert any(cmd.startswith("NSEL,S,LOC,Z,") for cmd in mapdl.command_log)
    assert "CM,BASE_NODES,NODE" in mapdl.command_log
    assert "ALLSEL,ALL,ALL" in mapdl.command_log
    assert "CMSEL,S,BASE_NODES" in mapdl.command_log
    assert mapdl.command_log[-1] == "FINISH"

    script_file = mapdl.export_apdl_script(tmp_path / "smoke.inp")
    assert script_file.exists()
    content = script_file.read_text(encoding="utf-8")
    assert "/PREP7" in content and "CM,BASE_NODES,NODE" in content


def test_mock_mechanical_and_llm_hook_factories() -> None:
    """Verify PyMechanical mock and deterministic LLM fallback hook under USE_MOCK=True."""
    mech = create_mechanical(use_mock=True)
    assert isinstance(mech, MockMechanical)
    assert mech.unit_system == "mm-tonne-s-N-MPa"

    res = mech.run_python_script("Model.Geometry.Children.Count")
    assert res == "MOCK_OK"
    assert len(mech.script_log) == 1

    mech.register_geometric_named_selection(
        "TOP_FACE",
        {"normal": (0.0, 0.0, 1.0), "z_min": 40.0, "tol": config.GEOM_TOL},
    )
    assert "TOP_FACE" in mech.named_selections

    with pytest.raises(ValueError, match="Topology ID hardcoding is forbidden"):
        mech.register_geometric_named_selection("BAD_NS", {"face_id": 12})

    llm_hook = create_llm_hook(use_mock=True)
    assert isinstance(llm_hook, MockLLMHook)
    decision = llm_hook.decide(
        GeometryDecisionRequest(
            task="choose_mesh_strategy",
            geometry_summary={"thin_wall_mm": 0.8},
            candidate_actions=["SWEEP_HEX", "TET_REFINED"],
        )
    )
    assert decision.selected_action == "SWEEP_HEX"
    assert decision.source == "mock"

    # Offline switch defaults to PolyStrata (OpenAI-compatible port 8080)
    poly_hook = create_llm_hook(use_mock=False)
    assert isinstance(poly_hook, PolyStrataLLMHook)
    assert poly_hook.chat_completions_url.endswith("/v1/chat/completions")

    # Optional legacy provider switch
    assert isinstance(create_llm_hook(use_mock=False, provider="ollama"), OllamaLLMHook)

    # Fenced JSON & Gemma 4 <thought> block extraction resilience
    parsed = _extract_json_object(
        '<thought>checking thin wall ratio...</thought>\n'
        '```json\n{"selected_action": "SWEEP_HEX", "rationale": "ok"}\n```'
    )
    assert parsed["selected_action"] == "SWEEP_HEX"
