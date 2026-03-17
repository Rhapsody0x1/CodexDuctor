"""Resolved Codex runtime settings derived from ductor config and local profile."""

from __future__ import annotations

from dataclasses import dataclass

from ductor_bot.cli.codex_profile import (
    CODEX_CONTEXT_MODE_1M,
    CODEX_CONTEXT_MODE_INHERIT,
    CODEX_CONTEXT_MODE_STANDARD,
    CODEX_ONE_M_AUTO_COMPACT_TOKEN_LIMIT,
    CODEX_ONE_M_CONTEXT_WINDOW,
    CODEX_SERVICE_TIER_FAST,
    CODEX_SERVICE_TIER_FLEX,
    CODEX_SERVICE_TIER_INHERIT,
    CODEX_STANDARD_CONTEXT_WINDOW,
    CodexRuntimeProfile,
    normalize_codex_context_mode,
    normalize_codex_service_tier,
)


@dataclass(frozen=True, slots=True)
class CodexRuntimeSelection:
    """Effective Codex runtime settings used by ductor."""

    service_tier: str
    fast_mode: bool
    context_mode: str
    context_window: int
    auto_compact_token_limit: int | None
    model_provider: str
    mirror_mode: bool

    @property
    def context_label(self) -> str:
        return "1M" if self.context_mode == CODEX_CONTEXT_MODE_1M else "272K"

    @property
    def fast_label(self) -> str:
        return "on" if self.fast_mode else "off"


def codex_runtime_lines(
    *,
    reasoning_effort: str,
    service_tier_pref: str | None,
    context_mode_pref: str | None,
    profile: CodexRuntimeProfile | None = None,
) -> list[str]:
    """Return concise user-facing Codex runtime lines."""
    runtime = resolve_codex_runtime_selection(
        service_tier_pref=service_tier_pref,
        context_mode_pref=context_mode_pref,
        profile=profile,
    )
    lines = [
        f"Fast mode: {runtime.fast_label}",
        f"Context: {runtime.context_label}",
    ]
    if reasoning_effort:
        lines.append(f"Reasoning: {reasoning_effort}")
    if runtime.model_provider:
        lines.append(f"Model provider: {runtime.model_provider}")
    return lines


def resolve_codex_runtime_selection(
    *,
    service_tier_pref: str | None,
    context_mode_pref: str | None,
    profile: CodexRuntimeProfile | None = None,
) -> CodexRuntimeSelection:
    """Resolve effective Fast/context settings from ductor config plus local Codex defaults."""
    runtime_profile = profile or CodexRuntimeProfile()

    requested_tier = normalize_codex_service_tier(service_tier_pref)
    if requested_tier == CODEX_SERVICE_TIER_INHERIT:
        resolved_tier = (
            runtime_profile.service_tier.lower()
            if runtime_profile.service_tier.lower()
            in {CODEX_SERVICE_TIER_FAST, CODEX_SERVICE_TIER_FLEX}
            else CODEX_SERVICE_TIER_FLEX
        )
    else:
        resolved_tier = requested_tier

    requested_context = normalize_codex_context_mode(context_mode_pref)
    if requested_context == CODEX_CONTEXT_MODE_INHERIT:
        resolved_context = (
            CODEX_CONTEXT_MODE_1M
            if runtime_profile.is_one_m_context
            else CODEX_CONTEXT_MODE_STANDARD
        )
    else:
        resolved_context = requested_context

    if resolved_context == CODEX_CONTEXT_MODE_1M:
        context_window = CODEX_ONE_M_CONTEXT_WINDOW
        auto_compact = CODEX_ONE_M_AUTO_COMPACT_TOKEN_LIMIT
    else:
        context_window = CODEX_STANDARD_CONTEXT_WINDOW
        auto_compact = None

    return CodexRuntimeSelection(
        service_tier=resolved_tier,
        fast_mode=resolved_tier == CODEX_SERVICE_TIER_FAST,
        context_mode=resolved_context,
        context_window=context_window,
        auto_compact_token_limit=auto_compact,
        model_provider=runtime_profile.model_provider,
        mirror_mode=runtime_profile.is_mirror,
    )
