"""Automated Wave & Vibro-Acoustic Physics Verification Engine.

Wave-specific verification checks:
  1. Symbolic PDE Residual Check (substituting analytical solution directly into PDE == 0)
  2. Wave Energy Flux Unitarity Check (|R|^2 + (Z1/Z2)|T|^2 == 1 for lossless interfaces)
  3. Energy Conservation (lossless propagation) or Passivity (dE/dt <= 0 for damped/ABH waves)
  4. Numerical Stability: CFL condition (c * dt / dx <= cfl_max) & Grid Resolution (PPW >= 12)
  5. Dispersion / Group Velocity Cross-Check (analytical d(omega)/dk vs wavepacket ToF / 2D-FFT)
  6. Vibro-Acoustic Positive-Definiteness & Physical Bounds (W_rad >= 0, sigma_rad -> 1 at f >> fc)
  7. 5-Second Wave Sanity Card for terminal & report.md
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import sympy as sp


@dataclass
class WaveCheckResult:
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
class WaveVerificationReport:
    model_name: str
    checks: List[WaveCheckResult] = field(default_factory=list)
    sanity_lines: List[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.severity != "FAIL" for c in self.checks)

    @property
    def warnings(self) -> List[WaveCheckResult]:
        return [c for c in self.checks if c.severity == "WARN"]

    def sanity_card_text(self) -> str:
        if not self.sanity_lines:
            return ""
        header = f"--- 5-Second Wave Physics Sanity Card: {self.model_name} ---"
        return "\n".join([header] + [f"  {ln}" for ln in self.sanity_lines])

    def sanity_card_markdown(self) -> str:
        return "\n".join(f"- {ln}" for ln in self.sanity_lines)

    def summary_text(self) -> str:
        status = "FAIL" if not self.passed else ("PASS_WITH_WARNINGS" if self.warnings else "PASS")
        lines = [f"[{status}] Wave Physics Verification: {self.model_name}"]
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


class WaveVerifier:
    """Builder for running and collecting wave physics checks into a WaveVerificationReport."""

    def __init__(self, model_name: str) -> None:
        self.report = WaveVerificationReport(model_name=model_name)

    def add_sanity_line(self, line: str) -> None:
        self.report.sanity_lines.append(line)

    def check_pde_residual(self, name: str, residual_expr: sp.Expr, detail: str = "") -> bool:
        """Verify that a symbolic analytical solution satisfies its PDE identically (residual == 0)."""
        simp = sp.simplify(residual_expr)
        ok = simp == 0
        self.report.checks.append(
            WaveCheckResult(
                name=f"Symbolic PDE Residual ({name})",
                passed=ok,
                severity="PASS" if ok else "FAIL",
                value=str(simp) if len(str(simp)) < 60 else f"non-zero ({len(str(simp))} chars)",
                threshold="== 0",
                detail=detail or ("Exact analytical PDE identity satisfied" if ok else "PDE residual is non-zero!"),
            )
        )
        return ok

    def check_energy_flux_unitarity(
        self,
        R_stress: float,
        T_stress: float,
        Z1: float,
        Z2: float,
        tol: float = 1e-10,
        label: str = "Interface",
    ) -> bool:
        """Check lossless wave energy flux conservation at an impedance interface:
           |R_sigma|^2 + (Z1 / Z2) * |T_sigma|^2 == 1.
        """
        flux_sum = abs(R_stress) ** 2 + (Z1 / Z2) * (abs(T_stress) ** 2)
        err = abs(flux_sum - 1.0)
        ok = err < tol
        self.report.checks.append(
            WaveCheckResult(
                name=f"Energy Flux Unitarity ({label})",
                passed=ok,
                severity="PASS" if ok else "FAIL",
                value=f"sum={flux_sum:.12f} (err={err:.2e})",
                threshold=f"|sum - 1| < {tol:.1e}",
                detail=f"R={R_stress:+.4f}, T={T_stress:+.4f}, Z2/Z1={Z2/Z1:.3f}",
            )
        )
        return ok

    def check_energy_conservation(
        self, energy: np.ndarray, tol: float = 1e-4, label: str = "Lossless Wave"
    ) -> bool:
        """Verify total mechanical/wave energy stays constant in a lossless simulation."""
        if not np.all(np.isfinite(energy)):
            self.report.checks.append(
                WaveCheckResult(
                    name=f"Energy Conservation ({label})",
                    passed=False,
                    severity="FAIL",
                    value="NaN/Inf detected",
                    threshold=f"rel < {tol:.1e}",
                    detail="Numerical blow-up detected!",
                )
            )
            return False
        scale = max(abs(float(energy[0])), float(np.max(np.abs(energy))), 1e-12)
        rel_drift = float(np.max(np.abs(energy - energy[0]))) / scale
        ok = rel_drift < tol
        self.report.checks.append(
            WaveCheckResult(
                name=f"Energy Conservation ({label})",
                passed=ok,
                severity="PASS" if ok else "FAIL",
                value=f"rel={rel_drift:.3e} (E0={energy[0]:.4g} J)",
                threshold=f"< {tol:.1e}",
                detail="Lossless total wave energy conserved" if ok else "Spurious energy growth/loss!",
            )
        )
        return ok

    def check_passive_damping(
        self, energy: np.ndarray, tol: float = 1e-3, label: str = "Damped Wave"
    ) -> bool:
        """Verify a passively damped wave system (no external forcing after excitation) never gains energy."""
        if not np.all(np.isfinite(energy)):
            self.report.checks.append(
                WaveCheckResult(
                    name=f"Passive Wave Decay ({label})",
                    passed=False,
                    severity="FAIL",
                    value="NaN/Inf detected",
                    threshold="dE/dt <= 0",
                    detail="Simulation diverged!",
                )
            )
            return False
        scale = max(abs(float(energy[0])), float(np.max(np.abs(energy))), 1e-12)
        max_gain = max(float(np.max(np.diff(energy))) if len(energy) > 1 else 0.0, float(np.max(energy - energy[0])))
        rel_gain = max_gain / scale
        ok = rel_gain <= tol
        abs_pct = (1.0 - float(energy[-1]) / max(float(energy[0]), 1e-30)) * 100.0
        self.report.checks.append(
            WaveCheckResult(
                name=f"Passive Wave Decay ({label})",
                passed=ok,
                severity="PASS" if ok else "FAIL",
                value=f"max_rel_gain={rel_gain:.3e}, absorbed={abs_pct:.1f}%",
                threshold=f"rel_gain <= {tol:.1e}",
                detail="Monotonic viscoelastic dissipation verified"
                if ok
                else "ENERGY INCREASED in passively damped wave — flipped damping sign or unstable scheme!",
            )
        )
        return ok

    def check_cfl_and_resolution(
        self, c_max: float, dt: float, dx: float, min_wavelength: float, cfl_limit: float = 1.0, min_ppw: float = 10.0
    ) -> bool:
        """Check Courant-Friedrichs-Lewy (CFL) stability number and Points Per Wavelength (PPW)."""
        cfl = c_max * dt / dx
        ppw = min_wavelength / dx
        ok_cfl = cfl <= cfl_limit
        ok_ppw = ppw >= min_ppw
        self.report.checks.append(
            WaveCheckResult(
                name="CFL Stability Condition",
                passed=ok_cfl,
                severity="PASS" if ok_cfl else "FAIL",
                value=f"CFL={cfl:.4f}",
                threshold=f"<= {cfl_limit:.2f}",
                detail=f"c_max={c_max:.1f} m/s, dt={dt:.2e} s, dx={dx:.2e} m",
            )
        )
        self.report.checks.append(
            WaveCheckResult(
                name="Spatial Grid Resolution (PPW)",
                passed=True if ok_ppw else (ppw >= 6.0),
                severity="PASS" if ok_ppw else ("WARN" if ppw >= 6.0 else "FAIL"),
                value=f"PPW={ppw:.1f} pts/wavelength",
                threshold=f">= {min_ppw:.0f}",
                detail="Adequate mesh resolution against numerical dispersion"
                if ok_ppw
                else "Coarse grid — risk of numerical dispersion!",
            )
        )
        return ok_cfl and (ppw >= 6.0)

    def check_quantity_match(
        self,
        name: str,
        measured: float,
        expected: float,
        rel_tol: float = 1e-2,
        unit: str = "",
        detail: str = "",
    ) -> bool:
        """Compare a simulated wave metric (e.g., c_g, stress, f_c, sigma_rad) against analytical theory."""
        denom = max(abs(expected), 1e-12)
        rel_err = abs(measured - expected) / denom
        ok = np.isfinite(measured) and rel_err <= rel_tol
        u_str = f" {unit}" if unit else ""
        self.report.checks.append(
            WaveCheckResult(
                name=name,
                passed=ok,
                severity="PASS" if ok else "FAIL",
                value=f"sim={measured:.4g}{u_str} vs theory={expected:.4g}{u_str} (err={rel_err:.2e})",
                threshold=f"rel_err <= {rel_tol:.1e}",
                detail=detail or ("Analytical cross-check matched" if ok else "Significant deviation from theory!"),
            )
        )
        return ok

    def check_bounds(
        self,
        name: str,
        values: np.ndarray,
        min_val: Optional[float] = None,
        max_val: Optional[float] = None,
        detail: str = "",
    ) -> bool:
        """Check physical bounds (e.g., W_rad >= 0, 0 <= |R| <= 1, sigma_rad >= 0)."""
        arr = np.asarray(values, dtype=float)
        if not np.all(np.isfinite(arr)):
            self.report.checks.append(
                WaveCheckResult(name=name, passed=False, severity="FAIL", value="NaN/Inf", threshold="finite", detail=detail)
            )
            return False
        vmin, vmax = float(np.min(arr)), float(np.max(arr))
        ok = True
        bounds = []
        if min_val is not None:
            ok = ok and (vmin >= min_val)
            bounds.append(f">= {min_val:g}")
        if max_val is not None:
            ok = ok and (vmax <= max_val)
            bounds.append(f"<= {max_val:g}")
        self.report.checks.append(
            WaveCheckResult(
                name=name,
                passed=ok,
                severity="PASS" if ok else "FAIL",
                value=f"[{vmin:.4g}, {vmax:.4g}]",
                threshold=", ".join(bounds) or "finite",
                detail=detail,
            )
        )
        return ok
