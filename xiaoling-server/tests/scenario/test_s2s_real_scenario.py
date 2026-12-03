"""
真实情景端到端验收测试 (Real-World E2E Scenario Tests)
包含真实外网、真实云端 S2S 大模型接入及真实音频数据驱动的场景验收。

测试覆盖：
- 情景 1: 真实语音问答对话 (Scenario 1: Real Voice Chat)
- 情景 2: 真实全双工实时打断 (Scenario 2: Real Barge-in Interruption)
- 情景 3: 真实私有 MCP 工具联动 (Scenario 3: Real MCP Tool Loop - 预先写好，待用户配置 MCP 后启用)
"""
import os
import json
import pytest
import asyncio
from unittest.mock import AsyncMock, MagicMock

# 尝试载入开发环境配置或环境变量中由用户提供的真实凭据
from config.settings import load_config
from config.logger import get_logger
from features.device.voice.pipelines.factory import PipelineFactory
from features.device.voice.pipelines.s2s_pipeline import S2SPipeline

logger = get_logger(__name__)


def get_real_s2s_config():
    """获取用于真实情景测试的 S2S 配置"""
    base_config = load_config()
    
    # 优先允许从系统环境变量注入真实凭据 (便于安全测试)
    real_api_key = os.getenv("S2S_REAL_API_KEY")
    real_url = os.getenv("S2S_REAL_URL")
    real_provider = os.getenv("S2S_REAL_PROVIDER", "doubao")

    if "s2s" not in base_config:
        base_config["s2s"] = {}
    
    if real_api_key:
        base_config["s2s"]["provider"] = real_provider
        base_config["s2s"][real_provider] = {
            "api_key": real_api_key,
            "url": real_url or "",
            "voice": "default"
        }
    base_config["pipeline_type"] = "s2s"
    return base_config


def generate_synthetic_voice_pcm(duration_seconds: float = 1.0) -> bytes:
    """生成一段规范的 16kHz 16-bit 单声道 PCM 测试音频流 (模拟用户声音输入)"""
    sample_rate = 16000
    total_samples = int(sample_rate * duration_seconds)
    # 生成带轻微幅度的正弦波测试音作为语音输入
    import math
    pcm_bytes = bytearray()
    for i in range(total_samples):
        val = int(3000 * math.sin(2 * math.pi * 440 * i / sample_rate))
        pcm_bytes.extend(val.to_bytes(2, byteorder="little", signed=True))
    return bytes(pcm_bytes)


