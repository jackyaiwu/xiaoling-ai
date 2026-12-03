import pytest
import json
from unittest.mock import MagicMock, AsyncMock

from core.ai.providers.asr.utils import lang_tag_filter, ASR_EMOTION_TO_SYSTEM, EVENT_TO_SYSTEM
from features.device.voice.handlers.sendAudioHandle import send_tts_message
from core.utils.prompt_manager import PromptManager


def test_asr_lang_tag_filter_and_emotion_mapping():
    """测试 SenseVoiceSmall 情绪与事件标签解析及对齐映射（全小写，默认 neutral）"""
    # 1. 悲伤情感
    res_sad = lang_tag_filter("<|zh|><|SAD|><|Speech|><|withitn|>今天上班真的好累啊。")
    assert res_sad["content"] == "今天上班真的好累啊。"
    assert res_sad["language"] == "zh"
    assert res_sad["raw_emotion"] == "SAD"
    assert res_sad["emotion"] == "sad"

    # 2. 开心情感
    res_happy = lang_tag_filter("<|zh|><|HAPPY|><|Speech|><|withitn|>今天太棒了！")
    assert res_happy["content"] == "今天太棒了！"
    assert res_happy["emotion"] == "happy"

    # 3. 生气情感
    res_angry = lang_tag_filter("<|zh|><|ANGRY|><|Speech|><|withitn|>你怎么搞的？")
    assert res_angry["content"] == "你怎么搞的？"
    assert res_angry["emotion"] == "angry"

    # 4. 声音事件：哭泣优先覆盖
    res_cry = lang_tag_filter("<|zh|><|SAD|><|Cry|><|withitn|>呜呜呜好难受。")
    assert res_cry["content"] == "呜呜呜好难受。"
    assert res_cry["emotion"] == "cry"

    # 5. 恐惧/害怕 -> 映射为 fearful
    res_fear = lang_tag_filter("<|zh|><|FEARFUL|><|Speech|><|withitn|>太可怕了！")
    assert res_fear["emotion"] == "fearful"

    # 6. 中性/常态 -> 映射为 neutral
    res_neutral = lang_tag_filter("<|zh|><|NEUTRAL|><|Speech|><|withitn|>今天星期几？")
    assert res_neutral["emotion"] == "neutral"

    # 7. 纯文本输入（无标签默认回落至 neutral）
    res_plain = lang_tag_filter("纯文本输入")
    assert res_plain["content"] == "纯文本输入"
    assert res_plain["emotion"] == "neutral"

    # 8. 未知/异常情况 -> 默认回落至 neutral
    res_unknown = lang_tag_filter("<|zh|><|EMO_UNKNOWN|><|Speech|><|withitn|>测试文本")
    assert res_unknown["emotion"] == "neutral"

    # 9. 日语/韩语误判或纯日文假名底噪过滤（杜绝小智回复“干杯”）
    res_ja = lang_tag_filter("<|ja|><|NEUTRAL|><|Speech|><|withitn|>こっぱい.")
    assert res_ja["content"] == ""  # 纯假名被过滤为空文本，不传给 LLM
    assert res_ja["language"] == "ja"

    # 10. 中英混合及纯英文正常保留
    res_en = lang_tag_filter("<|en|><|NEUTRAL|><|Speech|><|withitn|>Hello world")
    assert res_en["content"] == "Hello world"
    res_mix = lang_tag_filter("<|zh|><|HAPPY|><|Speech|><|withitn|>帮我连一下WiFi")
    assert res_mix["content"] == "帮我连一下WiFi"



@pytest.mark.asyncio
async def test_asr_emotion_delivery_to_frontend_sentence_start():
    """测试 ASR 识别出的用户情绪如何通过 TTS sentence_start 推流至前端 Live2D"""
    conn = MagicMock()
    conn.chat_repo = None
    conn.trace_repo = None
    conn.session_id = "test-session-123"
    conn.trace_id = "trace-asr-emo"
    conn.websocket = AsyncMock()
    conn.config = {"tts": {"stop_tts_notify_voice": None}}
    conn.audio_rate_controller = None
    conn.trace_start_time = 0.0
    conn.trace_audio_packet_count = 0
    conn.trace_audio_bytes = 0
    conn.sentence_id = "sent-1"
    conn.tts_round_emotion_sent = False
    conn.emotion_sent = False
    
    # 模拟 ASR 识别将情绪挂载在 conn.current_emotion 上（小写 sad）
    conn.current_emotion = "sad"

    sent_messages = []
    async def mock_send(text_data):
        sent_messages.append(json.loads(text_data))
    conn.websocket.send = AsyncMock(side_effect=mock_send)

    # 1. 模拟 TTS 轮次开始
    await send_tts_message(conn, "start")
    assert conn.tts_round_emotion_sent is False
    assert conn.current_emotion == "sad"

    # 2. 模拟第 1 句 sentence_start：必须携带 ASR 识别出的 "sad" 情绪
    await send_tts_message(conn, "sentence_start", "我知道你今天很辛苦，快休息吧。")
    assert len(sent_messages) == 2  # start + sentence_start
    first_sentence_msg = sent_messages[1]
    assert first_sentence_msg["state"] == "sentence_start"
    assert first_sentence_msg["emotion"] == "sad"
    assert first_sentence_msg["text"] == "我知道你今天很辛苦，快休息吧。"
    assert conn.tts_round_emotion_sent is True

    # 3. 模拟第 2 句分句：不可重复携带 emotion
    await send_tts_message(conn, "sentence_start", "有什么需要随时跟我说哦。")
    second_sentence_msg = sent_messages[2]
    assert "emotion" not in second_sentence_msg

    # 4. 模拟 stop：复位当前轮次与 current_emotion
    await send_tts_message(conn, "stop")
    assert conn.current_emotion is None
    assert conn.tts_round_emotion_sent is False


def test_prompt_no_emoji_constraints():
    """验证 PromptManager 生成的提示词已彻底移除了 Emoji 白名单和相关约束"""
    config = {
        "character": {
            "prompt": "你是AI智能硬件语音助理小灵。"
        }
    }
    pm = PromptManager(config)
    enhanced = pm.build_enhanced_prompt("你是AI智能硬件语音助理小灵。", device_id="test_dev")
    
    # 确认不再包含旧版的条件分支与占位符
    assert "emojiList" not in enhanced
    assert "emoji_enabled" not in enhanced
    assert "[No emoji or kaomoji] Regular replies must NOT contain any emoji or kaomoji." in enhanced
