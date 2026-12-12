"""Phase 2 unit & benchmark verification tests for laplace_2d.py.

Verifies the arbitrary-geometry 2D Laplace BEM solver against:
1. Isolated circular cylinder & isolated square section (Blevins 1979).
2. Fritz (1972) concentric cylinders (< 0.5% error).
3. H. Chung & S. S. Chen (1977) eccentric cylinder & 3-cylinder confined bundle (< 1.0% error).
4. Physical invariants on an asymmetric vessel + heavy rectangular block + 4-tube bundle:
   symmetry, positive definiteness, and exact rigid-body translation fluid mass!
"""

import os
import sys
import unittest
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.analytical import (
    WATER_20C,
    CylinderSpec,
    added_mass_isolated_cylinder,
    added_mass_rectangle,
    chung_chen_cylinder_group,
    fritz_concentric_cylinders,
)
from fsi_ver0.laplace_2d import (
    Laplace2DBEMSolver,
    make_circle_body,
    make_rectangle_body,
)


class TestPhase2Laplace2D(unittest.TestCase):
    def test_isolated_circle_and_square(self):
        rho = WATER_20C.density
        r = 0.03
        solver = Laplace2DBEMSolver([make_circle_body("c1", 0.0, 0.0, r, n_panels=96)], rho=rho)
        res = solver.solve_added_mass()
        m_exact = added_mass_isolated_cylinder(r, rho)
        err_x = abs(res["M_a"][0, 0] - m_exact) / m_exact
        err_y = abs(res["M_a"][1, 1] - m_exact) / m_exact
        self.assertLess(err_x, 0.005)
        self.assertLess(err_y, 0.005)
        self.assertLess(abs(res["M_a"][0, 1]) / m_exact, 1e-10)

        # Isolated square of side a=0.05 vs Blevins conformal mapping (1.51 * pi/4 * rho * a^2)
        a = 0.05
        sq_solver = Laplace2DBEMSolver(
            [make_rectangle_body("sq", 0.0, 0.0, a, a, panels_per_side=32)], rho=rho
        )
        sq_res = sq_solver.solve_added_mass()
        m_sq_ref = added_mass_rectangle(a, a, rho)
        rel_err_sq = abs(sq_res["M_a"][0, 0] - m_sq_ref) / m_sq_ref
        self.assertLess(rel_err_sq, 0.01)

    def test_benchmark_vs_fritz_concentric(self):
        rho = WATER_20C.density
        r1, r2 = 0.025, 0.040
        fritz = fritz_concentric_cylinders(r1, r2, rho)
        bodies = [
            make_circle_body("inner", 0.0, 0.0, r1, n_panels=96, is_outer=False),
            make_circle_body("outer", 0.0, 0.0, r2, n_panels=96, is_outer=True),
        ]
        res = Laplace2DBEMSolver(bodies, rho=rho).solve_added_mass()
        ma_bem_x = res["M_a"][np.ix_([0, 2], [0, 2])]
        rel_err = np.max(np.abs(ma_bem_x - fritz["M_a"])) / np.max(np.abs(fritz["M_a"]))
        self.assertLess(rel_err, 0.005)  # < 0.5% error
        self.assertLess(res["symmetry_error"], 5e-4)

    def test_benchmark_vs_chung_chen_bundle(self):
        rho = WATER_20C.density
        r_tube = 0.015
        r_outer = 0.090
        pitch_r = 0.038
        angles = [0.0, 2.0 * np.pi / 3.0, 4.0 * np.pi / 3.0]
        cyls = [
            CylinderSpec(pitch_r * np.cos(a), pitch_r * np.sin(a), r_tube, f"t{i+1}")
            for i, a in enumerate(angles)
        ]
        cc_res = chung_chen_cylinder_group(cyls, r_outer=r_outer, rho=rho, n_harmonics=14)

        bodies = [
            make_circle_body(c.name, c.x, c.y, c.radius, n_panels=72, is_outer=False)
            for c in cyls
        ]
        bodies.append(make_circle_body("outer", 0.0, 0.0, r_outer, n_panels=120, is_outer=True))
        bem_res = Laplace2DBEMSolver(bodies, rho=rho).solve_added_mass()

        ma_cc = cc_res["M_a"]
        ma_bem = bem_res["M_a"]
        # Check relative max-norm error on full matrix AND specifically on inner-tube block
        rel_err_full = np.max(np.abs(ma_bem - ma_cc)) / np.max(np.abs(ma_cc))
        rel_err_tubes = np.max(np.abs(ma_bem[:6, :6] - ma_cc[:6, :6])) / np.max(np.abs(ma_cc[:6, :6]))
        self.assertLess(rel_err_full, 0.01)   # < 1%
        self.assertLess(rel_err_tubes, 0.01)  # < 1%

    def test_asymmetric_vessel_block_and_tubes_invariants(self):
        rho = WATER_20C.density
        outer = make_circle_body("vessel", 0.0, 0.0, 0.20, n_panels=120, is_outer=True)
        heavy = make_rectangle_body("heavy_block", -0.05, 0.0, 0.09, 0.14, panels_per_side=24)
        tubes = [
            make_circle_body("tube1", 0.055, 0.045, 0.012, n_panels=48),
            make_circle_body("tube2", 0.055, -0.045, 0.012, n_panels=48),
            make_circle_body("tube3", 0.105, 0.0, 0.012, n_panels=48),
        ]
        bodies = tubes + [heavy, outer]
        solver = Laplace2DBEMSolver(bodies, rho=rho)
        res = solver.solve_added_mass()
        ma = res["M_a"]

        # 1) Symmetry & positive definiteness
        self.assertLess(res["symmetry_error"], 1e-3)
        self.assertGreater(res["min_eigenvalue"], 0.0)

        # 2) Rigid-body translation along x and y must equal exact total fluid mass!
        n_bodies = len(bodies)
        vx = np.zeros(2 * n_bodies)
        vy = np.zeros(2 * n_bodies)
        vx[0::2] = 1.0
        vy[1::2] = 1.0
        fluid_area = outer.area - heavy.area - sum(t.area for t in tubes)
        m_fluid_exact = rho * fluid_area
        self.assertAlmostEqual(float(vx @ ma @ vx), m_fluid_exact, delta=0.005 * m_fluid_exact)
        self.assertAlmostEqual(float(vy @ ma @ vy), m_fluid_exact, delta=0.005 * m_fluid_exact)

        # 3) Interior potential evaluation sanity check (no NaNs)
        pts = np.array([[0.02, 0.0], [0.08, 0.02]])
        self.assertTrue(np.all(solver.is_inside_fluid(pts)))
        w = np.zeros(2 * n_bodies)
        w[6] = 1.0  # heavy_block_x unit motion
        phi = solver.evaluate_interior_potential(pts, w)
        self.assertTrue(np.all(np.isfinite(phi)))


if __name__ == "__main__":
    unittest.main()
