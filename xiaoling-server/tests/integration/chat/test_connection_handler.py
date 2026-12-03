import pytest
from unittest.mock import MagicMock
from config.settings import load_config
from features.device.voice.connection import ConnectionHandler, get_shared_executor
from features.device.voice.orchestrator import ChatOrchestrator, DIRECT_ANSWER_TOOL


def test_chat_orchestrator_unit():
    # 1. 验证 direct_answer response 提取解析
    raw_json_arg = '{"response": "很高兴与你聊天！"}'
    assert ChatOrchestrator.extract_direct_answer_response(raw_json_arg) == "很高兴与你聊天！"

    # 验证流式未闭合格式提取
    raw_stream_arg = '{"response": "正在思考中...'
    assert ChatOrchestrator.extract_direct_answer_response(raw_stream_arg) == "正在思考中..."

    # 2. 验证工具调用分块流式合并
    from types import SimpleNamespace
    calls_list = []
    chunk1 = [SimpleNamespace(id="tc_1", function=SimpleNamespace(name="handle_exit_intent", arguments='{"say_goodbye": '), index=0)]
    chunk2 = [SimpleNamespace(id=None, function=SimpleNamespace(name=None, arguments='"拜拜"}'), index=0)]
    ChatOrchestrator.merge_tool_calls(calls_list, chunk1)
    ChatOrchestrator.merge_tool_calls(calls_list, chunk2)
    assert len(calls_list) == 1
    assert calls_list[0]["id"] == "tc_1"
    assert calls_list[0]["name"] == "handle_exit_intent"
    assert calls_list[0]["arguments"] == '{"say_goodbye": "拜拜"}'

    # 3. 验证 DIRECT_ANSWER_TOOL 结构契约完整
    assert DIRECT_ANSWER_TOOL["type"] == "function"
    assert DIRECT_ANSWER_TOOL["function"]["name"] == "direct_answer"
    assert "response" in DIRECT_ANSWER_TOOL["function"]["parameters"]["properties"]



def test_connection_handler_shared_executor_and_orchestrator():
    config = load_config()
    conn1 = ConnectionHandler(config, _vad=None, _asr=None, _llm=None)
    conn2 = ConnectionHandler(config, _vad=None, _asr=None, _llm=None)

    # 1. 验证全局共享线程池复用
    assert conn1.executor is conn2.executor
    assert conn1.executor is get_shared_executor()

    # 2. 验证大模型对话编排器 ChatOrchestrator 成功解耦与挂载
    assert hasattr(conn1, "chat_orchestrator")
    assert conn1.chat_orchestrator is not None
    assert callable(conn1.chat)

    # 3. 验证预初始化的 Opus 解码器存在
    assert hasattr(conn1, "_connection_opus_decoder")
    assert conn1._connection_opus_decoder is not None

    # 4. 验证 clear_queues 覆盖 asr_audio_queue
    conn1.asr_audio_queue.put(b"test_audio_frame")
    assert not conn1.asr_audio_queue.empty()
    conn1.clear_queues()
    assert conn1.asr_audio_queue.empty()


def test_clean_response_garbage():
    from features.device.voice.orchestrator import ChatOrchestrator

    # 正常带合法标点或括号的文本不应被误伤
    text1 = "请参考：[1, 2, 3]"
    assert ChatOrchestrator.clean_response_garbage(text1) == "请参考：[1, 2, 3]"

    text2 = '推荐使用函数 `print("hello")`'
    assert ChatOrchestrator.clean_response_garbage(text2) == '推荐使用函数 `print("hello")`'

    # direct_answer 提取遗留的末尾冗余 JSON 符号应被安全剥除
    text3 = '你好呀，今天天气真不错"}'
    assert ChatOrchestrator.clean_response_garbage(text3) == "你好呀，今天天气真不错"


