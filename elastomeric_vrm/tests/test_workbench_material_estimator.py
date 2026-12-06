"""Unit tests for Workbench 3D solid Yeoh + Prony material estimator across standard & frustum geometries."""

from __future__ import annotations

import math
import unittest

from elastomeric_vrm.config import (
    HorizontalShearParams,
    Isolator3DParams,
    VerticalAsymmetricParams,
)
from elastomeric_vrm.src.workbench_material_estimator import (
    cylinder_geometry,
    estimate_workbench_solid_material,
    frustum_geometry,
    hollow_cylinder_geometry,
    rectangular_geometry,
)


class TestWorkbenchMaterialEstimator(unittest.TestCase):
    def setUp(self) -> None:
        self.params = Isolator3DParams(
            horizontal=HorizontalShearParams(
                kh_b=850.0, fh_0=18000.0, alpha_h=0.12, beta1_h=1200.0, beta2_h=0.025, n_springs=12
            ),
            vertical=VerticalAsymmetricParams(
                kv_bt=4000.0, kv_bc=35000.0, gamma_s=1.2, u_s=0.3,
                fv_0t=2500.0, fv_0c=12000.0, alpha_vp=0.45, alpha_vm=0.65,
            ),
        )

    def test_standard_shape_factors_exact(self) -> None:
        # Solid cylinder: S = D / (4 * t)
        cyl = cylinder_geometry(diameter=200.0, layer_thickness=10.0, n_layers=2)
        self.assertEqual(cyl.n_layers, 2)
        self.assertAlmostEqual(cyl.total_rubber_thickness, 20.0, places=9)
        self.assertAlmostEqual(cyl.layers[0].shape_factor, 5.0, places=9)
        self.assertAlmostEqual(cyl.equiv_shape_factor, 5.0, places=9)

        # Hollow cylinder (inner free): S = (Do - Di) / (4 * t)
        h_free = hollow_cylinder_geometry(d_outer=200.0, d_inner=40.0, layer_thickness=10.0, n_layers=3, inner_bonded=False)
        self.assertAlmostEqual(h_free.layers[0].shape_factor, (200.0 - 40.0) / 40.0, places=9)

        # Hollow cylinder (inner bonded): S = (Do^2 - Di^2) / (4 * Do * t)
        h_bond = hollow_cylinder_geometry(d_outer=200.0, d_inner=40.0, layer_thickness=10.0, n_layers=1, inner_bonded=True)
        self.assertAlmostEqual(h_bond.layers[0].shape_factor, (200.0**2 - 40.0**2) / (4.0 * 200.0 * 10.0), places=9)

        # Rectangular: S = a*b / (2*(a+b)*t)
        rect = rectangular_geometry(width_a=200.0, depth_b=300.0, layer_thickness=10.0, n_layers=2)
        self.assertAlmostEqual(rect.layers[0].shape_factor, 60000.0 / (2.0 * 500.0 * 10.0), places=9)

    def test_two_layer_frustum_shape_factors(self) -> None:
        # 2-layer frustum: D_top=160, D_bot=240, two 10 mm layers, 0 mm shim -> D_mid=200
        fr = frustum_geometry(d_top=160.0, d_bot=240.0, layer_thicknesses=[10.0, 10.0], shim_thickness=0.0)
        self.assertEqual(fr.n_layers, 2)
        self.assertTrue(fr.is_tapered)
        self.assertAlmostEqual(fr.total_rubber_thickness, 20.0, places=9)

        # Layer 1: D1=160 -> D2=200, slant = sqrt(10^2 + 20^2) = sqrt(500)
        a1_eff = 0.5 * (0.25 * math.pi * 160.0**2 + 0.25 * math.pi * 200.0**2)
        a1_free = math.pi * 180.0 * math.hypot(10.0, 20.0)
        self.assertAlmostEqual(fr.layers[0].shape_factor, a1_eff / a1_free, places=9)
        # Bottom layer is wider than top layer -> S2 > S1
        self.assertGreater(fr.layers[1].shape_factor, fr.layers[0].shape_factor)

    def test_yeoh_prony_estimate_accuracy_and_table(self) -> None:
        # Use a realistic laminated bearing where Kelly K_bulk inversion sits cleanly inside [500, 5000] MPa
        cyl = cylinder_geometry(diameter=300.0, layer_thickness=10.0, n_layers=6)
        est1 = estimate_workbench_solid_material(
            self.params, cyl, target_period_sec=2.0, ref_shear_strain=1.0, n_prony=1
        )
        # Exact tan(delta) == 2 * xi_eq check
        self.assertAlmostEqual(est1.prony_tan_delta_check, 2.0 * est1.xi_eq, places=6)
        self.assertGreater(est1.yeoh_c10_mpa, est1.yeoh_no_prony_c10_mpa)
        self.assertGreater(est1.yeoh_d1_inv_mpa, 0.0)

        # Broadband 3-term Prony check
        est3 = estimate_workbench_solid_material(
            self.params, cyl, target_period_sec=2.0, ref_shear_strain=1.0, n_prony=3
        )
        self.assertEqual(len(est3.prony_terms), 3)
        self.assertAlmostEqual(est3.prony_tan_delta_check, 2.0 * est3.xi_eq, places=5)

        # APDL export & Korean table formatting
        apdl = est1.to_apdl_material_commands(mat_id=1, use_prony=True)
        self.assertIn("TB, HYPER, 1, 1, 3, YEOH", apdl)
        self.assertIn("TB, PRONY, 1, , 1, SHEAR", apdl)
        tbl = est1.format_korean_table()
        self.assertIn("Yeoh 3rd Order", tbl)
        self.assertIn("Prony Shear Relaxation", tbl)


if __name__ == "__main__":
    unittest.main()
