"""Offline unit tests for the Local-LLM VRM-MSEM fitting & APDL assistant."""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

from elastomeric_vrm.config import HorizontalShearParams, VerticalAsymmetricParams
from elastomeric_vrm.src.llm_assistant import (
    MockLLMClient,
    extract_json_object,
    inspect_csv_preview,
    run_local_llm_fitting_workflow,
)
from elastomeric_vrm.src.msem_2d import HorizontalMSEM2D
from elastomeric_vrm.src.vrm_1d import asymmetric_vrm_history


class TestLocalLLMAssistant(unittest.TestCase):
    def test_extract_json_strips_thought_and_fence(self) -> None:
        raw = (
            "<thought>Let me inspect the columns carefully.</thought>\n"
            "```json\n"
            '{"horizontal": {"u_col": 1, "f_col": 2, "force_unit": "kN"}}\n'
            "```"
        )
        parsed = extract_json_object(raw)
        self.assertEqual(parsed["horizontal"]["u_col"], 1)
        self.assertEqual(parsed["horizontal"]["force_unit"], "kN")

    def test_end_to_end_messy_3col_kn_csv_with_mock_llm(self) -> None:
        """Verify 3-column (time_s, disp_mm, load_kN) CSV parsing, kN->N scaling, and APDL output."""
        true_h = HorizontalShearParams(kh_b=750.0, fh_0=14000.0, alpha_h=0.11, n_springs=12)
        true_v = VerticalAsymmetricParams(
            kv_bt=3200.0,
            kv_bc=28000.0,
            gamma_s=1.1,
            u_s=0.0,
            fv_0t=2000.0,
            fv_0c=10000.0,
            alpha_vp=0.45,
            alpha_vm=0.60,
        )

        t = np.linspace(0.0, 4.0 * math.pi, 140)
        ux_mm = 65.0 * np.sin(t)
        fx_kn = HorizontalMSEM2D(true_h).run_history(ux_mm)[0][:, 0] / 1000.0

        uz_mm = 5.0 * np.sin(t)
        fz_kn = asymmetric_vrm_history(uz_mm, true_v)[0] / 1000.0

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            h_csv = tmp_p / "shear_kN.csv"
            v_csv = tmp_p / "axial_kN.csv"
            out_dir = tmp_p / "out"

            h_csv.write_text(
                "time_s,disp_mm,shear_kN\n"
                + "\n".join(f"{ti:.4f},{u:.6f},{f:.6f}" for ti, u, f in zip(t, ux_mm, fx_kn)),
                encoding="utf-8",
            )
            v_csv.write_text(
                "time_s,axial_disp_mm,axial_load_kN\n"
                + "\n".join(f"{ti:.4f},{u:.6f},{f:.6f}" for ti, u, f in zip(t, uz_mm, fz_kn)),
                encoding="utf-8",
            )

            preview = inspect_csv_preview(h_csv)
            self.assertEqual(preview["num_cols"], 3)
            self.assertTrue(preview["has_header_guess"])
            self.assertEqual(preview["header"][2], "shear_kN")

            mock_plan = {
                "horizontal": {
                    "biaxial": False,
                    "has_header": True,
                    "u_col": 1,
                    "f_col": 2,
                    "disp_unit": "mm",
                    "force_unit": "kN",
                    "include_hardening": False,
                    "n_springs": 12,
                },
                "vertical": {
                    "has_header": True,
                    "u_col": 1,
                    "f_col": 2,
                    "disp_unit": "mm",
                    "force_unit": "kN",
                    "include_hardening": False,
                    "flip_sign": False,
                },
                "ansys": {
                    "workbench_mode": "named_selection",
                    "target_cm_name": "CM_ISO_BEARINGS",
                    "keyopt1": 0,
                    "et_id": 2,
                    "real_id": 5,
                },
                "notes": "시간 열(0)을 제외하고 mm/kN 단위를 N으로 환산했습니다.",
            }
            mock_llm = MockLLMClient(plan_response=mock_plan)

            res = run_local_llm_fitting_workflow(
                llm_client=mock_llm,
                horizontal_csv=h_csv,
                vertical_csv=v_csv,
                user_request="CM_ISO_BEARINGS 일괄 치환용 커맨드 만들어줘",
                output_dir=out_dir,
                maxiter_de=40,
                popsize_de=10,
                seed=7,
            )

            # Verify accurate recovery in N / mm after kN -> N conversion
            self.assertLess(res.horizontal_fit.diagnostics.nrmse_pct, 0.5)
            self.assertLess(res.vertical_fit.diagnostics.nrmse_pct, 0.5)
            self.assertAlmostEqual(res.params.horizontal.kh_b, 750.0, delta=15.0)
            self.assertAlmostEqual(res.params.vertical.kv_bc, 28000.0, delta=600.0)

            # Verify deterministic Workbench & Classic MAPDL outputs
            self.assertIn("CMSEL, S, CM_ISO_BEARINGS", res.workbench_snippet)
            self.assertIn("EMODIF, ALL, REAL, _ISO_R", res.workbench_snippet)
            self.assertIn("/PREP7", res.mapdl_snippet)
            self.assertIn("ET, 2, USER300", res.mapdl_snippet)
            self.assertIn("R, 5,", res.mapdl_snippet)
            self.assertIn("/SOLU", res.mapdl_snippet)

            # Verify saved artifacts
            self.assertTrue((out_dir / "workbench_snippet.inp").exists())
            self.assertTrue((out_dir / "mapdl_standalone.inp").exists())
            report = json.loads((out_dir / "fit_report.json").read_text(encoding="utf-8"))
            self.assertEqual(len(report["real_constants"]), 18)
            self.assertEqual(len(mock_llm.calls), 2)  # Stage 1 (plan) + Stage 3 (summary)


if __name__ == "__main__":
    unittest.main()
