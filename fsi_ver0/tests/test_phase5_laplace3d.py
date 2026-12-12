"""Phase 5 unit & physics verification tests for laplace_3d.py."""

import os
import sys
import unittest
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.analytical import WATER_20C, coaxial_3d_open_ends_correction
from fsi_ver0.laplace_3d import solve_3d_axisymmetric_laplace


class TestPhase5Laplace3D(unittest.TestCase):
    def test_closed_ends_recovers_exact_2d_fritz_limit(self):
        # Rigid cylinder with closed top & bottom lids has zero axial flow -> C_L == 1.0000!
        res = solve_3d_axisymmetric_laplace(
            r_inner=0.025, r_outer=0.045, length=0.30,
            mode_profile="rigid", top_bc="closed_lid", bottom_bc="closed_lid",
            rho=WATER_20C.density, nr_annulus=20, nz_tube=20,
        )
        self.assertLess(abs(res["C_L_3D"] - 1.0), 0.002)

    def test_open_ends_matches_exact_bessel_fourier_series(self):
        # Verify 3D FEM vs exact analytical 3D Bessel-Fourier series across L/D = 1, 2, 5
        r1, r2 = 0.025, 0.040
        d = 2.0 * r1
        for ld in (1.0, 2.0, 5.0):
            L = ld * d
            c_exact = coaxial_3d_open_ends_correction(r1, r2, L, n_modes=30)
            res = solve_3d_axisymmetric_laplace(
                r_inner=r1, r_outer=r2, length=L,
                mode_profile="rigid", top_bc="open_pressure_zero",
                bottom_bc="open_pressure_zero",
                nr_annulus=24, nz_tube=40,
            )
            rel_err = abs(res["C_L_3D"] - c_exact) / c_exact
            self.assertLess(rel_err, 0.015)  # < 1.5% across all L/D

    def test_cantilever_fluid_cap_end_leakage_monotonic_in_LD(self):
        # With open water above cantilever tip, C_L must increase monotonically with L/D
        # and stay strictly in (0, 1)
        r1, r2 = 0.025, 0.15
        d = 2.0 * r1
        cls = []
        for ld in (2.0, 5.0, 12.0):
            res = solve_3d_axisymmetric_laplace(
                r_inner=r1, r_outer=r2, length=ld * d,
                mode_profile="cantilever", top_bc="fluid_cap", bottom_bc="closed_lid",
                nr_annulus=20, nz_tube=36,
            )
            cls.append(res["C_L_3D"])
        self.assertTrue(0.4 < cls[0] < cls[1] < cls[2] < 1.0)


if __name__ == "__main__":
    unittest.main()
