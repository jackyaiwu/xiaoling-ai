import asyncio
import json
import time
from typing import TYPE_CHECKING

from config.logger import get_logger

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler

logger = get_logger(__name__)


async def handleAbortMessage(conn: "ConnectionHandler"):
    trace_id = getattr(conn, "trace_id", "no-trace")
    logger.info(f"[{trace_id}] [PROCESS_ABORT] 收到客户端打断指令，清空队列并停止TTS推流")
    conn.close_after_chat = False
    conn.client_abort = True
    if hasattr(conn, "session") and hasattr(conn.session, "turn_metrics"):
        conn.session.turn_metrics.is_aborted = True

    conn.clear_queues()
    abort_stop_payload = {"type": "tts", "state": "stop", "session_id": conn.session_id}
    abort_stop_str = json.dumps(abort_stop_payload, ensure_ascii=False)
    await conn.websocket.send(abort_stop_str)
    conn.clear_speak_status()
    logger.info(f"[{trace_id}] [SEND_ABORT_STOP] 已发送打断终止信号给前端: {abort_stop_str}")

    start_time = getattr(conn, "trace_start_time", None)
    duration_ms = int((time.time() - start_time) * 1000) if isinstance(start_time, (int, float)) else None
    metrics = getattr(conn.session, "turn_metrics", None) if hasattr(conn, "session") else None
    e2e_ms = (
        metrics.total_latency_ms
        if (metrics is not None and isinstance(getattr(metrics, "total_latency_ms", None), int))
        else duration_ms
    )
    raw_msg_id = getattr(metrics, "message_id", None) if metrics else None
    msg_id = (
        str(raw_msg_id)
        if (isinstance(raw_msg_id, (str, int)) and not isinstance(raw_msg_id, bool) and str(raw_msg_id).strip())
        else None
    )
    trace_repo = getattr(conn, "trace_repo", None)
    if (
        trace_repo is not None
        and trace_id
        and trace_id != "no-trace"
        and getattr(conn, "session_id", None)
    ):
        try:
            if metrics is not None:
                metrics.trace_saved = True
            asyncio.create_task(
                trace_repo.save_trace(
                    trace_id=trace_id,
                    session_id=conn.session_id,
                    message_id=msg_id,
                    vad_latency_ms=metrics.vad_latency_ms if metrics else None,
                    asr_latency_ms=metrics.asr_latency_ms if metrics else None,
                    llm_first_token_latency_ms=metrics.llm_first_token_latency_ms if metrics else None,
                    tts_first_chunk_latency_ms=metrics.tts_first_chunk_latency_ms if metrics else None,
                    total_latency_ms=e2e_ms,
                    status="aborted",
                    tool_calls=list(metrics.tool_calls) if metrics else [],
                )
            )
        except Exception as e:
            logger.debug(f"保存打断 trace 异常: {e}")