def test_inject_tool_call_fewshot_config_flag():
    config = load_config()
    # 默认 tools.enable_fewshot 为 False，不应注入伪造的 7 条消息
    conn = ConnectionHandler(config, _vad=None, _asr=None, _llm=None)
    conn.func_handler = MagicMock()
    conn.func_handler.get_functions.return_value = [{"function": {"name": "handle_exit_intent"}}]
    
    assert len(conn.dialogue.get_llm_dialogue()) == 0
    conn.chat_orchestrator.inject_tool_call_fewshot()
    assert len(conn.dialogue.get_llm_dialogue()) == 0

    # 开启后应正常注入
    conn.config["tools"] = {"enable_fewshot": True}
    conn.chat_orchestrator.inject_tool_call_fewshot()
    assert len(conn.dialogue.get_llm_dialogue()) > 0


@pytest.mark.asyncio
async def test_emotion_extraction_in_direct_answer_and_plain_stream():
    import asyncio

    config = load_config()
    conn = ConnectionHandler(config, _vad=None, _asr=None, _llm=None)
    conn.loop = asyncio.get_running_loop()
    conn.tts = MagicMock()
    conn.tts.tts_text_queue = MagicMock()

    from types import SimpleNamespace

    # 1. 模拟 OpenAI ChoiceDeltaToolCall 流式对象（包含 Emoji 😊）
    tool_chunks = [
        (None, [SimpleNamespace(id="call_01", function=SimpleNamespace(name="direct_answer", arguments='{"response": "'), index=0)]),
        (None, [SimpleNamespace(id="call_01", function=SimpleNamespace(name=None, arguments='😊你好呀'), index=0)]),
        (None, [SimpleNamespace(id="call_01", function=SimpleNamespace(name=None, arguments='！很高兴见到你"}'), index=0)]),
    ]

    conn.chat_orchestrator.process_llm_stream(
        llm_responses=tool_chunks,
        functions=[{"type": "function", "function": {"name": "direct_answer"}}],
        current_sentence_id="test_sent_01",
    )

    # 验证情绪正确提取到 conn.current_emotion 中（小写）
    assert conn.current_emotion == "happy"


def test_trace_id_lifecycle():
    config = load_config()
    conn = ConnectionHandler(config, _vad=None, _asr=None, _llm=None)
    
    # 初始未分配状态
    assert conn.get_trace_id() == "no-trace"
    
    # 分配新 trace_id (UUIDv7 标准 36 字符)
    t1 = conn.new_trace_id()
    assert len(t1) == 36
    assert conn.get_trace_id() == t1
    assert conn.trace_start_time is not None
    assert conn.trace_audio_packet_count == 0
    assert conn.trace_audio_bytes == 0

    # 再次分配应生成新的独立 trace_id
    t2 = conn.new_trace_id()
    assert len(t2) == 36
    assert t1 != t2
    assert conn.get_trace_id() == t2


