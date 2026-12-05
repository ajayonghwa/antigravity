"""Automated physical consistency verification for symbolic dynamics models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import sympy as sp

from .model import DynamicsModel
from .simulator import SimulationResult, _canonical_state_order, _compile_state_fn


@dataclass
class CheckResult:
    name: str
    passed: bool
    value: str
    threshold: str
    detail: str = ""


@dataclass
class VerificationReport:
    model_name: str
    checks: List[CheckResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    def summary_text(self) -> str:
        status = "PASS" if self.passed else "FAIL"
        lines = [f"[{status}] Physics Verification: {self.model_name}"]
        for c in self.checks:
            mark = "PASS" if c.passed else "FAIL"
            line = f"  - [{mark}] {c.name}: {c.value} (limit: {c.threshold})"
            if c.detail:
                line += f" -- {c.detail}"
            lines.append(line)
        return "\n".join(lines)

    def to_markdown(self) -> str:
        rows = [
            "| Check | Status | Measured | Threshold | Notes |",
            "| :--- | :---: | :--- | :--- | :--- |",
        ]
        for c in self.checks:
            badge = "PASS" if c.passed else "**FAIL**"
            rows.append(f"| {c.name} | {badge} | `{c.value}` | `{c.threshold}` | {c.detail} |")
        return "\n".join(rows)


def verify_model(
    model: DynamicsModel,
    sim: SimulationResult,
    energy_tol: float = 1e-5,
    constraint_tol: float = 1e-5,
) -> VerificationReport:
    """Run automated physical sanity checks on a simulated DynamicsModel."""
    report = VerificationReport(model_name=model.name)

    # 1. Integration convergence & finiteness
    all_finite = bool(
        np.all(np.isfinite(sim.q))
        and np.all(np.isfinite(sim.u))
        and np.all(np.isfinite(sim.u_dot))
    )
    report.checks.append(
        CheckResult(
            name="ODE Convergence & Finiteness",
            passed=sim.solver_success and all_finite,
            value=f"success={sim.solver_success}, finite={all_finite}",
            threshold="True, True",
            detail=sim.solver_message if not sim.solver_success else f"{len(sim.t)} steps",
        )
    )

    # 2. Mass matrix properties (symmetry/PD if unconstrained; non-singularity if constrained)
    q_list, u_list, n_lam = _canonical_state_order(model)
    param_subs = dict(model.params)
    M_dyn, _ = model.get_dynamic_matrices()
    M_fn = _compile_state_fn(M_dyn, model, q_list, u_list, param_subs)

    sample_indices = np.linspace(0, len(sim.t) - 1, min(10, len(sim.t)), dtype=int)
    is_constrained = bool(model.q_dep or model.u_dep or n_lam > 0)

    if not is_constrained:
        max_asym = 0.0
        min_eig = np.inf
        for idx in sample_indices:
            M_num = np.asarray(M_fn(sim.t[idx], *sim.q[idx], *sim.u[idx]), dtype=float)
            asym = float(np.linalg.norm(M_num - M_num.T, ord=np.inf))
            eigs = np.linalg.eigvalsh(0.5 * (M_num + M_num.T))
            max_asym = max(max_asym, asym)
            min_eig = min(min_eig, float(np.min(eigs)))
        report.checks.append(
            CheckResult(
                name="Mass Matrix Symmetry",
                passed=max_asym < 1e-8,
                value=f"{max_asym:.3e}",
                threshold="< 1e-8",
                detail="Unconstrained M = M^T",
            )
        )
        report.checks.append(
            CheckResult(
                name="Mass Matrix Positive Definite",
                passed=min_eig > 0.0,
                value=f"min_eig={min_eig:.3e}",
                threshold="> 0",
                detail="All eigenvalues positive across trajectory",
            )
        )
    else:
        max_cond = 0.0
        for idx in sample_indices:
            M_num = np.asarray(M_fn(sim.t[idx], *sim.q[idx], *sim.u[idx]), dtype=float)
            cond = float(np.linalg.cond(M_num))
            max_cond = max(max_cond, cond)
        report.checks.append(
            CheckResult(
                name="Constrained Mass Matrix Conditioning",
                passed=np.isfinite(max_cond) and max_cond < 1e10,
                value=f"max_cond={max_cond:.3e}",
                threshold="< 1e10",
                detail="Non-singular dynamic + constraint matrix across trajectory",
            )
        )

    # 3. Kinetic energy non-negativity
    if sim.kinetic_energy is not None:
        min_T = float(np.min(sim.kinetic_energy))
        report.checks.append(
            CheckResult(
                name="Kinetic Energy Non-Negativity",
                passed=min_T >= -1e-9,
                value=f"min(T)={min_T:.3e} J",
                threshold=">= -1e-9",
                detail="T >= 0 physically required",
            )
        )

    # 4. Total energy conservation (for conservative systems)
    if model.is_conservative and sim.total_energy is not None:
        E = sim.total_energy
        scale = max(
            abs(float(E[0])),
            float(np.max(np.abs(sim.kinetic_energy))) if sim.kinetic_energy is not None else 0.0,
            float(np.max(np.abs(sim.potential_energy))) if sim.potential_energy is not None else 0.0,
            1e-12,
        )
        max_abs_drift = float(np.max(np.abs(E - E[0])))
        rel_drift = max_abs_drift / scale
        report.checks.append(
            CheckResult(
                name="Energy Conservation (dE/dt = 0)",
                passed=rel_drift < energy_tol,
                value=f"rel={rel_drift:.3e} (abs={max_abs_drift:.3e} J)",
                threshold=f"< {energy_tol:.1e}",
                detail=f"E0 = {E[0]:.6f} J",
            )
        )

    # 5. Holonomic constraint residuals
    if sim.holonomic_residuals is not None and sim.holonomic_residuals.size > 0:
        max_h = float(np.max(np.abs(sim.holonomic_residuals)))
        report.checks.append(
            CheckResult(
                name="Holonomic Constraint Residual",
                passed=max_h < constraint_tol,
                value=f"{max_h:.3e}",
                threshold=f"< {constraint_tol:.1e}",
                detail=f"{sim.holonomic_residuals.shape[1]} loop/position constraint(s)",
            )
        )

    # 6. Non-holonomic constraint residuals
    if sim.nonholonomic_residuals is not None and sim.nonholonomic_residuals.size > 0:
        max_nh = float(np.max(np.abs(sim.nonholonomic_residuals)))
        report.checks.append(
            CheckResult(
                name="Non-Holonomic Constraint Residual",
                passed=max_nh < constraint_tol,
                value=f"{max_nh:.3e}",
                threshold=f"< {constraint_tol:.1e}",
                detail=f"{sim.nonholonomic_residuals.shape[1]} velocity constraint(s)",
            )
        )

    # 7. Reaction force finiteness
    if sim.reactions:
        finite_r = all(bool(np.all(np.isfinite(arr))) for arr in sim.reactions.values())
        peak_info = ", ".join(
            f"{k}: max|·|={np.max(np.abs(v)):.3g}" for k, v in list(sim.reactions.items())[:4]
        )
        report.checks.append(
            CheckResult(
                name="Reaction Force Evaluation",
                passed=finite_r,
                value=f"{len(sim.reactions)} channel(s), finite={finite_r}",
                threshold="All finite",
                detail=peak_info,
            )
        )

    return report


def compare_eoms_numerically(
    model_a: DynamicsModel,
    model_b: DynamicsModel,
    test_states: List[Dict[str, float]],
    tol: float = 1e-7,
) -> Dict[str, float]:
    """Compare two symbolic formulations of the same mechanism by checking if their
    accelerations u_dot match across a set of test states.
    """
    qa, ua, _ = _canonical_state_order(model_a)
    qb, ub, _ = _canonical_state_order(model_b)

    Ma_full, Fa_full = model_a.get_full_system_matrices()
    Mb_full, Fb_full = model_b.get_full_system_matrices()

    Ma_fn = _compile_state_fn(Ma_full, model_a, qa, ua, dict(model_a.params))
    Fa_fn = _compile_state_fn(Fa_full, model_a, qa, ua, dict(model_a.params))
    Mb_fn = _compile_state_fn(Mb_full, model_b, qb, ub, dict(model_b.params))
    Fb_fn = _compile_state_fn(Fb_full, model_b, qb, ub, dict(model_b.params))

    max_diff = 0.0
    for st in test_states:
        qa_v = [st[str(s).replace("(t)", "")] for s in qa]
        ua_v = [st[str(s).replace("(t)", "")] for s in ua]
        qb_v = [st[str(s).replace("(t)", "")] for s in qb]
        ub_v = [st[str(s).replace("(t)", "")] for s in ub]

        sol_a = np.linalg.solve(
            np.asarray(Ma_fn(0.0, *qa_v, *ua_v), dtype=float),
            np.asarray(Fa_fn(0.0, *qa_v, *ua_v), dtype=float).ravel(),
        )
        sol_b = np.linalg.solve(
            np.asarray(Mb_fn(0.0, *qb_v, *ub_v), dtype=float),
            np.asarray(Fb_fn(0.0, *qb_v, *ub_v), dtype=float).ravel(),
        )
        diff = float(np.max(np.abs(sol_a[: len(qa) + len(ua)] - sol_b[: len(qb) + len(ub)])))
        max_diff = max(max_diff, diff)

    return {"max_state_derivative_diff": max_diff, "passed": float(max_diff < tol)}
