"""Estimate ANSYS Workbench Engineering Data 3D solid rubber properties (Yeoh + Prony + Damping)
from fitted VRM-MSEM isolator parameters and elastomer geometry (including laminated frustums).

Supported Geometries (single-layer or multi-layer laminated with steel shims):
    - `cylinder_geometry`        : Solid cylinder (D, t_layer, n_layers)
    - `hollow_cylinder_geometry` : Hollow/donut cylinder (D_out, D_in, t_layer, n_layers, inner_bonded)
    - `rectangular_geometry`     : Rectangular block (width_a, depth_b, t_layer, n_layers)
    - `frustum_geometry`         : Tapered frustum (D_top, D_bot, layer_thicknesses or n_layers)
                                   -> Computes exact per-layer (A_i, A_free_i, S_i) for each rubber layer!
    - `custom_layers_geometry`   : Arbitrary CAD-measured layers [(A_top, A_bot, A_free, t_i), ...]

Physics & ANSYS Conventions (Units: mm-tonne-s-N-MPa -> Stress/Modulus in MPa, D1 in 1/MPa):
    1. Per-layer Shape Factor:
           S_i = A_eff_i / A_free_i,  where A_eff_i = 0.5 * (A_top_i + A_bot_i)
    2. Effective Shear Modulus from laminated series sum:
           1 / K_h = sum_i (t_i / (G * A_eff_i))  =>  G = K_h * sum_i (t_i / A_eff_i)
       So effective macro shear strain is gamma = u_h / T_r, and effective shear stress
       is tau = F_h / A_shear_eq where A_shear_eq = T_r / sum_i(t_i / A_eff_i).
    3. Yeoh 3rd Order (`TB,HYPER,,,3,YEOH`):
           tau(gamma) = 2 * gamma * (C10 + 2*C20*gamma^2 + 3*C30*gamma^4)
       Note: When Prony viscoelasticity is attached in ANSYS, Yeoh defines the INSTANTANEOUS
       modulus G_0, whereas cyclic tests measure the storage modulus G'(omega) at frequency
       omega = 2*pi/T. We automatically scale C10, C20, C30 by G_0 / G'(omega) so the ANSYS
       model reproduces the tested stiffness at the target period T!
    4. Incompressibility Parameter D1 (= 2 / K_bulk) from multi-layer Kelly compression formula:
           E_{c,i}(K_bulk) = 1 / (1 / (6 * G_eff * S_i^2) + 1 / K_bulk)
           1 / K_v(K_bulk) = sum_i (t_i / (E_{c,i}(K_bulk) * A_eff_i))
       Solves K_v(K_bulk) = K_{vc,target} via Brent's method, clamping to physical rubber bounds
       [500, 5000] MPa with explicit diagnostic warning if geometry/taper effects exceed Kelly bounds.
    5. Prony Shear Relaxation (`TB,PRONY,,,n,SHEAR`):
       Matches equivalent viscous damping ratio xi_eq = W_D / (4*pi*W_S) via exact SLS identity
       tan(delta(omega)) = G''(omega) / G'(omega) = 2 * xi_eq at target frequency omega = 2*pi/T.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import brentq, lsq_linear

from elastomeric_vrm.config import Isolator3DParams
from elastomeric_vrm.src.msem_2d import HorizontalMSEM2D


# =============================================================================
# 1. Laminated Elastomer Geometry Definitions (Per-Layer Shape Factor S_i)
# =============================================================================


@dataclass(frozen=True)
class RubberLayer:
    """Single bonded rubber layer between steel plates/shims (units: mm, mm^2)."""

    layer_index: int
    thickness: float        # t_i (mm)
    area_top: float         # A_top_i (mm^2)
    area_bot: float         # A_bot_i (mm^2)
    area_free: float        # A_free_i (mm^2, air-exposed bulge surface)
    label: str = ""

    @property
    def area_eff(self) -> float:
        """Mean single-face bonded area 0.5*(A_top + A_bot)."""
        return 0.5 * (self.area_top + self.area_bot)

    @property
    def shape_factor(self) -> float:
        """Layer shape factor S_i = 0.5*(A_top + A_bot) / A_free."""
        if self.area_free <= 0.0:
            raise ValueError("area_free must be > 0")
        return self.area_eff / self.area_free


@dataclass(frozen=True)
class ElastomerGeometry:
    """Single-layer or multi-layer laminated elastomer geometry."""

    name: str
    layers: Tuple[RubberLayer, ...]
    is_tapered: bool = False

    @property
    def n_layers(self) -> int:
        return len(self.layers)

    @property
    def total_rubber_thickness(self) -> float:
        return float(sum(l.thickness for l in self.layers))

    @property
    def shear_compliance_factor(self) -> float:
        """sum_i (t_i / A_eff_i) [1/mm], so G = K_h * shear_compliance_factor."""
        return float(sum(l.thickness / l.area_eff for l in self.layers))

    @property
    def equiv_area(self) -> float:
        """Equivalent constant area A_eq = T_r / sum_i(t_i / A_eff_i) [mm^2]."""
        return self.total_rubber_thickness / self.shear_compliance_factor

    @property
    def equiv_shape_factor(self) -> float:
        """Series-stiffness-weighted equivalent shape factor S_eff (exact for uniform layers)."""
        # 1 / (S_eff^2 * A_eq / T_r) = sum_i (t_i / (S_i^2 * A_eff_i))
        denom = sum(l.thickness / ((l.shape_factor ** 2) * l.area_eff) for l in self.layers)
        return math.sqrt(self.total_rubber_thickness / (self.equiv_area * denom))


def cylinder_geometry(
    diameter: float,
    layer_thickness: float,
    n_layers: int = 1,
) -> ElastomerGeometry:
    """Solid circular cylinder (single or n_layers laminated with identical rubber layers)."""
    if diameter <= 0.0 or layer_thickness <= 0.0 or n_layers < 1:
        raise ValueError("diameter, layer_thickness must be > 0 and n_layers >= 1")
    area = 0.25 * math.pi * diameter * diameter
    a_free = math.pi * diameter * layer_thickness
    layers = tuple(
        RubberLayer(i + 1, layer_thickness, area, area, a_free, f"Cylinder L{i+1}")
        for i in range(n_layers)
    )
    return ElastomerGeometry(
        name=f"Cylinder (D={diameter:g} mm, {n_layers}x{layer_thickness:g} mm)",
        layers=layers,
        is_tapered=False,
    )


def hollow_cylinder_geometry(
    d_outer: float,
    d_inner: float,
    layer_thickness: float,
    n_layers: int = 1,
    inner_bonded: bool = False,
) -> ElastomerGeometry:
    """Hollow / donut circular bearing (inner_bonded=True if lead core/steel pin blocks inner bulge)."""
    if d_outer <= d_inner or d_inner <= 0.0 or layer_thickness <= 0.0 or n_layers < 1:
        raise ValueError("Require d_outer > d_inner > 0, layer_thickness > 0, n_layers >= 1")
    area = 0.25 * math.pi * (d_outer * d_outer - d_inner * d_inner)
    perim_free = math.pi * d_outer if inner_bonded else math.pi * (d_outer + d_inner)
    a_free = perim_free * layer_thickness
    layers = tuple(
        RubberLayer(i + 1, layer_thickness, area, area, a_free, f"HollowCyl L{i+1}")
        for i in range(n_layers)
    )
    tag = "inner-bonded" if inner_bonded else "inner-free"
    return ElastomerGeometry(
        name=f"Hollow Cylinder (Do={d_outer:g}, Di={d_inner:g} mm, {n_layers}x{layer_thickness:g} mm, {tag})",
        layers=layers,
        is_tapered=False,
    )


def rectangular_geometry(
    width_a: float,
    depth_b: float,
    layer_thickness: float,
    n_layers: int = 1,
) -> ElastomerGeometry:
    """Rectangular elastomer block (single or n_layers laminated)."""
    if width_a <= 0.0 or depth_b <= 0.0 or layer_thickness <= 0.0 or n_layers < 1:
        raise ValueError("width_a, depth_b, layer_thickness must be > 0 and n_layers >= 1")
    area = width_a * depth_b
    a_free = 2.0 * (width_a + depth_b) * layer_thickness
    layers = tuple(
        RubberLayer(i + 1, layer_thickness, area, area, a_free, f"Rect L{i+1}")
        for i in range(n_layers)
    )
    return ElastomerGeometry(
        name=f"Rectangular ({width_a:g}x{depth_b:g} mm, {n_layers}x{layer_thickness:g} mm)",
        layers=layers,
        is_tapered=False,
    )


def frustum_geometry(
    d_top: float,
    d_bot: float,
    layer_thicknesses: Sequence[float],
    shim_thickness: float = 0.0,
) -> ElastomerGeometry:
    """Circular frustum (tapered cone), single-layer or multi-layer laminated with steel shims.

    Example (2-layer frustum with 1 middle steel shim):
        frustum_geometry(d_top=160.0, d_bot=220.0, layer_thicknesses=[12.0, 12.0], shim_thickness=3.0)

    Diameter varies linearly from `d_top` at top (z=0) to `d_bot` at bottom (z=H_total),
    where H_total = sum(layer_thicknesses) + (n_layers - 1) * shim_thickness.
    Each rubber layer i gets its own exact top diameter, bottom diameter, slant area, and S_i!
    """
    if d_top <= 0.0 or d_bot <= 0.0 or not layer_thicknesses:
        raise ValueError("d_top, d_bot must be > 0 and layer_thicknesses non-empty")
    if any(t <= 0.0 for t in layer_thicknesses) or shim_thickness < 0.0:
        raise ValueError("layer thicknesses must be > 0 and shim_thickness >= 0")

    n = len(layer_thicknesses)
    h_total = float(sum(layer_thicknesses)) + max(n - 1, 0) * float(shim_thickness)

    def diam_at(z: float) -> float:
        return d_top + (d_bot - d_top) * (z / h_total)

    layers: List[RubberLayer] = []
    z_cur = 0.0
    for i, t_i in enumerate(layer_thicknesses):
        d1 = diam_at(z_cur)
        d2 = diam_at(z_cur + t_i)
        a_top = 0.25 * math.pi * d1 * d1
        a_bot = 0.25 * math.pi * d2 * d2
        slant = math.hypot(t_i, 0.5 * (d2 - d1))
        a_free = math.pi * 0.5 * (d1 + d2) * slant
        layers.append(
            RubberLayer(
                layer_index=i + 1,
                thickness=float(t_i),
                area_top=a_top,
                area_bot=a_bot,
                area_free=a_free,
                label=f"Frustum L{i+1} (D={d1:.1f}->{d2:.1f} mm)",
            )
        )
        z_cur += float(t_i) + float(shim_thickness)

    taper_ratio = max(d_top, d_bot) / min(d_top, d_bot)
    return ElastomerGeometry(
        name=f"Frustum (D_top={d_top:g}, D_bot={d_bot:g} mm, {n} layers)",
        layers=tuple(layers),
        is_tapered=(taper_ratio > 1.05),
    )


def custom_layers_geometry(
    name: str,
    layer_specs: Sequence[Tuple[float, float, float, float]],
    is_tapered: bool = False,
) -> ElastomerGeometry:
    """Create geometry directly from CAD-measured tuples: (area_top, area_bot, area_free, thickness)."""
    layers = tuple(
        RubberLayer(i + 1, float(t), float(at), float(ab), float(af), f"Custom L{i+1}")
        for i, (at, ab, af, t) in enumerate(layer_specs)
    )
    return ElastomerGeometry(name=name, layers=layers, is_tapered=is_tapered)


# =============================================================================
# 2. Workbench 3D Solid Property Estimator (Yeoh 3rd Order + Prony + Damping)
# =============================================================================


@dataclass(frozen=True)
class WorkbenchSolidMaterialEstimate:
    """Estimated ANSYS Workbench Engineering Data rubber properties (MPa, s)."""

    geometry: ElastomerGeometry
    target_period_sec: float
    target_freq_hz: float
    ref_shear_strain: float

    # Effective cyclic shear properties extracted from VRM-MSEM
    g_eff_mpa: float
    xi_eq: float

    # Yeoh 3rd Order (instantaneous values ready for Workbench when Prony is active)
    yeoh_c10_mpa: float
    yeoh_c20_mpa: float
    yeoh_c30_mpa: float
    yeoh_d1_inv_mpa: float
    k_bulk_mpa: float

    # Yeoh 3rd Order (static / no-Prony values, e.g. when using DMPRAT or Rayleigh damping)
    yeoh_no_prony_c10_mpa: float
    yeoh_no_prony_c20_mpa: float
    yeoh_no_prony_c30_mpa: float

    # Prony Shear Relaxation terms: list of (g_i, tau_i_sec)
    prony_terms: Tuple[Tuple[float, float], ...]
    prony_tan_delta_check: float

    # Alternative simple damping parameters
    rayleigh_beta_sec: float

    # Warnings / engineering advisories
    warnings: Tuple[str, ...]

    def format_korean_table(self) -> str:
        """Render a clear copy-paste guide for ANSYS Workbench Engineering Data."""
        lines = [
            "===========================================================================",
            f"ANSYS Workbench Engineering Data 3D 고무 물성 추정표 (단위: MPa, mm, s)",
            f"  형상: {self.geometry.name}",
            f"  총 고무 두께 T_r = {self.geometry.total_rubber_thickness:.2f} mm, "
            f"유효 단면적 A_eq = {self.geometry.equiv_area:.1f} mm^2, "
            f"유효 형상계수 S_eff = {self.geometry.equiv_shape_factor:.3f}",
            f"  관심 주기 T = {self.target_period_sec:.3f} s (진동수 f = {self.target_freq_hz:.3f} Hz), "
            f"기준 전단변형률 gamma = {self.ref_shear_strain*100:.0f}%",
            "---------------------------------------------------------------------------",
            "[층별 형상계수 상세]",
        ]
        for l in self.geometry.layers:
            lines.append(
                f"  Layer {l.layer_index} ({l.label}): t={l.thickness:.2f} mm, "
                f"A_eff={l.area_eff:.1f} mm^2, A_free={l.area_free:.1f} mm^2 -> S_{l.layer_index} = {l.shape_factor:.3f}"
            )
        lines += [
            "---------------------------------------------------------------------------",
            f"[추출된 거시 물성]  유효 전단탄성계수 G_eff = {self.g_eff_mpa:.4f} MPa,  "
            f"등가감쇠비 xi_eq = {self.xi_eq*100:.2f}% (tan delta = {2*self.xi_eq:.4f})",
            "---------------------------------------------------------------------------",
            "[옵션 A] Yeoh 3rd Order + Prony Shear Relaxation (권장: 3D 솔리드 루프 재현)",
            f"  Hyperelastic -> Yeoh 3rd Order (순간 탄성계수 보정 반영):",
            f"    C10 = {self.yeoh_c10_mpa:.6g} MPa",
            f"    C20 = {self.yeoh_c20_mpa:.6g} MPa",
            f"    C30 = {self.yeoh_c30_mpa:.6g} MPa",
            f"    D1  = {self.yeoh_d1_inv_mpa:.6g} MPa^-1   (K_bulk = {self.k_bulk_mpa:.1f} MPa)",
            f"  Viscoelastic -> Prony Shear Relaxation ({len(self.prony_terms)} terms, "
            f"검산 tan delta = {self.prony_tan_delta_check:.4f}):",
        ]
        for idx, (gi, ti) in enumerate(self.prony_terms, start=1):
            lines.append(f"    Term {idx}: Relative Modulus g_{idx} = {gi:.5f},   Relaxation Time tau_{idx} = {ti:.5g} s")
        lines += [
            "---------------------------------------------------------------------------",
            "[옵션 B] Yeoh 3rd Order + 단순 감쇠 (Prony 미사용 시: DMPRAT / Rayleigh)",
            f"  Yeoh (Prony 없음): C10 = {self.yeoh_no_prony_c10_mpa:.6g}, "
            f"C20 = {self.yeoh_no_prony_c20_mpa:.6g}, C30 = {self.yeoh_no_prony_c30_mpa:.6g} MPa, "
            f"D1 = {self.yeoh_d1_inv_mpa:.6g} MPa^-1",
            f"  Damping: Constant Damping Ratio = {self.xi_eq:.5f}  (또는 Rayleigh beta = {self.rayleigh_beta_sec:.5g} s)",
        ]
        if self.warnings:
            lines.append("---------------------------------------------------------------------------")
            lines.append("[엔지니어링 주의사항]")
            for w in self.warnings:
                lines.append(f"  * {w}")
        lines.append("===========================================================================")
        return "\n".join(lines)

    def to_apdl_material_commands(self, mat_id: int = 1, use_prony: bool = True) -> str:
        """Generate ready-to-paste APDL TB,HYPER (Yeoh) + TB,PRONY commands."""
        c10 = self.yeoh_c10_mpa if use_prony else self.yeoh_no_prony_c10_mpa
        c20 = self.yeoh_c20_mpa if use_prony else self.yeoh_no_prony_c20_mpa
        c30 = self.yeoh_c30_mpa if use_prony else self.yeoh_no_prony_c30_mpa
        lines = [
            f"! --- ANSYS Built-in 3D Rubber Material (mm-tonne-s-N-MPa) ---",
            f"TB, HYPER, {mat_id}, 1, 3, YEOH",
            f"TBDATA, 1, {c10:.8g}, {c20:.8g}, {c30:.8g}, {self.yeoh_d1_inv_mpa:.8g}, 0, 0",
        ]
        if use_prony:
            lines.append(f"TB, PRONY, {mat_id}, , {len(self.prony_terms)}, SHEAR")
            for idx, (gi, ti) in enumerate(self.prony_terms, start=1):
                lines.append(f"TBDATA, {2*idx - 1}, {gi:.8g}, {ti:.8g}")
        else:
            lines.append(f"MP, DMPR, {mat_id}, {self.xi_eq:.8g}")
        return "\n".join(lines)


def _solve_prony_terms(
    xi_eq: float, target_period_sec: float, n_prony: int = 1
) -> Tuple[Tuple[Tuple[float, float], ...], float, float]:
    """Solve Prony (g_i, tau_i) matching tan(delta(omega)) = 2*xi_eq exactly at omega = 2*pi/T.

    Returns:
        (prony_terms, tan_delta_achieved, storage_ratio_Gprime_over_G0)
    """
    if target_period_sec <= 0.0:
        raise ValueError("target_period_sec must be > 0")
    omega = 2.0 * math.pi / target_period_sec
    target_tan_d = max(1.0e-4, min(2.0 * xi_eq, 1.2))

    if n_prony == 1:
        tau1 = 1.0 / omega
        # Exact closed-form: tan(delta) = g1 / (2 - g1) = target_tan_d => g1 = 2*td / (1 + td)
        g1 = (2.0 * target_tan_d) / (1.0 + target_tan_d)
        g1 = min(g1, 0.85)
        storage_ratio = 1.0 - 0.5 * g1
        tan_d = (0.5 * g1) / storage_ratio
        return ((g1, tau1),), tan_d, storage_ratio

    # Broadband 3-term Prony spaced by decades around 1/omega
    taus = (0.1 / omega, 1.0 / omega, 10.0 / omega) if n_prony == 3 else tuple(
        (10.0 ** k) / omega for k in np.linspace(-1.0, 1.0, n_prony)
    )

    def prony_response(g_each: float) -> Tuple[float, float]:
        g_sum = g_each * len(taus)
        g_prime = 1.0 - g_sum
        g_double = 0.0
        for tau in taus:
            wt = omega * tau
            wt2 = wt * wt
            g_prime += g_each * wt2 / (1.0 + wt2)
            g_double += g_each * wt / (1.0 + wt2)
        return g_prime, g_double

    max_g_each = 0.85 / len(taus)
    gp_hi, gd_hi = prony_response(max_g_each)
    if gd_hi / max(gp_hi, 1.0e-9) <= target_tan_d:
        g_opt = max_g_each
    else:
        g_opt = brentq(
            lambda g: prony_response(g)[1] / prony_response(g)[0] - target_tan_d,
            1.0e-8,
            max_g_each,
            xtol=1.0e-12,
        )
    gp, gd = prony_response(g_opt)
    terms = tuple((g_opt, t) for t in taus)
    return terms, gd / gp, gp


def estimate_workbench_solid_material(
    params: Isolator3DParams,
    geometry: ElastomerGeometry,
    target_period_sec: float = 2.0,
    ref_shear_strain: float = 1.0,
    n_prony: int = 1,
    k_bulk_bounds_mpa: Tuple[float, float] = (500.0, 5000.0),
    default_k_bulk_mpa: float = 2000.0,
) -> WorkbenchSolidMaterialEstimate:
    """Convert fitted VRM-MSEM 3D isolator parameters + geometry into Workbench Yeoh + Prony inputs.

    Args:
        params:            Calibrated Isolator3DParams (units: mm, N).
        geometry:          Single- or multi-layer ElastomerGeometry (e.g. cylinder, frustum, rect).
        target_period_sec: Dominant vibration/seismic period T = 1/f (seconds).
        ref_shear_strain:  Reference shear strain gamma_ref = u_max / T_r (e.g. 1.0 = 100%).
        n_prony:           Number of Prony shear terms (1 = peak at T; 3 = broadband around T).
    """
    params.validate()
    if ref_shear_strain <= 0.0:
        raise ValueError("ref_shear_strain must be > 0")

    warnings: List[str] = []
    t_r = geometry.total_rubber_thickness
    a_eq = geometry.equiv_area
    u_ref = ref_shear_strain * t_r

    # 1. Generate stabilized horizontal cyclic loop at u_ref from fitted MSEM
    n_pts = 200
    phase = np.linspace(0.0, 4.0 * math.pi, 2 * n_pts + 1)
    u_cyc = u_ref * np.sin(phase)
    msem = HorizontalMSEM2D(params.horizontal)
    f_cyc, _ = msem.run_history(u_cyc)
    u_s = u_cyc[n_pts:]
    f_s = f_cyc[n_pts:, 0]

    # Effective shear stiffness K_eff & equivalent viscous damping xi_eq at gamma = ref_shear_strain
    f_max = float(np.max(f_s))
    f_min = float(np.min(f_s))
    u_max = float(np.max(u_s))
    u_min = float(np.min(u_s))
    k_h_eff = (f_max - f_min) / max(u_max - u_min, 1.0e-9)
    g_eff_mpa = k_h_eff * geometry.shear_compliance_factor

    w_d = float(np.trapezoid(f_s, u_s))
    w_s = 0.5 * k_h_eff * (0.5 * (u_max - u_min)) ** 2
    xi_eq = max(0.005, min(w_d / max(4.0 * math.pi * w_s, 1.0e-9), 0.35))

    # 2. Fit Yeoh 3rd Order backbone tau(gamma) = 2*gamma*(C10 + 2*C20*gamma^2 + 3*C30*gamma^4)
    #    Extract clean monotonic backbone from MSEM midpoint curve:
    #    f_mid(u) = kh_b * u + 2 * beta1_h * sinh(beta2_h * u)  + elastic secant blend
    #    Use midpoint between upper and lower branches of the stabilized loop at gamma in [0.05, 1.25]*gamma_ref
    gammas = np.linspace(0.05 * ref_shear_strain, 1.2 * ref_shear_strain, 40)
    h = params.horizontal
    u_grid = gammas * t_r
    # Steady-state backbone average of loading & unloading MSEM branches equals kh_b*u + 2*beta1*sinh(beta2*u)
    # plus initial hysteretic transition contribution at small strain: evaluate directly from MSEM peak envelope!
    tau_backbone = np.empty_like(gammas)
    for idx, u_amp in enumerate(u_grid):
        # Secant peak force at amplitude u_amp
        f_pk = h.kh_b * u_amp + h.fh_0 * (1.0 - math.exp(-min(h.alpha_h * u_amp, 50.0)))
        if h.beta1_h > 0.0 and h.beta2_h > 0.0:
            x_h = min(h.beta2_h * u_amp, 20.0)
            f_pk += h.beta1_h * (math.exp(x_h) - math.exp(-x_h))
        tau_backbone[idx] = f_pk / a_eq

    # Constrained linear least squares: C10 > 0, C20 free (often slightly negative), C30 >= 0
    design = np.column_stack(
        (2.0 * gammas, 4.0 * (gammas ** 3), 6.0 * (gammas ** 5))
    )
    lsq = lsq_linear(
        design,
        tau_backbone,
        bounds=([1.0e-4, -10.0 * g_eff_mpa, 0.0], [100.0 * g_eff_mpa, 10.0 * g_eff_mpa, 100.0 * g_eff_mpa]),
    )
    c10_stat, c20_stat, c30_stat = (float(lsq.x[0]), float(lsq.x[1]), float(lsq.x[2]))

    # 3. Solve Prony terms and adjust Yeoh to instantaneous stiffness (G_0 = G' / storage_ratio)
    prony_terms, tan_d_check, storage_ratio = _solve_prony_terms(
        xi_eq, target_period_sec=target_period_sec, n_prony=n_prony
    )
    inst_scale = 1.0 / max(storage_ratio, 0.2)
    c10_inst = c10_stat * inst_scale
    c20_inst = c20_stat * inst_scale
    c30_inst = c30_stat * inst_scale

    # 4. Solve K_bulk -> D1 = 2 / K_bulk from multi-layer series Kelly compression stiffness
    k_vc_target = params.vertical.kv_bc

    def kv_from_kbulk(k_bulk: float) -> float:
        comp_sum = 0.0
        for layer in geometry.layers:
            s_i = layer.shape_factor
            ec_incomp = 6.0 * g_eff_mpa * (s_i * s_i)
            ec_i = 1.0 / (1.0 / ec_incomp + 1.0 / k_bulk)
            comp_sum += layer.thickness / (ec_i * layer.area_eff)
        return 1.0 / comp_sum

    kb_lo, kb_hi = k_bulk_bounds_mpa
    kv_lo = kv_from_kbulk(kb_lo)
    kv_hi = kv_from_kbulk(kb_hi)

    if k_vc_target <= kv_lo:
        k_bulk = kb_lo
        warnings.append(
            f"목표 수직 압축강성({k_vc_target:.0f} N/mm)이 Kelly 공식 하한({kv_lo:.0f} N/mm)보다 낮아 "
            f"K_bulk={kb_lo:.0f} MPa로 제한했습니다. Workbench에서 3D 정적 1회 해석 후 D1/C10을 보정하세요."
        )
    elif k_vc_target >= kv_hi:
        k_bulk = kb_hi
        warnings.append(
            f"목표 수직 압축강성({k_vc_target:.0f} N/mm)이 Kelly 공식 상한({kv_hi:.0f} N/mm)보다 높아 "
            f"K_bulk={kb_hi:.0f} MPa로 제한했습니다. 형상계수 S 또는 C10을 확인하세요."
        )
    else:
        k_bulk = float(brentq(lambda kb: kv_from_kbulk(kb) - k_vc_target, kb_lo, kb_hi, xtol=1.0e-6))

    d1_inv_mpa = 2.0 / k_bulk

    # Physical advisories
    if geometry.is_tapered:
        warnings.append(
            "원뿔대/테이퍼 형상은 압축 시 내부 전단이 혼재되어 Kelly 공식 오차가 15~30% 발생할 수 있습니다. "
            "본 값을 초기값으로 3D 정적 해석 1회 수행 후 C10/D1을 비례 보정하는 것을 권장합니다."
        )
    if params.vertical.kv_bc > 2.5 * params.vertical.kv_bt:
        warnings.append(
            f"수직 압축/인장 강성비가 {params.vertical.kv_bc/params.vertical.kv_bt:.1f}배로 매우 큽니다. "
            "ANSYS 기본 Yeoh 3D 솔리드는 인장 캐비테이션 연화를 자동 표현하지 못하므로, "
            "인장 거동이 중요하면 USER300 또는 COMBIN39+COMBIN14 조합을 함께 고려하세요."
        )

    omega = 2.0 * math.pi / target_period_sec
    rayleigh_beta = (2.0 * xi_eq) / omega

    return WorkbenchSolidMaterialEstimate(
        geometry=geometry,
        target_period_sec=target_period_sec,
        target_freq_hz=1.0 / target_period_sec,
        ref_shear_strain=ref_shear_strain,
        g_eff_mpa=g_eff_mpa,
        xi_eq=xi_eq,
        yeoh_c10_mpa=c10_inst,
        yeoh_c20_mpa=c20_inst,
        yeoh_c30_mpa=c30_inst,
        yeoh_d1_inv_mpa=d1_inv_mpa,
        k_bulk_mpa=k_bulk,
        yeoh_no_prony_c10_mpa=c10_stat,
        yeoh_no_prony_c20_mpa=c20_stat,
        yeoh_no_prony_c30_mpa=c30_stat,
        prony_terms=prony_terms,
        prony_tan_delta_check=tan_d_check,
        rayleigh_beta_sec=rayleigh_beta,
        warnings=tuple(warnings),
    )
