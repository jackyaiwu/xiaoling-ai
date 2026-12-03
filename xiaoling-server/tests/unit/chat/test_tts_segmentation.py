import pytest
from core.utils.textUtils import clean_text_for_tts, get_string_no_punctuation_or_emoji
from core.ai.providers.tts.base import BaseTTSProvider


class DummyTTSProvider(BaseTTSProvider):
    """用于测试 TTS 分句和标点保留逻辑的虚拟提供者"""
    def __init__(self):
        super().__init__({"timeout": 5, "output_dir": "tmp/test_tts"}, delete_audio_file=True)

    @classmethod
    def from_spec(cls, spec, *, delete_audio_file=True):
        return cls()

    async def text_to_speak(self, text, output_file=None):
        return b"fake_audio_bytes"

    async def test_connection(self) -> str:
        return "ok"


def test_clean_text_for_tts_preserves_question_and_exclamation():
    # 疑问句末尾保留问号（中文与英文）
    assert clean_text_for_tts("你今天吃饭了吗？😊") == "你今天吃饭了吗？"
    assert clean_text_for_tts("How are you today? 😁") == "How are you today?"

    # 感叹句保留感叹号
    assert clean_text_for_tts("太棒了！") == "太棒了！"
    assert clean_text_for_tts("Amazing!") == "Amazing!"

    # 句号与分号保留
    assert clean_text_for_tts("这是一段陈述句。") == "这是一段陈述句。"
    assert clean_text_for_tts("第一点；第二点。") == "第一点；第二点。"


def test_clean_text_for_tts_strips_leading_hanging_punctuations():
    # 句首悬挂逗号、句号、空格或非法标点应被剥离
    assert clean_text_for_tts("，今天天气真好。") == "今天天气真好。"
    assert clean_text_for_tts("  。明天会下雨吗？") == "明天会下雨吗？"
    assert clean_text_for_tts("😊你好呀！") == "你好呀！"


def test_clean_text_for_tts_normalizes_repeated_punctuations():
    # 连续重复标点归一化
    assert clean_text_for_tts("真的吗？？？") == "真的吗？"
    assert clean_text_for_tts("太好啦！！！") == "太好啦！"
    assert clean_text_for_tts("等等。。。") == "等等。"


def test_clean_text_for_tts_filters_empty_or_pure_punctuation():
    # 纯标点或纯空白不具有可朗读内容，应返回空字符串
    assert clean_text_for_tts("？？？") == ""
    assert clean_text_for_tts("，，，") == ""
    assert clean_text_for_tts("   ") == ""
    assert clean_text_for_tts("") == ""
    assert clean_text_for_tts("😊😁😭") == ""


def test_tts_segmentation_flow_preserves_punctuations():
    tts = DummyTTSProvider()

    # 模拟首句流入："你好，" 包含逗号，首句应立即切出并保留逗号
    tts.tts_text_buff.append("你好，")
    seg1 = tts._get_segment_text()
    assert seg1 == "你好，"
    assert tts.is_first_sentence is False

    # 模拟第二句流入："请问今天深圳的天气怎么样？"
    tts.tts_text_buff.append("请问今天深圳的天气怎么样？")
    seg2 = tts._get_segment_text()
    assert seg2 == "请问今天深圳的天气怎么样？"

    # 模拟结束时剩余无标点尾句
    tts.tts_stop_request = True
    tts.tts_text_buff.append("祝您生活愉快")
    seg3 = tts._get_segment_text()
    assert seg3 == "祝您生活愉快"


@pytest.mark.asyncio
async def test_audio_rate_controller_underrun_recovery_pace():
    """测试句间发生断流时，流控器正确重置并保持平稳节奏，杜绝瞬间狂暴倾泻"""
    import asyncio
    import time
    from core.utils.audioRateController import AudioRateController

    rc = AudioRateController(frame_duration=60)
    sent_packets = []

    async def mock_send(packet):
        sent_packets.append((time.monotonic(), packet))
        rc.record_packet_sent()

    # 1. 模拟第 1 句发送 10 帧
    for i in range(5):
        await mock_send(b"burst_frame")
    for i in range(5):
        rc.add_audio(b"queued_frame")
    await rc.check_queue(mock_send)
    assert rc.play_position == 300
    assert len(sent_packets) == 10

    # 2. 模拟句间断流 100ms (> 60ms)
    await asyncio.sleep(0.1)

    # 3. 第 2 句到达并检测断流
    underrun_detected = rc.check_underrun_and_reset_burst()
    assert underrun_detected is True
    assert rc.burst_count == 0
    assert rc.play_position == 0
    assert rc.start_timestamp is None

    # 发送第 2 句的前 5 帧 burst 与后 3 帧入队
    for i in range(5):
        await mock_send(b"burst_frame_2")
    for i in range(3):
        rc.add_audio(b"queued_frame_2")

    t_start = time.monotonic()
    await rc.check_queue(mock_send)
    t_duration = time.monotonic() - t_start

    # 3 帧以 60ms 间隔发送，耗时应在 100ms ~ 250ms 之间，绝不能在 1ms 内瞬间全部发送完
    assert t_duration >= 0.1
    assert len(sent_packets) == 18
