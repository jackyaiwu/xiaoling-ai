from __future__ import annotations

from typing import Any, Dict, List, Optional

from config.logger import get_logger
from core.db.base import BaseRepository

logger = get_logger(__name__)


class TraceRepository(BaseRepository):
    """统一 AI 调用链路指标与工具调用落库仓储 (ai_traces — 严禁落库 error_message)"""

    async def save_trace(
        self,
        trace_id: str,
        session_id: str,
        message_id: Optional[str] = None,
        vad_latency_ms: Optional[int] = None,
        asr_latency_ms: Optional[int] = None,
        llm_first_token_latency_ms: Optional[int] = None,
        tts_first_chunk_latency_ms: Optional[int] = None,
        total_latency_ms: Optional[int] = None,
        status: str = "completed",
        tool_calls: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        if status not in ("completed", "aborted", "failed"):
            status = "completed"
        sess_uuid = self.to_deterministic_uuid(session_id)
        msg_uuid = self.parse_optional_uuid(message_id)
        tools_payload = tool_calls if tool_calls is not None else []
        try:
            async with self.acquire(timeout=3.0) as conn:
                await conn.execute(
                    """
                    INSERT INTO ai_traces (
                        trace_id, session_id, message_id,
                        vad_latency_ms, asr_latency_ms,
                        llm_first_token_latency_ms, tts_first_chunk_latency_ms, total_latency_ms,
                        status, tool_calls
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                    ON CONFLICT (trace_id) DO UPDATE SET
                        message_id = COALESCE(EXCLUDED.message_id, ai_traces.message_id),
                        vad_latency_ms = COALESCE(EXCLUDED.vad_latency_ms, ai_traces.vad_latency_ms),
                        asr_latency_ms = COALESCE(EXCLUDED.asr_latency_ms, ai_traces.asr_latency_ms),
                        llm_first_token_latency_ms = COALESCE(EXCLUDED.llm_first_token_latency_ms, ai_traces.llm_first_token_latency_ms),
                        tts_first_chunk_latency_ms = COALESCE(EXCLUDED.tts_first_chunk_latency_ms, ai_traces.tts_first_chunk_latency_ms),
                        total_latency_ms = COALESCE(EXCLUDED.total_latency_ms, ai_traces.total_latency_ms),
                        status = CASE
                            WHEN ai_traces.status = 'aborted' OR EXCLUDED.status = 'aborted' THEN 'aborted'
                            WHEN ai_traces.status = 'failed' OR EXCLUDED.status = 'failed' THEN 'failed'
                            ELSE EXCLUDED.status
                        END,
                        tool_calls = CASE
                            WHEN jsonb_array_length(EXCLUDED.tool_calls::jsonb) > 0 THEN EXCLUDED.tool_calls
                            ELSE ai_traces.tool_calls
                        END
                    """,
                    trace_id,
                    sess_uuid,
                    msg_uuid,
                    vad_latency_ms,
                    asr_latency_ms,
                    llm_first_token_latency_ms,
                    tts_first_chunk_latency_ms,
                    total_latency_ms,
                    status,
                    tools_payload,
                    timeout=3.0,
                )
        except Exception as e:
            logger.warning(f"TraceRepository.save_trace 失败 ({trace_id}): {e}")
