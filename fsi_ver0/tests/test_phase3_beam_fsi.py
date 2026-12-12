"""Phase 3 unit & physics verification tests for beam_fsi.py."""

import os
import sys
import unittest
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.analytical import WATER_20C, added_mass_isolated_cylinder
from fsi_ver0.beam_fsi import (
    MultiTubeBeamFSI,
    TubeProperties,
    analytical_beam_freq_hz,
)


class TestPhase3BeamFSI(unittest.TestCase):
    def setUp(self):
        self.tube = TubeProperties(
            outer_diameter=0.024,
            wall_thickness=0.0015,
            length=1.20,
            youngs_modulus=195e9,
            steel_density=7900.0,
            internal_fluid_density=WATER_20C.density,
        )
        self.m_iso = added_mass_isolated_cylinder(self.tube.r_outer, WATER_20C.density)

    def test_single_tube_modal_matches_euler_bernoulli_exact(self):
        ma = np.diag([self.m_iso, self.m_iso])
        for bc in ("cantilever", "pinned-pinned", "fixed-fixed"):
            model = MultiTubeBeamFSI(
                self.tube, n_tubes=1, n_elem=20, bc=bc, ma_ss_per_length=ma
            )
            dry = model.solve_modal(wet=False, n_modes=4)
            wet = model.solve_modal(wet=True, n_modes=4)

            f1_dry_exact = analytical_beam_freq_hz(self.tube, bc, mode_number=1, extra_mass_per_length=0.0)
            f1_wet_exact = analytical_beam_freq_hz(self.tube, bc, mode_number=1, extra_mass_per_length=self.m_iso)

            # x and y twin modes must be identical and match analytical within 0.5%
            self.assertAlmostEqual(dry["freqs_hz"][0], dry["freqs_hz"][1], places=6)
            self.assertLess(abs(dry["freqs_hz"][0] - f1_dry_exact) / f1_dry_exact, 0.002)
            self.assertLess(abs(wet["freqs_hz"][0] - f1_wet_exact) / f1_wet_exact, 0.005)
            # Wet frequency strictly lower than dry frequency
            self.assertLess(wet["freqs_hz"][0], dry["freqs_hz"][0])

    def test_two_tube_bundle_mode_splitting(self):
        # Symmetric 2-tube matrix with strong negative in-line cross-coupling
        m11 = 1.3 * self.m_iso
        m12 = -0.5 * self.m_iso
        ma_2 = np.array(
            [
                [m11, 0.0, m12, 0.0],
                [0.0, m11, 0.0, +0.4 * self.m_iso],
                [m12, 0.0, m11, 0.0],
                [0.0, +0.4 * self.m_iso, 0.0, m11],
            ]
        )
        model = MultiTubeBeamFSI(
            self.tube, n_tubes=2, n_elem=12, bc="pinned-pinned", ma_ss_per_length=ma_2
        )
        wet = model.solve_modal(wet=True, n_modes=4)
        # Out-of-phase (higher eff mass m11 - m12 = 1.8 m_iso) has lower freq than in-phase (0.8 m_iso)
        f_out_exact = analytical_beam_freq_hz(self.tube, "pinned-pinned", 1, m11 - m12)
        f_in_exact = analytical_beam_freq_hz(self.tube, "pinned-pinned", 1, m11 + m12)
        self.assertLess(abs(wet["freqs_hz"][0] - f_out_exact) / f_out_exact, 0.01)
        self.assertLess(abs(wet["freqs_hz"][3] - f_in_exact) / f_in_exact, 0.01)

    def test_global_local_fluid_cross_load_increases_response(self):
        # Single tube next to a heavy vibrating wall:
        # Base is stationary (base_accel = 0), ONLY heavy wall accelerates ->
        # Case without fluid cross-load must have ZERO response,
        # Case with fluid cross-load must have NONZERO response!
        ma_ss = np.diag([1.2 * self.m_iso, 1.2 * self.m_iso])
        ma_sL = np.array([[-1.4 * self.m_iso, 0.0], [0.0, -0.5 * self.m_iso]])
        model = MultiTubeBeamFSI(
            self.tube, n_tubes=1, n_elem=12, bc="cantilever", ma_ss_per_length=ma_ss
        )
        t = np.linspace(0.0, 0.4, 401)
        base_acc = np.zeros((len(t), 2))
        f_wet = model.solve_modal(wet=True, n_modes=1)["freqs_hz"][0]
        # Drive surrounding heavy wall near wet resonance
        shape_z = (model.z_nodes / self.tube.length) ** 1.5
        a_L = np.zeros((len(t), model.n_nodes, 2))
        a_L[:, :, 0] = 5.0 * np.outer(np.sin(2.0 * np.pi * f_wet * t), shape_z)

        res_no_cross = model.solve_transient_global_local(
            t, base_acc, a_L, ma_sL, wet=True, include_fluid_cross_load=False
        )
        res_with_cross = model.solve_transient_global_local(
            t, base_acc, a_L, ma_sL, wet=True, include_fluid_cross_load=True
        )
        self.assertAlmostEqual(res_no_cross["peak_disp_mm"], 0.0, places=12)
        self.assertGreater(res_with_cross["peak_disp_mm"], 0.1)
        self.assertGreater(res_with_cross["peak_stress_mpa"], 1.0)


if __name__ == "__main__":
    unittest.main()
