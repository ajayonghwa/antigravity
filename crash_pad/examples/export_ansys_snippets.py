"""Generate ready-to-paste ANSYS Workbench Command Snippets (USER300 UPF & COMBIN39).

Run from workspace root:
    PYTHONPATH=. python3 crash_pad/examples/export_ansys_snippets.py
"""

from __future__ import annotations

from pathlib import Path

from crash_pad import ExpansionTubeParams
from crash_pad.upf import (
    generate_combin39_fallback_snippet,
    generate_method1_6pad_apdl_macro,
    generate_user300_workbench_snippet,
)


def main() -> None:
    out_dir = Path(__file__).resolve().parent / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    params_xy = ExpansionTubeParams(
        inner_diameter=0.045,
        thickness=0.0015,
        mandrel_diameter=0.0505,
        cone_angle_deg=24.0,
        stroke_length=0.35,
        tube_length=0.40,
        friction=0.12,
    )
    params_z = ExpansionTubeParams(
        inner_diameter=0.048,
        thickness=0.0018,
        mandrel_diameter=0.0545,
        cone_angle_deg=24.0,
        stroke_length=0.40,
        tube_length=0.45,
        friction=0.12,
    )

    f1 = out_dir / "workbench_user300_single.inp"
    f2 = out_dir / "workbench_user300_method1_6pad.inp"
    f3 = out_dir / "workbench_combin39_nodll.inp"

    f1.write_text(generate_user300_workbench_snippet(params_z, "S235_mild_steel"), encoding="utf-8")
    f2.write_text(generate_method1_6pad_apdl_macro(params_xy, params_z, "S235_mild_steel"), encoding="utf-8")
    f3.write_text(generate_combin39_fallback_snippet(params_z, "S235_mild_steel"), encoding="utf-8")

    print("Exported ANSYS Workbench Command Snippets:")
    for fp in (f1, f2, f3):
        print(f"  - {fp}")


if __name__ == "__main__":
    main()
