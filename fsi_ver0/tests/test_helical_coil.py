"""Unit & physics verification tests for helical_coil.py."""

import os
import sys
import unittest
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.analytical import WATER_20C
from fsi_ver0.helical_coil import (
    HelicalCoilSpec,
    export_helical_coil_matrix27_macro,
    helical_frenet_frame,
    rotate_coil_added_mass_to_global_3d,
    solve_helical_meridional_2d,
)


class TestHelicalCoil(unittest.TestCase):
    def test_frenet_frame_orthonormal_and_right_handed(self):
        for th in (0.0, 0.7, np.pi / 2.0, 2.3):
            n_r, t_vec, b_vec = helical_frenet_frame(th, pitch_angle_rad=0.15)
            Q = np.column_stack([n_r, t_vec, b_vec])
            np.testing.assert_allclose(Q.T @ Q, np.eye(3), atol=1e-14)
            self.assertAlmostEqual(float(np.linalg.det(Q)), 1.0, places=14)

    def test_rotation_preserves_eigenvalues_and_symmetry(self):
        mr, mb, mc = 0.55, 0.42, -0.48
        m_cc, m_cL = rotate_coil_added_mass_to_global_3d(1.1, 0.12, mr, mb, mc)
        np.testing.assert_allclose(m_cc, m_cc.T, atol=1e-14)
        np.testing.assert_allclose(m_cL, m_cL.T, atol=1e-14)
        eigs = np.sort(np.linalg.eigvalsh(m_cc))
        np.testing.assert_allclose(eigs, [0.0, mb, mr], atol=1e-14)

    def test_meridional_bem_and_matrix27_export(self):
        spec = HelicalCoilSpec(
            r_inner_cyl=0.20, r_outer_vessel=0.35, tube_od=0.020,
            radial_gap=0.010, turn_pitch=0.040, n_turns=5,
        )
        res = solve_helical_meridional_2d(spec, rho=WATER_20C.density, n_panels_tube=36)
        # Tight wall & turns must amplify radial added mass > isolated M1, and negative cyl coupling
        self.assertGreater(res["m_a_radial"], res["m1_isolated"])
        self.assertLess(res["m_a_cyl_radial"], 0.0)
        self.assertLess(res["symmetry_error"], 1e-3)

        mac, summary = export_helical_coil_matrix27_macro(
            spec, res["m_a_radial"], res["m_a_binormal"], res["m_a_cyl_radial"],
            n_stations_per_turn=8, n_turns_export=1,
        )
        self.assertTrue(summary["passed"])
        self.assertIn("ET, 271, MATRIX27", mac)


if __name__ == "__main__":
    unittest.main()
