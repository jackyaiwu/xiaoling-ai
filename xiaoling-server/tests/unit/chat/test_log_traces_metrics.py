"""
单元与集成测试：全链路耗时度量与指标埋点 (ai_traces)
验证 TurnMetrics 领域模型、TraceRepository.save_trace UPSERT 逻辑、
以及 VAD、ASR、LLM TTFT、TTS 首包与全链路总耗时在各 Handler 中的精准捕获与持久化（零 error_message）。
"""
import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.ai.traces.repository import TraceRepository
from features.device.voice.handlers.abortHandle import handleAbortMessage
from features.device.voice.handlers.sendAudioHandle import sendAudio, send_tts_message
from features.device.voice.orchestrator import ChatOrchestrator
from features.device.voice.session import SessionContext, TurnMetrics


def test_turn_metrics_model_lifecycle():
    """验证 TurnMetrics 模型的初始值、赋值与 reset 状态清理"""
    metrics = TurnMetrics(trace_id="trace_test_001")
    assert metrics.trace_id == "trace_test_001"
    assert metrics.vad_latency_ms is None
    assert metrics.asr_latency_ms is None
    assert metrics.llm_first_token_latency_ms is None
    assert metrics.tts_first_chunk_latency_ms is None
    assert metrics.is_aborted is False
    assert metrics.has_tool_call is False

    metrics.vad_latency_ms = 600
    metrics.asr_latency_ms = 450
    metrics.llm_first_token_latency_ms = 320
    metrics.tts_first_chunk_latency_ms = 180
    metrics.has_tool_call = True
    metrics.is_aborted = True

    assert metrics.vad_latency_ms == 600
    assert metrics.asr_latency_ms == 450
    assert metrics.llm_first_token_latency_ms == 320
    assert metrics.tts_first_chunk_latency_ms == 180

    metrics.reset("trace_test_002")
    assert metrics.trace_id == "trace_test_002"
    assert metrics.vad_latency_ms is None
    assert metrics.asr_latency_ms is None
    assert metrics.llm_first_token_latency_ms is None
    assert metrics.tts_first_chunk_latency_ms is None
    assert metrics.is_aborted is False
    assert metrics.has_tool_call is False


def test_session_context_turn_metrics_integration():
    """验证 SessionContext 中嵌入的 turn_metrics 协同"""
    session = SessionContext(session_id="019323c2-d467-73d8-86d7-e25fcf958188")
    assert hasattr(session, "turn_metrics")
    assert isinstance(session.turn_metrics, TurnMetrics)
    session.turn_metrics.asr_latency_ms = 500
    assert session.turn_metrics.asr_latency_ms == 500


@pytest.mark.asyncio
async def test_trace_repository_save_trace_upsert():
    """验证 TraceRepository.save_trace 正确调用底层 ai_traces 表并传递完整阶段耗时与 tool_calls"""
    mock_pool = MagicMock()
    mock_conn = AsyncMock()
    mock_pool.acquire.return_value.__aenter__.return_value = mock_conn

    msg_uuid = "019323c2-d467-73d8-86d7-000000000042"
    repo = TraceRepository(mock_pool)
    await repo.save_trace(
        trace_id="trace_full_001",
        session_id="019323c2-d467-73d8-86d7-e25fcf958188",
        message_id=msg_uuid,
        vad_latency_ms=650,
        asr_latency_ms=420,
        llm_first_token_latency_ms=310,
        tts_first_chunk_latency_ms=195,
        total_latency_ms=1850,
        status="completed",
        tool_calls=[{"tool_name": "get_weather", "status": "success"}],
    )

    mock_conn.execute.assert_called_once()
    args = mock_conn.execute.call_args[0]
    sql = args[0]
    assert "INSERT INTO ai_traces" in sql
    assert "ON CONFLICT (trace_id) DO UPDATE SET" in sql
    assert "error_message" not in sql
    assert "rag_latency_ms" not in sql
    assert args[1] == "trace_full_001"
    assert str(args[2]) == "019323c2-d467-73d8-86d7-e25fcf958188"
    assert str(args[3]) == msg_uuid
    assert args[4] == 650
    assert args[5] == 420
    assert args[6] == 310
    assert args[7] == 195
    assert args[8] == 1850
    assert args[9] == "completed"
    assert args[10] == [{"tool_name": "get_weather", "status": "success"}]


