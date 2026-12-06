"""Static syntax, fixed-form column-72, and Python-Fortran parity audit for upf/userelem.F."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from elastomeric_vrm.config import (
    N_REAL_CONST,
    N_REAL_CONST_LEGACY,
    N_RSLT_VAR,
    N_SAVE_VARS,
)

UPF_FILE = Path(__file__).resolve().parent.parent / "upf" / "userelem.F"


class TestFortranUPFAudit(unittest.TestCase):
    def setUp(self) -> None:
        self.text = UPF_FILE.read_text(encoding="utf-8")
        self.lines = self.text.splitlines()

    def test_fixed_form_72_column_limit(self) -> None:
        """ANSYS ANSUSERSHARED.bat compiles *.F in fixed-form (cols 1-72)."""
        violations = []
        for lineno, line in enumerate(self.lines, start=1):
            stripped = line.lstrip()
            if not stripped:
                continue
            # Fixed-form comments (*, c, C, !) and preprocessor (#include) are ignored
            if line[0] in ("c", "C", "*", "!", "#"):
                continue
            code_part = line.split("!", 1)[0].rstrip()
            if len(code_part) > 72:
                violations.append((lineno, len(code_part), code_part))
        self.assertEqual(
            violations,
            [],
            f"Fixed-form Fortran lines exceed 72 columns: {violations}",
        )

    def test_userelem_60_argument_signature(self) -> None:
        """Verify exact 60-argument official ANSYS UserElem signature."""
        m = re.search(
            r"subroutine\s+UserElem\s*\((.*?)\)",
            self.text,
            flags=re.IGNORECASE | re.DOTALL,
        )
        self.assertIsNotNone(m, "subroutine UserElem signature not found")
        raw_args = m.group(1)
        # Strip fixed-form column-6 continuation markers
        cleaned = re.sub(r"\n\s*&", " ", raw_args)
        args = [a.strip() for a in cleaned.split(",") if a.strip()]
        self.assertEqual(len(args), 60, f"Expected 60 UserElem args, got {len(args)}: {args}")
        self.assertEqual(args[0], "elId")
        self.assertEqual(args[-1], "elEnergy")
        for required in ("keyMtx", "RealConst", "saveVars", "TotValDofs", "keyHisUpd", "eStiff", "fInt"):
            self.assertIn(required, args)

    def test_realconst_and_savevars_parity(self) -> None:
        """Verify all 20 RealConst indices, legacy 18 compat, and saveVars bounds match config.py."""
        for idx in range(1, N_REAL_CONST + 1):
            self.assertIn(f"RealConst({idx})", self.text, f"Missing RealConst({idx})")
        self.assertIn(f"nReal .lt. {N_REAL_CONST_LEGACY}", self.text)
        self.assertIn(f"nReal .ge. {N_REAL_CONST}", self.text)
        self.assertIn(f"nSaveVars .lt. {N_SAVE_VARS}", self.text)
        self.assertIn(f"nRsltVar .ge. {N_RSLT_VAR}", self.text)
        self.assertIn("if (keyHisUpd .eq. 1) then", self.text)

    def test_balanced_fortran_blocks(self) -> None:
        """Check basic structural balance of do/enddo and if-then/endif blocks."""
        do_opens = 0
        do_closes = 0
        if_opens = 0
        if_closes = 0
        for line in self.lines:
            if not line or line[0] in ("c", "C", "*", "!", "#"):
                continue
            code = line.split("!", 1)[0].strip().lower()
            if re.match(r"^do\s+[a-z]", code):
                do_opens += 1
            elif code == "enddo" or code == "end do":
                do_closes += 1
            if re.search(r"\bthen\s*$", code) and not code.startswith("elseif"):
                if_opens += 1
            elif code == "endif" or code == "end if":
                if_closes += 1
        self.assertEqual(do_opens, do_closes, f"Unbalanced do/enddo: {do_opens} vs {do_closes}")
        self.assertEqual(if_opens, if_closes, f"Unbalanced if/endif: {if_opens} vs {if_closes}")


if __name__ == "__main__":
    unittest.main()
