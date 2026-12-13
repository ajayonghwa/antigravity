"""Unified FSI Launcher (`fsi_run.py`) — Interactive Menu & JSON One-Click Runner.

Two ways to run:
1. One-click JSON config:
       MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_run.py examples/01_2d_section_dxf.json
2. Interactive guided menu (no CLI flags to memorize!):
       MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_run.py
"""

import json
import os
import sys
from typing import Any, Dict

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_fsi")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from fsi_ver0.analytical import WATER_20C, FluidProperties
from fsi_ver0.axi_dxf_reader import write_sample_axisymmetric_dxf
from fsi_ver0.dxf_reader import write_sample_spaceclaim_dxf
from fsi_ver0.helical_coil import (
    HelicalCoilSpec,
    export_helical_coil_matrix27_macro,
    solve_helical_meridional_2d,
)
from fsi_ver0.submerged_plate import (
    submerged_circular_plate_mode1,
    submerged_rectangular_plate_mode1,
)
from fsi_ver0.viscous_damping import (
    concentric_annular_viscous_damping,
    export_viscous_damping_matrix27,
)
from fsi_axi_from_dxf import run_axi_dxf_pipeline
from fsi_from_dxf import run_dxf_pipeline


def _resolve_path(path_str: str) -> str:
    if not path_str:
        return ""
    return path_str if os.path.isabs(path_str) else os.path.join(ROOT, path_str)


