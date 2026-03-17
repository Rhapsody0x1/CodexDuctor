"""Read local Codex runtime profile from ``~/.codex/config.toml``."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

CODEX_SERVICE_TIER_INHERIT = "inherit"
CODEX_SERVICE_TIER_FAST = "fast"
CODEX_SERVICE_TIER_FLEX = "flex"

CODEX_CONTEXT_MODE_INHERIT = "inherit"
CODEX_CONTEXT_MODE_STANDARD = "standard"
CODEX_CONTEXT_MODE_1M = "1m"

CODEX_STANDARD_CONTEXT_WINDOW = 272_000
CODEX_ONE_M_CONTEXT_WINDOW = 1_000_000
CODEX_ONE_M_AUTO_COMPACT_TOKEN_LIMIT = 900_000


def normalize_codex_service_tier(value: str | None) -> str:
    """Normalize persisted service-tier config to a supported selector value."""
    lowered = (value or "").strip().lower()
    if lowered in {CODEX_SERVICE_TIER_FAST, CODEX_SERVICE_TIER_FLEX}:
        return lowered
    return CODEX_SERVICE_TIER_INHERIT


def normalize_codex_context_mode(value: str | None) -> str:
    """Normalize persisted context-mode config to a supported selector value."""
    lowered = (value or "").strip().lower()
    if lowered in {CODEX_CONTEXT_MODE_STANDARD, CODEX_CONTEXT_MODE_1M}:
        return lowered
    return CODEX_CONTEXT_MODE_INHERIT


def _parse_optional_int(value: object) -> int | None:
    if isinstance(value, bool):
        parsed: int | None = None
    elif isinstance(value, int):
        parsed = value
    elif isinstance(value, float):
        parsed = int(value)
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            parsed = int(stripped)
        except ValueError:
            parsed = None
    else:
        parsed = None
    return parsed


@dataclass(frozen=True, slots=True)
class CodexRuntimeProfile:
    """Local Codex CLI profile settings relevant to UI and status text."""

    configured_model: str = ""
    reasoning_effort: str = ""
    model_provider: str = ""
    service_tier: str = ""
    model_context_window: int | None = None
    model_auto_compact_token_limit: int | None = None
    base_url: str = ""
    wire_api: str = ""

    @property
    def is_fast_mode(self) -> bool:
        return self.service_tier.lower() == CODEX_SERVICE_TIER_FAST

    @property
    def is_one_m_context(self) -> bool:
        if self.model_context_window is None:
            return False
        return self.model_context_window >= CODEX_ONE_M_CONTEXT_WINDOW

    @property
    def is_mirror(self) -> bool:
        provider = self.model_provider.strip().lower()
        return provider not in ("", "default", "openai")


def read_codex_runtime_profile(codex_home: Path | None = None) -> CodexRuntimeProfile:
    """Read the local Codex profile from ``config.toml``.

    Returns an empty profile on missing or invalid config files.
    """
    home = codex_home or Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config_path = home / "config.toml"
    if not config_path.is_file():
        return CodexRuntimeProfile()

    try:
        data = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return CodexRuntimeProfile()

    provider_name = str(data.get("model_provider") or "").strip()
    providers = data.get("model_providers")
    provider_cfg = providers.get(provider_name) if isinstance(providers, dict) else None
    if not isinstance(provider_cfg, dict):
        provider_cfg = {}

    return CodexRuntimeProfile(
        configured_model=str(data.get("model") or "").strip(),
        reasoning_effort=str(data.get("model_reasoning_effort") or "").strip(),
        model_provider=provider_name,
        service_tier=str(data.get("service_tier") or "").strip(),
        model_context_window=_parse_optional_int(data.get("model_context_window")),
        model_auto_compact_token_limit=_parse_optional_int(
            data.get("model_auto_compact_token_limit")
        ),
        base_url=str(provider_cfg.get("base_url") or "").strip(),
        wire_api=str(provider_cfg.get("wire_api") or "").strip(),
    )