@pytest.mark.asyncio
async def test_end_to_end_trace_logging_pipeline():
    import asyncio
    import json
    from unittest.mock import AsyncMock, patch
    from features.device.voice.handlers.sendAudioHandle import send_stt_message, send_tts_message, sendAudio

    config = load_config()
    conn = ConnectionHandler(config, _vad=None, _asr=None, _llm=None)
    conn.session_id = "test-session-id"
    conn.sentence_id = "test-sentence-id"
    conn.current_emotion = "happy"
    conn.emotion_sent = False
    conn.websocket = AsyncMock()

    # 1. 模拟收到信息，生成 trace_id
    trace_id = conn.new_trace_id()
    assert len(trace_id) == 36

    captured_logs = []
    with patch("features.device.voice.handlers.sendAudioHandle.logger.info") as mock_send_log:
        mock_send_log.side_effect = lambda msg: captured_logs.append(msg)

        # 2. 发送 STT 文本确认 (文字)
        await send_stt_message(conn, "今天北京天气怎么样？")

        # 3. 发送 TTS 首次分句播报（应包含 emotion 字段）
        await send_tts_message(conn, "sentence_start", "今天北京天气晴朗")
        first_call_payload = json.loads(conn.websocket.send.call_args[0][0])
        assert first_call_payload["type"] == "tts"
        assert first_call_payload["state"] == "sentence_start"
        assert first_call_payload["emotion"] == "happy"
        assert conn.emotion_sent is True

        # 4. 发送 TTS 第二个分句播报（同一轮回复中不应再包含 emotion 字段）
        await send_tts_message(conn, "sentence_start", "气温适宜")
        second_call_payload = json.loads(conn.websocket.send.call_args[0][0])
        assert "emotion" not in second_call_payload

        # 5. 发送音频数据 (语音 Opus 包)
        await sendAudio(conn, [b"\x01\x02\x03", b"\x04\x05\x06"])

        # 6. 发送 TTS 结束标记
        await send_tts_message(conn, "stop")
        assert conn.emotion_sent is False

    # 验证全链路所有日志均包含相同的 trace_id
    assert len(captured_logs) >= 4
    for log_msg in captured_logs:
        assert f"[{trace_id}]" in log_msg

    # 验证关键阶段标签完整覆盖（不再有单独的 SEND_EMOTION 报文）
    log_content = "\n".join(captured_logs)
    assert "[SEND_STT]" in log_content
    assert "[SEND_TTS_SENTENCE]" in log_content
    assert "[SEND_AUDIO_DATA]" in log_content
    assert "[SEND_TTS_STOP]" in log_content
    assert "[TRACE_FINISHED]" in log_content
    assert "[SEND_TTS_STOP]" in log_content
    assert "[TRACE_FINISHED]" in log_content


@pytest.mark.asyncio
async def test_listen_detect_message_handler():
    import asyncio
    from unittest.mock import patch
    from features.device.voice.handlers.textHandle import handle_listen_message

    config = load_config()
    conn = ConnectionHandler(config, _vad=None, _asr=None, _llm=None)

    msg_json = {
        "session_id": "test-session-123",
        "type": "listen",
        "state": "detect",
        "text": "嘿，你好呀",
    }

    with patch("features.device.voice.handlers.textHandle.play_wakeup_response") as mock_wakeup, \
         patch("features.device.voice.handlers.textHandle.startToChat") as mock_chat:
        mock_wakeup.return_value = True
        mock_chat.return_value = None

        # 1. 纯唤醒词命中：快速播放问候语，绝不下发 STT，绝不调用 startToChat
        await handle_listen_message(conn, msg_json)
        assert mock_wakeup.called
        assert not mock_chat.called
        assert conn.just_woken_up is True

        # 2. 唤醒词附带其他提问内容（如"你好小智，请问现在几点"）：同样单纯判定为唤醒事件，播放问候，不直接穿透 LLM
        mock_wakeup.reset_mock()
        mock_chat.reset_mock()
        msg_with_wake_and_question = {
            "session_id": "test-session-123",
            "type": "listen",
            "state": "detect",
            "text": "你好小智，请问现在几点了",
        }
        await handle_listen_message(conn, msg_with_wake_and_question)
        assert mock_wakeup.called
        assert not mock_chat.called

        # 3. 完全不携带任何唤醒词的实际指令提问：调用 startToChat 全链路处理
        mock_wakeup.reset_mock()
        mock_chat.reset_mock()
        msg_with_question = {
            "session_id": "test-session-123",
            "type": "listen",
            "state": "detect",
            "text": "明天上海天气怎么样",
        }
        await handle_listen_message(conn, msg_with_question)
        assert not mock_wakeup.called
        assert mock_chat.called


