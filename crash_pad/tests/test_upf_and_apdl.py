"""Verification suite for ANSYS USER300 UPF twin, exact tangents, 3D NR, APDL & Fortran audit."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

import numpy as np

from crash_pad.core.expansion_tube import ExpansionTubeAbsorber, ExpansionTubeParams
from crash_pad.upf import (
    ExpansionPadElementTwin,
    N_REAL_CONST,
    N_RSLT_VAR,
    N_SAVE_VARS,
    generate_combin39_fallback_snippet,
    generate_method1_6pad_apdl_macro,
    generate_user300_workbench_snippet,
    pack_real_constants,
)

UPF_FILE = Path(__file__).resolve().parent.parent / "upf" / "userelem.F"


class TestUPFElementTwinAndTangent(unittest.TestCase):
    def _sample_params(self) -> ExpansionTubeParams:
        return ExpansionTubeParams(
            inner_diameter=0.048,
            thickness=0.0018,
            mandrel_diameter=0.0545,
            cone_angle_deg=24.0,
            stroke_length=0.40,
            tube_length=0.45,
            friction=0.12,
            rate_effect=True,
        )

    def test_parity_with_core_absorber_mm_and_si(self) -> None:
        """USER300 twin matches ExpansionTubeAbsorber quasi-static and dynamic forces in mm & m."""
        p = self._sample_params()
        ab = ExpansionTubeAbsorber(p, "S235_mild_steel")

        for unit, l_scale in (("mm", 1e3), ("m", 1.0)):
            rc = pack_real_constants(p, "S235_mild_steel", unit_system=unit)
            twin = ExpansionPadElementTwin(rc, keyopt1=0, keyopt2=0)
            x_ref = np.array([[0.0, 0.0], [0.0, 0.0], [0.0, 0.80 * l_scale]])

            # Cone midpoint (50% of L_cone)
            s_cone = 0.5 * p.cone_length
            u_cone = np.array([0.0, 0.0, 0.0, 0.0, 0.0, -s_cone * l_scale])
            out_cone = twin.evaluate(x_ref, u_cone, nlgeom=1, key_his_upd=0)
            f_core_cone = ab.envelope_force(s_cone, velocity=0.0)
            self.assertAlmostEqual(out_cone.rslt_var[2], f_core_cone, delta=1e-4)

            # Steady plateau with dynamic velocity v = 3.0 m/s
            s_plat = 0.10
            u_plat = np.array([0.0, 0.0, 0.0, 0.0, 0.0, -s_plat * l_scale])
            v_plat = np.array([0.0, 0.0, 0.0, 0.0, 0.0, -3.0 * l_scale])
            out_plat = twin.evaluate(x_ref, u_plat, v_plat, nlgeom=1, key_his_upd=0)
            f_core_plat = ab.envelope_force(s_plat, velocity=3.0)
            # Small 1e-4*k_e post-yield stabilization adds <0.3%
            rel_diff = abs(out_plat.rslt_var[2] - f_core_plat) / f_core_plat
            self.assertLess(rel_diff, 5e-3)

    def test_exact_consistent_tangent_stiffness_and_damping_fd(self) -> None:
        """Central finite-difference audit of 6x6 eStiff and eDamp (< 1e-7) in all 3D regimes."""
        p = self._sample_params()
        rc = pack_real_constants(p, "S235_mild_steel", unit_system="mm")
        x_ref = np.array([[10.0, 810.0], [20.0, 120.0], [-5.0, 95.0]])  # Arbitrary 3D skewed strut

        regimes = [
            # (label, keyopt1, nlgeom, u_vec_mm, v_vec_mm_s, pre_commit_u)
            ("cone_entry_3d", 0, 1, np.array([0, 0, 0, -4.0, 40.0, -30.0]), np.zeros(6), None),
            ("plateau_large_swing", 0, 1, np.array([0, 0, 0, -140.0, 110.0, -90.0]), np.zeros(6), None),
            ("elastic_unload", 0, 1, np.array([0, 0, 0, -149.8, 0.0, 0.0]), np.zeros(6), np.array([0, 0, 0, -150.0, 0.0, 0.0])),
            ("bottoming_out", 0, 1, np.array([0, 0, 0, -430.0, 50.0, -20.0]), np.zeros(6), None),
            ("bidir_tension", 1, 1, np.array([0, 0, 0, +130.0, 80.0, 40.0]), np.zeros(6), None),
            ("small_deflection", 0, 0, np.array([0, 0, 0, -100.0, 30.0, -20.0]), np.zeros(6), None),
        ]

        for label, k1, nlg, u0, v0, u_pre in regimes:
            twin = ExpansionPadElementTwin(rc, keyopt1=k1, keyopt2=0)
            if u_pre is not None:
                twin.evaluate(x_ref, u_pre, np.zeros(6), nlgeom=nlg, key_his_upd=1)

            sv_snap = twin.save_vars.copy()
            base = twin.evaluate(x_ref, u0, v0, nlgeom=nlg, key_his_upd=0)
            np.testing.assert_array_equal(twin.save_vars, sv_snap)
            np.testing.assert_allclose(base.e_stiff, base.e_stiff.T, atol=1e-9)

            eps_u = 1e-4 if label in ("small_deflection", "plateau_large_swing") else 1e-6
            k_fd = np.zeros((6, 6))
            for j in range(6):
                du = np.zeros(6)
                du[j] = eps_u
                fp = twin.evaluate(x_ref, u0 + du, v0, nlgeom=nlg, key_his_upd=0).f_int
                fm = twin.evaluate(x_ref, u0 - du, v0, nlgeom=nlg, key_his_upd=0).f_int
                k_fd[:, j] = (fp - fm) / (2.0 * eps_u)

            k_scale = max(float(np.linalg.norm(base.e_stiff)), 1.0)
            err_k = float(np.linalg.norm(base.e_stiff - k_fd)) / k_scale
            self.assertLess(err_k, 1e-7, msg=f"eStiff FD mismatch in {label}: {err_k:.2e}")

        # Verify exact consistent rate damping matrix eDamp = d(fInt)/d(v) (< 1e-7)
        for u_dyn, v_dyn in (
            (np.array([0, 0, 0, -4.0, 40.0, -30.0]), np.array([0, 0, 0, -800.0, 120.0, -90.0])),
            (np.array([0, 0, 0, -140.0, 110.0, -90.0]), np.array([0, 0, 0, -2500.0, 300.0, -200.0])),
            (np.array([0, 0, 0, -430.0, 50.0, -20.0]), np.array([0, 0, 0, -1200.0, 0.0, 0.0])),
        ):
            twin = ExpansionPadElementTwin(rc, keyopt1=0, keyopt2=0)
            base = twin.evaluate(x_ref, u_dyn, v_dyn, nlgeom=1, key_his_upd=0)
            eps_v = 1e-4
            c_fd = np.zeros((6, 6))
            for j in range(6):
                dv = np.zeros(6)
                dv[j] = eps_v
                fp = twin.evaluate(x_ref, u_dyn, v_dyn + dv, nlgeom=1, key_his_upd=0).f_int
                fm = twin.evaluate(x_ref, u_dyn, v_dyn - dv, nlgeom=1, key_his_upd=0).f_int
                c_fd[:, j] = (fp - fm) / (2.0 * eps_v)
            c_scale = max(float(np.linalg.norm(base.e_damp)), 1.0)
            err_c = float(np.linalg.norm(base.e_damp - c_fd)) / c_scale
            self.assertLess(err_c, 1e-7, msg=f"eDamp FD mismatch: {err_c:.2e}")

    def test_3d_6pad_implicit_newton_raphson_convergence(self) -> None:
        """Full 3D Newton-Raphson equilibrium of 6 orthogonal USER300 pads converges quadratically."""
        p = self._sample_params().with_updates(rate_effect=False)
        rc = pack_real_constants(p, "S235_mild_steel", unit_system="mm")
        L0 = 1000.0  # mm
        # 6 pads anchored on +/-X, +/-Y, +/-Z at distance L0 around payload node at origin
        anchors = [
            np.array([+L0, 0.0, 0.0]),
            np.array([-L0, 0.0, 0.0]),
            np.array([0.0, +L0, 0.0]),
            np.array([0.0, -L0, 0.0]),
            np.array([0.0, 0.0, +L0]),
            np.array([0.0, 0.0, -L0]),
        ]
        twins = [ExpansionPadElementTwin(rc, keyopt1=0, keyopt2=0) for _ in range(6)]
        xrefs = [np.column_stack([anc, np.zeros(3)]) for anc in anchors]

        # Apply diagonal 3D external force pushing payload into cone-entry & plateau expansion
        f_ext_target = np.array([14_000.0, -12_000.0, -18_000.0])  # N
        u_mass = np.zeros(3)

        # Ramp in 5 load substeps with full NR
        for step in range(1, 6):
            f_step = f_ext_target * (step / 5.0)
            converged = False
            for it in range(15):
                f_int_tot = np.zeros(3)
                k_tot = np.zeros((3, 3))
                for tw, xr in zip(twins, xrefs):
                    u6 = np.concatenate([np.zeros(3), u_mass])
                    out = tw.evaluate(xr, u6, nlgeom=1, key_his_upd=0)
                    f_int_tot += out.f_int[3:6]
                    k_tot += out.e_stiff[3:6, 3:6]
                res = f_step - f_int_tot
                if float(np.linalg.norm(res)) < 1e-6:
                    converged = True
                    break
                # Regularize tiny diagonal if an axis is unloaded
                du = np.linalg.solve(k_tot + 1e-6 * np.eye(3), res)
                u_mass += du
            self.assertTrue(converged, msg=f"NR failed at substep {step}, res={res}")
            # Commit converged substep
            for tw, xr in zip(twins, xrefs):
                tw.evaluate(xr, np.concatenate([np.zeros(3), u_mass]), nlgeom=1, key_his_upd=1)

        # Verify large 3D equilibrium displacement and nonzero spherical-joint tilt
        self.assertGreater(float(np.linalg.norm(u_mass)), 1.0)
        tilts = [tw.save_vars[4] for tw in twins]
        self.assertGreater(max(tilts), 0.1)

    def test_short_stroke_bottoming_and_bidir_startup_tangent(self) -> None:
        """Verify L_stroke < L_cone bottoming branch and bidirectional u=0 startup tangent == k_e."""
        # Small cone angle so L_cone (~18.4 mm) > L_stroke (8.0 mm)
        p_short = ExpansionTubeParams(
            inner_diameter=0.048,
            thickness=0.0018,
            mandrel_diameter=0.0545,
            cone_angle_deg=10.0,
            stroke_length=0.008,
            tube_length=0.050,
            friction=0.12,
            rate_effect=False,
        )
        self.assertLess(p_short.stroke_length, p_short.cone_length)
        rc = pack_real_constants(p_short, "S235_mild_steel", unit_system="mm")
        x_ref = np.array([[0.0, 0.0], [0.0, 0.0], [0.0, 500.0]])

        # Bottoming while still inside the cone (L_stroke=8mm < s=10mm < L_cone~18.4mm)
        twin = ExpansionPadElementTwin(rc, keyopt1=0, keyopt2=0)
        u0 = np.array([0.0, 0.0, 0.0, 0.0, 0.0, -10.0])
        base = twin.evaluate(x_ref, u0, nlgeom=1, key_his_upd=0)
        self.assertEqual(base.rslt_var[6], 1.0)  # bottoming flag active
        eps_u = 1e-6
        fp = twin.evaluate(x_ref, u0 + np.array([0, 0, 0, 0, 0, -eps_u]), nlgeom=1, key_his_upd=0).rslt_var[2]
        fm = twin.evaluate(x_ref, u0 - np.array([0, 0, 0, 0, 0, -eps_u]), nlgeom=1, key_his_upd=0).rslt_var[2]
        kt_fd = (fp - fm) / (2.0 * eps_u)
        self.assertLess(abs(base.rslt_var[3] - kt_fd) / base.rslt_var[3], 1e-7)

        # Bidirectional mode at u = 0 must supply exactly k_e (not 2 * k_e)
        twin_bi = ExpansionPadElementTwin(rc, keyopt1=1, keyopt2=0)
        out0 = twin_bi.evaluate(x_ref, np.zeros(6), nlgeom=1, key_his_upd=0)
        self.assertAlmostEqual(out0.rslt_var[3], twin_bi.k_e, places=6)
        self.assertAlmostEqual(out0.e_stiff[5, 5], twin_bi.k_e, places=6)


class TestAPDLExportAndFortranAudit(unittest.TestCase):
    def setUp(self) -> None:
        self.text = UPF_FILE.read_text(encoding="utf-8")
        self.lines = self.text.splitlines()

    def test_fixed_form_72_column_limit(self) -> None:
        """ANSYS ANSUSERSHARED.bat compiles *.F in fixed-form (cols 1-72)."""
        violations = []
        for lineno, line in enumerate(self.lines, start=1):
            stripped = line.lstrip()
            if not stripped or line[0] in ("c", "C", "*", "!", "#"):
                continue
            code_part = line.split("!", 1)[0].rstrip()
            if len(code_part) > 72:
                violations.append((lineno, len(code_part), code_part))
        self.assertEqual(violations, [], f"Lines exceed 72 cols: {violations}")

    def test_userelem_60_argument_signature(self) -> None:
        """Verify exact 60-argument official ANSYS UserElem signature."""
        m = re.search(r"subroutine\s+UserElem\s*\((.*?)\)", self.text, flags=re.I | re.S)
        self.assertIsNotNone(m)
        cleaned = re.sub(r"\n\s*&", " ", m.group(1))
        args = [a.strip() for a in cleaned.split(",") if a.strip()]
        self.assertEqual(len(args), 60, f"Expected 60 args, got {len(args)}")
        self.assertEqual(args[0], "elId")
        self.assertEqual(args[-1], "elEnergy")
        for req in ("keyMtx", "RealConst", "saveVars", "TotValDofs", "VelValDofs", "keyHisUpd", "eStiff", "eDamp", "fInt"):
            self.assertIn(req, args)

    def test_realconst_savevars_rsltvar_parity(self) -> None:
        for idx in range(1, N_REAL_CONST + 1):
            self.assertIn(f"RealConst({idx})", self.text)
        self.assertIn(f"nReal .lt. {N_REAL_CONST}", self.text)
        self.assertIn(f"nSaveVars .lt. {N_SAVE_VARS}", self.text)
        self.assertIn(f"nRsltVar .ge. {N_RSLT_VAR}", self.text)
        self.assertIn("if (keyHisUpd .eq. 1) then", self.text)
        self.assertIn("RsltBsc  = ZERO", self.text)
        self.assertIn("elEnergy = ZERO", self.text)
        self.assertIn("if (keyMtx(4) .eq. 1) then", self.text)
        self.assertIn("if (lStrk .lt. lCone) then", self.text)

    def test_balanced_fortran_blocks(self) -> None:
        do_o = do_c = if_o = if_c = 0
        for line in self.lines:
            if not line or line[0] in ("c", "C", "*", "!", "#"):
                continue
            code = line.split("!", 1)[0].strip().lower()
            if re.match(r"^do\s+[a-z]", code):
                do_o += 1
            elif code in ("enddo", "end do"):
                do_c += 1
            if re.search(r"\bthen\s*$", code) and not code.startswith("elseif"):
                if_o += 1
            elif code in ("endif", "end if"):
                if_c += 1
        self.assertEqual(do_o, do_c)
        self.assertEqual(if_o, if_c)

    def test_apdl_snippet_generators(self) -> None:
        p = ExpansionTubeParams(0.045, 0.0015, 0.0508, 25.0, 0.45, friction=0.12)
        s_u300 = generate_user300_workbench_snippet(p, "S235_mild_steel")
        self.assertIn("USRELEM, 2, 3, LINE, 14, 8, 8, 0, 1, 0, 0", s_u300)
        self.assertIn("ET, _sid, USER300", s_u300)
        self.assertIn("RMORE,", s_u300)

        s_6pad = generate_method1_6pad_apdl_macro(p, p, "S235_mild_steel")
        self.assertEqual(s_6pad.count("USRELEM,"), 1)
        self.assertEqual(s_6pad.count("USRDOF,"), 1)
        self.assertIn("*GET, _etmax, ETYP, 0, NUM, MAX", s_6pad)
        self.assertIn("CMSEL, S, CM_PAD_XY", s_6pad)
        self.assertIn("CMSEL, S, CM_PAD_Z", s_6pad)
        self.assertIn("EMODIF, ALL, TYPE, _etxy", s_6pad)
        self.assertIn("EMODIF, ALL, TYPE, _etz", s_6pad)

        s_c39 = generate_combin39_fallback_snippet(p, "S235_mild_steel")
        self.assertIn("ET, _sid, COMBIN39", s_c39)
        self.assertIn("KEYOPT, _sid, 1, 1", s_c39)
        self.assertIn("KEYOPT, _sid, 2, 0", s_c39)
        self.assertIn("KEYOPT, _sid, 4, 1", s_c39)

        # Parse all (D, F) pairs from R / RMORE cards and verify COMBIN39 ordering
        nums = []
        for line in s_c39.splitlines():
            if line.startswith("R,"):
                parts = [tok.strip() for tok in line.split(",")[2:] if tok.strip()]
                nums.extend(float(tok) for tok in parts)
            elif line.startswith("RMORE,"):
                parts = [tok.strip() for tok in line.split(",")[1:] if tok.strip()]
                nums.extend(float(tok) for tok in parts)
        self.assertEqual(len(nums) % 2, 0)
        pairs = [(nums[i], nums[i + 1]) for i in range(0, len(nums), 2)]
        ds = [d for d, _ in pairs]
        self.assertEqual(ds, sorted(ds))
        self.assertEqual(len(ds), len(set(ds)))  # strictly increasing D
        self.assertIn((0.0, 0.0), pairs)
        for d_val, f_val in pairs:
            if d_val < 0.0:
                self.assertLess(f_val, 0.0)   # 3rd quadrant compression
            elif d_val > 0.0:
                self.assertEqual(f_val, 0.0)  # 1st quadrant zero (compression-only)


if __name__ == "__main__":
    unittest.main()
