"""Phase 4 Script: Export Phase 2 Asymmetric M_a to Verified ANSYS MATRIX27 Macro."""

import json
import os
import sys
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from fsi_ver0.analytical import WATER_20C
from fsi_ver0.ansys_bridge import export_matrix27_apdl_macro
from fsi_ver0.laplace_2d import Laplace2DBEMSolver, make_circle_body, make_rectangle_body

OUT_ANSYS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "ansys"))
OUT_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "outputs", "data"))


def main():
    os.makedirs(OUT_ANSYS, exist_ok=True)
    os.makedirs(OUT_DATA, exist_ok=True)

    # Recompute Phase 2 asymmetric 6-body added mass matrix [kg/m]
    r_vessel = 0.20
    r_thin = 0.012
    outer = make_circle_body("Vessel", 0.0, 0.0, r_vessel, n_panels=128, is_outer=True)
    heavy = make_rectangle_body("HeavyBlock", -0.055, 0.0, 0.090, 0.150, panels_per_side=28)
    tubes = [
        make_circle_body("Tube1", 0.022,  0.048, r_thin, n_panels=56),
        make_circle_body("Tube2", 0.022,  0.000, r_thin, n_panels=56),
        make_circle_body("Tube3", 0.022, -0.048, r_thin, n_panels=56),
        make_circle_body("Tube4", 0.075,  0.000, r_thin, n_panels=56),
    ]
    bodies = tubes + [heavy, outer]
    body_names = [b.name for b in bodies]
    res = Laplace2DBEMSolver(bodies, rho=WATER_20C.density).solve_added_mass()
    ma_per_len = res["M_a"]

    # Map onto 17 axial stations along L = 1.20 m (matching Phase 3 beam nodes!)
    z_stations = np.linspace(0.0, 1.20, 17)
    # Assign structured ANSYS node IDs: body b (1..6), station k (1..17) -> b*1000 + k
    node_id_table = np.array(
        [[(b + 1) * 1000 + (k + 1) for b in range(len(bodies))] for k in range(len(z_stations))],
        dtype=int,
    )

    macro_text, summary = export_matrix27_apdl_macro(
        ma_per_length=ma_per_len,
        body_names=body_names,
        z_stations=z_stations,
        node_id_table=node_id_table,
        et_id=270,
        real_id_start=1001,
        length_correction_3d=1.0,
        title="Asymmetric Vessel + HeavyBlock + 4-Tube Bundle Hydrodynamic MATRIX27",
    )

    mac_path = os.path.join(OUT_ANSYS, "matrix27_asymmetric_4tubes.mac")
    with open(mac_path, "w", encoding="utf-8") as f:
        f.write(macro_text)

    data_path = os.path.join(OUT_DATA, "phase4_summary.json")
    with open(data_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(f"Saved ANSYS MATRIX27 macro: {mac_path} ({len(macro_text.splitlines())} lines)")
    print("Verification summary:", json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