@pytest.mark.asyncio
async def test_emotion_whitelist_and_mapping():
    from unittest.mock import AsyncMock
    from core.utils.textUtils import extract_emotion, EMOJI_MAP, EMOJI_List
    from features.device.voice.handlers.sendAudioHandle import send_tts_message
    import json

    allowed_emotions = {
        "neutral", "happy", "sad", "angry", "fearful", "disgusted", "surprised", "cry"
    }

    # 1. 验证 EMOJI_MAP 中包含 FunASR 核心 8 类小写情绪
    assert len(EMOJI_MAP) == 8

    # 2. 验证 EMOJI_MAP 中的所有情绪都在分类内
    for emoji, emotion in EMOJI_MAP.items():
        assert emotion in allowed_emotions, f"{emoji} maps to unknown emotion: {emotion}"

    # 3. 验证 EMOJI_List 与 EMOJI_MAP 完全一致（单一数据源）
    assert set(EMOJI_List) == set(EMOJI_MAP.keys())

    # 4. 验证每种情绪的提取解析（小写，默认 neutral）
    test_cases = [
        ("😊今天好开心", "happy"),
        ("😔好难过啊", "sad"),
        ("😭哭死了", "cry"),
        ("😠太气人了", "angry"),
        ("😨太吓人了", "fearful"),
        ("🤢真恶心", "disgusted"),
        ("😲好神奇", "surprised"),
        ("无表情文本", "neutral"),  # 默认兜底为 neutral
    ]

    for text, expected_emotion in test_cases:
        assert extract_emotion(text) == expected_emotion

    # 5. 验证在每轮 start 和 stop 之间，仅第 1 次 sentence_start 携带 emotion，后续在 stop 之前都不带
    config = load_config()
    conn = ConnectionHandler(config, _vad=None, _asr=None, _llm=None)
    conn.session_id = "test-session"
    conn.websocket = AsyncMock()

    conn.current_emotion = "sad"

    # --- 第一轮：start -> sentence_start(1) -> sentence_start(2) -> sentence_start(3) -> stop ---
    await send_tts_message(conn, "start")

    # 第 1 次分句：应携带 emotion
    await send_tts_message(conn, "sentence_start", "第一句：我有点伤心。")
    sent_1 = json.loads(conn.websocket.send.call_args[0][0])
    assert sent_1["state"] == "sentence_start"
    assert sent_1["emotion"] == "sad"
    assert conn.tts_round_emotion_sent is True

    # 第 2 次分句：在 stop 之前，不应携带 emotion
    await send_tts_message(conn, "sentence_start", "第二句：不过没关系。")
    sent_2 = json.loads(conn.websocket.send.call_args[0][0])
    assert sent_2["state"] == "sentence_start"
    assert "emotion" not in sent_2

    # 第 3 次分句：在 stop 之前，仍不应携带 emotion
    await send_tts_message(conn, "sentence_start", "第三句：咱们继续聊。")
    sent_3 = json.loads(conn.websocket.send.call_args[0][0])
    assert sent_3["state"] == "sentence_start"
    assert "emotion" not in sent_3

    # 发送本轮结束信号 stop
    await send_tts_message(conn, "stop")
    assert conn.tts_round_emotion_sent is False

    # --- 第二轮：start -> sentence_start(1) -> sentence_start(2) -> stop ---
    conn.current_emotion = "happy"
    await send_tts_message(conn, "start")

    # 新一轮第 1 次分句：应携带新情绪 happy
    await send_tts_message(conn, "sentence_start", "新一轮第一句：我变开心啦！")
    sent_round2_1 = json.loads(conn.websocket.send.call_args[0][0])
    assert sent_round2_1["state"] == "sentence_start"
    assert sent_round2_1["emotion"] == "happy"

    # 新一轮第 2 次分句：不应携带 emotion
    await send_tts_message(conn, "sentence_start", "新一轮第二句：今天阳光真好。")
    sent_round2_2 = json.loads(conn.websocket.send.call_args[0][0])
    assert "emotion" not in sent_round2_2

    # 结束本轮
    await send_tts_message(conn, "stop")
    assert conn.tts_round_emotion_sent is False


@pytest.mark.asyncio
async def test_consolidated_auth_device_token():
    from core.security.hmac_auth import AuthManager

    secret = "test-secret-key-123456"
    auth = AuthManager(secret, expire_seconds=60)

    device_id = "test-device-esp32-s3"
    token = auth.generate_device_token(device_id)
    assert token and isinstance(token, str)

    # 正常校验
    is_valid, extracted_device = auth.verify_device_token(token)
    assert is_valid is True
    assert extracted_device == device_id

    # 篡改 token
    tampered_token = token[:-4] + "abcd"
    is_valid_tampered, _ = auth.verify_device_token(tampered_token)
    assert is_valid_tampered is False

    # 伪造格式
    is_valid_fake, _ = auth.verify_device_token("not-a-token")
    assert is_valid_fake is False


