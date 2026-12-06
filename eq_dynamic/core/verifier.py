"""Automated physical consistency verification for symbolic dynamics models.

Verification layers:
  1. ODE convergence & finiteness
  2. Mass matrix symmetry & positive-definiteness (unconstrained) or conditioning (constrained)
  3. Kinetic energy non-negativity (T >= 0)
  4. Energy physics by regime:
       - Conservative: dE/dt = 0
       - Passive dissipative (damping/friction only): monotonic decay dE/dt <= 0 (catches negative damping!)
       - Actuated / forced: Work-Energy Theorem (E(t) - E(0) == integral P_nc dt)
  5. Initial restoring-direction check (t=0 from rest without external force => V must not initially rise)
  6. Independent Kane vs. Euler-Lagrange cross-method verification (catches missing loads / sign flips!)
  7. Holonomic & non-holonomic constraint residuals
  8. Reaction force finiteness + zero-channel / motionless sanity warnings
  9. Solver tolerance convergence cross-check (100x tighter rtol/atol spot check)
 10. 5-Second Human Sanity Card (compact summary for terminal & report.md)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import sympy as sp
from scipy.integrate import cumulative_trapezoid, solve_ivp
from sympy.physics.mechanics import LagrangesMethod

from .model import DynamicsModel
from .simulator import (
    SimulationResult,
    _canonical_state_order,
    _compile_state_fn,
    simulate_model,
)


@dataclass
class CheckResult:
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
class VerificationReport:
    model_name: str
    checks: List[CheckResult] = field(default_factory=list)
    sanity_lines: List[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.severity != "FAIL" for c in self.checks)

    @property
    def warnings(self) -> List[CheckResult]:
        return [c for c in self.checks if c.severity == "WARN"]

    def sanity_card_text(self) -> str:
        if not self.sanity_lines:
            return ""
        header = f"--- 5-Second Physics Sanity Card: {self.model_name} ---"
        return "\n".join([header] + [f"  {ln}" for ln in self.sanity_lines])

    def sanity_card_markdown(self) -> str:
        if not self.sanity_lines:
            return ""
        return "\n".join(f"- {ln}" for ln in self.sanity_lines)

    def summary_text(self) -> str:
        if not self.passed:
            status = "FAIL"
        elif self.warnings:
            status = "PASS_WITH_WARNINGS"
        else:
            status = "PASS"
        lines = [f"[{status}] Physics Verification: {self.model_name}"]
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
            "| Check | Status | Measured | Threshold | Notes |",
            "| :--- | :---: | :--- | :--- | :--- |",
        ]
        for c in self.checks:
            if c.severity == "FAIL":
                badge = "**FAIL**"
            elif c.severity == "WARN":
                badge = "**WARN**"
            else:
                badge = "PASS"
            rows.append(f"| {c.name} | {badge} | `{c.value}` | `{c.threshold}` | {c.detail} |")
        return "\n".join(rows)


def _check_kane_vs_lagrange(
    model: DynamicsModel,
    sim: SimulationResult,
    q_list: List,
    u_list: List,
    param_subs: Dict[sp.Symbol, float],
) -> Optional[CheckResult]:
    """Independently derive Euler-Lagrange equations from (T, V) and compare accelerations
    against KanesMethod for unconstrained conservative models with u_i = q_i_dot.
    """
    if (
        model.method != "kane"
        or model.kane is None
        or not model.is_conservative
        or model.q_dep
        or model.u_dep
        or model.kinetic_energy is None
        or model.potential_energy is None
        or len(q_list) != len(u_list)
        or len(q_list) > 5
    ):
        return None

    t_sym = model.t
    kd_map = model.kane.kindiffdict()
    # Require standard kinematic mapping q_i.diff(t) == u_i (skip 3D non-holonomic rolling, etc.)
    for qi, ui in zip(q_list, u_list):
        if sp.simplify(kd_map.get(qi.diff(t_sym), 0) - ui) != 0:
            return None

    # Substitute u_i -> q_i.diff(t) into T and V so LagrangesMethod sees pure (q, q_dot)
    u_to_qdot = {ui: qi.diff(t_sym) for qi, ui in zip(q_list, u_list)}
    T_lag = model.kinetic_energy.xreplace(u_to_qdot)
    V_lag = model.potential_energy.xreplace(u_to_qdot)
    L_expr = T_lag - V_lag

    try:
        lm = LagrangesMethod(L_expr, q_list)
        lm.form_lagranges_equations()
        M_lag = lm.mass_matrix.subs(param_subs)
        F_lag = lm.forcing.subs(param_subs)

        # Replace q_i.diff(t) -> u_dummies, q_i -> q_dummies for fast numerical evaluation
        q_dum = [sp.Symbol(f"_lq{i}") for i in range(len(q_list))]
        u_dum = [sp.Symbol(f"_lu{i}") for i in range(len(u_list))]
        qdot_subs = {qi.diff(t_sym): ud for qi, ud in zip(q_list, u_dum)}
        q_subs = {qi: qd for qi, qd in zip(q_list, q_dum)}

        M_lfn = sp.lambdify([t_sym] + q_dum + u_dum, M_lag.xreplace(qdot_subs).xreplace(q_subs), "numpy", cse=True)
        F_lfn = sp.lambdify([t_sym] + q_dum + u_dum, F_lag.xreplace(qdot_subs).xreplace(q_subs), "numpy", cse=True)

        test_idx = sorted(set([0, len(sim.t) // 2, len(sim.t) - 1]))
        max_abs = 0.0
        max_scale = 1e-12
        for idx in test_idx:
            Mn = np.asarray(M_lfn(sim.t[idx], *sim.q[idx], *sim.u[idx]), dtype=float)
            Fn = np.asarray(F_lfn(sim.t[idx], *sim.q[idx], *sim.u[idx]), dtype=float).ravel()
            qdd_lag = np.linalg.solve(Mn, Fn)
            qdd_kane = sim.u_dot[idx]
            max_abs = max(max_abs, float(np.max(np.abs(qdd_kane - qdd_lag))))
            max_scale = max(max_scale, float(np.max(np.abs(qdd_kane))), float(np.max(np.abs(qdd_lag))))

        rel = max_abs / max_scale if max_scale > 1e-9 else max_abs
        ok = rel < 1e-4
        return CheckResult(
            name="Kane vs. Euler-Lagrange Cross-Check",
            passed=ok,
            severity="PASS" if ok else "FAIL",
            value=f"rel={rel:.3e} (abs={max_abs:.3e})",
            threshold="< 1.0e-04",
            detail="Independent EOM from L = T - V matches Kane accelerations"
            if ok
            else "MISMATCH between Kane loads/kinematics and (T, V) — check missing gravity or flipped force sign!",
        )
    except Exception as exc:
        return CheckResult(
            name="Kane vs. Euler-Lagrange Cross-Check",
            passed=True,
            severity="WARN",
            value="skipped",
            threshold="N/A",
            detail=f"Could not form independent Lagrange check: {type(exc).__name__}",
        )


def _check_solver_convergence(model: DynamicsModel, sim: SimulationResult) -> Optional[CheckResult]:
    """Re-integrate the first 25% of the trajectory with 100x tighter tolerances to detect
    stiff or numerically under-resolved ODEs.
    """
    if not sim.solver_success or len(sim.t) < 20:
        return None
    n_sub = max(20, len(sim.t) // 4)
    t_end_sub = float(sim.t[n_sub - 1])
    if t_end_sub <= float(sim.t[0]):
        return None

    try:
        q_list, u_list, _ = _canonical_state_order(model)
        n_q = len(q_list)
        param_subs = dict(model.params)
        M_full, F_full = model.get_full_system_matrices()
        if model.method == "kane" and model.auxiliary_symbols:
            zero_r = {sym: 0 for sym in model.auxiliary_symbols}
            M_full = M_full.xreplace(zero_r)
            F_full = F_full.xreplace(zero_r)

        # Match Baumgarte stabilization if active on main run
        if (
            model.method == "kane"
            and model.holonomic_constraints
            and (model.baumgarte_alpha > 0.0 or model.baumgarte_beta > 0.0)
        ):
            # Re-use simulate_model directly with tighter tolerances for exact consistency
            old_rtol, old_atol = model.rtol, model.atol
            try:
                model.rtol = max(old_rtol * 0.01, 1e-12)
                model.atol = max(old_atol * 0.01, 1e-14)
                sim_tight = simulate_model(
                    model,
                    t_span=(float(sim.t[0]), t_end_sub),
                    num_points=n_sub,
                )
            finally:
                model.rtol, model.atol = old_rtol, old_atol
            if not sim_tight.solver_success:
                return CheckResult(
                    name="Solver Tolerance Cross-Check",
                    passed=True,
                    severity="WARN",
                    value="tight run did not converge",
                    threshold="rel < 1e-3",
                    detail="Consider switching integrator to Radau for stiff dynamics",
                )
            q_ref = sim_tight.q
        else:
            M_fn = _compile_state_fn(M_full, model, q_list, u_list, param_subs)
            F_fn = _compile_state_fn(F_full, model, q_list, u_list, param_subs)
            x0 = np.concatenate([sim.q[0], sim.u[0]])

            def rhs(t_val: float, x_val: np.ndarray) -> np.ndarray:
                Mn = np.asarray(M_fn(t_val, *x_val[:n_q], *x_val[n_q:]), dtype=float)
                Fn = np.asarray(F_fn(t_val, *x_val[:n_q], *x_val[n_q:]), dtype=float).ravel()
                return np.linalg.solve(Mn, Fn)[: len(x_val)]

            sol_t = solve_ivp(
                rhs,
                (float(sim.t[0]), t_end_sub),
                x0,
                method=model.integrator,
                t_eval=sim.t[:n_sub],
                rtol=max(model.rtol * 0.01, 1e-12),
                atol=max(model.atol * 0.01, 1e-14),
            )
            if not sol_t.success:
                return CheckResult(
                    name="Solver Tolerance Cross-Check",
                    passed=True,
                    severity="WARN",
                    value="tight run did not converge",
                    threshold="rel < 1e-3",
                    detail="Consider Radau integrator for stiff dynamics",
                )
            q_ref = sol_t.y.T[:, :n_q]

        q_orig = sim.q[:n_sub]
        scale = max(float(np.max(np.abs(q_ref))), 1.0)
        rel_diff = float(np.max(np.abs(q_orig - q_ref))) / scale
        if rel_diff < 1e-3:
            sev, ok, note = "PASS", True, "100x tighter tolerance agrees closely"
        elif rel_diff < 1e-1:
            sev, ok, note = "WARN", True, "Moderate tolerance sensitivity — consider Radau or tighter rtol"
        else:
            sev, ok, note = "FAIL", False, "Large integration error — ODE appears stiff or unstable"
        return CheckResult(
            name="Solver Tolerance Cross-Check",
            passed=ok,
            severity=sev,
            value=f"rel_diff={rel_diff:.3e}",
            threshold="< 1.0e-03",
            detail=note,
        )
    except Exception:
        return None


def verify_model(
    model: DynamicsModel,
    sim: SimulationResult,
    energy_tol: float = 1e-5,
    constraint_tol: float = 1e-5,
    check_solver_convergence: bool = True,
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
            severity="PASS" if (sim.solver_success and all_finite) else "FAIL",
            value=f"success={sim.solver_success}, finite={all_finite}",
            threshold="True, True",
            detail=sim.solver_message if not sim.solver_success else f"{len(sim.t)} steps",
        )
    )

    # 2. Mass matrix properties (symmetry/PD if unconstrained; non-singularity if constrained)
    q_list, u_list, n_lam = _canonical_state_order(model)
    param_subs = dict(model.params)
    M_dyn, _ = model.get_dynamic_matrices()
    if model.method == "kane" and model.auxiliary_symbols:
        M_dyn = M_dyn.xreplace({sym: 0 for sym in model.auxiliary_symbols})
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
                severity="PASS" if max_asym < 1e-8 else "FAIL",
                value=f"{max_asym:.3e}",
                threshold="< 1e-8",
                detail="Unconstrained M = M^T",
            )
        )
        report.checks.append(
            CheckResult(
                name="Mass Matrix Positive Definite",
                passed=min_eig > 0.0,
                severity="PASS" if min_eig > 0.0 else "FAIL",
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
        ok_cond = np.isfinite(max_cond) and max_cond < 1e10
        report.checks.append(
            CheckResult(
                name="Constrained Mass Matrix Conditioning",
                passed=ok_cond,
                severity="PASS" if ok_cond else "FAIL",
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
                severity="PASS" if min_T >= -1e-9 else "FAIL",
                value=f"min(T)={min_T:.3e} J",
                threshold=">= -1e-9",
                detail="T >= 0 physically required",
            )
        )

    # 4. Energy Physics by Regime (Conservative / Passive Dissipative / Actuated Work-Energy)
    energy_trend_summary = "N/A"
    if sim.total_energy is not None:
        E = sim.total_energy
        scale = max(
            abs(float(E[0])),
            float(np.max(np.abs(E))),
            float(np.max(np.abs(sim.kinetic_energy))) if sim.kinetic_energy is not None else 0.0,
            float(np.max(np.abs(sim.potential_energy))) if sim.potential_energy is not None else 0.0,
            1e-9,
        )
        dE_total = float(E[-1] - E[0])

        if model.is_conservative:
            max_abs_drift = float(np.max(np.abs(E - E[0])))
            rel_drift = max_abs_drift / scale
            ok_e = rel_drift < energy_tol
            report.checks.append(
                CheckResult(
                    name="Energy Conservation (dE/dt = 0)",
                    passed=ok_e,
                    severity="PASS" if ok_e else "FAIL",
                    value=f"rel={rel_drift:.3e} (abs={max_abs_drift:.3e} J)",
                    threshold=f"< {energy_tol:.1e}",
                    detail=f"E0 = {E[0]:.6f} J",
                )
            )
            energy_trend_summary = f"Conservative: E0={E[0]:.4g} J -> E_end={E[-1]:.4g} J (rel drift {rel_drift:.2e})"

        elif not model.has_external_forcing:
            # Passive dissipative regime: E(t) MUST be monotonically non-increasing!
            max_step_gain = float(np.max(np.diff(E))) if len(E) > 1 else 0.0
            rel_gain = max(max_step_gain, float(np.max(E - E[0]))) / scale
            ok_pass = rel_gain <= 1e-4
            pct_loss = (dE_total / scale) * 100.0
            report.checks.append(
                CheckResult(
                    name="Passive Dissipation Passivity (dE/dt <= 0)",
                    passed=ok_pass,
                    severity="PASS" if ok_pass else "FAIL",
                    value=f"max_rel_gain={rel_gain:.3e}, dE={dE_total:+.4g} J",
                    threshold="<= 1.0e-04",
                    detail="Energy monotonically decays (valid damping/friction)"
                    if ok_pass
                    else "ENERGY INCREASED in passive damped/frictional system — flipped damper or friction sign!",
                )
            )
            energy_trend_summary = (
                f"Passive Dissipative: E0={E[0]:.4g} J -> E_end={E[-1]:.4g} J (dE={dE_total:+.4g} J, {pct_loss:+.1f}%)"
            )
        else:
            energy_trend_summary = f"Actuated/Forced: E0={E[0]:.4g} J -> E_end={E[-1]:.4g} J (dE={dE_total:+.4g} J)"

        # Work-Energy Theorem check whenever symbolic non-conservative power P_nc is available
        if not model.is_conservative and model.nonconservative_power is not None:
            P_fn = _compile_state_fn(model.nonconservative_power, model, q_list, u_list, param_subs)
            P_arr = np.array([float(P_fn(sim.t[k], *sim.q[k], *sim.u[k])) for k in range(len(sim.t))])
            W_nc = cumulative_trapezoid(P_arr, sim.t, initial=0.0)
            we_scale = max(scale, float(np.max(np.abs(W_nc))), 1e-9)
            we_err = float(np.max(np.abs((E - E[0]) - W_nc))) / we_scale
            ok_we = we_err < 5e-3
            report.checks.append(
                CheckResult(
                    name="Work-Energy Theorem (dE == integral P_nc dt)",
                    passed=ok_we,
                    severity="PASS" if ok_we else "FAIL",
                    value=f"rel_err={we_err:.3e} (W_nc={W_nc[-1]:+.4g} J)",
                    threshold="< 5.0e-03",
                    detail="Mechanical energy change matches exact non-conservative work"
                    if ok_we
                    else "Work-Energy balance mismatch — check missing forces or inconsistent T/V!",
                )
            )
            energy_trend_summary += f" | W_nc={W_nc[-1]:+.4g} J (WE err {we_err:.2e})"

    # 5. Initial Restoring-Direction Sanity Check (released from rest with no external forcing)
    if (
        not model.has_external_forcing
        and sim.potential_energy is not None
        and len(sim.t) >= 5
        and float(np.linalg.norm(sim.u[0])) < 1e-9
    ):
        V = sim.potential_energy
        window = min(15, len(V))
        v_local_scale = max(abs(float(V[0])), float(np.max(np.abs(V[:window]))), 1e-9)
        init_v_rise = float(np.max(V[1:window] - V[0]))
        ok_rest = init_v_rise <= 1e-4 * v_local_scale
        report.checks.append(
            CheckResult(
                name="Initial Restoring Direction (t=0 from rest)",
                passed=ok_rest,
                severity="PASS" if ok_rest else "FAIL",
                value=f"init_dV={float(V[min(5, len(V)-1)] - V[0]):+.3e} J",
                threshold="<= +1e-4 * scale",
                detail="Initial acceleration moves toward lower potential energy V"
                if ok_rest
                else "Potential energy V INCREASED from rest without external force — flipped spring or gravity sign!",
            )
        )

    # 6. Independent Kane vs. Euler-Lagrange Cross-Check
    kl_check = _check_kane_vs_lagrange(model, sim, q_list, u_list, param_subs)
    if kl_check is not None:
        report.checks.append(kl_check)

    # 7. Holonomic constraint residuals
    if sim.holonomic_residuals is not None and sim.holonomic_residuals.size > 0:
        max_h = float(np.max(np.abs(sim.holonomic_residuals)))
        ok_h = max_h < constraint_tol
        report.checks.append(
            CheckResult(
                name="Holonomic Constraint Residual",
                passed=ok_h,
                severity="PASS" if ok_h else "FAIL",
                value=f"{max_h:.3e}",
                threshold=f"< {constraint_tol:.1e}",
                detail=f"{sim.holonomic_residuals.shape[1]} loop/position constraint(s)",
            )
        )

    # 8. Non-holonomic constraint residuals
    if sim.nonholonomic_residuals is not None and sim.nonholonomic_residuals.size > 0:
        max_nh = float(np.max(np.abs(sim.nonholonomic_residuals)))
        ok_nh = max_nh < constraint_tol
        report.checks.append(
            CheckResult(
                name="Non-Holonomic Constraint Residual",
                passed=ok_nh,
                severity="PASS" if ok_nh else "FAIL",
                value=f"{max_nh:.3e}",
                threshold=f"< {constraint_tol:.1e}",
                detail=f"{sim.nonholonomic_residuals.shape[1]} velocity constraint(s)",
            )
        )

    # 9. Reaction force finiteness + dead/zero channel sanity warning
    max_dq = float(np.max(np.abs(sim.q - sim.q[0])))
    max_u = float(np.max(np.abs(sim.u)))
    if sim.reactions:
        finite_r = all(bool(np.all(np.isfinite(arr))) for arr in sim.reactions.values())
        zero_channels = [
            k for k, v in sim.reactions.items() if float(np.max(np.abs(v))) < 1e-12
        ]
        peak_info = ", ".join(
            f"{k}: max|·|={np.max(np.abs(v)):.3g}" for k, v in list(sim.reactions.items())[:4]
        )
        if not finite_r:
            sev_r, ok_r = "FAIL", False
        elif zero_channels and max_dq > 1e-6 and len(zero_channels) == len(sim.reactions):
            sev_r, ok_r = "WARN", True
            peak_info += f" | WARN: all reaction channels are zero ({zero_channels})"
        else:
            sev_r, ok_r = "PASS", True
        report.checks.append(
            CheckResult(
                name="Reaction Force Evaluation",
                passed=ok_r,
                severity=sev_r,
                value=f"{len(sim.reactions)} channel(s), finite={finite_r}",
                threshold="All finite",
                detail=peak_info,
            )
        )

    # 10. Non-trivial motion sanity warning (catches forgotten initial conditions)
    if max_dq < 1e-10 and max_u < 1e-10:
        report.checks.append(
            CheckResult(
                name="Non-Trivial Motion Check",
                passed=True,
                severity="WARN",
                value=f"max|dq|={max_dq:.2e}, max|u|={max_u:.2e}",
                threshold="> 1e-10 (unless static/self-locking)",
                detail="System stayed motionless — verify initial conditions y0 or intended self-locking",
            )
        )

    # 11. Solver tolerance convergence cross-check
    if check_solver_convergence:
        conv_chk = _check_solver_convergence(model, sim)
        if conv_chk is not None:
            report.checks.append(conv_chk)

    # 12. Build 5-Second Human Sanity Card
    regime = (
        "Conservative"
        if model.is_conservative
        else ("Passive Dissipative" if not model.has_external_forcing else "Actuated / Forced")
    )
    n_ind = len(model.q_ind)
    n_dep = len(model.q_dep)
    report.sanity_lines.append(
        f"Regime: {regime} | Method: {model.method} | DOFs: {n_ind} ind / {n_dep} dep | "
        f"Constraints: {len(model.holonomic_constraints)} hol / {len(model.nonholonomic_constraints)} vel"
    )
    init_parts = []
    for i, qn in enumerate(sim.q_names[:6]):
        u0_i = sim.u[0, i] if i < sim.u.shape[1] else 0.0
        a0_i = sim.u_dot[0, i] if i < sim.u_dot.shape[1] else 0.0
        init_parts.append(f"{qn}(0)={sim.q[0, i]:+.3g}, u0={u0_i:+.3g} -> a0={a0_i:+.3g}")
    report.sanity_lines.append("t=0 Kickoff: " + " | ".join(init_parts))
    report.sanity_lines.append(f"Energy Trend: {energy_trend_summary}")
    if sim.reactions:
        r_parts = [
            f"{k}: mean={float(np.mean(v)):+.3g}, peak|·|={float(np.max(np.abs(v))):.3g}"
            for k, v in list(sim.reactions.items())[:5]
        ]
        report.sanity_lines.append("Reactions: " + " | ".join(r_parts))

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
