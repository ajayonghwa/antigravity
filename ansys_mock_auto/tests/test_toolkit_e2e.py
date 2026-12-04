"""End-to-end integration tests for the ANSYS offline mock verification toolkit."""

from __future__ import annotations

from pathlib import Path

import cadquery as cq
import pytest

import config
from src.geometry import export_step, mesh_cadquery_shapes, slice_solid_equal_z
from src.mock_ansys import (
    MockMAPDL,
    MockMechanical,
    create_mapdl,
    create_mechanical,
    select_nodes_by_z,
)
from src.visualization import render_selection_snapshot


def test_e2e_cadquery_gmsh_mapdl_and_pyvista_snapshot(tmp_path: Path) -> None:
    """Full pipeline: CadQuery -> Z-slice -> Gmsh conformal mesh -> MockMAPDL -> PyVista PNG."""
    box = cq.Workplane("XY").box(100.0, 50.0, 40.0, centered=(True, True, False))
    slices = slice_solid_equal_z(box, num_slices=2)
    assert len(slices) == 2

    msh_path = tmp_path / "sliced_box.msh"
    mesh = mesh_cadquery_shapes(
        slices,
        mesh_size_min=5.0,
        mesh_size_max=10.0,
        conformal=True,
        output_msh_path=msh_path,
    )
    assert mesh.num_nodes > 20
    assert mesh.num_elements > 20
    assert msh_path.exists()

    # Check mesh bounding box preserves mm coordinates (0..40 in Z)
    xmin, xmax, ymin, ymax, zmin, zmax = mesh.bbox()
    assert xmin == pytest.approx(-50.0, abs=1e-2)
    assert xmax == pytest.approx(50.0, abs=1e-2)
    assert ymin == pytest.approx(-25.0, abs=1e-2)
    assert ymax == pytest.approx(25.0, abs=1e-2)
    assert zmin == pytest.approx(0.0, abs=1e-2)
    assert zmax == pytest.approx(40.0, abs=1e-2)

    # Load into MockMAPDL and run a realistic static structural APDL sequence
    mapdl = create_mapdl(use_mock=True)
    assert isinstance(mapdl, MockMAPDL)
    mapdl.load_mesh(mesh)

    mapdl.prep7()
    mapdl.et(1, "SOLID187")
    # Structural steel in mm-tonne-s-N-MPa units
    mapdl.mp("EX", 1, 210000.0)
    mapdl.mp("PRXY", 1, 0.3)
    mapdl.mp("DENS", 1, 7.85e-9)

    select_nodes_by_z(mapdl, z_min=0.0, z_max=0.0, component_name="BASE_FIX")
    select_nodes_by_z(mapdl, z_min=20.0, z_max=20.0, component_name="MID_INTERFACE")
    select_nodes_by_z(mapdl, z_min=40.0, z_max=40.0, component_name="TOP_LOAD")

    assert len(mapdl.components["BASE_FIX"][1]) > 0
    assert len(mapdl.components["MID_INTERFACE"][1]) > 0
    assert len(mapdl.components["TOP_LOAD"][1]) > 0

    mapdl.solu()
    mapdl.cmsel("S", "BASE_FIX")
    mapdl.d("ALL", "ALL", 0.0)
    mapdl.cmsel("S", "TOP_LOAD")
    mapdl.sf("ALL", "PRES", 5.0)
    mapdl.allsel()
    mapdl.solve()
    mapdl.finish()

    report = mapdl.validate()
    assert report.is_valid, report.summary()
    assert len(report.warnings) == 0, report.summary()

    # Render PyVista 3D snapshot highlighting all CM components
    png_path, summaries = render_selection_snapshot(
        mapdl,
        tmp_path / "mapdl_selection_check.png",
        title="MockMAPDL Conformal Mesh Selection Check (mm)",
    )
    assert png_path.exists()
    assert png_path.stat().st_size > 1000
    labels = {s.label for s in summaries}
    assert {"BASE_FIX", "MID_INTERFACE", "TOP_LOAD"} <= labels


