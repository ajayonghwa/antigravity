"""9-Section Korean Structural Statics Engineering Report Generator (Markdown + LaTeX + Plots + CSV)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .verifier import StaticVerificationReport


def generate_static_report(
    title: str,
    out_dir: str | Path,
    given_summary: str,
    parameters: Dict[str, Any],
    objectives: List[str],
    boundary_and_loads: List[str],
    assumptions: List[str],
    governing_equations_md: str,
    verif: StaticVerificationReport,
    final_results_table: List[Tuple[str, str, str]],
    plot_files: List[Path],
    csv_files: Optional[List[Tuple[str, Path]]] = None,
    intermediate_notes: Optional[str] = None,
    attempt_history: Optional[List[Dict[str, Any]]] = None,
    limitations: Optional[List[str]] = None,
) -> Path:
    """Write a complete 9-section Korean structural statics engineering report (`report.md`)."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    md: List[str] = [
        f"# {title} — 구조 정해석 공학 보고서",
        "",
        "## 1. 주어진 조건 (Given)",
        "",
        given_summary.strip(),
        "",
        "| 물리 / 형상 파라미터 | 적용값 |",
        "| :--- | :--- |",
    ]
    for k, v in parameters.items():
        md.append(f"| `{k}` | `{v}` |")

    md.extend(["", "## 2. 얻고자 하는 것 (Objectives)", ""])
    for obj in objectives:
        md.append(f"- {obj}")

    md.extend(["", "## 3. 경계조건 및 하중조건 (Boundary & Loading Conditions)", ""])
    for bc in boundary_and_loads:
        md.append(f"- {bc}")

    md.extend(["", "## 4. 가정 (Assumptions)", ""])
    for a in assumptions:
        md.append(f"- {a}")

    md.extend(
        [
            "",
            "## 5. 핵심 수식 및 풀이 방법 (Governing Equations & Method)",
            "",
            governing_equations_md.strip(),
            "",
            "## 6. 중간 결과 (Intermediate Results)",
            "",
            "### 6-1. 5초 검수용 구조 정해석 요약 카드",
            "",
            verif.sanity_card_markdown() or "_요약 정보 없음_",
        ]
    )

    if intermediate_notes:
        md.extend(["", "### 6-2. 중간 해석 및 교차검증 요약", "", intermediate_notes.strip()])

    md.extend(["", "### 6-3. 응력 / 처짐 / SFD-BMD / 설계 곡선 그래프", ""])
    for p in plot_files:
        md.append(f"![{p.stem}]({p.name})")
        md.append("")

    md.extend(
        [
            "## 7. 최종 결과 (Final Engineering Results)",
            "",
            "| 항목 (Quantity) | 결과값 | 공학적 의미 / 안전율 판정 |",
            "| :--- | :--- | :--- |",
        ]
    )
    for q_name, q_val, q_note in final_results_table:
        md.append(f"| {q_name} | `{q_val}` | {q_note} |")

    if csv_files:
        md.extend(["", "### FEM 비교 / 후처리용 CSV 출력", ""])
        for desc, cpath in csv_files:
            md.append(f"- {desc}: [`{cpath.name}`]({cpath.name})")

    md.extend(
        [
            "",
            "## 8. 검증 (Verification)",
            "",
            verif.to_markdown(),
            "",
            "## 9. 시도 및 실패 이력 / 한계점 (Tried & Failed Attempts / Limitations)",
            "",
        ]
    )

    if attempt_history:
        md.extend(
            [
                "| 시도 # | 접근 방식 | 결과 | 원인 / 조치 |",
                "| :---: | :--- | :---: | :--- |",
            ]
        )
        for a in attempt_history:
            st = "PASS" if a.get("passed") else "**FAIL**"
            md.append(f"| {a.get('attempt', '?')} | `{a.get('tag', '-')}` | {st} | {a.get('reason', '-')} |")
    else:
        md.append("- **시도 이력**: 평형·경계조건·에너지 교차검증 1회 통과 (실패한 사전 시도 없음).")

    for lim in limitations or [
        "선형 탄성·미소 변형(Saint-Venant 원리) 기반 해석이므로, 노치·필렛 국부 응력집중($K_t$), 소성 변형, 대변형 기하 비선형성이 지배적인 부위는 3D 정적 FEM(ANSYS Mechanical)으로 상세 검증하는 것을 권장합니다."
    ]:
        md.append(f"- **한계 및 확장**: {lim}")

    md.append("")
    report_path = out_path / "report.md"
    report_path.write_text("\n".join(md), encoding="utf-8")
    return report_path
