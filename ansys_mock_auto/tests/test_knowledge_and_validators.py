"""Tests for ANSYS 2026 R1 (v261) SQLite FTS5 knowledge DB and real-time API/syntax validators."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.knowledge import AnsysKnowledgeBase, build_knowledge_db
from src.mock_ansys import MockMAPDL, MockMechanical


def test_build_and_query_sqlite_knowledge_db(tmp_path: Path) -> None:
    """Build SQLite FTS5 DB from PyMAPDL + v261 stubs and verify lookup, FTS5 search, and notes."""
    db_file = tmp_path / "test_ansys_v261.sqlite"
    stats = build_knowledge_db(db_path=db_file, stub_version="v261")

    assert db_file.exists()
    assert stats.stub_version == "v261"
    assert stats.mapdl_command_count >= 1400
    assert stats.mechanical_symbol_count >= 5000
    assert stats.fts_row_count >= stats.mapdl_command_count + stats.mechanical_symbol_count

    kb = AnsysKnowledgeBase(db_file)
    meta = kb.get_metadata()
    assert meta["stub_version"] == "v261"
    assert meta["ansys_version"] == "2026R1"

    # Exact MAPDL lookup
    nsel_info = kb.get_mapdl_command("NSEL")
    assert nsel_info is not None
    assert nsel_info["method_name"] == "nsel"
    assert "type_" in nsel_info["positional_params"]

    # Exact Mechanical v261 Enum & Class lookup
    assert kb.has_mechanical_member("GeometryDefineByType", "Worksheet")
    assert not kb.has_mechanical_member("GeometryDefineByType", "NonExistentMode")
    fs_members = kb.get_mechanical_class_members("FixedSupport")
    assert len(fs_members) > 0

    # FTS5 full-text search & LLM grounding context
    hits = kb.search("FixedSupport", source="mechanical", limit=5)
    assert len(hits) > 0
    ctx = kb.format_context_for_llm("NSEL selects nodes", source="mapdl", limit=3)
    assert "NSEL" in ctx

    # Custom offline note persistence & FTS searchability
    note_id = kb.add_custom_note(
        category="offline_tip",
        title="2026R1 License Timeout Workaround",
        content="Use ANSYSLMD_LICENSE_FILE with local server port on Windows 11.",
        tags="license,windows11,2026r1",
    )
    assert note_id >= 1
    note_hits = kb.search("ANSYSLMD_LICENSE_FILE", source="custom", limit=3)
    assert len(note_hits) == 1


def test_mapdl_realtime_syntax_and_signature_validation() -> None:
    """Verify MockMAPDL catches APDL typos, excess args, and validates all 1,495 Mapdl methods."""
    mapdl = MockMAPDL()
    mapdl.load_nodes({1: (0.0, 0.0, 0.0)})

    # Valid raw APDL commands, comments, trailing commas, empty default args, and APDL params
    mapdl.run("! Valid comment line")
    mapdl.run("/TITLE,Bracket Analysis")
    mapdl.run("NSEL,S,LOC,Z,0,10")
    mapdl.run("D,ALL,UX,")
    mapdl.run("F,ALL,FZ,%LOAD%")
    mapdl.run("F,ALL,FZ,-100,,,,")
    assert mapdl.validate().is_valid

    # Dynamic proxy for real PyMAPDL commands not hand-coded on MockMAPDL
    mapdl.antype("STATIC")
    mapdl.esize(5.0)
    assert any(cmd.startswith("ANTYPE,STATIC") for cmd in mapdl.command_log)
    assert any(cmd.startswith("ESIZE,5.0") for cmd in mapdl.command_log)
    assert mapdl.validate().is_valid

    # GPa / kg-mm^3 unit sanity warnings
    mapdl.mp("EX", 2, 210.0)
    mapdl.mp("DENS", 2, 7.85e-6)
    unit_warns = "\n".join(mapdl.validate().warnings)
    assert "possible GPa" in unit_warns
    assert "kg/mm^3" in unit_warns

    # Typo on Python method name raises AttributeError with suggestion
    with pytest.raises(AttributeError, match="Did you mean: antype"):
        mapdl.antyp("STATIC")

    # String numeric node ID in raw APDL should record error cleanly without crashing
    mapdl.run("D,1,UX,0")
    # Typo in raw APDL command string is captured as a validation error with suggestion
    mapdl.run("NSELL,S,LOC,Z,0")
    # Excess positional arguments for CM (official signature takes 3 positional params)
    mapdl.run("CM,BASE,NODE,EXTRA1,EXTRA2,EXTRA3")

    report = mapdl.validate()
    assert not report.is_valid
    joined = "\n".join(report.errors)
    assert "hardcoded node ID 1" in joined
    assert "Unknown APDL command 'NSELL'" in joined
    assert "NSEL" in joined
    assert "accepts at most" in joined


def test_mechanical_v261_syntax_and_stub_validation() -> None:
    """Verify MockMechanical catches Python SyntaxError, invalid v261 Enums, and API typos."""
    mech = MockMechanical(stub_version="v261")

    # Valid v261 PyMechanical snippet should produce zero errors/warnings
    mech.run_python_script(
        "ns = Model.AddNamedSelection()\n"
        "ns.ScopingMethod = GeometryDefineByType.Worksheet\n"
        "fixed = analysis.AddFixedSupport()\n"
        "fixed.Location = ns\n"
    )
    clean_report = mech.validate()
    assert clean_report.is_valid, clean_report.summary()

    # 1) Python SyntaxError
    mech.run_python_script("def broken_func(:")
    # 2) Invalid ANSYS 2026 R1 Enum member typo
    mech.run_python_script("ns = Model.AddNamedSelection()\nns.ScopingMethod = GeometryDefineByType.Workshit")
    # 3) Invalid ANSYS 2026 R1 Model method typo
    mech.run_python_script("Model.AddNamedSelecton()")

    report = mech.validate()
    assert not report.is_valid
    joined = "\n".join(report.errors)
    assert "Python SyntaxError" in joined
    assert "Unknown ANSYS v261 enum member 'GeometryDefineByType.Workshit'" in joined
    assert "Worksheet" in joined
    assert "Unknown ANSYS v261 API member 'Model.AddNamedSelecton'" in joined
    assert "AddNamedSelection" in joined


def test_sqlite_validator_fallback_loaders_work_without_pyansys(tmp_path: Path) -> None:
    """Verify SQLite fallback loaders populate MAPDL & Mechanical catalogs offline without PyAnsys."""
    from src.knowledge.validators import (
        _load_mapdl_catalog_from_sqlite,
        _load_mechanical_stub_index_from_sqlite,
    )

    db_file = tmp_path / "fallback_v261.sqlite"
    build_knowledge_db(db_path=db_file, stub_version="v261")

    method_sigs, apdl_map = _load_mapdl_catalog_from_sqlite(db_file)
    assert len(method_sigs) >= 1400
    assert "NSEL" in apdl_map
    assert "RBE3" in apdl_map
    assert "TSHAP" in apdl_map

    class_members, enum_members, _ = _load_mechanical_stub_index_from_sqlite(db_file)
    assert "FixedSupport" in class_members
    assert "Worksheet" in enum_members.get("GeometryDefineByType", set())
