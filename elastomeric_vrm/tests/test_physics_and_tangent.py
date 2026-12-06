"""Physics, thermodynamic, tangent-stiffness, and Newton-Raphson tests for VRM-MSEM 3D isolator."""

from __future__ import annotations

import math
import unittest

import numpy as np

from elastomeric_vrm.config import (
    HorizontalShearParams,
    Isolator3DParams,
    VerticalAsymmetricParams,
)
from elastomeric_vrm.src.isolator_3d import Isolator3DElement
from elastomeric_vrm.src.msem_2d import HorizontalMSEM2D
from elastomeric_vrm.src.vrm_1d import (
    asymmetric_vrm_bounds,
    asymmetric_vrm_history,
    asymmetric_vrm_step,
    symmetric_vrm_bounds,
    symmetric_vrm_step,
)


def make_sample_params() -> Isolator3DParams:
    """Realistic elastomeric rubber mount parameters (mm-N-s-MPa)."""
    horiz = HorizontalShearParams(
        kh_b=850.0,       # N/mm post-yield shear stiffness
        fh_0=18000.0,     # N macroscopic hysteretic offset
        alpha_h=0.12,     # 1/mm transition rate
        beta1_h=1200.0,   # N large-strain S-hardening amplitude
        beta2_h=0.025,    # 1/mm large-strain hardening rate
        n_springs=12,
    )
    vert = VerticalAsymmetricParams(
        kv_bt=4000.0,     # N/mm tension stiffness (much softer than compression)
        kv_bc=35000.0,    # N/mm compression stiffness (~9x tension)
        gamma_s=1.2,      # 1/mm smooth transition around u_s
        u_s=0.3,          # mm slight offset
        fv_0t=2500.0,     # N tension hysteretic half-width
        fv_0c=12000.0,    # N compression hysteretic half-width
        alpha_vp=0.45,    # 1/mm loading rate
        alpha_vm=0.65,    # 1/mm unloading rate
        beta1_vt=300.0,   # N mild tension hardening
        beta2_vt=0.15,    # 1/mm
        beta1_vc=4500.0,  # N strong compression stiffening
        beta2_vc=0.22,    # 1/mm
        eta_t=450.0,      # N/mm tension leaf-loop slope
        eta_c=4200.0,     # N/mm compression leaf-loop slope
    )
    return Isolator3DParams(horizontal=horiz, vertical=vert)


