# fsi_ver0 Progress Checkpoint (v1.0 Complete)

Last Updated: 2026-12-13

| Milestone | Description | Status | Verification |
| :--- | :--- | :--- | :--- |
| **Phase 1–5 (v0)** | Classical analytical engine, 2D Laplace BEM, Beam global-local FSI, ANSYS `MATRIX27` bridge, 3D end-leakage FEM | **DONE** | 21/21 PASS |
| **Extensions** | Helical coil 3D Frenet rotation, SpaceClaim 2D DXF (`mm-ton`, `--target-bodies`, `--prune-tol`), Axisymmetric 3D BEM (`m=0, m=1`) | **DONE** | 10/10 PASS (total 31/31) |
| **v1.0 — Step 1** | Axisymmetric 3D DXF auto-axis parser & CLI (`axi_dxf_reader.py`, `fsi_axi_from_dxf.py`) | **DONE** | `test_axi_dxf.py` (2/2 PASS; 3D mass conservation err `0.09%`/`0.04%`) |
| **v1.0 — Step 2** | Narrow-gap viscous damping (`viscous_damping.py`), Submerged plate NAVMI (`submerged_plate.py`), Dry→Wet modal projection (`modal_projection.py`), 3D Thermal Analogy APDL template | **DONE** | `test_v1_modules.py` (3/3 PASS) |
| **v1.0 — Step 3** | Unified Launcher (`scripts/fsi_run.py` interactive + JSON), 4 JSON templates (`examples/`), Auto-Diagnostics (`diagnostics.py`) | **DONE** | `test_launcher_and_diagnostics.py` (2/2 PASS) |
| **v1.0 — Step 4–5** | Theory intuition boxes (`docs/04_technical_review_note.md`) & Master User Manual v1.0 with flowchart & FAQ (`docs/03_user_manual_spaceclaim_ansys.md`) | **DONE** | Updated & verified |
| **v1.0 — Final** | Full `unittest` suite (38/38 PASS), all 4 JSON templates verified, `README.md` & `report.md` updated | **DONE** | **38/38 PASS (zero warnings)** |
