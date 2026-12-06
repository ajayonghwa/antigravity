"""Dynamic integration, energy audit, and goal-driven optimization tests."""

from __future__ import annotations

import unittest

import numpy as np

from crash_pad.core.dynamics import (
    DynamicConfig,
    G_STD,
    PulseLobe,
    PulseSpec,
    simulate_base_acceleration,
    simulate_external_impact,
)
from crash_pad.core.expansion_tube import ExpansionTubeAbsorber, ExpansionTubeParams
from crash_pad.core.materials import create_custom_material
from crash_pad.core.optimizer import (
    DesignBounds,
    DesignGoals,
    SpaceEnvelope,
    optimize_expansion_tube,
    recommend_designs,
)


class TestDynamicsAndOptimizer(unittest.TestCase):
    def _sample_absorber(self, stroke_length: float = 0.45, rate_effect: bool = True) -> ExpansionTubeAbsorber:
        # Sized for ~17 kN quasi-static (~35 kN dynamic with mild-steel Cowper-Symonds DAF)
        params = ExpansionTubeParams(
            inner_diameter=0.052,
            thickness=0.0018,
            mandrel_diameter=0.058,
            cone_angle_deg=18.0,
            stroke_length=stroke_length,
            friction=0.12,
            rate_effect=rate_effect,
        )
        return ExpansionTubeAbsorber(params, "S235_mild_steel")

    def test_base_10g_50ms_pulse_attenuation_and_energy(self) -> None:
        """1000 kg mass + 10g 50ms rect base pulse: check attenuation, energy, and impulse."""
        ab = self._sample_absorber(stroke_length=0.50)
        pulse = PulseSpec(pulse_type="rect", amplitude_g=10.0, duration=0.050)
        cfg = DynamicConfig(mass=1000.0)
        res = simulate_base_acceleration(ab, pulse, cfg)

        # Energy conservation residual must be tiny (< 0.5%)
        self.assertLess(res.energy_balance_rel_err, 5e-3)
        # Significant acceleration attenuation from 10g down to < 5g
        self.assertLess(res.peak_mass_accel_g, 5.0)
        self.assertFalse(res.bottomed_out)
        # Irreversible plastic stroke retained after unloading
        self.assertGreater(res.final_plastic_stroke, 0.15)
        self.assertAlmostEqual(res.final_plastic_stroke, res.peak_stroke, delta=0.01)

        # Exact momentum / impulse identity (including small elastic springback -z'(t_end)):
        # int a_mass dt = v_x(t_end) = Delta_v_g - z'(t_end)
        dv_base = pulse.velocity_change_mps()
        dv_mass = float(np.trapezoid(res.mass_accel_g * G_STD, res.t))
        self.assertAlmostEqual(dv_mass, dv_base - float(res.rel_vel[-1]), delta=0.03)

    def test_long_step_pulse_triggers_bottoming_out(self) -> None:
        """A sustained 10g step lasting too long must bottom out a finite-stroke pad."""
        ab = self._sample_absorber(stroke_length=0.20)
        pulse = PulseSpec(pulse_type="rect", amplitude_g=10.0, duration=0.120)
        cfg = DynamicConfig(mass=1000.0, t_end=0.18)
        res = simulate_base_acceleration(ab, pulse, cfg)

        self.assertTrue(res.bottomed_out)
        self.assertGreater(res.peak_mass_accel_g, 10.0)
        self.assertLess(res.energy_balance_rel_err, 1e-2)

    def test_external_impact_energy_conservation(self) -> None:
        """1000 kg impacting at 5 m/s (12.5 kJ) must stop cleanly with exact energy balance."""
        ab = self._sample_absorber(stroke_length=0.55)
        cfg = DynamicConfig(mass=1000.0)
        v0 = 5.0
        res = simulate_external_impact(ab, v0=v0, config=cfg)

        e_init = 0.5 * cfg.mass * v0 * v0
        self.assertFalse(res.bottomed_out)
        self.assertLess(res.energy_balance_rel_err, 5e-3)
        # Almost all initial KE dissipated plastically (final KE tiny)
        self.assertGreater(res.total_energy_absorbed / e_init, 0.98)
        # No artificial tensile pull-back
        self.assertGreaterEqual(float(np.min(res.force)), -1e-6)

    def test_bidirectional_reversing_base_pulse(self) -> None:
        """Bidirectional pair responds symmetrically to reversing +/- base acceleration."""
        ab = self._sample_absorber(stroke_length=0.40)
        # Positive pulse then negative pulse
        def rev_accel(t: float) -> float:
            if 0.0 <= t < 0.03:
                return 8.0 * G_STD
            if 0.08 <= t < 0.11:
                return -8.0 * G_STD
            return 0.0

        pulse = PulseSpec(pulse_type="custom", custom_fn=rev_accel)
        cfg = DynamicConfig(mass=1000.0, t_end=0.22, bidirectional=True)
        res = simulate_base_acceleration(ab, pulse, cfg)

        self.assertLess(res.energy_balance_rel_err, 5e-3)
        self.assertGreater(float(np.max(res.force)), 10e3)
        self.assertLess(float(np.min(res.force)), -10e3)

    def test_goal_driven_optimizer_10g_50ms(self) -> None:
        """Auto-optimizer finds a feasible expansion tube for 1000kg, 10g 50ms, <=3.5g, <=0.45m."""
        pulse = PulseSpec(pulse_type="rect", amplitude_g=10.0, duration=0.050)
        cfg = DynamicConfig(mass=1000.0)
        goals = DesignGoals(
            max_accel_g=3.5,
            max_stroke_m=0.45,
            stroke_margin=0.90,
            min_sf_yield=1.20,
            min_sf_euler=1.50,
            min_sf_local=1.20,
            min_sf_ductility=1.20,
            objective="min_mass",
        )
        bounds = DesignBounds(
            inner_diameter_m=(0.045, 0.140),
            thickness_m=(0.0015, 0.006),
            expansion_ratio=(0.06, 0.24),
            cone_angle_deg=(10.0, 28.0),
        )
        opt = optimize_expansion_tube(
            goals=goals,
            dyn_config=cfg,
            pulse=pulse,
            material="S235_mild_steel",
            bounds=bounds,
            friction=0.12,
            maxiter=20,
            popsize=8,
            seed=7,
        )
        self.assertTrue(opt.feasible, msg=f"Violations: {opt.constraint_violations}")
        self.assertLessEqual(opt.dynamic_result.peak_mass_accel_g, goals.max_accel_g + 1e-6)
        self.assertLessEqual(
            opt.dynamic_result.peak_stroke, goals.max_stroke_m * goals.stroke_margin + 1e-6
        )
        self.assertFalse(opt.dynamic_result.bottomed_out)
        self.assertGreaterEqual(opt.characteristics.SF_yield, goals.min_sf_yield - 1e-6)
        self.assertGreaterEqual(opt.characteristics.SF_euler, goals.min_sf_euler - 1e-6)
        self.assertGreaterEqual(opt.characteristics.SF_ductility, goals.min_sf_ductility - 1e-6)

    def test_unilateral_rebound_peak_stroke_ignores_gap_separation(self) -> None:
        """After elastic springback opens a negative gap z < 0, peak_stroke stays compressive max."""
        ab = self._sample_absorber(stroke_length=0.50, rate_effect=False)
        # Long tail so tiny elastic rebound drifts far negative (z < 0)
        cfg = DynamicConfig(mass=1000.0, t_end=1.5, bidirectional=False)
        res = simulate_external_impact(ab, v0=1.2, config=cfg)

        self.assertLess(float(np.min(res.stroke)), -0.02)
        self.assertAlmostEqual(res.peak_stroke, float(np.max(res.stroke)), places=9)
        self.assertFalse(res.bottomed_out)

    def test_rk4_stability_guard_and_rect_half_open(self) -> None:
        """max_steps too small raises ValueError; rect pulse is half-open [0, duration)."""
        pulse = PulseSpec(pulse_type="rect", amplitude_g=10.0, duration=0.050)
        self.assertEqual(pulse.shape_value(0.0), 1.0)
        self.assertEqual(pulse.shape_value(0.050), 0.0)

        ab = self._sample_absorber(stroke_length=0.40)
        bad_cfg = DynamicConfig(mass=1000.0, t_end=1.0, max_steps=15)
        with self.assertRaises(ValueError):
            simulate_base_acceleration(ab, pulse, bad_cfg)

    def test_multi_lobe_waveforms_and_energy_balance(self) -> None:
        """Verify double_sine, double_triangle, triple_triangle (bipolar & unipolar)."""
        ab = self._sample_absorber(stroke_length=0.45)
        cfg_bi = DynamicConfig(mass=1000.0, bidirectional=True)
        cfg_uni = DynamicConfig(mass=1000.0, bidirectional=False)

        for ptype in ("double_sine", "double_triangle", "triple_triangle"):
            p_bi = PulseSpec(pulse_type=ptype, amplitude_g=10.0, duration=0.060, polarity="bipolar")
            p_uni = PulseSpec(pulse_type=ptype, amplitude_g=10.0, duration=0.060, polarity="unipolar")

            # Verify bipolar has both + and - lobes, unipolar is >= 0
            ts = np.linspace(0.0, 0.060, 600, endpoint=False)
            vals_bi = [p_bi.shape_value(float(t)) for t in ts]
            vals_uni = [p_uni.shape_value(float(t)) for t in ts]
            self.assertGreater(max(vals_bi), 0.95)
            self.assertLess(min(vals_bi), -0.95)
            self.assertGreaterEqual(min(vals_uni), 0.0)

            res_bi = simulate_base_acceleration(ab, p_bi, cfg_bi)
            res_uni = simulate_base_acceleration(ab, p_uni, cfg_uni)
            self.assertLess(res_bi.energy_balance_rel_err, 5e-3)
            self.assertLess(res_uni.energy_balance_rel_err, 5e-3)

    def test_custom_material_and_space_recommender(self) -> None:
        """Custom 5-property material + space-constrained 3-design recommender."""
        custom_mat = create_custom_material(
            "Custom SS400",
            E_GPa=205.0,
            nu=0.30,
            rho=7850.0,
            sigma_y_MPa=245.0,
            eps_fracture=0.28,
        )
        env = SpaceEnvelope(max_outer_diameter_m=0.100, max_total_length_m=0.500)
        pulse = PulseSpec(pulse_type="double_triangle", amplitude_g=10.0, duration=0.060, polarity="bipolar")
        cfg = DynamicConfig(mass=1000.0, bidirectional=True)

        bundle = recommend_designs(
            envelope=env,
            dyn_config=cfg,
            pulse=pulse,
            max_accel_g=3.5,
            material=custom_mat,
            maxiter=15,
            popsize=6,
            seed=11,
        )
        self.assertTrue(bundle.any_feasible, msg=bundle.diagnosis)
        self.assertEqual(set(bundle.candidates.keys()), {"min_mass", "min_stroke", "min_peak_g"})
        for name, cand in bundle.candidates.items():
            if cand.feasible:
                exp_od = 2.0 * (cand.characteristics.R1 + 0.5 * cand.characteristics.t1)
                self.assertLessEqual(exp_od, env.max_outer_diameter_m + 1e-4, msg=name)
                self.assertLessEqual(cand.dynamic_result.peak_mass_accel_g, 3.5 + 1e-3, msg=name)

    def test_asymmetric_lobes_and_static_load_check(self) -> None:
        """Verify per-lobe asymmetric triple_triangle & static deadweight support check."""
        lobes = (
            PulseLobe(amplitude_g=12.0, duration=0.020, peak_ratio=0.35),
            PulseLobe(amplitude_g=-7.5, duration=0.030, peak_ratio=0.50),
            PulseLobe(amplitude_g=4.0, duration=0.025, peak_ratio=0.60),
        )
        pulse = PulseSpec(pulse_type="triple_triangle", lobes=lobes)
        self.assertAlmostEqual(pulse.total_duration, 0.075, places=9)
        # Verify exact peak amplitudes inside each lobe
        self.assertAlmostEqual(pulse.accel_mps2(0.020 * 0.35) / G_STD, 12.0, places=6)
        self.assertAlmostEqual(pulse.accel_mps2(0.020 + 0.030 * 0.50) / G_STD, -7.5, places=6)
        self.assertAlmostEqual(pulse.accel_mps2(0.050 + 0.025 * 0.60) / G_STD, 4.0, places=6)

        # Verify numerical integral matches theoretical velocity_change_mps
        ts = np.linspace(0.0, 0.075, 15000)
        vals = np.array([pulse.accel_mps2(float(t)) for t in ts])
        _trapz = getattr(np, "trapezoid", None) or getattr(np, "trapz")
        self.assertAlmostEqual(float(_trapz(vals, ts)), pulse.velocity_change_mps(), delta=0.02)

        ab = self._sample_absorber(stroke_length=0.45)
        res = simulate_base_acceleration(ab, pulse, DynamicConfig(mass=1000.0, bidirectional=True))
        self.assertLess(res.energy_balance_rel_err, 5e-3)

        # Static load check: 1g (9.81 kN) safe; 25 kN (> F_ss ~ 17 kN) fails trigger safety!
        st_ok = ab.evaluate_static_load(1000.0 * G_STD, min_sf_trigger=1.25)
        self.assertTrue(st_ok.is_safe)
        self.assertGreater(st_ok.SF_static_trigger, 1.25)
        self.assertGreater(st_ok.elastic_deflection_m, 0.0)

        st_fail = ab.evaluate_static_load(25_000.0, min_sf_trigger=1.25)
        self.assertFalse(st_fail.is_safe)
        self.assertLess(st_fail.SF_static_trigger, 1.0)


if __name__ == "__main__":
    unittest.main()
