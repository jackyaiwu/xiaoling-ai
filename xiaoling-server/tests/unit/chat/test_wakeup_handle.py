import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from config.settings import load_config
from core.ai.chat.repository import ChatRepository
from features.device.voice.connection import ConnectionHandler
from features.device.voice.handlers.wakeup_handle import (
    check_wakeup_words,
    get_wakeup_cache_file,
    play_wakeup_response,
)


@pytest.mark.asyncio
async def test_get_wakeup_cache_file():
    cfg = load_config()
    cache_path = get_wakeup_cache_file(cfg, "test_voice", "在呢，请随时吩咐我")
    assert cache_path.endswith(".wav")
    assert "wakeup_words" in cache_path


@pytest.mark.asyncio
async def test_play_wakeup_response_flow_and_db_persistence(monkeypatch):
    """验证唤醒词回复播放与通过注入 chat_repo 持久化数据库消息闭环"""
    cfg = load_config()
    cfg.setdefault("wakeup", {})["response"] = "唤醒自定义测试语"

    mock_chat_repo = MagicMock(spec=ChatRepository)
    mock_chat_repo.save_message = AsyncMock()

    conn = ConnectionHandler(cfg, _vad=None, _asr=None, _llm=None, chat_repo=mock_chat_repo)
    conn.websocket = AsyncMock()
    conn.session_id = "test-wakeup-session"
    conn.device_id = "test-device-mac"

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

    success = await play_wakeup_response(conn)
    await asyncio.sleep(0.01)
    assert success is True
    assert conn.current_emotion == "happy"
    assert mock_send_tts.call_count >= 1
    assert mock_send_audio.call_count == 2

    history = conn.dialogue.get_llm_dialogue()
    assert any(m["role"] == "assistant" and "唤醒自定义测试语" in m["content"] for m in history)

    assert mock_chat_repo.save_message.called is True
    _, kwargs = mock_chat_repo.save_message.call_args
    assert kwargs["session_id"] == "test-wakeup-session"
    assert kwargs["role"] == "assistant"
    assert kwargs["content"] == "唤醒自定义测试语"
    assert "extra_payload" not in kwargs


@pytest.mark.asyncio
async def test_check_wakeup_words_matching(monkeypatch):
    """测试文本唤醒词判定与响应触发"""
    cfg = load_config()
    cfg.setdefault("wakeup", {})["words"] = ["小智", "你好小智"]
    conn = ConnectionHandler(cfg, _vad=None, _asr=None, _llm=None)
    conn.websocket = AsyncMock()

    mock_play = AsyncMock(return_value=True)
    monkeypatch.setattr("features.device.voice.handlers.wakeup_handle.play_wakeup_response", mock_play)

    hit = await check_wakeup_words(conn, "小智")
    assert hit is True
    assert mock_play.call_count == 1
    assert conn.just_woken_up is True

    mock_play.reset_mock()
    hit_empty = await check_wakeup_words(conn, "")
    assert hit_empty is True
    assert mock_play.call_count == 1

    mock_play.reset_mock()
    hit_other = await check_wakeup_words(conn, "今天深圳天气怎么样")
    assert hit_other is False
    assert mock_play.call_count == 0
