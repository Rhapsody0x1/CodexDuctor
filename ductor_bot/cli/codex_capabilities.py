"""Codex model display helpers for stable per-model capabilities."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ductor_bot.cli.codex_discovery import CodexModelInfo


def codex_model_badges(model: CodexModelInfo) -> tuple[str, ...]:
    """Return only stable model-level badges.

    Fast mode and 1M context are runtime options, not model identities.
    """
    badges: list[str] = []
    if "image" in model.input_modalities:
        badges.append("Image")
    return tuple(badges)
