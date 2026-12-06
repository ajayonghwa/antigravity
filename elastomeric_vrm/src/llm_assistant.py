"""Offline Local-LLM-driven fitting & ANSYS APDL/Workbench command generator.

Design Principle (Zero-Hallucination Constrained Tool Pipeline):
    1. The local LLM (MacBook Ollama `gemma4:e4b` OR Offline Windows 11 PolyStrata
       `gemma4:26b` / llama.cpp OpenAI-compatible server) NEVER writes raw APDL syntax
       or guesses curve-fit parameters.
    2. Stage 1 (LLM -> Strict JSON Plan):
       Python inspects CSV headers + sample rows + min/max stats and passes them along
       with the user's Korean/English instruction to the local LLM. The LLM outputs ONLY
       a constrained JSON plan (column indices, unit conversions, fitting flags, and
       ANSYS target mode).
    3. Stage 2 (Deterministic Python Engine):
       Converts CSV units strictly into `mm-tonne-s-N-MPa`, runs the hybrid DE+TRF
       hysteresis optimizer (`fitter.py`), and renders BOTH Workbench and Classic MAPDL
       APDL snippets from fixed, audited templates (`apdl_export.py`) where ONLY the
       validated numeric Real Constants and target IDs vary.
    4. Stage 3 (LLM -> Concise Korean Engineering Summary):
       Summarizes the verified fit metrics (`NRMSE`, `R^2`, energy error, asymmetry)
       and generated output files for the engineer.

Zero external HTTP dependencies: uses Python stdlib `urllib.request` only for full
air-gapped Windows 11 portability.
"""

from __future__ import annotations

import csv
import json
import re
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod


def _urlopen_local_safe(req: urllib.request.Request, timeout: int):
    """Open URL, bypassing HTTP(S)_PROXY for loopback addresses (critical on corporate/offline PCs)."""
    host = (urllib.parse.urlparse(req.full_url).hostname or "").lower()
    if host in ("127.0.0.1", "localhost", "::1"):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Tuple

import numpy as np

from elastomeric_vrm.config import DEFAULT_N_SPRINGS, Isolator3DParams, MAX_RADIAL_SPRINGS
from elastomeric_vrm.src.apdl_export import (
    generate_mapdl_standalone_snippet,
    generate_workbench_spring_snippet,
    save_mapdl_snippet,
    save_workbench_snippet,
)
from elastomeric_vrm.src.fitter import (
    HorizontalFitResult,
    VerticalFitResult,
    VerticalSplitFitResult,
    fit_horizontal_msem,
    fit_vertical_asymmetric_vrm,
    fit_vertical_split_vrm,
    load_biaxial_csv,
    load_uniaxial_csv,
)

# Deterministic unit conversion factors to `mm-tonne-s-N-MPa`
DISP_TO_MM: dict[str, float] = {
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
    "in": 25.4,
    "inch": 25.4,
}

FORCE_TO_N: dict[str, float] = {
    "n": 1.0,
    "kn": 1000.0,
    "mn": 1.0e6,
    "kgf": 9.80665,
    "tf": 9806.65,
    "tonf": 9806.65,
    "lbf": 4.448221615,
    "kip": 4448.221615,
}

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)
_THINK_BLOCK_RE = re.compile(
    r"<(?:thought|think)>.*?</(?:thought|think)>", re.DOTALL | re.IGNORECASE
)


