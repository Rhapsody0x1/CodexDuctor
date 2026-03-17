"""Tests for reading the local Codex runtime profile."""

from __future__ import annotations

from ductor_bot.cli.codex_profile import read_codex_runtime_profile


def test_read_codex_runtime_profile_missing_file(tmp_path) -> None:
    profile = read_codex_runtime_profile(tmp_path)

    assert profile.configured_model == ""
    assert profile.reasoning_effort == ""
    assert profile.model_provider == ""
    assert profile.service_tier == ""
    assert profile.model_context_window is None
    assert profile.model_auto_compact_token_limit is None
    assert profile.base_url == ""
    assert profile.wire_api == ""
    assert profile.is_fast_mode is False
    assert profile.is_one_m_context is False
    assert profile.is_mirror is False


def test_read_codex_runtime_profile_parses_mirror_config(tmp_path) -> None:
    config = tmp_path / "config.toml"
    config.write_text(
        """
model = "gpt-5.4"
model_reasoning_effort = "high"
model_provider = "mirror"
service_tier = "fast"
model_context_window = 1000000
model_auto_compact_token_limit = 900000

[model_providers.mirror]
base_url = "https://mirror.example/v1"
wire_api = "responses"
""".strip(),
        encoding="utf-8",
    )

    profile = read_codex_runtime_profile(tmp_path)

    assert profile.configured_model == "gpt-5.4"
    assert profile.reasoning_effort == "high"
    assert profile.model_provider == "mirror"
    assert profile.service_tier == "fast"
    assert profile.model_context_window == 1000000
    assert profile.model_auto_compact_token_limit == 900000
    assert profile.base_url == "https://mirror.example/v1"
    assert profile.wire_api == "responses"
    assert profile.is_fast_mode is True
    assert profile.is_one_m_context is True
    assert profile.is_mirror is True


def test_read_codex_runtime_profile_invalid_toml_returns_empty_profile(tmp_path) -> None:
    (tmp_path / "config.toml").write_text("not = [valid", encoding="utf-8")

    profile = read_codex_runtime_profile(tmp_path)

    assert profile.configured_model == ""
    assert profile.is_fast_mode is False
