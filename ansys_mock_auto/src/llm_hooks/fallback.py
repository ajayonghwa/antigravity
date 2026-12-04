"""Fallback interfaces for delegating ambiguous geometry/FEA decisions to a local LLM.

On MacBook (``USE_MOCK=True``), ``MockLLMHook`` provides deterministic responses
for automated testing. On the air-gapped Windows 11 workstation (``USE_MOCK=False``),
``PolyStrataLLMHook`` (default, OpenAI-compatible ``/v1/chat/completions`` on port
8080) or ``OllamaLLMHook`` (optional) runs using Python stdlib ``urllib`` only,
automatically attaching grounding context from ``ansys_knowledge_v261.sqlite``.
"""

from __future__ import annotations

import json
import re
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable

import config

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)
_THINK_BLOCK_RE = re.compile(r"<(?:thought|think)>.*?</(?:thought|think)>", re.DOTALL | re.IGNORECASE)


def _extract_json_object(text: str) -> dict[str, Any]:
    """Parse raw JSON, stripping optional <thought>/<think> blocks and ```json fences."""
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


def _lookup_grounding_context(knowledge_db_path: str | None, query: str) -> str:
    if not knowledge_db_path:
        return ""
    try:
        from src.knowledge.search import AnsysKnowledgeBase

        kb = AnsysKnowledgeBase(knowledge_db_path)
        return kb.format_context_for_llm(query, limit=4)
    except Exception:
        return ""


@dataclass(frozen=True)
class GeometryDecisionRequest:
    """Structured prompt payload for non-deterministic geometry or FEA exceptions."""

    task: str
    geometry_summary: dict[str, Any]
    candidate_actions: list[str]
    error_context: str = ""


@dataclass(frozen=True)
class GeometryDecisionResponse:
    """Structured decision returned by a fallback LLM hook."""

    selected_action: str
    rationale: str
    parameters: dict[str, Any] = field(default_factory=dict)
    source: str = "mock"


class BaseLLMHook(ABC):
    """Abstract interface for offline LLM fallback handlers."""

    @abstractmethod
    def decide(self, request: GeometryDecisionRequest) -> GeometryDecisionResponse:
        """Resolve an ambiguous automation situation."""


class MockLLMHook(BaseLLMHook):
    """Deterministic fallback hook for local MacBook development and pytest."""

    def __init__(
        self,
        handler: Callable[[GeometryDecisionRequest], GeometryDecisionResponse] | None = None,
    ) -> None:
        self._handler = handler
        self.call_history: list[GeometryDecisionRequest] = []

    def decide(self, request: GeometryDecisionRequest) -> GeometryDecisionResponse:
        self.call_history.append(request)
        if self._handler is not None:
            return self._handler(request)
        action = request.candidate_actions[0] if request.candidate_actions else "MANUAL_REVIEW"
        return GeometryDecisionResponse(
            selected_action=action,
            rationale="MockLLMHook selected the first candidate action deterministically.",
            parameters={},
            source="mock",
        )


