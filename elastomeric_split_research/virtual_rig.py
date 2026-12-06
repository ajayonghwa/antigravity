"""Independent physics-based Virtual Rubber Test Rig (Zero Inverse Crime!).

Simulates a realistic elastomeric isolator specimen in the vertical axial direction
using an independent continuum-inspired rheological model (NO VRM exponential kernel
and NO Bouc-Wen ODE!):

    F_total(t) = M(u_max_side) * [F_hyper(u) + F_prony(t)] + F_iwan(u)

Independent physical mechanisms:
    1. Asymmetric Hyperelastic Backbone F_hyper(u):
       - Compression (u < 0): stiff (~9x tension) with quadratic stiffening.
       - Tension (u > 0): softer with mild cavitation-like initial softening.
    2. 3-Branch Generalized Maxwell (Prony) Viscoelasticity F_prony(t):
       - Exact force-space drive: df_el = F_hyper(u_target) - F_hyper(u_prev)
         (eliminates O(du^3) kink error across u = 0!).
       - Relaxation times tau = (0.45 s, 18.0 s, 60.0 s): generates rate-dependent
         hysteresis AND partial stress relaxation during test pauses (0 s, 30 s, 300 s).
    3. Independent Tension/Compression Mullins (Scragging) Softening M(u_max_side):
       - Virgin specimen starts ~14% stiffer on Cycle 1 (`u_char = 6.5 mm`) and stabilizes
         over Cycles 2-3, tracked separately for tension (`u_max_pos`) and compression (`u_max_neg`).
    4. Parallel 6-Slider Iwan (Jenkins/Masing) Dry-Friction Elastoplastic Bank F_iwan(u):
       - Piecewise-linear elastic-perfectly-plastic sliders (ZERO exponential VRM kernel!).
       - Each slider's yield limit scales smoothly with a baseline residual + strain magnitude
         (|u|), naturally creating leaf-shaped rubber loops with a small persistent rate-independent
         residual force at u = 0 even after very long pauses.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Tuple

import numpy as np


@dataclass
class VirtualRubberSpec:
    """Physical parameters of the independent virtual rubber isolator specimen (mm, N, s)."""

    k_tens_base: float = 3800.0
    k_comp_base: float = 34000.0
    trans_sharp: float = 1.6
    comp_stiff_c2: float = 4200.0
    tens_soft_amp: float = 2600.0
    tens_soft_rate: float = 0.55

    # 3-branch Prony viscoelastic fractions & relaxation times (s)
    prony_g: Tuple[float, ...] = (0.14, 0.12, 0.05)
    prony_tau: Tuple[float, ...] = (0.45, 18.0, 60.0)

    # Mullins / Scragging softening (visible on Cycle 1 at 6 mm, decoupled tension/comp)
    mullins_max_soft: float = 0.14
    mullins_u_char: float = 6.5

    # 6-element Iwan (Jenkins/Masing) elastoplastic slider bank (non-exponential!)
    # Yield displacements u_y_i (mm) spanning micro-slip to macro-slip
    iwan_uy: Tuple[float, ...] = (0.15, 0.40, 0.85, 1.50, 2.50, 4.00)
    iwan_w: Tuple[float, ...] = (0.12, 0.16, 0.20, 0.20, 0.18, 0.14)
    # Base residual friction (persists after pause) + strain-proportional leaf friction
    iwan_base_t: float = 1300.0     # N tension base residual slip capacity
    iwan_base_c: float = 3600.0     # N compression base residual slip capacity
    iwan_leaf_t: float = 0.11       # dimensionless strain-proportional tension leaf ratio
    iwan_leaf_c: float = 0.15       # dimensionless strain-proportional compression leaf ratio


class VirtualRubberRig:
    """Stateful physical virtual test rig (Hyperelastic + Prony + Mullins + Iwan sliders)."""

    def __init__(self, spec: VirtualRubberSpec | None = None) -> None:
        self.spec = spec or VirtualRubberSpec()
        self.reset()

    def reset(self) -> None:
        self.u_prev: float = 0.0
        self.f_el_prev: float = 0.0
        self.q_prony: np.ndarray = np.zeros(len(self.spec.prony_g), dtype=np.float64)
        self.iwan_f: np.ndarray = np.zeros(len(self.spec.iwan_uy), dtype=np.float64)
        self.u_max_pos: float = 0.0
        self.u_max_neg: float = 0.0
        self.t_cur: float = 0.0

    def _sigmoid(self, z: float) -> Tuple[float, float]:
        if z >= 0.0:
            ez = math.exp(-min(z, 700.0))
            return 1.0 / (1.0 + ez), z + math.log1p(ez)
        ez = math.exp(max(z, -700.0))
        return ez / (1.0 + ez), math.log1p(ez)

    def _elastic_force(self, u: float) -> float:
        s = self.spec
        _, sp = self._sigmoid(s.trans_sharp * u)
        f_lin = s.k_comp_base * u + ((s.k_tens_base - s.k_comp_base) / s.trans_sharp) * (
            sp - math.log(2.0)
        )
        if u < 0.0:
            return f_lin - 0.5 * s.comp_stiff_c2 * (u * u)
        return f_lin + s.tens_soft_amp * (1.0 - math.exp(-s.tens_soft_rate * u))

    def step(self, u_target: float, dt: float) -> float:
        """Advance virtual specimen to u_target over time increment dt > 0 (seconds)."""
        s = self.spec
        u_t = float(u_target)
        du = u_t - self.u_prev
        u_mid = 0.5 * (self.u_prev + u_t)

        f_el = self._elastic_force(u_t)
        df_el = f_el - self.f_el_prev

        # Decoupled tension / compression Mullins damage
        if u_t > self.u_max_pos:
            self.u_max_pos = u_t
        if -u_t > self.u_max_neg:
            self.u_max_neg = -u_t
        u_side_max = self.u_max_pos if u_t >= 0.0 else self.u_max_neg
        mullins_factor = 1.0 + s.mullins_max_soft * math.exp(-u_side_max / s.mullins_u_char)

        # 1. Exact force-space Prony Maxwell integration: dq_i/dt + q_i/tau_i = g_i * dF_el/dt
        f_prony = 0.0
        for idx, (gi, tau_i) in enumerate(zip(s.prony_g, s.prony_tau)):
            if dt > 0.0:
                a = dt / tau_i
                e_dec = math.exp(-min(a, 700.0))
                phi1 = (1.0 - e_dec) / a if a > 1.0e-8 else (1.0 - 0.5 * a)
                self.q_prony[idx] = self.q_prony[idx] * e_dec + gi * df_el * phi1
            f_prony += self.q_prony[idx]

        # 2. 6-slider parallel Iwan (Jenkins) elastoplastic bank (piecewise linear, non-VRM!)
        sig_mid, _ = self._sigmoid(s.trans_sharp * u_mid)
        base_cap = s.iwan_base_c + (s.iwan_base_t - s.iwan_base_c) * sig_mid
        leaf_ratio = s.iwan_leaf_c + (s.iwan_leaf_t - s.iwan_leaf_c) * sig_mid
        f_el_mid = self._elastic_force(u_mid)
        total_slip_cap = base_cap + leaf_ratio * abs(f_el_mid)

        f_iwan = 0.0
        for j, (uy_j, w_j) in enumerate(zip(s.iwan_uy, s.iwan_w)):
            fy_j = w_j * total_slip_cap
            k_j = fy_j / uy_j
            f_tr = self.iwan_f[j] + k_j * du
            if f_tr > fy_j:
                f_tr = fy_j
            elif f_tr < -fy_j:
                f_tr = -fy_j
            self.iwan_f[j] = f_tr
            f_iwan += f_tr

        self.u_prev = u_t
        self.f_el_prev = f_el
        self.t_cur += float(dt)
        return mullins_factor * (f_el + f_prony) + f_iwan

    def hold_pause(self, pause_sec: float, n_steps: int = 50) -> float:
        """Hold constant displacement u_prev for `pause_sec` seconds.

        Prony viscoelastic branches relax exponentially toward 0, while the rate-independent
        Iwan micro-friction component persists as a realistic small residual floor.
        """
        if pause_sec <= 0.0:
            return self.step(self.u_prev, 1.0e-6)
        dt = pause_sec / n_steps
        f_last = 0.0
        for _ in range(n_steps):
            f_last = self.step(self.u_prev, dt)
        return f_last

    def run_waveform(self, u_wave: np.ndarray, t_wave: np.ndarray) -> np.ndarray:
        u_arr = np.asarray(u_wave, dtype=np.float64)
        t_arr = np.asarray(t_wave, dtype=np.float64)
        f_out = np.empty(u_arr.shape[0], dtype=np.float64)
        f_out[0] = self.step(float(u_arr[0]), 1.0e-9)
        for i in range(1, u_arr.shape[0]):
            dt = max(float(t_arr[i] - t_arr[i - 1]), 1.0e-9)
            f_out[i] = self.step(float(u_arr[i]), dt)
        return f_out


def generate_split_lab_dataset(
    pause_sec: float = 20.0,
    amp_tens: float = 6.0,
    amp_comp: float = 6.0,
    n_cycles: int = 3,
    pts_per_cycle: int = 80,
    period_sec: float = 4.0,
    noise_rel: float = 0.006,
    seed: int = 2026,
    spec: VirtualRubberSpec | None = None,
) -> dict[str, np.ndarray]:
    """Generate realistic Case-1 lab datasets + pre-conditioned stationary unseen seismic test."""
    rng = np.random.default_rng(seed)
    n_tot = n_cycles * pts_per_cycle + 1
    phase = np.linspace(0.0, 2.0 * math.pi * n_cycles, n_tot)
    t_cyc = np.linspace(0.0, period_sec * n_cycles, n_tot)

    u_t_wave = 0.5 * amp_tens * (1.0 - np.cos(phase))
    u_c_wave = -0.5 * amp_comp * (1.0 - np.cos(phase))

    # --- Specimen A: Tension-only test (1 pre-check cycle + pause -> 3 recorded cycles) ---
    rig_t = VirtualRubberRig(spec)
    pre_phase = np.linspace(0.0, 2.0 * math.pi, pts_per_cycle + 1)
    pre_t = np.linspace(0.0, period_sec, pts_per_cycle + 1)
    rig_t.run_waveform(0.5 * amp_tens * (1.0 - np.cos(pre_phase)), pre_t)
    f_t_before_pause = rig_t.step(0.0, 1.0e-6)
    f_t_after_pause = rig_t.hold_pause(pause_sec)
    f_t_clean = rig_t.run_waveform(u_t_wave, t_cyc)
    f_t_meas = f_t_clean + rng.normal(0.0, noise_rel * np.max(np.abs(f_t_clean)), size=n_tot)

    # --- Specimen B: Compression-only test (1 pre-check cycle + pause -> 3 recorded cycles) ---
    rig_c = VirtualRubberRig(spec)
    rig_c.run_waveform(-0.5 * amp_comp * (1.0 - np.cos(pre_phase)), pre_t)
    f_c_before_pause = rig_c.step(0.0, 1.0e-6)
    f_c_after_pause = rig_c.hold_pause(pause_sec)
    f_c_clean = rig_c.run_waveform(u_c_wave, t_cyc)
    f_c_meas = f_c_clean + rng.normal(0.0, noise_rel * np.max(np.abs(f_c_clean)), size=n_tot)

    # --- Specimen C: Unseen Seismic Cross-Zero Validation (6 cycles at T=2.0 s, last 2 stationary) ---
    rig_s = VirtualRubberRig(spec)
    n_seis_cyc = 6
    pts_s = 120
    n_s = n_seis_cyc * pts_s + 1
    ph_s = np.linspace(0.0, 2.0 * math.pi * n_seis_cyc, n_s)
    t_s = np.linspace(0.0, 2.0 * n_seis_cyc, n_s)
    u_s_full = np.where(np.sin(ph_s) >= 0.0, amp_tens * np.sin(ph_s), amp_comp * np.sin(ph_s))
    f_s_full = rig_s.run_waveform(u_s_full, t_s)

    return {
        "u_tens": u_t_wave,
        "f_tens": f_t_meas,
        "f_tens_clean": f_t_clean,
        "f_tens_before_pause": np.array([f_t_before_pause]),
        "f_tens_after_pause": np.array([f_t_after_pause]),
        "u_comp": u_c_wave,
        "f_comp": f_c_meas,
        "f_comp_clean": f_c_clean,
        "f_comp_before_pause": np.array([f_c_before_pause]),
        "f_comp_after_pause": np.array([f_c_after_pause]),
        "u_seismic": u_s_full,
        "f_seismic": f_s_full,
        "pts_per_cycle": np.array([pts_per_cycle]),
        "seis_eval_start": np.array([4 * pts_s]),  # Stationary cycles 5-6
    }
