"""Unit & analytical benchmark tests for Axisymmetric 3D Laplace BEM (m=0 UZ & m=1 UX/UY)."""

import os
import sys
import unittest
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.analytical import WATER_20C
from fsi_ver0.axisymmetric_3d import (
    Axisymmetric3DBEMSolver,
    export_axisymmetric_3d_matrix27,
    make_axi_cylindrical_vessel,
    make_axi_disk,
    make_axi_hemisphere_dome,
    make_axi_sphere,
)


class TestAxisymmetric3DBEM(unittest.TestCase):
    def test_isolated_sphere_exact_vertical_and_lateral(self):
        # Exact 3D added mass of a sphere of radius R: M_a = (2/3) * pi * rho * R^3
        # Must match BOTH m=0 (vertical) and m=1 (lateral)!
        rho = WATER_20C.density
        R = 0.10
        m_exact = (2.0 / 3.0) * np.pi * rho * R**3
        sphere = make_axi_sphere("Sphere", 0.0, R, n_panels=48)
        res = Axisymmetric3DBEMSolver([sphere], rho=rho).solve_added_mass(direction="both")
        mz = float(res["M_a_vertical_Z"][0, 0])
        mx = float(res["M_a_lateral_XY"][0, 0])
        self.assertLess(abs(mz - m_exact) / m_exact, 0.005)
        self.assertLess(abs(mx - m_exact) / m_exact, 0.005)

    def test_isolated_circular_disk_exact_vertical(self):
        # Exact 3D vertical added mass of a thin circular disk of radius R: M_a = (8/3) * rho * R^3
        rho = WATER_20C.density
        R = 0.15
        m_exact = (8.0 / 3.0) * rho * R**3
        disk = make_axi_disk("ThinDisk", 0.0, R, thickness=0.004, n_radial=36, n_edge=6)
        res = Axisymmetric3DBEMSolver([disk], rho=rho).solve_added_mass(direction="vertical")
        mz = float(res["M_a_vertical_Z"][0, 0])
        # Finite thickness (t/D = 0.0133) physically exceeds zero-thickness (8/3)rho R^3 by ~3-4.5%
        self.assertLess(abs(mz - m_exact) / m_exact, 0.05)

    def test_concentric_spheres_exact_3d_lamb_formula(self):
        # Exact 3D concentric spheres: M11 = (2/3) pi rho R1^3 * (R2^3 + 2 R1^3) / (R2^3 - R1^3)
        rho = WATER_20C.density
        r1, r2 = 0.10, 0.16
        m1_disp = (4.0 / 3.0) * np.pi * rho * r1**3
        m2_disp = (4.0 / 3.0) * np.pi * rho * r2**3
        m11_exact = 0.5 * m1_disp * (r2**3 + 2.0 * r1**3) / (r2**3 - r1**3)
        m12_exact = -(m1_disp + m11_exact)

        s1 = make_axi_sphere("Inner", 0.0, r1, n_panels=40, is_outer=False)
        s2 = make_axi_sphere("Outer", 0.0, r2, n_panels=40, is_outer=True)
        res = Axisymmetric3DBEMSolver([s1, s2], rho=rho).solve_added_mass(direction="both")

        for key in ("M_a_vertical_Z", "M_a_lateral_XY"):
            ma = res[key]
            self.assertLess(abs(ma[0, 0] - m11_exact) / m11_exact, 0.01)
            self.assertLess(abs(ma[0, 1] - m12_exact) / abs(m12_exact), 0.01)
            # Rigid-body translation sum must equal exact 3D fluid annulus mass!
            ones = np.array([1.0, 1.0])
            m_fluid_exact = m2_disp - m1_disp
            self.assertLess(abs(float(ones @ ma @ ones) - m_fluid_exact) / m_fluid_exact, 0.01)

    def test_stacked_disks_and_dome_in_vessel_and_matrix27_export(self):
        rho = WATER_20C.density
        vessel = make_axi_cylindrical_vessel("Vessel", 0.30, -0.35, 0.35)
        disk_lo = make_axi_disk("DiskLower", -0.10, 0.18, 0.02)
        disk_hi = make_axi_disk("DiskUpper",  0.00, 0.14, 0.02)
        dome = make_axi_hemisphere_dome("TopDome", 0.10, 0.12, facing_up=True)

        bodies = [disk_lo, disk_hi, dome, vessel]
        res = Axisymmetric3DBEMSolver(bodies, rho=rho).solve_added_mass(direction="both")
        mz = res["M_a_vertical_Z"]
        mx = res["M_a_lateral_XY"]

        # Exact 3D fluid volume conservation check for both vertical and lateral!
        v_fluid = vessel.volume_3d - (disk_lo.volume_3d + disk_hi.volume_3d + dome.volume_3d)
        m_fluid_exact = rho * v_fluid
        ones = np.ones(len(bodies))
        self.assertLess(abs(float(ones @ mz @ ones) - m_fluid_exact) / m_fluid_exact, 0.015)
        self.assertLess(abs(float(ones @ mx @ ones) - m_fluid_exact) / m_fluid_exact, 0.015)

        # DiskLower <-> DiskUpper must have strong negative vertical cross-coupling
        self.assertLess(mz[0, 1], 0.0)

        mac, summary = export_axisymmetric_3d_matrix27(
            [b.name for b in bodies], [1001, 2001, 3001, 4001], mz, mx
        )
        self.assertTrue(summary["passed"])
        self.assertEqual(summary["n_elements"], 6)
        self.assertIn("ET, 272, MATRIX27", mac)


if __name__ == "__main__":
    unittest.main()
