"""CLI runner for the offline Local-LLM VRM-MSEM fitting & ANSYS command generator.

Supports both:
    - Combined vertical CSV:    --horizontal shear.csv --vertical axial.csv
    - Case-1 split CSVs (NEW):  --horizontal shear.csv --vertical-tension tens.csv --vertical-compression comp.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from elastomeric_vrm.src.llm_assistant import (
    BaseLocalLLMClient,
    MockLLMClient,
    OllamaNativeLLMClient,
    OpenAICompatibleLLMClient,
    run_local_llm_fitting_workflow,
)


def build_client(args: argparse.Namespace) -> BaseLocalLLMClient:
    if args.backend == "mock":
        return MockLLMClient()
    if args.backend == "ollama":
        return OllamaNativeLLMClient(
            host=args.base_url or "http://127.0.0.1:11434",
            model=args.model,
            timeout_sec=args.timeout,
        )
    return OpenAICompatibleLLMClient(
        base_url=args.base_url or "http://127.0.0.1:8080/v1",
        model=args.model,
        timeout_sec=args.timeout,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Offline Local-LLM VRM-MSEM parameter fitter & ANSYS command generator"
    )
    parser.add_argument("--horizontal", required=True, help="Horizontal shear test CSV path")
    parser.add_argument("--vertical", default=None, help="Combined vertical tension/compression CSV path")
    parser.add_argument(
        "--vertical-tension",
        default=None,
        help="Separate vertical tension-only cyclic CSV path (Case-1 split mode)",
    )
    parser.add_argument(
        "--vertical-compression",
        default=None,
        help="Separate vertical compression-only cyclic CSV path (Case-1 split mode)",
    )
    parser.add_argument(
        "--prompt",
        default="수평/수직 시험데이터를 피팅해서 Workbench Spring과 MAPDL 커맨드를 생성해줘.",
        help="Natural-language Korean/English instruction for the local LLM",
    )
    parser.add_argument(
        "--backend",
        choices=("ollama", "openai", "mock"),
        default="ollama",
        help="Local LLM backend: ollama (:11434), openai (PolyStrata/llama.cpp :8080/v1), or mock",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="Override server URL (default: http://127.0.0.1:11434 for ollama, http://127.0.0.1:8080/v1 for openai)",
    )
    parser.add_argument(
        "--model",
        default="gemma4:e4b",
        help="Local LLM model name (e.g. gemma4:e4b on Mac, gemma4-26b on offline Windows)",
    )
    parser.add_argument("--out", default="elastomeric_vrm/examples/llm_output", help="Output directory")
    parser.add_argument("--maxiter", type=int, default=60, help="Differential Evolution max iterations")
    parser.add_argument("--timeout", type=int, default=120, help="LLM HTTP timeout (seconds)")
    args = parser.parse_args()

    is_split = args.vertical_tension is not None and args.vertical_compression is not None
    if not is_split and args.vertical is None:
        parser.error("Specify either --vertical OR both --vertical-tension and --vertical-compression.")

    client = build_client(args)
    res = run_local_llm_fitting_workflow(
        llm_client=client,
        horizontal_csv=args.horizontal,
        vertical_csv=args.vertical,
        vertical_tension_csv=args.vertical_tension,
        vertical_compression_csv=args.vertical_compression,
        user_request=args.prompt,
        output_dir=args.out,
        maxiter_de=args.maxiter,
    )

    print("=" * 76)
    print("[1] Local LLM Plan Notes:")
    print(f"    {res.plan.notes}")
    print(
        f"    Horizontal: cols=({res.plan.horizontal.u_col}, {res.plan.horizontal.f_col}), "
        f"units=({res.plan.horizontal.disp_unit}, {res.plan.horizontal.force_unit}), "
        f"N={res.plan.horizontal.n_springs}, hardening={res.plan.horizontal.include_hardening}"
    )
    if res.plan.vertical_split and res.plan.vertical_tension and res.plan.vertical_compression:
        vt = res.plan.vertical_tension
        vc = res.plan.vertical_compression
        print(
            f"    Vert Tens : cols=({vt.u_col}, {vt.f_col}), units=({vt.disp_unit}, {vt.force_unit}), "
            f"flip={vt.flip_sign}, leaf={vt.allow_leaf}, loss={vt.loss_mode}"
        )
        print(
            f"    Vert Comp : cols=({vc.u_col}, {vc.f_col}), units=({vc.disp_unit}, {vc.force_unit}), "
            f"flip={vc.flip_sign}, leaf={vc.allow_leaf}, loss={vc.loss_mode}"
        )
    else:
        v = res.plan.vertical
        print(
            f"    Vertical  : cols=({v.u_col}, {v.f_col}), units=({v.disp_unit}, {v.force_unit}), "
            f"flip={v.flip_sign}, leaf={v.allow_leaf}, loss={v.loss_mode}"
        )
    print(
        f"    ANSYS Mode: {res.plan.ansys.workbench_mode} "
        f"(cm={res.plan.ansys.target_cm_name}, keyopt1={res.plan.ansys.keyopt1})"
    )
    print("=" * 76)
    print("[2] Engineering Summary (Local LLM):")
    print(res.summary_ko)
    print("=" * 76)
    print("[3] Saved Files:")
    for k, v in res.saved_files.items():
        print(f"    {k:20s}: {v}")
    print("=" * 76)
    print("[4] Workbench Command Snippet:")
    print(res.workbench_snippet)


if __name__ == "__main__":
    main()