def extract_json_object(text: str) -> dict[str, Any]:
    """Parse JSON from an LLM reply, stripping <thought>/<think> tags and markdown fences."""
    cleaned = _THINK_BLOCK_RE.sub("", text).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        m = _JSON_FENCE_RE.search(cleaned)
        if m:
            return json.loads(m.group(1))
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def inspect_csv_preview(csv_path: Path | str, max_rows: int = 5) -> dict[str, Any]:
    """Extract compact metadata (header, sample rows, column min/max) for LLM schema detection."""
    path = Path(csv_path)
    rows: list[list[str]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        for row in reader:
            if row and any(cell.strip() for cell in row):
                rows.append([c.strip() for c in row])

    if not rows:
        raise ValueError(f"Empty CSV file: {path}")

    # Heuristic check whether first row is a text header
    def _is_float(s: str) -> bool:
        try:
            float(s)
            return True
        except ValueError:
            return False

    has_header_guess = not all(_is_float(c) for c in rows[0])
    header = rows[0] if has_header_guess else [f"col_{i}" for i in range(len(rows[0]))]
    data_rows = rows[1:] if has_header_guess else rows
    n_cols = len(header)

    col_stats: list[dict[str, Any]] = []
    for ci in range(n_cols):
        vals = []
        for r in data_rows:
            if ci < len(r) and _is_float(r[ci]):
                vals.append(float(r[ci]))
        if vals:
            col_stats.append(
                {
                    "index": ci,
                    "name": header[ci],
                    "min": round(min(vals), 6),
                    "max": round(max(vals), 6),
                }
            )
        else:
            col_stats.append({"index": ci, "name": header[ci], "min": None, "max": None})

    return {
        "filename": path.name,
        "num_rows": len(data_rows),
        "num_cols": n_cols,
        "has_header_guess": has_header_guess,
        "header": header,
        "sample_rows": data_rows[:max_rows],
        "column_stats": col_stats,
    }


# =============================================================================
# Local LLM Clients (Stdlib urllib only — Mac Ollama & Windows PolyStrata/llama.cpp)
# =============================================================================


class BaseLocalLLMClient(ABC):
    """Minimal chat-completion interface for offline local LLMs."""

    @abstractmethod
    def chat(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        """Send a single-turn chat request and return assistant text."""


class OpenAICompatibleLLMClient(BaseLocalLLMClient):
    """Client for OpenAI-compatible local servers (Ollama `:11434/v1` or PolyStrata `:8080/v1`)."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434/v1",
        model: str = "gemma4:e4b",
        api_key: str = "local-offline",
        timeout_sec: int = 120,
        temperature: float = 0.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout_sec = int(timeout_sec)
        self.temperature = float(temperature)

    @property
    def completions_url(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def chat(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.completions_url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with _urlopen_local_safe(req, timeout=self.timeout_sec) as resp:
            raw = resp.read().decode("utf-8")
        data = json.loads(raw)
        msg = data["choices"][0]["message"]
        content = msg.get("content") or ""
        return _THINK_BLOCK_RE.sub("", content).strip()


class OllamaNativeLLMClient(BaseLocalLLMClient):
    """Native Ollama `/api/chat` client (explicitly sets `think: false` for fast Gemma 4 JSON)."""

    def __init__(
        self,
        host: str = "http://127.0.0.1:11434",
        model: str = "gemma4:e4b",
        timeout_sec: int = 120,
        temperature: float = 0.0,
        disable_thinking: bool = True,
    ) -> None:
        self.host = host.rstrip("/")
        self.model = model
        self.timeout_sec = int(timeout_sec)
        self.temperature = float(temperature)
        self.disable_thinking = bool(disable_thinking)

    def chat(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "stream": False,
            "options": {"temperature": self.temperature},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_mode:
            payload["format"] = "json"
        if self.disable_thinking:
            payload["think"] = False

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.host}/api/chat",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with _urlopen_local_safe(req, timeout=self.timeout_sec) as resp:
            raw = resp.read().decode("utf-8")
        data = json.loads(raw)
        content = data.get("message", {}).get("content", "")
        return _THINK_BLOCK_RE.sub("", content).strip()


class MockLLMClient(BaseLocalLLMClient):
    """Deterministic local mock LLM client for offline unit tests."""

    def __init__(
        self,
        plan_response: Optional[dict[str, Any]] = None,
        summary_response: str = "피팅 및 ANSYS 커맨드 생성이 정상 완료되었습니다.",
        custom_handler: Optional[Callable[[str, str, bool], str]] = None,
    ) -> None:
        self.plan_response = plan_response
        self.summary_response = summary_response
        self.custom_handler = custom_handler
        self.calls: list[dict[str, Any]] = []

    def chat(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        self.calls.append(
            {"system": system_prompt, "user": user_prompt, "json_mode": json_mode}
        )
        if self.custom_handler is not None:
            return self.custom_handler(system_prompt, user_prompt, json_mode)
        if json_mode:
            plan = self.plan_response or {
                "horizontal": {
                    "biaxial": False,
                    "has_header": True,
                    "u_col": 0,
                    "f_col": 1,
                    "disp_unit": "mm",
                    "force_unit": "N",
                    "include_hardening": True,
                    "n_springs": DEFAULT_N_SPRINGS,
                },
                "vertical": {
                    "has_header": True,
                    "u_col": 0,
                    "f_col": 1,
                    "disp_unit": "mm",
                    "force_unit": "N",
                    "include_hardening": True,
                    "flip_sign": False,
                },
                "ansys": {
                    "workbench_mode": "spring",
                    "target_cm_name": None,
                    "keyopt1": 0,
                    "et_id": 1,
                    "real_id": 1,
                },
                "notes": "MockLLMClient default plan.",
            }
            return json.dumps(plan, ensure_ascii=False)
        return self.summary_response


# =============================================================================
# Validated Fitting Plan Schema & End-to-End Orchestrator
# =============================================================================


@dataclass(frozen=True)
class AxisCSVPlan:
    has_header: bool = True
    u_col: int = 0
    f_col: int = 1
    biaxial: bool = False
    biaxial_cols: Tuple[int, int, int, int] = (0, 1, 2, 3)
    disp_unit: str = "mm"
    force_unit: str = "N"
    include_hardening: bool = True
    n_springs: int = DEFAULT_N_SPRINGS
    flip_sign: bool = False
    allow_leaf: bool = True
    loss_mode: str = "all"  # "all" | "stabilized"

    def disp_scale(self) -> float:
        key = self.disp_unit.strip().lower()
        if key not in DISP_TO_MM:
            raise ValueError(f"Unsupported displacement unit '{self.disp_unit}'")
        return DISP_TO_MM[key]

    def force_scale(self) -> float:
        key = self.force_unit.strip().lower()
        if key not in FORCE_TO_N:
            raise ValueError(f"Unsupported force unit '{self.force_unit}'")
        return FORCE_TO_N[key]


@dataclass(frozen=True)
class AnsysExportPlan:
    workbench_mode: str = "spring"  # "spring" (_sid) | "line_body" (matid) | "named_selection"
    target_cm_name: Optional[str] = None
    keyopt1: int = 0
    et_id: int = 1
    real_id: int = 1


@dataclass(frozen=True)
class FittingWorkflowPlan:
    horizontal: AxisCSVPlan
    vertical: AxisCSVPlan
    ansys: AnsysExportPlan
    vertical_split: bool = False
    vertical_tension: Optional[AxisCSVPlan] = None
    vertical_compression: Optional[AxisCSVPlan] = None
    notes: str = ""


@dataclass(frozen=True)
class AssistantRunResult:
    plan: FittingWorkflowPlan
    params: Isolator3DParams
    horizontal_fit: HorizontalFitResult
    vertical_fit: VerticalFitResult | VerticalSplitFitResult
    workbench_snippet: str
    mapdl_snippet: str
    summary_ko: str
    saved_files: dict[str, str]


_PLANNER_SYSTEM_PROMPT = """You are an offline ANSYS FEA elastomeric isolator data-parsing planner.
Given CSV previews (headers, sample rows, column min/max) and a user request, output STRICTLY a single JSON object (no markdown, no extra text).
Do NOT write APDL commands or estimate model parameters — Python handles fitting and APDL rendering deterministically.

Two vertical input modes exist:
  A) Combined vertical CSV (`vertical_csv_preview` present): populate "vertical".
  B) Split Case-1 CSVs (`vertical_tension_csv_preview` AND `vertical_compression_csv_preview` present):
     populate BOTH "vertical_tension" AND "vertical_compression" (and set "allow_leaf": true, "loss_mode": "stabilized" unless user requests otherwise).

