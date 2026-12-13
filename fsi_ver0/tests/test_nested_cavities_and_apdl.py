"""Tests for multi-cavity nested cylinders, dry solid interiors, and collision-free APDL IDs."""

import os
import sys
import tempfile
import unittest
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts")))

from fsi_ver0.analytical import WATER_20C, fritz_concentric_cylinders
from fsi_ver0.dxf_reader import load_dxf_cross_section, solve_dxf_multi_cavity_bem
from fsi_from_dxf import run_dxf_pipeline


def _write_concentric_dxf(path: str, radii_mm):
    lines = ["0", "SECTION", "2", "ENTITIES"]
    for r in radii_mm:
        lines.extend(["0", "CIRCLE", "8", "0", "10", "0.0", "20", "0.0", "40", f"{r:.4f}"])
    lines.extend(["0", "ENDSEC", "0", "EOF"])
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


class TestNestedCavitiesAndAPDL(unittest.TestCase):
    def test_single_concentric_hollow_tube_in_thick_vessel_matches_fritz(self):
        # Thick vessel (540/500 mm) + 1 hollow inner tube (100/90 mm) -> 4 concentric circles!
        # Must strip ONLY 540mm exterior wall and ignore 90mm empty inner bore!
        rho = WATER_20C.density
        with tempfile.TemporaryDirectory() as tmp:
            dxf = os.path.join(tmp, "concentric2.dxf")
            _write_concentric_dxf(dxf, [270.0, 250.0, 50.0, 45.0])
            res = solve_dxf_multi_cavity_bem(dxf, rho=rho, unit="mm", circle_panels=72)
            self.assertEqual(res["n_cavities"], 1)
            fritz = fritz_concentric_cylinders(0.050, 0.250, rho)
            ma_x = res["M_a"][np.ix_([0, 2], [0, 2])]
            rel_err = np.max(np.abs(ma_x - fritz["M_a"])) / np.max(np.abs(fritz["M_a"]))
            self.assertLess(rel_err, 0.005)

    def test_three_layer_nested_cylinders_exact_superposition_and_dry_interior(self):
        # 3 nested cylinders:
        #   Vessel:      OD=540 (R=270), ID=500 (R=250)
        #   CoreBarrel:  OD=360 (R=180), ID=320 (R=160)
        #   InnerTube:   OD=100 (R=50),  ID=90  (R=45, empty bore)
        rho = WATER_20C.density
        with tempfile.TemporaryDirectory() as tmp:
            dxf = os.path.join(tmp, "nested3.dxf")
            _write_concentric_dxf(dxf, [270.0, 250.0, 180.0, 160.0, 50.0, 45.0])

            # Case A: BOTH outer annulus (250-180) and inner annulus (160-50) filled with water!
            res_wet = solve_dxf_multi_cavity_bem(dxf, rho=rho, unit="mm", circle_panels=72)
            self.assertEqual(res_wet["n_cavities"], 2)
            # Physical bodies order: [Body1 (CoreBarrel), Body2 (InnerTube), Vessel]
            f_out = fritz_concentric_cylinders(0.180, 0.250, rho)["M_a"]
            f_in = fritz_concentric_cylinders(0.050, 0.160, rho)["M_a"]
            # Exact CoreBarrel self M_xx = f_out[inner,inner] + f_in[outer,outer]!
            m_barrel_exact = f_out[0, 0] + f_in[1, 1]
            m_tube_exact = f_in[0, 0]
            m_tube_barrel_exact = f_in[0, 1]

            ma = res_wet["M_a"]
            self.assertLess(abs(ma[0, 0] - m_barrel_exact) / m_barrel_exact, 0.005)
            self.assertLess(abs(ma[2, 2] - m_tube_exact) / m_tube_exact, 0.005)
            self.assertLess(abs(ma[2, 0] - m_tube_barrel_exact) / abs(m_tube_barrel_exact), 0.005)
            # Vessel <-> InnerTube must have ZERO direct fluid coupling (separated by CoreBarrel wall!)
            self.assertAlmostEqual(ma[2, 4], 0.0, places=10)

            # Case B: CoreBarrel interior is DRY (air/vacuum) -> dry_body_indices_1based=[1]!
            res_dry = solve_dxf_multi_cavity_bem(
                dxf, rho=rho, unit="mm", circle_panels=72, dry_body_indices_1based=[1]
            )
            self.assertEqual(res_dry["n_cavities"], 1)
            # CoreBarrel gets ONLY outer annulus Fritz(180, 250)!
            self.assertLess(abs(res_dry["M_a"][0, 0] - f_out[0, 0]) / f_out[0, 0], 0.005)

    def test_collision_free_apdl_node_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            dxf = os.path.join(tmp, "concentric2.dxf")
            _write_concentric_dxf(dxf, [270.0, 250.0, 50.0, 45.0])
            summary = run_dxf_pipeline(dxf, dz=100.0, out_dir=tmp)
            with open(summary["outputs"]["ansys_macro"], "r", encoding="utf-8") as f:
                mac = f.read()
            self.assertIn("*GET, FSI_NOFF, NODE, 0, NUM, MAX", mac)
            self.assertIn("N, FSI_NOFF+", mac)
            self.assertIn("E, 1001, FSI_NOFF+", mac)


if __name__ == "__main__":
    unittest.main()
