"""Local LLM -> SymPy Mechanics -> Physics Verification -> Self-Correction Runner.

Works completely offline with:
  - Ollama native API      (--backend ollama --base-url http://127.0.0.1:11434 --model gemma4:e2b)
  - OpenAI-compatible API  (--backend openai --base-url http://127.0.0.1:8000/v1 --model gemma4-26b)
    (e.g., polystrata, llama.cpp server, vLLM, LM Studio)

Uses only Python stdlib (`urllib.request`) so no extra client libraries are needed in Miniforge.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent
KNOWLEDGE_DIR = ROOT / "knowledge"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import DSL_SCHEMA_DOC, compile_dsl_to_model, generate_report, simulate_model, verify_model


def load_knowledge_base() -> str:
    """Concatenate all markdown knowledge files in sorted order."""
    docs = sorted(KNOWLEDGE_DIR.glob("*.md"))
    sections = []
    for p in docs:
        sections.append(f"===== {p.name} =====\n" + p.read_text(encoding="utf-8").strip())
    return "\n\n".join(sections)


def build_dsl_system_prompt() -> str:
    dt = (KNOWLEDGE_DIR / "00_decision_tree.md").read_text(encoding="utf-8").strip()
    return (
        "You are an expert Analytical Mechanics engineer.\n"
        "Convert the user's mechanical system description into:\n"
        "1. A brief 3-line Analytical Mechanics summary (DOFs, conservative vs dissipative, reactions).\n"
        "2. ONE valid JSON specification inside ```json ... ``` following the exact schema below.\n"
        "A deterministic SymPy Kane compiler will automatically derive the exact EOM, reaction forces, "
        "and energy-conservation verification from your JSON.\n\n"
        f"{DSL_SCHEMA_DOC}\n\n"
        "REFERENCE DECISION TREE:\n"
        f"{dt}\n"
    )


def extract_json_block(response_text: str) -> Optional[str]:
    """Extract ```json ... ``` block or raw {...} object from LLM output."""
    blocks = re.findall(r"```(?:json)?\s*\n(.*?)```", response_text, flags=re.DOTALL | re.IGNORECASE)
    if blocks:
        return blocks[-1].strip()
    m = re.search(r"\{.*\}", response_text, flags=re.DOTALL)
    return m.group(0).strip() if m else None


def extract_pre_code_notes(response_text: str) -> str:
    """Extract the LLM's analytical mechanics plan written before the first fenced code block."""
    idx = response_text.find("```")
    if idx == -1:
        return ""
    notes = response_text[:idx].strip()
    return notes[:1500] if len(notes) > 1500 else notes


