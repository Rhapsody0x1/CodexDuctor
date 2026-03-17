"""Persistent cache for Codex models with periodic refresh."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Self

from ductor_bot.cli.codex_discovery import CodexModelInfo, discover_codex_models
from ductor_bot.cli.model_cache import BaseModelCache

_LEGACY_DISCOVERY_IDS = frozenset({"gpt-5.1-codex", "gpt-5.1-codex-mini", "gpt-5.1"})

# Hardcoded fallback when discovery and disk cache both fail.
_FALLBACK_CODEX_MODELS: tuple[CodexModelInfo, ...] = (
    CodexModelInfo(
        id="gpt-5.3-codex",
        display_name="gpt-5.3-codex",
        description="Latest frontier agentic coding model.",
        supported_efforts=("low", "medium", "high", "xhigh"),
        default_effort="medium",
        is_default=True,
        input_modalities=("text", "image"),
        supports_personality=True,
        upgrade="gpt-5.4",
    ),
    CodexModelInfo(
        id="gpt-5.4",
        display_name="gpt-5.4",
        description="Latest frontier agentic coding model.",
        supported_efforts=("low", "medium", "high", "xhigh"),
        default_effort="medium",
        is_default=False,
        input_modalities=("text", "image"),
        supports_personality=True,
    ),
    CodexModelInfo(
        id="gpt-5.2-codex",
        display_name="gpt-5.2-codex",
        description="Frontier agentic coding model.",
        supported_efforts=("low", "medium", "high", "xhigh"),
        default_effort="medium",
        is_default=False,
        input_modalities=("text", "image"),
        supports_personality=True,
        upgrade="gpt-5.4",
    ),
    CodexModelInfo(
        id="gpt-5.1-codex-max",
        display_name="gpt-5.1-codex-max",
        description="Codex-optimized flagship for deep and fast reasoning.",
        supported_efforts=("low", "medium", "high", "xhigh"),
        default_effort="medium",
        is_default=False,
        input_modalities=("text", "image"),
        supports_personality=False,
        upgrade="gpt-5.4",
    ),
    CodexModelInfo(
        id="gpt-5.2",
        display_name="gpt-5.2",
        description="Latest frontier model with improvements across knowledge, reasoning and coding.",
        supported_efforts=("low", "medium", "high", "xhigh"),
        default_effort="medium",
        is_default=False,
        input_modalities=("text", "image"),
        supports_personality=False,
        upgrade="gpt-5.4",
    ),
    CodexModelInfo(
        id="gpt-5.1-codex-mini",
        display_name="gpt-5.1-codex-mini",
        description="Optimized for codex. Cheaper, faster, but less capable.",
        supported_efforts=("medium", "high"),
        default_effort="medium",
        is_default=False,
        input_modalities=("text", "image"),
        supports_personality=False,
        upgrade="gpt-5.4",
    ),
)


@dataclass(frozen=True)
class CodexModelCache(BaseModelCache):
    """Immutable cache of Codex models with refresh logic."""

    last_updated: str  # ISO 8601 timestamp
    models: list[CodexModelInfo]

    @classmethod
    def _provider_name(cls) -> str:
        return "Codex"

    @classmethod
    async def _discover(cls) -> list[CodexModelInfo]:
        discovered = await discover_codex_models()
        return cls._normalize_discovered_models(discovered)

    @classmethod
    def _empty_models(cls) -> list[CodexModelInfo]:
        return []

    @classmethod
    def _fallback_models(cls) -> list[CodexModelInfo]:
        return list(_FALLBACK_CODEX_MODELS)

    @classmethod
    def _normalize_discovered_models(cls, models: list[CodexModelInfo]) -> list[CodexModelInfo]:
        """Patch up legacy app-server results seen in detached/background environments.

        Some Codex environments return an outdated 3-model list
        (``gpt-5.1-codex``, ``gpt-5.1-codex-mini``, ``gpt-5.1``) even though
        newer models are available in interactive shells. When that exact legacy
        shape appears, prefer the maintained fallback set so selectors and
        validation continue to expose modern Codex-capable models.
        """
        if not models:
            return models

        discovered_ids = {model.id for model in models}
        if discovered_ids and discovered_ids.issubset(_LEGACY_DISCOVERY_IDS):
            return cls._fallback_models()

        return models

    def get_model(self, model_id: str) -> CodexModelInfo | None:
        """Look up model by ID."""
        for model in self.models:
            if model.id == model_id:
                return model
        return None

    def validate_model(self, model_id: str) -> bool:
        """Check if model exists in cache."""
        return self.get_model(model_id) is not None

    def validate_reasoning_effort(self, model_id: str, effort: str) -> bool:
        """Check if effort is supported by model."""
        model = self.get_model(model_id)
        if model is None:
            return False
        if not model.supported_efforts:
            return False
        return effort in model.supported_efforts

    def to_json(self) -> dict[str, Any]:
        """Serialize for persistence."""
        return {
            "last_updated": self.last_updated,
            "models": [
                {
                    "id": m.id,
                    "display_name": m.display_name,
                    "description": m.description,
                    "supported_efforts": list(m.supported_efforts),
                    "default_effort": m.default_effort,
                    "is_default": m.is_default,
                    "input_modalities": list(m.input_modalities),
                    "supports_personality": m.supports_personality,
                    "upgrade": m.upgrade,
                    "upgrade_info": m.upgrade_info,
                }
                for m in self.models
            ],
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Self:
        """Deserialize from JSON."""
        models = [
            CodexModelInfo(
                id=m["id"],
                display_name=m["display_name"],
                description=m["description"],
                supported_efforts=tuple(m["supported_efforts"]),
                default_effort=m["default_effort"],
                is_default=m["is_default"],
                input_modalities=tuple(m.get("input_modalities", [])),
                supports_personality=bool(m.get("supports_personality", False)),
                upgrade=m.get("upgrade"),
                upgrade_info=m.get("upgrade_info")
                if isinstance(m.get("upgrade_info"), dict)
                else None,
            )
            for m in data["models"]
        ]

        return cls(
            last_updated=data["last_updated"],
            models=models,
        )
