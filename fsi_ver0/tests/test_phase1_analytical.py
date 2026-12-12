"""Phase 1 unit & physics verification tests for analytical.py."""

import os
import sys
import unittest
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.analytical import (
    WATER_20C,
    WATER_300C_PWR,
    CylinderSpec,
    added_mass_ellipse,
    added_mass_flat_plate,
    added_mass_isolated_cylinder,
    added_mass_rectangle,
    check_potential_flow_validity,
    chung_chen_cylinder_group,
    coaxial_3d_open_ends_correction,
    dong_3d_length_correction_isolated,
    eccentric_cylinder_self_added_mass,
    fritz_concentric_cylinders,
)


class TestPhase1Analytical(unittest.TestCase):
    def test_isolated_bodies(self):
        rho = WATER_20C.density
        r = 0.025
        m_cyl = added_mass_isolated_cylinder(r, rho)
        self.assertAlmostEqual(m_cyl, rho * np.pi * r**2, places=10)
        # Flat plate of width 2R equals cylinder of radius R
        self.assertAlmostEqual(added_mass_flat_plate(2.0 * r, rho), m_cyl, places=10)
        # Ellipse with a=R equals cylinder of radius R regardless of b
        self.assertAlmostEqual(added_mass_ellipse(r, 3.0 * r, rho), m_cyl, places=10)
        # Square section C_m = 1.51 * pi/4 * rho * a^2
        a = 0.05
        m_sq = added_mass_rectangle(a, a, rho)
        self.assertAlmostEqual(m_sq, 1.51 * rho * np.pi * (a / 2.0) ** 2, places=10)

    def test_fritz_concentric_identities(self):
        r1, r2 = 0.02, 0.03
        res = fritz_concentric_cylinders(r1, r2, WATER_20C.density)
        ma = res["M_a"]
        # Symmetry & positive definiteness
        np.testing.assert_allclose(ma, ma.T, atol=1e-12)
        eigs = np.linalg.eigvalsh(ma)
        self.assertTrue(np.all(eigs > 0.0))
        # Exact determinant = M1 * M2
        det = np.linalg.det(ma)
        self.assertAlmostEqual(det, res["M1_displaced"] * res["M2_displaced"], places=10)
        # Rigid-body translation: [1, 1] M_a [1, 1]^T = M_fluid_annulus
        ones = np.array([1.0, 1.0])
        self.assertAlmostEqual(float(ones @ ma @ ones), res["M_fluid_annulus"], places=10)
        # Row 0 sum = -M1_displaced
        self.assertAlmostEqual(float(ma[0, 0] + ma[0, 1]), -res["M1_displaced"], places=10)

    def test_chung_chen_matches_fritz_exact(self):
        r1, r2 = 0.02, 0.035
        fritz = fritz_concentric_cylinders(r1, r2, WATER_20C.density)
        cc = chung_chen_cylinder_group(
            [CylinderSpec(0.0, 0.0, r1, "inner")],
            r_outer=r2,
            rho=WATER_20C.density,
            n_harmonics=8,
            include_outer_dofs=True,
        )
        ma = cc["M_a"]
        # x-DOFs are indices 0 (inner_x) and 2 (outer_x)
        ma_x = ma[np.ix_([0, 2], [0, 2])]
        np.testing.assert_allclose(ma_x, fritz["M_a"], rtol=1e-12, atol=1e-12)
        # y-DOFs are indices 1 and 3
        ma_y = ma[np.ix_([1, 3], [1, 3])]
        np.testing.assert_allclose(ma_y, fritz["M_a"], rtol=1e-12, atol=1e-12)
        # x-y cross coupling must be zero
        np.testing.assert_allclose(ma[np.ix_([0, 2], [1, 3])], 0.0, atol=1e-12)

    def test_chung_chen_matches_eccentric_bipolar(self):
        r1, r2, ecc = 0.02, 0.05, 0.015
        m_par, m_perp = eccentric_cylinder_self_added_mass(r1, r2, ecc, WATER_20C.density)
        cc = chung_chen_cylinder_group(
            [CylinderSpec(ecc, 0.0, r1, "ecc_cyl")],
            r_outer=r2,
            rho=WATER_20C.density,
            n_harmonics=16,
            include_outer_dofs=True,
        )
        ma = cc["M_a"]
        self.assertAlmostEqual(ma[0, 0], m_par, delta=1e-6 * m_par)
        self.assertAlmostEqual(ma[1, 1], m_perp, delta=1e-6 * m_perp)

    def test_chung_chen_multi_cylinder_physics(self):
        # 3-cylinder equilateral triangle inside outer vessel
        r_tube = 0.015
        r_outer = 0.10
        pitch_r = 0.04
        angles = [0.0, 2.0 * np.pi / 3.0, 4.0 * np.pi / 3.0]
        cyls = [
            CylinderSpec(pitch_r * np.cos(a), pitch_r * np.sin(a), r_tube, f"t{i+1}")
            for i, a in enumerate(angles)
        ]
        res = chung_chen_cylinder_group(cyls, r_outer=r_outer, rho=WATER_20C.density, n_harmonics=14)
        ma = res["M_a"]
        # 1) Symmetry to machine precision
        self.assertLess(res["symmetry_error"], 1e-11)
        # 2) Strictly positive definite
        self.assertGreater(res["min_eigenvalue"], 0.0)
        # 3) Rigid-body translation along x: v = [1,0, 1,0, 1,0, 1,0]
        vx = np.array([1, 0, 1, 0, 1, 0, 1, 0], dtype=float)
        m_fluid_expected = WATER_20C.density * np.pi * (r_outer**2 - 3.0 * r_tube**2)
        self.assertAlmostEqual(float(vx @ ma @ vx), m_fluid_expected, delta=1e-9 * m_fluid_expected)
        # 4) Row sum for each inner cylinder x-DOF equals -m_displaced_i
        m_disp_tube = WATER_20C.density * np.pi * r_tube**2
        for k in range(3):
            row_sum_x = float(ma[2 * k, :] @ vx)
            self.assertAlmostEqual(row_sum_x, -m_disp_tube, delta=1e-9 * m_disp_tube)

    def test_3d_correction_limits(self):
        # Isolated Dong correction approaches 1 for large L/D and decreases for small L/D
        c_short = dong_3d_length_correction_isolated(1.0)
        c_long = dong_3d_length_correction_isolated(50.0)
        self.assertLess(c_short, 0.7)
        self.assertGreater(c_long, 0.98)
        # Exact 3D coaxial open-ends correction: approaches 1 as L -> inf, < 1 for finite L
        c_coax_short = coaxial_3d_open_ends_correction(0.02, 0.03, length=0.05)
        c_coax_long = coaxial_3d_open_ends_correction(0.02, 0.03, length=2.0)
        self.assertTrue(0.1 < c_coax_short < 0.7)
        self.assertGreater(c_coax_long, 0.95)
        self.assertLessEqual(c_coax_long, 1.0 + 1e-9)

    def test_validity_checks(self):
        v_ok = check_potential_flow_validity(
            freq_hz=50.0, char_length=0.05, gap=0.01, amplitude=1e-4,
            submergence_depth=1.0, tank_length=1.5, fluid=WATER_20C,
        )
        self.assertTrue(v_ok["all_valid"])
        v_hot = check_potential_flow_validity(
            freq_hz=300.0, char_length=0.05, gap=0.005, amplitude=1e-4,
            submergence_depth=1.0, tank_length=2.0, fluid=WATER_300C_PWR,
        )
        self.assertTrue(v_hot["incompressible_ok"])  # local scale 0.05m still incompressible


if __name__ == "__main__":
    unittest.main()
