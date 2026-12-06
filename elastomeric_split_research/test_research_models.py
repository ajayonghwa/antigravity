"""Math & physics unit tests for Leaf-VRM, Song-Der Kiureghian BW, and VirtualRubberRig."""

from __future__ import annotations

import math
import unittest

import numpy as np

from elastomeric_split_research.models import (
    SDKBoucWenParams,
    VRMLeafParams,
    sdk_bw_history,
    vrm_leaf_bounds,
    vrm_leaf_history,
    vrm_leaf_step,
)
from elastomeric_split_research.virtual_rig import (
    VirtualRubberRig,
    generate_split_lab_dataset,
)


class TestResearchModelsAndRig(unittest.TestCase):
    def setUp(self) -> None:
        self.leaf_p = VRMLeafParams(
            kv_bt=3800.0,
            kv_bc=34000.0,
            gamma_s=1.5,
            u_s=0.1,
            fv_0t=1600.0,
            fv_0c=4200.0,
            alpha_vp=1.2,
            alpha_vm=1.4,
            beta1_vt=200.0,
            beta2_vt=0.12,
            beta1_vc=3200.0,
            beta2_vc=0.18,
            eta_t=550.0,
            eta_c=4500.0,
        )

    def test_vrm_leaf_tangent_vs_finite_diff(self) -> None:
        self.leaf_p.validate()
        self.assertGreater(self.leaf_p.monotonicity_margin(), 0.0)
        self.assertGreater(self.leaf_p.band_invariance_margin(), 0.0)
        u_prev, f_prev = -2.0, -78000.0
        eps = 1.0e-7
        for u_tr in (-8.0, -3.5, -2.2, -1.8, -0.3, -1e-4, 1e-4, 0.4, 3.0, 8.0):
            f_val, kt = vrm_leaf_step(u_tr, u_prev, f_prev, self.leaf_p)
            fp, _ = vrm_leaf_step(u_tr + eps, u_prev, f_prev, self.leaf_p)
            fm, _ = vrm_leaf_step(u_tr - eps, u_prev, f_prev, self.leaf_p)
            kt_fd = (fp - fm) / (2.0 * eps)
            rel_err = abs(kt - kt_fd) / max(abs(kt_fd), 1.0)
            self.assertLess(rel_err, 1.0e-7, f"Mismatch at u={u_tr}: kt={kt}, fd={kt_fd}")
            self.assertGreater(kt, 0.0)
            cp, cm, dcp, dcm = vrm_leaf_bounds(u_tr, self.leaf_p)
            self.assertGreater(cp, cm)
            self.assertGreater(dcp, 0.0)
            self.assertGreater(dcm, 0.0)

    def test_vrm_leaf_semigroup_and_fading_memory(self) -> None:
        # 1 giant step == 400 substeps
        f_one, _ = vrm_leaf_step(5.5, -4.5, -165000.0, self.leaf_p)
        u_sub = np.linspace(-4.5, 5.5, 401)[1:]
        f_sub, _ = vrm_leaf_history(u_sub, self.leaf_p, u0=-4.5, f0_init=-165000.0)
        self.assertLess(abs(f_one - f_sub[-1]) / abs(f_sub[-1]), 1.0e-12)

        # Fading memory: starting at F0 = -1500 N vs F0 = 0 N converges by cycle 3
        ph = np.linspace(0.0, 6.0 * math.pi, 241)
        u_t = 3.0 * (1.0 - np.cos(ph))
        f_a, _ = vrm_leaf_history(u_t, self.leaf_p, u0=0.0, f0_init=-1500.0)
        f_b, _ = vrm_leaf_history(u_t, self.leaf_p, u0=0.0, f0_init=0.0)
        diff_cyc3 = float(np.max(np.abs(f_a[160:] - f_b[160:])))
        self.assertLess(diff_cyc3 / np.max(np.abs(f_b)), 1.0e-4)

    def test_virtual_rig_physical_pause_relaxation(self) -> None:
        d0 = generate_split_lab_dataset(pause_sec=0.0, noise_rel=0.0, seed=1)
        d30 = generate_split_lab_dataset(pause_sec=30.0, noise_rel=0.0, seed=1)
        d300 = generate_split_lab_dataset(pause_sec=300.0, noise_rel=0.0, seed=1)

        # After tension pre-cycle returns to u=0, residual force MUST be compressive (< 0)
        f0 = float(d0["f_tens_after_pause"][0])
        f30 = float(d30["f_tens_after_pause"][0])
        f300 = float(d300["f_tens_after_pause"][0])
        self.assertLess(f0, -1000.0)
        # Viscoelastic relaxation: magnitude strictly decays with pause duration
        self.assertGreater(abs(f0), abs(f30))
        self.assertGreater(abs(f30), abs(f300))

        # After compression pre-cycle returns to u=0, residual force MUST be tensile (> 0)
        fc0 = float(d0["f_comp_after_pause"][0])
        fc30 = float(d30["f_comp_after_pause"][0])
        fc300 = float(d300["f_comp_after_pause"][0])
        self.assertGreater(fc0, 3000.0)
        self.assertGreater(fc0, fc30)
        self.assertGreater(fc30, fc300)

        # Compression peak magnitude >> tension peak magnitude
        self.assertGreater(abs(float(np.min(d30["f_comp"]))), 5.0 * float(np.max(d30["f_tens"])))

    def test_sdk_bw_runs_cleanly(self) -> None:
        p = SDKBoucWenParams(
            k=20000.0, alpha=0.2, A=1.0, n=1.5,
            b0=0.2, b1=0.5, b2=0.1, b3=0.0, b4=0.0, b5=0.0, b6=0.0
        )
        u = 4.0 * np.sin(np.linspace(0.0, 4.0 * math.pi, 160))
        f, div = sdk_bw_history(u, p)
        self.assertFalse(div)
        self.assertEqual(f.shape, u.shape)


if __name__ == "__main__":
    unittest.main()
