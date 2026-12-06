"""ANSYS APDL / Workbench Command Snippet generator for the USER300 VRM-MSEM isolator.

Follows workspace ANSYS conventions & verified Workbench Mechanical scoping rules:
    - Zero hardcoded Node/Element IDs (uses `_sid` under Connection > Spring, `matid` under
      2-node Line Body, or Named Selection component `CMSEL` + `ALLSEL` hygiene).
    - Separate allocation of `_ISO_ET` (ETYP) and `_ISO_R` (RCON) in Named Selection mode
      to avoid colliding with existing Real Constant sets.
    - No premature `/PREP7` or `/SOLU` switching inside Workbench object-level snippets.
    - Strict unit consistency (`mm-tonne-s-N-MPa`) and UTF-8 I/O via `pathlib.Path`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from elastomeric_vrm.config import (
    Isolator3DParams,
    N_REAL_CONST,
    N_RSLT_VAR,
    N_SAVE_VARS,
    REAL_CONST_SPEC,
)


def format_apdl_real_constants(params: Isolator3DParams, real_id: str = "_sid") -> str:
    """Format the 20 Real Constants as APDL R / RMORE commands (6 values per line)."""
    rc = params.to_real_constants()
    lines = [
        f"! --- VRM-MSEM 3D Isolator Real Constants ({N_REAL_CONST} values, units: {params.unit_system}) ---",
    ]
    for idx, name, desc in REAL_CONST_SPEC:
        lines.append(f"!   R({idx:2d}) = {rc[idx - 1]:.8g}  | {name}: {desc}")

    lines.append(
        f"R, {real_id}, {rc[0]:.8g}, {rc[1]:.8g}, {rc[2]:.8g}, {rc[3]:.8g}, {rc[4]:.8g}, {rc[5]:.8g}"
    )
    lines.append(
        f"RMORE, {rc[6]:.8g}, {rc[7]:.8g}, {rc[8]:.8g}, {rc[9]:.8g}, {rc[10]:.8g}, {rc[11]:.8g}"
    )
    lines.append(
        f"RMORE, {rc[12]:.8g}, {rc[13]:.8g}, {rc[14]:.8g}, {rc[15]:.8g}, {rc[16]:.8g}, {rc[17]:.8g}"
    )
    lines.append(f"RMORE, {rc[18]:.8g}, {rc[19]:.8g}")
    return "\n".join(lines)


def generate_workbench_spring_snippet(
    params: Isolator3DParams,
    keyopt1: int = 0,
    target_cm_name: Optional[str] = None,
    id_var: str = "_sid",
) -> str:
    """Generate a ready-to-paste ANSYS Workbench Command Snippet.

    Usage in ANSYS Workbench Mechanical:
        Mode A (target_cm_name=None):
            - Insert under Connection > Spring with `id_var="_sid"` (default; Workbench
              assigns `_sid` to the 2-node COMBIN14 spring element type & real constant ID).
            - Or insert under a 2-node LINK/truss Line Body with `id_var="matid"`
              (do NOT use on 3-node BEAM188 with orientation node!).
            - Omits `/PREP7` and `/SOLU` because Workbench runs object snippets inline
              within its own `/PREP7` input stream.
        Mode B (target_cm_name="<ElementComponentName>"):
            - Insert under the Geometry/Pre-Processing or Analysis (with `/PREP7`...`/SOLU`
              if placed in Solution branch) to swap all 2-node isolator elements in an
              element Named Selection `target_cm_name` to USER300, allocating fresh
              `_ISO_ET` and `_ISO_R` IDs cleanly without overwriting existing sets.
    """
    params.validate()
    if keyopt1 not in (0, 1):
        raise ValueError(f"keyopt1 must be 0 (global axes) or 1 (element axes), got {keyopt1}")

    # Official MAPDL USRELEM syntax:
    #   USRELEM, NNODES, NDIM, KeyShape, NREAL, NSAVEVARS, NRSLTVAR, KEYANSMAT, NINTPNTS, KESTRESS, KEYSYM
    usrelem_cmd = (
        f"USRELEM, 2, 3, LINE, {N_REAL_CONST}, {N_SAVE_VARS}, {N_RSLT_VAR}, 0, 1, 0, 0"
    )
    usrdof_cmd = "USRDOF, DEFINE, UX, UY, UZ"

    if target_cm_name is None:
        r_block = format_apdl_real_constants(params, real_id=id_var)
        return "\n".join(
            [
                "! ===========================================================================",
                f"! ANSYS Workbench Command Snippet (Insert directly under Spring using {id_var})",
                "! Element: USER300 (Vaiana-Rosati Asymmetric Vertical + Biaxial MSEM Shear)",
                f"! Unit System: {params.unit_system}",
                "! Prerequisite: Compiled UPF DLL folder set in ANS_USER_PATH (e.g. ANS_USER_PATH_261)",
                "! Note: Do NOT add /SOLU here; Workbench executes this inline inside /PREP7.",
                "! ===========================================================================",
                usrelem_cmd,
                usrdof_cmd,
                f"ET, {id_var}, USER300",
                f"KEYOPT, {id_var}, 1, {keyopt1}          ! 0=Global X/Y shear + Z vertical, 1=Element-aligned Z",
                r_block,
            ]
        )

    r_block = format_apdl_real_constants(params, real_id="_ISO_R")
    return "\n".join(
        [
            "! ===========================================================================",
            f"! ANSYS Workbench Command Snippet (Swaps Element Named Selection '{target_cm_name}')",
            "! Element: USER300 (Vaiana-Rosati Asymmetric Vertical + Biaxial MSEM Shear)",
            f"! Unit System: {params.unit_system}",
            "! Prerequisite: Compiled UPF DLL folder set in ANS_USER_PATH (e.g. ANS_USER_PATH_261)",
            "! Note: Target elements MUST be 2-node elements (e.g. Springs / LINK180).",
            "!       If placed under the Analysis/Solution branch, wrap with /PREP7 ... /SOLU.",
            "! ===========================================================================",
            "*GET, _MAX_ET, ETYP, 0, NUM, MAX",
            "*GET, _MAX_R,  RCON, 0, NUM, MAX",
            "_ISO_ET = _MAX_ET + 1",
            "_ISO_R  = _MAX_R  + 1",
            usrelem_cmd,
            usrdof_cmd,
            "ET, _ISO_ET, USER300",
            f"KEYOPT, _ISO_ET, 1, {keyopt1}          ! 0=Global X/Y shear + Z vertical, 1=Element-aligned Z",
            r_block,
            f"CMSEL, S, {target_cm_name}",
            "EMODIF, ALL, TYPE, _ISO_ET",
            "EMODIF, ALL, REAL, _ISO_R",
            "ALLSEL, ALL",
        ]
    )


def generate_mapdl_standalone_snippet(
    params: Isolator3DParams,
    et_id: int = 1,
    real_id: int = 1,
    keyopt1: int = 0,
) -> str:
    """Generate a complete Classic Mechanical APDL (/PREP7) command block for USER300.

    Only the validated 18 numeric Real Constants, ET/REAL IDs, and KEYOPT(1) change;
    command syntax and ordering remain 100% fixed and deterministic.
    """
    params.validate()
    if keyopt1 not in (0, 1):
        raise ValueError(f"keyopt1 must be 0 (global axes) or 1 (element axes), got {keyopt1}")
    if et_id < 1 or real_id < 1:
        raise ValueError(f"et_id and real_id must be >= 1, got ({et_id}, {real_id})")

    usrelem_cmd = (
        f"USRELEM, 2, 3, LINE, {N_REAL_CONST}, {N_SAVE_VARS}, {N_RSLT_VAR}, 0, 1, 0, 0"
    )
    usrdof_cmd = "USRDOF, DEFINE, UX, UY, UZ"
    r_block = format_apdl_real_constants(params, real_id=str(real_id))

    return "\n".join(
        [
            "! ===========================================================================",
            "! Classic ANSYS Mechanical APDL Standalone Snippet (USER300 VRM-MSEM Isolator)",
            f"! Unit System: {params.unit_system}",
            "! Prerequisite: Compiled UPF DLL folder set in ANS_USER_PATH (e.g. ANS_USER_PATH_261)",
            "! ===========================================================================",
            "/PREP7",
            usrelem_cmd,
            usrdof_cmd,
            f"ET, {et_id}, USER300",
            f"KEYOPT, {et_id}, 1, {keyopt1}          ! 0=Global X/Y shear + Z vertical, 1=Element-aligned Z",
            r_block,
            "! --- Assign to isolator elements (replace CM_ISOLATORS or create 2-node E, n1, n2) ---",
            f"TYPE, {et_id}",
            f"REAL, {real_id}",
            "! Example for existing 2-node element component:",
            "! CMSEL, S, CM_ISOLATORS",
            f"! EMODIF, ALL, TYPE, {et_id}",
            f"! EMODIF, ALL, REAL, {real_id}",
            "! ALLSEL, ALL",
            "/SOLU",
        ]
    )


def save_workbench_snippet(
    params: Isolator3DParams,
    out_path: Path | str,
    keyopt1: int = 0,
    target_cm_name: Optional[str] = None,
    id_var: str = "_sid",
) -> Path:
    """Write the generated Workbench APDL snippet to disk with UTF-8 encoding."""
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = generate_workbench_spring_snippet(
        params, keyopt1=keyopt1, target_cm_name=target_cm_name, id_var=id_var
    )
    path.write_text(text + "\n", encoding="utf-8")
    return path


def save_mapdl_snippet(
    params: Isolator3DParams,
    out_path: Path | str,
    et_id: int = 1,
    real_id: int = 1,
    keyopt1: int = 0,
) -> Path:
    """Write the generated Classic MAPDL standalone snippet to disk with UTF-8 encoding."""
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = generate_mapdl_standalone_snippet(
        params, et_id=et_id, real_id=real_id, keyopt1=keyopt1
    )
    path.write_text(text + "\n", encoding="utf-8")
    return path