def test_mapdl_validator_catches_common_offline_bugs() -> None:
    """Ensure MockMAPDL flags Pa unit mismatch, empty selection, selection leak, and hardcoded IDs."""
    mapdl = MockMAPDL()
    mapdl.load_nodes({1: (0.0, 0.0, 0.0), 2: (10.0, 0.0, 10.0)})
    mapdl.load_elements({1: (1, 2, 1, 2)})

    mapdl.prep7()
    # 1) Wrong unit: Pa instead of MPa
    mapdl.mp("EX", 1, 2.1e11)
    # 2) Hardcoded NODE ID selection
    mapdl.nsel("S", "NODE", "", 1)
    # 3) Empty geometric selection + empty CM
    mapdl.nsel("S", "LOC", "Z", 999.0, 1000.0)
    mapdl.cm("EMPTY_COMP", "NODE")
    # 4) SOLVE in PREP7 without ALLSEL and without constraints
    mapdl.solve()

    report = mapdl.validate()
    assert not report.is_valid
    joined_errors = "\n".join(report.errors)
    joined_warnings = "\n".join(report.warnings)

    assert "EMPTY component" in joined_errors
    assert "instead of 'SOLU'" in joined_errors
    assert "Selection leak before SOLVE" in joined_errors
    assert "without any D displacement constraints" in joined_errors
    assert "possible Pa value" in joined_warnings
    assert "Hardcoded NODE ID" in joined_warnings


def test_e2e_pymechanical_workflow_and_audit(tmp_path: Path) -> None:
    """Verify MockMechanical workflow with Gmsh mesh binding, validation, and script audit."""
    box = cq.Workplane("XY").box(60.0, 40.0, 30.0, centered=(True, True, False))
    step_path = export_step(box, tmp_path / "bracket.step")
    mesh = mesh_cadquery_shapes(box, mesh_size_min=5.0, mesh_size_max=10.0)

    mech = create_mechanical(use_mock=True, project_directory=tmp_path / "mech_proj")
    assert isinstance(mech, MockMechanical)

    mech.import_geometry(step_path, mesh_data=mesh)
    base_nodes = mech.create_named_selection("BOTTOM_FIX", z_range=(0.0, 0.0))
    top_nodes = mech.create_named_selection("TOP_LOAD", z_range=(30.0, 30.0))
    assert len(base_nodes) > 0
    assert len(top_nodes) > 0

    mech.set_mesh_size(6.0, method="Tetrahedrons")
    mech.add_material("Structural Steel", youngs_modulus_mpa=210000.0, poissons_ratio=0.3)
    mech.add_fixed_support("BOTTOM_FIX")
    mech.add_force("TOP_LOAD", vector_n=(0.0, 0.0, -500.0))
    mech.solve()

    report = mech.validate()
    assert report.is_valid, report.summary()
    assert len(report.warnings) == 0, report.summary()

    # Visual verification of PyMechanical Named Selections using bound mesh
    png_path, summaries = render_selection_snapshot(
        mesh,
        tmp_path / "mechanical_ns_check.png",
        highlights=mech.named_selection_nodes,
        title="MockMechanical Named Selection Check (mm)",
    )
    assert png_path.exists()
    assert png_path.stat().st_size > 1000
    assert all(s.node_count > 0 for s in summaries)

    script_path = mech.export_script_log(tmp_path / "pymechanical_workflow.py")
    assert script_path.exists()
    text = script_path.read_text(encoding="utf-8")
    assert "MechanicalUnitSystemEnum.StandardNMM" in text
    assert "analysis = Model.Analyses[0]" in text
    assert "SelectionOperatorType.RangeInclude" in text
    assert "AddFixedSupport()" in text
    assert "AddForce()" in text
    assert "analysis.Solve(True)" in text

    # Verify static topology-ID audit catches hardcoded .Ids in raw scripts as an ERROR
    mech.run_python_script("sel.Ids = [14, 15]")
    mech.run_python_script("sel.Ids.Add(5)")
    audit_after = mech.validate()
    assert not audit_after.is_valid
    assert any("Hardcoded .Ids assignment" in e for e in audit_after.errors)
    assert any("Hardcoded .Ids.Add call" in e for e in audit_after.errors)
