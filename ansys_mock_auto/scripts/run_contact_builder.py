"""CLI generator for validated ANSYS APDL Contact Pairs (6 types), Pilot Node, and RBE3.

Usage examples:
  # List all 6 Contact pairs + Pilot Node + RBE3 presets
  python scripts/run_contact_builder.py list

  # 1) Generate Bonded MPC Contact for beam-shell / beam-solid / shell-solid / ...
  python scripts/run_contact_builder.py pair --type beam_shell --contact-cm CM_BEAM_END --target-cm CM_SHELL_FACE --pinball 15 --shell-thickness

  # 2) Generate Workbench-style Pilot Node constraint (Deformable/RBE3 vs Rigid vs Coupled)
  python scripts/run_contact_builder.py pilot --contact-cm CM_SHELL_FACE --pilot-xyz 0 0 400 --behavior deformable --contact-elem CONTA174

  # 3) Generate Classic RBE3 multi-node constraint (using Named Components)
  python scripts/run_contact_builder.py rbe3 --master-cm CM_BEAM_END --slave-cm CM_SHELL_RING

  # 4) Seed contact/pilot/RBE3 knowledge notes into data/ansys_knowledge_v261.sqlite
  python scripts/run_contact_builder.py seed-kb
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reduced_model.contacts import (
    PAIR_ELEMENT_DEFAULTS,
    VALID_PAIR_TYPES,
    generate_bonded_contact_pair_apdl,
    generate_pilot_node_constraint_apdl,
    generate_rbe3_constraint_apdl,
    register_contact_notes_in_knowledge_db,
)


def _print_result(res) -> None:
    print(res.apdl_text)
    print(f"# Validation: {res.validation_summary}")
    if res.saved_path:
        print(f"# Saved APDL: {res.saved_path}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Korean-commented, MockMAPDL-verified APDL for Contact (6 pairs), Pilot Node, and RBE3."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List supported contact pairs, Pilot Node, and RBE3 presets.")
    p_list.set_defaults(func="list")

    p_pair = sub.add_parser("pair", help="Generate Bonded Contact pair APDL for any of the 6 combinations.")
    p_pair.add_argument("--type", choices=list(VALID_PAIR_TYPES), required=True)
    p_pair.add_argument("--contact-cm", type=str, default="CM_CONT_NODES")
    p_pair.add_argument("--target-cm", type=str, default="CM_TARG_NODES")
    p_pair.add_argument("--formulation", choices=["mpc", "augmented_lagrange", "penalty"], default="mpc")
    p_pair.add_argument("--contact-elem", choices=["CONTA174", "CONTA175", "CONTA177"], default=None)
    p_pair.add_argument("--pinball", type=float, default=15.0, help="Absolute Pinball radius in mm (written negative).")
    p_pair.add_argument("--shell-thickness", action="store_true", help="Set KEYOPT(11)=1 to include shell thickness.")
    p_pair.add_argument("--fkn", type=float, default=1.0, help="Normal stiffness factor (Penalty/AL only).")
    p_pair.add_argument("--et-contact", type=int, default=101)
    p_pair.add_argument("--et-target", type=int, default=102)
    p_pair.add_argument("--real-id", type=int, default=101)
    p_pair.add_argument("--output", type=Path, default=None, help="Optional .inp path to save snippet.")
    p_pair.set_defaults(func="pair")

    p_pilot = sub.add_parser("pilot", help="Generate Pilot Node (TARGE170 TSHAP,PILO) surface-based constraint APDL.")
    p_pilot.add_argument("--contact-cm", type=str, default="CM_SHELL_FACE")
    p_pilot.add_argument("--pilot-cm", type=str, default="CM_PILOT_NODE")
    p_pilot.add_argument("--pilot-xyz", type=float, nargs=3, default=[0.0, 0.0, 0.0], metavar=("X", "Y", "Z"))
    p_pilot.add_argument("--behavior", choices=["deformable", "rigid", "coupled"], default="deformable")
    p_pilot.add_argument("--contact-elem", choices=["CONTA174", "CONTA175", "CONTA177"], default="CONTA174")
    p_pilot.add_argument(
        "--dofs",
        nargs="+",
        default=["UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"],
        help="Active DOFs on TARGE170 KEYOPT(4) (e.g. UX UY UZ for pinned).",
    )
    p_pilot.add_argument("--use-existing-pilot-cm", action="store_true", help="Use existing pilot node CM instead of creating N.")
    p_pilot.add_argument("--output", type=Path, default=None)
    p_pilot.set_defaults(func="pilot")

    p_rbe3 = sub.add_parser("rbe3", help="Generate Classic RBE3 multi-node constraint APDL.")
    p_rbe3.add_argument("--master-cm", type=str, default="CM_BEAM_END")
    p_rbe3.add_argument("--slave-cm", type=str, default="CM_SHELL_RING")
    p_rbe3.add_argument("--dofs", type=str, default="ALL")
    p_rbe3.add_argument("--weight", type=float, default=1.0)
    p_rbe3.add_argument("--output", type=Path, default=None)
    p_rbe3.set_defaults(func="rbe3")

    p_seed = sub.add_parser("seed-kb", help="Register Contact/Pilot/RBE3 notes in data/ansys_knowledge_v261.sqlite.")
    p_seed.set_defaults(func="seed-kb")

    args = parser.parse_args()
    if args.func == "list":
        print("=== 6 Bonded Contact Pair Presets ===")
        for ptype, info in PAIR_ELEMENT_DEFAULTS.items():
            print(f"  {ptype:12s} | {info['contact_elem']:8s} <-> {info['target_elem']:8s} | {info['summary']}")
        print("\n=== Remote / Multi-Node Constraint Presets ===")
        print("  pilot        | CONTA174/175 + TARGE170 (TSHAP,PILO) | Deformable(RBE3) / Rigid(CERIG) / Coupled(CP)")
        print("  rbe3         | Classic RBE3 command                 | Master CM <-> Slave CM 가중 보간 (강체화 없음)")
        return

    if args.func == "pair":
        res = generate_bonded_contact_pair_apdl(
            args.type,
            contact_cm=args.contact_cm,
            target_cm=args.target_cm,
            formulation=args.formulation,
            contact_elem=args.contact_elem,
            pinball_mm=args.pinball,
            include_shell_thickness=args.shell_thickness,
            fkn=args.fkn,
            contact_et_id=args.et_contact,
            target_et_id=args.et_target,
            real_id=args.real_id,
            output_inp_path=args.output,
        )
        _print_result(res)
        return

    if args.func == "pilot":
        res = generate_pilot_node_constraint_apdl(
            contact_cm=args.contact_cm,
            pilot_xyz_mm=tuple(args.pilot_xyz),
            pilot_cm=args.pilot_cm,
            behavior=args.behavior,
            contact_elem=args.contact_elem,
            active_dofs=args.dofs,
            create_pilot_node=not args.use_existing_pilot_cm,
            output_inp_path=args.output,
        )
        _print_result(res)
        return

    if args.func == "rbe3":
        res = generate_rbe3_constraint_apdl(
            master_cm=args.master_cm,
            slave_cm=args.slave_cm,
            master_dofs=args.dofs,
            weight=args.weight,
            output_inp_path=args.output,
        )
        _print_result(res)
        return

    if args.func == "seed-kb":
        added = register_contact_notes_in_knowledge_db()
        print(f"Registered {added} new Contact/Pilot/RBE3 knowledge note(s) into SQLite DB.")


if __name__ == "__main__":
    main()
