"""Automatic Markdown + LaTeX + Matplotlib diagnostic report generator."""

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
    """Format concise LaTeX equations of motion for the report."""
    M_dyn, F_dyn = model.get_dynamic_matrices()
    lines = []
    if M_dyn.rows <= 6:
        lines.append("Dynamic mass matrix $M$ and forcing vector $F$ satisfying $M \\dot{u} = F$:\n")
        lines.append("```latex")
        lines.append("M = " + sp.latex(M_dyn))
        lines.append("F = " + sp.latex(F_dyn))
        lines.append("```")
    else:
        lines.append(
            f"System dimension: $M \\in \\mathbb{{R}}^{{{M_dyn.rows} \\times {M_dyn.cols}}}$. "
            "(Omitted full symbolic expansion due to expression length.)"
        )
    if model.holonomic_constraints:
        lines.append("\n**Holonomic constraints ($f_h(q) = 0$):**\n")
        for i, eq in enumerate(model.holonomic_constraints):
            lines.append(f"- $h_{{{i+1}}}: {sp.latex(eq)} = 0$")
    if model.nonholonomic_constraints:
        lines.append("\n**Non-holonomic constraints ($f_{nh}(q, u) = 0$):**\n")
        for i, eq in enumerate(model.nonholonomic_constraints):
            lines.append(f"- $nh_{{{i+1}}}: {sp.latex(eq)} = 0$")
    return "\n".join(lines)


def generate_report(
    model: DynamicsModel,
    sim: SimulationResult,
    verif: VerificationReport,
    out_dir: str | Path,
    modal_info: Optional[Dict[str, Any]] = None,
) -> Path:
    """Generate plots and a self-contained Markdown report in `out_dir`."""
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

    md: List[str] = [
        f"# {model.name}",
        "",
        model.description,
        "",
        f"- **Formulation**: `{model.method}`",
        f"- **Coordinates ($q$)**: `{', '.join(sim.q_names)}` (dependent: `{len(model.q_dep)}`)",
        f"- **Speeds ($u$)**: `{', '.join(sim.u_names)}` (dependent: `{len(model.u_dep)}`)",
        f"- **Conservative**: `{model.is_conservative}`",
        "",
        "## 1. 5-Second Physics Sanity Card",
        "",
        verif.sanity_card_markdown() or "_No sanity summary available._",
        "",
        "## 2. Physics Verification Scoreboard",
        "",
        verif.to_markdown(),
        "",
        "## 2. Parameters & Initial Conditions",
        "",
        "**Parameters**: " + ", ".join(f"`{k} = {v}`" for k, v in sim.params_used.items()),
        "",
        "**Initial State**: " + ", ".join(f"`{k}(0) = {v:.4g}`" for k, v in sim.y0_used.items()),
        "",
        "## 3. Peak Dynamic Quantities",
        "",
        "| Quantity | Min | Max | Peak |·| |",
        "| :--- | ---: | ---: | ---: |",
    ]

    for i, name in enumerate(sim.q_names):
        arr = sim.q[:, i]
        md.append(f"| `{name}` | {np.min(arr):.4g} | {np.max(arr):.4g} | {np.max(np.abs(arr)):.4g} |")
    for i, name in enumerate(sim.u_names):
        arr = sim.u_dot[:, i]
        md.append(f"| `d({name})/dt` | {np.min(arr):.4g} | {np.max(arr):.4g} | {np.max(np.abs(arr)):.4g} |")
    for r_name, r_vals in sim.reactions.items():
        md.append(
            f"| Reaction `{r_name}` | {np.min(r_vals):.4g} | {np.max(r_vals):.4g} | {np.max(np.abs(r_vals)):.4g} |"
        )
    for o_name, o_vals in sim.observables.items():
        md.append(
            f"| Observable `{o_name}` | {np.min(o_vals):.4g} | {np.max(o_vals):.4g} | {np.max(np.abs(o_vals)):.4g} |"
        )

    if modal_info is not None:
        md.extend(
            [
                "",
                "## 4. Linearized Modal Analysis",
                "",
                "| Mode | Eigenvalue | $\\omega_n$ [rad/s] | $f_n$ [Hz] | $\\zeta$ |",
                "| :---: | :--- | ---: | ---: | ---: |",
            ]
        )
        for idx, m in enumerate(modal_info["modes"], start=1):
            ev = m["eigenvalue"]
            md.append(
                f"| {idx} | `{ev.real:+.4g} {ev.imag:+.4g}j` | {m['wn_rad_s']:.4g} | {m['fn_hz']:.4g} | {m['damping_ratio']:.4g} |"
            )

    md.extend(
        [
            "",
            "## 5. Symbolic Equations of Motion",
            "",
            _format_symbolic_eoms(model),
            "",
            "## 6. Diagnostic Plots",
            "",
        ]
    )
    for p in plot_paths:
        md.append(f"![{p.stem}]({p.name})")
        md.append("")

    if model.notes:
        md.extend(["## Notes", "", model.notes, ""])

    report_file = out_path / "report.md"
    report_file.write_text("\n".join(md), encoding="utf-8")
    return report_file
