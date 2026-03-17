"""Interactive model selector wizard for Telegram inline keyboards."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ductor_bot.cli.auth import AuthStatus, check_all_auth
from ductor_bot.cli.codex_capabilities import codex_model_badges
from ductor_bot.cli.codex_profile import (
    CODEX_CONTEXT_MODE_1M,
    CODEX_CONTEXT_MODE_STANDARD,
    CODEX_SERVICE_TIER_FAST,
    CODEX_SERVICE_TIER_FLEX,
    normalize_codex_context_mode,
    normalize_codex_service_tier,
    read_codex_runtime_profile,
)
from ductor_bot.cli.codex_runtime import codex_runtime_lines, resolve_codex_runtime_selection
from ductor_bot.config import CLAUDE_MODELS_ORDERED, get_gemini_models, update_config_file_async
from ductor_bot.multiagent.registry import update_agent_fields
from ductor_bot.orchestrator.selectors.models import Button, ButtonGrid, SelectorResponse

if TYPE_CHECKING:
    from ductor_bot.cli.codex_cache import CodexModelCache
    from ductor_bot.orchestrator.core import Orchestrator
    from ductor_bot.session import SessionData
    from ductor_bot.session.key import SessionKey

logger = logging.getLogger(__name__)

MS_PREFIX = "ms:"
_CODEX_ONE_M_MODEL_IDS = frozenset({"gpt-5.4"})
_PROVIDER_ORDER: tuple[str, ...] = ("codex", "claude", "gemini")

_EFFORT_LABELS: dict[str, str] = {
    "low": "Low",
    "medium": "Medium",
    "high": "High",
    "xhigh": "XHigh",
}

_FAST_LABELS: dict[str, str] = {
    CODEX_SERVICE_TIER_FAST: "Fast On",
    CODEX_SERVICE_TIER_FLEX: "Fast Off",
}

_CONTEXT_LABELS: dict[str, str] = {
    CODEX_CONTEXT_MODE_STANDARD: "272K",
    CODEX_CONTEXT_MODE_1M: "1M",
}


@dataclass(frozen=True)
class _SwitchSummaryContext:
    old_model: str
    new_model: str
    old_provider: str
    new_provider: str
    provider_changed: bool
    reasoning_effort: str | None
    codex_service_tier: str | None
    codex_context_mode: str | None
    runtime_only: bool
    resume_session_id: str
    resume_message_count: int


def _resume_state_for_provider(session: SessionData | None, provider: str) -> tuple[str, int]:
    """Return (session_id, message_count) for provider if resumable history exists."""
    if session is None:
        return "", 0
    provider_data = session.provider_sessions.get(provider)
    if provider_data is None or provider_data.message_count <= 0:
        return "", 0
    return provider_data.session_id, provider_data.message_count


def _format_resume_hint(session_id: str, message_count: int, model_id: str) -> str:
    """Build post-switch resume hint text."""
    message_label = "message" if message_count == 1 else "messages"
    sid_display = session_id or "pending"
    return (
        "\n"
        f"Resuming session `{sid_display}`.\n"
        f"You have already sent {message_count} {message_label} in this provider session.\n"
        f"Current model: `{model_id}`.\n"
        "Use /new to start a fresh session."
    )


def _build_switch_summary(
    ctx: _SwitchSummaryContext,
    *,
    current_reasoning_effort: str,
    current_codex_service_tier: str,
    current_codex_context_mode: str,
) -> str:
    """Build user-facing model/runtime switch summary text."""
    parts: list[str] = ["**Model switched.**"]
    if ctx.old_model == ctx.new_model:
        parts.append(f"Model: {ctx.new_model}")
    else:
        parts.append(f"Model: {ctx.old_model} -> {ctx.new_model}")
    if ctx.provider_changed:
        parts.append(f"Provider: {ctx.old_provider} -> {ctx.new_provider}")
    if ctx.new_provider == "codex":
        profile = read_codex_runtime_profile()
        runtime = resolve_codex_runtime_selection(
            service_tier_pref=current_codex_service_tier,
            context_mode_pref=current_codex_context_mode,
            profile=profile,
        )
        parts.append(f"Fast mode: {runtime.fast_label}")
        parts.append(f"Context: {runtime.context_label}")
        if current_reasoning_effort:
            parts.append(f"Reasoning: {current_reasoning_effort}")
    elif ctx.reasoning_effort:
        parts.append(f"Reasoning: {ctx.reasoning_effort}")
    if ctx.old_model != ctx.new_model and ctx.resume_message_count > 0:
        parts.append(
            _format_resume_hint(
                ctx.resume_session_id,
                ctx.resume_message_count,
                ctx.new_model,
            )
        )
    if ctx.runtime_only:
        parts.append("\nCodex runtime updated.")
    return "\n".join(parts)


def _gemini_models_for_selector() -> list[str]:
    """Return Gemini models discovered from local Gemini CLI files."""
    models = sorted(get_gemini_models())
    stable = [model for model in models if "preview" not in model]
    preview = [model for model in models if "preview" in model]
    return [*stable, *preview]


def _button_label(model_id: str) -> str:
    """Compact button label while preserving identity in callback data."""
    return model_id.removeprefix("gemini-").removeprefix("auto-")


def _codex_button_label(model_id: str, *, badges: tuple[str, ...]) -> str:
    if not badges:
        return model_id
    suffix = " ".join(f"[{badge}]" for badge in badges[:2])
    return f"{model_id} {suffix}"


def _chunk_buttons(model_ids: list[str], *, columns: int = 3) -> list[list[Button]]:
    rows: list[list[Button]] = []
    for index in range(0, len(model_ids), columns):
        chunk = model_ids[index : index + columns]
        rows.append(
            [
                Button(text=_button_label(model_id), callback_data=f"ms:m:{model_id}")
                for model_id in chunk
            ]
        )
    return rows


def _provider_label(provider: str) -> str:
    return {
        "codex": "Codex",
        "claude": "Claude Code",
        "gemini": "Gemini",
    }.get(provider, provider.title())


def _provider_button(provider: str) -> Button:
    text = {
        "codex": "CODEX",
        "claude": "CLAUDE CODE",
        "gemini": "GEMINI",
    }.get(provider, provider.upper())
    return Button(text=text, callback_data=f"ms:p:{provider}")


def _ordered_authed_providers(auth: dict[str, object]) -> list[str]:
    return [
        provider
        for provider in _PROVIDER_ORDER
        if provider in auth and getattr(auth[provider], "status", None) == AuthStatus.AUTHENTICATED
    ]


def _provider_rows(authed: list[str]) -> list[list[Button]]:
    if not authed:
        return []
    return [[_provider_button(provider) for provider in authed]]


def _needs_codex_context_choice(model_id: str) -> bool:
    return model_id in _CODEX_ONE_M_MODEL_IDS


def _parse_callback(data: str) -> list[str]:
    return data[len(MS_PREFIX) :].split(":")


def is_model_selector_callback(data: str) -> bool:
    """Return True if *data* belongs to the model selector wizard."""
    return data.startswith(MS_PREFIX)


async def model_selector_start(orch: Orchestrator, key: SessionKey) -> SelectorResponse:
    """Build the initial ``/model`` response."""
    auth = await asyncio.to_thread(check_all_auth)
    authed = _ordered_authed_providers(auth)
    header = await _status_line(orch, key)

    if not authed:
        return SelectorResponse(
            text=(
                f"{header}\n\n"
                "No authenticated providers found.\n"
                "Run `claude auth`, `codex auth`, or authenticate in `gemini` to get started."
            ),
        )

    if len(authed) == 1:
        return await _build_model_step(
            authed[0],
            header,
            _codex_cache(orch),
            authed=authed,
            force_back_to_root=False,
        )

    keyboard = ButtonGrid(rows=_provider_rows(authed))
    return SelectorResponse(text=f"{header}\n\nPick a provider:", buttons=keyboard)


async def handle_model_callback(  # noqa: C901, PLR0911
    orch: Orchestrator,
    key: SessionKey,
    data: str,
) -> SelectorResponse:
    """Route an ``ms:*`` callback to the correct wizard step."""
    logger.debug("Model selector step=%s", data[:64])
    parts = _parse_callback(data)
    action = parts[0] if parts else ""
    values = parts[1:]
    codex_cache = _codex_cache(orch)
    header = await _status_line(orch, key)
    auth = await asyncio.to_thread(check_all_auth)
    authed = _ordered_authed_providers(auth)

    if action == "p" and values:
        return await _build_model_step(
            values[0],
            header,
            codex_cache,
            authed=authed,
            force_back_to_root=len(authed) > 1,
        )

    if action == "m" and values:
        return await _handle_model_selected(orch, key, values[0])

    if action == "f" and len(values) >= 2:
        return await _handle_codex_fast_selected(
            orch,
            key,
            model_id=values[0],
            service_tier=values[1],
            codex_cache=codex_cache,
        )

    if action == "c" and len(values) >= 3:
        return await _handle_codex_context_selected(
            orch,
            key,
            model_id=values[0],
            service_tier=values[1],
            context_mode=values[2],
            codex_cache=codex_cache,
        )

    if action == "r" and len(values) >= 4:
        return await _handle_reasoning_selected(
            orch,
            key,
            model_id=values[0],
            service_tier=values[1],
            context_mode=values[2],
            effort=values[3],
        )

    if action == "b" and values:
        target = values[0]
        if target == "root":
            return await model_selector_start(orch, key)
        if target in {"codex", "claude", "gemini"}:
            return await _build_model_step(
                target,
                header,
                codex_cache,
                authed=authed,
                force_back_to_root=len(authed) > 1,
            )
        if target == "fast" and values[1:]:
            return await _build_codex_fast_step(
                header, values[1], force_back_to_root=len(authed) > 1
            )
        if target == "context" and len(values) >= 3:
            return await _build_codex_context_step(
                header,
                values[1],
                values[2],
                force_back_to_root=len(authed) > 1,
            )

    logger.warning("Unknown model selector callback: %s", data)
    return SelectorResponse(text="Unknown action.")


async def switch_model(  # noqa: C901, PLR0913
    orch: Orchestrator,
    key: SessionKey,
    model_id: str,
    *,
    reasoning_effort: str | None = None,
    codex_service_tier: str | None = None,
    codex_context_mode: str | None = None,
) -> str:
    """Execute model/runtime switch and persist config changes."""
    is_topic = key.topic_id is not None
    active_session = await orch._sessions.get_active(key)

    old_model = active_session.model if is_topic and active_session else orch._config.model
    old_provider = orch.models.provider_for(old_model)
    new_provider = orch.models.provider_for(model_id)
    provider_changed = old_provider != new_provider

    current_reasoning = orch._config.reasoning_effort
    next_reasoning = reasoning_effort or current_reasoning
    current_service_tier = orch._config.codex_service_tier
    current_context_mode = orch._config.codex_context_mode
    next_service_tier = (
        normalize_codex_service_tier(codex_service_tier)
        if codex_service_tier is not None
        else current_service_tier
    )
    next_context_mode = (
        normalize_codex_context_mode(codex_context_mode)
        if codex_context_mode is not None
        else current_context_mode
    )

    same_model = old_model == model_id
    runtime_only = same_model and (
        next_reasoning != current_reasoning
        or next_service_tier != current_service_tier
        or next_context_mode != current_context_mode
    )

    if same_model and not runtime_only and not provider_changed:
        return f"Already running {model_id}. No changes made."

    resume_session_id, resume_message_count = _resume_state_for_provider(
        active_session, new_provider
    )

    if not same_model:
        await orch._process_registry.kill_all(key.chat_id)
        if active_session is not None:
            await orch._sessions.sync_session_target(
                active_session,
                provider=new_provider,
                model=model_id,
            )

    if not is_topic:
        orch._config.model = model_id
        orch._cli_service.update_default_model(model_id)
        if provider_changed:
            orch._config.provider = new_provider

        updates: dict[str, object] = {"model": model_id, "provider": orch._config.provider}

        if reasoning_effort is not None:
            orch._config.reasoning_effort = next_reasoning
            orch._cli_service.update_reasoning_effort(next_reasoning)
            updates["reasoning_effort"] = next_reasoning

        if codex_service_tier is not None:
            orch._config.codex_service_tier = next_service_tier
            orch._cli_service.update_codex_runtime(service_tier=next_service_tier)
            updates["codex_service_tier"] = next_service_tier

        if codex_context_mode is not None:
            orch._config.codex_context_mode = next_context_mode
            orch._cli_service.update_codex_runtime(context_mode=next_context_mode)
            updates["codex_context_mode"] = next_context_mode

        await update_config_file_async(orch.paths.config_path, **updates)

        if orch.paths.ductor_home.parent.name == "agents":
            agents_path = orch.paths.ductor_home.parent.parent / "agents.json"
            agent_name = orch._cli_service._config.agent_name
            registry_updates = dict(updates)
            if new_provider != "codex" and "reasoning_effort" not in registry_updates:
                registry_updates["reasoning_effort"] = None
            await asyncio.to_thread(
                update_agent_fields,
                agents_path,
                agent_name,
                **registry_updates,
            )

    logger.info("Model switch model=%s provider=%s", model_id, orch._config.provider)

    return _build_switch_summary(
        _SwitchSummaryContext(
            old_model=old_model,
            new_model=model_id,
            old_provider=old_provider,
            new_provider=new_provider,
            provider_changed=provider_changed,
            reasoning_effort=reasoning_effort,
            codex_service_tier=codex_service_tier,
            codex_context_mode=codex_context_mode,
            runtime_only=runtime_only,
            resume_session_id=resume_session_id,
            resume_message_count=resume_message_count,
        ),
        current_reasoning_effort=orch._config.reasoning_effort,
        current_codex_service_tier=orch._config.codex_service_tier,
        current_codex_context_mode=orch._config.codex_context_mode,
    )


def _codex_cache(orch: Orchestrator) -> CodexModelCache | None:
    return orch._observers.codex_cache_obs.get_cache() if orch._observers.codex_cache_obs else None


async def _status_line(orch: Orchestrator, key: SessionKey) -> str:
    """Current provider/model/runtime details for the selector header."""
    session = await orch._sessions.get_active(key)
    if session:
        model = session.model
        provider = session.provider
    else:
        model, provider = orch.resolve_runtime_target(orch._config.model)

    lines = [
        "**Model Selector**",
        f"Provider: {_provider_label(provider)}",
        f"Model: {model}",
    ]

    if provider == "codex":
        profile = read_codex_runtime_profile()
        lines.extend(
            codex_runtime_lines(
                reasoning_effort=orch._config.reasoning_effort,
                service_tier_pref=orch._config.codex_service_tier,
                context_mode_pref=orch._config.codex_context_mode,
                profile=profile,
            )
        )

    if key.topic_id is None and model != orch._config.model:
        lines.append(f"Configured default: {orch._config.model}")

    return "\n".join(lines)


async def _build_model_step(
    provider: str,
    header: str,
    codex_cache: CodexModelCache | None = None,
    *,
    authed: list[str] | None = None,
    force_back_to_root: bool,
) -> SelectorResponse:
    """Build the model selection keyboard for a provider."""
    back_target = "root" if force_back_to_root else provider

    if provider == "claude":
        buttons = [Button(text=m.upper(), callback_data=f"ms:m:{m}") for m in CLAUDE_MODELS_ORDERED]
        keyboard = ButtonGrid(rows=[buttons, [Button(text="<< Back", callback_data="ms:b:root")]])
        return SelectorResponse(text=f"{header}\n\nSelect Claude model:", buttons=keyboard)

    if provider == "gemini":
        gemini_models = _gemini_models_for_selector()
        keyboard = ButtonGrid(rows=[[Button(text="<< Back", callback_data="ms:b:root")]])
        if not gemini_models:
            return SelectorResponse(
                text=f"{header}\n\nNo Gemini models discovered from local Gemini CLI files.",
                buttons=keyboard,
            )

        gemini_rows = _chunk_buttons(gemini_models)
        gemini_rows.append([Button(text="<< Back", callback_data="ms:b:root")])
        return SelectorResponse(
            text=f"{header}\n\nSelect Gemini model:",
            buttons=ButtonGrid(rows=gemini_rows),
        )

    codex_models = codex_cache.models if codex_cache else []
    if not codex_models:
        rows = []
        if authed and len(authed) > 1:
            rows.extend(_provider_rows(authed))
        rows.append([Button(text="<< Back", callback_data=f"ms:b:{back_target}")])
        return SelectorResponse(
            text=f"{header}\n\nNo Codex models available.",
            buttons=ButtonGrid(rows=rows),
        )

    rows = [
        [
            Button(
                text=_codex_button_label(m.display_name, badges=codex_model_badges(m)),
                callback_data=f"ms:m:{m.id}",
            )
        ]
        for m in codex_models
    ]
    rows.append([Button(text="<< Back", callback_data=f"ms:b:{back_target}")])
    return SelectorResponse(text=f"{header}\n\nSelect Codex model:", buttons=ButtonGrid(rows=rows))


async def _build_codex_fast_step(
    header: str,
    model_id: str,
    *,
    force_back_to_root: bool,
) -> SelectorResponse:
    rows = [
        [
            Button(
                text=_FAST_LABELS[CODEX_SERVICE_TIER_FAST],
                callback_data=f"ms:f:{model_id}:{CODEX_SERVICE_TIER_FAST}",
            ),
            Button(
                text=_FAST_LABELS[CODEX_SERVICE_TIER_FLEX],
                callback_data=f"ms:f:{model_id}:{CODEX_SERVICE_TIER_FLEX}",
            ),
        ],
        [Button(text="<< Back", callback_data="ms:b:codex")],
    ]
    if force_back_to_root:
        rows[-1] = [Button(text="<< Back", callback_data="ms:b:codex")]
    return SelectorResponse(
        text=f"{header}\n\nFast mode for {model_id}:", buttons=ButtonGrid(rows=rows)
    )


async def _build_codex_context_step(
    header: str,
    model_id: str,
    service_tier: str,
    *,
    force_back_to_root: bool,
) -> SelectorResponse:
    rows = [
        [
            Button(
                text=_CONTEXT_LABELS[CODEX_CONTEXT_MODE_STANDARD],
                callback_data=f"ms:c:{model_id}:{service_tier}:{CODEX_CONTEXT_MODE_STANDARD}",
            ),
            Button(
                text=_CONTEXT_LABELS[CODEX_CONTEXT_MODE_1M],
                callback_data=f"ms:c:{model_id}:{service_tier}:{CODEX_CONTEXT_MODE_1M}",
            ),
        ],
        [Button(text="<< Back", callback_data=f"ms:b:fast:{model_id}")],
    ]
    if force_back_to_root:
        rows[-1] = [Button(text="<< Back", callback_data=f"ms:b:fast:{model_id}")]
    return SelectorResponse(
        text=f"{header}\n\nContext window for {model_id}:", buttons=ButtonGrid(rows=rows)
    )


async def _build_codex_reasoning_step(
    header: str,
    model_id: str,
    service_tier: str,
    context_mode: str,
    codex_cache: CodexModelCache | None,
) -> SelectorResponse:
    codex_info = codex_cache.get_model(model_id) if codex_cache else None
    efforts = codex_info.supported_efforts if codex_info else ("low", "medium", "high", "xhigh")
    buttons = [
        Button(
            text=_EFFORT_LABELS.get(effort, effort),
            callback_data=f"ms:r:{model_id}:{service_tier}:{context_mode}:{effort}",
        )
        for effort in efforts
    ]
    back_target = (
        f"ms:b:context:{model_id}:{service_tier}"
        if _needs_codex_context_choice(model_id)
        else f"ms:b:fast:{model_id}"
    )
    keyboard = ButtonGrid(rows=[buttons, [Button(text="<< Back", callback_data=back_target)]])
    return SelectorResponse(text=f"{header}\n\nThinking level for {model_id}:", buttons=keyboard)


async def _handle_model_selected(
    orch: Orchestrator,
    key: SessionKey,
    model_id: str,
) -> SelectorResponse:
    provider = orch.models.provider_for(model_id)
    if provider in {"claude", "gemini"}:
        return SelectorResponse(text=await switch_model(orch, key, model_id))

    auth = await asyncio.to_thread(check_all_auth)
    authed = _ordered_authed_providers(auth)
    return await _build_codex_fast_step(
        await _status_line(orch, key),
        model_id,
        force_back_to_root=len(authed) > 1,
    )


async def _handle_codex_fast_selected(
    orch: Orchestrator,
    key: SessionKey,
    *,
    model_id: str,
    service_tier: str,
    codex_cache: CodexModelCache | None,
) -> SelectorResponse:
    auth = await asyncio.to_thread(check_all_auth)
    authed = _ordered_authed_providers(auth)
    header = await _status_line(orch, key)
    if _needs_codex_context_choice(model_id):
        return await _build_codex_context_step(
            header,
            model_id,
            normalize_codex_service_tier(service_tier),
            force_back_to_root=len(authed) > 1,
        )
    return await _build_codex_reasoning_step(
        header,
        model_id,
        normalize_codex_service_tier(service_tier),
        CODEX_CONTEXT_MODE_STANDARD,
        codex_cache,
    )


async def _handle_codex_context_selected(  # noqa: PLR0913
    orch: Orchestrator,
    key: SessionKey,
    *,
    model_id: str,
    service_tier: str,
    context_mode: str,
    codex_cache: CodexModelCache | None,
) -> SelectorResponse:
    return await _build_codex_reasoning_step(
        await _status_line(orch, key),
        model_id,
        normalize_codex_service_tier(service_tier),
        normalize_codex_context_mode(context_mode),
        codex_cache,
    )


async def _handle_reasoning_selected(  # noqa: PLR0913
    orch: Orchestrator,
    key: SessionKey,
    *,
    model_id: str,
    service_tier: str,
    context_mode: str,
    effort: str,
) -> SelectorResponse:
    return SelectorResponse(
        text=await switch_model(
            orch,
            key,
            model_id,
            reasoning_effort=effort,
            codex_service_tier=service_tier,
            codex_context_mode=context_mode,
        )
    )
