"""Unit & end-to-end tests for Axisymmetric 3D DXF reader and CLI."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts")))

from fsi_ver0.axi_dxf_reader import load_axisymmetric_dxf, write_sample_axisymmetric_dxf
from fsi_axi_from_dxf import run_axi_dxf_pipeline


class TestAxiDXFPipeline(unittest.TestCase):
    def test_auto_axis_detection_and_mirror_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            dxf = os.path.join(tmp, "axi_sample.dxf")
            write_sample_axisymmetric_dxf(dxf)

            parsed = load_axisymmetric_dxf(dxf, unit="mm")
            # Sample vessel is centered at x = 50.0 mm -> must auto-detect 50.0 mm!
            self.assertAlmostEqual(parsed["axis_x_mm"], 50.0, places=2)
            self.assertEqual(parsed["section_mode"], "full_symmetric_section")
            # 1 disk + 1 inner cylinder + 3 right-side coil rings + 1 vessel = 6 bodies
            self.assertEqual(len(parsed["bodies"]), 6)
            # 1 exterior vessel wall + 3 left-side mirror rings = 4 ignored loops
            self.assertEqual(len(parsed["ignored_loops"]), 4)

    def test_axi_dxf_cli_end_to_end_mm_ton_and_conservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            dxf = os.path.join(tmp, "axi_sample.dxf")
            write_sample_axisymmetric_dxf(dxf)
            summary = run_axi_dxf_pipeline(
                dxf_path=dxf, dxf_unit="mm", ansys_unit="mm_ton",
                direction="both", out_dir=tmp,
            )
            self.assertTrue(summary["matrix27"]["passed"])
            # 3D fluid mass conservation must be within 1% for both m=0 and m=1!
            self.assertLess(summary["fluid_mass_conservation_err_pct"]["vertical_Z"], 1.0)
            self.assertLess(summary["fluid_mass_conservation_err_pct"]["lateral_XY"], 1.0)
            self.assertTrue(os.path.isfile(summary["outputs"]["check_plot"]))
            self.assertTrue(os.path.isfile(summary["outputs"]["ma_vertical_csv"]))
            self.assertTrue(os.path.isfile(summary["outputs"]["ma_lateral_csv"]))
            self.assertTrue(os.path.isfile(summary["outputs"]["ansys_macro"]))
            with open(summary["outputs"]["ansys_macro"], "r", encoding="utf-8") as f:
                mac = f.read()
            self.assertIn("mm, ton(tonne), s, N, MPa", mac)
            self.assertIn("ET, 272, MATRIX27", mac)


if __name__ == "__main__":
    unittest.main()