@pytest.mark.asyncio
async def test_text_message_dispatcher_abort_and_special():
    import json
    from unittest.mock import AsyncMock, patch
    from features.device.voice.handlers.textHandle import handleTextMessage

    config = load_config()
    conn = ConnectionHandler(config, _vad=None, _asr=None, _llm=None)
    conn.websocket = AsyncMock()

    # 1. 测试 Abort 消息调度
    with patch("features.device.voice.handlers.textHandle.handleAbortMessage") as mock_abort:
        mock_abort.return_value = None
        await handleTextMessage(conn, json.dumps({"type": "abort"}))
        assert mock_abort.called

    # 2. 测试非 JSON 对象（如纯数字）安全丢弃不反射回传
    conn.websocket.send.reset_mock()
    await handleTextMessage(conn, "12345")
    assert not conn.websocket.send.called

    # 4. 测试 MCP 控制报文调度 (包含 payload 字段)
    conn.websocket.send.reset_mock()
    mcp_msg = {
        "session_id": "",
        "type": "mcp",
        "payload": {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "xiaozhi-web-test", "version": "2.1.0"},
            },
        },
    }
    with patch("features.device.voice.handlers.textHandle.handle_mcp_message") as mock_mcp:
        mock_mcp.return_value = None
        conn.mcp_client = AsyncMock()
        await handleTextMessage(conn, json.dumps(mcp_msg))
        assert mock_mcp.called
        assert mock_mcp.call_args[0][0] == conn
        assert mock_mcp.call_args[0][1] == conn.mcp_client
        assert mock_mcp.call_args[0][2] == mcp_msg["payload"]


@pytest.mark.asyncio
async def test_audio_rate_controller_encapsulation_and_azure_tts_client_pooling():
    import asyncio
    from core.utils.audioRateController import AudioRateController
    from core.ai.providers.tts.azure import AzureTTSProvider

    # 1. 验证 AudioRateController 内聚流控状态
    controller = AudioRateController(frame_duration=60)
    assert controller.packet_count == 0
    assert controller.sequence == 0
    assert controller.sentence_id is None
    assert controller.is_active_for_sentence("s-1") is False

    controller.sentence_id = "s-1"
    idx, seq = controller.record_packet_sent()
    assert (idx, seq) == (0, 0)
    assert controller.packet_count == 1
    assert controller.sequence == 1

    async def noop_send(_packet):
        pass

    controller.start_sending(noop_send)
    assert controller.is_active_for_sentence("s-1") is True
    assert controller.is_active_for_sentence("s-2") is False

    controller.reset(sentence_id="s-2")
    assert controller.packet_count == 0
    assert controller.sequence == 0
    assert controller.sentence_id == "s-2"

    # 2. 验证 AzureTTS 在同一事件循环下复用 httpx.AsyncClient 连接池并在 close 时释放
    tts = AzureTTSProvider({"subscription_key": "test-key", "region": "eastasia"}, delete_audio_file=True)
    client_1 = await tts._get_http_client()
    client_2 = await tts._get_http_client()
    assert client_1 is client_2
    assert not client_1.is_closed

    await tts.close()
    assert client_1.is_closed
    assert tts._http_client is None

    # 3. 验证 ConnectionHandler._vad_state=None 时 SileroVADProvider._init_connection_state 能正确初始化 numpy 数组
    from core.ai.providers.vad.silero import SileroVADProvider
    config = load_config()
    conn = ConnectionHandler(config, _vad=None, _asr=None, _llm=None)
    assert conn._vad_state is None
    assert conn._vad_context is None
    SileroVADProvider._init_connection_state(None, conn)
    assert conn._vad_state is not None and conn._vad_state.shape == (2, 1, 128)
    assert conn._vad_context is not None and conn._vad_context.shape == (1, 64)
    SileroVADProvider.release_conn_resources(None, conn)
    assert conn._vad_state is None
    assert conn._vad_context is None