def run_from_config_dict(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Dispatch execution based on `cfg['mode']`."""
    mode = str(cfg.get("mode", "")).strip().lower()

    if mode == "2d_dxf":
        dxf = _resolve_path(cfg.get("dxf", ""))
        out_dir = _resolve_path(cfg.get("out_dir", "outputs/launcher_2d_dxf"))
        os.makedirs(out_dir, exist_ok=True)
        if not dxf or not os.path.isfile(dxf):
            dxf = os.path.join(out_dir, "sample_2d_section.dxf")
            write_sample_spaceclaim_dxf(dxf)
        return run_dxf_pipeline(
            dxf_path=dxf,
            dxf_unit=cfg.get("dxf_unit", "mm"),
            ansys_unit=cfg.get("ansys_unit", "mm_ton"),
            rho=float(cfg.get("rho", 998.2)),
            sonc=float(cfg.get("sonc", 1482.0)),
            dz=cfg.get("dz", None),
            length=float(cfg.get("length", 1200.0)),
            n_stations=int(cfg.get("n_stations", 11)),
            target_bodies=str(cfg.get("target_bodies", "")),
            prune_tol=float(cfg.get("prune_tol", 0.0)),
            out_dir=out_dir,
        )

    elif mode == "axi_3d_dxf":
        dxf = _resolve_path(cfg.get("dxf", ""))
        out_dir = _resolve_path(cfg.get("out_dir", "outputs/launcher_axi3d_dxf"))
        os.makedirs(out_dir, exist_ok=True)
        if not dxf or not os.path.isfile(dxf):
            dxf = os.path.join(out_dir, "sample_axi_vertical.dxf")
            write_sample_axisymmetric_dxf(dxf)
        return run_axi_dxf_pipeline(
            dxf_path=dxf,
            dxf_unit=cfg.get("dxf_unit", "mm"),
            ansys_unit=cfg.get("ansys_unit", "mm_ton"),
            rho=float(cfg.get("rho", 998.2)),
            sonc=float(cfg.get("sonc", 1482.0)),
            direction=cfg.get("direction", "both"),
            axis_x_mm=cfg.get("axis_x_mm", None),
            out_dir=out_dir,
        )

    elif mode == "helical_coil":
        out_dir = _resolve_path(cfg.get("out_dir", "outputs/launcher_helical"))
        os.makedirs(out_dir, exist_ok=True)
        spec = HelicalCoilSpec(
            r_inner_cyl=float(cfg.get("r_inner_cyl_mm", 200.0)) * 1e-3,
            r_outer_vessel=float(cfg.get("r_outer_vessel_mm", 350.0)) * 1e-3,
            tube_od=float(cfg.get("tube_od_mm", 20.0)) * 1e-3,
            radial_gap=float(cfg.get("radial_gap_mm", 10.0)) * 1e-3,
            turn_pitch=float(cfg.get("turn_pitch_mm", 40.0)) * 1e-3,
            n_turns=int(cfg.get("n_turns", 5)),
        )
        rho = float(cfg.get("rho", 998.2))
        res = solve_helical_meridional_2d(spec, rho=rho)
        m1 = res["m1_isolated"]
        mac, mac_sum = export_helical_coil_matrix27_macro(
            spec,
            res["m_a_radial"],
            res["m_a_binormal"],
            res["m_a_cyl_radial"],
            n_stations_per_turn=int(cfg.get("n_stations_per_turn", 12)),
            n_turns_export=int(cfg.get("n_turns_export", 2)),
        )
        mac_path = os.path.join(out_dir, "helical_coil_matrix27.mac")
        with open(mac_path, "w", encoding="utf-8") as f:
            f.write(mac)
        return {
            "mode": "helical_coil",
            "m_a_radial_over_M1": round(res["m_a_radial"] / m1, 4),
            "m_a_binormal_over_M1": round(res["m_a_binormal"] / m1, 4),
            "m_a_cyl_radial_over_M1": round(res["m_a_cyl_radial"] / m1, 4),
            "matrix27": mac_sum,
            "ansys_macro": mac_path,
        }

    elif mode == "plate_and_damping":
        out_dir = _resolve_path(cfg.get("out_dir", "outputs/launcher_plate_damping"))
        os.makedirs(out_dir, exist_ok=True)
        rho = float(cfg.get("rho", 998.2))
        nu_f = float(cfg.get("kinematic_visc", WATER_20C.kinematic_visc))
        fluid = FluidProperties("Custom", rho, float(cfg.get("sonc", 1482.0)), nu_f)

        out: Dict[str, Any] = {"mode": "plate_and_damping"}
        if "circular_plate" in cfg:
            cp = cfg["circular_plate"]
            out["circular_plate"] = submerged_circular_plate_mode1(
                radius=float(cp["radius_mm"]) * 1e-3,
                thickness=float(cp["thickness_mm"]) * 1e-3,
                bc=cp.get("bc", "clamped"),
                wetted_sides=int(cp.get("wetted_sides", 2)),
                gap_to_wall=(float(cp["gap_to_wall_mm"]) * 1e-3 if cp.get("gap_to_wall_mm") else None),
                fluid_density=rho,
            )
        if "rectangular_plate" in cfg:
            rp = cfg["rectangular_plate"]
            out["rectangular_plate"] = submerged_rectangular_plate_mode1(
                length_a=float(rp["length_a_mm"]) * 1e-3,
                width_b=float(rp["width_b_mm"]) * 1e-3,
                thickness=float(rp["thickness_mm"]) * 1e-3,
                bc=rp.get("bc", "simply-supported"),
                wetted_sides=int(rp.get("wetted_sides", 2)),
                gap_to_wall=(float(rp["gap_to_wall_mm"]) * 1e-3 if rp.get("gap_to_wall_mm") else None),
                fluid_density=rho,
            )
        if "annular_damping" in cfg:
            ad = cfg["annular_damping"]
            damp = concentric_annular_viscous_damping(
                r_inner=float(ad["r_inner_mm"]) * 1e-3,
                r_outer=float(ad["r_outer_mm"]) * 1e-3,
                freq_hz=float(ad["freq_hz"]),
                m_struct_per_len=float(ad["m_struct_kg_per_m"]),
                fluid=fluid,
            )
            mac, mac_info = export_viscous_damping_matrix27(
                damp["c_v11_Ns_per_m2"],
                dz_m=float(ad.get("dz_mm", 100.0)) * 1e-3,
                node_i=1001,
                node_j=2001,
                ansys_unit=cfg.get("ansys_unit", "mm_ton"),
            )
            mac_path = os.path.join(out_dir, "viscous_damping_matrix27.mac")
            with open(mac_path, "w", encoding="utf-8") as f:
                f.write(mac)
            damp_clean = {k: v for k, v in damp.items() if k != "C_f_2x2_Ns_per_m2"}
            damp_clean["matrix27_export"] = mac_info
            damp_clean["ansys_macro"] = mac_path
            out["annular_damping"] = damp_clean
        return out

    else:
        raise ValueError(f"Unsupported mode '{mode}'. Use 2d_dxf, axi_3d_dxf, helical_coil, or plate_and_damping.")


def interactive_menu() -> None:
    print("\n============================================================")
    print("  fsi_ver0 통합 FSI 런처 (기본 단위계: mm, ton, s, N, MPa)")
    print("============================================================")
    print("  1. 2D 수평 단면 SpaceClaim DXF -> M_a CSV & MATRIX27")
    print("  2. 3D 축대칭 수직 단면 DXF -> 상하(UZ)/횡방향(UX,UY) MATRIX27")
    print("  3. 나선형 코일(원통 주변) -> 3D 회전 MATRIX27")
    print("  4. 수중 평판(NAVMI) & 좁은 간극 점성 감쇠 스크리닝")
    print("  0. 종료")
    choice = input("\n번호를 선택하세요 [1-4, 0=종료]: ").strip()

    if choice == "1":
        dxf = input("DXF 파일 경로 (엔터=샘플 실행): ").strip()
        rho = float(input("유체 밀도 DENS [kg/m^3] (기본 998.2): ").strip() or "998.2")
        sonc = float(input("유체 음속 SONC [m/s] (기본 1482.0): ").strip() or "1482.0")
        dz_str = input("단일 구간 길이 dz [mm] (엔터=전체 1200mm 11구간): ").strip()
        tgt = input("타겟 바디 번호 (예: 1,3 / 엔터=자동): ").strip()
        cfg: Dict[str, Any] = {
            "mode": "2d_dxf", "dxf": dxf, "rho": rho, "sonc": sonc, "target_bodies": tgt,
        }
        if dz_str:
            cfg["dz"] = float(dz_str)
        res = run_from_config_dict(cfg)
        print(json.dumps(res, indent=2, ensure_ascii=False))

    elif choice == "2":
        dxf = input("수직 단면 DXF 파일 경로 (엔터=샘플 실행): ").strip()
        direction = input("방향 선택 [vertical / lateral / both] (기본 both): ").strip() or "both"
        rho = float(input("유체 밀도 DENS [kg/m^3] (기본 998.2): ").strip() or "998.2")
        res = run_from_config_dict({"mode": "axi_3d_dxf", "dxf": dxf, "direction": direction, "rho": rho})
        print(json.dumps(res, indent=2, ensure_ascii=False))

    elif choice == "3":
        r_cyl = float(input("안쪽 원통 반경 [mm] (기본 200): ").strip() or "200")
        r_ves = float(input("외통 반경 [mm] (기본 350): ").strip() or "350")
        od = float(input("코일 관 외경 D [mm] (기본 20): ").strip() or "20")
        gap = float(input("원통-코일 간극 g [mm] (기본 10): ").strip() or "10")
        pitch = float(input("코일 턴 피치 P [mm] (기본 40): ").strip() or "40")
        res = run_from_config_dict({
            "mode": "helical_coil", "r_inner_cyl_mm": r_cyl, "r_outer_vessel_mm": r_ves,
            "tube_od_mm": od, "radial_gap_mm": gap, "turn_pitch_mm": pitch,
        })
        print(json.dumps(res, indent=2, ensure_ascii=False))

    elif choice == "4":
        cfg_path = os.path.join(ROOT, "examples", "04_plate_and_damping.json")
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        res = run_from_config_dict(cfg)
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print("종료합니다.")


def main():
    if len(sys.argv) >= 2:
        cfg_path = sys.argv[1]
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        res = run_from_config_dict(cfg)
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        interactive_menu()


if __name__ == "__main__":
    main()
