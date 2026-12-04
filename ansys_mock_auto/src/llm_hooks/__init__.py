"""Fallback LLM hook interfaces for offline PolyStrata (OpenAI-compatible) and Ollama."""

from .fallback import (
    BaseLLMHook,
    GeometryDecisionRequest,
    GeometryDecisionResponse,
    MockLLMHook,
    OllamaLLMHook,
    PolyStrataLLMHook,
    create_llm_hook,
)

__all__ = [
    "BaseLLMHook",
    "GeometryDecisionRequest",
    "GeometryDecisionResponse",
    "MockLLMHook",
    "OllamaLLMHook",
    "PolyStrataLLMHook",
    "create_llm_hook",
]
