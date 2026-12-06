"""Verification tests for Method 1: 3D Orthogonal 6-Pad Assembly with Spherical Joints."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from crash_pad.core.assembly_3d import (
    Assembly3DConfig,
    Goals3D,
    OrthogonalAssembly3D,
    SpaceEnvelope3D,
    optimize_assembly_3d,
    select_spherical_bearing,
)
from crash_pad.core.dynamics import DynamicConfig, PulseLobe, PulseSpec, simulate_base_acceleration
from crash_pad.core.expansion_tube import ExpansionTubeAbsorber, ExpansionTubeParams
from crash_pad.viz.plotting import plot_assembly_3d_dashboard


class TestOrthogonalAssembly3D(unittest.TestCase):
    def _build_sample_assembly(self, pin_len: float = 0.75) -> OrthogonalAssembly3D:
        p_xy = ExpansionTubeParams(
            inner_diameter=0.045,
            thickness=0.0015,
            mandrel_diameter=0.0505,
            cone_angle_deg=24.0,
            stroke_length=0.35,
            friction=0.12,
        )
        p_z = ExpansionTubeParams(
            inner_diameter=0.048,
            thickness=0.0018,
            mandrel_diameter=0.0545,
            cone_angle_deg=24.0,
            stroke_length=0.40,
            friction=0.12,
        )
        return OrthogonalAssembly3D.from_params(
            params_x=p_xy,
            params_y=p_xy,
            params_z=p_z,
            material="S235_mild_steel",
            pin_length_x=pin_len,
            pin_length_y=pin_len,
            pin_length_z=pin_len,
        )

    def test_pure_z_shock_matches_1d_model(self) -> None:
        """Pure Z-axis shock (no gravity) must match 1D expansion simulation with zero X/Y drift."""
        asm = self._build_sample_assembly()
        pulse_z = PulseSpec(pulse_type="rect", amplitude_g=10.0, duration=0.050)

        res3d = asm.simulate_3d_base_shock(
            pulse_z=pulse_z,
            config=Assembly3DConfig(mass=1000.0, include_gravity=False, t_end=0.35),
        )
        res1d = simulate_base_acceleration(
            asm.struts["-Z"].absorber,
            pulse_z,
            DynamicConfig(mass=1000.0, t_end=0.35, bidirectional=True),
        )

        self.assertLess(res3d.energy_balance_rel_err, 5e-4)
        self.assertAlmostEqual(res3d.peak_disp_m_xyz[0], 0.0, places=10)
        self.assertAlmostEqual(res3d.peak_disp_m_xyz[1], 0.0, places=10)
        self.assertAlmostEqual(res3d.pads["-Z"].peak_stroke, res1d.peak_stroke, delta=2e-3)
        self.assertAlmostEqual(res3d.peak_accel_g_xyz[2], res1d.peak_mass_accel_g, delta=0.08)
        self.assertAlmostEqual(res3d.pads["-Z"].max_tilt_deg, 0.0, places=9)
        # Perpendicular X/Y pads swing due to Z displacement!
        self.assertGreater(res3d.pads["+X"].max_tilt_deg, 5.0)

    def test_simultaneous_3axis_shock_energy_and_bearings(self) -> None:
        """Simultaneous X+Y+Z shock + 1g gravity: verify 3D energy balance, tilts, and GEH bearings."""
        asm = self._build_sample_assembly(pin_len=1.25)
        px = PulseSpec(
            pulse_type="double_triangle",
            lobes=(PulseLobe(8.0, 0.025, 0.45), PulseLobe(-6.0, 0.030, 0.50)),
        )
        py = PulseSpec(pulse_type="half_sine", amplitude_g=5.0, duration=0.040)
        pz = PulseSpec(pulse_type="rect", amplitude_g=10.0, duration=0.050)

        res = asm.simulate_3d_base_shock(
            pulse_x=px,
            pulse_y=py,
            pulse_z=pz,
            config=Assembly3DConfig(mass=1000.0, include_gravity=True, max_tilt_deg_limit=15.0),
        )

        self.assertLess(res.energy_balance_rel_err, 5e-3)
        self.assertTrue(res.static_z_check.is_safe)
        self.assertFalse(res.any_bottomed_out)
        self.assertTrue(res.all_tilts_ok)
        # All 3 axes respond simultaneously
        self.assertGreater(res.peak_accel_g_xyz[0], 1.0)
        self.assertGreater(res.peak_accel_g_xyz[1], 1.0)
        self.assertGreater(res.peak_accel_g_xyz[2], 1.5)
        for pr in res.pads.values():
            self.assertTrue(pr.bearing.load_ok)
            self.assertGreaterEqual(pr.bearing.load_safety_factor, 2.0)

    def test_short_pin_length_flags_tilt_violation(self) -> None:
        """Short pin-to-pin length must exceed spherical joint tilt limit and flag all_tilts_ok=False."""
        asm_short = self._build_sample_assembly(pin_len=0.45)
        pz = PulseSpec(pulse_type="rect", amplitude_g=10.0, duration=0.050)
        res = asm_short.simulate_3d_base_shock(
            pulse_z=pz,
            config=Assembly3DConfig(mass=1000.0, include_gravity=True, max_tilt_deg_limit=15.0),
        )
        self.assertFalse(res.all_tilts_ok)
        self.assertGreater(res.pads["+X"].max_tilt_deg, 15.0)

    def test_bearing_selector_and_3d_plot(self) -> None:
        """Bearing catalog picks valid GEH size and 3D Matplotlib dashboard saves cleanly."""
        b = select_spherical_bearing(peak_force_per_pad_N=45_000.0, max_tilt_deg=12.0)
        self.assertTrue(b.load_ok)
        self.assertTrue(b.tilt_ok)
        self.assertGreaterEqual(b.C0_static_kN, 90.0)

        asm = self._build_sample_assembly(pin_len=0.80)
        res = asm.simulate_3d_base_shock(
            pulse_x=PulseSpec(pulse_type="half_sine", amplitude_g=6.0, duration=0.040),
            pulse_z=PulseSpec(pulse_type="rect", amplitude_g=10.0, duration=0.050),
            config=Assembly3DConfig(mass=1000.0, include_gravity=True),
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "method1_3d.png"
            fig = plot_assembly_3d_dashboard(asm, res, target_accel_g=4.0, save_path=p)
            plt.close(fig)
            self.assertTrue(p.exists())
            self.assertGreater(p.stat().st_size, 15_000)

    def test_3d_space_optimizer_enforces_tilt_and_gives_relaxation_advice(self) -> None:
        """3D optimizer strictly enforces max_tilt_deg and emits concrete relaxation advice when tight."""
        px = PulseSpec(
            pulse_type="double_triangle",
            lobes=(PulseLobe(8.0, 0.025, 0.45), PulseLobe(-6.0, 0.030, 0.50)),
        )
        py = PulseSpec(pulse_type="half_sine", amplitude_g=5.0, duration=0.040)
        pz = PulseSpec(pulse_type="rect", amplitude_g=10.0, duration=0.050)
        cfg = Assembly3DConfig(mass=1000.0, include_gravity=True)

        # Case 1: Sufficient space -> strictly feasible including max_tilt <= 15 deg
        env_ok = SpaceEnvelope3D(max_length_xy_m=1.25, max_length_z_m=0.90, max_od_xy_m=0.12, max_od_z_m=0.12)
        goals_ok = Goals3D(max_accel_xy_g=4.0, max_accel_z_g=4.0, max_tilt_deg=15.0)
        opt_ok = optimize_assembly_3d(
            envelope=env_ok,
            goals=goals_ok,
            config=cfg,
            pulse_x=px,
            pulse_y=py,
            pulse_z=pz,
            maxiter=12,
            popsize=5,
            seed=19,
        )
        self.assertTrue(opt_ok.feasible, msg=f"Violations: {opt_ok.violations}, Advice: {opt_ok.relaxation_advice}")
        self.assertTrue(opt_ok.result.all_tilts_ok)
        self.assertLessEqual(max(pr.max_tilt_deg for pr in opt_ok.result.pads.values()), 15.0 + 1e-3)
        self.assertLessEqual(opt_ok.result.peak_accel_g_xyz[2], 4.0 + 1e-2)

        # Case 2: Overly tight horizontal length + strict 10 deg tilt -> infeasible with quantitative advice
        env_tight = SpaceEnvelope3D(max_length_xy_m=0.55, max_length_z_m=0.70, max_od_xy_m=0.10, max_od_z_m=0.10)
        goals_tight = Goals3D(max_accel_xy_g=3.0, max_accel_z_g=3.0, max_tilt_deg=10.0)
        opt_fail = optimize_assembly_3d(
            envelope=env_tight,
            goals=goals_tight,
            config=cfg,
            pulse_x=px,
            pulse_y=py,
            pulse_z=pz,
            maxiter=8,
            popsize=4,
            seed=23,
        )
        self.assertFalse(opt_fail.feasible)
        self.assertGreaterEqual(len(opt_fail.relaxation_advice), 1)
        joined = " ".join(opt_fail.relaxation_advice)
        self.assertTrue(("틸트" in joined) or ("가속도" in joined) or ("스트로크" in joined))


if __name__ == "__main__":
    unittest.main()
