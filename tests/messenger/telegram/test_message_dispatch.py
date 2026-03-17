"""Tests for Telegram message dispatch helpers."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from ductor_bot.config import StreamingConfig
from ductor_bot.messenger.telegram.message_dispatch import (
    StreamingDispatch,
    run_streaming_message,
)
from ductor_bot.session.key import SessionKey


class _NoopTypingContext:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


async def test_run_streaming_message_interleaves_followups_after_first_text(tmp_path) -> None:
    bot = MagicMock()
    message = MagicMock()
    message.message_id = 42

    editor = MagicMock()
    type(editor).has_content = property(lambda _self: True)
    editor.append_text = AsyncMock()
    editor.append_tool = AsyncMock()
    editor.append_system = AsyncMock()
    editor.finalize = AsyncMock()

    orch = MagicMock()
    orch.handle_message_streaming = AsyncMock(
        return_value=SimpleNamespace(
            text=f"Intro <file:{tmp_path / 'out.png'}> Tail",
            stream_fallback=False,
        )
    )

    dispatch = StreamingDispatch(
        bot=bot,
        orchestrator=orch,
        message=message,
        key=SessionKey(chat_id=1),
        text="prompt",
        streaming_cfg=StreamingConfig(),
        allowed_roots=[tmp_path],
    )

    with (
        patch(
            "ductor_bot.messenger.telegram.message_dispatch.create_stream_editor",
            return_value=editor,
        ),
        patch(
            "ductor_bot.messenger.telegram.message_dispatch.TypingContext",
            return_value=_NoopTypingContext(),
        ),
        patch(
            "ductor_bot.messenger.telegram.message_dispatch.send_rich_parts",
            new_callable=AsyncMock,
        ) as mock_followups,
        patch(
            "ductor_bot.messenger.telegram.message_dispatch.send_files_from_text",
            new_callable=AsyncMock,
        ) as mock_files_only,
    ):
        result = await run_streaming_message(dispatch)

    assert result == f"Intro <file:{tmp_path / 'out.png'}> Tail"
    editor.finalize.assert_awaited_once_with(
        f"Intro <file:{tmp_path / 'out.png'}> Tail",
        final_visible_text="Intro",
    )
    mock_followups.assert_awaited_once()
    sent_parts = mock_followups.await_args.args[2]
    assert len(sent_parts) == 2
    assert sent_parts[0].kind == "file"
    assert sent_parts[1].kind == "text"
    assert sent_parts[1].text == "Tail"
    mock_files_only.assert_not_awaited()
