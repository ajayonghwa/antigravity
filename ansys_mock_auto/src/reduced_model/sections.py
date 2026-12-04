"""Parametric beam cross-section library (CTUBE, CSOLID, RECT, HREC, ASEC) & B-Rep scanner.

Maps physical section dimensions (e.g., ``CTUBE`` inner/outer radii ``R_in``,
``R_out`` in mm) deterministically to ``BeamSectionProps`` (A, Iyy, Izz, J,
Timoshenko shear factors) and ANSYS ``SECTYPE``/``SECDATA`` arguments.

Also scans multiple Z-elevations inside each 3D solid slice to extract realistic
physical tuning bounds ``[min, max]`` and automatically flag small-attachment
outlier spikes (e.g., lifting lugs or side brackets) for human/LLM review.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal

import cadquery as cq
import numpy as np
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps

from .extractor import estimate_z_cross_section_props
from .models import BeamSectionProps

SectionType = Literal["CTUBE", "CSOLID", "RECT", "HREC", "ASEC"]
VALID_SECTION_TYPES: tuple[str, ...] = ("CTUBE", "CSOLID", "RECT", "HREC", "ASEC")


@dataclass(frozen=True)
class ParametricSectionSpec:
    """Parametric beam cross-section with explicit physical tuning bounds (mm)."""

    section_type: SectionType
    params: dict[str, float]
    param_bounds: dict[str, tuple[float, float]]
    # Optional baseline numerical properties (required when section_type == "ASEC")
    asec_base: dict[str, float] = field(default_factory=dict)
    include_shear_deformation: bool = True
    scan_stats: dict[str, Any] = field(default_factory=dict)
    outlier_warnings: list[str] = field(default_factory=list)
    note: str = ""

    def to_beam_section_props(self, poissons_ratio: float = 0.3) -> BeamSectionProps:
        """Compute exact structural section properties (A, Iyy, Izz, J) from physical dims."""
        st = self.section_type
        p = self.params
        shear = self.include_shear_deformation

        if st == "CTUBE":
            r_in = max(float(p["R_in"]), 0.0)
            r_out = max(float(p["R_out"]), r_in + 0.5)
            area = math.pi * (r_out**2 - r_in**2)
            i_val = 0.25 * math.pi * (r_out**4 - r_in**4)
            j_val = 0.5 * math.pi * (r_out**4 - r_in**4)
            kappa: float | None = None
            if shear:
                m = r_in / r_out
                m2 = m * m
                nu = poissons_ratio
                # Cowper's exact Timoshenko shear coefficient for hollow circular cross-section
                kappa = (6.0 * (1.0 + nu) * ((1.0 + m2) ** 2)) / (
                    (7.0 + 6.0 * nu) * ((1.0 + m2) ** 2) + (20.0 + 12.0 * nu) * m2
                )
            return BeamSectionProps(
                area_mm2=area,
                iyy_mm4=i_val,
                izz_mm4=i_val,
                j_mm4=j_val,
                iyz_mm4=0.0,
                shear_coeff_y=kappa,
                shear_coeff_z=kappa,
            )

        if st == "CSOLID":
            r_out = max(float(p["R_out"]), 0.5)
            area = math.pi * (r_out**2)
            i_val = 0.25 * math.pi * (r_out**4)
            j_val = 0.5 * math.pi * (r_out**4)
            kappa = (6.0 * (1.0 + poissons_ratio)) / (7.0 + 6.0 * poissons_ratio) if shear else None
            return BeamSectionProps(
                area_mm2=area,
                iyy_mm4=i_val,
                izz_mm4=i_val,
                j_mm4=j_val,
                iyz_mm4=0.0,
                shear_coeff_y=kappa,
                shear_coeff_z=kappa,
            )

        if st == "RECT":
            # B along beam local y (+X), H along beam local z (+Y)
            b = max(float(p["B"]), 0.5)
            h = max(float(p["H"]), 0.5)
            area = b * h
            iyy = b * (h**3) / 12.0
            izz = h * (b**3) / 12.0
            a_long, b_short = (b, h) if b >= h else (h, b)
            ratio = b_short / a_long
            j_val = a_long * (b_short**3) * (1.0 / 3.0 - 0.21 * ratio * (1.0 - (ratio**4) / 12.0))
            kappa = (5.0 / 6.0) if shear else None
            return BeamSectionProps(
                area_mm2=area,
                iyy_mm4=iyy,
                izz_mm4=izz,
                j_mm4=max(j_val, 1e-3),
                iyz_mm4=0.0,
                shear_coeff_y=kappa,
                shear_coeff_z=kappa,
            )

        if st == "HREC":
            b = max(float(p["B"]), 2.0)
            h = max(float(p["H"]), 2.0)
            t = min(max(float(p["t"]), 0.2), 0.45 * min(b, h))
            b_in = max(b - 2.0 * t, 0.1)
            h_in = max(h - 2.0 * t, 0.1)
            area = b * h - b_in * h_in
            iyy = (b * (h**3) - b_in * (h_in**3)) / 12.0
            izz = (h * (b**3) - h_in * (b_in**3)) / 12.0
            # Bredt thin-walled closed box torsion formula
            j_val = (2.0 * t * ((b - t) ** 2) * ((h - t) ** 2)) / max((b - t) + (h - t), 1e-6)
            kappa = 0.5 if shear else None
            return BeamSectionProps(
                area_mm2=area,
                iyy_mm4=iyy,
                izz_mm4=izz,
                j_mm4=max(j_val, 1e-3),
                iyz_mm4=0.0,
                shear_coeff_y=kappa,
                shear_coeff_z=kappa,
            )

        if st == "ASEC":
            base_a = float(self.asec_base.get("area_mm2", 1000.0))
            base_iyy = float(self.asec_base.get("iyy_mm4", 1e5))
            base_izz = float(self.asec_base.get("izz_mm4", 1e5))
            base_j = float(self.asec_base.get("j_mm4", 1e5))
            s_a = float(p.get("scale_a", 1.0))
            s_iyy = float(p.get("scale_iyy", 1.0))
            s_izz = float(p.get("scale_izz", 1.0))
            s_j = float(p.get("scale_j", 1.0))
            kappa = (5.0 / 6.0) if shear else None
            return BeamSectionProps(
                area_mm2=base_a * s_a,
                iyy_mm4=base_iyy * s_iyy,
                izz_mm4=base_izz * s_izz,
                j_mm4=base_j * s_j,
                iyz_mm4=0.0,
                shear_coeff_y=kappa,
                shear_coeff_z=kappa,
            )

        raise ValueError(f"Unsupported section_type: {st!r}")

    def apdl_secdata_args(self) -> tuple[float, ...]:
        """Return exact positional numeric arguments for ANSYS ``SECDATA``."""
        st = self.section_type
        p = self.params
        if st == "CTUBE":
            r_in = max(float(p["R_in"]), 0.0)
            r_out = max(float(p["R_out"]), r_in + 0.5)
            return (round(r_in, 6), round(r_out, 6))
        if st == "CSOLID":
            return (round(max(float(p["R_out"]), 0.5), 6),)
        if st == "RECT":
            return (round(max(float(p["B"]), 0.5), 6), round(max(float(p["H"]), 0.5), 6))
        if st == "HREC":
            b = round(max(float(p["B"]), 2.0), 6)
            h = round(max(float(p["H"]), 2.0), 6)
            t = round(min(max(float(p["t"]), 0.2), 0.45 * min(b, h)), 6)
            return (b, h, t, t, t, t)
        props = self.to_beam_section_props()
        return (
            round(props.area_mm2, 6),
            round(props.iyy_mm4, 6),
            0.0,
            round(props.izz_mm4, 6),
            0.0,
            round(props.j_mm4, 6),
        )

    def with_updated_params(
        self,
        new_params: dict[str, float],
        new_bounds: dict[str, tuple[float, float]] | None = None,
        note: str | None = None,
    ) -> "ParametricSectionSpec":
        """Return a physically validated copy with updated parameter values/bounds."""
        merged_p = dict(self.params)
        merged_p.update({k: float(v) for k, v in new_params.items()})
        merged_b = dict(self.param_bounds)
        if new_bounds:
            merged_b.update({k: (float(v[0]), float(v[1])) for k, v in new_bounds.items()})

        validate_parametric_section(self.section_type, merged_p, merged_b)
        return ParametricSectionSpec(
            section_type=self.section_type,
            params=merged_p,
            param_bounds=merged_b,
            asec_base=dict(self.asec_base),
            include_shear_deformation=self.include_shear_deformation,
            scan_stats=dict(self.scan_stats),
            outlier_warnings=list(self.outlier_warnings),
            note=self.note if note is None else note,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "section_type": self.section_type,
            "params": dict(self.params),
            "param_bounds": {k: [float(v[0]), float(v[1])] for k, v in self.param_bounds.items()},
            "asec_base": dict(self.asec_base),
            "include_shear_deformation": self.include_shear_deformation,
            "scan_stats": dict(self.scan_stats),
            "outlier_warnings": list(self.outlier_warnings),
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ParametricSectionSpec":
        return cls(
            section_type=data["section_type"],
            params={k: float(v) for k, v in data["params"].items()},
            param_bounds={k: (float(v[0]), float(v[1])) for k, v in data["param_bounds"].items()},
            asec_base={k: float(v) for k, v in data.get("asec_base", {}).items()},
            include_shear_deformation=bool(data.get("include_shear_deformation", True)),
            scan_stats=dict(data.get("scan_stats", {})),
            outlier_warnings=list(data.get("outlier_warnings", [])),
            note=str(data.get("note", "")),
        )


def validate_parametric_section(
    section_type: str,
    params: dict[str, float],
    bounds: dict[str, tuple[float, float]] | None = None,
) -> None:
    """Validate physical feasibility of section parameters & bounds."""
    if section_type not in VALID_SECTION_TYPES:
        raise ValueError(f"Unsupported section_type {section_type!r}; expected one of {VALID_SECTION_TYPES}.")
    if bounds:
        for pname, (lo, hi) in bounds.items():
            if lo > hi:
                raise ValueError(f"Invalid bounds for {pname}: min ({lo}) > max ({hi}).")

    if section_type == "CTUBE":
        r_in = float(params["R_in"])
        r_out = float(params["R_out"])
        if r_in < 0.0:
            raise ValueError(f"CTUBE R_in must be >= 0 (got {r_in}).")
        if r_out <= r_in:
            raise ValueError(f"CTUBE requires R_out > R_in (got R_in={r_in}, R_out={r_out}).")
    elif section_type == "CSOLID":
        if float(params["R_out"]) <= 0.0:
            raise ValueError(f"CSOLID R_out must be > 0 (got {params['R_out']}).")
    elif section_type == "RECT":
        if float(params["B"]) <= 0.0 or float(params["H"]) <= 0.0:
            raise ValueError(f"RECT requires B > 0 and H > 0 (got {params}).")
    elif section_type == "HREC":
        b, h, t = float(params["B"]), float(params["H"]), float(params["t"])
        if b <= 0.0 or h <= 0.0 or t <= 0.0 or 2.0 * t >= min(b, h):
            raise ValueError(f"HREC requires B,H,t > 0 and 2*t < min(B,H) (got {params}).")


def _sample_horizontal_section_metrics(
    slice_solid: cq.Shape,
    z_eval: float,
    slab_t: float,
) -> dict[str, Any] | None:
    """Intersect slice with a thin horizontal slab at ``z_eval`` and measure radial & box metrics."""
    bb = slice_solid.BoundingBox()
    margin = max(bb.xlen, bb.ylen, 10.0) * 0.5 + 10.0
    cx0 = 0.5 * (bb.xmin + bb.xmax)
    cy0 = 0.5 * (bb.ymin + bb.ymax)

    slab = (
        cq.Workplane("XY")
        .transformed(offset=(cx0, cy0, z_eval))
        .box(bb.xlen + 2.0 * margin, bb.ylen + 2.0 * margin, slab_t, centered=(True, True, True))
        .val()
    )
    cut = slice_solid.intersect(slab)
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(cut.wrapped, props)
    vol = float(props.Mass())
    if vol <= 1e-9:
        return None

    area = vol / slab_t
    cog = props.CentreOfMass()
    cx, cy = float(cog.X()), float(cog.Y())

    cbb = cut.BoundingBox()
    width_x = max(float(cbb.xlen), 1e-6)
    height_y = max(float(cbb.ylen), 1e-6)

    # Extract planar top face(s) of the thin slab to inspect outer/inner wires accurately
    outer_radii: list[float] = []
    inner_radii: list[float] = []
    has_inner_wire = False

    try:
        top_faces = [
            f
            for f in cut.Faces()
            if abs(f.Center().z - (z_eval + 0.5 * slab_t)) < slab_t * 0.35
        ]
        for face in top_faces:
            ow = face.outerWire()
            for e in ow.Edges():
                for frac in (0.0, 0.25, 0.5, 0.75):
                    pt = e.positionAt(frac)
                    outer_radii.append(math.hypot(pt.x - cx, pt.y - cy))
            for iw in face.innerWires():
                has_inner_wire = True
                for e in iw.Edges():
                    for frac in (0.0, 0.25, 0.5, 0.75):
                        pt = e.positionAt(frac)
                        inner_radii.append(math.hypot(pt.x - cx, pt.y - cy))
    except Exception:
        pass

    if not outer_radii:
        outer_radii = [0.5 * width_x, 0.5 * height_y]

    r_out_max = float(max(outer_radii))
    r_out_med = float(np.median(outer_radii))
    r_out_p90 = float(np.percentile(outer_radii, 90))
    r_in_med = float(np.median(inner_radii)) if inner_radii else 0.0
    r_in_min = float(min(inner_radii)) if inner_radii else 0.0
    r_in_max = float(max(inner_radii)) if inner_radii else 0.0

    # Area-equivalent outer radius given inner radius
    r_out_area_eq = math.sqrt(max(r_in_med**2 + area / math.pi, 1e-6))

    # Shape circularity & rectangularity indicators for 'auto' type classification
    circularity_area = area / max(math.pi * (r_out_med**2 - r_in_med**2), 1e-6)
    rect_fill = area / max(width_x * height_y, 1e-6)

    return {
        "z": z_eval,
        "area": area,
        "width_x": width_x,
        "height_y": height_y,
        "has_inner_wire": has_inner_wire,
        "r_in_min": r_in_min,
        "r_in_med": r_in_med,
        "r_in_max": r_in_max,
        "r_out_med": r_out_med,
        "r_out_p90": r_out_p90,
        "r_out_max": r_out_max,
        "r_out_area_eq": r_out_area_eq,
        "circularity_area": circularity_area,
        "rect_fill": rect_fill,
    }


def _check_outlier_spike(
    name: str,
    raw_min: float,
    raw_max: float,
    p10: float,
    p90: float,
    median: float,
) -> list[str]:
    warnings: list[str] = []
    p90_jump = (raw_max - p90) / p90 if p90 > 1e-6 else 0.0
    med_jump = (raw_max - median) / median if median > 1e-6 else 0.0
    if p90_jump > 0.12 or med_jump > 0.15:
        warnings.append(
            f"[소형 돌출부/러그 의심] {name} raw_max={raw_max:.2f} mm vs P90={p90:.2f} mm "
            f"(median={median:.2f} mm). 작은 부속품 영향이면 수동 또는 Local LLM으로 상한을 보정하세요."
        )
    if median > 1e-6 and p10 > 1e-6 and (p10 - raw_min) / p10 > 0.12:
        warnings.append(
            f"[국부 노치/홈 의심] {name} raw_min={raw_min:.2f} mm vs P10={p10:.2f} mm "
            f"(median={median:.2f} mm)."
        )
    return warnings


def scan_slice_parametric_section(
    slice_solid: cq.Shape,
    *,
    z_min: float,
    z_max: float,
    section_type: SectionType | Literal["auto"] = "auto",
    n_samples: int = 12,
    include_shear_deformation: bool = True,
) -> ParametricSectionSpec:
    """Scan ``n_samples`` elevations across a Z-slice to infer section type and physical bounds."""
    height = max(z_max - z_min, 1e-3)
    slab_t = max(min(height * 0.02, 0.8), 0.1)
    n_pts = max(int(n_samples), 3)
    # Sample from 5% to 95% of slice height to avoid exact boundary face tangencies
    z_vals = np.linspace(z_min + 0.05 * height, z_max - 0.05 * height, n_pts)

    samples: list[dict[str, Any]] = []
    for z_ev in z_vals:
        m = _sample_horizontal_section_metrics(slice_solid, float(z_ev), slab_t)
        if m is not None:
            samples.append(m)

    base_props = estimate_z_cross_section_props(
        slice_solid,
        z_min=z_min,
        z_max=z_max,
        include_shear_deformation=include_shear_deformation,
    )
    asec_base = {
        "area_mm2": base_props.area_mm2,
        "iyy_mm4": base_props.iyy_mm4,
        "izz_mm4": base_props.izz_mm4,
        "j_mm4": base_props.j_mm4,
    }

    if not samples:
        return ParametricSectionSpec(
            section_type="ASEC",
            params={"scale_iyy": 1.0, "scale_izz": 1.0, "scale_j": 1.0, "scale_a": 1.0},
            param_bounds={
                "scale_iyy": (0.2, 4.0),
                "scale_izz": (0.2, 4.0),
                "scale_j": (0.2, 4.0),
                "scale_a": (0.2, 4.0),
            },
            asec_base=asec_base,
            include_shear_deformation=include_shear_deformation,
            note="단면 스캔 샘플 부족으로 ASEC 폴백 적용",
        )

    # Auto-classify section type if requested
    resolved_type: SectionType
    if section_type == "auto":
        hollow_frac = sum(1 for s in samples if s["has_inner_wire"]) / len(samples)
        med_circ = float(np.median([s["circularity_area"] for s in samples]))
        med_rect = float(np.median([s["rect_fill"] for s in samples]))
        med_aspect = float(
            np.median([min(s["width_x"], s["height_y"]) / max(s["width_x"], s["height_y"]) for s in samples])
        )
        if hollow_frac >= 0.5 and 0.80 <= med_circ <= 1.25 and med_aspect >= 0.85:
            resolved_type = "CTUBE"
        elif hollow_frac < 0.5 and 0.88 <= med_circ <= 1.12 and med_aspect >= 0.90:
            resolved_type = "CSOLID"
        elif hollow_frac < 0.5 and med_rect >= 0.92:
            resolved_type = "RECT"
        elif hollow_frac >= 0.5 and med_rect < 0.85 and med_circ < 0.80:
            resolved_type = "HREC"
        else:
            resolved_type = "ASEC"
    else:
        resolved_type = section_type

    warnings: list[str] = []
    scan_stats: dict[str, Any] = {"n_samples": len(samples), "z_range_mm": [round(z_min, 3), round(z_max, 3)]}

    def _safe_span(lo: float, hi: float, pad_ratio: float = 0.02) -> tuple[float, float]:
        if hi - lo < max(abs(lo) * 1e-3, 0.2):
            pad = max(abs(lo) * pad_ratio, 0.5)
            return (round(max(0.0, lo - pad), 4), round(hi + pad, 4))
        return (round(max(0.0, lo), 4), round(hi, 4))

    if resolved_type == "CTUBE":
        r_in_arr = np.array([s["r_in_med"] for s in samples], dtype=float)
        r_in_mins = np.array([s["r_in_min"] for s in samples], dtype=float)
        r_in_maxs = np.array([s["r_in_max"] for s in samples], dtype=float)
        r_out_meds = np.array([s["r_out_med"] for s in samples], dtype=float)
        r_out_maxs = np.array([s["r_out_max"] for s in samples], dtype=float)
        r_out_p90s = np.array([s["r_out_p90"] for s in samples], dtype=float)

        rin_lo, rin_hi = float(np.min(r_in_mins)), float(np.max(r_in_maxs))
        rin_init = float(np.median(r_in_arr))
        rin_p10, rin_p90 = float(np.percentile(r_in_arr, 10)), float(np.percentile(r_in_arr, 90))

        # Raw outer radius includes any local lug/attachment spikes; P90 reflects main cylinder!
        rout_lo = float(np.min(r_out_meds))
        rout_hi = float(np.max(r_out_maxs))
        rout_init = float(np.median(r_out_meds))
        rout_p10 = float(np.percentile(r_out_meds, 10))
        rout_p90 = float(np.percentile(r_out_p90s, 90))

        # Guarantee physical validity R_out > R_in
        if rout_init <= rin_init + 0.5:
            rout_init = rin_init + max(float(np.median([s["r_out_area_eq"] for s in samples])) - rin_init, 1.0)
        rout_lo = max(rout_lo, rin_init + 0.5) if rout_lo <= rin_lo else rout_lo
        rout_hi = max(rout_hi, rout_init + 0.5)

        warnings.extend(_check_outlier_spike("R_out", rout_lo, rout_hi, rout_p10, rout_p90, rout_init))
        warnings.extend(_check_outlier_spike("R_in", rin_lo, rin_hi, rin_p10, rin_p90, rin_init))

        scan_stats.update(
            {
                "R_in_median": round(rin_init, 3),
                "R_in_p10_p90": [round(rin_p10, 3), round(rin_p90, 3)],
                "R_out_median": round(rout_init, 3),
                "R_out_p10_p90": [round(rout_p10, 3), round(rout_p90, 3)],
                "R_out_raw_max": round(rout_hi, 3),
            }
        )
        return ParametricSectionSpec(
            section_type="CTUBE",
            params={"R_in": round(rin_init, 4), "R_out": round(rout_init, 4)},
            param_bounds={
                "R_in": _safe_span(rin_lo, rin_hi),
                "R_out": _safe_span(rout_lo, rout_hi),
            },
            asec_base=asec_base,
            include_shear_deformation=include_shear_deformation,
            scan_stats=scan_stats,
            outlier_warnings=warnings,
            note=f"CTUBE 다점 스캔({len(samples)}개 높이): R_in≈{rin_init:.2f}, R_out≈{rout_init:.2f} mm (P90={rout_p90:.2f}, raw_max={rout_hi:.2f})",
        )

    if resolved_type == "CSOLID":
        r_meds = np.array([s["r_out_med"] for s in samples], dtype=float)
        r_maxs = np.array([s["r_out_max"] for s in samples], dtype=float)
        r_p90s = np.array([s["r_out_p90"] for s in samples], dtype=float)
        r_init = float(np.median(r_meds))
        r_lo, r_hi = float(np.min(r_meds)), float(np.max(r_maxs))
        r_p10, r_p90 = float(np.percentile(r_meds, 10)), float(np.percentile(r_p90s, 90))
        warnings.extend(_check_outlier_spike("R_out", r_lo, r_hi, r_p10, r_p90, r_init))
        scan_stats.update({"R_out_median": round(r_init, 3), "R_out_p10_p90": [round(r_p10, 3), round(r_p90, 3)]})
        return ParametricSectionSpec(
            section_type="CSOLID",
            params={"R_out": round(r_init, 4)},
            param_bounds={"R_out": _safe_span(r_lo, r_hi)},
            asec_base=asec_base,
            include_shear_deformation=include_shear_deformation,
            scan_stats=scan_stats,
            outlier_warnings=warnings,
            note=f"CSOLID 다점 스캔({len(samples)}개 높이): R_out≈{r_init:.2f} mm",
        )

    if resolved_type == "RECT":
        bs = np.array([s["width_x"] for s in samples], dtype=float)
        hs = np.array([s["height_y"] for s in samples], dtype=float)
        b_init, h_init = float(np.median(bs)), float(np.median(hs))
        b_lo, b_hi = float(np.min(bs)), float(np.max(bs))
        h_lo, h_hi = float(np.min(hs)), float(np.max(hs))
        warnings.extend(
            _check_outlier_spike("B", b_lo, b_hi, float(np.percentile(bs, 10)), float(np.percentile(bs, 90)), b_init)
        )
        warnings.extend(
            _check_outlier_spike("H", h_lo, h_hi, float(np.percentile(hs, 10)), float(np.percentile(hs, 90)), h_init)
        )
        scan_stats.update({"B_median": round(b_init, 3), "H_median": round(h_init, 3)})
        return ParametricSectionSpec(
            section_type="RECT",
            params={"B": round(b_init, 4), "H": round(h_init, 4)},
            param_bounds={"B": _safe_span(b_lo, b_hi), "H": _safe_span(h_lo, h_hi)},
            asec_base=asec_base,
            include_shear_deformation=include_shear_deformation,
            scan_stats=scan_stats,
            outlier_warnings=warnings,
            note=f"RECT 다점 스캔({len(samples)}개 높이): B≈{b_init:.2f}, H≈{h_init:.2f} mm",
        )

    if resolved_type == "HREC":
        bs = np.array([s["width_x"] for s in samples], dtype=float)
        hs = np.array([s["height_y"] for s in samples], dtype=float)
        areas = np.array([s["area"] for s in samples], dtype=float)
        b_init, h_init = float(np.median(bs)), float(np.median(hs))
        a_med = float(np.median(areas))
        # Solve 4 t^2 - 2(B+H) t + A = 0 for effective wall thickness t
        disc = max((b_init + h_init) ** 2 - 4.0 * a_med, 0.0)
        t_init = max(0.25 * ((b_init + h_init) - math.sqrt(disc)), 0.5)
        t_init = min(t_init, 0.4 * min(b_init, h_init))
        return ParametricSectionSpec(
            section_type="HREC",
            params={"B": round(b_init, 4), "H": round(h_init, 4), "t": round(t_init, 4)},
            param_bounds={
                "B": _safe_span(float(np.min(bs)), float(np.max(bs))),
                "H": _safe_span(float(np.min(hs)), float(np.max(hs))),
                "t": (round(max(0.5, t_init * 0.5), 4), round(min(t_init * 1.5, 0.45 * min(b_init, h_init)), 4)),
            },
            asec_base=asec_base,
            include_shear_deformation=include_shear_deformation,
            scan_stats=scan_stats,
            outlier_warnings=warnings,
            note=f"HREC 다점 스캔({len(samples)}개 높이): B≈{b_init:.2f}, H≈{h_init:.2f}, t≈{t_init:.2f} mm",
        )

    # ASEC fallback
    return ParametricSectionSpec(
        section_type="ASEC",
        params={"scale_iyy": 1.0, "scale_izz": 1.0, "scale_j": 1.0, "scale_a": 1.0},
        param_bounds={
            "scale_iyy": (0.2, 4.0),
            "scale_izz": (0.2, 4.0),
            "scale_j": (0.2, 4.0),
            "scale_a": (0.2, 4.0),
        },
        asec_base=asec_base,
        include_shear_deformation=include_shear_deformation,
        scan_stats=scan_stats,
        outlier_warnings=warnings,
        note=f"ASEC 일반 단면 (A={base_props.area_mm2:.1f} mm^2, Iyy={base_props.iyy_mm4:.2e}, Izz={base_props.izz_mm4:.2e})",
    )
