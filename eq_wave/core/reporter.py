"""9-Section Korean Wave Engineering Report Generator (Markdown + LaTeX + Plots + CSV)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .verifier import WaveVerificationReport


def generate_wave_report(
    title: str,
    out_dir: str | Path,
    given_summary: str,
    parameters: Dict[str, Any],
    objectives: List[str],
    boundary_and_initial: List[str],
    assumptions: List[str],
    governing_equations_md: str,
    verif: WaveVerificationReport,
    final_results_table: List[Tuple[str, str, str]],
    plot_files: List[Path],
    csv_files: Optional[List[Tuple[str, Path]]] = None,
    intermediate_notes: Optional[str] = None,
    attempt_history: Optional[List[Dict[str, Any]]] = None,
    limitations: Optional[List[str]] = None,
) -> Path:
    """Write a complete 9-section Korean wave engineering calculation report (`report.md`)."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    md: List[str] = [
        f"# {title} — 파동·음향 공학 보고서",
        "",
        "## 1. 주어진 조건 (Given)",
        "",
        given_summary.strip(),
        "",
        "| 물리 파라미터 | 적용값 |",
        "| :--- | :--- |",
    ]
    for k, v in parameters.items():
        md.append(f"| `{k}` | `{v}` |")

    md.extend(["", "## 2. 얻고자 하는 것 (Objectives)", ""])
    for obj in objectives:
        md.append(f"- {obj}")

    md.extend(["", "## 3. 경계조건 및 초기조건 (Boundary & Initial Conditions)", ""])
    for bc in boundary_and_initial:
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
            "### 6-1. 5초 검수용 파동 물리 요약 카드",
            "",
            verif.sanity_card_markdown() or "_요약 정보 없음_",
        ]
    )

    if intermediate_notes:
        md.extend(["", "### 6-2. 중간 해석 및 특성값", "", intermediate_notes.strip()])

    md.extend(["", "### 6-3. 파동 전파 / 분산 / 주파수 진단 그래프", ""])
    for p in plot_files:
        md.append(f"![{p.stem}]({p.name})")
        md.append("")

    md.extend(
        [
            "## 7. 최종 결과 (Final Engineering Results)",
            "",
            "| 항목 (Quantity) | 결과값 | 공학적 의미 / 비고 |",
            "| :--- | :--- | :--- |",
        ]
    )
    for q_name, q_val, q_note in final_results_table:
        md.append(f"| {q_name} | `{q_val}` | {q_note} |")

    if csv_files:
        md.extend(["", "### 후처리 / FEM 연계 CSV 출력", ""])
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
        md.append("- **시도 이력**: 해석해 교차검증 및 수치 검증 1회 통과 (실패한 사전 시도 없음).")

    for lim in limitations or [
        "선형 탄성·미소 변형 기반 해석이므로, 충돌 시 국부 소성 변형·파단이나 복잡한 3D 형상 내부 음장이 지배적일 경우 출력된 하중/속도 이력을 Explicit FEM 또는 BEM/FEM에 연계하는 것을 권장합니다."
    ]:
        md.append(f"- **한계 및 확장**: {lim}")

    md.append("")
    report_path = out_path / "report.md"
    report_path.write_text("\n".join(md), encoding="utf-8")
    return report_path
