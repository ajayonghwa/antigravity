"""Automated Structural Statics & Mechanics of Materials Verification Engine.

Checks implemented:
  1. Global Static Equilibrium (sum Fx == 0, sum Fy == 0, sum Mz == 0)
  2. Symbolic Governing Differential Equation / BVP Residual == 0 (via SymPy)
  3. Geometric & Natural Boundary Condition Satisfaction
  4. Global Stiffness Matrix K Symmetry (K == K^T) & Positive-Definiteness (min_eig > 0)
  5. Clapeyron Strain-Energy / External-Work Balance (U_strain == W_ext = 0.5 * f^T u)
  6. Cross-Method Analytical Verification (e.g., FEM vs. Castigliano / Roark / Euler / Lame)
  7. Yield / Buckling / Fatigue Safety Factor Assessment
  8. 5-Second Structural Statics Sanity Card
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import sympy as sp


@dataclass
class StaticCheckResult:
    name: str
    passed: bool
    value: str
    threshold: str
    detail: str = ""
    severity: str = "PASS"  # "PASS", "WARN", "FAIL"

    def __post_init__(self) -> None:
        if not self.passed and self.severity == "PASS":
            self.severity = "FAIL"
        elif self.severity == "FAIL":
            self.passed = False


@dataclass
class StaticVerificationReport:
    model_name: str
    checks: List[StaticCheckResult] = field(default_factory=list)
    sanity_lines: List[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.severity != "FAIL" for c in self.checks)

    @property
    def warnings(self) -> List[StaticCheckResult]:
        return [c for c in self.checks if c.severity == "WARN"]

    def sanity_card_text(self) -> str:
        if not self.sanity_lines:
            return ""
        header = f"--- 5-Second Structural Statics Sanity Card: {self.model_name} ---"
        return "\n".join([header] + [f"  {ln}" for ln in self.sanity_lines])

    def sanity_card_markdown(self) -> str:
        return "\n".join(f"- {ln}" for ln in self.sanity_lines)

    def summary_text(self) -> str:
        status = "FAIL" if not self.passed else ("PASS_WITH_WARNINGS" if self.warnings else "PASS")
        lines = [f"[{status}] Structural Statics Verification: {self.model_name}"]
        for c in self.checks:
            line = f"  - [{c.severity}] {c.name}: {c.value} (limit: {c.threshold})"
            if c.detail:
                line += f" -- {c.detail}"
            lines.append(line)
        card = self.sanity_card_text()
        if card:
            lines.append("")
            lines.append(card)
        return "\n".join(lines)

    def to_markdown(self) -> str:
        rows = [
            "| 검증 항목 (Check) | 상태 | 측정값 | 기준 | 비고 |",
            "| :--- | :---: | :--- | :--- | :--- |",
        ]
        for c in self.checks:
            badge = "**FAIL**" if c.severity == "FAIL" else ("**WARN**" if c.severity == "WARN" else "PASS")
            rows.append(f"| {c.name} | {badge} | `{c.value}` | `{c.threshold}` | {c.detail} |")
        return "\n".join(rows)


class StaticVerifier:
    """Collector and evaluator for structural statics verification checks."""

    def __init__(self, model_name: str) -> None:
        self.report = StaticVerificationReport(model_name=model_name)

    def add_sanity_line(self, line: str) -> None:
        self.report.sanity_lines.append(line)

    def check_global_equilibrium(
        self,
        sum_Fx: float,
        sum_Fy: float,
        sum_Mz: float,
        force_scale: float,
        moment_scale: float,
        tol: float = 1e-8,
        label: str = "Global 2D Equilibrium",
    ) -> bool:
        """Verify global static force and moment balance: sum Fx = 0, sum Fy = 0, sum Mz = 0."""
        f_sc = max(abs(force_scale), 1e-12)
        m_sc = max(abs(moment_scale), 1e-12)
        err_fx = abs(sum_Fx) / f_sc
        err_fy = abs(sum_Fy) / f_sc
        err_mz = abs(sum_Mz) / m_sc
        max_err = max(err_fx, err_fy, err_mz)
        ok = np.isfinite(max_err) and max_err < tol
        self.report.checks.append(
            StaticCheckResult(
                name=f"Static Equilibrium ({label})",
                passed=ok,
                severity="PASS" if ok else "FAIL",
                value=f"max_rel={max_err:.3e} (Fx={sum_Fx:+.2e}, Fy={sum_Fy:+.2e}, Mz={sum_Mz:+.2e})",
                threshold=f"< {tol:.1e}",
                detail="sum F = 0 and sum M = 0 satisfied" if ok else "EQUILIBRIUM VIOLATED — check reaction signs or loads!",
            )
        )
        return ok

    def check_bvp_residual(self, name: str, residual_expr: sp.Expr, detail: str = "") -> bool:
        """Verify a symbolic static equilibrium ODE/PDE (e.g., EI*w'''' - q = 0, Lame eq) == 0."""
        simp = sp.simplify(residual_expr)
        ok = simp == 0
        self.report.checks.append(
            StaticCheckResult(
                name=f"Symbolic BVP Residual ({name})",
                passed=ok,
                severity="PASS" if ok else "FAIL",
                value=str(simp) if len(str(simp)) < 60 else f"non-zero ({len(str(simp))} chars)",
                threshold="== 0",
                detail=detail or ("Exact analytical equilibrium equation satisfied" if ok else "BVP residual non-zero!"),
            )
        )
        return ok

    def check_boundary_conditions(
        self, name: str, bc_residuals: Dict[str, float], tol: float = 1e-8
    ) -> bool:
        """Verify all geometric and natural boundary conditions are satisfied."""
        vals = [abs(float(v)) for v in bc_residuals.values()]
        max_r = max(vals) if vals else 0.0
        ok = np.isfinite(max_r) and max_r < tol
        summary = ", ".join(f"{k}={v:.2e}" for k, v in list(bc_residuals.items())[:4])
        self.report.checks.append(
            StaticCheckResult(
                name=f"Boundary Conditions ({name})",
                passed=ok,
                severity="PASS" if ok else "FAIL",
                value=f"max|res|={max_r:.3e}",
                threshold=f"< {tol:.1e}",
                detail=summary,
            )
        )
        return ok

    def check_stiffness_matrix(self, K_free: np.ndarray, label: str = "Global K_ff") -> bool:
        """Verify reduced global stiffness matrix K_ff is symmetric positive definite (no mechanism)."""
        asym = float(np.linalg.norm(K_free - K_free.T, ord=np.inf)) / max(float(np.linalg.norm(K_free, ord=np.inf)), 1e-12)
        eigs = np.linalg.eigvalsh(0.5 * (K_free + K_free.T))
        min_eig = float(np.min(eigs))
        cond = float(np.max(eigs) / max(min_eig, 1e-30)) if min_eig > 0 else np.inf
        ok_sym = asym < 1e-10
        ok_pd = min_eig > 0.0 and np.isfinite(cond) and cond < 1e13
        self.report.checks.append(
            StaticCheckResult(
                name=f"Stiffness Matrix Symmetry ({label})",
                passed=ok_sym,
                severity="PASS" if ok_sym else "FAIL",
                value=f"rel_asym={asym:.3e}",
                threshold="< 1.0e-10",
                detail="Betti-Maxwell reciprocity K = K^T",
            )
        )
        self.report.checks.append(
            StaticCheckResult(
                name=f"Stiffness Matrix Positive Definite ({label})",
                passed=ok_pd,
                severity="PASS" if ok_pd else "FAIL",
                value=f"min_eig={min_eig:.3e}, cond={cond:.2e}",
                threshold="min_eig > 0, cond < 1e13",
                detail="Structure properly constrained (no rigid-body mechanism)"
                if ok_pd
                else "SINGULAR OR INDEFINITE K — under-constrained mechanism or negative stiffness!",
            )
        )
        return ok_sym and ok_pd

    def check_clapeyron_energy(
        self, U_strain: float, W_ext_half: float, tol: float = 1e-6, label: str = "Clapeyron Theorem"
    ) -> bool:
        """Verify Clapeyron's Theorem: U_strain = 0.5*u^T*K*u == 0.5*f^T*u = W_ext (and U >= 0)."""
        scale = max(abs(U_strain), abs(W_ext_half), 1e-12)
        rel_err = abs(U_strain - W_ext_half) / scale
        ok = np.isfinite(rel_err) and U_strain >= -1e-12 and rel_err < tol
        self.report.checks.append(
            StaticCheckResult(
                name=f"Strain Energy = External Work ({label})",
                passed=ok,
                severity="PASS" if ok else "FAIL",
                value=f"U={U_strain:.5g} J, W={W_ext_half:.5g} J (rel_err={rel_err:.2e})",
                threshold=f"U >= 0, rel_err < {tol:.1e}",
                detail="Clapeyron linear-elastic work-energy identity satisfied"
                if ok
                else "Strain energy disagrees with external work — inconsistent K or loads!",
            )
        )
        return ok

    def check_quantity_match(
        self,
        name: str,
        measured: float,
        expected: float,
        rel_tol: float = 1e-4,
        unit: str = "",
        detail: str = "",
    ) -> bool:
        """Cross-check numerical/FEM static value against independent analytical formula."""
        denom = max(abs(expected), 1e-12)
        rel_err = abs(measured - expected) / denom
        ok = np.isfinite(measured) and rel_err <= rel_tol
        u_str = f" {unit}" if unit else ""
        self.report.checks.append(
            StaticCheckResult(
                name=name,
                passed=ok,
                severity="PASS" if ok else "FAIL",
                value=f"calc={measured:.5g}{u_str} vs ref={expected:.5g}{u_str} (err={rel_err:.2e})",
                threshold=f"rel_err <= {rel_tol:.1e}",
                detail=detail or ("Independent analytical cross-check matched" if ok else "Mismatch with reference solution!"),
            )
        )
        return ok

    def check_safety_factor(
        self, name: str, sf: float, min_sf: float = 1.0, fail_below_min: bool = False, detail: str = ""
    ) -> bool:
        """Evaluate structural safety factor (reports WARN if below target unless fail_below_min=True)."""
        ok_sf = np.isfinite(sf) and sf >= min_sf
        sev = "PASS" if ok_sf else ("FAIL" if fail_below_min else "WARN")
        self.report.checks.append(
            StaticCheckResult(
                name=f"Safety Factor ({name})",
                passed=(sev != "FAIL"),
                severity=sev,
                value=f"SF={sf:.3f}",
                threshold=f">= {min_sf:.2f}",
                detail=detail or ("Safe against yield/failure" if ok_sf else "BELOW TARGET SAFETY FACTOR — redesign or check plasticity!"),
            )
        )
        return sev != "FAIL"
