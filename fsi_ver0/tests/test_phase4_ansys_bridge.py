"""Phase 4 unit & round-trip verification tests for ansys_bridge.py."""

import os
import sys
import unittest
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.analytical import WATER_20C, fritz_concentric_cylinders
from fsi_ver0.ansys_bridge import (
    build_matrix27_specs_for_station,
    export_matrix27_apdl_macro,
    matrix27_upper_index,
    pack_matrix27_constants,
    unpack_matrix27_constants,
    verify_matrix27_specs,
)


class TestPhase4AnsysBridge(unittest.TestCase):
    def test_matrix27_upper_index_exact_ansys_manual(self):
        # Verify exact ANSYS MAPDL MATRIX27 documentation indices
        self.assertEqual(matrix27_upper_index(1, 1), 1)    # UX_I, UX_I
        self.assertEqual(matrix27_upper_index(1, 2), 2)    # UX_I, UY_I
        self.assertEqual(matrix27_upper_index(1, 7), 7)    # UX_I, UX_J
        self.assertEqual(matrix27_upper_index(2, 2), 13)   # UY_I, UY_I
        self.assertEqual(matrix27_upper_index(2, 8), 19)   # UY_I, UY_J
        self.assertEqual(matrix27_upper_index(7, 7), 58)   # UX_J, UX_J
        self.assertEqual(matrix27_upper_index(8, 8), 64)   # UY_J, UY_J
        self.assertEqual(matrix27_upper_index(12, 12), 78) # ROTZ_J, ROTZ_J

    def test_pack_unpack_roundtrip(self):
        rng = np.random.default_rng(42)
        a = rng.normal(size=(12, 12))
        m12 = 0.5 * (a + a.T)
        c78 = pack_matrix27_constants(m12)
        m12_back = unpack_matrix27_constants(c78)
        np.testing.assert_allclose(m12_back, m12, atol=1e-15)

    def test_multibody_decomposition_exact_assembly(self):
        # 4-body symmetric PSD matrix (8x8)
        rng = np.random.default_rng(7)
        a = rng.normal(size=(8, 8))
        ma = a.T @ a + 0.5 * np.eye(8)
        specs = build_matrix27_specs_for_station(ma, node_ids=[101, 201, 301, 401])
        self.assertEqual(len(specs), 6)  # C(4, 2) = 6 pairs
        ver = verify_matrix27_specs(ma, specs, n_bodies=4)
        self.assertTrue(ver["passed"])
        self.assertLess(ver["reconstruction_rel_error"], 1e-14)

    def test_macro_export_fritz_concentric(self):
        fritz = fritz_concentric_cylinders(0.025, 0.040, WATER_20C.density)
        m2 = fritz["M_a"]
        # Expand to 2D (x, y) 4x4 matrix
        ma4 = np.zeros((4, 4))
        ma4[np.ix_([0, 2], [0, 2])] = m2
        ma4[np.ix_([1, 3], [1, 3])] = m2

        z = np.linspace(0.0, 1.0, 5)
        nodes = np.array([[100 + k, 200 + k] for k in range(5)])
        mac, summary = export_matrix27_apdl_macro(
            ma4, ["InnerTube", "OuterVessel"], z, nodes
        )
        self.assertTrue(summary["passed"])
        self.assertEqual(summary["total_matrix27_elements"], 5)
        self.assertIn("ET, 270, MATRIX27", mac)
        self.assertIn("KEYOPT, 270, 3, 2", mac)
        self.assertIn("RMODIF, 1001, 1,", mac)
        self.assertIn("E, 100, 200", mac)

    def test_coupling_magnitude_pruning_preserves_diagonal_exact(self):
        # 4 bodies where (0,1) and (2,3) are strongly coupled, but cross-group coupling is 0.002 (0.2%)
        ma = np.diag([1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0])
        ma[0, 2] = ma[2, 0] = -0.45   # strong pair (0,1)
        ma[4, 6] = ma[6, 4] = -0.40   # strong pair (2,3)
        ma[0, 4] = ma[4, 0] = -0.002  # weak pair (0,2) < 1%
        ma[2, 6] = ma[6, 2] = -0.001  # weak pair (1,3) < 1%

        specs = build_matrix27_specs_for_station(ma, [10, 20, 30, 40], prune_rel_tol=0.01)
        # Should prune 4 weak pairs and keep ONLY the 2 strong pairs: (0,1) and (2,3)
        self.assertEqual(len(specs), 2)

        # Reconstruct and check every 2x2 diagonal self-block is preserved to machine precision!
        ma_rec = np.zeros_like(ma)
        for sp in specs:
            m12 = unpack_matrix27_constants(sp.c78)
            p, q = sp.body_i, sp.body_j
            ma_rec[2 * p : 2 * p + 2, 2 * p : 2 * p + 2] += m12[0:2, 0:2]
            ma_rec[2 * q : 2 * q + 2, 2 * q : 2 * q + 2] += m12[6:8, 6:8]
            ma_rec[2 * p : 2 * p + 2, 2 * q : 2 * q + 2] += m12[0:2, 6:8]
            ma_rec[2 * q : 2 * q + 2, 2 * p : 2 * p + 2] += m12[6:8, 0:2]
        for b in range(4):
            np.testing.assert_allclose(
                ma_rec[2 * b : 2 * b + 2, 2 * b : 2 * b + 2],
                ma[2 * b : 2 * b + 2, 2 * b : 2 * b + 2],
                atol=1e-15,
            )
        self.assertLess(np.max(np.abs(ma_rec - ma)), 0.003)


if __name__ == "__main__":
    unittest.main()