@pytest.mark.asyncio
async def test_send_tts_stop_metrics_dispatch():
    """验证 send_tts_message 在 stop 结束时准确提取各阶段指标并调用 conn.trace_repo.save_trace"""
    mock_trace_repo = MagicMock(spec=TraceRepository)
    mock_trace_repo.save_trace = AsyncMock()

    mock_conn = MagicMock()
    mock_conn.session_id = "019323c2-d467-73d8-86d7-e25fcf958188"
    mock_conn.device_id = "test_device_mac"
    mock_conn.trace_id = "trace_stop_test_001"
    mock_conn.trace_start_time = time.time() - 1.5
    mock_conn.client_abort = False
    mock_conn.has_tool_call = False
    mock_conn.config = {"device": {}, "character": {}}
    mock_conn.audio_rate_controller = None
    mock_conn.websocket = AsyncMock()
    mock_conn.trace_repo = mock_trace_repo

    session = SessionContext(session_id=mock_conn.session_id)
    session.turn_metrics.vad_latency_ms = 700
    session.turn_metrics.asr_latency_ms = 380
    session.turn_metrics.llm_first_token_latency_ms = 290
    session.turn_metrics.tts_first_chunk_latency_ms = 150
    mock_conn.session = session

    with patch("features.device.voice.handlers.sendAudioHandle.audio_to_data", new=AsyncMock(return_value=[])), \
         patch("features.device.voice.handlers.sendAudioHandle.sendAudio", new=AsyncMock()):
        await send_tts_message(mock_conn, "stop")
        await asyncio.sleep(0.01)

        mock_trace_repo.save_trace.assert_called_once()
        kwargs = mock_trace_repo.save_trace.call_args[1]
        assert kwargs["trace_id"] == "trace_stop_test_001"
        assert kwargs["vad_latency_ms"] == 700
        assert kwargs["asr_latency_ms"] == 380
        assert kwargs["llm_first_token_latency_ms"] == 290
        assert kwargs["tts_first_chunk_latency_ms"] == 150
        assert kwargs["total_latency_ms"] >= 1400
        assert kwargs["status"] == "completed"


@pytest.mark.asyncio
async def test_handle_abort_message_metrics_dispatch():
    """验证用户打断时 handleAbortMessage 标记 status='aborted' 并通过 conn.trace_repo 异步保存指标"""
    mock_trace_repo = MagicMock(spec=TraceRepository)
    mock_trace_repo.save_trace = AsyncMock()

    mock_conn = MagicMock()
    mock_conn.session_id = "019323c2-d467-73d8-86d7-e25fcf958188"
    mock_conn.device_id = "test_device_mac"
    mock_conn.trace_id = "trace_abort_test_001"
    mock_conn.trace_start_time = time.time() - 0.8
    mock_conn.websocket = AsyncMock()
    mock_conn.trace_repo = mock_trace_repo

    session = SessionContext(session_id=mock_conn.session_id)
    session.turn_metrics.vad_latency_ms = 600
    session.turn_metrics.asr_latency_ms = 300
    mock_conn.session = session

    await handleAbortMessage(mock_conn)
    await asyncio.sleep(0.01)

    assert mock_conn.client_abort is True
    assert session.turn_metrics.is_aborted is True

    mock_trace_repo.save_trace.assert_called_once()
    kwargs = mock_trace_repo.save_trace.call_args[1]
    assert kwargs["trace_id"] == "trace_abort_test_001"
    assert kwargs["status"] == "aborted"
    assert kwargs["vad_latency_ms"] == 600
    assert kwargs["asr_latency_ms"] == 300


@pytest.mark.asyncio
async def test_send_audio_first_chunk_latency_capture():
    """验证 sendAudio 在下发首包音频时正确捕获 tts_first_chunk_latency_ms"""
    mock_conn = MagicMock()
    mock_conn.trace_id = "trace_first_chunk_001"
    mock_conn.sentence_id = "sentence_001"
    mock_conn.config = {"tts": {"audio_send_delay": 0}}
    session = SessionContext(session_id="019323c2-d467-73d8-86d7-e25fcf958188")
    session.turn_metrics.tts_start_time = time.monotonic() - 0.25
    mock_conn.session = session
    mock_conn.trace_audio_packet_count = 0

    with patch("features.device.voice.handlers.sendAudioHandle._send_audio_with_rate_control", new=AsyncMock()):
        await sendAudio(mock_conn, [b"opus_frame_1", b"opus_frame_2"])

        assert session.turn_metrics.tts_first_chunk_latency_ms is not None
        assert 200 <= session.turn_metrics.tts_first_chunk_latency_ms <= 400


def test_orchestrator_llm_ttft_capture():
    """验证 ChatOrchestrator.process_llm_stream 在收到首个 token chunk 时计算 llm_first_token_latency_ms"""
    mock_conn = MagicMock()
    mock_conn.client_abort = False
    mock_conn.features = {}
    mock_conn.get_trace_id.return_value = "trace_ttft_001"
    mock_conn.intent_type = "chat"

    session = SessionContext(session_id="019323c2-d467-73d8-86d7-e25fcf958188")
    session.turn_metrics.llm_start_time = time.monotonic() - 0.35
    mock_conn.session = session

    mock_tts = MagicMock()
    mock_conn.tts = mock_tts
    orchestrator = ChatOrchestrator(conn=mock_conn)

    fake_stream = ["你好", "，我是", "AI小智"]
    orchestrator.process_llm_stream(fake_stream, functions=None, current_sentence_id="sent_001")

    assert session.turn_metrics.llm_first_token_latency_ms is not None
    assert 300 <= session.turn_metrics.llm_first_token_latency_ms <= 500


