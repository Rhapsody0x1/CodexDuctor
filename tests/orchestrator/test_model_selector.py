"""Tests for the interactive model selector wizard."""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from ductor_bot.cli.auth import AuthResult, AuthStatus
from ductor_bot.cli.codex_cache import CodexModelCache
from ductor_bot.cli.codex_discovery import CodexModelInfo
from ductor_bot.config import reset_gemini_models, set_gemini_models
from ductor_bot.orchestrator.core import Orchestrator
from ductor_bot.orchestrator.selectors.model_selector import (
    handle_model_callback,
    is_model_selector_callback,
    model_selector_start,
    switch_model,
)
from ductor_bot.session.key import SessionKey

_AUTHED_CLAUDE = AuthResult("claude", AuthStatus.AUTHENTICATED)
_AUTHED_CODEX = AuthResult("codex", AuthStatus.AUTHENTICATED)
_AUTHED_GEMINI = AuthResult("gemini", AuthStatus.AUTHENTICATED)
_NOT_FOUND_CLAUDE = AuthResult("claude", AuthStatus.NOT_FOUND)
_NOT_FOUND_CODEX = AuthResult("codex", AuthStatus.NOT_FOUND)
_NOT_FOUND_GEMINI = AuthResult("gemini", AuthStatus.NOT_FOUND)

_CODEX_MODELS = [
    CodexModelInfo(
        id="gpt-5.4",
        display_name="gpt-5.4",
        description="Flagship",
        supported_efforts=("low", "medium", "high", "xhigh"),
        default_effort="medium",
        is_default=True,
        input_modalities=("text", "image"),
    ),
    CodexModelInfo(
        id="gpt-5.1-codex-mini",
        display_name="gpt-5.1-codex-mini",
        description="Mini",
        supported_efforts=("medium", "high"),
        default_effort="medium",
        is_default=False,
    ),
]


def _patch_auth(auth_map: dict[str, AuthResult]) -> Any:
    return patch(
        "ductor_bot.orchestrator.selectors.model_selector.check_all_auth",
        return_value=auth_map,
    )


@pytest.fixture(autouse=True)
def _reset_gemini_models() -> Any:
    reset_gemini_models()
    yield
    reset_gemini_models()


@contextmanager
def _with_codex_cache(orch: Orchestrator, models: list[CodexModelInfo] | None = None) -> Any:
    cache = CodexModelCache(
        last_updated=datetime.now(UTC).isoformat(),
        models=models if models is not None else _CODEX_MODELS,
    )
    mock_observer = MagicMock()
    mock_observer.get_cache = MagicMock(return_value=cache)
    old = getattr(orch._observers, "codex_cache_obs", None)
    orch._observers.codex_cache_obs = mock_observer
    try:
        yield
    finally:
        orch._observers.codex_cache_obs = old


def test_prefix_detection() -> None:
    assert is_model_selector_callback("ms:p:claude") is True
    assert is_model_selector_callback("ms:m:opus") is True
    assert is_model_selector_callback("other") is False
    assert is_model_selector_callback("") is False


async def test_start_no_providers(orch: Orchestrator) -> None:
    with _patch_auth(
        {"claude": _NOT_FOUND_CLAUDE, "codex": _NOT_FOUND_CODEX, "gemini": _NOT_FOUND_GEMINI}
    ):
        resp = await model_selector_start(orch, SessionKey(chat_id=1))
    assert "No authenticated providers" in resp.text
    assert resp.buttons is None


async def test_start_one_provider_codex_goes_to_codex_models(orch: Orchestrator) -> None:
    with (
        _patch_auth(
            {"claude": _NOT_FOUND_CLAUDE, "codex": _AUTHED_CODEX, "gemini": _NOT_FOUND_GEMINI}
        ),
        _with_codex_cache(orch),
    ):
        resp = await model_selector_start(orch, SessionKey(chat_id=1))
    assert "Select Codex model" in resp.text
    assert resp.buttons is not None


async def test_start_multiple_providers_shows_provider_picker_with_codex_first(
    orch: Orchestrator,
) -> None:
    with (
        _patch_auth({"claude": _AUTHED_CLAUDE, "codex": _AUTHED_CODEX, "gemini": _AUTHED_GEMINI}),
        _with_codex_cache(orch),
    ):
        resp = await model_selector_start(orch, SessionKey(chat_id=1))
    assert resp.buttons is not None
    labels = [btn.text for row in resp.buttons.rows for btn in row]
    assert labels == ["CODEX", "CLAUDE CODE", "GEMINI"]


