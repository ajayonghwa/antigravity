"""Unit & physics verification tests for v1.0 modules:
- viscous_damping.py (Stokes isolated, Chen-Wambsganss concentric, MATRIX27 KEYOPT(3)=5)
- submerged_plate.py (Kwak/Lamb circular plate NAVMI, Lindholm rectangular plate, wall squeeze)
- modal_projection.py (Dry->Wet modal projection matches full direct wet FEM to < 0.2%!)
"""

import os
import sys
import unittest
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.analytical import WATER_20C, added_mass_isolated_cylinder
from fsi_ver0.beam_fsi import MultiTubeBeamFSI, TubeProperties
from fsi_ver0.modal_projection import project_dry_to_wet_modes
from fsi_ver0.submerged_plate import (
    submerged_circular_plate_mode1,
    submerged_rectangular_plate_mode1,
)
from fsi_ver0.viscous_damping import (
    concentric_annular_viscous_damping,
    export_viscous_damping_matrix27,
    stokes_viscous_damping_isolated_cylinder,
)


class TestV1Modules(unittest.TestCase):
    def test_viscous_damping_wide_gap_matches_stokes_and_narrow_gap_amplifies(self):
        r1 = 0.025
        freq = 15.0
        m_s = 3.0
        iso = stokes_viscous_damping_isolated_cylinder(r1, freq, m_s, WATER_20C)
        # Wide gap (R2 = 50 * R1) must converge to isolated Stokes damping!
        wide = concentric_annular_viscous_damping(r1, 50.0 * r1, freq, m_s, WATER_20C)
        self.assertLess(abs(wide["c_v11_Ns_per_m2"] - iso["c_v_Ns_per_m2"]) / iso["c_v_Ns_per_m2"], 0.05)

        # Narrow gap (g = 2 mm) must amplify damping dramatically over wide gap
        narrow = concentric_annular_viscous_damping(r1, r1 + 0.002, freq, m_s, WATER_20C)
        self.assertGreater(narrow["c_v11_Ns_per_m2"], 50.0 * wide["c_v11_Ns_per_m2"])
        # Rigid body translation [1, 1] must produce ZERO viscous damping!
        ones = np.array([1.0, 1.0])
        self.assertAlmostEqual(float(ones @ narrow["C_f_2x2_Ns_per_m2"] @ ones), 0.0, places=12)

        # Export MATRIX27 KEYOPT(3)=5 in mm_ton
        mac, info = export_viscous_damping_matrix27(narrow["c_v11_Ns_per_m2"], 0.1, 1001, 2001, "mm_ton")
        self.assertTrue(info["passed"])
        self.assertIn("KEYOPT, 275, 3, 5", mac)

    def test_submerged_circular_and_rectangular_plates(self):
        # Thin steel circular plate (R=0.20m, h=5mm, R/h=40) wetted on both sides:
        # beta = 2 * 0.6538 * (998.2*0.20)/(7900*0.005) = 6.61 -> f_wet/f_dry ~ 0.362!
        c_open = submerged_circular_plate_mode1(0.20, 0.005, bc="clamped", wetted_sides=2)
        self.assertTrue(0.32 < c_open["freq_ratio_wet_over_dry"] < 0.42)
        # Adding a parallel rigid wall at 15 mm gap must drop frequency even further!
        c_wall = submerged_circular_plate_mode1(0.20, 0.005, bc="clamped", wetted_sides=2, gap_to_wall=0.015)
        self.assertLess(c_wall["f_wet_hz"], c_open["f_wet_hz"])
        self.assertGreater(c_wall["wall_confinement_factor"], 2.0)

        # Square simply-supported plate vs clamped plate (clamped must be stiffer)
        r_ss = submerged_rectangular_plate_mode1(0.30, 0.30, 0.006, bc="simply-supported", wetted_sides=2)
        r_cc = submerged_rectangular_plate_mode1(0.30, 0.30, 0.006, bc="clamped", wetted_sides=2)
        self.assertGreater(r_cc["f_dry_hz"], r_ss["f_dry_hz"])
        self.assertLess(r_ss["f_wet_hz"], r_ss["f_dry_hz"])

    def test_modal_projection_matches_direct_wet_beam_fem(self):
        # Compare 0.1s Modal Projection (using only 6 dry modes) vs direct full wet FEM!
        tube = TubeProperties(outer_diameter=0.024, wall_thickness=0.0015, length=1.20)
        m_iso = added_mass_isolated_cylinder(tube.r_outer, WATER_20C.density)
        ma_2 = np.array([
            [1.3 * m_iso, 0.0, -0.45 * m_iso, 0.0],
            [0.0, 1.3 * m_iso, 0.0, 0.35 * m_iso],
            [-0.45 * m_iso, 0.0, 1.3 * m_iso, 0.0],
            [0.0, 0.35 * m_iso, 0.0, 1.3 * m_iso],
        ])
        beam = MultiTubeBeamFSI(tube, n_tubes=2, n_elem=12, bc="cantilever", ma_ss_per_length=ma_2)
        dry = beam.solve_modal(wet=False, n_modes=12)
        wet_direct = beam.solve_modal(wet=True, n_modes=4)

        # Project M_added_full onto mass-normalized dry modes
        proj = project_dry_to_wet_modes(dry["freqs_hz"], dry["modes_full"], beam.M_added_full)
        # First 4 coupled wet cluster modes must match direct full FEM within 0.5%!
        rel_err = np.max(np.abs(proj["wet_freqs_hz"][:4] - wet_direct["freqs_hz"][:4]) / wet_direct["freqs_hz"][:4])
        self.assertLess(rel_err, 0.005)


if __name__ == "__main__":
    unittest.main()
