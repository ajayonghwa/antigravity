"""Automatic 9-Section Korean Engineering Report (Markdown + LaTeX + Plots + FEM CSV) generator."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import sympy as sp

from .model import DynamicsModel
from .simulator import SimulationResult
from .verifier import VerificationReport


def _save_standard_plots(
    model: DynamicsModel, sim: SimulationResult, out_dir: Path
) -> List[Path]:
    """Save standard multi-panel diagnostic plots: states, energies, reactions, constraints."""
    saved: List[Path] = []

    # 1. Generalized coordinates, speeds, and accelerations
    fig, axes = plt.subplots(3, 1, figsize=(10, 9), sharex=True)
    for i, name in enumerate(sim.q_names):
        axes[0].plot(sim.t, sim.q[:, i], label=name)
    axes[0].set_ylabel("Coordinates q")
    axes[0].set_title(f"{model.name} — Generalized States & Accelerations")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend(loc="best", ncol=min(4, max(1, len(sim.q_names))))

    for i, name in enumerate(sim.u_names):
        axes[1].plot(sim.t, sim.u[:, i], label=name)
    axes[1].set_ylabel("Speeds u")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend(loc="best", ncol=min(4, max(1, len(sim.u_names))))

    for i, name in enumerate(sim.u_names):
        axes[2].plot(sim.t, sim.u_dot[:, i], label=f"d({name})/dt")
    axes[2].set_ylabel("Accelerations u_dot")
    axes[2].set_xlabel("Time [s]")
    axes[2].grid(True, alpha=0.3)
    axes[2].legend(loc="best", ncol=min(4, max(1, len(sim.u_names))))

    fig.tight_layout()
    p_states = out_dir / "states_and_accel.png"
    fig.savefig(p_states, dpi=150)
    plt.close(fig)
    saved.append(p_states)

    # 2. Energy & constraint residuals
    has_energy = sim.total_energy is not None
    has_cons = (sim.holonomic_residuals is not None) or (sim.nonholonomic_residuals is not None)
    if has_energy or has_cons:
        n_rows = int(has_energy) + int(has_cons)
        fig, axes_e = plt.subplots(n_rows, 1, figsize=(10, 3.6 * n_rows), sharex=True)
        if n_rows == 1:
            axes_e = [axes_e]
        row = 0
        if has_energy:
            ax = axes_e[row]
            if sim.kinetic_energy is not None:
                ax.plot(sim.t, sim.kinetic_energy, label="Kinetic T")
            if sim.potential_energy is not None:
                ax.plot(sim.t, sim.potential_energy, label="Potential V")
            ax.plot(sim.t, sim.total_energy, "--", linewidth=2, label="Total E = T + V")
            ax.set_ylabel("Energy [J]")
            ax.set_title(f"{model.name} — Mechanical Energy")
            ax.grid(True, alpha=0.3)
            ax.legend(loc="best")
            row += 1
        if has_cons:
            ax = axes_e[row]
            if sim.holonomic_residuals is not None:
                for j in range(sim.holonomic_residuals.shape[1]):
                    ax.plot(sim.t, np.abs(sim.holonomic_residuals[:, j]) + 1e-16, label=f"|h_{j}|")
            if sim.nonholonomic_residuals is not None:
                for j in range(sim.nonholonomic_residuals.shape[1]):
                    ax.plot(sim.t, np.abs(sim.nonholonomic_residuals[:, j]) + 1e-16, label=f"|nh_{j}|")
            ax.set_yscale("log")
            ax.set_ylabel("Constraint |residual|")
            ax.set_xlabel("Time [s]")
            ax.set_title("Constraint Satisfaction (log scale)")
            ax.grid(True, alpha=0.3)
            ax.legend(loc="best")
        fig.tight_layout()
        p_eng = out_dir / "energy_and_constraints.png"
        fig.savefig(p_eng, dpi=150)
        plt.close(fig)
        saved.append(p_eng)

    # 3. Reaction forces
    if sim.reactions:
        fig, ax = plt.subplots(figsize=(10, 4.5))
        for r_name, r_vals in sim.reactions.items():
            ax.plot(sim.t, r_vals, label=r_name)
        ax.set_title(f"{model.name} — Reaction / Constraint Forces")
        ax.set_xlabel("Time [s]")
        ax.set_ylabel("Force [N] / Torque [N·m]")
        ax.grid(True, alpha=0.3)
        ax.legend(loc="best", ncol=min(4, len(sim.reactions)))
        fig.tight_layout()
        p_react = out_dir / "reactions.png"
        fig.savefig(p_react, dpi=150)
        plt.close(fig)
        saved.append(p_react)

    return saved


def _format_symbolic_eoms(model: DynamicsModel) -> str:
    """Format concise LaTeX equations of motion (T, V, M, F) for the report."""
    lines: List[str] = []
    if model.kinetic_energy is not None:
        t_latex = sp.latex(model.kinetic_energy)
        if len(t_latex) <= 600:
            lines.append("**운동에너지 ($T$):**\n")
            lines.append(f"$$\nT = {t_latex}\n$$\n")
    if model.potential_energy is not None:
        v_latex = sp.latex(model.potential_energy)
        if len(v_latex) <= 600:
            lines.append("**위치에너지 ($V$):**\n")
            lines.append(f"$$\nV = {v_latex}\n$$\n")

    M_dyn, F_dyn = model.get_dynamic_matrices()
    if model.method == "kane" and model.auxiliary_symbols:
        zero_r = {sym: 0 for sym in model.auxiliary_symbols}
        M_dyn = M_dyn.xreplace(zero_r)
        F_dyn = F_dyn.xreplace(zero_r)

    m_latex = sp.latex(M_dyn)
    f_latex = sp.latex(F_dyn)
    if M_dyn.rows <= 6 and len(m_latex) + len(f_latex) <= 3500:
        lines.append("표준 운동방정식 $M(q)\\dot{u} = F(q, u, t)$:\n")
        lines.append("```latex")
        lines.append("M = " + m_latex)
        lines.append("F = " + f_latex)
        lines.append("```")
    else:
        lines.append(
            f"- 지배방정식 행렬 차원: $M \\in \\mathbb{{R}}^{{{M_dyn.rows} \\times {M_dyn.cols}}}$ "
            "(수식 길이가 길어 전체 기호 전개는 생략하고, SymPy CSE 컴파일 후 수치 해석에 직접 사용함)."
        )
    return "\n".join(lines)


def _infer_assumptions(model: DynamicsModel, extra_assumptions: Optional[List[str]] = None) -> List[str]:
    """Build a clear, physically accurate list of modeling assumptions."""
    assumptions: List[str] = [
        "구성 부재는 강체(Rigid Body) 또는 집중 질량(Lumped Parameter)으로 이상화함 (연속체 국부 탄성 변형 미포함).",
        "조인트 및 구속면의 유격(백래시/틈새)과 변형은 별도 탄성 요소로 명시하지 않는 한 이상적·무일(workless) 구속으로 가정함.",
    ]
    if model.is_conservative:
        assumptions.append("보존계 가정: 내부 감쇠·마찰 및 외부 구동 에너지 유입이 없어 총 기계적 에너지 $E = T + V$가 보존됨.")
    elif not model.has_external_forcing:
        assumptions.append("수동 소산계 가정: 외부 구동력 없이 점성 감쇠 또는 마찰에 의해 에너지가 단조 감소($dE/dt \\le 0$)함.")
    else:
        assumptions.append("구동/외력 비보존계 가정: 외부 토크·힘 및 감쇠/마찰이 함께 작용하며 일-에너지 정리($\\Delta E = \\int P_{nc}\\,dt$)를 만족함.")

    if model.holonomic_constraints:
        if model.baumgarte_alpha > 0.0 or model.baumgarte_beta > 0.0:
            assumptions.append(
                f"폐루프/기구학 홀로노믹 구속의 장기 적분 표류(drift)를 억제하기 위해 Baumgarte 안정화($\\alpha={model.baumgarte_alpha:g}, \\beta={model.baumgarte_beta:g}$)를 적용함."
            )
    if model.nonholonomic_constraints and not model.holonomic_constraints:
        assumptions.append("구름 접촉 등 속도 구속은 미끄러짐 없는(no-slip) 비홀로노믹 조건으로 가정함 (반력비 $|F_f|/N_c$로 사후 검토).")

    if extra_assumptions:
        assumptions.extend(extra_assumptions)
    return assumptions


def generate_report(
    model: DynamicsModel,
    sim: SimulationResult,
    verif: VerificationReport,
    out_dir: str | Path,
    modal_info: Optional[Dict[str, Any]] = None,
    problem_statement: Optional[str] = None,
    objectives: Optional[List[str]] = None,
    assumptions: Optional[List[str]] = None,
    attempt_history: Optional[List[Dict[str, Any]]] = None,
    llm_plan_notes: Optional[str] = None,
) -> Path:
    """Generate plots, FEM CSV, and a structured 9-section Korean engineering report in `out_dir`."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    plot_paths = _save_standard_plots(model, sim, out_path)
    if model.custom_plotter is not None:
        extra = model.custom_plotter(model, sim, out_path)
        for p in extra:
            plot_paths.append(Path(p))

    # Export time-history CSV (states, accelerations, reactions, observables) for FEM / post-processing
    csv_cols: List[str] = ["t"]
    csv_data: List[np.ndarray] = [sim.t]
    for i, name in enumerate(sim.q_names):
        csv_cols.append(f"q_{name}")
        csv_data.append(sim.q[:, i])
    for i, name in enumerate(sim.u_names):
        csv_cols.append(f"u_{name}")
        csv_data.append(sim.u[:, i])
    for i, name in enumerate(sim.u_names):
        csv_cols.append(f"udot_{name}")
        csv_data.append(sim.u_dot[:, i])
    for r_name, r_vals in sim.reactions.items():
        csv_cols.append(f"R_{r_name}")
        csv_data.append(r_vals)
    for o_name, o_vals in sim.observables.items():
        csv_cols.append(f"obs_{o_name}")
        csv_data.append(o_vals)
    csv_path = out_path / "reactions_and_motion.csv"
    np.savetxt(
        csv_path,
        np.column_stack(csv_data),
        delimiter=",",
        header=",".join(csv_cols),
        comments="",
    )

    # Auto-derive objectives list if not explicitly provided
    obj_list = list(objectives) if objectives else [
        f"일반화 좌표(`{', '.join(sim.q_names)}`)의 시간 영역 변위·속도·가속도 거동 산출",
        "기계적 에너지($T, V, E$) 변화 및 물리적 정합성 검증",
    ]
    if sim.reactions and not objectives:
        obj_list.append(
            f"구속/접촉/핀 반력(`{', '.join(sim.reactions.keys())}`) 추출 및 FEM 하중 입력용 CSV 생성"
        )
    if sim.observables and not objectives:
        obj_list.append(f"주요 공학 관측량(`{', '.join(sim.observables.keys())}`) 평가")
    if modal_info is not None and not objectives:
        obj_list.append("평형점 근방 선형화를 통한 고유진동수 및 감쇠비 산출")

    regime_kr = (
        "보존계 (Conservative)"
        if model.is_conservative
        else ("수동 감쇠/마찰계 (Passive Dissipative)" if not model.has_external_forcing else "구동/외력 비보존계 (Actuated / Forced)")
    )
    method_kr = "Kane's Method (`KanesMethod`)" if model.method == "kane" else "Lagrange's Method (`LagrangesMethod`)"

    md: List[str] = [
        f"# {model.name} — 해석역학 공학 보고서",
        "",
        "## 1. 주어진 조건 (Given)",
        "",
        problem_statement.strip() if problem_statement else model.description,
        "",
        f"- **시스템 성격**: {regime_kr}",
        f"- **자유도 / 좌표**: 독립 `{len(model.q_ind)}`개 / 종속 `{len(model.q_dep)}`개 (`q = [{', '.join(sim.q_names)}]`, `u = [{', '.join(sim.u_names)}]`)",
        "",
        "| 물리 파라미터 | 적용값 (SI) |",
        "| :--- | ---: |",
    ]
    for k, v in sim.params_used.items():
        md.append(f"| `{k}` | `{v:.6g}` |")

    md.extend(["", "## 2. 얻고자 하는 것 (Objectives)", ""])
    for item in obj_list:
        md.append(f"- {item}")

    md.extend(
        [
            "",
            "## 3. 경계조건 및 초기조건 (Boundary, Constraint & Initial Conditions)",
            "",
            f"- **해석 구간 / 적분기**: `t = [{sim.t[0]:g}, {sim.t[-1]:g}] s` ({len(sim.t)} steps), `{model.integrator}` (`rtol={model.rtol:.1e}`, `atol={model.atol:.1e}`)",
        ]
    )
    if model.holonomic_constraints:
        md.append("- **홀로노믹 구속조건 ($f_h(q) = 0$)**:")
        for i, eq in enumerate(model.holonomic_constraints):
            md.append(f"  - $h_{{{i+1}}}: {sp.latex(eq)} = 0$")
    if model.nonholonomic_constraints:
        md.append("- **속도 / 비홀로노믹 구속조건 ($f_{nh}(q, u) = 0$)**:")
        for i, eq in enumerate(model.nonholonomic_constraints):
            md.append(f"  - $nh_{{{i+1}}}: {sp.latex(eq)} = 0$")
    if not model.holonomic_constraints and not model.nonholonomic_constraints:
        md.append("- **기구학 구속조건**: 독립 일반화 좌표로 표현된 비구속 개루프(unconstrained) 시스템")

    md.extend(
        [
            "",
            "**초기조건 ($t = t_0$, 구속 다양체 투영 후 실제 적용값):**",
            "",
            "| 상태 변수 | 초기값 |",
            "| :--- | ---: |",
        ]
    )
    for k, v in sim.y0_used.items():
        md.append(f"| `{k}(0)` | `{v:.6g}` |")

    md.extend(["", "## 4. 가정 (Assumptions)", ""])
    for a in _infer_assumptions(model, assumptions):
        md.append(f"- {a}")

    md.extend(
        [
            "",
            "## 5. 핵심 수식 및 풀이 방법 (Governing Equations & Method)",
            "",
            f"- **정식화 기법**: {method_kr}",
        ]
    )
    if model.auxiliary_symbols:
        md.append(
            f"- **반력 추출 방식**: Kane 보조 일반화 속도(`u_auxiliary`)를 도입해 미지 반력 `{', '.join(str(s) for s in model.auxiliary_symbols)}`을 운동방정식과 분리하여 선형 연립식으로 정확 추출"
        )
    if llm_plan_notes:
        md.extend(["", "### 모델링 수립 메모", "", llm_plan_notes.strip()])
    md.extend(["", _format_symbolic_eoms(model)])

    md.extend(
        [
            "",
            "## 6. 중간 결과 (Intermediate Results)",
            "",
            "### 6-1. 5초 검수용 물리 요약 카드",
            "",
            verif.sanity_card_markdown() or "_요약 정보 없음_",
        ]
    )

    if modal_info is not None:
        md.extend(
            [
                "",
                "### 6-2. 평형점 근방 선형화 고유진동수 / 모드 해석",
                "",
                "| Mode | Eigenvalue | $\\omega_n$ [rad/s] | $f_n$ [Hz] | 감쇠비 $\\zeta$ |",
                "| :---: | :--- | ---: | ---: | ---: |",
            ]
        )
        for idx, m_info in enumerate(modal_info["modes"], start=1):
            ev = m_info["eigenvalue"]
            md.append(
                f"| {idx} | `{ev.real:+.4g} {ev.imag:+.4g}j` | {m_info['wn_rad_s']:.4g} | {m_info['fn_hz']:.4g} | {m_info['damping_ratio']:.4g} |"
            )

    md.extend(["", "### 6-3. 시간 영역 / 주파수 진단 그래프", ""])
    for p in plot_paths:
        md.append(f"![{p.stem}]({p.name})")
        md.append("")

    md.extend(
        [
            "## 7. 최종 결과 (Final Engineering Results)",
            "",
            "| 항목 (Quantity) | Min | Mean | Max | Peak $|\\cdot|$ |",
            "| :--- | ---: | ---: | ---: | ---: |",
        ]
    )
    for i, name in enumerate(sim.q_names):
        arr = sim.q[:, i]
        md.append(
            f"| 변위 `{name}` | {np.min(arr):.4g} | {np.mean(arr):.4g} | {np.max(arr):.4g} | {np.max(np.abs(arr)):.4g} |"
        )
    for i, name in enumerate(sim.u_names):
        arr = sim.u_dot[:, i]
        md.append(
            f"| 가속도 `d({name})/dt` | {np.min(arr):.4g} | {np.mean(arr):.4g} | {np.max(arr):.4g} | {np.max(np.abs(arr)):.4g} |"
        )
    for r_name, r_vals in sim.reactions.items():
        md.append(
            f"| 반력 `{r_name}` | {np.min(r_vals):.4g} | {np.mean(r_vals):.4g} | {np.max(r_vals):.4g} | {np.max(np.abs(r_vals)):.4g} |"
        )
    for o_name, o_vals in sim.observables.items():
        md.append(
            f"| 관측량 `{o_name}` | {np.min(o_vals):.4g} | {np.mean(o_vals):.4g} | {np.max(o_vals):.4g} | {np.max(np.abs(o_vals)):.4g} |"
        )

    md.extend(
        [
            "",
            f"- **FEM / 후처리용 시계열 CSV**: [`reactions_and_motion.csv`](reactions_and_motion.csv)",
        ]
    )
    if model.notes:
        md.extend(["", "### 공학 특기사항 (기계요소 효율 / 임계속도 / 참고)", "", model.notes])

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
        failed_attempts = [a for a in attempt_history if not a.get("passed", False)]
        if failed_attempts:
            md.extend(
                [
                    "| 시도 # | 모드 / 모델 | 결과 | 실패 원인 (에러 / 검증 위반) |",
                    "| :---: | :--- | :---: | :--- |",
                ]
            )
            for a in attempt_history:
                st = "PASS" if a.get("passed") else "**FAIL**"
                reason = str(a.get("reason", "-")).replace("\n", " ").replace("|", "\\|")
                if len(reason) > 220:
                    reason = reason[:217] + "..."
                md.append(f"| {a.get('attempt', '?')} | `{a.get('tag', '-')}` | {st} | {reason} |")
        else:
            md.append(
                f"- **시도 이력**: 1차 시도(`{attempt_history[0].get('tag', 'model')}`)에서 오류 없이 모든 물리 검증을 통과했습니다."
            )
    else:
        md.append("- **시도 이력**: 검증된 기준 모델로 1회 실행 완료 (실패한 사전 시도 없음).")

    md.extend(
        [
            "- **적용 한계 및 다음 단계**: 본 해석은 집중매개변수·강체 해석역학 기반이므로, 복잡한 3D 형상의 국부 응력 집중·탄성 변형·다중 간헐 접촉이 중요할 경우 위 `reactions_and_motion.csv`의 동하중을 FEM(ANSYS 등)에 입력해 상세 검증하는 것을 권장합니다.",
            "",
        ]
    )

    report_file = out_path / "report.md"
    report_file.write_text("\n".join(md), encoding="utf-8")
    return report_file
