"""Numerical ODE simulation, acceleration/reaction extraction, and modal linearization."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import sympy as sp
from scipy.integrate import solve_ivp
from scipy.optimize import root

from .model import DynamicsModel


@dataclass
class SimulationResult:
    """Container for time-domain simulation trajectories and derived diagnostics."""

    t: np.ndarray
    q_names: List[str]
    u_names: List[str]
    q: np.ndarray            # shape (N_t, n_q)
    u: np.ndarray            # shape (N_t, n_u)
    q_dot: np.ndarray        # shape (N_t, n_q)
    u_dot: np.ndarray        # shape (N_t, n_u)
    kinetic_energy: Optional[np.ndarray] = None
    potential_energy: Optional[np.ndarray] = None
    total_energy: Optional[np.ndarray] = None
    reactions: Dict[str, np.ndarray] = field(default_factory=dict)
    observables: Dict[str, np.ndarray] = field(default_factory=dict)
    holonomic_residuals: Optional[np.ndarray] = None      # shape (N_t, n_h)
    nonholonomic_residuals: Optional[np.ndarray] = None   # shape (N_t, n_nh)
    solver_success: bool = True
    solver_message: str = ""
    params_used: Dict[str, float] = field(default_factory=dict)
    y0_used: Dict[str, float] = field(default_factory=dict)


def _canonical_state_order(model: DynamicsModel) -> Tuple[List[Any], List[Any], int]:
    """Return (q_list, u_list, n_lam) matching the exact ordering of M_full / F_full."""
    t_sym = model.t
    if model.method == "kane" and model.kane is not None:
        q_list = list(model.kane.q)
        u_list = list(model.kane.u)
        return q_list, u_list, 0
    if model.method == "lagrange" and model.lagrange is not None:
        q_list = list(model.lagrange.q)
        u_list = [qi.diff(t_sym) for qi in q_list]
        n_lam = len(model.lagrange.lam_vec) if getattr(model.lagrange, "lam_vec", None) is not None else 0
        return q_list, u_list, n_lam
    raise ValueError("Invalid DynamicsModel: missing kane or lagrange object.")


def _make_dummy_subs(
    q_list: List[Any],
    u_list: List[Any],
    t_sym: sp.Symbol,
    include_udot: bool = False,
    aux_syms: Optional[List[sp.Symbol]] = None,
) -> Tuple[Dict[Any, sp.Symbol], List[sp.Symbol], List[sp.Symbol], List[sp.Symbol], List[sp.Symbol]]:
    """Build safe Symbol substitutions for dynamicsymbols and their derivatives."""
    q_dummies = [sp.Symbol(f"_q{i}") for i in range(len(q_list))]
    u_dummies = [sp.Symbol(f"_u{i}") for i in range(len(u_list))]
    udot_dummies = [sp.Symbol(f"_ud{i}") for i in range(len(u_list))] if include_udot else []
    aux_dummies = [sp.Symbol(f"_aux{i}") for i in range(len(aux_syms or []))]

    subs: Dict[Any, sp.Symbol] = {}
    # Order matters: substitute higher derivatives first!
    if include_udot:
        for ui, ud_sym in zip(u_list, udot_dummies):
            subs[ui.diff(t_sym)] = ud_sym
    for ui, u_sym in zip(u_list, u_dummies):
        subs[ui] = u_sym
    for qi, q_sym in zip(q_list, q_dummies):
        subs[qi] = q_sym
    if aux_syms:
        for ai, a_sym in zip(aux_syms, aux_dummies):
            subs[ai] = a_sym
    return subs, q_dummies, u_dummies, udot_dummies, aux_dummies


def _preprocess_expr(expr: Any, model: DynamicsModel, param_subs: Dict[sp.Symbol, float]) -> Any:
    """Substitute kinematic differential equations (for Kane), zero out auxiliary speeds
    and their derivatives (which can remain in differentiated velocity constraints), and
    substitute numerical parameters.
    """
    res = expr
    if model.method == "kane" and model.kane is not None:
        kd_map = model.kane.kindiffdict()
        if kd_map:
            res = res.xreplace(kd_map)
        u_aux_mat = getattr(model.kane, "_uaux", None)
        if u_aux_mat is not None and len(u_aux_mat) > 0:
            t_sym = model.t
            u_aux_list = list(u_aux_mat)
            # Substitute derivatives of auxiliary speeds first, then auxiliary speeds themselves
            aux_zero = {ua.diff(t_sym): 0 for ua in u_aux_list}
            res = res.xreplace(aux_zero)
            res = res.xreplace({ua: 0 for ua in u_aux_list})
    if param_subs:
        res = res.subs(param_subs)
    return res


def _compile_state_fn(
    expr: Any,
    model: DynamicsModel,
    q_list: List[Any],
    u_list: List[Any],
    param_subs: Dict[sp.Symbol, float],
    include_udot: bool = False,
    aux_syms: Optional[List[sp.Symbol]] = None,
) -> Callable[..., Any]:
    """Compile a SymPy expression or Matrix into a fast numpy callable using CSE."""
    t_sym = model.t
    clean = _preprocess_expr(expr, model, param_subs)
    subs, q_dum, u_dum, ud_dum, aux_dum = _make_dummy_subs(
        q_list, u_list, t_sym, include_udot=include_udot, aux_syms=aux_syms
    )
    # Apply substitutions carefully: derivative substitutions first, then symbols
    if include_udot:
        udot_subs = {ui.diff(t_sym): ud for ui, ud in zip(u_list, ud_dum)}
        clean = clean.xreplace(udot_subs)
    u_subs = {ui: us for ui, us in zip(u_list, u_dum)}
    q_subs = {qi: qs for qi, qs in zip(q_list, q_dum)}
    clean = clean.xreplace(u_subs).xreplace(q_subs)
    if aux_syms:
        a_subs = {ai: ad for ai, ad in zip(aux_syms, aux_dum)}
        clean = clean.xreplace(a_subs)

    args = [t_sym] + q_dum + u_dum + ud_dum + aux_dum
    return sp.lambdify(args, clean, modules="numpy", cse=True)


def solve_consistent_initial_state(
    model: DynamicsModel,
    q_list: List[Any],
    u_list: List[Any],
    param_subs: Dict[sp.Symbol, float],
    y0_override: Optional[Dict[Any, float]] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """Build initial (q0, u0), automatically projecting dependent coordinates/speeds
    onto holonomic and non-holonomic constraints if any exist.
    """
    y0_map = dict(model.y0)
    if y0_override:
        y0_map.update(y0_override)

    q0 = np.array([float(y0_map.get(qi, 0.0)) for qi in q_list], dtype=float)
    u0 = np.array([float(y0_map.get(ui, 0.0)) for ui in u_list], dtype=float)
    t0 = float(model.t_span[0])

    # Project dependent holonomic coordinates q_dep if holonomic constraints are given
    if model.holonomic_constraints and model.q_dep:
        dep_q_idx = [q_list.index(qd) for qd in model.q_dep]
        fh_vec = sp.Matrix(model.holonomic_constraints)
        fh_fn = _compile_state_fn(fh_vec, model, q_list, u_list, param_subs)

        def res_q(q_dep_vals: np.ndarray) -> np.ndarray:
            q_try = q0.copy()
            for k, idx in enumerate(dep_q_idx):
                q_try[idx] = q_dep_vals[k]
            return np.asarray(fh_fn(t0, *q_try, *u0), dtype=float).ravel()

        sol_q = root(res_q, q0[dep_q_idx], tol=1e-12)
        if sol_q.success and np.linalg.norm(sol_q.fun, ord=np.inf) < 1e-8:
            for k, idx in enumerate(dep_q_idx):
                q0[idx] = sol_q.x[k]

    # Project dependent speeds u_dep onto velocity constraints (non-holonomic or d/dt(holonomic))
    vel_cons: List[sp.Expr] = []
    if model.nonholonomic_constraints:
        vel_cons.extend(model.nonholonomic_constraints)
    elif model.holonomic_constraints:
        for h_eq in model.holonomic_constraints:
            vel_cons.append(h_eq.diff(model.t))

    if vel_cons and model.u_dep:
        dep_u_idx = [u_list.index(ud) for ud in model.u_dep]
        fv_vec = sp.Matrix(vel_cons)
        fv_fn = _compile_state_fn(fv_vec, model, q_list, u_list, param_subs)

        def res_u(u_dep_vals: np.ndarray) -> np.ndarray:
            u_try = u0.copy()
            for k, idx in enumerate(dep_u_idx):
                u_try[idx] = u_dep_vals[k]
            return np.asarray(fv_fn(t0, *q0, *u_try), dtype=float).ravel()[: len(dep_u_idx)]

        sol_u = root(res_u, u0[dep_u_idx], tol=1e-12)
        if sol_u.success and np.linalg.norm(sol_u.fun, ord=np.inf) < 1e-8:
            for k, idx in enumerate(dep_u_idx):
                u0[idx] = sol_u.x[k]

    return q0, u0


def simulate_model(
    model: DynamicsModel,
    params_override: Optional[Dict[sp.Symbol, float]] = None,
    y0_override: Optional[Dict[Any, float]] = None,
    t_span: Optional[Tuple[float, float]] = None,
    num_points: Optional[int] = None,
) -> SimulationResult:
    """Integrate the symbolic dynamics model and evaluate accelerations, energies,
    constraint residuals, reaction forces, and observables.
    """
    q_list, u_list, n_lam = _canonical_state_order(model)
    n_q = len(q_list)
    n_u = len(u_list)

    param_subs = dict(model.params)
    if params_override:
        param_subs.update(params_override)

    M_full, F_full = model.get_full_system_matrices()

    # Optional Baumgarte stabilization for holonomic closed-loop Kane models
    if (
        model.method == "kane"
        and model.holonomic_constraints
        and (model.baumgarte_alpha > 0.0 or model.baumgarte_beta > 0.0)
    ):
        n_h = len(model.holonomic_constraints)
        # In KanesMethod, the last n_h rows of M_full / F_full correspond to differentiated
        # velocity constraints (corresponding to q_dep / holonomic constraints)
        alpha = float(model.baumgarte_alpha)
        beta = float(model.baumgarte_beta)
        F_full = F_full.copy()
        kd_map = model.kane.kindiffdict() if model.kane is not None else {}
        t_sym = model.t
        start_row = M_full.rows - n_h
        for i, h_eq in enumerate(model.holonomic_constraints):
            h_dot = h_eq.diff(t_sym).xreplace(kd_map)
            # Acceleration constraint in SymPy is written M_row * u_dot = F_row (i.e. h_ddot = 0 -> M_row*u_dot - F_row = 0)
            # Determine sign of M_row * u_dot vs h_ddot
            h_ddot = h_dot.diff(t_sym).xreplace(kd_map)
            # Compare coefficient of first u_dot that appears in both
            sign = 1
            for j, uj in enumerate(u_list):
                c_sym = sp.simplify(h_ddot.coeff(uj.diff(t_sym)))
                c_mat = sp.simplify(M_full[start_row + i, n_q + j])
                if c_sym != 0 and c_mat != 0:
                    ratio = sp.simplify(c_mat / c_sym)
                    if ratio.is_number and float(ratio) < 0:
                        sign = -1
                    break
            # We want h_ddot + 2*alpha*h_dot + beta^2*h = 0
            # => sign * (M_row * u_dot - F_row) + 2*alpha*h_dot + beta^2*h = 0
            # => M_row * u_dot = F_row - sign * (2*alpha*h_dot + beta^2*h)
            F_full[start_row + i, 0] = F_full[start_row + i, 0] - sign * (
                2.0 * alpha * h_dot + (beta**2) * h_eq
            )

    # In Kane's method, unsimplified fractions of workless auxiliary reaction symbols can remain
    # in M_full / F_full even though their net coefficient is identically zero.
    # Safely zero them out in M_full / F_full (auxiliary_eqs keeps them intact!).
    if model.method == "kane" and model.auxiliary_symbols:
        zero_aux_reactions = {sym: 0 for sym in model.auxiliary_symbols}
        M_full = M_full.xreplace(zero_aux_reactions)
        F_full = F_full.xreplace(zero_aux_reactions)

    M_fn = _compile_state_fn(M_full, model, q_list, u_list, param_subs)
    F_fn = _compile_state_fn(F_full, model, q_list, u_list, param_subs)

    q0, u0 = solve_consistent_initial_state(model, q_list, u_list, param_subs, y0_override)
    x0 = np.concatenate([q0, u0])

    span = t_span or model.t_span
    n_pts = num_points or model.num_points
    t_eval = np.linspace(span[0], span[1], n_pts)

    def eval_xdot_and_lam(t_val: float, x_val: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        q_val = x_val[:n_q]
        u_val = x_val[n_q:]
        M_num = np.asarray(M_fn(t_val, *q_val, *u_val), dtype=float)
        F_num = np.asarray(F_fn(t_val, *q_val, *u_val), dtype=float).ravel()
        sol = np.linalg.solve(M_num, F_num)
        xdot = sol[: n_q + n_u]
        lam = sol[n_q + n_u :] if n_lam > 0 else np.empty(0)
        return xdot, lam

    def rhs(t_val: float, x_val: np.ndarray) -> np.ndarray:
        xdot, _ = eval_xdot_and_lam(t_val, x_val)
        return xdot

    sol = solve_ivp(
        rhs,
        span,
        x0,
        method=model.integrator,
        t_eval=t_eval,
        rtol=model.rtol,
        atol=model.atol,
    )

    t_arr = sol.t
    X = sol.y.T  # shape (N_t, n_q + n_u)
    N_t = len(t_arr)
    q_arr = X[:, :n_q]
    u_arr = X[:, n_q:]
    q_dot_arr = np.zeros_like(q_arr)
    u_dot_arr = np.zeros_like(u_arr)
    lam_arr = np.zeros((N_t, n_lam)) if n_lam > 0 else None

    for k in range(N_t):
        xdot_k, lam_k = eval_xdot_and_lam(t_arr[k], X[k])
        q_dot_arr[k] = xdot_k[:n_q]
        u_dot_arr[k] = xdot_k[n_q:]
        if lam_arr is not None:
            lam_arr[k] = lam_k

    # Energies
    T_arr = None
    V_arr = None
    E_arr = None
    if model.kinetic_energy is not None:
        T_fn = _compile_state_fn(model.kinetic_energy, model, q_list, u_list, param_subs)
        T_arr = np.array([float(T_fn(t_arr[k], *q_arr[k], *u_arr[k])) for k in range(N_t)])
    if model.potential_energy is not None:
        V_fn = _compile_state_fn(model.potential_energy, model, q_list, u_list, param_subs)
        V_arr = np.array([float(V_fn(t_arr[k], *q_arr[k], *u_arr[k])) for k in range(N_t)])
    if T_arr is not None and V_arr is not None:
        E_arr = T_arr + V_arr

    # Reaction forces via Kane auxiliary equations
    reactions_out: Dict[str, np.ndarray] = {}
    aux_values = np.zeros((N_t, len(model.auxiliary_symbols)))
    aux_sys = model.get_auxiliary_linear_system()
    if aux_sys is not None:
        A_aux_sym, b_aux_sym = aux_sys
        A_aux_fn = _compile_state_fn(A_aux_sym, model, q_list, u_list, param_subs, include_udot=True)
        b_aux_fn = _compile_state_fn(b_aux_sym, model, q_list, u_list, param_subs, include_udot=True)
        for k in range(N_t):
            A_k = np.asarray(A_aux_fn(t_arr[k], *q_arr[k], *u_arr[k], *u_dot_arr[k]), dtype=float)
            b_k = np.asarray(b_aux_fn(t_arr[k], *q_arr[k], *u_arr[k], *u_dot_arr[k]), dtype=float).ravel()
            r_k = np.linalg.solve(A_k, b_k)
            aux_values[k] = r_k
        for idx, sym in enumerate(model.auxiliary_symbols):
            reactions_out[str(sym)] = aux_values[:, idx]

    # Lagrange multipliers if present
    if lam_arr is not None and model.lagrange is not None:
        for idx, lsym in enumerate(list(model.lagrange.lam_vec)):
            reactions_out[str(lsym)] = lam_arr[:, idx]

    # Explicit reaction expressions (may depend on q, u, u_dot, and auxiliary symbols)
    for r_name, r_expr in model.reactions.items():
        r_fn = _compile_state_fn(
            r_expr,
            model,
            q_list,
            u_list,
            param_subs,
            include_udot=True,
            aux_syms=model.auxiliary_symbols,
        )
        reactions_out[r_name] = np.array(
            [
                float(r_fn(t_arr[k], *q_arr[k], *u_arr[k], *u_dot_arr[k], *aux_values[k]))
                for k in range(N_t)
            ]
        )

    # Observables
    obs_out: Dict[str, np.ndarray] = {}
    for o_name, o_expr in model.observables.items():
        o_fn = _compile_state_fn(
            o_expr,
            model,
            q_list,
            u_list,
            param_subs,
            include_udot=True,
            aux_syms=model.auxiliary_symbols,
        )
        obs_out[o_name] = np.array(
            [
                float(o_fn(t_arr[k], *q_arr[k], *u_arr[k], *u_dot_arr[k], *aux_values[k]))
                for k in range(N_t)
            ]
        )

    # Constraint residuals
    hol_res = None
    if model.holonomic_constraints:
        fh_fn = _compile_state_fn(
            sp.Matrix(model.holonomic_constraints), model, q_list, u_list, param_subs
        )
        hol_res = np.array(
            [np.asarray(fh_fn(t_arr[k], *q_arr[k], *u_arr[k]), dtype=float).ravel() for k in range(N_t)]
        )

    nh_res = None
    if model.nonholonomic_constraints:
        fnh_fn = _compile_state_fn(
            sp.Matrix(model.nonholonomic_constraints), model, q_list, u_list, param_subs
        )
        nh_res = np.array(
            [np.asarray(fnh_fn(t_arr[k], *q_arr[k], *u_arr[k]), dtype=float).ravel() for k in range(N_t)]
        )

    return SimulationResult(
        t=t_arr,
        q_names=[str(q).replace("(t)", "") for q in q_list],
        u_names=[str(u).replace("(t)", "") for u in u_list],
        q=q_arr,
        u=u_arr,
        q_dot=q_dot_arr,
        u_dot=u_dot_arr,
        kinetic_energy=T_arr,
        potential_energy=V_arr,
        total_energy=E_arr,
        reactions=reactions_out,
        observables=obs_out,
        holonomic_residuals=hol_res,
        nonholonomic_residuals=nh_res,
        solver_success=bool(sol.success),
        solver_message=str(sol.message),
        params_used={str(k): float(v) for k, v in param_subs.items()},
        y0_used={
            **{str(q).replace("(t)", ""): float(v) for q, v in zip(q_list, q0)},
            **{str(u).replace("(t)", ""): float(v) for u, v in zip(u_list, u0)},
        },
    )


def linearize_and_modal(
    model: DynamicsModel,
    op_point: Optional[Dict[Any, float]] = None,
    params_override: Optional[Dict[sp.Symbol, float]] = None,
    eps: float = 1e-6,
) -> Dict[str, Any]:
    """Linearize a Kane or Lagrange model around an operating point and compute eigenvalues,
    natural frequencies (rad/s & Hz), and damping ratios.

    For unconstrained models without auxiliary speeds, uses SymPy's analytical `.linearize()`.
    For constrained closed-loop or auxiliary-speed models, projects perturbations onto the
    constraint manifold and computes the exact reduced-order state Jacobian on (q_ind, u_ind).
    """
    param_subs = dict(model.params)
    if params_override:
        param_subs.update(params_override)

    eq_pt = dict(op_point or model.equilibrium or {})
    if not eq_pt:
        raise ValueError("Provide an operating point `op_point` or set `model.equilibrium`.")

    use_symbolic = (
        not model.q_dep
        and not model.u_dep
        and not model.auxiliary_symbols
        and not model.holonomic_constraints
    )

    if use_symbolic:
        full_op = {**param_subs, **eq_pt}
        if model.method == "kane" and model.kane is not None:
            lin_out = model.kane.linearize(A_and_B=True, op_point=full_op)
            A_sym = lin_out[0]
        elif model.method == "lagrange" and model.lagrange is not None:
            lin_out = model.lagrange.linearize(A_and_B=True, op_point=full_op)
            A_sym = lin_out[0]
        else:
            raise ValueError("Linearization requires a valid Kane or Lagrange model.")
        A_num = np.array(A_sym.evalf(), dtype=float)
    else:
        q_list, u_list, _ = _canonical_state_order(model)
        M_full, F_full = model.get_full_system_matrices()
        if model.method == "kane" and model.auxiliary_symbols:
            zero_r = {sym: 0 for sym in model.auxiliary_symbols}
            M_full = M_full.xreplace(zero_r)
            F_full = F_full.xreplace(zero_r)
        M_fn = _compile_state_fn(M_full, model, q_list, u_list, param_subs)
        F_fn = _compile_state_fn(F_full, model, q_list, u_list, param_subs)

        q_ind = model.q_ind
        u_ind = model.u_ind
        q_ind_idx = [q_list.index(s) for s in q_ind]
        u_ind_idx = [u_list.index(s) for s in u_ind]
        n_q = len(q_list)
        n_ind_q = len(q_ind)
        n_ind_u = len(u_ind)
        n_red = n_ind_q + n_ind_u

        q_eq, u_eq = solve_consistent_initial_state(model, q_list, u_list, param_subs, eq_pt)
        x_red_eq = np.concatenate([q_eq[q_ind_idx], u_eq[u_ind_idx]])

        def eval_red_rhs(x_red: np.ndarray) -> np.ndarray:
            ov = {s: float(v) for s, v in zip(q_list, q_eq)}
            ov.update({s: float(v) for s, v in zip(u_list, u_eq)})
            for k, sym in enumerate(q_ind):
                ov[sym] = float(x_red[k])
            for k, sym in enumerate(u_ind):
                ov[sym] = float(x_red[n_ind_q + k])
            q_c, u_c = solve_consistent_initial_state(model, q_list, u_list, param_subs, ov)
            M_n = np.asarray(M_fn(0.0, *q_c, *u_c), dtype=float)
            F_n = np.asarray(F_fn(0.0, *q_c, *u_c), dtype=float).ravel()
            xdot_full = np.linalg.solve(M_n, F_n)
            return np.concatenate([xdot_full[q_ind_idx], xdot_full[[n_q + i for i in u_ind_idx]]])

        A_num = np.zeros((n_red, n_red), dtype=float)
        for j in range(n_red):
            dx = np.zeros(n_red, dtype=float)
            dx[j] = eps
            A_num[:, j] = (eval_red_rhs(x_red_eq + dx) - eval_red_rhs(x_red_eq - dx)) / (2.0 * eps)

    eigvals, eigvecs = np.linalg.eig(A_num)

    modes = []
    for ev in eigvals:
        wn = float(np.abs(ev))
        zeta = float(-np.real(ev) / wn) if wn > 1e-12 else 0.0
        modes.append(
            {
                "eigenvalue": complex(ev),
                "wn_rad_s": wn,
                "fn_hz": wn / (2.0 * np.pi),
                "damping_ratio": zeta,
            }
        )

    return {
        "A": A_num,
        "eigenvalues": eigvals,
        "eigenvectors": eigvecs,
        "modes": modes,
    }