@pytest.mark.asyncio
async def test_e2e_total_latency_locked_at_first_audio_excluding_playback():
    """验证 total_latency_ms 在首包音频发出时锁定（含前置 VAD+ASR），不被后续数秒流控播音拉长"""
    mock_trace_repo = MagicMock(spec=TraceRepository)
    mock_trace_repo.save_trace = AsyncMock()

    mock_conn = MagicMock()
    mock_conn.session_id = "019323c2-d467-73d8-86d7-e25fcf958188"
    mock_conn.trace_id = "trace_e2e_lock_001"
    mock_conn.sentence_id = "sentence_e2e_001"
    mock_conn.config = {"tts": {"audio_send_delay": 0}, "device": {}, "character": {}}
    mock_conn.client_abort = False
    mock_conn.has_tool_call = False
    mock_conn.audio_rate_controller = None
    mock_conn.websocket = AsyncMock()
    mock_conn.trace_repo = mock_trace_repo
    mock_conn.trace_audio_packet_count = 0

    session = SessionContext(session_id=mock_conn.session_id)
    session.turn_metrics.reset(mock_conn.trace_id)
    # 模拟用户说完话距今 1.2s (VAD 500ms + ASR 400ms + LLM/TTS 300ms)
    msg_uuid_518 = "019323c2-d467-73d8-86d7-000000000518"
    session.turn_metrics.vad_latency_ms = 500
    session.turn_metrics.asr_latency_ms = 400
    session.turn_metrics.llm_first_token_latency_ms = 180
    session.turn_metrics.tts_start_time = time.monotonic() - 0.12
    session.turn_metrics.turn_origin_monotonic = time.monotonic() - 1.20
    session.turn_metrics.message_id = msg_uuid_518
    mock_conn.trace_start_time = time.time() - 1.20
    mock_conn.session = session

    with patch("features.device.voice.handlers.sendAudioHandle._send_audio_with_rate_control", new=AsyncMock()):
        await sendAudio(mock_conn, [b"opus_1", b"opus_2"])

    locked_e2e = session.turn_metrics.total_latency_ms
    assert locked_e2e is not None
    assert 1150 <= locked_e2e <= 1450

    # 模拟后续播音耗时 8 秒后再发送 stop，total_latency_ms 仍保持首音锁定的 ~1200ms
    mock_conn.trace_start_time = time.time() - 9.20
    await send_tts_message(mock_conn, "stop")
    await asyncio.sleep(0.01)

    mock_trace_repo.save_trace.assert_called_once()
    kwargs = mock_trace_repo.save_trace.call_args[1]
    assert kwargs["total_latency_ms"] == locked_e2e
    assert kwargs["message_id"] == msg_uuid_518


@pytest.mark.asyncio
async def test_orchestrator_save_message_backfills_trace_message_id():
    """验证 assistant 消息入库晚于 tts stop 时自动通过 save_trace 回填 message_id"""
    msg_uuid_777 = "019323c2-d467-73d8-86d7-000000000777"
    mock_chat_repo = MagicMock()
    mock_chat_repo.save_message = AsyncMock(return_value=msg_uuid_777)
    mock_trace_repo = MagicMock(spec=TraceRepository)
    mock_trace_repo.save_trace = AsyncMock()

    mock_conn = MagicMock()
    mock_conn.session_id = "019323c2-d467-73d8-86d7-e25fcf958188"
    mock_conn.get_trace_id.return_value = "trace_backfill_777"
    mock_conn.loop = None
    mock_conn.chat_repo = mock_chat_repo
    mock_conn.trace_repo = mock_trace_repo

    session = SessionContext(session_id=mock_conn.session_id)
    session.turn_metrics.reset("trace_backfill_777")
    session.turn_metrics.trace_saved = True
    mock_conn.session = session

    orchestrator = ChatOrchestrator(conn=mock_conn)
    orchestrator._save_message_safe(
        role="assistant",
        content="测试回填消息关联",
        model_provider_id="019323c2-d467-73d8-86d7-000000000004",
        input_tokens=100,
        output_tokens=12,
    )
    await asyncio.sleep(0.02)

    assert session.turn_metrics.message_id == msg_uuid_777
    mock_trace_repo.save_trace.assert_called_once_with(
        trace_id="trace_backfill_777",
        session_id=mock_conn.session_id,
        message_id=msg_uuid_777,
    )


