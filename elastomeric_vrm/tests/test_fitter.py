"""Parameter identification tests using noisy synthetic cyclic test data."""

from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

from elastomeric_vrm.config import (
    HorizontalShearParams,
    Isolator3DParams,
    VerticalAsymmetricParams,
)
from elastomeric_vrm.src.apdl_export import generate_workbench_spring_snippet
from elastomeric_vrm.src.fitter import (
    fit_horizontal_msem,
    fit_isolator_3d_from_csv,
    fit_vertical_asymmetric_vrm,
    fit_vertical_split_vrm,
)
from elastomeric_vrm.src.msem_2d import HorizontalMSEM2D
from elastomeric_vrm.src.vrm_1d import asymmetric_vrm_history


class TestParameterFitter(unittest.TestCase):
    def test_fit_horizontal_uniaxial_noisy(self) -> None:
        true_h = HorizontalShearParams(
            kh_b=900.0,
            fh_0=15000.0,
            alpha_h=0.14,
            beta1_h=1100.0,
            beta2_h=0.025,
            n_springs=12,
        )
        # Multi-amplitude cyclic shear test (20 mm -> 60 mm -> 100 mm)
        t = np.linspace(0.0, 6.0 * math.pi, 240)
        amp = np.where(t < 2.0 * math.pi, 30.0, np.where(t < 4.0 * math.pi, 65.0, 100.0))
        ux = amp * np.sin(t)
        f_clean, _ = HorizontalMSEM2D(true_h).run_history(ux)

        rng = np.random.default_rng(7)
        noise = rng.normal(0.0, 0.008 * np.max(np.abs(f_clean[:, 0])), size=ux.shape)
        fx_noisy = f_clean[:, 0] + noise

        res = fit_horizontal_msem(
            ux, fx_noisy, n_springs=12, include_hardening=True, maxiter_de=45, popsize_de=10, seed=11
        )
        self.assertLess(res.diagnostics.nrmse_pct, 1.5, f"NRMSE too high: {res.diagnostics}")
        self.assertGreater(res.diagnostics.r2, 0.998)
        self.assertLess(res.diagnostics.energy_err_pct, 3.0)

    def test_fit_vertical_asymmetric_noisy(self) -> None:
        true_v = VerticalAsymmetricParams(
            kv_bt=3500.0,
            kv_bc=32000.0,
            gamma_s=1.4,
            u_s=0.2,
            fv_0t=2200.0,
            fv_0c=11000.0,
            alpha_vp=0.5,
            alpha_vm=0.7,
            beta1_vt=250.0,
            beta2_vt=0.15,
            beta1_vc=3800.0,
            beta2_vc=0.20,
        )
        t = np.linspace(0.0, 4.0 * math.pi, 200)
        amp = np.where(t < 2.0 * math.pi, 3.0, 6.0)
        uz = amp * np.sin(t)
        fz_clean, _ = asymmetric_vrm_history(uz, true_v)

        rng = np.random.default_rng(13)
        # Heteroscedastic 1% noise (scaled separately for tension/compression realism)
        scale = np.where(uz >= 0.0, 0.01 * np.max(fz_clean), 0.01 * abs(np.min(fz_clean)))
        fz_noisy = fz_clean + rng.normal(0.0, scale)

        res = fit_vertical_asymmetric_vrm(
            uz, fz_noisy, include_hardening=True, balance_tension_compression=True,
            maxiter_de=55, popsize_de=10, seed=19
        )
        self.assertLess(res.diagnostics.nrmse_pct, 2.0, f"NRMSE too high: {res.diagnostics}")
        self.assertGreater(res.diagnostics.r2, 0.997)
        self.assertLess(res.diagnostics.energy_err_pct, 5.0)
        # Ensure strong asymmetry was captured (compression stiffness >> tension stiffness)
        self.assertGreater(res.params.kv_bc, 4.0 * res.params.kv_bt)
        self.assertGreater(res.params.monotonicity_margin(), 0.0)

    def test_csv_end_to_end_and_apdl_export(self) -> None:
        true_h = HorizontalShearParams(kh_b=700.0, fh_0=12000.0, alpha_h=0.1, n_springs=12)
        true_v = VerticalAsymmetricParams(
            kv_bt=3000.0, kv_bc=25000.0, gamma_s=1.0, u_s=0.0,
            fv_0t=1800.0, fv_0c=9000.0, alpha_vp=0.4, alpha_vm=0.6,
        )
        t = np.linspace(0.0, 4.0 * math.pi, 140)
        ux = 60.0 * np.sin(t)
        fx = HorizontalMSEM2D(true_h).run_history(ux)[0][:, 0]
        uz = 5.0 * np.sin(t)
        fz = asymmetric_vrm_history(uz, true_v)[0]

        with tempfile.TemporaryDirectory() as tmp:
            h_csv = Path(tmp) / "horiz.csv"
            v_csv = Path(tmp) / "vert.csv"
            h_csv.write_text(
                "ux_mm,fx_N\n" + "\n".join(f"{u:.6f},{f:.6f}" for u, f in zip(ux, fx)),
                encoding="utf-8",
            )
            v_csv.write_text(
                "uz_mm,fz_N\n" + "\n".join(f"{u:.6f},{f:.6f}" for u, f in zip(uz, fz)),
                encoding="utf-8",
            )
            params, h_res, v_res = fit_isolator_3d_from_csv(
                h_csv, v_csv, include_hardening_h=False, include_hardening_v=False
            )
            self.assertLess(h_res.diagnostics.nrmse_pct, 0.5)
            self.assertLess(v_res.diagnostics.nrmse_pct, 0.5)

            snippet_cm = generate_workbench_spring_snippet(params, target_cm_name="CM_ISOLATORS")
            self.assertIn("ET, _ISO_ET, USER300", snippet_cm)
            self.assertIn("*GET, _MAX_R,  RCON, 0, NUM, MAX", snippet_cm)
            self.assertIn("EMODIF, ALL, REAL, _ISO_R", snippet_cm)
            self.assertIn("USRELEM, 2, 3, LINE, 20, 36, 10, 0, 1, 0, 0", snippet_cm)
            self.assertIn("USRDOF, DEFINE, UX, UY, UZ", snippet_cm)
            self.assertIn("ALLSEL, ALL", snippet_cm)

            snippet_spring = generate_workbench_spring_snippet(params)
            self.assertIn("ET, _sid, USER300", snippet_spring)
            active_lines = [
                ln.strip().upper()
                for ln in snippet_spring.splitlines()
                if ln.strip() and not ln.strip().startswith("!")
            ]
            self.assertNotIn("/SOLU", active_lines)
            self.assertNotIn("/PREP7", active_lines)

    def test_fit_vertical_split_leaf_with_nonzero_initial_force(self) -> None:
        """Case-1 split tension-only + compression-only tests starting at relaxed F0 != 0."""
        true_v = VerticalAsymmetricParams(
            kv_bt=3800.0,
            kv_bc=32000.0,
            gamma_s=1.4,
            u_s=0.1,
            fv_0t=1600.0,
            fv_0c=4200.0,
            alpha_vp=1.1,
            alpha_vm=1.3,
            beta1_vt=150.0,
            beta2_vt=0.12,
            beta1_vc=2800.0,
            beta2_vc=0.18,
            eta_t=500.0,
            eta_c=4500.0,
        )
        ph = np.linspace(0.0, 6.0 * math.pi, 181)
        ut = 3.0 * (1.0 - np.cos(ph))
        uc = -3.0 * (1.0 - np.cos(ph))
        # Non-zero relaxed residual initial forces (tension starts compressive, comp starts tensile)
        ft, _ = asymmetric_vrm_history(ut, true_v, u0=0.0, f0_init=-1400.0)
        fc, _ = asymmetric_vrm_history(uc, true_v, u0=0.0, f0_init=+3600.0)

        res = fit_vertical_split_vrm(
            ut, ft, uc, fc,
            include_hardening=True,
            allow_leaf=True,
            loss_mode="stabilized",
            maxiter_de=45,
            popsize_de=10,
            seed=23,
        )
        self.assertGreater(res.skip_tens_pts, 0)
        self.assertGreater(res.skip_comp_pts, 0)
        self.assertLess(res.tension_diagnostics.nrmse_pct, 1.5)
        self.assertLess(res.compression_diagnostics.nrmse_pct, 1.5)
        self.assertGreater(res.params.monotonicity_margin(6.0), 0.0)
        self.assertGreater(res.params.band_invariance_margin(6.0), 0.0)


if __name__ == "__main__":
    unittest.main()
