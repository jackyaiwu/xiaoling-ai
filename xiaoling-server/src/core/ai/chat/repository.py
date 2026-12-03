from __future__ import annotations

from typing import Optional

from config.logger import get_logger
from core.db.base import BaseRepository

logger = get_logger(__name__)


class ChatRepository(BaseRepository):
    """硬件语音交互 AI 会话与消息仓储 (ai_chat_sessions, ai_chat_messages)"""

    async def create_session(
        self,
        session_id: str,
        device_id: str,
        agent_id: Optional[str] = None,
        title: Optional[str] = None,
    ) -> str:
        if not device_id or not str(device_id).strip():
            raise ValueError("创建硬件对话会话必须提供有效的 device_id")
        sess_uuid = self.to_deterministic_uuid(session_id)
        agent_uuid = self.parse_optional_uuid(agent_id)
        try:
            async with self.acquire(timeout=3.0) as conn:
                await conn.execute(
                    """
                    INSERT INTO ai_chat_sessions (
                        session_id, device_id, agent_id,
                        title, status, last_message_at, created_at
                    )
                    VALUES (
                        $1, $2,
                        (SELECT id FROM ai_agents WHERE id = $3::uuid),
                        $4, 'active', NOW(), NOW()
                    )
                    ON CONFLICT (session_id) DO UPDATE SET
                        agent_id = COALESCE(EXCLUDED.agent_id, ai_chat_sessions.agent_id),
                        title = COALESCE(EXCLUDED.title, ai_chat_sessions.title),
                        last_message_at = NOW()
                    """,
                    sess_uuid,
                    device_id.strip(),
                    agent_uuid,
                    title,
                    timeout=3.0,
                )
        except Exception as e:
            logger.warning(f"ChatRepository.create_session 失败 ({session_id}): {e}")
        return str(sess_uuid)

    async def finish_session(
        self,
        session_id: str,
        close_reason: str = "closed",
    ) -> None:
        sess_uuid = self.to_deterministic_uuid(session_id)
        try:
            async with self.acquire(timeout=3.0) as conn:
                await conn.execute(
                    """
                    UPDATE ai_chat_sessions
                    SET status = 'closed',
                        ended_at = NOW(),
                        close_reason = $1
                    WHERE session_id = $2
                    """,
                    close_reason,
                    sess_uuid,
                    timeout=3.0,
                )
        except Exception as e:
            logger.warning(f"ChatRepository.finish_session 失败 ({session_id}): {e}")

    async def save_message(
        self,
        session_id: str,
        role: str,
        content: str,
        model_provider_id: Optional[str] = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> Optional[str]:
        sess_uuid = self.to_deterministic_uuid(session_id)
        prov_uuid = self.parse_optional_uuid(model_provider_id)
        try:
            async with self.acquire(timeout=3.0) as conn:
                msg_id = await conn.fetchval(
                    """
                    WITH inserted AS (
                        INSERT INTO ai_chat_messages (
                            session_id, role, content, model_provider_id,
                            input_tokens, output_tokens
                        )
                        VALUES (
                            $1, $2, $3,
                            (SELECT id FROM ai_model_providers WHERE id = $4::uuid),
                            $5, $6
                        )
                        RETURNING id
                    ),
                    updated_sess AS (
                        UPDATE ai_chat_sessions
                        SET last_message_at = NOW(),
                            title = CASE
                                WHEN (title IS NULL OR title = '') AND $2 = 'user' THEN LEFT($3, 64)
                                ELSE title
                            END
                        WHERE session_id = $1
                    )
                    SELECT id FROM inserted;
                    """,
                    sess_uuid,
                    role,
                    content,
                    prov_uuid,
                    max(0, int(input_tokens or 0)),
                    max(0, int(output_tokens or 0)),
                    timeout=3.0,
                )
                return str(msg_id) if msg_id is not None else None
        except Exception as e:
            logger.warning(f"ChatRepository.save_message 失败 ({session_id}): {e}")
            return None
