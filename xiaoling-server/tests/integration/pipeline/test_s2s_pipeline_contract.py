"""
测试 S2S 原生端到端管道接口契约与状态机 (S2S Pipeline Contract Tests)
使用 Mock 仿真模式验证 S2SPipeline 在各个全双工生命周期事件下的状态流转与双向音频流转发。
"""
import pytest
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from features.device.voice.pipelines.base import BasePipeline
from features.device.voice.pipelines.s2s_pipeline import S2SPipeline


@pytest.fixture
def mock_conn():
    conn = MagicMock()
    conn.session_id = "test-session-1234"
    conn.device_id = "test-device-001"
    conn.websocket = AsyncMock()
    conn.websocket.closed = False
    conn.client_abort = False
    conn.client_is_speaking = False
    conn.need_bind = False
    conn.device_bind_pending = False
    conn.config = {
        "pipeline": {"mode": "s2s"},
        "s2s": {
            "provider": "openai",
            "openai": {
                "api_key": "sk-mock-key",
                "url": "wss://api.openai.com/v1/realtime",
                "voice": "alloy"
            }
        }
    }
    return conn


@pytest.mark.asyncio
async def test_s2s_pipeline_lifecycle_connect_and_close(mock_conn):
    """验证 S2S 管道连接与断开生命周期正常初始化与安全清理 (TASK-1310)"""
    pipeline = S2SPipeline(mock_conn, mock_conn.config)
    assert isinstance(pipeline, BasePipeline)
    assert pipeline.mode == "s2s"

    with patch.object(pipeline, "_connect_upstream", new_callable=AsyncMock) as mock_connect:
        await pipeline.on_connect(mock_conn)
        mock_connect.assert_called_once()

    # 模拟运行期填充部分状态与缓冲区
    pipeline._encoder = MagicMock()
    pipeline._is_connected = True
    pipeline._tts_started = True
    pipeline._pcm_output_buffer.extend(b"\x00\x01\x02\x03")
    pipeline._text_buffer = "hello"
    pipeline._full_response_text = "full response"

    with patch.object(pipeline, "_disconnect_upstream", new_callable=AsyncMock) as mock_disconnect:
        await pipeline.close()
        mock_disconnect.assert_called_once()
        # 验证所有资源与运行态内部状态均已归零
        assert pipeline._encoder is None
        assert pipeline._is_connected is False
        assert pipeline._tts_started is False
        assert len(pipeline._pcm_output_buffer) == 0
        assert pipeline._text_buffer == ""
        assert pipeline._full_response_text == ""


@pytest.mark.asyncio
async def test_s2s_pipeline_audio_forwarding_upstream(mock_conn):
    """验证收到客户端 PCM 音频帧时，管道能够将其排队转发给上游 S2S"""
    pipeline = S2SPipeline(mock_conn, mock_conn.config)
    pcm_frame = b"\x00\x01" * 480  # 60ms 16kHz 16-bit 单声道 PCM 帧

    with patch.object(pipeline, "send_audio_to_upstream", new_callable=AsyncMock) as mock_send_audio:
        await pipeline.on_audio_frame(mock_conn, pcm_frame)
        mock_send_audio.assert_called_once_with(pcm_frame)


@pytest.mark.asyncio
async def test_s2s_pipeline_downstream_audio_dispatch(mock_conn):
    """验证收到上游 S2S 返回的音频数据时，管道能封装为 Opus 并推回客户端 WebSocket"""
    pipeline = S2SPipeline(mock_conn, mock_conn.config)
    fake_opus_packet = b"\x48\x65\x6c\x6c\x6f"

    with patch.object(pipeline, "_extract_opus_frames_from_buffer", return_value=[fake_opus_packet]):
        await pipeline.dispatch_audio_to_client(b"\x00\x02" * 480)
        # 验证推回了二进制音频帧
        mock_conn.websocket.send.assert_called()
        last_call_arg = mock_conn.websocket.send.call_args[0][0]
        assert isinstance(last_call_arg, bytes)


@pytest.mark.asyncio
async def test_s2s_pipeline_barge_in_interruption(mock_conn):
    """验证客户端打断 (on_client_abort) 触发时，管道向上游发送取消事件并排空本地状态"""
    pipeline = S2SPipeline(mock_conn, mock_conn.config)
    mock_conn.client_is_speaking = True

    with patch.object(pipeline, "cancel_upstream_response", new_callable=AsyncMock) as mock_cancel:
        await pipeline.on_client_abort(mock_conn)
        mock_cancel.assert_called_once()
        assert mock_conn.client_is_speaking is False
