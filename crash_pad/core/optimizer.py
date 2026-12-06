"""Goal-driven parametric optimizer for Expansion-Type Tube Crash Pads.

Given a shock scenario (e.g., 1000 kg mass subjected to a 10g, 50 ms base
acceleration pulse, or an external impact at v0) and target constraints:
  - Maximum transmitted mass acceleration <= max_accel_g [g] (or max_force_N [N])
  - Maximum usable stroke <= max_stroke_m [m] (no bottoming-out)
  - Structural safety factors: SF_yield, SF_euler, SF_local_buckle, SF_ductility
  - Optional minimum absorbed energy ratio or peak energy limit

Finds optimal tube dimensions (D_i0, t_0, expansion_ratio, cone_angle_deg)
using global Differential Evolution followed by local Nelder-Mead polish.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Literal, Tuple

import numpy as np
from scipy.optimize import differential_evolution, minimize

from crash_pad.core.dynamics import (
    DynamicConfig,
    DynamicResult,
    G_STD,
    PulseSpec,
    simulate_base_acceleration,
    simulate_external_impact,
)
from crash_pad.core.expansion_tube import (
    ExpansionCharacteristics,
    ExpansionTubeAbsorber,
    ExpansionTubeParams,
)
from crash_pad.core.materials import MaterialModel, get_material

ObjectiveType = Literal["min_mass", "min_stroke", "min_peak_g", "balanced"]


@dataclass(frozen=True)
class DesignGoals:
    """User performance & safety constraints for automated crash pad sizing."""

    max_accel_g: float | None = 3.5       # Max allowable transmitted acceleration [g]
    max_force_N: float | None = None      # Optional direct force cap [N]
    max_stroke_m: float = 0.40            # Max allowable stroke / installation space [m]
    max_outer_diameter_m: float | None = None  # Optional spatial envelope cap on expanded OD [m]
    static_load_N: float = 0.0            # Static axial service/deadweight load to support [N]
    min_sf_static_trigger: float = 1.25   # Min F_ss / F_static so static load does not expand pad
    stroke_margin: float = 0.90           # Target utilization <= stroke_margin (e.g. 90% of stroke_length)
    min_sf_yield: float = 1.20            # Min safety factor against unexpanded tube yield
    min_sf_euler: float = 1.50            # Min safety factor against Euler column buckling
    min_sf_local: float = 1.20            # Min safety factor against local shell buckling
    min_sf_ductility: float = 1.20        # Min safety factor against hoop fracture
    objective: ObjectiveType = "min_mass"


@dataclass(frozen=True)
class SpaceEnvelope:
    """Physical installation envelope for space-constrained crash pad recommendation."""

    max_outer_diameter_m: float = 0.120   # Max allowable expanded outer diameter [m]
    max_total_length_m: float = 0.500     # Max total tube axial space [m]
    flange_allowance_m: float = 0.050     # Axial allowance for end plates / clamps [m]

    @property
    def max_stroke_m(self) -> float:
        val = self.max_total_length_m - self.flange_allowance_m
        if val <= 0.02:
            raise ValueError("max_total_length_m must exceed flange_allowance_m by at least 20 mm")
        return val


@dataclass
class RecommendationBundle:
    """Set of space-constrained recommended design candidates across trade-off objectives."""

    any_feasible: bool
    candidates: Dict[str, OptimizationResult]
    diagnosis: str


@dataclass(frozen=True)
class DesignBounds:
    """Search bounds for expansion tube geometry."""

    inner_diameter_m: Tuple[float, float] = (0.040, 0.180)   # 40 mm .. 180 mm
    thickness_m: Tuple[float, float] = (0.0015, 0.010)       # 1.5 mm .. 10 mm
    expansion_ratio: Tuple[float, float] = (0.05, 0.28)      # (D_m - D_i0) / D_i0
    cone_angle_deg: Tuple[float, float] = (8.0, 32.0)        # 8 deg .. 32 deg


@dataclass
class OptimizationResult:
    """Result bundle from goal-driven parametric optimization."""

    feasible: bool
    best_params: ExpansionTubeParams
    characteristics: ExpansionCharacteristics
    dynamic_result: DynamicResult
    objective_value: float
    constraint_violations: Dict[str, float]
    n_evaluations: int
    message: str


def _evaluate_candidate(
    x_vec: np.ndarray,
    *,
    material: MaterialModel,
    goals: DesignGoals,
    dyn_config: DynamicConfig,
    pulse: PulseSpec | None,
    impact_v0: float | None,
    friction: float,
    K_col: float,
    n_parallel: int,
    rate_effect: bool,
    compute_alpha_opt: bool = False,
) -> tuple[float, bool, Dict[str, float], ExpansionTubeParams, ExpansionCharacteristics, DynamicResult]:
    """Evaluate a candidate design vector [D_i0, t_0, radial_exp_ratio, cone_angle_deg]."""
    d_i0, t0, exp_ratio, alpha_deg = [float(v) for v in x_vec]
    d_m = d_i0 * (1.0 + exp_ratio)
    stroke_len = goals.max_stroke_m

    params = ExpansionTubeParams(
        inner_diameter=d_i0,
        thickness=t0,
        mandrel_diameter=d_m,
        cone_angle_deg=alpha_deg,
        stroke_length=stroke_len,
        tube_length=stroke_len + 0.05,
        friction=friction,
        K_col=K_col,
        rate_effect=rate_effect,
        n_parallel=n_parallel,
    )
    absorber = ExpansionTubeAbsorber(params, material=material)
    chars = absorber.characteristics(compute_alpha_opt=compute_alpha_opt)

    if pulse is not None and impact_v0 is None:
        dyn = simulate_base_acceleration(absorber, pulse, dyn_config)
    elif impact_v0 is not None:
        dyn = simulate_external_impact(absorber, impact_v0, dyn_config, force_pulse=pulse)
    else:
        raise ValueError("Provide either pulse (base acceleration) or impact_v0 (external impact)")

    # Normalized constraint violations (<= 0 means satisfied)
    violations: Dict[str, float] = {}
    if goals.max_accel_g is not None:
        violations["max_accel_g"] = max(0.0, (dyn.peak_mass_accel_g - goals.max_accel_g) / goals.max_accel_g)
    if goals.max_force_N is not None:
        violations["max_force_N"] = max(0.0, (dyn.peak_force - goals.max_force_N) / goals.max_force_N)

    allowed_stroke = goals.max_stroke_m * goals.stroke_margin
    violations["max_stroke"] = max(0.0, (dyn.peak_stroke - allowed_stroke) / max(allowed_stroke, 1e-6))
    violations["bottoming_out"] = max(0.0, (dyn.peak_stroke - stroke_len) / max(stroke_len, 1e-6))
    if goals.max_outer_diameter_m is not None:
        expanded_od = 2.0 * (chars.R1 + 0.5 * chars.t1)
        violations["max_outer_diameter"] = max(
            0.0, (expanded_od - goals.max_outer_diameter_m) / goals.max_outer_diameter_m
        )
    if goals.static_load_N > 0.0:
        st = absorber.evaluate_static_load(
            goals.static_load_N, min_sf_trigger=goals.min_sf_static_trigger
        )
        violations["sf_static_trigger"] = max(
            0.0, (goals.min_sf_static_trigger - st.SF_static_trigger) / goals.min_sf_static_trigger
        )
        violations["sf_static_buckle"] = max(0.0, (1.50 - st.SF_static_buckle) / 1.50)
    violations["cone_fits"] = max(0.0, (chars.cone_length - 0.6 * stroke_len) / max(stroke_len, 1e-6))
    violations["sf_yield"] = max(0.0, (goals.min_sf_yield - chars.SF_yield) / goals.min_sf_yield)
    violations["sf_euler"] = max(0.0, (goals.min_sf_euler - chars.SF_euler) / goals.min_sf_euler)
    violations["sf_local"] = max(0.0, (goals.min_sf_local - chars.SF_local_buckle) / goals.min_sf_local)
    violations["sf_ductility"] = max(0.0, (goals.min_sf_ductility - chars.SF_ductility) / goals.min_sf_ductility)

    total_viol = sum(v * v + 10.0 * v for v in violations.values())
    feasible = all(v <= 1e-5 for v in violations.values()) and (not dyn.bottomed_out)

    # Objective metric
    if goals.objective == "min_mass":
        obj = chars.tube_mass
    elif goals.objective == "min_stroke":
        obj = dyn.peak_stroke
    elif goals.objective == "min_peak_g":
        obj = dyn.peak_mass_accel_g
    elif goals.objective == "balanced":
        ref_g = goals.max_accel_g if goals.max_accel_g else 5.0
        obj = (
            0.40 * (chars.tube_mass / 10.0)
            + 0.35 * (dyn.peak_stroke / goals.max_stroke_m)
            + 0.25 * (dyn.peak_mass_accel_g / ref_g)
        )
    else:
        raise ValueError(f"Unknown objective: {goals.objective}")

    penalized = obj + 1e4 * total_viol
    return penalized, feasible, violations, params, chars, dyn


def optimize_expansion_tube(
    *,
    goals: DesignGoals,
    dyn_config: DynamicConfig,
    pulse: PulseSpec | None = None,
    impact_v0: float | None = None,
    material: MaterialModel | str = "S235_mild_steel",
    bounds: DesignBounds = DesignBounds(),
    friction: float = 0.12,
    K_col: float = 1.0,
    n_parallel: int = 1,
    rate_effect: bool = True,
    seed: int = 42,
    maxiter: int = 35,
    popsize: int = 10,
) -> OptimizationResult:
    """Optimize expansion-tube dimensions for the given shock scenario and design goals."""
    mat = get_material(material) if isinstance(material, str) else material
    scipy_bounds = [
        bounds.inner_diameter_m,
        bounds.thickness_m,
        bounds.expansion_ratio,
        bounds.cone_angle_deg,
    ]

    eval_counter = [0]

    def objective_fn(x_vec: np.ndarray) -> float:
        eval_counter[0] += 1
        x_clamped = np.array([
            np.clip(x_vec[i], scipy_bounds[i][0], scipy_bounds[i][1]) for i in range(4)
        ])
        try:
            pen, *_ = _evaluate_candidate(
                x_clamped,
                material=mat,
                goals=goals,
                dyn_config=dyn_config,
                pulse=pulse,
                impact_v0=impact_v0,
                friction=friction,
                K_col=K_col,
                n_parallel=n_parallel,
                rate_effect=rate_effect,
                compute_alpha_opt=False,
            )
            return pen
        except ValueError:
            return 1e9

    de_res = differential_evolution(
        objective_fn,
        bounds=scipy_bounds,
        seed=seed,
        maxiter=maxiter,
        popsize=popsize,
        tol=1e-3,
        polish=False,
        updating="deferred",
    )

    nm_res = minimize(
        objective_fn,
        de_res.x,
        method="Nelder-Mead",
        bounds=scipy_bounds,
        options={"maxiter": 80, "xatol": 1e-4, "fatol": 1e-4},
    )

    best_x = nm_res.x if nm_res.fun <= de_res.fun else de_res.x
    best_x = np.array([
        np.clip(best_x[i], scipy_bounds[i][0], scipy_bounds[i][1]) for i in range(4)
    ])

    pen, feasible, violations, params, chars, dyn = _evaluate_candidate(
        best_x,
        material=mat,
        goals=goals,
        dyn_config=dyn_config,
        pulse=pulse,
        impact_v0=impact_v0,
        friction=friction,
        K_col=K_col,
        n_parallel=n_parallel,
        rate_effect=rate_effect,
        compute_alpha_opt=True,
    )
    msg = (
        "Feasible optimal design found satisfying all acceleration, stroke, and buckling constraints."
        if feasible
        else "No strictly feasible design within bounds; returned minimum-violation design. "
        "Consider increasing max_stroke_m, n_parallel, or relaxing max_accel_g."
    )

    return OptimizationResult(
        feasible=feasible,
        best_params=params,
        characteristics=chars,
        dynamic_result=dyn,
        objective_value=float(pen),
        constraint_violations=violations,
        n_evaluations=eval_counter[0],
        message=msg,
    )


def recommend_designs(
    *,
    envelope: SpaceEnvelope,
    dyn_config: DynamicConfig,
    pulse: PulseSpec | None = None,
    impact_v0: float | None = None,
    max_accel_g: float = 3.5,
    max_force_N: float | None = None,
    static_load_N: float = 0.0,
    min_sf_static_trigger: float = 1.25,
    material: MaterialModel | str = "S235_mild_steel",
    friction: float = 0.12,
    K_col: float = 1.0,
    n_parallel: int = 1,
    rate_effect: bool = True,
    maxiter: int = 25,
    popsize: int = 8,
    seed: int = 42,
) -> RecommendationBundle:
    """Generate 3 space-constrained recommended designs (min_mass, min_stroke, min_peak_g)."""
    d_max_inner = max(0.025, envelope.max_outer_diameter_m * 0.86)
    d_min_inner = min(0.030, d_max_inner * 0.5)
    bounds = DesignBounds(
        inner_diameter_m=(d_min_inner, d_max_inner),
        thickness_m=(0.0012, min(0.009, d_max_inner * 0.12)),
        expansion_ratio=(0.05, 0.26),
        cone_angle_deg=(9.0, 30.0),
    )

    candidates: Dict[str, OptimizationResult] = {}
    for idx, obj in enumerate(("min_mass", "min_stroke", "min_peak_g")):
        goals = DesignGoals(
            max_accel_g=max_accel_g,
            max_force_N=max_force_N,
            max_stroke_m=envelope.max_stroke_m,
            max_outer_diameter_m=envelope.max_outer_diameter_m,
            static_load_N=static_load_N,
            min_sf_static_trigger=min_sf_static_trigger,
            stroke_margin=0.90,
            objective=obj,  # type: ignore[arg-type]
        )
        candidates[obj] = optimize_expansion_tube(
            goals=goals,
            dyn_config=dyn_config,
            pulse=pulse,
            impact_v0=impact_v0,
            material=material,
            bounds=bounds,
            friction=friction,
            K_col=K_col,
            n_parallel=n_parallel,
            rate_effect=rate_effect,
            seed=seed + idx * 17,
            maxiter=maxiter,
            popsize=popsize,
        )

    any_feasible = any(c.feasible for c in candidates.values())
    if any_feasible:
        diagnosis = (
            f"Feasible designs found within OD <= {envelope.max_outer_diameter_m*1e3:.0f} mm, "
            f"Length <= {envelope.max_total_length_m*1e3:.0f} mm for target <= {max_accel_g:.2f} g."
        )
    else:
        diagnosis = (
            f"No strictly feasible design inside OD <= {envelope.max_outer_diameter_m*1e3:.0f} mm, "
            f"Length <= {envelope.max_total_length_m*1e3:.0f} mm for target <= {max_accel_g:.2f} g. "
            "Increase allowed length/OD, adjust n_parallel, or relax target max_accel_g."
        )
    return RecommendationBundle(
        any_feasible=any_feasible,
        candidates=candidates,
        diagnosis=diagnosis,
    )
