"""3D Orthogonal 6-Pad Expansion Assembly with Spherical Joints (Method 1).

Models a payload mass m suspended inside a moving outer frame by 6 orthogonal
compression-only expansion-tube pads (+X, -X, +Y, -Y, +Z, -Z), each fitted with
spherical plain bearings (ISO 12240-1 GE series) at both ends.

Exact 3D large-displacement kinematics (two-force members — zero pad bending):
  For each pad i with initial pin-to-pin vector L_{i0} = L_{i0} * e_{i0} pointing
  from base anchor A_i to payload attachment B_{i0}:
    L_i(u) = L_{i0} + u                      (current vector from base pin to mass pin)
    s_i    = L_{i0} - ||L_i||                (exact axial compression stroke > 0)
    s_i'   = -(L_i / ||L_i||) . u'           (exact axial compression rate)
    theta_i = arccos( (L_i / ||L_i||) . e_{i0} )  (spherical-joint swing/tilt angle)
    F_vec_i = +F_i(s_i, s_i', s_pl_i) * (L_i / ||L_i||)  (force on payload mass)

  3D Equation of Motion (relative displacement u = x_mass - u_base):
    m * u'' + sum_i F_vec_i = -m * a_base(t) + m * g_vec
    Payload absolute acceleration: a_mass = (1/m) * sum_i F_vec_i + g_vec

  3D Energy Conservation Identity:
    d/dt(0.5*m*||u'||^2) + sum_i F_i * s_i' = (-m*a_base + m*g_vec) . u'
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Literal, Tuple

import numpy as np
from scipy.optimize import differential_evolution, minimize

from crash_pad.core.dynamics import G_STD, PulseSpec, _eval_unidirectional_pad
from crash_pad.core.expansion_tube import (
    ExpansionTubeAbsorber,
    ExpansionTubeParams,
    StaticLoadCheck,
)
from crash_pad.core.materials import MaterialModel, get_material

PadKey = Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"]
PAD_ORDER: Tuple[PadKey, ...] = ("+X", "-X", "+Y", "-Y", "+Z", "-Z")

# Standard ISO 12240-1 (SKF GE..E/ES) steel-on-steel radial spherical plain bearings
# Tuple: (designation, bore_mm, od_mm, width_mm, C_dyn_kN, C0_stat_kN, tilt_allow_deg)
SPHERICAL_BEARING_CATALOG: Tuple[Tuple[str, float, float, float, float, float, float], ...] = (
    ("GE 15 E",  15.0,  26.0, 12.0,   17.0,   85.0,  8.0),
    ("GE 17 E",  17.0,  30.0, 14.0,   21.2,  106.0, 10.0),
    ("GE 20 E",  20.0,  35.0, 16.0,   30.0,  146.0,  9.0),
    ("GE 25 E",  25.0,  42.0, 20.0,   48.0,  240.0,  7.0),
    ("GE 30 E",  30.0,  47.0, 22.0,   62.0,  310.0,  6.0),
    ("GE 35 ES", 35.0,  55.0, 25.0,   80.0,  400.0,  6.0),
    ("GE 40 ES", 40.0,  62.0, 28.0,  100.0,  500.0,  7.0),
    ("GE 45 ES", 45.0,  68.0, 32.0,  127.0,  640.0,  7.0),
    ("GE 50 ES", 50.0,  75.0, 35.0,  156.0,  780.0,  6.0),
    ("GE 60 ES", 60.0,  90.0, 44.0,  245.0, 1220.0,  6.0),
    ("GE 70 ES", 70.0, 105.0, 49.0,  315.0, 1560.0,  6.0),
    ("GE 80 ES", 80.0, 120.0, 55.0,  400.0, 2000.0,  6.0),
)

# High-misalignment series (GEH..ES-2RS / high-tilt spacer variant, up to ~15 deg)
HIGH_TILT_BEARING_CATALOG: Tuple[Tuple[str, float, float, float, float, float, float], ...] = (
    ("GEH 20 ES", 20.0,  42.0, 25.0,   48.0,  240.0, 17.0),
    ("GEH 25 ES", 25.0,  47.0, 28.0,   62.0,  310.0, 17.0),
    ("GEH 30 ES", 30.0,  55.0, 32.0,   80.0,  400.0, 17.0),
    ("GEH 35 ES", 35.0,  62.0, 35.0,  100.0,  500.0, 16.0),
    ("GEH 40 ES", 40.0,  68.0, 40.0,  127.0,  640.0, 17.0),
    ("GEH 45 ES", 45.0,  75.0, 43.0,  156.0,  780.0, 15.0),
    ("GEH 50 ES", 50.0,  90.0, 56.0,  245.0, 1220.0, 17.0),
    ("GEH 60 ES", 60.0, 105.0, 63.0,  315.0, 1560.0, 17.0),
    ("GEH 70 ES", 70.0, 120.0, 70.0,  400.0, 2000.0, 16.0),
    ("GEH 80 ES", 80.0, 130.0, 75.0,  490.0, 2450.0, 14.0),
)


@dataclass(frozen=True)
class BearingRecommendation:
    """Selected ISO spherical plain bearing for a pad axis."""

    designation: str
    bore_mm: float
    od_mm: float
    C0_static_kN: float
    tilt_allow_deg: float
    peak_force_per_pad_kN: float
    max_tilt_deg: float
    load_safety_factor: float
    tilt_ok: bool
    load_ok: bool


def select_spherical_bearing(
    peak_force_per_pad_N: float,
    max_tilt_deg: float,
    min_load_sf: float = 2.0,
    prefer_high_tilt: bool = True,
) -> BearingRecommendation:
    """Select the smallest standard ISO spherical plain bearing meeting load & tilt."""
    f_kn = max(float(peak_force_per_pad_N) * 1e-3, 1e-6)
    catalog = HIGH_TILT_BEARING_CATALOG if prefer_high_tilt else SPHERICAL_BEARING_CATALOG

    chosen = catalog[-1]
    for entry in catalog:
        _, _, _, _, _, c0_kn, tilt_allow = entry
        if c0_kn >= min_load_sf * f_kn and tilt_allow >= max_tilt_deg:
            chosen = entry
            break
    else:
        # Fallback: satisfy load even if tilt exceeds limit (flagged tilt_ok=False)
        for entry in catalog:
            if entry[5] >= min_load_sf * f_kn:
                chosen = entry
                break

    desig, bore, od, _, _, c0_kn, tilt_allow = chosen
    sf = c0_kn / f_kn
    return BearingRecommendation(
        designation=desig,
        bore_mm=bore,
        od_mm=od,
        C0_static_kN=c0_kn,
        tilt_allow_deg=tilt_allow,
        peak_force_per_pad_kN=f_kn,
        max_tilt_deg=max_tilt_deg,
        load_safety_factor=sf,
        tilt_ok=max_tilt_deg <= tilt_allow,
        load_ok=sf >= min_load_sf,
    )


@dataclass(frozen=True)
class StrutSpec3D:
    """Single directional pad station in the 3D orthogonal assembly."""

    key: PadKey
    absorber: ExpansionTubeAbsorber
    e0: Tuple[float, float, float]   # Unit vector from base pin -> mass pin (undeformed)
    pin_length: float                # Pin-to-pin undeformed length L_0 [m]

    def __post_init__(self) -> None:
        if self.pin_length <= self.absorber.stroke_limit:
            raise ValueError(
                f"Pad {self.key}: pin_length ({self.pin_length:.3f} m) must exceed "
                f"stroke_limit ({self.absorber.stroke_limit:.3f} m)"
            )


@dataclass(frozen=True)
class Assembly3DConfig:
    """3-axis simulation configuration for Method 1 orthogonal 6-pad assembly."""

    mass: float = 1000.0
    include_gravity: bool = True         # Include static -g on Z axis (bottom -Z pad supports mg)
    t_end: float | None = None
    dt: float | None = None
    max_steps: int = 250_000
    max_tilt_deg_limit: float = 15.0     # Allowable spherical bearing swing angle [deg]

    def __post_init__(self) -> None:
        if self.mass <= 0:
            raise ValueError("mass must be > 0")
        if self.max_steps < 20:
            raise ValueError("max_steps must be >= 20")


@dataclass
class PadResponse3D:
    """Per-pad time history and peak metrics."""

    key: PadKey
    stroke: np.ndarray            # Axial compression s_i(t) [m]
    plastic_stroke: np.ndarray    # Irreversible plastic stroke s_pl(t) [m]
    force: np.ndarray             # Axial compressive force F_i(t) [N]
    tilt_deg: np.ndarray          # Spherical joint tilt angle theta_i(t) [deg]
    peak_stroke: float            # [m]
    stroke_utilization: float     # [-]
    bottomed_out: bool
    peak_force: float             # [N]
    max_tilt_deg: float           # [deg]
    tilt_ok: bool
    bearing: BearingRecommendation


@dataclass
class Assembly3DResult:
    """Full 3D response, per-pad diagnostics, static Z check, and 3D energy audit."""

    t: np.ndarray                  # Time [s]
    u: np.ndarray                  # Relative displacement (N, 3) [m]
    v: np.ndarray                  # Relative velocity (N, 3) [m/s]
    base_accel_g: np.ndarray       # Base input acceleration (N, 3) [g]
    mass_accel_g: np.ndarray       # Payload absolute acceleration (N, 3) [g]
    pads: Dict[PadKey, PadResponse3D]
    energy_in: np.ndarray          # Cumulative work by (-m*a_g + m*g) + U0 [J]
    energy_pads: np.ndarray        # Cumulative pad work + U0 [J]
    energy_ke: np.ndarray          # 0.5 * m * ||v||^2 [J]
    energy_balance_rel_err: float

    # Aggregate peaks
    peak_accel_g_xyz: Tuple[float, float, float]
    peak_accel_g_mag: float
    peak_disp_m_xyz: Tuple[float, float, float]
    any_bottomed_out: bool
    all_tilts_ok: bool
    static_z_check: StaticLoadCheck
    dt_used: float


class OrthogonalAssembly3D:
    """Method 1: 6-pad orthogonal compression-only assembly with spherical joints.

    Axis convention (relative payload displacement u = x_mass - u_base):
      +X pad sits on +X side of payload: e0 = (-1, 0, 0) -> compressed when u_x > 0 (base -X shock)
      -X pad sits on -X side of payload: e0 = (+1, 0, 0) -> compressed when u_x < 0 (base +X shock)
      +Y pad sits on +Y side of payload: e0 = (0, -1, 0) -> compressed when u_y > 0
      -Y pad sits on -Y side of payload: e0 = (0, +1, 0) -> compressed when u_y < 0
      +Z pad sits on TOP of payload:     e0 = (0, 0, -1) -> compressed when u_z > 0 (rebound / base -Z)
      -Z pad sits BELOW payload:         e0 = (0, 0, +1) -> compressed when u_z < 0 (gravity + base +Z)
    """

    def __init__(
        self,
        pad_x: ExpansionTubeAbsorber,
        pad_y: ExpansionTubeAbsorber,
        pad_z_bottom: ExpansionTubeAbsorber,
        pad_z_top: ExpansionTubeAbsorber | None = None,
        *,
        pin_length_x: float | None = None,
        pin_length_y: float | None = None,
        pin_length_z: float | None = None,
    ) -> None:
        pzt = pad_z_bottom if pad_z_top is None else pad_z_top
        lx = pin_length_x if pin_length_x is not None else (pad_x.stroke_limit * 1.45 + 0.10)
        ly = pin_length_y if pin_length_y is not None else (pad_y.stroke_limit * 1.45 + 0.10)
        lz = pin_length_z if pin_length_z is not None else (
            max(pad_z_bottom.stroke_limit, pzt.stroke_limit) * 1.45 + 0.10
        )

        self.struts: Dict[PadKey, StrutSpec3D] = {
            "+X": StrutSpec3D("+X", pad_x, (-1.0, 0.0, 0.0), lx),
            "-X": StrutSpec3D("-X", pad_x, (+1.0, 0.0, 0.0), lx),
            "+Y": StrutSpec3D("+Y", pad_y, (0.0, -1.0, 0.0), ly),
            "-Y": StrutSpec3D("-Y", pad_y, (0.0, +1.0, 0.0), ly),
            "+Z": StrutSpec3D("+Z", pzt, (0.0, 0.0, -1.0), lz),
            "-Z": StrutSpec3D("-Z", pad_z_bottom, (0.0, 0.0, +1.0), lz),
        }

    @classmethod
    def from_params(
        cls,
        params_x: ExpansionTubeParams,
        params_y: ExpansionTubeParams,
        params_z: ExpansionTubeParams,
        material: MaterialModel | str = "S235_mild_steel",
        *,
        params_z_top: ExpansionTubeParams | None = None,
        pin_length_x: float | None = None,
        pin_length_y: float | None = None,
        pin_length_z: float | None = None,
    ) -> "OrthogonalAssembly3D":
        mat = get_material(material) if isinstance(material, str) else material
        ax = ExpansionTubeAbsorber(params_x, mat)
        ay = ExpansionTubeAbsorber(params_y, mat)
        azb = ExpansionTubeAbsorber(params_z, mat)
        azt = ExpansionTubeAbsorber(params_z_top, mat) if params_z_top is not None else None
        return cls(
            ax, ay, azb, azt,
            pin_length_x=pin_length_x,
            pin_length_y=pin_length_y,
            pin_length_z=pin_length_z,
        )

    def total_tube_mass(self) -> float:
        return sum(st.absorber.absorber_mass for st in self.struts.values())

    def _eval_all_struts(
        self,
        u: np.ndarray,
        v: np.ndarray,
        s_pl: Dict[PadKey, float],
    ) -> Tuple[np.ndarray, Dict[PadKey, Tuple[float, float, float, float, float]]]:
        """Evaluate total 3D force on payload and per-pad (s, s_dot, F, s_pl_new, tilt_deg)."""
        f_total = np.zeros(3, dtype=float)
        pad_info: Dict[PadKey, Tuple[float, float, float, float, float]] = {}

        for key in PAD_ORDER:
            st = self.struts[key]
            L0 = st.pin_length
            e0 = np.array(st.e0, dtype=float)
            L_vec = L0 * e0 + u
            L_cur = float(np.linalg.norm(L_vec))
            if L_cur < 1e-9:
                e_cur = e0
                s = L0
                s_dot = 0.0
            else:
                e_cur = L_vec / L_cur
                s = L0 - L_cur
                s_dot = -float(np.dot(e_cur, v))

            cos_th = max(-1.0, min(1.0, float(np.dot(e_cur, e0))))
            tilt_deg = math.degrees(math.acos(cos_th))
            f_mag, s_pl_new = _eval_unidirectional_pad(st.absorber, s, s_dot, s_pl[key])
            f_total += f_mag * e_cur
            pad_info[key] = (s, s_dot, f_mag, s_pl_new, tilt_deg)

        return f_total, pad_info

    def simulate_3d_base_shock(
        self,
        *,
        pulse_x: PulseSpec | None = None,
        pulse_y: PulseSpec | None = None,
        pulse_z: PulseSpec | None = None,
        config: Assembly3DConfig = Assembly3DConfig(),
    ) -> Assembly3DResult:
        """Simulate simultaneous 3-axis base acceleration (a_gx, a_gy, a_gz) with exact 3D kinematics."""
        m = config.mass
        g_vec = np.array([0.0, 0.0, -G_STD if config.include_gravity else 0.0], dtype=float)
        static_z_check = self.struts["-Z"].absorber.evaluate_static_load(
            m * G_STD if config.include_gravity else 0.0
        )

        pulses = (pulse_x, pulse_y, pulse_z)

        def base_a_mps2(t: float) -> np.ndarray:
            return np.array([
                pulse_x.accel_mps2(t) if pulse_x is not None else 0.0,
                pulse_y.accel_mps2(t) if pulse_y is not None else 0.0,
                pulse_z.accel_mps2(t) if pulse_z is not None else 0.0,
            ], dtype=float)

        # Auto-size t_end and dt conservatively across all 3 axes
        max_k = max(st.absorber.elastic_stiffness for st in self.struts.values())
        omega_max = math.sqrt(max_k / m)
        t_el = 2.0 * math.pi / omega_max

        active_durs = [p.total_duration for p in pulses if p is not None and p.pulse_type != "custom"]
        active_lobe_durs = [
            min(lb.duration for lb in p.resolved_lobes())
            for p in pulses if p is not None and p.pulse_type != "custom"
        ]
        max_dv = max(
            (p.peak_velocity_excursion_mps() for p in pulses if p is not None),
            default=0.0,
        )
        min_f_ss = min(st.absorber.steady_state_force() for st in self.struts.values())

        if config.t_end is not None:
            t_end = config.t_end
        else:
            p_end = max(active_durs, default=0.05)
            a_min = max(min_f_ss / m, 0.3 * G_STD)
            t_end = min(2.0, max(p_end + 1.5 * (max_dv / a_min) + 0.04, 0.16))

        dt_cands = [t_el / 36.0, t_end / 400.0]
        if active_lobe_durs:
            dt_cands.append(min(active_lobe_durs) / 60.0)
        if config.dt is not None:
            dt_cands.append(config.dt)
        dt = max(min(dt_cands), t_end / float(config.max_steps))
        if dt * omega_max > 2.0:
            raise ValueError(
                f"RK4 stability violated (omega_max*dt={dt*omega_max:.2f} > 2.0). "
                "Increase max_steps or shorten t_end."
            )

        n_steps = int(math.ceil(t_end / dt))
        dt = t_end / n_steps

        # Initial static equilibrium on bottom -Z pad when gravity is enabled
        u = np.zeros(3, dtype=float)
        v = np.zeros(3, dtype=float)
        s_pl: Dict[PadKey, float] = {k: 0.0 for k in PAD_ORDER}
        u_el0 = 0.0
        if config.include_gravity:
            z_ab = self.struts["-Z"].absorber
            s_z0 = min(m * G_STD / z_ab.elastic_stiffness, z_ab.stroke_limit * 0.99)
            u[2] = -s_z0
            u_el0 = 0.5 * z_ab.elastic_stiffness * (s_z0 ** 2)

        t_arr = np.linspace(0.0, t_end, n_steps + 1)
        u_arr = np.zeros((n_steps + 1, 3))
        v_arr = np.zeros((n_steps + 1, 3))
        ag_arr = np.zeros((n_steps + 1, 3))
        am_arr = np.zeros((n_steps + 1, 3))
        e_in_arr = np.zeros(n_steps + 1)
        e_pads_arr = np.zeros(n_steps + 1)
        e_ke_arr = np.zeros(n_steps + 1)

        pad_s = {k: np.zeros(n_steps + 1) for k in PAD_ORDER}
        pad_spl = {k: np.zeros(n_steps + 1) for k in PAD_ORDER}
        pad_f = {k: np.zeros(n_steps + 1) for k in PAD_ORDER}
        pad_tilt = {k: np.zeros(n_steps + 1) for k in PAD_ORDER}

        f0, info0 = self._eval_all_struts(u, v, s_pl)
        ag0 = base_a_mps2(0.0)
        u_arr[0] = u
        v_arr[0] = v
        ag_arr[0] = ag0 / G_STD
        am_arr[0] = (f0 / m + g_vec) / G_STD
        e_in = u_el0
        e_pads = u_el0
        e_in_arr[0] = e_in
        e_pads_arr[0] = e_pads
        e_ke_arr[0] = 0.0
        for k in PAD_ORDER:
            pad_s[k][0], _, pad_f[k][0], _, pad_tilt[k][0] = info0[k]

        for i in range(n_steps):
            ti = t_arr[i]
            th = ti + 0.5 * dt
            tn = t_arr[i + 1]

            def stage(t_ev: float, u_ev: np.ndarray, v_ev: np.ndarray) -> Tuple[np.ndarray, float, float]:
                f_vec, pinfo = self._eval_all_struts(u_ev, v_ev, s_pl)
                drive_vec = -m * base_a_mps2(t_ev) + m * g_vec
                a_rel = (drive_vec + f_vec) / m
                p_in = float(np.dot(drive_vec, v_ev))
                p_pads = sum(pinfo[k][2] * pinfo[k][1] for k in PAD_ORDER)
                return a_rel, p_in, p_pads

            v1 = v
            a1, pin1, ppad1 = stage(ti, u, v1)

            v2 = v + 0.5 * dt * a1
            a2, pin2, ppad2 = stage(th, u + 0.5 * dt * v1, v2)

            v3 = v + 0.5 * dt * a2
            a3, pin3, ppad3 = stage(th, u + 0.5 * dt * v2, v3)

            v4 = v + dt * a3
            a4, pin4, ppad4 = stage(tn, u + dt * v3, v4)

            u_next = u + (dt / 6.0) * (v1 + 2.0 * v2 + 2.0 * v3 + v4)
            v_next = v + (dt / 6.0) * (a1 + 2.0 * a2 + 2.0 * a3 + a4)

            f_next, info_next = self._eval_all_struts(u_next, v_next, s_pl)
            for k in PAD_ORDER:
                s_pl[k] = info_next[k][3]

            e_in += (dt / 6.0) * (pin1 + 2.0 * pin2 + 2.0 * pin3 + pin4)
            e_pads += (dt / 6.0) * (ppad1 + 2.0 * ppad2 + 2.0 * ppad3 + ppad4)
            u, v = u_next, v_next

            u_arr[i + 1] = u
            v_arr[i + 1] = v
            ag_arr[i + 1] = base_a_mps2(tn) / G_STD
            am_arr[i + 1] = (f_next / m + g_vec) / G_STD
            e_in_arr[i + 1] = e_in
            e_pads_arr[i + 1] = e_pads
            e_ke_arr[i + 1] = 0.5 * m * float(np.dot(v, v))

            for k in PAD_ORDER:
                pad_s[k][i + 1] = info_next[k][0]
                pad_spl[k][i + 1] = s_pl[k]
                pad_f[k][i + 1] = info_next[k][2]
                pad_tilt[k][i + 1] = info_next[k][4]

        # Summarize per-pad metrics + spherical bearing sizing
        pad_results: Dict[PadKey, PadResponse3D] = {}
        for k in PAD_ORDER:
            st = self.struts[k]
            s_comp = np.maximum(pad_s[k], 0.0)
            pk_s = float(np.max(s_comp))
            pk_f = float(np.max(pad_f[k]))
            pk_tilt = float(np.max(pad_tilt[k]))
            f_per_tube = pk_f / float(st.absorber.params.n_parallel)
            bearing = select_spherical_bearing(
                peak_force_per_pad_N=f_per_tube,
                max_tilt_deg=pk_tilt,
                prefer_high_tilt=True,
            )
            pad_results[k] = PadResponse3D(
                key=k,
                stroke=pad_s[k],
                plastic_stroke=pad_spl[k],
                force=pad_f[k],
                tilt_deg=pad_tilt[k],
                peak_stroke=pk_s,
                stroke_utilization=pk_s / st.absorber.stroke_limit,
                bottomed_out=pk_s > st.absorber.stroke_limit,
                peak_force=pk_f,
                max_tilt_deg=pk_tilt,
                tilt_ok=pk_tilt <= config.max_tilt_deg_limit,
                bearing=bearing,
            )

        e_out = e_pads_arr + e_ke_arr
        e_scale = max(float(np.max(np.abs(e_in_arr))), float(np.max(np.abs(e_out))), 1e-9)
        e_rel_err = float(np.max(np.abs(e_in_arr - e_out)) / e_scale)

        pk_a_xyz = (
            float(np.max(np.abs(am_arr[:, 0]))),
            float(np.max(np.abs(am_arr[:, 1]))),
            float(np.max(np.abs(am_arr[:, 2]))),
        )
        pk_a_mag = float(np.max(np.linalg.norm(am_arr, axis=1)))
        pk_u_xyz = (
            float(np.max(np.abs(u_arr[:, 0]))),
            float(np.max(np.abs(u_arr[:, 1]))),
            float(np.max(np.abs(u_arr[:, 2]))),
        )

        return Assembly3DResult(
            t=t_arr,
            u=u_arr,
            v=v_arr,
            base_accel_g=ag_arr,
            mass_accel_g=am_arr,
            pads=pad_results,
            energy_in=e_in_arr,
            energy_pads=e_pads_arr,
            energy_ke=e_ke_arr,
            energy_balance_rel_err=e_rel_err,
            peak_accel_g_xyz=pk_a_xyz,
            peak_accel_g_mag=pk_a_mag,
            peak_disp_m_xyz=pk_u_xyz,
            any_bottomed_out=any(pr.bottomed_out for pr in pad_results.values()),
            all_tilts_ok=all(pr.tilt_ok for pr in pad_results.values()),
            static_z_check=static_z_check,
            dt_used=dt,
        )


@dataclass(frozen=True)
class SpaceEnvelope3D:
    """Spatial envelope constraints for Method 1 (3D orthogonal 6-pad assembly)."""

    max_length_xy_m: float = 1.25     # Max available horizontal pin-to-pin span [m]
    max_length_z_m: float = 0.90      # Max available vertical pin-to-pin span [m]
    max_od_xy_m: float = 0.120        # Max expanded OD of horizontal pads [m]
    max_od_z_m: float = 0.120         # Max expanded OD of vertical pads [m]
    stroke_fraction: float = 0.52     # Max usable stroke as fraction of pin-to-pin length

    @property
    def max_stroke_xy_m(self) -> float:
        val = self.stroke_fraction * self.max_length_xy_m - 0.03
        if val <= 0.04:
            raise ValueError("max_length_xy_m too small to accommodate mandrel + stroke")
        return val

    @property
    def max_stroke_z_m(self) -> float:
        val = self.stroke_fraction * self.max_length_z_m - 0.03
        if val <= 0.04:
            raise ValueError("max_length_z_m too small to accommodate mandrel + stroke")
        return val


@dataclass(frozen=True)
class Goals3D:
    """Output acceleration, tilt, and structural goals for 3D optimization."""

    max_accel_xy_g: float = 4.0       # Target max horizontal mass acceleration [g]
    max_accel_z_g: float = 4.0        # Target max vertical mass acceleration [g]
    max_tilt_deg: float = 15.0        # Strictly enforced spherical-joint max tilt [deg]
    min_sf_static_z: float = 1.25     # Static 1g Z-pad non-trigger safety factor
    min_sf_structural: float = 1.20   # Min yield / buckling / ductility safety factor
    stroke_margin: float = 0.92       # Max stroke utilization fraction


@dataclass
class Optimization3DResult:
    """Result bundle from space-constrained 3D orthogonal assembly optimization."""

    feasible: bool
    assembly: OrthogonalAssembly3D
    params_xy: ExpansionTubeParams
    params_z: ExpansionTubeParams
    result: Assembly3DResult
    violations: Dict[str, float]
    relaxation_advice: List[str]
    n_evaluations: int


def diagnose_3d_relaxations(
    *,
    envelope: SpaceEnvelope3D,
    goals: Goals3D,
    config: Assembly3DConfig,
    result: Assembly3DResult,
    assembly: OrthogonalAssembly3D,
    violations: Dict[str, float],
    material: MaterialModel,
) -> List[str]:
    """Generate concrete quantitative relaxation suggestions when 3D goals cannot be met."""
    advice: List[str] = []

    # 1. Spherical-joint tilt violation
    max_tilt_xy = max(
        result.pads["+X"].max_tilt_deg,
        result.pads["-X"].max_tilt_deg,
        result.pads["+Y"].max_tilt_deg,
        result.pads["-Y"].max_tilt_deg,
    )
    max_tilt_z = max(result.pads["+Z"].max_tilt_deg, result.pads["-Z"].max_tilt_deg)
    tan_lim = math.tan(math.radians(goals.max_tilt_deg))

    if max_tilt_xy > goals.max_tilt_deg + 1e-3:
        # Horizontal pads swing due to vertical displacement u_z (and cross horizontal u_y/u_x)
        u_perp = max(result.peak_disp_m_xyz[2], math.hypot(result.peak_disp_m_xyz[1], result.peak_disp_m_xyz[2]))
        req_len_xy_mm = (u_perp / max(tan_lim, 1e-3) + max(result.peak_disp_m_xyz[0], result.peak_disp_m_xyz[1])) * 1e3 * 1.05
        advice.append(
            f"[수평 조인트 틸트 초과: {max_tilt_xy:.1f}° > {goals.max_tilt_deg:.1f}°] "
            f"① 수평 공간 L_max,XY를 최소 {req_len_xy_mm:.0f} mm 이상으로 늘리거나, "
            f"② 허용 틸트각을 {math.ceil(max_tilt_xy + 1.0):.0f}°로 완화, "
            f"③ 수직 목표 가속도({goals.max_accel_z_g:.1f}g)를 높여 Z 변위를 줄이세요."
        )

    if max_tilt_z > goals.max_tilt_deg + 1e-3:
        u_horiz = math.hypot(result.peak_disp_m_xyz[0], result.peak_disp_m_xyz[1])
        req_len_z_mm = (u_horiz / max(tan_lim, 1e-3) + result.peak_disp_m_xyz[2]) * 1e3 * 1.05
        advice.append(
            f"[수직 조인트 틸트 초과: {max_tilt_z:.1f}° > {goals.max_tilt_deg:.1f}°] "
            f"① 수직 공간 L_max,Z를 최소 {req_len_z_mm:.0f} mm 이상으로 늘리거나, "
            f"② 허용 틸트각을 {math.ceil(max_tilt_z + 1.0):.0f}°로 완화, "
            f"③ 수평 목표 가속도({goals.max_accel_xy_g:.1f}g)를 높여 수평 변위를 줄이세요."
        )

    # 2. Acceleration violations
    pk_xy = max(result.peak_accel_g_xyz[0], result.peak_accel_g_xyz[1])
    pk_z = result.peak_accel_g_xyz[2]
    if pk_xy > goals.max_accel_xy_g + 1e-3:
        advice.append(
            f"[수평 출력 가속도 초과: {pk_xy:.2f}g > {goals.max_accel_xy_g:.2f}g] "
            f"① 수평 목표 가속도를 {pk_xy + 0.2:.1f}g 이상으로 완화하거나, "
            f"② 수평 공간 L_max,XY를 늘려 더 긴 스트로크로 감속하세요."
        )
    if pk_z > goals.max_accel_z_g + 1e-3:
        extra = ""
        if config.include_gravity and material.rate_sensitive:
            extra = " (참고: 1g 정적 지지 + 강재 속도효과로 저가속도 하한이 높으므로 알루미늄 재질 변경도 효과적입니다)"
        advice.append(
            f"[수직 출력 가속도 초과: {pk_z:.2f}g > {goals.max_accel_z_g:.2f}g] "
            f"① 수직 목표 가속도를 {pk_z + 0.2:.1f}g 이상으로 완화하거나, "
            f"② 수직 공간 L_max,Z를 확대하세요.{extra}"
        )

    # 3. Stroke / bottoming-out violations
    for label, keys, cur_len in (
        ("수평(XY)", ("+X", "-X", "+Y", "-Y"), envelope.max_length_xy_m),
        ("수직(Z)", ("+Z", "-Z"), envelope.max_length_z_m),
    ):
        pk_s = max(result.pads[k].peak_stroke for k in keys)
        lim_s = assembly.struts[keys[0]].absorber.stroke_limit
        if pk_s > goals.stroke_margin * lim_s:
            req_L_mm = ((pk_s / goals.stroke_margin + 0.03) / envelope.stroke_fraction) * 1e3
            advice.append(
                f"[{label} 스트로크 부족: {pk_s*1e3:.0f} mm / 한계 {lim_s*1e3:.0f} mm] "
                f"{label} 공간 길이를 최소 {req_L_mm:.0f} mm 이상으로 늘리거나 목표 출력 가속도를 높이세요."
            )

    # 4. Static Z support violation
    if config.include_gravity and result.static_z_check.SF_static_trigger < goals.min_sf_static_z:
        advice.append(
            f"[Z축 1g 정적 지지 미달: {result.static_z_check.SF_static_trigger:.2f}× < {goals.min_sf_static_z:.2f}×] "
            f"수직 목표 가속도({goals.max_accel_z_g:.1f}g)가 너무 낮아 1g 자중을 버틸 확관력을 확보하기 어렵습니다. "
            f"수직 목표 가속도를 높이거나 속도민감도가 낮은 재질(Al6061 등)을 사용하세요."
        )

    # 5. Outer diameter / structural safety violations
    if violations.get("od_xy", 0.0) > 1e-4 or violations.get("od_z", 0.0) > 1e-4:
        advice.append(
            "[패드 외경 공간 초과] 허용 외경 D_max를 늘리거나 고강도 재질(S355)로 변경하세요."
        )
    if violations.get("sf_struct", 0.0) > 1e-4:
        advice.append(
            "[튜브 좌굴/파단 안전율 미달] 허용 외경 D_max 확대 또는 연성이 높은 재질(S235, STS304) 사용을 권장합니다."
        )

    if not advice:
        advice.append("모든 공간·출력 가속도·조인트 틸트·정적 지지 조건을 만족합니다.")
    return advice


def optimize_assembly_3d(
    *,
    envelope: SpaceEnvelope3D,
    goals: Goals3D,
    config: Assembly3DConfig,
    pulse_x: PulseSpec | None = None,
    pulse_y: PulseSpec | None = None,
    pulse_z: PulseSpec | None = None,
    material: MaterialModel | str = "S235_mild_steel",
    friction: float = 0.12,
    rate_effect: bool = True,
    maxiter: int = 20,
    popsize: int = 6,
    seed: int = 42,
) -> Optimization3DResult:
    """Optimize 3D orthogonal 6-pad dimensions purely from mass, shocks, space envelope & output goals.

    Strictly enforces max spherical-joint tilt angle, output accelerations (X/Y/Z),
    spatial envelope (L_max, D_max), 1g static support, and structural safety factors.
    Returns actionable quantitative relaxation advice if infeasible.
    """
    mat = get_material(material) if isinstance(material, str) else material
    stroke_xy = envelope.max_stroke_xy_m
    stroke_z = envelope.max_stroke_z_m

    di_xy_max = max(0.025, envelope.max_od_xy_m * 0.85)
    di_xy_min = min(0.025, di_xy_max * 0.45)
    di_z_max = max(0.025, envelope.max_od_z_m * 0.85)
    di_z_min = min(0.025, di_z_max * 0.45)

    bounds = [
        (di_xy_min, di_xy_max),
        (0.0010, min(0.010, di_xy_max * 0.13)),
        (0.05, 0.24),
        (10.0, 30.0),
        (di_z_min, di_z_max),
        (0.0010, min(0.010, di_z_max * 0.13)),
        (0.05, 0.24),
        (10.0, 30.0),
    ]

    sim_cfg_strict = Assembly3DConfig(
        mass=config.mass,
        include_gravity=config.include_gravity,
        t_end=config.t_end,
        dt=config.dt,
        max_steps=config.max_steps,
        max_tilt_deg_limit=goals.max_tilt_deg,
    )

    eval_count = [0]

    def evaluate(vec: np.ndarray, fast_mode: bool = True):
        eval_count[0] += 1
        d_xy, t_xy, e_xy, a_xy, d_z, t_z, e_z, a_z = [float(v) for v in vec]
        p_xy = ExpansionTubeParams(
            inner_diameter=d_xy,
            thickness=t_xy,
            mandrel_diameter=d_xy * (1.0 + e_xy),
            cone_angle_deg=a_xy,
            stroke_length=stroke_xy,
            tube_length=stroke_xy + 0.05,
            friction=friction,
            rate_effect=rate_effect,
        )
        p_z = ExpansionTubeParams(
            inner_diameter=d_z,
            thickness=t_z,
            mandrel_diameter=d_z * (1.0 + e_z),
            cone_angle_deg=a_z,
            stroke_length=stroke_z,
            tube_length=stroke_z + 0.05,
            friction=friction,
            rate_effect=rate_effect,
        )
        asm = OrthogonalAssembly3D.from_params(
            params_x=p_xy,
            params_y=p_xy,
            params_z=p_z,
            material=mat,
            pin_length_x=envelope.max_length_xy_m,
            pin_length_y=envelope.max_length_xy_m,
            pin_length_z=envelope.max_length_z_m,
        )
        cfg_use = (
            Assembly3DConfig(
                mass=config.mass,
                include_gravity=config.include_gravity,
                t_end=config.t_end,
                dt=max(config.dt or 0.0, 4e-4) if fast_mode else config.dt,
                max_steps=config.max_steps,
                max_tilt_deg_limit=goals.max_tilt_deg,
            )
            if fast_mode
            else sim_cfg_strict
        )
        res = asm.simulate_3d_base_shock(
            pulse_x=pulse_x, pulse_y=pulse_y, pulse_z=pulse_z, config=cfg_use
        )

        # Violations (all <= 0 when feasible)
        c_xy = asm.struts["+X"].absorber.characteristics(compute_alpha_opt=False)
        c_z = asm.struts["-Z"].absorber.characteristics(compute_alpha_opt=False)
        od_xy = 2.0 * (c_xy.R1 + 0.5 * c_xy.t1)
        od_z = 2.0 * (c_z.R1 + 0.5 * c_z.t1)

        pk_ax_xy = max(res.peak_accel_g_xyz[0], res.peak_accel_g_xyz[1])
        pk_ax_z = res.peak_accel_g_xyz[2]
        pk_tilt = max(pr.max_tilt_deg for pr in res.pads.values())
        pk_util = max(pr.stroke_utilization for pr in res.pads.values())
        min_sf = min(
            c_xy.SF_yield, c_xy.SF_euler, c_xy.SF_local_buckle, c_xy.SF_ductility,
            c_z.SF_yield, c_z.SF_euler, c_z.SF_local_buckle, c_z.SF_ductility,
        )

        violations: Dict[str, float] = {
            "accel_xy": max(0.0, (pk_ax_xy - goals.max_accel_xy_g) / goals.max_accel_xy_g),
            "accel_z": max(0.0, (pk_ax_z - goals.max_accel_z_g) / goals.max_accel_z_g),
            "tilt": max(0.0, (pk_tilt - goals.max_tilt_deg) / goals.max_tilt_deg),
            "stroke": max(0.0, (pk_util - goals.stroke_margin) / goals.stroke_margin),
            "od_xy": max(0.0, (od_xy - envelope.max_od_xy_m) / envelope.max_od_xy_m),
            "od_z": max(0.0, (od_z - envelope.max_od_z_m) / envelope.max_od_z_m),
            "sf_struct": max(0.0, (goals.min_sf_structural - min_sf) / goals.min_sf_structural),
            "sf_static_z": (
                max(0.0, (goals.min_sf_static_z - res.static_z_check.SF_static_trigger) / goals.min_sf_static_z)
                if config.include_gravity
                else 0.0
            ),
        }
        tot_viol = sum(v * v + 12.0 * v for v in violations.values())
        feasible = all(v <= 1e-4 for v in violations.values()) and (not res.any_bottomed_out) and res.all_tilts_ok
        obj = asm.total_tube_mass() + 1e4 * tot_viol
        return obj, feasible, violations, asm, p_xy, p_z, res

    def obj_fn(vec: np.ndarray) -> float:
        clamped = np.array([np.clip(vec[i], bounds[i][0], bounds[i][1]) for i in range(8)])
        try:
            score, *_ = evaluate(clamped, fast_mode=True)
            return score
        except ValueError:
            return 1e9

    de = differential_evolution(
        obj_fn,
        bounds=bounds,
        seed=seed,
        maxiter=maxiter,
        popsize=popsize,
        tol=1e-2,
        polish=False,
        updating="deferred",
    )
    nm = minimize(
        obj_fn,
        de.x,
        method="Nelder-Mead",
        bounds=bounds,
        options={"maxiter": 60, "xatol": 5e-4, "fatol": 1e-3},
    )
    best_x = nm.x if nm.fun <= de.fun else de.x
    best_x = np.array([np.clip(best_x[i], bounds[i][0], bounds[i][1]) for i in range(8)])

    _, feasible, violations, asm, p_xy, p_z, res = evaluate(best_x, fast_mode=False)
    advice = diagnose_3d_relaxations(
        envelope=envelope,
        goals=goals,
        config=sim_cfg_strict,
        result=res,
        assembly=asm,
        violations=violations,
        material=mat,
    )

    return Optimization3DResult(
        feasible=feasible,
        assembly=asm,
        params_xy=p_xy,
        params_z=p_z,
        result=res,
        violations=violations,
        relaxation_advice=advice,
        n_evaluations=eval_count[0],
    )