def test_exit_intent_dedup_and_direct_exit_typo_matching():
    """验证 handle_exit_intent 在本轮已流式输出告别文本时不重复合成 ending_msg，且 check_direct_exit 兼容常见 ASR 拼写抖动"""
    from core.ai.tools.register import Action, ActionResponse
    from features.device.voice.handlers.intentHandler import BUILTIN_EXIT_COMMANDS

    assert "goododbye" in BUILTIN_EXIT_COMMANDS
    assert "gobye" in BUILTIN_EXIT_COMMANDS
    assert "byebye" in BUILTIN_EXIT_COMMANDS

    mock_conn = MagicMock()
    mock_conn.session_id = "019323c2-d467-73d8-86d7-e25fcf958188"
    mock_conn.get_trace_id.return_value = "trace_exit_dedup_001"
    mock_conn.loop = None
    mock_conn.chat_repo = None
    mock_conn.tts = MagicMock()
    mock_conn.dialogue = MagicMock()
    mock_conn.llm = MagicMock()
    mock_conn.llm.get_and_clear_session_usage.return_value = {"input_tokens": 50, "output_tokens": 8}

    orchestrator = ChatOrchestrator(conn=mock_conn)
    tool_results = [
        (
            ActionResponse(action=Action.RESPONSE, result="退出意图已处理", response="再见啦，有需要随时叫我哦"),
            {"id": "call_exit_1", "name": "handle_exit_intent", "arguments": '{"say_goodbye": "再见，愿您今日顺遂。"}'},
        )
    ]
    orchestrator.handle_function_result(
        tool_results,
        depth=0,
        streamed_text="再见，愿您今日顺遂。",
        current_sentence_id="sent_exit_1",
    )

    mock_conn.tts.tts_one_sentence.assert_not_called()
    mock_conn.dialogue.put.assert_not_called()


@pytest.mark.asyncio
async def test_s2s_pipeline_records_trace_and_links_message_id():
    """验证 S2SPipeline 在全双工语音对话完成时记录 ai_traces 并关联 assistant message_id"""
    import base64
    import json
    from features.device.voice.pipelines.s2s_pipeline import S2SPipeline

    msg_uuid_901 = "019323c2-d467-73d8-86d7-000000000901"
    mock_chat_repo = MagicMock()
    mock_chat_repo.save_message = AsyncMock(return_value=msg_uuid_901)
    mock_trace_repo = MagicMock(spec=TraceRepository)
    mock_trace_repo.save_trace = AsyncMock()

    mock_conn = MagicMock()
    mock_conn.session_id = "019323c2-d467-73d8-86d7-e25fcf958188"
    mock_conn.client_abort = False
    mock_conn.has_tool_call = False
    mock_conn.config = {"s2s": {"provider": "openai", "openai": {"sample_rate": 16000}}}
    mock_conn.audio_rate_controller = None
    mock_conn.websocket = AsyncMock()
    mock_conn.websocket.closed = False
    mock_conn.chat_repo = mock_chat_repo
    mock_conn.trace_repo = mock_trace_repo

    session = SessionContext(session_id=mock_conn.session_id)
    session.agent.s2s_provider_id = "019323c2-d467-73d8-86d7-000000000007"
    mock_conn.session = session

    def _new_tid():
        tid = "s2s_trace_001"
        mock_conn.trace_id = tid
        mock_conn.trace_start_time = time.time()
        session.turn_metrics.reset(tid)
        return tid

    mock_conn.new_trace_id.side_effect = _new_tid

    pipeline = S2SPipeline(mock_conn, mock_conn.config)
    pcm_60ms = b"\x00\x00" * 960
    events = [
        json.dumps({"type": "input_audio_buffer.speech_stopped"}),
        json.dumps({"type": "response.audio_transcript.delta", "delta": "你好，我在呢。"}),
        json.dumps({"type": "response.audio.delta", "delta": base64.b64encode(pcm_60ms).decode("ascii")}),
        json.dumps({"type": "response.done", "response": {"usage": {"input_tokens": 120, "output_tokens": 10}}}),
    ]

    class _FakeWS:
        def __aiter__(self):
            async def _gen():
                for ev in events:
                    yield ev
            return _gen()

    pipeline.upstream_ws = _FakeWS()
    await pipeline._listen_upstream_loop()
    await asyncio.sleep(0.03)

    assert mock_trace_repo.save_trace.call_count >= 1
    saved_calls = [c.kwargs for c in mock_trace_repo.save_trace.call_args_list]
    assert any(c.get("trace_id") == "s2s_trace_001" and c.get("status") == "completed" for c in saved_calls)
    assert any(c.get("trace_id") == "s2s_trace_001" and c.get("message_id") == msg_uuid_901 for c in saved_calls)
