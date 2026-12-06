"""Analytical mechanics of an Expansion-Type Tube Crash Pad (Expanding Tube Absorber).

Theory summary (SI units):
  A rigid conical-cylindrical mandrel (final outer radius r_m, semi-cone angle alpha)
  is forced axially into a ductile circular tube (initial inner radius r_i0, wall
  thickness t_0, initial mean radius R_0 = r_i0 + t_0 / 2).

  1. Hoop expansion + Coulomb cone friction (exact thin-walled slab equilibrium ODE):
       Normal balance on cone:     p * r = sigma_theta * t_0 * cos(alpha)
       Meridional balance on cone: -d(r * t_0 * sigma_s) = sigma_theta * t_0 * (1 + B) dr
       Yield criterion (Tresca):   sigma_theta + sigma_s = lambda_y * sigma_0
       with B = mu * cot(alpha) and free-end BC sigma_s(R_1) = 0:
         sigma_s(R_0) = lambda_y * sigma_0 * ((1 + B) / B) * (1 - (R_0 / R_1)**B)
         F_hoop_fric  = 2 * pi * R_0 * t_0 * sigma_s(R_0)
       Limit B -> 0 recovers exact pure hoop plastic work:
         F_hoop       = 2 * pi * R_0 * t_0 * lambda_y * sigma_0 * ln(R_1 / R_0)

  2. Meridional bending & unbending at cone entry (R_0) and exit (R_1):
       Full plastic moment per unit circumference: M_p = lambda_y * sigma_0 * t_0^2 / 4
       Characteristic plastic shell bending length: l_b = sqrt(R_m * t_0)
       Smooth geometric ramp factor for small expansion steps Delta_R = R_1 - R_0:
         psi = (Delta_R / sqrt(Delta_R^2 + (l_b * sin(alpha/2))^2)) * sin(alpha/2)
         F_bend = 2 * pi * (R_0 + R_1) * M_p * (2 * psi / l_b)
       Exact limits:
         - alpha -> 0: F_bend -> 0
         - Delta_R -> 0: F_bend -> 0
         - alpha -> pi (180 deg free inversion): F_bend -> 2*pi*lambda_y*sigma_0*t_0*sqrt(R_m*t_0)
           (recovers Guist & Marble 1966 classic tube inversion formula).

  3. Structural feasibility checks (must hold for stable expansion rather than collapse):
       - Unexpanded tube axial yield:  SF_yield = (2*pi*R_0*t_0*sigma_y) / F_ss
       - Global Euler column buckling: SF_euler = (pi^2 * E * I / (K_col * L_tube)^2) / F_ss
       - Local shell wrinkling:        SF_local = P_cr_local / F_ss
       - Hoop fracture ductility:      SF_ductility = eps_fracture / ln(R_1 / R_0)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Dict, Literal, Tuple

import numpy as np
from scipy.optimize import minimize_scalar

from crash_pad.core.base_absorber import BaseEnergyAbsorber
from crash_pad.core.materials import MaterialModel, get_material

YieldCriterion = Literal["tresca", "von_mises"]
ThinningModel = Literal["constant", "intermediate"]


@dataclass(frozen=True)
class ExpansionTubeParams:
    """Geometric, interface, and modeling parameters for an expansion-type tube pad.

    All lengths in meters [m], angle in degrees [deg], friction dimensionless [-].
    """

    inner_diameter: float          # Initial tube inner diameter D_i0 [m]
    thickness: float               # Initial tube wall thickness t_0 [m]
    mandrel_diameter: float        # Expanded mandrel cylindrical outer diameter D_m [m]
    cone_angle_deg: float          # Mandrel taper semi-cone angle alpha [deg]
    stroke_length: float           # Usable expansion stroke L_stroke [m]
    tube_length: float | None = None  # Total free tube length L_tube [m] (default: stroke + clamp)
    friction: float = 0.12         # Coulomb friction coefficient mu [-]
    K_col: float = 1.0             # Effective buckling length factor (1.0=pinned/guided, 0.5=fixed-fixed)
    yield_criterion: YieldCriterion = "tresca"
    thinning_model: ThinningModel = "constant"
    rate_effect: bool = True       # Include Cowper-Symonds dynamic strain-rate amplification
    n_parallel: int = 1            # Number of identical parallel tubes sharing the load

    def __post_init__(self) -> None:
        if self.inner_diameter <= 0:
            raise ValueError("inner_diameter must be > 0")
        if self.thickness <= 0:
            raise ValueError("thickness must be > 0")
        if self.mandrel_diameter <= self.inner_diameter:
            raise ValueError(
                f"mandrel_diameter ({self.mandrel_diameter}) must exceed "
                f"inner_diameter ({self.inner_diameter})"
            )
        if not (1.0 <= self.cone_angle_deg <= 75.0):
            raise ValueError(
                f"cone_angle_deg must be within [1, 75] deg, got {self.cone_angle_deg}"
            )
        if self.stroke_length <= 0:
            raise ValueError("stroke_length must be > 0")
        if self.tube_length is not None and self.tube_length < self.stroke_length:
            raise ValueError("tube_length must be >= stroke_length")
        if self.friction < 0:
            raise ValueError("friction coefficient mu must be >= 0")
        if self.K_col <= 0:
            raise ValueError("K_col must be > 0")
        if self.n_parallel < 1:
            raise ValueError("n_parallel must be >= 1")

    @property
    def effective_tube_length(self) -> float:
        """Total unexpanded tube length [m] (defaults to stroke_length + 0.05 m margin)."""
        if self.tube_length is not None:
            return self.tube_length
        return self.stroke_length + 0.05

    @property
    def r_i0(self) -> float:
        return 0.5 * self.inner_diameter

    @property
    def r_o0(self) -> float:
        return self.r_i0 + self.thickness

    @property
    def R0(self) -> float:
        return self.r_i0 + 0.5 * self.thickness

    @property
    def r_m(self) -> float:
        return 0.5 * self.mandrel_diameter

    @property
    def alpha_rad(self) -> float:
        return math.radians(self.cone_angle_deg)

    @property
    def radial_expansion(self) -> float:
        return self.r_m - self.r_i0

    @property
    def cone_length(self) -> float:
        return self.radial_expansion / math.tan(self.alpha_rad)

    def with_updates(self, **kwargs) -> "ExpansionTubeParams":
        return replace(self, **kwargs)


@dataclass(frozen=True)
class ExpansionCharacteristics:
    """Comprehensive quasi-static characteristics & safety metrics of an expansion tube."""

    # Geometry derived
    R0: float                  # Initial mean radius [m]
    R1: float                  # Expanded mean radius [m]
    t1: float                  # Expanded wall thickness [m]
    cone_length: float         # Taper axial length L_cone [m]
    expansion_ratio: float     # (R1 - R0) / R0 [-]
    hoop_strain: float         # True hoop strain ln(R1 / R0) [-]

    # Force decomposition (total across n_parallel tubes) [N]
    F_hoop: float
    F_fric: float
    F_bend: float
    F_ss: float                # Steady-state plateau force = F_hoop + F_fric + F_bend

    # Energy & efficiency
    energy_capacity: float     # Max quasi-static energy over [0, stroke_length] [J]
    mean_force: float          # Energy / stroke_length [N]
    cfe: float                 # Crush Force Efficiency = F_mean / F_ss [-]
    tube_mass: float           # Total deformable tube(s) mass [kg]
    sea: float                 # Specific Energy Absorption = energy_capacity / tube_mass [J/kg]

    # Material & stiffness
    sigma_0: float             # Strain-averaged flow stress [Pa]
    elastic_stiffness: float   # Axial elastic stiffness k_e [N/m]

    # Safety factors (> 1.0 required for valid expansion)
    SF_yield: float
    SF_euler: float
    SF_local_buckle: float
    SF_ductility: float
    cone_fits_stroke: bool
    is_feasible: bool

    # Optimal cone angle at current geometry/friction
    alpha_opt_deg: float
    F_ss_at_alpha_opt: float


@dataclass(frozen=True)
class StaticLoadCheck:
    """Static/operational axial load support verification prior to impact."""

    static_force_N: float          # Applied static compressive load [N]
    SF_static_trigger: float       # F_ss / F_static (must be > 1.0 to avoid plastic creep)
    SF_static_yield: float         # Unexpanded tube yield load / F_static
    SF_static_buckle: float        # Johnson/Euler column buckling load / F_static
    SF_static_local: float         # NASA SP-8007 local shell buckling load / F_static
    elastic_deflection_m: float    # Axial elastic compression F_static / k_e [m]
    axial_stress_MPa: float        # Nominal axial compressive stress F_static / A0_tot [MPa]
    is_safe: bool                  # True if SF_trigger >= 1.2 and structural SFs >= 1.5


def _slab_friction_factor(B: float, eps: float) -> float:
    """Numerically stable evaluation of ((1 + B) / B) * (1 - exp(-B * eps)).

    Exact limit as B -> 0 is eps.
    """
    if eps <= 0.0:
        return 0.0
    x = B * eps
    if abs(B) < 1e-8 or abs(x) < 1e-8:
        # (1 + B) * eps * (1 - x/2 + x^2/6 - x^3/24)
        return (1.0 + B) * eps * (1.0 - 0.5 * x + (x * x) / 6.0 - (x * x * x) / 24.0)
    return (1.0 + B) * (-math.expm1(-x)) / B


def _solve_expanded_mean_radius(
    R0: float,
    t0: float,
    r_m_active: float,
    thinning_model: ThinningModel,
) -> Tuple[float, float]:
    """Compute expanded mean radius R1 and wall thickness t1 for active mandrel radius r_m_active."""
    if thinning_model == "constant":
        return r_m_active + 0.5 * t0, t0
    if thinning_model == "intermediate":
        # Solve R1 = r_m_active + 0.5 * t0 * sqrt(R0 / R1) via fixed-point iteration
        R1 = r_m_active + 0.5 * t0
        for _ in range(8):
            t1 = t0 * math.sqrt(R0 / R1)
            R1_new = r_m_active + 0.5 * t1
            if abs(R1_new - R1) < 1e-14:
                R1 = R1_new
                break
            R1 = R1_new
        t1 = t0 * math.sqrt(R0 / R1)
        return R1, t1
    raise ValueError(f"Unknown thinning_model: {thinning_model}")


class ExpansionTubeAbsorber(BaseEnergyAbsorber):
    """Analytical model of a single or parallel-bank expansion-type tube crash pad."""

    def __init__(
        self,
        params: ExpansionTubeParams,
        material: MaterialModel | str = "S235_mild_steel",
    ) -> None:
        self.params = params
        self.material = get_material(material) if isinstance(material, str) else material
        self._lambda_y = 1.0 if params.yield_criterion == "tresca" else (2.0 / math.sqrt(3.0))

        # Precompute steady-state geometry
        self._R1, self._t1 = _solve_expanded_mean_radius(
            params.R0, params.thickness, params.r_m, params.thinning_model
        )
        self._A0_single = math.pi * (params.r_o0 ** 2 - params.r_i0 ** 2)
        self._k_e = (
            params.n_parallel
            * self.material.E
            * self._A0_single
            / params.effective_tube_length
        )
        self._F_hoop_ss, self._F_fric_ss, self._F_bend_ss, self._sigma_0_ss = (
            self._force_components_for_mandrel_radius(params.r_m)
        )
        self._F_ss = self._F_hoop_ss + self._F_fric_ss + self._F_bend_ss

    @property
    def stroke_limit(self) -> float:
        return self.params.stroke_length

    @property
    def elastic_stiffness(self) -> float:
        return self._k_e

    @property
    def bottoming_stiffness(self) -> float:
        return self._k_e

    @property
    def absorber_mass(self) -> float:
        return (
            self.params.n_parallel
            * self.material.rho
            * self._A0_single
            * self.params.effective_tube_length
        )

    def steady_state_force(self) -> float:
        return self._F_ss

    def _force_components_for_mandrel_radius(
        self,
        r_m_active: float,
        alpha_rad: float | None = None,
    ) -> Tuple[float, float, float, float]:
        """Compute (F_hoop, F_fric, F_bend, sigma_0) [N, N, N, Pa] for an active mandrel radius."""
        p = self.params
        alpha = p.alpha_rad if alpha_rad is None else alpha_rad
        if r_m_active <= p.r_i0:
            return 0.0, 0.0, 0.0, self.material.sigma_y

        R0 = p.R0
        t0 = p.thickness
        R1, _ = _solve_expanded_mean_radius(R0, t0, r_m_active, p.thinning_model)
        if R1 <= R0:
            return 0.0, 0.0, 0.0, self.material.sigma_y

        eps_hoop = math.log(R1 / R0)
        sigma_0 = self.material.average_flow_stress(eps_hoop)
        lam = self._lambda_y
        A0_tot = p.n_parallel * self._A0_single

        # 1. Pure hoop expansion & 2. Combined slab equilibrium with friction
        B = p.friction / math.tan(alpha)
        F_hoop = lam * A0_tot * sigma_0 * eps_hoop
        F_hoop_fric = lam * A0_tot * sigma_0 * _slab_friction_factor(B, eps_hoop)
        F_fric = max(F_hoop_fric - F_hoop, 0.0)

        # 3. Meridional bending + unbending at cone entry & exit
        R_m = 0.5 * (R0 + R1)
        l_b = math.sqrt(R_m * t0)
        delta_R = R1 - R0
        sin_half = math.sin(0.5 * alpha)
        psi = (delta_R / math.hypot(delta_R, l_b * sin_half)) * sin_half
        M_p = lam * sigma_0 * (t0 ** 2) / 4.0
        F_bend = p.n_parallel * 2.0 * math.pi * (R0 + R1) * M_p * (2.0 * psi / l_b)

        return F_hoop, F_fric, F_bend, sigma_0

    def characteristic_strain_rate(self, velocity: float) -> float:
        """Characteristic hoop plastic strain rate eps_dot [s^-1] at axial speed v >= 0."""
        v = max(float(velocity), 0.0)
        if v <= 0.0:
            return 0.0
        p = self.params
        R0 = p.R0
        R1 = self._R1
        delta_R = R1 - R0
        if delta_R <= 1e-12:
            ratio = 1.0 / R0
        else:
            ratio = math.log(R1 / R0) / delta_R
        return v * math.tan(p.alpha_rad) * ratio

    def envelope_force(self, stroke: float, velocity: float = 0.0) -> float:
        """Monotonic compressive envelope force F_env(x, v) [N] for axial stroke x >= 0.

        - x <= 0: 0
        - 0 < x < L_cone: progressive cone engagement from 0 to F_ss
        - L_cone <= x <= L_stroke: steady-state expansion plateau F_ss
        - x > L_stroke: bottoming-out hard contact stop
        Multiplied by Cowper-Symonds DAF(v) during active plastic expansion (v > 0).
        """
        x = float(stroke)
        if x <= 0.0:
            return 0.0

        p = self.params
        L_cone = p.cone_length
        daf = self.material.dynamic_amplification(
            self.characteristic_strain_rate(velocity), enabled=p.rate_effect
        )

        if x < L_cone:
            r_active = p.r_i0 + x * math.tan(p.alpha_rad)
            fh, ff, fb, _ = self._force_components_for_mandrel_radius(r_active)
            base_force = fh + ff + fb
        else:
            base_force = self._F_ss

        force = base_force * daf
        if x > p.stroke_length:
            force += self.bottoming_stiffness * (x - p.stroke_length)
        return force

    def safety_factors(self) -> Dict[str, float]:
        """Compute structural & material feasibility safety factors (all >= 1.0 required)."""
        p = self.params
        mat = self.material
        F_ss_single = self._F_ss / p.n_parallel

        # 1. Unexpanded tube axial plastic yield
        F_yield_single = self._A0_single * mat.sigma_y
        sf_yield = F_yield_single / F_ss_single if F_ss_single > 0 else float("inf")

        # 2. Global column buckling (Euler + Johnson inelastic cutoff when sigma_e > 0.5*sigma_y)
        I_single = 0.25 * math.pi * (p.r_o0 ** 4 - p.r_i0 ** 4)
        L_eff = p.K_col * p.effective_tube_length
        P_euler_el = (math.pi ** 2) * mat.E * I_single / (L_eff ** 2)
        sigma_e = P_euler_el / self._A0_single
        if sigma_e > 0.5 * mat.sigma_y:
            P_col_single = self._A0_single * mat.sigma_y * (1.0 - mat.sigma_y / (4.0 * sigma_e))
        else:
            P_col_single = P_euler_el
        sf_euler = P_col_single / F_ss_single if F_ss_single > 0 else float("inf")

        # 3. Local axisymmetric shell buckling (NASA SP-8007 knockdown factor, capped by sigma_y)
        r_over_t = p.R0 / p.thickness
        gamma_k = 1.0 - 0.901 * (1.0 - math.exp(-math.sqrt(r_over_t) / 16.0))
        sigma_cr_el = (
            gamma_k * mat.E / math.sqrt(3.0 * (1.0 - mat.nu ** 2)) * (p.thickness / p.R0)
        )
        P_local_single = self._A0_single * min(sigma_cr_el, mat.sigma_y)
        sf_local = P_local_single / F_ss_single if F_ss_single > 0 else float("inf")

        # 4. Hoop fracture ductility margin (conservative inner-fibre hoop true strain)
        eps_inner = math.log(p.r_m / p.r_i0)
        sf_ductility = mat.eps_fracture / eps_inner if eps_inner > 0 else float("inf")

        return {
            "SF_yield": sf_yield,
            "SF_euler": sf_euler,
            "SF_local_buckle": sf_local,
            "SF_ductility": sf_ductility,
        }

    def evaluate_static_load(
        self,
        static_force_N: float,
        min_sf_trigger: float = 1.20,
        min_sf_structural: float = 1.50,
    ) -> StaticLoadCheck:
        """Verify whether the crash pad safely supports a static axial load without activating.

        Checks:
          1. SF_static_trigger = F_ss / F_static >= min_sf_trigger (no unintended expansion)
          2. SF_static_yield   = F_yield / F_static >= min_sf_structural
          3. SF_static_buckle  = P_col_johnson / F_static >= min_sf_structural
          4. SF_static_local   = P_local_sp8007 / F_static >= min_sf_structural
        """
        f_st = float(static_force_N)
        if f_st < 0.0:
            raise ValueError("static_force_N must be >= 0")

        A0_tot = self.params.n_parallel * self._A0_single
        if f_st == 0.0:
            return StaticLoadCheck(
                static_force_N=0.0,
                SF_static_trigger=float("inf"),
                SF_static_yield=float("inf"),
                SF_static_buckle=float("inf"),
                SF_static_local=float("inf"),
                elastic_deflection_m=0.0,
                axial_stress_MPa=0.0,
                is_safe=True,
            )

        sfs = self.safety_factors()
        sf_trig = self._F_ss / f_st
        # Since SF_yield = F_yield / F_ss, F_yield / F_static = SF_yield * (F_ss / F_static)
        sf_y = sfs["SF_yield"] * sf_trig
        sf_b = sfs["SF_euler"] * sf_trig
        sf_l = sfs["SF_local_buckle"] * sf_trig
        defl = f_st / self._k_e
        stress_mpa = (f_st / A0_tot) * 1e-6
        is_safe = (
            sf_trig >= min_sf_trigger
            and sf_y >= min_sf_structural
            and sf_b >= min_sf_structural
            and sf_l >= min_sf_structural
        )
        return StaticLoadCheck(
            static_force_N=f_st,
            SF_static_trigger=sf_trig,
            SF_static_yield=sf_y,
            SF_static_buckle=sf_b,
            SF_static_local=sf_l,
            elastic_deflection_m=defl,
            axial_stress_MPa=stress_mpa,
            is_safe=is_safe,
        )

    def force_stroke_curve(
        self,
        n_points: int = 300,
        max_stroke: float | None = None,
        velocity: float = 0.0,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Sample the monotonic force-stroke envelope curve (x [m], F [N])."""
        x_end = self.params.stroke_length if max_stroke is None else float(max_stroke)
        xs = np.linspace(0.0, x_end, n_points)
        fs = np.array([self.envelope_force(float(x), velocity=velocity) for x in xs])
        return xs, fs

    def cone_angle_sweep(
        self,
        angles_deg: np.ndarray | None = None,
    ) -> Dict[str, np.ndarray]:
        """Sweep semi-cone angle alpha to visualize Friction vs Bending trade-off."""
        if angles_deg is None:
            angles_deg = np.linspace(3.0, 45.0, 85)
        f_hoop = np.empty_like(angles_deg, dtype=float)
        f_fric = np.empty_like(angles_deg, dtype=float)
        f_bend = np.empty_like(angles_deg, dtype=float)
        f_tot = np.empty_like(angles_deg, dtype=float)

        for i, deg in enumerate(angles_deg):
            fh, ff, fb, _ = self._force_components_for_mandrel_radius(
                self.params.r_m, alpha_rad=math.radians(float(deg))
            )
            f_hoop[i] = fh
            f_fric[i] = ff
            f_bend[i] = fb
            f_tot[i] = fh + ff + fb

        return {
            "angles_deg": angles_deg,
            "F_hoop": f_hoop,
            "F_fric": f_fric,
            "F_bend": f_bend,
            "F_total": f_tot,
        }

    def optimal_cone_angle(self) -> Tuple[float, float]:
        """Find semi-cone angle alpha_opt [deg] minimizing steady-state force F_ss."""
        def obj(deg: float) -> float:
            fh, ff, fb, _ = self._force_components_for_mandrel_radius(
                self.params.r_m, alpha_rad=math.radians(deg)
            )
            return fh + ff + fb

        res = minimize_scalar(obj, bounds=(2.0, 60.0), method="bounded")
        return float(res.x), float(res.fun)

    def characteristics(self, compute_alpha_opt: bool = True) -> ExpansionCharacteristics:
        """Compute full quasi-static summary including energy capacity, CFE, SEA, safety."""
        p = self.params
        _trapz = getattr(np, "trapezoid", None) or getattr(np, "trapz")
        n_pts = 400 if compute_alpha_opt else 60
        xs, fs = self.force_stroke_curve(n_points=n_pts, max_stroke=p.stroke_length, velocity=0.0)
        energy_cap = float(_trapz(fs, xs))
        mean_force = energy_cap / p.stroke_length
        cfe = mean_force / self._F_ss if self._F_ss > 0 else 0.0
        mass = self.absorber_mass
        sea = energy_cap / mass if mass > 0 else 0.0
        sfs = self.safety_factors()
        cone_fits = p.cone_length < p.stroke_length
        is_feasible = (
            sfs["SF_yield"] >= 1.0
            and sfs["SF_euler"] >= 1.0
            and sfs["SF_local_buckle"] >= 1.0
            and sfs["SF_ductility"] >= 1.0
            and cone_fits
        )
        if compute_alpha_opt:
            alpha_opt, f_opt = self.optimal_cone_angle()
        else:
            alpha_opt, f_opt = p.cone_angle_deg, self._F_ss

        return ExpansionCharacteristics(
            R0=p.R0,
            R1=self._R1,
            t1=self._t1,
            cone_length=p.cone_length,
            expansion_ratio=(self._R1 - p.R0) / p.R0,
            hoop_strain=math.log(self._R1 / p.R0),
            F_hoop=self._F_hoop_ss,
            F_fric=self._F_fric_ss,
            F_bend=self._F_bend_ss,
            F_ss=self._F_ss,
            energy_capacity=energy_cap,
            mean_force=mean_force,
            cfe=cfe,
            tube_mass=mass,
            sea=sea,
            sigma_0=self._sigma_0_ss,
            elastic_stiffness=self._k_e,
            SF_yield=sfs["SF_yield"],
            SF_euler=sfs["SF_euler"],
            SF_local_buckle=sfs["SF_local_buckle"],
            SF_ductility=sfs["SF_ductility"],
            cone_fits_stroke=cone_fits,
            is_feasible=is_feasible,
            alpha_opt_deg=alpha_opt,
            F_ss_at_alpha_opt=f_opt,
        )
