"""Configuration and single-source-of-truth Real Constant layout for the 3D VRM-MSEM isolator.

Default consistent unit system (following workspace ANSYS convention):
    Length : mm
    Force  : N
    Time   : s
    Mass   : tonne (10^3 kg)
    Stress : MPa (N/mm^2)
    Stiffness : N/mm

All Python models, APDL Real Constants (R / RMORE), and Fortran USER300 (userelem.F)
share the exact same 18-slot RealConst layout defined below.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Tuple

# Default radial spring count for horizontal biaxial MSEM (<= MAX_RADIAL_SPRINGS)
DEFAULT_N_SPRINGS: int = 12
MAX_RADIAL_SPRINGS: int = 16

# Number of Real Constants passed to ANSYS USER300 via USRELEM & R/RMORE
N_REAL_CONST: int = 18

# Number of saved history variables in ANSYS USER300 (NSAVEVARS):
#   saveVars(1 .. 2*MAX_RADIAL_SPRINGS)       : (u_prev_m, f_prev_m) for m = 1..16 (32 slots)
#   saveVars(33, 34)                          : (uz_prev, fz_prev) for vertical Z axis (2 slots)
#   saveVars(35)                              : cumulative dissipated / internal work (1 slot)
#   saveVars(36)                              : initialization flag (1.0 once initialized) (1 slot)
N_SAVE_VARS: int = 2 * MAX_RADIAL_SPRINGS + 4  # = 36

# Number of result variables (NRSLTVAR) exported for post-processing:
#   RsltVar(1..3) = local relative displacements (ux_loc, uy_loc, uz_loc)
#   RsltVar(4..6) = local restoring forces       (Fx_loc, Fy_loc, Fz_loc)
#   RsltVar(7..9) = local tangent stiffness diag (Kxx_loc, Kyy_loc, Kzz_loc)
#   RsltVar(10)   = cumulative work / energy
N_RSLT_VAR: int = 10

# Safe exponential argument cap (prevents double-precision overflow during wild NR trials)
EXP_ARG_CAP: float = 20.0

# Minimum positive tangent stiffness guard (N/mm) to preserve SPD matrix
MIN_TANGENT_STIFFNESS: float = 1.0e-9

# RealConst index mapping (1-based for APDL/Fortran documentation)
REAL_CONST_SPEC = (
    # --- Horizontal 2D MSEM shear parameters (RealConst 1..6) ---
    (1, "n_springs", "Number of radial shear springs (integer stored as float, 4..16, default 12)"),
    (2, "kh_b", "Horizontal macroscopic asymptotic post-yield shear stiffness (N/mm)"),
    (3, "fh_0", "Horizontal macroscopic hysteretic force half-width (N)"),
    (4, "alpha_h", "Horizontal per-spring exponential transition parameter (1/mm)"),
    (5, "beta1_h", "Horizontal macroscopic S-hardening force amplitude (N, >= 0)"),
    (6, "beta2_h", "Horizontal S-hardening exponential rate (1/mm, >= 0)"),
    # --- Vertical 1D Asymmetric VRM parameters (RealConst 7..17) ---
    (7, "kv_bt", "Vertical tension asymptotic stiffness for u_z > 0 (N/mm)"),
    (8, "kv_bc", "Vertical compression asymptotic stiffness for u_z < 0 (N/mm)"),
    (9, "gamma_s", "Vertical tension-compression stiffness transition sharpness (1/mm, > 0)"),
    (10, "u_s", "Vertical tension-compression transition center offset (mm)"),
    (11, "fv_0t", "Vertical tension hysteretic half-width (N, > 0)"),
    (12, "fv_0c", "Vertical compression hysteretic half-width (N, > 0)"),
    (13, "alpha_vp", "Vertical loading (du_z > 0) exponential transition rate (1/mm, > 0)"),
    (14, "alpha_vm", "Vertical unloading (du_z < 0) exponential transition rate (1/mm, > 0)"),
    (15, "beta1_vt", "Vertical tension exponential hardening amplitude (N, >= 0)"),
    (16, "beta2_vt", "Vertical tension exponential hardening rate (1/mm, >= 0)"),
    (17, "beta1_vc", "Vertical compression exponential hardening amplitude (N, >= 0)"),
    (18, "beta2_vc", "Vertical compression exponential hardening rate (1/mm, >= 0)"),
)


@dataclass(frozen=True)
class HorizontalShearParams:
    """Macroscopic parameters for the horizontal 2D biaxial MSEM shear plane.

    Each radial spring m = 1..n_springs uses scaled parameters:
        k_b_s     = (2 / n_springs) * kh_b
        f_0_s     = (pi / (2 * n_springs)) * fh_0
        alpha_s   = alpha_h
        beta1_s   = (2 / n_springs) * beta1_h  (or exact fitted value)
        beta2_s   = beta2_h
    """

    kh_b: float
    fh_0: float
    alpha_h: float
    beta1_h: float = 0.0
    beta2_h: float = 0.0
    n_springs: int = DEFAULT_N_SPRINGS

    def validate(self) -> None:
        if not (4 <= int(self.n_springs) <= MAX_RADIAL_SPRINGS):
            raise ValueError(
                f"n_springs must be in [4, {MAX_RADIAL_SPRINGS}], got {self.n_springs}"
            )
        if self.kh_b <= 0.0:
            raise ValueError(f"kh_b must be > 0, got {self.kh_b}")
        if self.fh_0 <= 0.0:
            raise ValueError(f"fh_0 must be > 0, got {self.fh_0}")
        if self.alpha_h <= 0.0:
            raise ValueError(f"alpha_h must be > 0, got {self.alpha_h}")
        if self.beta1_h < 0.0 or self.beta2_h < 0.0:
            raise ValueError(
                f"beta1_h and beta2_h must be >= 0, got ({self.beta1_h}, {self.beta2_h})"
            )


@dataclass(frozen=True)
class VerticalAsymmetricParams:
    """Parameters for the vertical 1D asymmetric Vaiana-Rosati model (u_z > 0 tension, u_z < 0 compression)."""

    kv_bt: float
    kv_bc: float
    gamma_s: float
    u_s: float
    fv_0t: float
    fv_0c: float
    alpha_vp: float
    alpha_vm: float
    beta1_vt: float = 0.0
    beta2_vt: float = 0.0
    beta1_vc: float = 0.0
    beta2_vc: float = 0.0

    def validate(self) -> None:
        if self.kv_bt <= 0.0 or self.kv_bc <= 0.0:
            raise ValueError(
                f"kv_bt and kv_bc must be > 0, got ({self.kv_bt}, {self.kv_bc})"
            )
        if self.gamma_s <= 0.0:
            raise ValueError(f"gamma_s must be > 0, got {self.gamma_s}")
        if self.fv_0t <= 0.0 or self.fv_0c <= 0.0:
            raise ValueError(
                f"fv_0t and fv_0c must be > 0, got ({self.fv_0t}, {self.fv_0c})"
            )
        if self.alpha_vp <= 0.0 or self.alpha_vm <= 0.0:
            raise ValueError(
                f"alpha_vp and alpha_vm must be > 0, got ({self.alpha_vp}, {self.alpha_vm})"
            )
        if any(v < 0.0 for v in (self.beta1_vt, self.beta2_vt, self.beta1_vc, self.beta2_vc)):
            raise ValueError("Vertical hardening parameters beta1/beta2 must be >= 0")

    def monotonicity_margin(self) -> float:
        """Minimum guaranteed slope of c+(u) and c-(u) at u = u_s.

        At u = u_s, sigmoid*(1-sigmoid) = 0.25 and f_mid'(u_s) >= 0.5*(kv_bt + kv_bc).
        Positive margin guarantees dc+/du > 0 and dc-/du > 0 for all u in R.
        """
        return 0.5 * (self.kv_bt + self.kv_bc) - 0.25 * self.gamma_s * abs(
            self.fv_0t - self.fv_0c
        )


@dataclass(frozen=True)
class Isolator3DParams:
    """Combined 3D elastomeric isolator parameter set (Horizontal 2D MSEM + Vertical 1D A-VRM)."""

    horizontal: HorizontalShearParams
    vertical: VerticalAsymmetricParams
    unit_system: str = "mm-tonne-s-N-MPa"

    def validate(self) -> None:
        self.horizontal.validate()
        self.vertical.validate()

    def to_real_constants(self) -> Tuple[float, ...]:
        """Serialize to the exact 18-element RealConst tuple consumed by ANSYS USER300."""
        self.validate()
        h = self.horizontal
        v = self.vertical
        return (
            float(h.n_springs),
            float(h.kh_b),
            float(h.fh_0),
            float(h.alpha_h),
            float(h.beta1_h),
            float(h.beta2_h),
            float(v.kv_bt),
            float(v.kv_bc),
            float(v.gamma_s),
            float(v.u_s),
            float(v.fv_0t),
            float(v.fv_0c),
            float(v.alpha_vp),
            float(v.alpha_vm),
            float(v.beta1_vt),
            float(v.beta2_vt),
            float(v.beta1_vc),
            float(v.beta2_vc),
        )

    @classmethod
    def from_real_constants(cls, rc: Tuple[float, ...]) -> "Isolator3DParams":
        if len(rc) != N_REAL_CONST:
            raise ValueError(f"Expected {N_REAL_CONST} real constants, got {len(rc)}")
        horiz = HorizontalShearParams(
            n_springs=int(round(rc[0])),
            kh_b=float(rc[1]),
            fh_0=float(rc[2]),
            alpha_h=float(rc[3]),
            beta1_h=float(rc[4]),
            beta2_h=float(rc[5]),
        )
        vert = VerticalAsymmetricParams(
            kv_bt=float(rc[6]),
            kv_bc=float(rc[7]),
            gamma_s=float(rc[8]),
            u_s=float(rc[9]),
            fv_0t=float(rc[10]),
            fv_0c=float(rc[11]),
            alpha_vp=float(rc[12]),
            alpha_vm=float(rc[13]),
            beta1_vt=float(rc[14]),
            beta2_vt=float(rc[15]),
            beta1_vc=float(rc[16]),
            beta2_vc=float(rc[17]),
        )
        obj = cls(horizontal=horiz, vertical=vert)
        obj.validate()
        return obj
