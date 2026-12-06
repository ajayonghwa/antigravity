"""CLI runner for the offline Local-LLM VRM-MSEM fitting & ANSYS command generator.

Examples:
    # 1) MacBook with local Ollama Gemma 4 E4B
    PYTHONPATH=. .unified_venv/bin/python elastomeric_vrm/run_llm_assistant.py \
        --horizontal data/shear.csv --vertical data/axial.csv \
        --backend ollama --model gemma4:e4b \
        --prompt "수평/수직 시험데이터 피팅해서 Workbench Spring용이랑 MAPDL 커맨드 만들어줘" \
        --out output_fit

    # 2) Offline Windows 11 with PolyStrata / llama.cpp OpenAI-compatible server (port 8080)
    python elastomeric_vrm\run_llm_assistant.py ^
        --horizontal data\shear.csv --vertical data\axial.csv ^
        --backend openai --base-url http://127.0.0.1:8080/v1 --model gemma4-26b ^
        --prompt "CM_ISOLATORS Named Selection 일괄 치환용 커맨드로 뽑아줘" ^
        --out output_fit
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow running directly as `python elastomeric_vrm/run_llm_assistant.py`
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
    parser.add_argument("--vertical", required=True, help="Vertical tension/compression test CSV path")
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

    client = build_client(args)
    res = run_local_llm_fitting_workflow(
        llm_client=client,
        horizontal_csv=args.horizontal,
        vertical_csv=args.vertical,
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
    print(
        f"    Vertical  : cols=({res.plan.vertical.u_col}, {res.plan.vertical.f_col}), "
        f"units=({res.plan.vertical.disp_unit}, {res.plan.vertical.force_unit}), "
        f"flip_sign={res.plan.vertical.flip_sign}, hardening={res.plan.vertical.include_hardening}"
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