def _write_failure_report(out_dir: Path, prompt: str, attempt_history: List[Dict[str, str]]) -> Path:
    """Save a readable failure summary report when all retries fail."""
    lines = [
        "# 해석 실패 요약 보고서 (Failure Summary)",
        "",
        "## 1. 주어진 조건 (Given)",
        "",
        prompt,
        "",
        "## 2. 시도 및 실패 이력 (Tried & Failed Attempts)",
        "",
        "| 시도 # | 모드 / 모델 | 결과 | 실패 원인 (에러 / 물리 검증 위반) |",
        "| :---: | :--- | :---: | :--- |",
    ]
    for a in attempt_history:
        reason = str(a.get("reason", "-")).replace("\n", " ").replace("|", "\\|")
        if len(reason) > 260:
            reason = reason[:257] + "..."
        lines.append(f"| {a.get('attempt', '?')} | `{a.get('tag', '-')}` | **FAIL** | {reason} |")
    lines.extend(
        [
            "",
            "## 3. 권장 조치",
            "",
            "- DSL 미지원 특수 3D 기구인 경우 `/code` 모드로 전환해 보거나, `knowledge/02_sympy_cookbook.md` 패턴으로 직접 보정해 실행하세요.",
            "- 각 시도별 원문 응답은 `llm_response_attempt*.md`에서 확인할 수 있습니다.",
            "",
        ]
    )
    p = out_dir / "failure_summary.md"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def run_dsl_problem(
    prompt: str,
    run_name: str,
    backend: str = "ollama",
    base_url: str = "http://127.0.0.1:11434",
    model: str = "gemma4:e2b",
    max_retries: int = 3,
) -> Tuple[bool, Path]:
    out_dir = ROOT / "outputs" / run_name
    out_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", "/tmp/mplconfig")

    sys_msg = {"role": "system", "content": build_dsl_system_prompt()}
    base_user_msg = {"role": "user", "content": prompt}
    messages: List[Dict[str, str]] = [sys_msg, base_user_msg]
    attempt_history: List[Dict[str, object]] = []
    first_plan_notes = ""

    for attempt in range(1, max_retries + 1):
        print(f"\n--- DSL Attempt {attempt}/{max_retries} ({backend}:{model}) ---")
        t0 = time.time()
        reply = call_local_llm(messages, backend=backend, base_url=base_url, model=model)
        print(f"LLM responded in {time.time() - t0:.1f}s ({len(reply)} chars)")
        (out_dir / f"llm_response_attempt{attempt}.md").write_text(reply, encoding="utf-8")
        if not first_plan_notes:
            first_plan_notes = extract_pre_code_notes(reply)

        raw_json = extract_json_block(reply)
        if not raw_json:
            err = "No ```json``` block found."
            print(f"[ERROR] {err}")
            attempt_history.append({"attempt": attempt, "tag": f"dsl/{model}", "passed": False, "reason": err})
            messages = [sys_msg, base_user_msg, {"role": "user", "content": f"{err} Output ONE ```json``` block."}]
            continue

        try:
            spec = json.loads(raw_json)
            (out_dir / "mechanism.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8")
            dyn_model = compile_dsl_to_model(spec)
            sim = simulate_model(dyn_model)
            verif = verify_model(dyn_model, sim)
            print(verif.summary_text())
            if verif.passed:
                attempt_history.append(
                    {"attempt": attempt, "tag": f"dsl/{model}", "passed": True, "reason": "All physics checks passed"}
                )
                report_path = generate_report(
                    dyn_model,
                    sim,
                    verif,
                    out_dir,
                    problem_statement=prompt,
                    attempt_history=attempt_history,
                    llm_plan_notes=first_plan_notes or None,
                )
                print(f"REPORT_PATH={report_path}")
                print(f"\n[SUCCESS] DSL compiled, simulated, and verified in: {out_dir}")
                return True, out_dir
            failed_checks = [f"{c.name} ({c.value})" for c in verif.checks if c.severity == "FAIL"]
            err_msg = "Physics verification FAIL: " + "; ".join(failed_checks)
            attempt_history.append({"attempt": attempt, "tag": f"dsl/{model}", "passed": False, "reason": err_msg})
            err_feedback = verif.summary_text()
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}"
            print(f"[ERROR] {err_msg}")
            attempt_history.append({"attempt": attempt, "tag": f"dsl/{model}", "passed": False, "reason": err_msg})
            err_feedback = err_msg

        messages = [
            sys_msg,
            base_user_msg,
            {"role": "assistant", "content": f"```json\n{raw_json}\n```"},
            {
                "role": "user",
                "content": f"The JSON failed compilation/verification:\n{err_feedback}\nFix it and output ONLY the corrected ```json``` block.",
            },
        ]

    fail_rpt = _write_failure_report(out_dir, prompt, attempt_history)
    print(f"\n[FAILED] Exhausted {max_retries} DSL attempts. Failure summary: {fail_rpt}")
    return False, out_dir


