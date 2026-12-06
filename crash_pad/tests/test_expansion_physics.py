"""Physics and symbolic verification tests for ExpansionTubeAbsorber."""

from __future__ import annotations

import math
import unittest

import sympy as sp

from crash_pad.core.expansion_tube import (
    ExpansionTubeAbsorber,
    ExpansionTubeParams,
    _slab_friction_factor,
)
from crash_pad.core.materials import MaterialModel, get_material


class TestExpansionPhysics(unittest.TestCase):
    def test_sympy_slab_ode_exact_match(self) -> None:
        """Verify closed-form hoop+friction formula against exact SymPy ODE solution."""
        r, R0, R1, B, s0 = sp.symbols("r R0 R1 B sigma_0", positive=True)
        sigma_s = sp.Function("sigma_s")
        # Slab equilibrium on cone: r * d(sigma_s)/dr - B * sigma_s = -(1 + B) * sigma_0
        ode = sp.Eq(r * sp.diff(sigma_s(r), r) - B * sigma_s(r), -(1 + B) * s0)
        sol = sp.dsolve(ode, sigma_s(r), ics={sigma_s(R1): 0})
        expr_at_R0 = sp.simplify(sol.rhs.subs(r, R0))

        # Check numerically against _slab_friction_factor
        for B_val in [1e-9, 0.05, 0.3, 0.8, 2.0]:
            for ratio in [1.05, 1.15, 1.25]:
                sym_val = float(
                    expr_at_R0.subs({R0: 1, R1: sp.Rational(str(ratio)), B: sp.Rational(str(B_val)), s0: 1}).evalf(30)
                )
                num_val = _slab_friction_factor(B_val, math.log(ratio))
                self.assertAlmostEqual(sym_val, num_val, places=10)

    def test_zero_friction_limit_recovers_pure_hoop(self) -> None:
        """At mu=0 and K_hard=0, F_fric=0 and F_hoop = 2*pi*R0*t0*sigma_y*ln(R1/R0)."""
        mat = MaterialModel(
            name="Ideal",
            E=200e9,
            nu=0.3,
            rho=7850.0,
            sigma_y=300e6,
            sigma_u=300e6,
            K_hard=0.0,
            rate_sensitive=False,
        )
        p = ExpansionTubeParams(
            inner_diameter=0.080,
            thickness=0.004,
            mandrel_diameter=0.096,
            cone_angle_deg=15.0,
            stroke_length=0.30,
            friction=0.0,
            yield_criterion="tresca",
            thinning_model="constant",
            rate_effect=False,
        )
        ab = ExpansionTubeAbsorber(p, mat)
        c = ab.characteristics()

        expected_hoop = 2.0 * math.pi * p.R0 * p.thickness * mat.sigma_y * math.log(c.R1 / c.R0)
        self.assertAlmostEqual(c.F_hoop, expected_hoop, delta=1e-6)
        self.assertAlmostEqual(c.F_fric, 0.0, delta=1e-9)
        self.assertGreater(c.F_bend, 0.0)
        self.assertAlmostEqual(c.F_ss, c.F_hoop + c.F_fric + c.F_bend, delta=1e-6)

    def test_zero_expansion_and_small_angle_limits(self) -> None:
        """Forces must vanish smoothly as r_m -> r_i0, and bending vanishes as alpha -> 0."""
        mat = get_material("S235_mild_steel")
        p = ExpansionTubeParams(
            inner_diameter=0.080,
            thickness=0.004,
            mandrel_diameter=0.080 + 1e-7,
            cone_angle_deg=15.0,
            stroke_length=0.30,
            friction=0.15,
        )
        ab = ExpansionTubeAbsorber(p, mat)
        c = ab.characteristics()
        self.assertLess(c.F_ss, 1.0)  # Less than 1 N for 0.1 micron interference
        self.assertEqual(ab.envelope_force(0.0), 0.0)
        self.assertAlmostEqual(ab.envelope_force(p.cone_length, velocity=0.0), c.F_ss, delta=1e-6)

        # Small angle: friction rises, bending drops
        p_small = ExpansionTubeParams(
            inner_diameter=0.080,
            thickness=0.004,
            mandrel_diameter=0.096,
            cone_angle_deg=2.0,
            stroke_length=0.50,
            friction=0.15,
        )
        p_large = p_small.with_updates(cone_angle_deg=35.0)
        c_small = ExpansionTubeAbsorber(p_small, mat).characteristics()
        c_large = ExpansionTubeAbsorber(p_large, mat).characteristics()
        self.assertGreater(c_small.F_fric, c_large.F_fric)
        self.assertLess(c_small.F_bend, c_large.F_bend)

    def test_optimal_cone_angle_exists_interior(self) -> None:
        """With friction > 0, F_ss(alpha) has a well-defined interior minimum."""
        p = ExpansionTubeParams(
            inner_diameter=0.080,
            thickness=0.004,
            mandrel_diameter=0.094,
            cone_angle_deg=15.0,
            stroke_length=0.35,
            friction=0.12,
        )
        ab = ExpansionTubeAbsorber(p, "S235_mild_steel")
        alpha_opt, f_opt = ab.optimal_cone_angle()
        self.assertGreater(alpha_opt, 6.0)
        self.assertLess(alpha_opt, 38.0)

        # Verify f_opt <= neighbors
        for deg in [5.0, alpha_opt - 4.0, alpha_opt + 4.0, 45.0]:
            f_test = ExpansionTubeAbsorber(
                p.with_updates(cone_angle_deg=deg), "S235_mild_steel"
            ).steady_state_force()
            self.assertLessEqual(f_opt, f_test + 1e-3)

    def test_parallel_tubes_scaling_invariance(self) -> None:
        """n_parallel scales force, mass, stiffness, energy linearly; safety factors invariant."""
        p1 = ExpansionTubeParams(
            inner_diameter=0.070,
            thickness=0.003,
            mandrel_diameter=0.082,
            cone_angle_deg=16.0,
            stroke_length=0.35,
            friction=0.12,
            n_parallel=1,
        )
        p4 = p1.with_updates(n_parallel=4)
        c1 = ExpansionTubeAbsorber(p1, "S235_mild_steel").characteristics()
        c4 = ExpansionTubeAbsorber(p4, "S235_mild_steel").characteristics()

        self.assertAlmostEqual(c4.F_ss, 4.0 * c1.F_ss, delta=1e-4)
        self.assertAlmostEqual(c4.tube_mass, 4.0 * c1.tube_mass, delta=1e-8)
        self.assertAlmostEqual(c4.energy_capacity, 4.0 * c1.energy_capacity, delta=1e-3)
        self.assertAlmostEqual(c4.elastic_stiffness, 4.0 * c1.elastic_stiffness, delta=1e-2)
        self.assertAlmostEqual(c4.SF_yield, c1.SF_yield, places=6)
        self.assertAlmostEqual(c4.SF_euler, c1.SF_euler, places=6)
        self.assertAlmostEqual(c4.SF_local_buckle, c1.SF_local_buckle, places=6)
        self.assertAlmostEqual(c4.SF_ductility, c1.SF_ductility, places=6)
        self.assertAlmostEqual(c4.sea, c1.sea, delta=1e-3)
        self.assertAlmostEqual(c4.cfe, c1.cfe, places=6)

    def test_rate_sensitivity_and_thinning_model(self) -> None:
        """Dynamic strain rate increases force; intermediate thinning lowers R1 slightly."""
        p_const = ExpansionTubeParams(
            inner_diameter=0.080,
            thickness=0.004,
            mandrel_diameter=0.096,
            cone_angle_deg=15.0,
            stroke_length=0.30,
            thinning_model="constant",
            rate_effect=True,
        )
        p_thin = p_const.with_updates(thinning_model="intermediate")
        ab_c = ExpansionTubeAbsorber(p_const, "S235_mild_steel")
        ab_t = ExpansionTubeAbsorber(p_thin, "S235_mild_steel")

        self.assertGreater(ab_c.envelope_force(0.15, velocity=5.0), ab_c.envelope_force(0.15, velocity=0.0))
        self.assertLess(ab_t.characteristics().t1, p_const.thickness)
        self.assertLess(ab_t.characteristics().R1, ab_c.characteristics().R1)


if __name__ == "__main__":
    unittest.main()