async def test_callback_provider_codex_shows_plain_model_rows(orch: Orchestrator) -> None:
    with _with_codex_cache(orch):
        resp = await handle_model_callback(orch, SessionKey(chat_id=1), "ms:p:codex")
    assert resp.buttons is not None
    labels = [btn.text for row in resp.buttons.rows for btn in row]
    assert "gpt-5.4 [Image]" in labels
    assert "gpt-5.1-codex-mini" in labels


async def test_callback_model_codex_shows_fast_step(orch: Orchestrator) -> None:
    with (
        _patch_auth({"claude": _AUTHED_CLAUDE, "codex": _AUTHED_CODEX, "gemini": _AUTHED_GEMINI}),
        _with_codex_cache(orch),
    ):
        resp = await handle_model_callback(orch, SessionKey(chat_id=1), "ms:m:gpt-5.4")
    assert "Fast mode for gpt-5.4" in resp.text
    assert resp.buttons is not None
    labels = [btn.text for row in resp.buttons.rows for btn in row]
    assert "Fast On" in labels
    assert "Fast Off" in labels


async def test_callback_fast_for_gpt54_shows_context_step(orch: Orchestrator) -> None:
    with (
        _patch_auth(
            {"claude": _AUTHED_CLAUDE, "codex": _AUTHED_CODEX, "gemini": _NOT_FOUND_GEMINI}
        ),
        _with_codex_cache(orch),
    ):
        resp = await handle_model_callback(orch, SessionKey(chat_id=1), "ms:f:gpt-5.4:flex")
    assert "Context window for gpt-5.4" in resp.text
    assert resp.buttons is not None
    labels = [btn.text for row in resp.buttons.rows for btn in row]
    assert "272K" in labels
    assert "1M" in labels


async def test_callback_fast_for_other_codex_model_skips_context_step(orch: Orchestrator) -> None:
    with _with_codex_cache(orch):
        resp = await handle_model_callback(
            orch,
            SessionKey(chat_id=1),
            "ms:f:gpt-5.1-codex-mini:fast",
        )
    assert "Thinking level for gpt-5.1-codex-mini" in resp.text
    assert resp.buttons is not None


async def test_callback_context_then_reasoning_switches_with_runtime(orch: Orchestrator) -> None:
    object.__setattr__(orch._process_registry, "kill_all", AsyncMock(return_value=0))
    with _with_codex_cache(orch):
        resp = await handle_model_callback(
            orch,
            SessionKey(chat_id=1),
            "ms:r:gpt-5.4:fast:1m:high",
        )
    assert "Model switched" in resp.text
    assert "Fast mode: on" in resp.text
    assert "Context: 1M" in resp.text
    assert "Reasoning: high" in resp.text
    assert orch._config.codex_service_tier == "fast"
    assert orch._config.codex_context_mode == "1m"
    assert orch._config.reasoning_effort == "high"


async def test_callback_provider_claude_switches_models(orch: Orchestrator) -> None:
    object.__setattr__(orch._process_registry, "kill_all", AsyncMock(return_value=0))
    resp = await handle_model_callback(orch, SessionKey(chat_id=1), "ms:m:sonnet")
    assert "sonnet" in resp.text
    assert orch._config.model == "sonnet"


async def test_start_one_provider_gemini_uses_discovered_models(orch: Orchestrator) -> None:
    set_gemini_models(frozenset({"gemini-2.5-pro", "gemini-2.5-flash"}))
    with _patch_auth(
        {"claude": _NOT_FOUND_CLAUDE, "codex": _NOT_FOUND_CODEX, "gemini": _AUTHED_GEMINI}
    ):
        resp = await model_selector_start(orch, SessionKey(chat_id=1))
    assert "Select Gemini model" in resp.text
    assert resp.buttons is not None


async def test_switch_model_with_codex_runtime_overrides(orch: Orchestrator) -> None:
    object.__setattr__(orch._process_registry, "kill_all", AsyncMock(return_value=0))
    result = await switch_model(
        orch,
        SessionKey(chat_id=1),
        "gpt-5.4",
        reasoning_effort="high",
        codex_service_tier="fast",
        codex_context_mode="1m",
    )
    assert "Fast mode: on" in result
    assert "Context: 1M" in result
    saved = json.loads(orch.paths.config_path.read_text(encoding="utf-8"))
    assert saved["codex_service_tier"] == "fast"
    assert saved["codex_context_mode"] == "1m"


async def test_switch_model_same_settings_is_noop(orch: Orchestrator) -> None:
    orch._config.codex_service_tier = "fast"
    orch._config.codex_context_mode = "1m"
    orch._config.reasoning_effort = "high"
    result = await switch_model(
        orch,
        SessionKey(chat_id=1),
        "gpt-5.4",
        reasoning_effort="high",
        codex_service_tier="fast",
        codex_context_mode="1m",
    )
    assert "Already running" in result
