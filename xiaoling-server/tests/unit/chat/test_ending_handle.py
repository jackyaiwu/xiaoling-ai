import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from config.settings import load_config
from core.ai.chat.repository import ChatRepository
from features.device.voice.connection import ConnectionHandler
from features.device.voice.handlers.ending_handle import (
    get_ending_cache_file,
    play_ending_response,
)
from features.device.voice.handlers.intentHandler import check_direct_exit


@pytest.mark.asyncio
async def test_get_ending_cache_file():
    cfg = load_config()
    cache_path = get_ending_cache_file(cfg, "test_voice", "再见啦，有需要随时叫我哦")
    assert cache_path.endswith(".wav")
    assert "ending_words" in cache_path


@pytest.mark.asyncio
async def test_play_ending_response_flow(monkeypatch):
    cfg = load_config()
    cfg.setdefault("character", {})["ending_msg"] = "告别测试语"

    mock_chat_repo = MagicMock(spec=ChatRepository)
    mock_chat_repo.save_message = AsyncMock()

    conn = ConnectionHandler(cfg, _vad=None, _asr=None, _llm=None, chat_repo=mock_chat_repo)
    conn.websocket = AsyncMock()
    conn.session_id = "test-ending-session"

    mock_tts = MagicMock()
    mock_tts.voice = "test-voice"
    mock_tts.to_tts = MagicMock(return_value=[b"fake_opus_1", b"fake_opus_2"])
    conn.tts = mock_tts

    monkeypatch.setattr(
        "features.device.voice.handlers.cached_phrase.audio_to_data",
        AsyncMock(return_value=[b"fake_opus"]),
    )
    mock_send_audio = AsyncMock()
    monkeypatch.setattr("features.device.voice.handlers.cached_phrase.sendAudioMessage", mock_send_audio)
    mock_send_tts = AsyncMock()
    monkeypatch.setattr("features.device.voice.handlers.cached_phrase.send_tts_message", mock_send_tts)

    success = await play_ending_response(conn)
    await asyncio.sleep(0.01)
    assert success is True
    assert conn.close_after_chat is True
    assert conn.current_emotion == "sad"
    assert mock_send_tts.call_count >= 1
    assert mock_send_audio.call_count == 2

    history = conn.dialogue.get_llm_dialogue()
    assert any(m["role"] == "assistant" and "告别测试语" in m["content"] for m in history)

    assert mock_chat_repo.save_message.called is True
    _, kwargs = mock_chat_repo.save_message.call_args
    assert kwargs["role"] == "assistant"
    assert kwargs["content"] == "告别测试语"
    assert "extra_payload" not in kwargs


@pytest.mark.asyncio
async def test_check_direct_exit_triggers_ending_response(monkeypatch):
    cfg = load_config()
    conn = ConnectionHandler(cfg, _vad=None, _asr=None, _llm=None)
    conn.websocket = AsyncMock()
    conn.session.agent.exit_commands = ["退出", "关闭"]

    mock_play_ending = AsyncMock(return_value=True)
    monkeypatch.setattr("features.device.voice.handlers.intentHandler.play_ending_response", mock_play_ending)

    hit = await check_direct_exit(conn, "退出")
    assert hit is True
    assert mock_play_ending.call_count == 1

    mock_play_ending.reset_mock()
    hit_other = await check_direct_exit(conn, "今天天气怎么样")
    assert hit_other is False
    assert mock_play_ending.call_count == 0
