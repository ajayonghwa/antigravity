"""Unit & end-to-end tests for SpaceClaim DXF parser and clean ANSYS mm-ton / SI CLI."""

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
            self.assertEqual(parsed["n_tubes"], 4)
            self.assertEqual(parsed["n_heavy"], 1)
            self.assertEqual(len(parsed["ignored_loops"]), 5)
            self.assertAlmostEqual(parsed["outer_area_mm2"], np.pi * 200.0**2, delta=100.0)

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

    def test_end_to_end_cli_mm_ton_vs_si_consistency(self):
        with tempfile.TemporaryDirectory() as tmp:
            dxf_file = os.path.join(tmp, "L_baffle.dxf")
            write_sample_spaceclaim_dxf(dxf_file)

            # Run identical physical slice: dz = 100 mm (mm_ton) vs dz = 0.1 m (si)
            dir_mm = os.path.join(tmp, "mm")
            dir_si = os.path.join(tmp, "si")
            sum_mm = run_dxf_pipeline(
                dxf_path=dxf_file, dxf_unit="mm", ansys_unit="mm_ton",
                rho=998.2, sonc=1482.0, dz=100.0, out_dir=dir_mm,
            )
            sum_si = run_dxf_pipeline(
                dxf_path=dxf_file, dxf_unit="mm", ansys_unit="si",
                rho=998.2, sonc=1482.0, dz=0.10, out_dir=dir_si,
            )

            self.assertTrue(sum_mm["ansys_matrix27"]["passed"])
            self.assertTrue(sum_si["ansys_matrix27"]["passed"])
            self.assertTrue(os.path.isfile(sum_mm["outputs"]["ma_csv"]))
            # Exact 1000x mass ratio: 1 kg == 1e-3 ton!
            eig_mm = sum_mm["ansys_matrix27"]["min_eigenvalue_kg"]
            eig_si = sum_si["ansys_matrix27"]["min_eigenvalue_kg"]
            self.assertAlmostEqual(eig_mm, eig_si * 1e-3, delta=1e-12 * eig_si)

            with open(sum_mm["outputs"]["ansys_macro"], "r", encoding="utf-8") as f:
                mac = f.read()
            self.assertIn("mm, ton(tonne), s, N, MPa", mac)
            self.assertIn("CM, FSI_DUMMY_NODES, NODE", mac)

            # Verify --target-bodies selects non-circular L-baffle B1 cleanly without layers
            sum_custom = run_dxf_pipeline(
                dxf_path=dxf_file, target_bodies="1", dz=100.0, out_dir=tmp,
            )
            self.assertEqual(sum_custom["detected"]["n_targets"], 1)
            self.assertEqual(sum_custom["detected"]["n_surrounding"], 4)
            self.assertTrue(sum_custom["detected"]["targets"][0]["name"].startswith("Target1_B1"))


if __name__ == "__main__":
    unittest.main()