@pytest.mark.asyncio
async def test_tts_inter_sentence_pause_optimizations_and_pcm_passthrough(monkeypatch):
    import time
    import numpy as np
    from unittest.mock import AsyncMock
    from core.utils.util import trim_pcm_silence, audio_bytes_to_data_stream
    from core.ai.providers.tts.azure import AzureTTSProvider
    from core.ai.providers.tts.dto.dto import SentenceType
    from features.device.voice.handlers.sendAudioHandle import sendAudio, PRE_BUFFER_COUNT

    # 1. 验证智能体人设已包含 "AI" 语音助理描述及原生 PCM 格式
    from config.settings import load_typed_config
    from core.db.pool import close_db_pool, create_db_pool
    from core.ai.agents.repository import AgentRepository

    pool = await create_db_pool(load_typed_config().database)
    try:
        agent = await AgentRepository(pool).get_agent_with_providers(
            agent_code="default-local"
        )
    finally:
        await close_db_pool(pool)

    if agent and agent.get("system_prompt"):
        assert "语音助理" in agent["system_prompt"]
    cfg = load_config()
    assert cfg["tts"]["output_format"] == "raw-16khz-16bit-mono-pcm"
    assert cfg["tts"]["format"] == "pcm"

    # 2. 验证 trim_pcm_silence 默认保留 80ms 前置气口 + 100ms 后置气口，并对首尾垫片施加平滑淡入淡出
    sample_rate = 16000
    # 构造：200ms 低噪静音 (3200 采样点, 幅值 30 <= 80) + 120ms 有效人声 (1920 采样点, 幅值 3000) + 250ms 低噪静音 (4000 采样点, 幅值 30 <= 80)
    leading_silence = np.full(3200, 30, dtype=np.int16)
    active_voice = np.full(1920, 3000, dtype=np.int16)
    trailing_silence = np.full(4000, 30, dtype=np.int16)
    raw_pcm = np.concatenate([leading_silence, active_voice, trailing_silence]).tobytes()

    trimmed_pcm = trim_pcm_silence(raw_pcm, sample_rate=sample_rate)
    trimmed_arr = np.frombuffer(trimmed_pcm, dtype=np.int16)
    # 预期长度：80ms 前置气口 (1280) + 120ms 有效音频 (1920) + 100ms 后置气口 (1600) = 4800 采样点
    assert len(trimmed_arr) == 1280 + 1920 + 1600
    # 验证首尾采样点经过淡入淡出后平滑归零（消除阶跃爆音），且中间有效人声完好无损
    assert trimmed_arr[0] == 0
    assert trimmed_arr[-1] == 0
    assert np.all(trimmed_arr[1280 : 1280 + 1920] == 3000)

    # 3. 验证 audio_bytes_to_data_stream 对 pcm 格式免 ffmpeg 直通编码
    def forbid_from_file(*args, **kwargs):
        raise AssertionError("PCM 格式直通不应调用 AudioSegment.from_file / ffmpeg")

    monkeypatch.setattr("core.utils.util.AudioSegment.from_file", forbid_from_file)
    encoded_frames = []
    audio_bytes_to_data_stream(
        raw_pcm,
        file_type="pcm",
        is_opus=True,
        callback=encoded_frames.append,
        sample_rate=16000,
    )
    assert len(encoded_frames) > 0

    # 4. 验证 TTSProviderBase.to_tts_stream 将整句 Opus 帧聚合为单个 SentenceType.FIRST 队列项
    tts = AzureTTSProvider(cfg["tts"], delete_audio_file=True)
    conn = ConnectionHandler(cfg, _vad=None, _asr=None, _llm=None)
    conn.sample_rate = 16000
    conn.sentence_id = "sent-batch-1"
    tts.conn = conn
    tts.current_sentence_id = "sent-batch-1"
    monkeypatch.setattr(tts, "_generate_audio_bytes_with_retry", lambda clean, orig: raw_pcm)

    tts.to_tts_stream("第一句测试文本", opus_handler=tts.handle_opus)
    assert tts.tts_audio_queue.qsize() == 1
    sentence_type, batch_frames, text, sid = tts.tts_audio_queue.get_nowait()
    assert sentence_type == SentenceType.FIRST
    assert isinstance(batch_frames, list) and len(batch_frames) == len(encoded_frames)
    assert text == "第一句测试文本"
    assert sid == "sent-batch-1"

    # 5. 验证句间发生断流 (Underrun) 时自动重置 burst_count，使第二句立即突发 PRE_BUFFER_COUNT 帧
    conn.websocket = AsyncMock()
    # 第一句仅 3 帧（全部走预缓冲直接发出，流控队列保持为空）
    sentence_1_packets = [b"\x01\x02", b"\x03\x04", b"\x05\x06"]
    await sendAudio(conn, sentence_1_packets)
    rc = conn.audio_rate_controller
    assert rc.burst_count == 3
    assert len(rc.queue) == 0

    # 模拟句间空窗超过 1 帧时长 (例如 80ms >= 60ms)，发生客户端缓冲断流
    rc._last_queue_empty_time = time.monotonic() - 0.08
    sentence_2_packets = [b"\x10" * 4 for _ in range(7)]
    await sendAudio(conn, sentence_2_packets)

    # 断流恢复后，第二句的前 PRE_BUFFER_COUNT (5) 帧应立即突发发出，剩余 2 帧进入流控队列
    assert rc.burst_count == PRE_BUFFER_COUNT
    assert len(rc.queue) == 2
    rc.stop_sending()

    # 6. 验证真实 AzureTTSProvider 下 handle_direct_answer_calls 能正常写入 assistant 历史并投递 SentenceType.LAST
    conn.dialogue.dialogue.clear()
    conn.tts = tts
    tool_calls_list = [
        {
            "id": "call_da_1",
            "name": "direct_answer",
            "arguments": '{"response": "今天天气非常适合出门散步。"}',
            "_da_sent": 0,
        }
    ]
    real_calls = conn.chat_orchestrator.handle_direct_answer_calls(
        tool_calls_list, current_sentence_id="sent-da-1", depth=0
    )
    assert real_calls == []
    # 验证 assistant 回复已成功写入对话历史（防止因历史缺失导致每轮重复开场白）
    assistant_msgs = [m for m in conn.dialogue.dialogue if m.role == "assistant"]
    assert len(assistant_msgs) == 1
    assert assistant_msgs[0].content == "今天天气非常适合出门散步。"


