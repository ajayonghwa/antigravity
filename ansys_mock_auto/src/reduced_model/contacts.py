"""ANSYS APDL Bonded Contact (6 Pairs), Pilot Node (TSHAP,PILO), and RBE3 Generator.

Generates syntax-validated, Korean-commented APDL snippets via ``MockMAPDL`` /
PyMAPDL for modal & structural reduced models using geometry-based Named
Components (``CM``) — zero hardcoded topology IDs.

Verified against official ANSYS Mechanical APDL Element Reference:
- ``CONTA174`` (3D surface-to-surface), ``CONTA175`` (node-to-surface),
  ``CONTA177`` (3D line-to-surface), ``TARGE170`` (3D target / pilot node)
- Surface-based constraint (with ``TARGE170`` ``TSHAP,PILO`` + ``KEYOPT(2)=2`` MPC):
  * ``CONTA174``: ``KEYOPT(4)=1`` Force-Distributed (Deformable/RBE3),
    ``KEYOPT(4)=2`` Rigid Surface (CERIG), ``KEYOPT(4)=3`` Coupled (CP)
  * ``CONTA175``/``177``: ``KEYOPT(4)=0`` Rigid Surface,
    ``KEYOPT(4)=1`` Force-Distributed (Deformable/RBE3), ``KEYOPT(4)=3`` Coupled
- ``TARGE170`` Pilot Node:
  * ``KEYOPT(2)=1`` User-specified boundary conditions on pilot node
  * ``KEYOPT(4)`` 6-digit DOF mask ``ROTZ,ROTY,ROTX,UZ,UY,UX`` (e.g. ``111111`` or ``111``)
- Real constant ``R, rid, , , FKN, FTOLN, ICONT, PINB``:
  * Negative ``PINB`` (e.g. ``-15.0``) specifies an absolute pinball radius in ``mm``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Sequence

import config
from src.knowledge.search import AnsysKnowledgeBase
from src.mock_ansys.factory import create_mapdl
from src.mock_ansys.mock_mapdl import MockMAPDL, select_nodes_by_bbox
from src.mock_ansys.validation import ValidationReport

PairType = Literal[
    "beam_beam",
    "beam_shell",
    "beam_solid",
    "shell_shell",
    "shell_solid",
    "solid_solid",
]
FormulationType = Literal["mpc", "augmented_lagrange", "penalty"]
PilotBehavior = Literal["deformable", "rigid", "coupled"]

VALID_PAIR_TYPES: tuple[str, ...] = (
    "beam_beam",
    "beam_shell",
    "beam_solid",
    "shell_shell",
    "shell_solid",
    "solid_solid",
)

# Default recommended element pairs per combination
PAIR_ELEMENT_DEFAULTS: dict[str, dict[str, str]] = {
    "beam_beam": {
        "contact_elem": "CONTA177",
        "target_elem": "TARGE170",
        "summary": "빔-빔 접합 (선-선 CONTA177 또는 점-선 CONTA175 + TARGE170, 6-DOF MPC)",
    },
    "beam_shell": {
        "contact_elem": "CONTA175",
        "target_elem": "TARGE170",
        "summary": "빔-쉘 접합 (빔 끝단/노드 CONTA175 또는 빔 선 CONTA177 <-> 쉘 면 TARGE170; Pilot Deformable 권장)",
    },
    "beam_solid": {
        "contact_elem": "CONTA175",
        "target_elem": "TARGE170",
        "summary": "빔-솔리드 접합 (6-DOF 빔 회전을 3-DOF 솔리드 면으로 전달 -> MPC KEYOPT(2)=2 필수)",
    },
    "shell_shell": {
        "contact_elem": "CONTA174",
        "target_elem": "TARGE170",
        "summary": "쉘-쉘 접합 (면/엣지 CONTA174 <-> 쉘 면 TARGE170, 쉘 두께 KEYOPT(11)=1 선택)",
    },
    "shell_solid": {
        "contact_elem": "CONTA174",
        "target_elem": "TARGE170",
        "summary": "쉘-솔리드 접합 (쉘 6-DOF -> 솔리드 3-DOF 회전 전달을 위해 MPC KEYOPT(2)=2 필수)",
    },
    "solid_solid": {
        "contact_elem": "CONTA174",
        "target_elem": "TARGE170",
        "summary": "솔리드-솔리드 접합 (면-면 CONTA174 <-> TARGE170, 모드해석 MPC + Bonded Always 안정)",
    },
}


@dataclass(frozen=True)
class ContactSnippetResult:
    """Validated APDL snippet bundle produced by the contact / pilot / RBE3 builders."""

    kind: str
    apdl_text: str
    validation_valid: bool
    validation_summary: str
    saved_path: Path | None = None


def _encode_targe170_dof_mask(active_dofs: Sequence[str]) -> int:
    """Encode DOF names into ANSYS ``TARGE170 KEYOPT(4)`` mask ``ROTZ,ROTY,ROTX,UZ,UY,UX``."""
    dof_set = {d.strip().upper() for d in active_dofs}
    if "ALL" in dof_set:
        return 111111
    order = ("ROTZ", "ROTY", "ROTX", "UZ", "UY", "UX")
    bits = "".join("1" if d in dof_set else "0" for d in order)
    val = int(bits)
    if val == 0:
        raise ValueError(f"No valid DOFs provided for TARGE170 KEYOPT(4): {active_dofs!r}")
    return val


def _seed_dummy_components_for_mock(
    mapdl: MockMAPDL,
    components: Sequence[str],
    pilot_xyz: tuple[float, float, float] | None = None,
) -> None:
    """Seed minimal geometry nodes in MockMAPDL so CMSEL/ESURF/RBE3 validation runs cleanly."""
    if mapdl.nodes:
        return
    base_nodes = {
        1: (0.0, 0.0, 0.0),
        2: (10.0, 0.0, 0.0),
        3: (10.0, 10.0, 0.0),
        4: (0.0, 10.0, 0.0),
    }
    if pilot_xyz is not None:
        base_nodes[9001] = pilot_xyz
    mapdl.load_nodes(base_nodes)
    for cname in components:
        if cname.upper() not in mapdl.components:
            mapdl._components[cname.upper()] = ("NODE", {1, 2, 3, 4})  # noqa: SLF001


def _finalize_snippet(
    mapdl: MockMAPDL,
    kind: str,
    output_inp_path: Path | str | None,
) -> ContactSnippetResult:
    report: ValidationReport = mapdl.validate()
    apdl_text = "\n".join(mapdl.command_log) + "\n"
    saved: Path | None = None
    if output_inp_path is not None:
        saved = mapdl.export_apdl_script(output_inp_path)
    return ContactSnippetResult(
        kind=kind,
        apdl_text=apdl_text,
        validation_valid=report.is_valid,
        validation_summary=report.summary(),
        saved_path=saved,
    )


def generate_bonded_contact_pair_apdl(
    pair_type: PairType,
    *,
    contact_cm: str = "CM_CONT_NODES",
    target_cm: str = "CM_TARG_NODES",
    formulation: FormulationType = "mpc",
    contact_elem: Literal["CONTA174", "CONTA175", "CONTA177"] | None = None,
    pinball_mm: float = 15.0,
    include_shell_thickness: bool = False,
    fkn: float = 1.0,
    contact_et_id: int = 101,
    target_et_id: int = 102,
    real_id: int = 101,
    mat_id: int = 101,
    output_inp_path: Path | str | None = None,
) -> ContactSnippetResult:
    """Generate a validated, commented APDL Bonded Contact pair for any of the 6 combinations."""
    if pair_type not in VALID_PAIR_TYPES:
        raise ValueError(f"Unsupported pair_type {pair_type!r}; expected one of {VALID_PAIR_TYPES}.")
    if pinball_mm <= 0.0:
        raise ValueError("pinball_mm must be > 0 (written as negative absolute mm to APDL PINB).")

    meta = PAIR_ELEMENT_DEFAULTS[pair_type]
    c_elem = contact_elem or meta["contact_elem"]
    t_elem = meta["target_elem"]

    form_map = {
        "augmented_lagrange": (0, "Augmented Lagrange (FKN 접촉강성 의존 -> 모드해석 민감)"),
        "penalty": (1, "Pure Penalty (FKN 접촉강성 의존 -> 모드해석 민감)"),
        "mpc": (2, "MPC 구속방정식 (FKN 무관 -> 모드해석 Bonded 권장!)"),
    }
    kopt2_val, kopt2_desc = form_map[formulation]

    mapdl = create_mapdl(use_mock=True)
    assert isinstance(mapdl, MockMAPDL)
    _seed_dummy_components_for_mock(mapdl, [contact_cm, target_cm])

    mapdl.prep7()
    mapdl.run(f"! ==========================================================================")
    mapdl.run(f"! Bonded Contact Pair [{pair_type.upper()}] : {meta['summary']}")
    mapdl.run(f"! Units: {config.UNIT_SYSTEM} | Contact CM={contact_cm}, Target CM={target_cm}")
    mapdl.run(f"! ==========================================================================")

    mapdl.et(contact_et_id, c_elem)
    mapdl.et(target_et_id, t_elem)

    # Core Contact KEYOPTs with clear Korean explanations
    mapdl.run(f"! KEYOPT(2)={kopt2_val}: {kopt2_desc}")
    mapdl.keyopt(contact_et_id, 2, kopt2_val)

    mapdl.run("! KEYOPT(12)=5: Bonded (Always) - 모드해석 중 초기 미세 갭에서도 항상 접합 유지")
    mapdl.keyopt(contact_et_id, 12, 5)

    mapdl.run("! KEYOPT(5)=0: 초기 갭 자동 닫기 없음 (초기 갭 조정 필요 시 1 또는 3 사용)")
    mapdl.keyopt(contact_et_id, 5, 0)

    mapdl.run("! KEYOPT(9)=1: 초기 침투/갭 무시 (모드해석 초기 응력 방지)")
    mapdl.keyopt(contact_et_id, 9, 1)

    if pair_type in {"beam_shell", "shell_shell", "shell_solid"}:
        k11 = 1 if include_shell_thickness else 0
        k11_desc = "쉘 두께 오프셋 포함" if k11 == 1 else "쉘 두께 무시 (중립면 기준)"
        mapdl.run(f"! KEYOPT(11)={k11}: {k11_desc}")
        mapdl.keyopt(contact_et_id, 11, k11)

    if formulation == "mpc" and c_elem in {"CONTA174", "CONTA175", "CONTA177"}:
        mapdl.run("! 참고: 일반 Pair MPC에서 Contact 탐지 위치 기본값 사용 (Pilot Constraint 아님)")

    # Real constant: R, rid, R1, R2, FKN, FTOLN, ICONT, PINB (negative PINB = absolute mm!)
    pinb_abs = -abs(float(pinball_mm))
    mapdl.run(
        f"! R 레코드 6번 필드 PINB={pinb_abs:g} (음수 = 절대 반경 {pinball_mm:g} mm; 너무 크면 주변 노드 과구속 -> 주파수 상승!)"
    )
    if formulation == "mpc":
        mapdl.r(real_id, "", "", "", "", "", pinb_abs)
    else:
        mapdl.run(f"! Penalty/AL 모드 FKN={fkn:g} (모드해석 주파수 민감도 확인 필수)")
        mapdl.r(real_id, "", "", float(fkn), 0.1, "", pinb_abs)

    # Generate Target elements on target_cm
    mapdl.run(f"! 1) Target 요소 ({t_elem}) 생성: Named Component '{target_cm}'")
    mapdl.cmsel("S", target_cm)
    mapdl.type(target_et_id)
    mapdl.real(real_id)
    mapdl.mat(mat_id)
    mapdl.esurf()
    mapdl.allsel()

    # Generate Contact elements on contact_cm
    mapdl.run(f"! 2) Contact 요소 ({c_elem}) 생성: Named Component '{contact_cm}'")
    mapdl.cmsel("S", contact_cm)
    mapdl.type(contact_et_id)
    mapdl.real(real_id)
    mapdl.mat(mat_id)
    mapdl.esurf()
    mapdl.allsel()

    return _finalize_snippet(mapdl, f"contact_pair:{pair_type}", output_inp_path)


def generate_pilot_node_constraint_apdl(
    *,
    contact_cm: str = "CM_SHELL_OR_SOLID_FACE",
    pilot_xyz_mm: tuple[float, float, float] = (0.0, 0.0, 0.0),
    pilot_cm: str = "CM_PILOT_NODE",
    behavior: PilotBehavior = "deformable",
    contact_elem: Literal["CONTA174", "CONTA175", "CONTA177"] = "CONTA174",
    active_dofs: Sequence[str] = ("UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"),
    create_pilot_node: bool = True,
    contact_et_id: int = 201,
    target_et_id: int = 202,
    real_id: int = 201,
    mat_id: int = 201,
    output_inp_path: Path | str | None = None,
) -> ContactSnippetResult:
    """Generate Workbench-style Surface-Based Constraint with Pilot Node (TARGE170 + TSHAP,PILO).

    Accurately handles the official ANSYS ``KEYOPT(4)`` numbering difference between
    ``CONTA174`` (1=Deformable/Force-Distributed, 2=Rigid, 3=Coupled) and
    ``CONTA175``/``CONTA177`` (0=Rigid, 1=Deformable/Force-Distributed, 3=Coupled).
    """
    if contact_elem == "CONTA174":
        kopt4_map: dict[PilotBehavior, tuple[int, str]] = {
            "deformable": (1, "Force-Distributed (RBE3 성격 - 쉘/솔리드 면 변형 허용, 모드해석 권장!)"),
            "rigid": (2, "Rigid Surface (CERIG/RBE2 성격 - 접촉면 강체화 -> 고유진동수 상승 주의!)"),
            "coupled": (3, "Coupled Constraint (CP 성격 - 동일 DOF 커플링)"),
        }
    else:
        kopt4_map = {
            "rigid": (0, "Rigid Surface (CERIG/RBE2 성격 - 접촉면 강체화 -> 고유진동수 상승 주의!)"),
            "deformable": (1, "Force-Distributed (RBE3 성격 - 쉘/솔리드 면 변형 허용, 모드해석 권장!)"),
            "coupled": (3, "Coupled Constraint (CP 성격 - 동일 DOF 커플링)"),
        }

    kopt4_c, kopt4_desc = kopt4_map[behavior]
    dof_mask = _encode_targe170_dof_mask(active_dofs)

    mapdl = create_mapdl(use_mock=True)
    assert isinstance(mapdl, MockMAPDL)
    _seed_dummy_components_for_mock(mapdl, [contact_cm, pilot_cm], pilot_xyz=pilot_xyz_mm)

    px, py, pz = (float(pilot_xyz_mm[0]), float(pilot_xyz_mm[1]), float(pilot_xyz_mm[2]))

    mapdl.prep7()
    mapdl.run("! ==========================================================================")
    mapdl.run(f"! Pilot Node Surface-Based Constraint ({contact_elem} + TARGE170 TSHAP,PILO)")
    mapdl.run(f"! Behavior: {behavior.upper()} | Contact CM={contact_cm} <-> Pilot CM={pilot_cm}")
    mapdl.run("! 팁: 빔 끝단 노드와 Pilot Node를 일치시키거나 CP/MPC184로 연결해 빔-쉘/빔-솔리드 결합!")
    mapdl.run("! ==========================================================================")

    mapdl.et(contact_et_id, contact_elem)
    mapdl.et(target_et_id, "TARGE170")

    mapdl.run("! Contact KEYOPT(2)=2: MPC 알고리즘 (Surface-Based Constraint 필수)")
    mapdl.keyopt(contact_et_id, 2, 2)
    mapdl.run(f"! Contact ({contact_elem}) KEYOPT(4)={kopt4_c}: {kopt4_desc}")
    mapdl.keyopt(contact_et_id, 4, kopt4_c)
    mapdl.run("! Contact KEYOPT(12)=5: Bonded (Always)")
    mapdl.keyopt(contact_et_id, 12, 5)

    mapdl.run("! TARGE170 KEYOPT(2)=1: Pilot Node 경계조건/연결을 사용자가 직접 제어 (자동 구속 방지!)")
    mapdl.keyopt(target_et_id, 2, 1)
    mapdl.run(f"! TARGE170 KEYOPT(4)={dof_mask}: 활성 DOF 마스크 (ROTZ,ROTY,ROTX,UZ,UY,UX 순서)")
    mapdl.keyopt(target_et_id, 4, dof_mask)

    mapdl.r(real_id)

    # 1) Create or geometrically select Pilot Node & attach TARGE170 (TSHAP,PILO)
    if create_pilot_node:
        mapdl.run(f"! 1) Pilot Node 생성 및 기하학적 선택 (좌표: {px:g}, {py:g}, {pz:g} mm)")
        pilot_nid = mapdl.n("", round(px, 6), round(py, 6), round(pz, 6))
        select_nodes_by_bbox(
            mapdl,
            px,
            px,
            py,
            py,
            pz,
            pz,
            component_name=pilot_cm,
            tol=max(config.GEOM_TOL, 1e-3),
        )
        mapdl.type(target_et_id)
        mapdl.real(real_id)
        mapdl.mat(mat_id)
        mapdl.tshap("PILO")
        mapdl.e(pilot_nid)
        mapdl.tshap("LINE")  # Restore default shape state cleanly
        mapdl.allsel()
    else:
        mapdl.run(f"! 1) 기존 Named Component '{pilot_cm}'의 단일 노드에 TARGE170 (TSHAP,PILO) 생성")
        mapdl.cmsel("S", pilot_cm)
        mapdl.type(target_et_id)
        mapdl.real(real_id)
        mapdl.mat(mat_id)
        mapdl.tshap("PILO")
        mapdl.run("*GET,_PILOT_NID,NODE,0,NUM,MIN")
        mapdl.run("E,_PILOT_NID")
        mapdl.tshap("LINE")
        mapdl.allsel()

    # 2) Wrap contact elements over shell/solid target surface component
    mapdl.run(f"! 2) 쉘/솔리드 접촉 영역 '{contact_cm}' 위에 {contact_elem} 생성")
    mapdl.cmsel("S", contact_cm)
    mapdl.type(contact_et_id)
    mapdl.real(real_id)
    mapdl.mat(mat_id)
    mapdl.esurf()
    mapdl.allsel()

    return _finalize_snippet(mapdl, f"pilot_surface:{behavior}:{contact_elem}", output_inp_path)


def generate_rbe3_constraint_apdl(
    *,
    master_cm: str = "CM_BEAM_END_NODE",
    slave_cm: str = "CM_SHELL_RING_NODES",
    master_dofs: str = "ALL",
    weight: float = 1.0,
    output_inp_path: Path | str | None = None,
) -> ContactSnippetResult:
    """Generate a validated Classic APDL ``RBE3`` multi-node interpolation constraint block.

    Uses geometry-based Named Components (zero hardcoded node IDs) by retrieving the
    master node ID via ``*GET`` from ``master_cm`` and passing ``slave_cm`` to ``RBE3``.
    """
    mapdl = create_mapdl(use_mock=True)
    assert isinstance(mapdl, MockMAPDL)
    _seed_dummy_components_for_mock(mapdl, [master_cm, slave_cm])

    mapdl.prep7()
    mapdl.run("! ==========================================================================")
    mapdl.run(f"! Classic RBE3 Constraint: Master CM='{master_cm}' <-> Slave CM='{slave_cm}'")
    mapdl.run("! 원리: Master 노드의 운동을 Slave 노드들의 가중 평균으로 보간 (Slave 면을 강체화하지 않음!)")
    mapdl.run("! 주의: Master 노드에 직접 D 구속을 걸면 과구속 경고 발생 가능 -> Slave 쪽 또는 자유단에 사용")
    mapdl.run("! ==========================================================================")
    mapdl.cmsel("S", master_cm)
    mapdl.run("*GET,_RBE3_MASTER,NODE,0,NUM,MIN")
    mapdl.allsel()
    mapdl.cmsel("S", slave_cm)
    mapdl.run(f"RBE3,_RBE3_MASTER,{master_dofs.strip().upper()},{slave_cm},{float(weight):g}")
    mapdl.allsel()

    return _finalize_snippet(mapdl, "rbe3", output_inp_path)


def register_contact_notes_in_knowledge_db(db_path: Path | str | None = None) -> int:
    """Persist verified 6-pair Contact, Pilot Node, and RBE3 notes into SQLite FTS5 DB."""
    kb = AnsysKnowledgeBase(db_path)

    notes = [
        (
            "contact_modal_guide",
            "ANSYS Modal Bonded Contact KEYOPT(2)/(4)/(12) & PINB Rules",
            (
                "모드해석(ANTYPE,MODAL) Bonded Contact 핵심 규칙:\n"
                "1) KEYOPT(2)=2 (MPC) 권장: Penalty(0/1)는 FKN 접촉강성에 따라 고유진동수가 크게 흔들림.\n"
                "2) KEYOPT(12)=5 (Bonded Always) 필수: 초기 미세 갭에서도 접합 유지.\n"
                "3) Real constant 6번 필드 PINB는 음수 입력 시 절대 반경(mm). 예: R,101,,,,, -15.0 (15mm). "
                "PINB가 너무 크면 주변 노드가 과도하게 묶여 고유진동수가 비정상적으로 상승함.\n"
                "4) 6종 조합 권장 요소: beam-beam(CONTA177/175+TARGE170), beam-shell(CONTA175/177+TARGE170, KEYOPT(11)=1 쉘두께 선택), "
                "beam-solid(CONTA175+TARGE170 MPC), shell-shell(CONTA174+TARGE170), shell-solid(CONTA174+TARGE170 MPC), solid-solid(CONTA174+TARGE170 MPC)."
            ),
            "contact,modal,CONTA174,CONTA175,CONTA177,TARGE170,KEYOPT,PINB,MPC,beam-shell",
        ),
        (
            "contact_modal_guide",
            "ANSYS Pilot Node (TSHAP,PILO) KEYOPT(4) Rigid vs Deformable & RBE3",
            (
                "Workbench Remote Point / Pilot Node (TARGE170 + TSHAP,PILO + KEYOPT(2)=2 MPC) 정확한 KEYOPT(4) 규격:\n"
                "- CONTA174 (면 접촉): KEYOPT(4)=1 Force-Distributed(Deformable, RBE3 성격 -> 쉘 변형 허용, 모드해석 권장), "
                "KEYOPT(4)=2 Rigid Surface(CERIG 성격 -> 쉘 국부 강체화로 고유진동수 상승!), KEYOPT(4)=3 Coupled(CP 성격).\n"
                "- CONTA175 / CONTA177 (점/선 접촉): KEYOPT(4)=0 Rigid Surface, KEYOPT(4)=1 Force-Distributed(Deformable), KEYOPT(4)=3 Coupled.\n"
                "- TARGE170: KEYOPT(2)=1 (사용자 BC/빔 연결 제어, 자동 구속 방지), KEYOPT(4)=111111 (6-DOF 마스크: ROTZ,ROTY,ROTX,UZ,UY,UX; 병진만이면 111).\n"
                "- Classic RBE3: RBE3, master_nid, ALL, slave_cm, weight (Slave 면을 강체화하지 않으므로 쉘-빔 연결에 유용; Master 노드 중복 구속 주의).\n"
                "- CLI 생성기: python scripts/run_contact_builder.py --help"
            ),
            "pilot,TSHAP,PILO,RBE3,CONTA174,CONTA175,TARGE170,KEYOPT4,deformable,rigid,beam-shell",
        ),
    ]

    added = 0
    for cat, title, content, tags in notes:
        # Avoid duplicate insertion if already seeded with same title
        existing = kb.search(title, source="custom", limit=3)
        if any(h.symbol == title for h in existing):
            continue
        kb.add_custom_note(category=cat, title=title, content=content, tags=tags)
        added += 1
    return added
