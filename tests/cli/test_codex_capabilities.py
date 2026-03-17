"""Tests for Codex model badge helpers."""

from __future__ import annotations

from ductor_bot.cli.codex_capabilities import codex_model_badges
from ductor_bot.cli.codex_discovery import CodexModelInfo


def test_codex_model_badges_only_include_stable_model_capabilities() -> None:
    model = CodexModelInfo(
        id="gpt-5.4",
        display_name="gpt-5.4",
        description="Flagship",
        supported_efforts=("medium", "high"),
        default_effort="medium",
        is_default=True,
        input_modalities=("text", "image"),
    )

    assert codex_model_badges(model) == ("Image",)


def test_codex_model_badges_do_not_mark_runtime_modes() -> None:
    model = CodexModelInfo(
        id="gpt-5.1-codex-mini",
        display_name="gpt-5.1-codex-mini",
        description="Mini",
        supported_efforts=("medium", "high"),
        default_effort="medium",
        is_default=False,
    )

    assert codex_model_badges(model) == ()
