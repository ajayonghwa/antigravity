"""Unit & end-to-end tests for SpaceClaim DXF parser and one-click CLI."""

import os
import sys
import tempfile
import unittest
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts")))

from fsi_ver0.analytical import WATER_20C
from fsi_ver0.dxf_reader import load_dxf_cross_section, write_sample_spaceclaim_dxf
from fsi_ver0.laplace_2d import Laplace2DBEMSolver
from fsi_from_dxf import run_dxf_pipeline


class TestDXFPipeline(unittest.TestCase):
    def test_sample_spaceclaim_dxf_auto_detection_and_bem(self):
        with tempfile.TemporaryDirectory() as tmp:
            dxf_file = os.path.join(tmp, "sample.dxf")
            write_sample_spaceclaim_dxf(dxf_file)

            parsed = load_dxf_cross_section(dxf_file, unit="mm")
            # Must detect: 4 tubes, 1 L-shaped heavy baffle, 1 wetted inner vessel wall
            # And auto-ignore: 1 vessel outer wall + 4 hollow tube inner bores = 5 ignored loops!
            self.assertEqual(parsed["n_tubes"], 4)
            self.assertEqual(parsed["n_heavy"], 1)
            self.assertEqual(len(parsed["ignored_loops"]), 5)
            # Wetted vessel inner wall R=200mm -> area ~ pi * 200^2 = 125663.7 mm^2
            self.assertAlmostEqual(parsed["outer_area_mm2"], np.pi * 200.0**2, delta=100.0)

            # Solve BEM and verify rigid-body translation equals exact fluid mass
            bodies = parsed["bodies"]
            res = Laplace2DBEMSolver(bodies, rho=WATER_20C.density).solve_added_mass()
            ma = res["M_a"]
            self.assertLess(res["symmetry_error"], 1e-3)
            self.assertGreater(res["min_eigenvalue"], 0.0)

            vx = np.zeros(2 * len(bodies))
            vx[0::2] = 1.0
            outer_a = bodies[-1].area
            inner_a = sum(b.area for b in bodies[:-1])
            m_fluid_exact = WATER_20C.density * (outer_a - inner_a)
            self.assertAlmostEqual(float(vx @ ma @ vx), m_fluid_exact, delta=0.01 * m_fluid_exact)

    def test_end_to_end_cli_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            dxf_file = os.path.join(tmp, "L_baffle.dxf")
            write_sample_spaceclaim_dxf(dxf_file)
            summary = run_dxf_pipeline(
                dxf_path=dxf_file, unit="mm", water_mode="20C",
                length_m=1.20, tube_thickness_mm=1.5, bc="cantilever",
                n_stations=9, ansys_mode="shell3d", out_dir=tmp,
            )
            self.assertTrue(summary["ansys_matrix27"]["passed"])
            self.assertTrue(os.path.isfile(summary["outputs"]["check_plot"]))
            self.assertTrue(os.path.isfile(summary["outputs"]["ansys_macro"]))
            with open(summary["outputs"]["ansys_macro"], "r", encoding="utf-8") as f:
                mac = f.read()
            self.assertIn("CM, FSI_DUMMY_NODES, NODE", mac)
            self.assertIn("RBE3", mac)
            self.assertIn("ET, 270, MATRIX27", mac)

            # Verify --target-bodies allows picking ANY non-circular body (e.g. L-baffle B1) without layers!
            summary_custom = run_dxf_pipeline(
                dxf_path=dxf_file, unit="mm", target_bodies="1", out_dir=tmp,
            )
            self.assertEqual(summary_custom["detected"]["n_tubes"], 1)
            self.assertEqual(summary_custom["detected"]["n_heavy"], 4)
            self.assertTrue(summary_custom["detected"]["tubes"][0]["name"].startswith("Target1_B1"))


if __name__ == "__main__":
    unittest.main()
