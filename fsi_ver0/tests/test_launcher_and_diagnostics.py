"""Tests for Auto-Diagnostics engine and Unified Launcher (all 4 JSON templates)."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts")))

from fsi_ver0.analytical import WATER_20C
from fsi_ver0.diagnostics import evaluate_2d_bem_diagnostics
from fsi_ver0.laplace_2d import Laplace2DBEMSolver, make_circle_body
from fsi_run import run_from_config_dict

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


class TestLauncherAndDiagnostics(unittest.TestCase):
    def test_diagnostics_pass_and_warn_on_coarse_panel_tight_gap(self):
        # Tight 1 mm gap between two R=20mm cylinders with coarse 16 panels (~7.8mm >> 0.5mm)
        # MUST trigger a WARN on Panel Resolution vs Min Gap!
        c1 = make_circle_body("c1", -0.0205, 0.0, 0.020, n_panels=16)
        c2 = make_circle_body("c2", +0.0205, 0.0, 0.020, n_panels=16)
        res = Laplace2DBEMSolver([c1, c2], rho=WATER_20C.density).solve_added_mass()
        diag = evaluate_2d_bem_diagnostics([c1, c2], res["M_a"], WATER_20C.density, 1482.0, res["symmetry_error"])
        self.assertEqual(diag["overall"], "WARN")
        self.assertEqual(diag["checks"][0]["status"], "WARN")

    def test_all_four_json_example_templates_run_cleanly(self):
        for fname in (
            "01_2d_section_dxf.json",
            "02_axi3d_vertical_dxf.json",
            "03_helical_coil.json",
            "04_plate_and_damping.json",
        ):
            cfg_path = os.path.join(ROOT, "examples", fname)
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            res = run_from_config_dict(cfg)
            self.assertIsInstance(res, dict)
            if fname == "01_2d_section_dxf.json":
                self.assertEqual(res["diagnostics"]["overall"], "PASS")
                self.assertTrue(res["ansys_matrix27"]["passed"])
            elif fname == "02_axi3d_vertical_dxf.json":
                self.assertTrue(res["matrix27"]["passed"])
            elif fname == "03_helical_coil.json":
                self.assertTrue(res["matrix27"]["passed"])
            elif fname == "04_plate_and_damping.json":
                self.assertTrue(res["annular_damping"]["matrix27_export"]["passed"])


if __name__ == "__main__":
    unittest.main()