def build_system_prompt(knowledge_text: str) -> str:
    return (
        "You are an expert Analytical Mechanics & Multibody Dynamics engineer.\n"
        "Your job is to convert a user's physical mechanism description into:\n"
        "1. A concise Analytical Mechanics Plan (DOFs, constraints, conservation/dissipation, "
        "formulation choice, reaction forces).\n"
        "2. ONE complete, self-contained Python script inside a ```python ... ``` code block "
        "that defines `def build_model() -> DynamicsModel:` using `sympy.physics.mechanics` "
        "and `from core import DynamicsModel`.\n\n"
        "STRICT RULES:\n"
        "- Follow the knowledge base below EXACTLY.\n"
        "- Do NOT derive long equations by hand in text; let SymPy derive them.\n"
        "- The Python code MUST be directly executable with no placeholders or TODOs.\n"
        "- Use `kane.kanes_equations(bodies, loads)` (bodies FIRST, loads SECOND).\n"
        "- Always provide exact `kinetic_energy`, `potential_energy`, `params`, and `y0`.\n\n"
        "KNOWLEDGE BASE:\n"
        f"{knowledge_text}\n"
    )


def call_local_llm(
    messages: List[Dict[str, str]],
    backend: str,
    base_url: str,
    model: str,
    temperature: float = 0.15,
    timeout: int = 300,
) -> str:
    """Call Ollama or OpenAI-compatible local LLM endpoint via stdlib urllib."""
    base = base_url.rstrip("/")
    if backend == "ollama":
        url = f"{base}/api/chat"
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature, "num_ctx": 8192},
        }
    elif backend == "openai":
        url = f"{base}/chat/completions" if base.endswith("/v1") else f"{base}/v1/chat/completions"
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
    else:
        raise ValueError(f"Unsupported backend: {backend}")

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {err_body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Failed to contact local LLM at {url}: {exc}") from exc

    if backend == "ollama":
        msg = body.get("message", {})
        return str(msg.get("content", ""))
    choices = body.get("choices", [])
    if not choices:
        raise RuntimeError(f"Empty response from OpenAI-compatible endpoint: {body}")
    return str(choices[0]["message"]["content"])


def extract_python_code(response_text: str) -> Optional[str]:
    """Extract the largest ```python ... ``` block from LLM output."""
    blocks = re.findall(r"```(?:python)?\s*\n(.*?)```", response_text, flags=re.DOTALL | re.IGNORECASE)
    if not blocks:
        return None
    # Pick the block containing `def build_model` if available, else longest block
    for blk in blocks:
        if "def build_model" in blk:
            return blk.strip() + "\n"
    return max(blocks, key=len).strip() + "\n"


def execute_and_verify(
    model_script: Path,
    out_dir: Path,
    python_exe: str,
    problem_statement: Optional[str] = None,
    attempt_history: Optional[List[Dict[str, object]]] = None,
    llm_plan_notes: Optional[str] = None,
) -> Tuple[bool, str]:
    """Run generated model script in a clean subprocess, simulate, verify physics, and build report."""
    meta_file = out_dir / "_report_meta.json"
    meta_file.write_text(
        json.dumps(
            {
                "problem_statement": problem_statement,
                "attempt_history": attempt_history or [],
                "llm_plan_notes": llm_plan_notes,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    driver_code = f"""
import importlib.util, json, sys
from pathlib import Path

ROOT = Path({str(ROOT)!r})
sys.path.insert(0, str(ROOT))

from core import simulate_model, verify_model, generate_report

meta = json.loads(Path({str(meta_file)!r}).read_text(encoding="utf-8"))
spec = importlib.util.spec_from_file_location("gen_model", {str(model_script)!r})
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

model = mod.build_model()
sim = simulate_model(model)
verif = verify_model(model, sim)
print(verif.summary_text())
hist = list(meta.get("attempt_history", []))
if verif.passed:
    hist.append({{"attempt": len(hist) + 1, "tag": "code", "passed": True, "reason": "All physics checks passed"}})
report_path = generate_report(
    model,
    sim,
    verif,
    {str(out_dir)!r},
    problem_statement=meta.get("problem_statement"),
    attempt_history=hist,
    llm_plan_notes=meta.get("llm_plan_notes"),
)
print(f"REPORT_PATH={{report_path}}")
if not verif.passed:
    sys.exit(2)
"""
    env = os.environ.copy()
    env.setdefault("MPLCONFIGDIR", "/tmp/mplconfig")
    proc = subprocess.run(
        [python_exe, "-c", driver_code],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    combined = (proc.stdout or "") + ("\nSTDERR:\n" + proc.stderr if proc.stderr else "")
    return proc.returncode == 0, combined.strip()


def run_problem(
    prompt: str,
    run_name: str,
    backend: str = "ollama",
    base_url: str = "http://127.0.0.1:11434",
    model: str = "gemma4:e2b",
    max_retries: int = 3,
    python_exe: str = sys.executable,
) -> Tuple[bool, Path]:
    out_dir = ROOT / "outputs" / run_name
    out_dir.mkdir(parents=True, exist_ok=True)

    knowledge = load_knowledge_base()
    sys_msg = {"role": "system", "content": build_system_prompt(knowledge)}
    base_user_msg = {"role": "user", "content": prompt}
    messages: List[Dict[str, str]] = [sys_msg, base_user_msg]
    attempt_history: List[Dict[str, object]] = []
    first_plan_notes = ""

    for attempt in range(1, max_retries + 1):
        print(f"\n--- Attempt {attempt}/{max_retries} ({backend}:{model}) ---")
        t0 = time.time()
        reply = call_local_llm(messages, backend=backend, base_url=base_url, model=model)
        elapsed = time.time() - t0
        print(f"LLM responded in {elapsed:.1f}s ({len(reply)} chars)")

        (out_dir / f"llm_response_attempt{attempt}.md").write_text(reply, encoding="utf-8")
        if not first_plan_notes:
            first_plan_notes = extract_pre_code_notes(reply)

        code = extract_python_code(reply)
        if not code:
            err = "No ```python``` code block containing `def build_model()` was found in your reply."
            print(f"[ERROR] {err}")
            attempt_history.append({"attempt": attempt, "tag": f"code/{model}", "passed": False, "reason": err})
            # Stateless compact retry to prevent context bloat on small local LLMs
            messages = [
                sys_msg,
                base_user_msg,
                {
                    "role": "user",
                    "content": f"{err}\nOutput ONLY ONE complete ```python``` block implementing `def build_model() -> DynamicsModel:`.",
                },
            ]
            continue

        script_path = out_dir / "generated_model.py"
        script_path.write_text(code, encoding="utf-8")

        ok, output = execute_and_verify(
            script_path,
            out_dir,
            python_exe=python_exe,
            problem_statement=prompt,
            attempt_history=attempt_history,
            llm_plan_notes=first_plan_notes or None,
        )
        print(output)
        if ok:
            print(f"\n[SUCCESS] Verified model & report saved in: {out_dir}")
            return True, out_dir

        # Extract concise failure reason (last error line or FAIL lines)
        fail_lines = [ln.strip() for ln in output.splitlines() if "[FAIL]" in ln or "Error:" in ln]
        concise_reason = " | ".join(fail_lines[-2:]) if fail_lines else output.splitlines()[-1]
        attempt_history.append({"attempt": attempt, "tag": f"code/{model}", "passed": False, "reason": concise_reason})

        # Stateless compact repair prompt: keep ONLY system + task + latest code + exact error
        messages = [
            sys_msg,
            base_user_msg,
            {"role": "assistant", "content": f"```python\n{code}```"},
            {
                "role": "user",
                "content": (
                    "The Python code above failed execution or physical verification:\n\n"
                    f"```\n{output[-1800:]}\n```\n\n"
                    "Fix the exact error(s) following the SymPy Cookbook rules (keep `from core import DynamicsModel` "
                    "and `def build_model() -> DynamicsModel:`). Output ONLY the complete corrected ```python``` block."
                ),
            },
        ]

    fail_rpt = _write_failure_report(out_dir, prompt, attempt_history)
    print(f"\n[FAILED] Exhausted {max_retries} attempts. Failure summary: {fail_rpt}")
    return False, out_dir


def detect_openai_model(base_url: str, fallback: str = "default") -> str:
    """Query `/v1/models` on an OpenAI-compatible server (e.g. PolyStrata) to auto-detect the loaded model."""
    base = base_url.rstrip("/")
    url = f"{base}/models" if base.endswith("/v1") else f"{base}/v1/models"
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        data = body.get("data", [])
        if data and isinstance(data, list) and "id" in data[0]:
            return str(data[0]["id"])
    except Exception:
        pass
    return fallback


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline LLM -> SymPy Analytical Mechanics Runner")
    parser.add_argument("prompt", nargs="?", default=None, help="Problem description in Korean or English (omit for interactive mode)")
    parser.add_argument("--name", default="custom_run", help="Output folder name under outputs/")
    parser.add_argument("--mode", choices=["dsl", "code"], default="dsl", help="dsl (JSON->Kane compiler, best for 2B~26B) or code (free-form SymPy)")
    parser.add_argument("--backend", choices=["ollama", "openai"], default="ollama")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default="auto", help="Model name or 'auto' (auto-detects on OpenAI/PolyStrata, defaults to gemma4:e2b on Ollama)")
    parser.add_argument("--max-retries", type=int, default=3)
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args()

    model_name = args.model
    if model_name == "auto":
        if args.backend == "openai":
            model_name = detect_openai_model(args.base_url, fallback="gemma4")
            print(f"[INFO] Detected local model on {args.base_url}: {model_name}")
        else:
            model_name = "gemma4:e2b"

    def dispatch(user_prompt: str, run_name: str, mode: str) -> bool:
        if mode == "dsl":
            ok, _ = run_dsl_problem(
                prompt=user_prompt,
                run_name=run_name,
                backend=args.backend,
                base_url=args.base_url,
                model=model_name,
                max_retries=args.max_retries,
            )
            return ok
        ok, _ = run_problem(
            prompt=user_prompt,
            run_name=run_name,
            backend=args.backend,
            base_url=args.base_url,
            model=model_name,
            max_retries=args.max_retries,
            python_exe=args.python,
        )
        return ok

    # Interactive REPL mode when no prompt argument is provided
    if not args.prompt:
        mode = args.mode
        run_idx = 1
        print("=" * 64)
        print(f" eq_dynamic Interactive Mode | backend={args.backend} | model={model_name}")
        print(f" Endpoint : {args.base_url} | mode={mode}")
        print(" Commands : /dsl (JSON 양식 모드), /code (자유 SymPy 모드), /quit (종료)")
        print("=" * 64)
        while True:
            try:
                user_in = input(f"\n[{mode}] 문제를 설명하세요 > ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n종료합니다.")
                break
            if not user_in:
                continue
            if user_in.lower() in ("/quit", "/exit", "exit", "quit"):
                break
            if user_in.lower() == "/dsl":
                mode = "dsl"
                print("[INFO] 모드를 'dsl' (JSON -> 결정론적 Kane 컴파일러)로 전환했습니다.")
                continue
            if user_in.lower() == "/code":
                mode = "code"
                print("[INFO] 모드를 'code' (자유 SymPy 코드 생성, 26B+ 권장)로 전환했습니다.")
                continue
            ts_name = f"run_{time.strftime('%Y%m%d_%H%M%S')}_{run_idx}"
            run_idx += 1
            dispatch(user_in, ts_name, mode)
        sys.exit(0)

    ok = dispatch(args.prompt, args.name, args.mode)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