class TestVRMAndMSEMPhysics(unittest.TestCase):
    def setUp(self) -> None:
        self.params = make_sample_params()

    def test_real_constant_roundtrip(self) -> None:
        rc = self.params.to_real_constants()
        self.assertEqual(len(rc), 20)
        recovered = Isolator3DParams.from_real_constants(rc)
        self.assertEqual(recovered.to_real_constants(), rc)
        # Backward compatibility: legacy 18-constant tuple sets eta_t = eta_c = 0.0
        legacy = Isolator3DParams.from_real_constants(rc[:18])
        self.assertEqual(legacy.vertical.eta_t, 0.0)
        self.assertEqual(legacy.vertical.eta_c, 0.0)

    def test_symmetric_1d_tangent_vs_finite_diff(self) -> None:
        u_prev, f_prev = -12.0, -4500.0  # Inside [c-(-12), c+(-12)] = [-6658, +1342]
        eps = 1.0e-6
        for u_trial in (-40.0, -15.0, -5.0, 0.0, 15.0, 65.0, 950.0):  # 950 tests EXP_ARG_CAP
            f_val, kt = symmetric_vrm_step(
                u_trial, u_prev, f_prev, k_b=200.0, f_0=4000.0, alpha=0.11, beta1=350.0, beta2=0.03
            )
            f_p, _ = symmetric_vrm_step(
                u_trial + eps, u_prev, f_prev, k_b=200.0, f_0=4000.0, alpha=0.11, beta1=350.0, beta2=0.03
            )
            f_m, _ = symmetric_vrm_step(
                u_trial - eps, u_prev, f_prev, k_b=200.0, f_0=4000.0, alpha=0.11, beta1=350.0, beta2=0.03
            )
            kt_fd = (f_p - f_m) / (2.0 * eps)
            rel_err = abs(kt - kt_fd) / max(abs(kt_fd), 1.0)
            self.assertLess(rel_err, 1.0e-7, f"Failed at u={u_trial}: kt={kt}, fd={kt_fd}")
            self.assertTrue(math.isfinite(f_val))
            self.assertGreater(kt, 0.0)

    def test_asymmetric_1d_tangent_vs_finite_diff(self) -> None:
        vp = self.params.vertical
        self.assertGreater(vp.monotonicity_margin(), 0.0)
        self.assertGreater(vp.band_invariance_margin(), 0.0)
        u_prev, f_prev = -1.5, -52000.0
        eps = 1.0e-7
        for u_trial in (-8.0, -3.0, -1.6, -1.4, -0.2, 0.2, 0.5, 4.0, 12.0, 150.0):
            f_val, kt = asymmetric_vrm_step(u_trial, u_prev, f_prev, vp)
            f_p, _ = asymmetric_vrm_step(u_trial + eps, u_prev, f_prev, vp)
            f_m, _ = asymmetric_vrm_step(u_trial - eps, u_prev, f_prev, vp)
            kt_fd = (f_p - f_m) / (2.0 * eps)
            rel_err = abs(kt - kt_fd) / max(abs(kt_fd), 1.0)
            self.assertLess(rel_err, 1.0e-7, f"Failed at u={u_trial}: kt={kt}, fd={kt_fd}")
            self.assertTrue(math.isfinite(f_val))
            self.assertGreater(kt, 0.0)

    def test_semigroup_step_size_invariance(self) -> None:
        """Exact closed-form semigroup property: 1 giant step == 500 substeps to ~1e-13."""
        vp = self.params.vertical
        # Loading branch: -5 mm -> +6 mm
        f_one, _ = asymmetric_vrm_step(6.0, -5.0, -180000.0, vp)
        u_sub = np.linspace(-5.0, 6.0, 501)[1:]
        f_sub, _ = asymmetric_vrm_history(u_sub, vp, u0=-5.0, f0_init=-180000.0)
        rel_err = abs(f_one - f_sub[-1]) / abs(f_sub[-1])
        self.assertLess(rel_err, 1.0e-12)

        # Unloading branch: +6 mm -> -5 mm
        f_one_u, _ = asymmetric_vrm_step(-5.0, 6.0, f_one, vp)
        u_sub_u = np.linspace(6.0, -5.0, 501)[1:]
        f_sub_u, _ = asymmetric_vrm_history(u_sub_u, vp, u0=6.0, f0_init=f_one)
        rel_err_u = abs(f_one_u - f_sub_u[-1]) / abs(f_sub_u[-1])
        self.assertLess(rel_err_u, 1.0e-12)

    def test_thermodynamic_dissipation_and_bounds(self) -> None:
        """Closed cycles must dissipate positive energy and stay strictly within [c-, c+]."""
        vp = self.params.vertical
        t = np.linspace(0.0, 4.0 * math.pi, 800)
        u_cyc = 5.0 * np.sin(t)
        f_cyc, _ = asymmetric_vrm_history(u_cyc, vp)

        for u_i, f_i in zip(u_cyc, f_cyc):
            cp, cm, _, _ = asymmetric_vrm_bounds(float(u_i), vp)
            self.assertGreater(cp, cm)
            self.assertLessEqual(f_i, cp + 1.0e-6)
            self.assertGreaterEqual(f_i, cm - 1.0e-6)

        # Second cycle steady-state work = integral f du > 0
        u2 = u_cyc[400:]
        f2 = f_cyc[400:]
        work = float(np.trapezoid(f2, u2))
        self.assertGreater(work, 0.0)

        # Verify compression peak magnitude >> tension peak magnitude (asymmetry)
        self.assertGreater(abs(float(np.min(f2))), 3.0 * abs(float(np.max(f2))))

    def test_msem_2d_isotropy_and_biaxial_tangent(self) -> None:
        """N=12 radial MSEM should be <1% anisotropic and match numerical Jacobian."""
        peaks = []
        t = np.linspace(0.0, 2.0 * math.pi, 200)
        amp = 80.0
        for deg in (0.0, 15.0, 30.0, 45.0, 60.0):
            ang = math.radians(deg)
            msem = HorizontalMSEM2D(self.params.horizontal)
            ux = amp * np.sin(t) * math.cos(ang)
            uy = amp * np.sin(t) * math.sin(ang)
            f_hist, _ = msem.run_history(ux, uy)
            f_rad = f_hist[:, 0] * math.cos(ang) + f_hist[:, 1] * math.sin(ang)
            peaks.append(float(np.max(f_rad)))

        aniso = (max(peaks) - min(peaks)) / np.mean(peaks)
        self.assertLess(aniso, 0.01, f"Anisotropy too high: {aniso:.4%}")

        # Biaxial tangent stiffness check after circular pre-loading
        msem = HorizontalMSEM2D(self.params.horizontal)
        msem.step(30.0, -15.0)
        ux_tr, uy_tr = 45.0, 22.0
        _, k_an = msem.trial_state(ux_tr, uy_tr)
        eps = 1.0e-6
        fp_x, _ = msem.trial_state(ux_tr + eps, uy_tr)
        fm_x, _ = msem.trial_state(ux_tr - eps, uy_tr)
        fp_y, _ = msem.trial_state(ux_tr, uy_tr + eps)
        fm_y, _ = msem.trial_state(ux_tr, uy_tr - eps)
        k_fd = np.column_stack(((fp_x - fm_x) / (2.0 * eps), (fp_y - fm_y) / (2.0 * eps)))
        rel_err = float(np.linalg.norm(k_an - k_fd) / np.linalg.norm(k_fd))
        self.assertLess(rel_err, 1.0e-7)
        # Symmetry check
        self.assertAlmostEqual(k_an[0, 1], k_an[1, 0], places=10)

    def test_isolator_3d_6dof_tangent_equilibrium_and_rotation(self) -> None:
        """Verify 6x6 eStiff, rigid-body invariance, force balance, and bisection rollback."""
        for keyopt1, n2 in ((0, (0.0, 0.0, 0.0)), (1, (30.0, -40.0, 120.0))):
            elem = Isolator3DElement(self.params, x_node1=(0.0, 0.0, 0.0), x_node2=n2, keyopt1=keyopt1)
            # Converged step 1
            u1 = np.array([1.0, -2.0, 0.5, 25.0, -18.0, -3.2], dtype=np.float64)
            f1, k1 = elem.evaluate(u1, key_his_upd=1, kfstps=1)
            saved_snapshot = elem.save_vars.copy()

            # Force balance & rigid-body mode
            np.testing.assert_allclose(f1[0:3] + f1[3:6], np.zeros(3), atol=1.0e-9)
            rbm = np.array([5.0, -3.0, 2.0, 5.0, -3.0, 2.0])
            np.testing.assert_allclose(k1 @ rbm, np.zeros(6), atol=1.0e-8)

            # Trial step (key_his_upd=0) must NOT mutate save_vars
            u_tr = np.array([2.0, 1.0, -0.5, 42.0, 12.0, 2.8], dtype=np.float64)
            _, k_an = elem.evaluate(u_tr, key_his_upd=0)
            np.testing.assert_array_equal(elem.save_vars, saved_snapshot)

            # 6x6 numerical Jacobian check
            eps = 1.0e-6
            k_fd = np.zeros((6, 6), dtype=np.float64)
            for j in range(6):
                du = np.zeros(6)
                du[j] = eps
                fp, _ = elem.evaluate(u_tr + du, key_his_upd=0)
                fm, _ = elem.evaluate(u_tr - du, key_his_upd=0)
                k_fd[:, j] = (fp - fm) / (2.0 * eps)

            rel_err = float(np.linalg.norm(k_an - k_fd) / np.linalg.norm(k_fd))
            self.assertLess(rel_err, 1.0e-7, f"6x6 Jacobian mismatch (keyopt1={keyopt1}): {rel_err}")
            np.testing.assert_allclose(k_an, k_an.T, rtol=1.0e-12, atol=1.0e-9)

    def test_newton_raphson_quadratic_convergence(self) -> None:
        """Force-controlled 3D NR solve with fixed node 1 must converge rapidly."""
        elem = Isolator3DElement(self.params, keyopt1=0)
        elem.evaluate(np.zeros(6), key_his_upd=1, kfstps=1)

        # Multi-step 3D load path (biaxial shear + compression -> reversal + tension)
        load_targets = [
            np.array([45000.0, 30000.0, -120000.0]),
            np.array([-55000.0, 20000.0, 18000.0]),
            np.array([15000.0, -60000.0, -85000.0]),
        ]
        u2 = np.zeros(3, dtype=np.float64)
        for f_ext in load_targets:
            converged = False
            for it in range(15):
                dofs = np.concatenate((np.zeros(3), u2))
                f_int, k_mat = elem.evaluate(dofs, key_his_upd=0)
                res = f_ext - f_int[3:6]
                if np.linalg.norm(res) < 1.0e-8 * max(np.linalg.norm(f_ext), 1.0):
                    elem.evaluate(dofs, key_his_upd=1)
                    converged = True
                    break
                du2 = np.linalg.solve(k_mat[3:6, 3:6], res)
                u2 = u2 + du2
            self.assertTrue(converged, f"NR failed to converge for target {f_ext}")
            self.assertLessEqual(it, 8, f"NR took too many iterations ({it})")


if __name__ == "__main__":
    unittest.main()