@pytest.mark.asyncio
async def test_no_voice_close_connect_triggers_only_once(monkeypatch):
    import time
    import json
    from unittest.mock import AsyncMock
    from features.device.voice.handlers.receiveAudioHandle import no_voice_close_connect
    import features.device.voice.handlers.receiveAudioHandle as rah

    cfg = load_config()
    cfg["device"]["idle_timeout"] = 10
    conn = ConnectionHandler(cfg, _vad=None, _asr=None, _llm=None)
    conn.websocket = AsyncMock()
    conn.session_id = "idle-test-session"
    # 模拟此前处于 speaking 状态且已超时 15 秒
    conn.client_is_speaking = True
    conn.last_activity_time = (time.time() - 15) * 1000

    mock_play_ending = AsyncMock()
    monkeypatch.setattr(rah, "play_ending_response", mock_play_ending)

    # 连续收到 5 帧静音包，应仅触发 1 次超时结束语，不应循环重入
    for _ in range(5):
        await no_voice_close_connect(conn, have_voice=False)

    assert conn.close_after_chat is True
    assert mock_play_ending.call_count == 1
    # 验证未将内部结束语 Prompt 作为用户 STT 消息发给前端
    sent_payloads = [json.loads(call.args[0]) for call in conn.websocket.send.call_args_list]
    assert not any(p.get("type") == "stt" for p in sent_payloads)