Required JSON schema:
{
  "horizontal": {
    "biaxial": false,
    "has_header": true,
    "u_col": 0,
    "f_col": 1,
    "biaxial_cols": [0, 1, 2, 3],
    "disp_unit": "mm",
    "force_unit": "N",
    "include_hardening": true,
    "n_springs": 12
  },
  "vertical": {
    "has_header": true,
    "u_col": 0,
    "f_col": 1,
    "disp_unit": "mm",
    "force_unit": "N",
    "include_hardening": true,
    "flip_sign": false,
    "allow_leaf": false,
    "loss_mode": "all"
  },
  "vertical_tension": {
    "has_header": true,
    "u_col": 0,
    "f_col": 1,
    "disp_unit": "mm",
    "force_unit": "N",
    "include_hardening": true,
    "flip_sign": false,
    "allow_leaf": true,
    "loss_mode": "stabilized"
  },
  "vertical_compression": {
    "has_header": true,
    "u_col": 0,
    "f_col": 1,
    "disp_unit": "mm",
    "force_unit": "N",
    "include_hardening": true,
    "flip_sign": false,
    "allow_leaf": true,
    "loss_mode": "stabilized"
  },
  "ansys": {
    "workbench_mode": "spring",
    "target_cm_name": null,
    "keyopt1": 0,
    "et_id": 1,
    "real_id": 1
  },
  "notes": "Brief Korean explanation of detected columns, units, leaf/loss mode, and ANSYS mode."
}

