"""Time-domain nonlinear dynamics integrator for crash energy absorbers.

Supports:
  1. Base acceleration inputs a_g(t) (rectangular step pulse, half-sine,
     haversine, triangle, or arbitrary tabulated waveform) with compressive
     stroke convention z = u_g - x > 0:
         m * z'' + c_d * z' + F_pad(z, z', x_pl) = m * a_g(t)
         mass absolute acceleration: a_mass = (F_pad + c_d * z') / m
  2. External impact (initial velocity v_0 and/or external force pulse F_ext(t)):
         m * z'' + c_d * z' + F_pad(z, z', x_pl) = F_ext(t)
  3. Exact incremental elastoplastic return-mapping with irreversible plastic
     stroke tracking, unilateral gap opening (or bidirectional opposing pair),
     and hard-stop bottoming-out detection.
  4. Automatic energy conservation audit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Literal

import numpy as np

from crash_pad.core.base_absorber import BaseEnergyAbsorber

G_STD = 9.80665  # Standard gravity [m/s^2]

PulseType = Literal[
    "rect",
    "half_sine",
    "haversine",
    "triangle",
    "double_sine",
    "double_triangle",
    "triple_triangle",
    "custom",
]
PulsePolarity = Literal["bipolar", "unipolar"]


def _unit_triangle(s: float, peak_ratio: float = 0.5) -> float:
    """Unit triangle on [0, 1] peaking at 1.0 at s = peak_ratio in (0, 1)."""
    r = min(max(peak_ratio, 1e-4), 1.0 - 1e-4)
    return (s / r) if s <= r else ((1.0 - s) / (1.0 - r))


@dataclass(frozen=True)
class PulseLobe:
    """Individual lobe specification for asymmetric multi-lobe shock waveforms."""

    amplitude_g: float       # Signed peak acceleration [g] (e.g., +10.0, -6.0)
    duration: float          # Lobe duration [s] (> 0)
    peak_ratio: float = 0.5  # Triangle peak position in (0, 1); 0.5 = symmetric

    def __post_init__(self) -> None:
        if self.duration <= 0:
            raise ValueError(f"Lobe duration must be > 0, got {self.duration}")
        if not (0.01 <= self.peak_ratio <= 0.99):
            raise ValueError(f"Lobe peak_ratio must be in [0.01, 0.99], got {self.peak_ratio}")


@dataclass(frozen=True)
class PulseSpec:
    """Definition of a base-acceleration or external-force shock pulse."""

    pulse_type: PulseType = "rect"
    amplitude_g: float = 10.0     # Peak acceleration [g] (used when lobes is None)
    duration: float = 0.050       # Total pulse duration Delta_t [s] (used when lobes is None)
    start_time: float = 0.0       # Pulse onset time [s]
    amplitude_N: float = 0.0      # Peak force [N] (used for external force pulse)
    polarity: PulsePolarity = "bipolar"  # Used for default symmetric multi-lobe pulses
    lobes: tuple[PulseLobe, ...] | None = None  # Optional per-lobe (amplitude_g, duration, peak_ratio)
    custom_fn: Callable[[float], float] | None = None  # Custom a_g(t) [m/s^2] or F_ext(t) [N]

    def __post_init__(self) -> None:
        if self.lobes is not None:
            if len(self.lobes) == 0:
                raise ValueError("lobes must be non-empty when specified")
        elif self.duration <= 0 and self.pulse_type != "custom":
            raise ValueError("Pulse duration must be > 0")
        if self.pulse_type == "custom" and self.custom_fn is None:
            raise ValueError("custom_fn must be provided when pulse_type='custom'")

    @property
    def total_duration(self) -> float:
        if self.lobes is not None:
            return sum(lb.duration for lb in self.lobes)
        return self.duration

    @property
    def n_lobes(self) -> int:
        if self.lobes is not None:
            return len(self.lobes)
        if self.pulse_type in ("double_sine", "double_triangle"):
            return 2
        if self.pulse_type == "triple_triangle":
            return 3
        return 1

    def resolved_lobes(self) -> tuple[PulseLobe, ...]:
        """Return explicit PulseLobe sequence for multi-lobe pulse types."""
        if self.lobes is not None:
            return self.lobes
        if self.pulse_type in ("double_sine", "double_triangle"):
            d = 0.5 * self.duration
            s2 = -1.0 if self.polarity == "bipolar" else 1.0
            return (
                PulseLobe(self.amplitude_g, d, 0.5),
                PulseLobe(s2 * self.amplitude_g, d, 0.5),
            )
        if self.pulse_type == "triple_triangle":
            d = self.duration / 3.0
            s2 = -1.0 if self.polarity == "bipolar" else 1.0
            return (
                PulseLobe(self.amplitude_g, d, 0.5),
                PulseLobe(s2 * self.amplitude_g, d, 0.5),
                PulseLobe(self.amplitude_g, d, 0.5),
            )
        return (PulseLobe(self.amplitude_g, self.duration, 0.5),)

    def shape_value(self, t: float) -> float:
        """Normalized pulse shape in [-1, 1] for built-in waveforms (when lobes is None)."""
        tau = t - self.start_time
        dur = self.total_duration
        if tau < 0.0 or tau >= dur:
            return 0.0
        if self.lobes is not None:
            max_amp = max(abs(lb.amplitude_g) for lb in self.lobes)
            if max_amp <= 0.0:
                return 0.0
            return self.accel_mps2(t) / (max_amp * G_STD)
        u = tau / dur
        if self.pulse_type == "rect":
            return 1.0
        if self.pulse_type == "half_sine":
            return math.sin(math.pi * u)
        if self.pulse_type == "haversine":
            return 0.5 * (1.0 - math.cos(2.0 * math.pi * u))
        if self.pulse_type == "triangle":
            return _unit_triangle(u)
        if self.pulse_type == "double_sine":
            val = math.sin(2.0 * math.pi * u)
            return val if self.polarity == "bipolar" else abs(val)
        if self.pulse_type == "double_triangle":
            k = 0 if u < 0.5 else 1
            tri = _unit_triangle(2.0 * u - k)
            sgn = (1.0 if k == 0 else -1.0) if self.polarity == "bipolar" else 1.0
            return sgn * tri
        if self.pulse_type == "triple_triangle":
            k = min(2, int(3.0 * u))
            tri = _unit_triangle(3.0 * u - k)
            sgn = (1.0 if k % 2 == 0 else -1.0) if self.polarity == "bipolar" else 1.0
            return sgn * tri
        raise ValueError(f"Unsupported pulse_type: {self.pulse_type}")

    def accel_mps2(self, t: float) -> float:
        """Base acceleration a_g(t) [m/s^2]."""
        if self.pulse_type == "custom":
            assert self.custom_fn is not None
            return float(self.custom_fn(t))
        if self.lobes is not None:
            tau = t - self.start_time
            if tau < 0.0:
                return 0.0
            elapsed = 0.0
            is_sine = self.pulse_type in ("half_sine", "double_sine")
            is_hav = self.pulse_type == "haversine"
            is_rect = self.pulse_type == "rect"
            for lb in self.lobes:
                if tau < elapsed + lb.duration:
                    u = (tau - elapsed) / lb.duration
                    if is_sine:
                        shape = math.sin(math.pi * u)
                    elif is_hav:
                        shape = 0.5 * (1.0 - math.cos(2.0 * math.pi * u))
                    elif is_rect:
                        shape = 1.0
                    else:
                        shape = _unit_triangle(u, lb.peak_ratio)
                    return lb.amplitude_g * G_STD * shape
                elapsed += lb.duration
            return 0.0
        return self.amplitude_g * G_STD * self.shape_value(t)

    def force_N(self, t: float) -> float:
        """External applied force F_ext(t) [N]."""
        if self.pulse_type == "custom":
            assert self.custom_fn is not None
            return float(self.custom_fn(t))
        return self.amplitude_N * self.shape_value(t)

    def _lobe_area_factor(self) -> float:
        if self.pulse_type == "rect":
            return 1.0
        if self.pulse_type in ("half_sine", "double_sine"):
            return 2.0 / math.pi
        return 0.5

    def velocity_change_mps(self) -> float:
        """Theoretical net velocity change Delta_v = int a_g(t) dt [m/s] for built-in pulses."""
        if self.pulse_type == "custom":
            return float("nan")
        factor = self._lobe_area_factor()
        return sum(lb.amplitude_g * G_STD * lb.duration * factor for lb in self.resolved_lobes())

    def peak_velocity_excursion_mps(self) -> float:
        """Peak base velocity magnitude reached during the pulse (handles asymmetric/bipolar lobes)."""
        if self.pulse_type == "custom":
            return 0.0
        factor = self._lobe_area_factor()
        v_cum = 0.0
        v_peak = 0.0
        for lb in self.resolved_lobes():
            v_cum += lb.amplitude_g * G_STD * lb.duration * factor
            v_peak = max(v_peak, abs(v_cum))
        return v_peak


@dataclass(frozen=True)
class DynamicConfig:
    """Solver configuration for nonlinear impact / base-acceleration dynamics."""

    mass: float = 1000.0            # Protected payload mass m [kg]
    t_end: float | None = None      # Simulation end time [s] (auto-sized if None)
    dt: float | None = None         # Maximum time step [s] (auto-sized for stability if None)
    damping_ratio: float = 0.0      # Optional viscous damping ratio relative to elastic mode [-]
    bidirectional: bool = False     # False: compression-only pad; True: opposing pair (+/-)
    max_steps: int = 200_000        # Safety guard against huge step counts

    def __post_init__(self) -> None:
        if self.mass <= 0:
            raise ValueError("mass must be > 0")
        if self.damping_ratio < 0:
            raise ValueError("damping_ratio must be >= 0")
        if self.t_end is not None and self.t_end <= 0:
            raise ValueError("t_end must be > 0")
        if self.dt is not None and self.dt <= 0:
            raise ValueError("dt must be > 0")
        if self.max_steps < 10:
            raise ValueError("max_steps must be >= 10")


@dataclass
class DynamicResult:
    """Time histories, peak response metrics, and energy conservation diagnostics."""

    mode: Literal["base_acceleration", "external_impact"]
    t: np.ndarray                 # Time [s]
    stroke: np.ndarray            # Pad compressive stroke z [m]
    rel_vel: np.ndarray           # Relative compression velocity z' [m/s]
    plastic_stroke: np.ndarray    # Irreversible plastic stroke x_pl [m]
    force: np.ndarray             # Pad transmitted force F_pad [N]
    input_accel_g: np.ndarray     # Input base acceleration a_g [g] (zeros for impact)
    mass_accel_g: np.ndarray      # Protected mass acceleration [g]
    energy_in: np.ndarray         # Cumulative input energy [J]
    energy_pad: np.ndarray        # Cumulative pad work (elastic + plastic) [J]
    energy_ke_rel: np.ndarray     # Relative kinetic energy 0.5 * m * z'^2 [J]
    energy_damp: np.ndarray       # Cumulative viscous damping dissipation [J]

    # Scalar summary metrics
    peak_stroke: float            # max |z| [m]
    final_plastic_stroke: float   # Final permanent stroke [m]
    stroke_utilization: float     # peak_stroke / stroke_limit [-]
    bottomed_out: bool            # True if peak_stroke > stroke_limit
    peak_force: float             # max |F_pad| [N]
    peak_mass_accel_g: float      # max |a_mass| [g]
    peak_input_accel_g: float     # max |a_g| [g]
    transmissibility_g: float     # peak_mass_accel_g / peak_input_accel_g (or NaN)
    total_energy_absorbed: float  # Final plastic + pad energy [J]
    energy_balance_rel_err: float # Max relative energy residual [-]
    dt_used: float                # Time step used [s]


def _eval_unidirectional_pad(
    absorber: BaseEnergyAbsorber,
    z: float,
    v: float,
    x_pl: float,
) -> tuple[float, float]:
    """Incremental elastoplastic return-mapping for a unilateral (compression-only) pad.

    Returns (force_N, updated_x_pl).
    """
    k_e = absorber.elastic_stiffness
    L_lim = absorber.stroke_limit

    if z <= x_pl:
        return 0.0, x_pl

    f_trial = k_e * (z - x_pl)
    if z <= L_lim:
        f_env_dyn = absorber.envelope_force(z, max(v, 0.0))
        if f_trial <= f_env_dyn:
            return f_trial, x_pl
        # Active viscoplastic expansion: elastic deformation is f_env_dyn / k_e
        x_pl_new = max(x_pl, z - f_env_dyn / k_e)
        return f_env_dyn, x_pl_new

    # Bottoming-out regime (z > L_lim): cap plastic stroke at L_lim - F_ss/k_e
    f_lim_qs = absorber.envelope_force(L_lim, 0.0)
    x_pl_cap = max(0.0, L_lim - f_lim_qs / k_e)
    x_pl_new = max(x_pl, x_pl_cap)
    f_bot = absorber.envelope_force(z, max(v, 0.0))
    # During unloading above L_lim, rebound elastically along bottoming stiffness
    f_el = f_lim_qs + absorber.bottoming_stiffness * (z - L_lim)
    if v < 0.0:
        return max(0.0, f_el), x_pl_new
    return max(f_el, f_bot), x_pl_new


def _eval_pad_force(
    absorber: BaseEnergyAbsorber,
    z: float,
    v: float,
    x_pl_pos: float,
    x_pl_neg: float,
    bidirectional: bool,
) -> tuple[float, float, float]:
    """Evaluate pad force and updated plastic states (unilateral or bidirectional)."""
    if not bidirectional:
        f_pos, xp_new = _eval_unidirectional_pad(absorber, z, v, x_pl_pos)
        return f_pos, xp_new, x_pl_neg

    f_pos, xp_new = _eval_unidirectional_pad(absorber, z, v, x_pl_pos)
    f_neg, xn_new = _eval_unidirectional_pad(absorber, -z, -v, x_pl_neg)
    return f_pos - f_neg, xp_new, xn_new


def _choose_timestep(
    absorber: BaseEnergyAbsorber,
    config: DynamicConfig,
    t_end: float,
    pulse_duration: float | None = None,
) -> float:
    """Pick a conservative RK4 time step resolving elastic unloading and pulse edges."""
    omega_e = math.sqrt(absorber.elastic_stiffness / config.mass)
    t_el = 2.0 * math.pi / omega_e
    dt_candidates = [t_el / 40.0, t_end / 400.0]
    if pulse_duration is not None and pulse_duration > 0:
        dt_candidates.append(pulse_duration / 80.0)
    if config.dt is not None:
        dt_candidates.append(config.dt)
    dt = min(dt_candidates)
    # Respect max_steps budget and verify RK4 elastic stability limit (omega_e * dt <= 2.0)
    min_dt_budget = t_end / float(config.max_steps)
    dt = max(dt, min_dt_budget)
    if dt * omega_e > 2.0:
        raise ValueError(
            f"Time step dt={dt:.3e}s violates RK4 stability (omega_e*dt={dt*omega_e:.2f} > 2.0). "
            "Increase max_steps or shorten t_end."
        )
    return dt


def _integrate(
    absorber: BaseEnergyAbsorber,
    config: DynamicConfig,
    mode: Literal["base_acceleration", "external_impact"],
    v0: float,
    drive_force_fn: Callable[[float], float],
    input_accel_g_fn: Callable[[float], float],
    t_end: float,
    pulse_duration: float | None = None,
) -> DynamicResult:
    """Core RK4 + exact return-mapping integrator with trapezoidal energy audit."""
    m = config.mass
    dt = _choose_timestep(absorber, config, t_end, pulse_duration=pulse_duration)
    n_steps = int(math.ceil(t_end / dt))
    dt = t_end / n_steps

    omega_e = math.sqrt(absorber.elastic_stiffness / m)
    c_d = 2.0 * config.damping_ratio * m * omega_e

    t_arr = np.linspace(0.0, t_end, n_steps + 1)
    z_arr = np.zeros(n_steps + 1)
    v_arr = np.zeros(n_steps + 1)
    xpl_arr = np.zeros(n_steps + 1)
    f_arr = np.zeros(n_steps + 1)
    ag_arr = np.zeros(n_steps + 1)
    am_arr = np.zeros(n_steps + 1)
    e_in_arr = np.zeros(n_steps + 1)
    e_pad_arr = np.zeros(n_steps + 1)
    e_ke_arr = np.zeros(n_steps + 1)
    e_damp_arr = np.zeros(n_steps + 1)

    z = 0.0
    v = float(v0)
    x_pl_pos = 0.0
    x_pl_neg = 0.0

    e_in = 0.5 * m * v * v
    e_pad = 0.0
    e_damp = 0.0

    # Initial point (t = 0)
    f0, _, _ = _eval_pad_force(absorber, z, v, x_pl_pos, x_pl_neg, config.bidirectional)
    d0 = drive_force_fn(0.0)
    ag0 = input_accel_g_fn(0.0)
    z_arr[0] = z
    v_arr[0] = v
    xpl_arr[0] = x_pl_pos
    f_arr[0] = f0
    ag_arr[0] = ag0
    if mode == "base_acceleration":
        am_arr[0] = (f0 + c_d * v) / (m * G_STD)
    else:
        am_arr[0] = (d0 - f0 - c_d * v) / (m * G_STD)
    e_in_arr[0] = e_in
    e_pad_arr[0] = 0.0
    e_ke_arr[0] = 0.5 * m * v * v
    e_damp_arr[0] = 0.0

    for i in range(n_steps):
        ti = t_arr[i]
        th = ti + 0.5 * dt
        tn = t_arr[i + 1]

        # RK4 stages hold plastic state frozen during substages, then commit return-mapping
        def eval_stage(t_eval: float, z_eval: float, v_eval: float) -> tuple[float, float, float]:
            f_p, _, _ = _eval_pad_force(
                absorber, z_eval, v_eval, x_pl_pos, x_pl_neg, config.bidirectional
            )
            d_val = drive_force_fn(t_eval)
            a_val = (d_val - f_p - c_d * v_eval) / m
            return a_val, f_p, d_val

        v1 = v
        k1_v, f1, d1 = eval_stage(ti, z, v1)
        k1_z = v1

        v2 = v + 0.5 * dt * k1_v
        k2_v, f2, d2 = eval_stage(th, z + 0.5 * dt * k1_z, v2)
        k2_z = v2

        v3 = v + 0.5 * dt * k2_v
        k3_v, f3, d3 = eval_stage(th, z + 0.5 * dt * k2_z, v3)
        k3_z = v3

        v4 = v + dt * k3_v
        k4_v, f4, d4 = eval_stage(tn, z + dt * k3_z, v4)
        k4_z = v4

        z_next = z + (dt / 6.0) * (k1_z + 2.0 * k2_z + 2.0 * k3_z + k4_z)
        v_next = v + (dt / 6.0) * (k1_v + 2.0 * k2_v + 2.0 * k3_v + k4_v)

        f_next, x_pl_pos, x_pl_neg = _eval_pad_force(
            absorber, z_next, v_next, x_pl_pos, x_pl_neg, config.bidirectional
        )
        ag_next = input_accel_g_fn(tn)

        # RK4 stage-consistent work integrals matching the RK4 velocity update
        e_pad += (dt / 6.0) * (f1 * v1 + 2.0 * f2 * v2 + 2.0 * f3 * v3 + f4 * v4)
        e_in += (dt / 6.0) * (d1 * v1 + 2.0 * d2 * v2 + 2.0 * d3 * v3 + d4 * v4)
        e_damp += (dt / 6.0) * c_d * (v1 * v1 + 2.0 * v2 * v2 + 2.0 * v3 * v3 + v4 * v4)

        z, v = z_next, v_next

        z_arr[i + 1] = z
        v_arr[i + 1] = v
        xpl_arr[i + 1] = x_pl_pos - x_pl_neg if config.bidirectional else x_pl_pos
        f_arr[i + 1] = f_next + c_d * v_next
        ag_arr[i + 1] = ag_next
        if mode == "base_acceleration":
            am_arr[i + 1] = (f_next + c_d * v_next) / (m * G_STD)
        else:
            am_arr[i + 1] = (d4 - f_next - c_d * v_next) / (m * G_STD)
        e_in_arr[i + 1] = e_in
        e_pad_arr[i + 1] = e_pad
        e_ke_arr[i + 1] = 0.5 * m * v * v
        e_damp_arr[i + 1] = e_damp

    z_comp = np.abs(z_arr) if config.bidirectional else np.maximum(z_arr, 0.0)
    peak_stroke = float(np.max(z_comp))
    peak_force = float(np.max(np.abs(f_arr)))
    peak_mass_g = float(np.max(np.abs(am_arr)))
    peak_in_g = float(np.max(np.abs(ag_arr)))
    trans_g = peak_mass_g / peak_in_g if peak_in_g > 1e-12 else float("nan")

    # Energy balance residual: |E_in - (E_ke + E_pad + E_damp)| / scale
    e_total_out = e_ke_arr + e_pad_arr + e_damp_arr
    e_scale = max(float(np.max(np.abs(e_in_arr))), float(np.max(np.abs(e_total_out))), 1e-9)
    e_rel_err = float(np.max(np.abs(e_in_arr - e_total_out)) / e_scale)

    return DynamicResult(
        mode=mode,
        t=t_arr,
        stroke=z_arr,
        rel_vel=v_arr,
        plastic_stroke=xpl_arr,
        force=f_arr,
        input_accel_g=ag_arr,
        mass_accel_g=am_arr,
        energy_in=e_in_arr,
        energy_pad=e_pad_arr,
        energy_ke_rel=e_ke_arr,
        energy_damp=e_damp_arr,
        peak_stroke=peak_stroke,
        final_plastic_stroke=float(xpl_arr[-1]),
        stroke_utilization=peak_stroke / absorber.stroke_limit,
        bottomed_out=peak_stroke > absorber.stroke_limit,
        peak_force=peak_force,
        peak_mass_accel_g=peak_mass_g,
        peak_input_accel_g=peak_in_g,
        transmissibility_g=trans_g,
        total_energy_absorbed=float(e_pad_arr[-1]),
        energy_balance_rel_err=e_rel_err,
        dt_used=dt,
    )


def simulate_base_acceleration(
    absorber: BaseEnergyAbsorber,
    pulse: PulseSpec,
    config: DynamicConfig,
) -> DynamicResult:
    """Simulate payload response to a base acceleration pulse a_g(t)."""
    m = config.mass
    tot_dur = pulse.total_duration
    if config.t_end is not None:
        t_end = config.t_end
    else:
        # Estimate catch-up time using peak velocity excursion (handles asymmetric/bipolar lobes)
        dv = pulse.peak_velocity_excursion_mps()
        if math.isnan(dv) or dv <= 0:
            t_end = max(pulse.start_time + 4.0 * tot_dur, 0.25)
        else:
            a_pad = max(absorber.steady_state_force() / m, 0.2 * G_STD)
            t_catch = dv / a_pad
            t_end = max(pulse.start_time + tot_dur + 1.5 * t_catch + 0.03, 0.15)
            t_end = min(t_end, 3.0)

    if pulse.pulse_type == "custom":
        eff_lobe_dur = None
    else:
        eff_lobe_dur = min(lb.duration for lb in pulse.resolved_lobes())

    return _integrate(
        absorber=absorber,
        config=config,
        mode="base_acceleration",
        v0=0.0,
        drive_force_fn=lambda t: m * pulse.accel_mps2(t),
        input_accel_g_fn=lambda t: pulse.accel_mps2(t) / G_STD,
        t_end=t_end,
        pulse_duration=eff_lobe_dur,
    )


def simulate_external_impact(
    absorber: BaseEnergyAbsorber,
    v0: float,
    config: DynamicConfig,
    force_pulse: PulseSpec | None = None,
) -> DynamicResult:
    """Simulate payload mass impacting the pad with initial speed v0 [m/s] and optional F_ext(t)."""
    m = config.mass
    if config.t_end is not None:
        t_end = config.t_end
    else:
        a_pad = max(absorber.steady_state_force() / m, 0.5 * G_STD)
        t_stop = abs(v0) / a_pad if abs(v0) > 0 else 0.1
        p_end = (force_pulse.start_time + force_pulse.duration) if force_pulse else 0.0
        t_end = max(1.6 * t_stop + 0.02, p_end + 0.08, 0.08)
        t_end = min(t_end, 3.0)

    drive_fn = (lambda t: force_pulse.force_N(t)) if force_pulse is not None else (lambda t: 0.0)
    p_dur = (
        force_pulse.duration
        if (force_pulse is not None and force_pulse.pulse_type != "custom")
        else None
    )

    return _integrate(
        absorber=absorber,
        config=config,
        mode="external_impact",
        v0=v0,
        drive_force_fn=drive_fn,
        input_accel_g_fn=lambda t: 0.0,
        t_end=t_end,
        pulse_duration=p_dur,
    )