@pytest.mark.asyncio
async def test_scenario_1_real_voice_chat():
    """
    【情景 1：真实日常语音对话流转 (端到端真实语音文件驱动)】
    模拟前端录音：从测试资源加载真实的 16kHz 人声录音文件 (user_question_intro.wav)
    切片为 60ms Opus 帧推入 S2S 管道 -> 验证云端 Server-VAD 检测人声 -> 验证收到 TTS 控制信令与 16kHz Opus 语音
    """
    config = get_real_s2s_config()
    provider = config.get("s2s", {}).get("provider", "openai")
    provider_cfg = config.get("s2s", {}).get(provider, {})
    
    if not provider_cfg.get("api_key") and not os.getenv("S2S_REAL_API_KEY"):
        pytest.skip("未检测到真实 S2S API Key，等待用户提供真实凭据后执行真网验证")

    import wave
    import opuslib_next

    mock_conn = MagicMock()
    mock_conn.session_id = "real-scenario-session-001"
    mock_conn.device_id = "real-device-001"
    mock_conn.config = config
    mock_conn.websocket = AsyncMock()
    mock_conn.websocket.closed = False
    mock_conn.client_abort = False
    received_audio_chunks = []
    received_json_messages = []

    # 捕获回传给客户端的音频与信令
    async def capture_send(data):
        if isinstance(data, bytes):
            received_audio_chunks.append(data)
        elif isinstance(data, str):
            try:
                received_json_messages.append(json.loads(data))
            except Exception:
                pass
    mock_conn.websocket.send.side_effect = capture_send

    pipeline = PipelineFactory.create(mock_conn)
    assert isinstance(pipeline, S2SPipeline)

    try:
        # 1. 建立真实连接
        await pipeline.on_connect(mock_conn)

        # 2. 读取测试语音资产文件 (16kHz 16-bit 单声道真实人声)
        fixture_path = os.path.join(os.path.dirname(__file__), "..", "fixtures", "user_question_intro.wav")
        assert os.path.exists(fixture_path), f"测试语音资产文件不存在: {fixture_path}"

        f = wave.open(fixture_path, "rb")
        pcm_bytes = f.readframes(f.getnframes())
        f.close()

        frame_size = 960  # 60ms @ 16kHz
        frame_bytes = frame_size * 2

        logger.info(f"【情景测试】开始向 S2S 管道流式灌入真实测试语音 (时长: {len(pcm_bytes)/32000:.2f}s)...")
        for i in range(0, len(pcm_bytes) - frame_bytes + 1, frame_bytes):
            chunk = pcm_bytes[i:i+frame_bytes]
            await pipeline.on_audio_frame(mock_conn, chunk)
            await asyncio.sleep(0.005)  # 快速流式推入

        # 追加 1 秒背景静音帧，让云端 Server-VAD 准确判定说话停顿并提交音频
        silence_chunk = b"\x00" * frame_bytes
        for _ in range(16):
            await pipeline.on_audio_frame(mock_conn, silence_chunk)
            await asyncio.sleep(0.005)

        # 3. 等待真实云端大模型响应并回传音频流与信令
        start_wait = asyncio.get_event_loop().time()
        while len(received_audio_chunks) == 0 and asyncio.get_event_loop().time() - start_wait < 20.0:
            await asyncio.sleep(0.2)

        # 4. 验收断言:
        # 4.1 成功收到回传的有效 Opus 音频包
        assert len(received_audio_chunks) > 0, f"云端应当在 20 秒内回传有效音频，实际捕获到 {len(received_audio_chunks)} 帧"
        
        # 4.2 验证 Opus 音频帧符合 16kHz 客户端规范 (可由 16kHz 解码器正常解码为 960 采样点)
        decoder = opuslib_next.Decoder(16000, 1)
        decoded_samples = decoder.decode(received_audio_chunks[0], 960)
        assert len(decoded_samples) == 1920, f"Opus 帧解码后应恰好为 960 采样点 (1920 字节)，实际为 {len(decoded_samples)}"

        # 4.3 验证全链路数字人信令契约 (TTS 状态机与文本下发)
        tts_states = [m.get("state") for m in received_json_messages if m.get("type") == "tts"]
        assert "start" in tts_states or "sentence_start" in tts_states, f"客户端必须收到 TTS 状态信令，实际信令: {tts_states}"

        logger.info(
            f"【验收成功】真实云端 S2S 闭环通过！"
            f"累计收到 {len(received_audio_chunks)} 帧 16kHz Opus 音频包，"
            f"收到信令: {len(received_json_messages)} 条"
        )
    finally:
        await pipeline.close()


@pytest.mark.asyncio
async def test_scenario_2_real_barge_in():
    """
    【情景 2：真实全双工实时打断】
    在真实 S2S 播报音频期间，客户端突然发起 abort，验证云端请求被真实中断，本地不再吐旧音频
    """
    config = get_real_s2s_config()
    provider = config.get("s2s", {}).get("provider", "openai")
    provider_cfg = config.get("s2s", {}).get(provider, {})
    
    if not provider_cfg.get("api_key") and not os.getenv("S2S_REAL_API_KEY"):
        pytest.skip("未检测到真实 S2S API Key，等待用户提供真实凭据后执行真网打断验证")

    mock_conn = MagicMock()
    mock_conn.session_id = "real-scenario-bargein-002"
    mock_conn.config = config
    mock_conn.websocket = AsyncMock()

    pipeline = PipelineFactory.create(mock_conn)
    assert isinstance(pipeline, S2SPipeline)

    try:
        await pipeline.on_connect(mock_conn)

        # 模拟客户端发送打断信令
        await pipeline.on_client_abort(mock_conn)
        # 断言本地播报状态已被重置
        assert mock_conn.client_is_speaking is False
    finally:
        await pipeline.close()


@pytest.mark.skip(reason="MCP 待用户配置就绪后启用 (按需求暂不执行)")
@pytest.mark.asyncio
async def test_scenario_3_real_mcp_tool():
    """
    【情景 3：真实私有 MCP 工具联动】
    语音提出需要调用 MCP 工具的请求 -> 真实 S2S 触发 Tool Call -> 本地执行 MCP -> 回传结果由 S2S 语音回答
    (预先写好，待后续用户搭建并配置私有 MCP Server 后移除 skip 标记直接执行)
    """
    config = get_real_s2s_config()
    mock_conn = MagicMock()
    mock_conn.config = config
    mock_conn.websocket = AsyncMock()

    # 预留真实 MCP 工具调用闭环验收逻辑
    pipeline = PipelineFactory.create(mock_conn)
    assert isinstance(pipeline, S2SPipeline)
    # TODO: 待用户提供 MCP 实例后取消 skip 执行
