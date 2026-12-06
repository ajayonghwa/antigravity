"""Single source of truth for ANSYS USER300 Expansion-Type Crash Pad UPF layout.

Default ANSYS Workbench Mechanical unit system: mm-tonne-s-N-MPa
  - Length:    mm
  - Force:     N
  - Stress/E:  MPa (= N/mm^2)
  - Stiffness: N/mm
  - Velocity:  mm/s
  - Energy:    N*mm (= mJ)
"""

from __future__ import annotations

from typing import Dict, Literal, Tuple

import numpy as np

from crash_pad.core.expansion_tube import ExpansionTubeParams
from crash_pad.core.materials import MaterialModel, get_material

N_NODES = 2
N_DIM = 3
N_USR_DOF = 6
N_REAL_CONST = 14
N_SAVE_VARS = 8
N_RSLT_VAR = 8
N_EL_ENG = 1

REAL_CONST_NAMES: Tuple[str, ...] = (
    "D_i0",       # (1)  Initial tube inner diameter [mm]
    "t_0",        # (2)  Initial tube wall thickness [mm]
    "D_m",        # (3)  Expanded mandrel outer diameter [mm]
    "alpha_deg",  # (4)  Mandrel taper semi-cone angle [deg]
    "L_stroke",   # (5)  Usable plastic expansion stroke [mm]
    "L_tube",     # (6)  Total unexpanded tube length [mm]
    "mu",         # (7)  Coulomb friction coefficient [-]
    "E_mod",      # (8)  Young's modulus [MPa]
    "sigma_y",    # (9)  Initial yield stress [MPa]
    "K_hard",     # (10) Ludwik hardening coefficient [MPa] (>= 0)
    "n_hard",     # (11) Ludwik hardening exponent [-] (> 0)
    "cs_D",       # (12) Cowper-Symonds D [s^-1] (<= 0 disables rate effect)
    "cs_q",       # (13) Cowper-Symonds q [-]
    "n_par",      # (14) Number of parallel identical tubes [-] (>= 1)
)

SAVE_VAR_NAMES: Tuple[str, ...] = (
    "s_pl_pos",   # (1) Committed compressive plastic stroke [mm]
    "s_pl_neg",   # (2) Committed tensile plastic stroke [mm] (KeyOpt(1)=1)
    "s_prev",     # (3) Previous converged axial compression stroke [mm]
    "f_prev",     # (4) Previous converged signed axial compressive force [N]
    "tilt_max",   # (5) Peak spherical-joint tilt angle [deg]
    "tot_work",   # (6) Cumulative internal work [N*mm]
    "bot_flag",   # (7) Bottoming-out flag (0.0 or 1.0)
    "init_flg",   # (8) Initialization flag (1.0 once initialized)
)

RSLT_VAR_NAMES: Tuple[str, ...] = (
    "stroke",     # (1) Current axial compression stroke s [mm]
    "s_pl_pos",   # (2) Committed compressive plastic stroke [mm]
    "f_axial",    # (3) Signed axial compressive force F_ax [N]
    "k_t_axial",  # (4) Consistent axial tangent stiffness [N/mm]
    "tilt_deg",   # (5) Current spherical-joint tilt angle [deg]
    "tilt_max",   # (6) Peak spherical-joint tilt angle [deg]
    "bot_flag",   # (7) Bottoming-out indicator (0 or 1)
    "tot_work",   # (8) Cumulative internal work [N*mm]
)

UnitSystem = Literal["mm", "m"]


def pack_real_constants(
    params: ExpansionTubeParams,
    material: MaterialModel | str = "S235_mild_steel",
    unit_system: UnitSystem = "mm",
) -> np.ndarray:
    """Pack SI Python params & material into the 14-element ANSYS RealConst array."""
    mat = get_material(material) if isinstance(material, str) else material
    if unit_system == "mm":
        len_scale = 1e3     # m -> mm
        stress_scale = 1e-6 # Pa -> MPa
    elif unit_system == "m":
        len_scale = 1.0
        stress_scale = 1.0
    else:
        raise ValueError(f"Unsupported unit_system: {unit_system}")

    cs_d = mat.cs_D if (params.rate_effect and mat.rate_sensitive) else 0.0

    return np.array(
        [
            params.inner_diameter * len_scale,
            params.thickness * len_scale,
            params.mandrel_diameter * len_scale,
            params.cone_angle_deg,
            params.stroke_length * len_scale,
            params.effective_tube_length * len_scale,
            params.friction,
            mat.E * stress_scale,
            mat.sigma_y * stress_scale,
            mat.K_hard * stress_scale,
            mat.n_hard,
            cs_d,
            mat.cs_q,
            float(params.n_parallel),
        ],
        dtype=np.float64,
    )


def unpack_real_constants(real_const: np.ndarray) -> Dict[str, float]:
    """Return a named dictionary view of the 14 RealConst values."""
    if len(real_const) < N_REAL_CONST:
        raise ValueError(f"Expected at least {N_REAL_CONST} RealConst values, got {len(real_const)}")
    return {name: float(real_const[i]) for i, name in enumerate(REAL_CONST_NAMES)}