Rules:
- Allowed disp_unit: "mm", "cm", "m", "in".
- Allowed force_unit: "N", "kN", "MN", "kgf", "tf", "lbf", "kip".
- Carefully inspect column names (e.g. skip a time column if present!).
- For vertical data, tension must be positive (+u, +F) and compression negative (-u, -F).
  In split mode, if compression CSV stores positive numbers (compression-positive convention), set "flip_sign": true on "vertical_compression" ONLY!
- loss_mode: "stabilized" (recommended for split re-tests with non-zero relaxed initial force) or "all".
- workbench_mode: "spring" (default, uses _sid), "line_body" (uses matid), or "named_selection" (requires non-null target_cm_name string).
- keyopt1: 0 (global X/Y shear + Z vertical, default) or 1 (element-aligned Z).
- n_springs: integer between 4 and 16 (default 12).
"""


def _coerce_axis_plan(
    raw: dict[str, Any],
    preview: dict[str, Any],
    default_leaf: bool = False,
    default_loss_mode: str = "all",
) -> AxisCSVPlan:
    n_cols = int(preview["num_cols"])

    def _safe_col(val: Any, default: int) -> int:
        try:
            idx = int(val)
            return idx if 0 <= idx < n_cols else min(default, n_cols - 1)
        except (TypeError, ValueError):
            return min(default, n_cols - 1)

    def _safe_unit(val: Any, table: dict[str, float], default: str) -> str:
        s = str(val or default).strip()
        return s if s.lower() in table else default

    biax_cols_raw = raw.get("biaxial_cols", [0, 1, 2, 3])
    if isinstance(biax_cols_raw, list) and len(biax_cols_raw) == 4 and n_cols >= 4:
        biax_cols = tuple(_safe_col(c, i) for i, c in enumerate(biax_cols_raw))
    else:
        biax_cols = (0, 1, 2, 3)

    try:
        n_spr = max(4, min(MAX_RADIAL_SPRINGS, int(raw.get("n_springs", DEFAULT_N_SPRINGS))))
    except (TypeError, ValueError):
        n_spr = DEFAULT_N_SPRINGS

    loss_m = str(raw.get("loss_mode", default_loss_mode)).strip().lower()
    if loss_m not in ("all", "stabilized"):
        loss_m = default_loss_mode

    return AxisCSVPlan(
        has_header=bool(raw.get("has_header", preview["has_header_guess"])),
        u_col=_safe_col(raw.get("u_col", 0), 0),
        f_col=_safe_col(raw.get("f_col", 1), 1),
        biaxial=bool(raw.get("biaxial", False)) and n_cols >= 4,
        biaxial_cols=biax_cols,  # type: ignore[arg-type]
        disp_unit=_safe_unit(raw.get("disp_unit"), DISP_TO_MM, "mm"),
        force_unit=_safe_unit(raw.get("force_unit"), FORCE_TO_N, "N"),
        include_hardening=bool(raw.get("include_hardening", True)),
        n_springs=n_spr,
        flip_sign=bool(raw.get("flip_sign", False)),
        allow_leaf=bool(raw.get("allow_leaf", default_leaf)),
        loss_mode=loss_m,
    )


def _coerce_plan(
    raw: dict[str, Any],
    h_preview: dict[str, Any],
    v_preview: Optional[dict[str, Any]] = None,
    vt_preview: Optional[dict[str, Any]] = None,
    vc_preview: Optional[dict[str, Any]] = None,
) -> FittingWorkflowPlan:
    """Validate and sanitize LLM JSON plan with safe deterministic fallbacks."""
    h_raw = raw.get("horizontal", {}) if isinstance(raw.get("horizontal"), dict) else {}
    a_raw = raw.get("ansys", {}) if isinstance(raw.get("ansys"), dict) else {}

    h_plan = _coerce_axis_plan(h_raw, h_preview, default_leaf=False, default_loss_mode="all")

    is_split = vt_preview is not None and vc_preview is not None
    if is_split:
        vt_raw = raw.get("vertical_tension", {}) if isinstance(raw.get("vertical_tension"), dict) else {}
        vc_raw = raw.get("vertical_compression", {}) if isinstance(raw.get("vertical_compression"), dict) else {}
        vt_plan = _coerce_axis_plan(vt_raw, vt_preview, default_leaf=True, default_loss_mode="stabilized")
        vc_plan = _coerce_axis_plan(vc_raw, vc_preview, default_leaf=True, default_loss_mode="stabilized")
        v_plan = vt_plan
    else:
        assert v_preview is not None
        v_raw = raw.get("vertical", {}) if isinstance(raw.get("vertical"), dict) else {}
        v_plan = _coerce_axis_plan(v_raw, v_preview, default_leaf=False, default_loss_mode="all")
        vt_plan = None
        vc_plan = None

    wb_mode = str(a_raw.get("workbench_mode", "spring")).strip().lower()
    if wb_mode not in ("spring", "line_body", "named_selection"):
        wb_mode = "spring"
    cm_name = a_raw.get("target_cm_name")
    if cm_name is not None:
        cm_name = str(cm_name).strip() or None
    if wb_mode == "named_selection" and not cm_name:
        cm_name = "CM_ISOLATORS"

    keyopt1 = 1 if str(a_raw.get("keyopt1", 0)).strip() == "1" else 0
    et_id = max(1, int(a_raw.get("et_id", 1) or 1))
    real_id = max(1, int(a_raw.get("real_id", 1) or 1))

    ansys_plan = AnsysExportPlan(
        workbench_mode=wb_mode,
        target_cm_name=cm_name,
        keyopt1=keyopt1,
        et_id=et_id,
        real_id=real_id,
    )
    return FittingWorkflowPlan(
        horizontal=h_plan,
        vertical=v_plan,
        ansys=ansys_plan,
        vertical_split=is_split,
        vertical_tension=vt_plan,
        vertical_compression=vc_plan,
        notes=str(raw.get("notes", "")).strip(),
    )


def run_local_llm_fitting_workflow(
    llm_client: BaseLocalLLMClient,
    horizontal_csv: Path | str,
    vertical_csv: Optional[Path | str] = None,
    vertical_tension_csv: Optional[Path | str] = None,
    vertical_compression_csv: Optional[Path | str] = None,
    user_request: str = "수평/수직 시험데이터를 피팅해서 Workbench Spring과 MAPDL 커맨드를 생성해줘.",
    output_dir: Optional[Path | str] = None,
    maxiter_de: int = 60,
    popsize_de: int = 10,
    seed: int = 42,
    skip_summary_llm: bool = False,
) -> AssistantRunResult:
    """Execute the full 3-stage Local-LLM + deterministic VRM-MSEM fitting & APDL pipeline.

    Supports both:
      - Combined vertical mode: pass `vertical_csv`
      - Case-1 split vertical mode: pass `vertical_tension_csv` AND `vertical_compression_csv`
    """
    is_split = vertical_tension_csv is not None and vertical_compression_csv is not None
    if not is_split and vertical_csv is None:
        raise ValueError(
            "Provide either `vertical_csv` OR both `vertical_tension_csv` and `vertical_compression_csv`."
        )

    h_path = Path(horizontal_csv)
    h_preview = inspect_csv_preview(h_path)

    planner_payload: dict[str, Any] = {
        "user_request": user_request,
        "horizontal_csv_preview": h_preview,
    }
    v_preview = vt_preview = vc_preview = None
    if is_split:
        vt_path = Path(vertical_tension_csv)  # type: ignore[arg-type]
        vc_path = Path(vertical_compression_csv)  # type: ignore[arg-type]
        vt_preview = inspect_csv_preview(vt_path)
        vc_preview = inspect_csv_preview(vc_path)
        planner_payload["vertical_tension_csv_preview"] = vt_preview
        planner_payload["vertical_compression_csv_preview"] = vc_preview
    else:
        v_path = Path(vertical_csv)  # type: ignore[arg-type]
        v_preview = inspect_csv_preview(v_path)
        planner_payload["vertical_csv_preview"] = v_preview

    # --- Stage 1: Constrained JSON planning via Local LLM ---
    planner_input = json.dumps(planner_payload, ensure_ascii=False, indent=2)
    raw_plan_text = llm_client.chat(_PLANNER_SYSTEM_PROMPT, planner_input, json_mode=True)
    raw_plan = extract_json_object(raw_plan_text)
    plan = _coerce_plan(raw_plan, h_preview, v_preview=v_preview, vt_preview=vt_preview, vc_preview=vc_preview)

    # --- Stage 2: Deterministic unit conversion, numerical fitting, and APDL rendering ---
    hp = plan.horizontal
    if hp.biaxial:
        ux, uy, fx, fy = load_biaxial_csv(
            h_path, cols=hp.biaxial_cols, has_header=hp.has_header
        )
        ux = ux * hp.disp_scale()
        uy = uy * hp.disp_scale()
        fx = fx * hp.force_scale()
        fy = fy * hp.force_scale()
        h_fit = fit_horizontal_msem(
            ux,
            fx,
            uy_exp=uy,
            fy_exp=fy,
            n_springs=hp.n_springs,
            include_hardening=hp.include_hardening,
            maxiter_de=maxiter_de,
            popsize_de=popsize_de,
            seed=seed,
        )
    else:
        ux, fx = load_uniaxial_csv(
            h_path, u_col=hp.u_col, f_col=hp.f_col, has_header=hp.has_header
        )
        ux = ux * hp.disp_scale()
        fx = fx * hp.force_scale()
        h_fit = fit_horizontal_msem(
            ux,
            fx,
            n_springs=hp.n_springs,
            include_hardening=hp.include_hardening,
            maxiter_de=maxiter_de,
            popsize_de=popsize_de,
            seed=seed,
        )

    v_fit: VerticalFitResult | VerticalSplitFitResult
    if is_split:
        assert plan.vertical_tension is not None and plan.vertical_compression is not None
        vtp = plan.vertical_tension
        vcp = plan.vertical_compression
        ut, ft = load_uniaxial_csv(vt_path, u_col=vtp.u_col, f_col=vtp.f_col, has_header=vtp.has_header)
        uc, fc = load_uniaxial_csv(vc_path, u_col=vcp.u_col, f_col=vcp.f_col, has_header=vcp.has_header)
        st = -1.0 if vtp.flip_sign else 1.0
        sc = -1.0 if vcp.flip_sign else 1.0
        ut, ft = st * ut * vtp.disp_scale(), st * ft * vtp.force_scale()
        uc, fc = sc * uc * vcp.disp_scale(), sc * fc * vcp.force_scale()
        v_fit = fit_vertical_split_vrm(
            ut,
            ft,
            uc,
            fc,
            include_hardening=(vtp.include_hardening or vcp.include_hardening),
            allow_leaf=(vtp.allow_leaf or vcp.allow_leaf),
            loss_mode=vtp.loss_mode,
            maxiter_de=maxiter_de,
            popsize_de=popsize_de,
            seed=seed,
        )
        v_diag_summary: dict[str, Any] = {
            "mode": "split_case1",
            "loss_mode": vtp.loss_mode,
            "allow_leaf": (vtp.allow_leaf or vcp.allow_leaf),
            "tension": asdict(v_fit.tension_diagnostics),
            "compression": asdict(v_fit.compression_diagnostics),
        }
        v_units_str = (
            f"tension({vtp.disp_unit}->mm, {vtp.force_unit}->N), "
            f"compression({vcp.disp_unit}->mm, {vcp.force_unit}->N)"
        )
    else:
        vp = plan.vertical
        uz, fz = load_uniaxial_csv(
            v_path, u_col=vp.u_col, f_col=vp.f_col, has_header=vp.has_header
        )
        sign = -1.0 if vp.flip_sign else 1.0
        uz = sign * uz * vp.disp_scale()
        fz = sign * fz * vp.force_scale()
        v_fit = fit_vertical_asymmetric_vrm(
            uz,
            fz,
            include_hardening=vp.include_hardening,
            allow_leaf=vp.allow_leaf,
            balance_tension_compression=True,
            loss_mode=vp.loss_mode,
            maxiter_de=maxiter_de,
            popsize_de=popsize_de,
            seed=seed,
        )
        v_diag_summary = asdict(v_fit.diagnostics)
        v_units_str = f"{vp.disp_unit} -> mm, {vp.force_unit} -> N"

    params_3d = Isolator3DParams(horizontal=h_fit.params, vertical=v_fit.params)
    params_3d.validate()

    ap = plan.ansys
    if ap.workbench_mode == "named_selection":
        wb_snippet = generate_workbench_spring_snippet(
            params_3d, keyopt1=ap.keyopt1, target_cm_name=ap.target_cm_name
        )
    elif ap.workbench_mode == "line_body":
        wb_snippet = generate_workbench_spring_snippet(
            params_3d, keyopt1=ap.keyopt1, target_cm_name=None, id_var="matid"
        )
    else:
        wb_snippet = generate_workbench_spring_snippet(
            params_3d, keyopt1=ap.keyopt1, target_cm_name=None, id_var="_sid"
        )

    mapdl_snippet = generate_mapdl_standalone_snippet(
        params_3d, et_id=ap.et_id, real_id=ap.real_id, keyopt1=ap.keyopt1
    )

    saved_files: dict[str, str] = {}
    if output_dir is not None:
        out_p = Path(output_dir)
        out_p.mkdir(parents=True, exist_ok=True)
        wb_file = save_workbench_snippet(
            params_3d,
            out_p / "workbench_snippet.inp",
            keyopt1=ap.keyopt1,
            target_cm_name=ap.target_cm_name if ap.workbench_mode == "named_selection" else None,
            id_var="matid" if ap.workbench_mode == "line_body" else "_sid",
        )
        mapdl_file = save_mapdl_snippet(
            params_3d,
            out_p / "mapdl_standalone.inp",
            et_id=ap.et_id,
            real_id=ap.real_id,
            keyopt1=ap.keyopt1,
        )
        report_file = out_p / "fit_report.json"
        mono_m, band_m = v_fit.params.grid_margins()
        report_payload = {
            "plan": asdict(plan),
            "unit_system": params_3d.unit_system,
            "real_constants": list(params_3d.to_real_constants()),
            "horizontal_params": asdict(h_fit.params),
            "horizontal_diagnostics": asdict(h_fit.diagnostics),
            "vertical_params": asdict(v_fit.params),
            "vertical_diagnostics": v_diag_summary,
            "vertical_monotonicity_margin": mono_m,
            "vertical_band_invariance_margin": band_m,
        }
        report_file.write_text(
            json.dumps(report_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        saved_files = {
            "workbench_snippet": str(wb_file),
            "mapdl_snippet": str(mapdl_file),
            "fit_report": str(report_file),
        }

    # --- Stage 3: Concise Korean engineering summary via Local LLM ---
    if skip_summary_llm:
        if isinstance(v_fit, VerticalSplitFitResult):
            summary_ko = (
                f"피팅 완료 — 수평 NRMSE={h_fit.diagnostics.nrmse_pct:.2f}%, "
                f"수직 인장 NRMSE={v_fit.tension_diagnostics.nrmse_pct:.2f}%, "
                f"수직 압축 NRMSE={v_fit.compression_diagnostics.nrmse_pct:.2f}%."
            )
        else:
            summary_ko = (
                f"피팅 완료 — 수평 NRMSE={h_fit.diagnostics.nrmse_pct:.2f}% "
                f"(R²={h_fit.diagnostics.r2:.4f}), "
                f"수직 NRMSE={v_fit.diagnostics.nrmse_pct:.2f}% "
                f"(R²={v_fit.diagnostics.r2:.4f})."
            )
    else:
        summary_system = (
            "당신은 고무 면진요소 ANSYS 해석 전문 엔지니어입니다. "
            "주어진 피팅 결과 JSON의 수치만 근거로 한국어 5줄 이내로 간결하게 보고하세요. "
            "(1) 단위/컬럼 해석 요약, (2) 수평/수직 피팅 정확도(NRMSE, R², 에너지 오차), "
            "(3) 인장 대비 압축 강성비 및 나뭇잎 계수(eta_t, eta_c) 반영 여부, "
            "(4) Workbench/APDL 적용 주의사항 1줄. "
            "절대 APDL 코드를 다시 작성하거나 숫자를 지어내지 마세요."
        )
        mono_m, band_m = v_fit.params.grid_margins()
        summary_input = json.dumps(
            {
                "plan_notes": plan.notes,
                "horizontal_units": f"{hp.disp_unit} -> mm, {hp.force_unit} -> N",
                "vertical_units": v_units_str,
                "horizontal_diagnostics": asdict(h_fit.diagnostics),
                "vertical_diagnostics": v_diag_summary,
                "compression_to_tension_stiffness_ratio": round(
                    v_fit.params.kv_bc / v_fit.params.kv_bt, 2
                ),
                "eta_t": round(v_fit.params.eta_t, 2),
                "eta_c": round(v_fit.params.eta_c, 2),
                "monotonicity_margin": round(mono_m, 2),
                "band_invariance_margin": round(band_m, 2),
                "workbench_mode": ap.workbench_mode,
                "target_cm_name": ap.target_cm_name,
            },
            ensure_ascii=False,
            indent=2,
        )
        summary_ko = llm_client.chat(summary_system, summary_input, json_mode=False)

    return AssistantRunResult(
        plan=plan,
        params=params_3d,
        horizontal_fit=h_fit,
        vertical_fit=v_fit,
        workbench_snippet=wb_snippet,
        mapdl_snippet=mapdl_snippet,
        summary_ko=summary_ko,
        saved_files=saved_files,
    )
