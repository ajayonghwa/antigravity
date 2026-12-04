"""Tests for 6-pair Bonded Contact, Pilot Node (TSHAP,PILO), RBE3 APDL builders & SQLite notes."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

import config
from src.knowledge import AnsysKnowledgeBase
from src.reduced_model import (
    VALID_PAIR_TYPES,
    generate_bonded_contact_pair_apdl,
    generate_pilot_node_constraint_apdl,
    generate_rbe3_constraint_apdl,
    register_contact_notes_in_knowledge_db,
)


@pytest.mark.parametrize("pair_type", VALID_PAIR_TYPES)
def test_all_six_bonded_contact_pairs_validate_cleanly(pair_type: str, tmp_path: Path) -> None:
    """Every one of the 6 pair types (beam/shell/solid combos) passes MockMAPDL validation."""
    out = tmp_path / f"contact_{pair_type}.inp"
    res = generate_bonded_contact_pair_apdl(
        pair_type,  # type: ignore[arg-type]
        contact_cm="CM_CONT",
        target_cm="CM_TARG",
        formulation="mpc",
        pinball_mm=12.5,
        include_shell_thickness=True,
        output_inp_path=out,
    )
    assert res.validation_valid is True, res.validation_summary
    assert out.exists()
    text = out.read_text(encoding="utf-8")
    assert "KEYOPT,101,2,2" in text  # MPC algorithm
    assert "KEYOPT,101,12,5" in text  # Bonded Always
    assert ",-12.5" in text  # Negative PINB = absolute mm
    assert "ESURF" in text
    assert "ALLSEL" in text


def test_pilot_node_official_keyopt4_differs_correctly_between_conta174_and_conta175() -> None:
    """Verify official ANSYS KEYOPT(4) numbering for CONTA174 vs CONTA175 and TARGE170 DOF mask."""
    # CONTA174: deformable=1, rigid=2, coupled=3
    r174_def = generate_pilot_node_constraint_apdl(
        contact_elem="CONTA174", behavior="deformable", active_dofs=("UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ")
    )
    r174_rig = generate_pilot_node_constraint_apdl(
        contact_elem="CONTA174", behavior="rigid", active_dofs=("UX", "UY", "UZ")
    )
    assert r174_def.validation_valid is True
    assert r174_rig.validation_valid is True
    assert "KEYOPT,201,4,1" in r174_def.apdl_text
    assert "KEYOPT,202,4,111111" in r174_def.apdl_text
    assert "KEYOPT,201,4,2" in r174_rig.apdl_text
    assert "KEYOPT,202,4,111" in r174_rig.apdl_text
    assert "KEYOPT,202,2,1" in r174_def.apdl_text  # User-specified BC on pilot node
    assert "TSHAP,PILO" in r174_def.apdl_text

    # CONTA175: rigid=0, deformable=1, coupled=3
    r175_rig = generate_pilot_node_constraint_apdl(contact_elem="CONTA175", behavior="rigid")
    r175_def = generate_pilot_node_constraint_apdl(contact_elem="CONTA175", behavior="deformable")
    assert r175_rig.validation_valid is True
    assert r175_def.validation_valid is True
    assert "KEYOPT,201,4,0" in r175_rig.apdl_text
    assert "KEYOPT,201,4,1" in r175_def.apdl_text


def test_rbe3_and_knowledge_db_contact_notes(tmp_path: Path) -> None:
    """Verify Classic RBE3 generation and offline SQLite FTS5 RAG lookup for Contact/Pilot/RBE3."""
    rbe3_res = generate_rbe3_constraint_apdl(
        master_cm="CM_BEAM_TIP",
        slave_cm="CM_SHELL_RING",
        master_dofs="ALL",
        weight=1.0,
        output_inp_path=tmp_path / "rbe3.inp",
    )
    assert rbe3_res.validation_valid is True, rbe3_res.validation_summary
    assert "RBE3,_RBE3_MASTER,ALL,CM_SHELL_RING,1" in rbe3_res.apdl_text
    assert "*GET,_RBE3_MASTER,NODE,0,NUM,MIN" in rbe3_res.apdl_text

    # Copy knowledge DB into tmp_path to test seeding & RAG search without mutating during pytest
    if config.KNOWLEDGE_DB_PATH.exists():
        tmp_db = tmp_path / "kb_test.sqlite"
        shutil.copy2(config.KNOWLEDGE_DB_PATH, tmp_db)
        added = register_contact_notes_in_knowledge_db(tmp_db)
        assert added >= 0
        kb = AnsysKnowledgeBase(tmp_db)
        hits_pilot = kb.search("TSHAP PILO KEYOPT4", source="custom", limit=3)
        assert len(hits_pilot) >= 1
        hits_pinb = kb.search("PINB MPC beam-shell", source="custom", limit=3)
        assert len(hits_pinb) >= 1