class PolyStrataLLMHook(BaseLLMHook):
    """Offline Windows 11 PolyStrata hook via OpenAI-compatible ``/v1/chat/completions``."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout_sec: int | None = None,
        knowledge_db_path: str | None = None,
    ) -> None:
        self.base_url = (base_url or config.POLYSTRATA_BASE_URL).rstrip("/")
        self.model = model or config.POLYSTRATA_MODEL
        self.api_key = api_key or config.POLYSTRATA_API_KEY
        self.timeout_sec = timeout_sec or config.LLM_TIMEOUT_SEC
        self.knowledge_db_path = knowledge_db_path or (
            str(config.KNOWLEDGE_DB_PATH) if config.KNOWLEDGE_DB_PATH.exists() else None
        )

    @property
    def chat_completions_url(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def _build_payload(self, request: GeometryDecisionRequest) -> dict[str, Any]:
        system_msg = (
            f"You are an offline ANSYS {config.ANSYS_VERSION} FEA geometry decision helper. "
            "Respond strictly with a single JSON object containing keys: "
            "selected_action, rationale, parameters."
        )
        grounding = _lookup_grounding_context(self.knowledge_db_path, request.task)
        user_payload = json.dumps(
            {
                "task": request.task,
                "ansys_version": config.ANSYS_VERSION,
                "unit_system": config.UNIT_SYSTEM,
                "geometry_summary": request.geometry_summary,
                "candidate_actions": request.candidate_actions,
                "error_context": request.error_context,
                "reference_context": grounding,
            },
            ensure_ascii=False,
        )
        return {
            "model": self.model,
            "temperature": 0.0,
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_payload},
            ],
        }

    def decide(self, request: GeometryDecisionRequest) -> GeometryDecisionResponse:
        body = json.dumps(self._build_payload(request)).encode("utf-8")
        req = urllib.request.Request(
            self.chat_completions_url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
            raw = json.loads(resp.read().decode("utf-8"))

        message_text = raw["choices"][0]["message"]["content"]
        content = _extract_json_object(message_text)
        selected = str(content["selected_action"])
        if request.candidate_actions and selected not in request.candidate_actions:
            raise ValueError(
                f"Local LLM returned action {selected!r} outside candidate_actions "
                f"{request.candidate_actions!r}."
            )
        return GeometryDecisionResponse(
            selected_action=selected,
            rationale=str(content.get("rationale", "")),
            parameters=dict(content.get("parameters", {})),
            source=f"polystrata:{self.model}",
        )


class OllamaLLMHook(BaseLLMHook):
    """Optional offline Windows 11 Ollama REST hook using Python stdlib only."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout_sec: int | None = None,
        knowledge_db_path: str | None = None,
    ) -> None:
        self.base_url = (base_url or config.OLLAMA_BASE_URL).rstrip("/")
        self.model = model or config.OLLAMA_MODEL
        self.timeout_sec = timeout_sec or config.OLLAMA_TIMEOUT_SEC
        self.knowledge_db_path = knowledge_db_path or (
            str(config.KNOWLEDGE_DB_PATH) if config.KNOWLEDGE_DB_PATH.exists() else None
        )

    def decide(self, request: GeometryDecisionRequest) -> GeometryDecisionResponse:
        system_msg = (
            f"You are an offline ANSYS {config.ANSYS_VERSION} FEA geometry decision helper. "
            "Respond strictly with JSON containing keys: "
            "selected_action, rationale, parameters."
        )
        grounding = _lookup_grounding_context(self.knowledge_db_path, request.task)
        user_payload = json.dumps(
            {
                "task": request.task,
                "ansys_version": config.ANSYS_VERSION,
                "unit_system": config.UNIT_SYSTEM,
                "geometry_summary": request.geometry_summary,
                "candidate_actions": request.candidate_actions,
                "error_context": request.error_context,
                "reference_context": grounding,
            },
            ensure_ascii=False,
        )
        body = json.dumps(
            {
                "model": self.model,
                "format": "json",
                "stream": False,
                "messages": [
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_payload},
                ],
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
            raw = json.loads(resp.read().decode("utf-8"))

        content = _extract_json_object(raw["message"]["content"])
        return GeometryDecisionResponse(
            selected_action=str(content["selected_action"]),
            rationale=str(content.get("rationale", "")),
            parameters=dict(content.get("parameters", {})),
            source=f"ollama:{self.model}",
        )


def create_llm_hook(
    use_mock: bool | None = None,
    provider: str | None = None,
) -> BaseLLMHook:
    """Factory switching between ``MockLLMHook``, ``PolyStrataLLMHook`` (default), and ``OllamaLLMHook``."""
    mock_mode = config.is_mock_llm(use_mock)
    if mock_mode:
        return MockLLMHook()

    selected = (provider or config.LLM_PROVIDER).strip().lower()
    if selected == "polystrata":
        return PolyStrataLLMHook()
    if selected == "ollama":
        return OllamaLLMHook()
    raise ValueError(f"Unsupported LLM_PROVIDER {selected!r}; expected 'polystrata' or 'ollama'.")
