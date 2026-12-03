"""
文本控制报文分发器 (Text Message Dispatcher)
负责集中处理客户端发送的 JSON 控制消息（hello / abort / listen / ping / mcp / server）
统一收敛路由链路，告别多层抽象类与转发包装。
"""
import json
import time
import asyncio
from typing import Dict, Any, TYPE_CHECKING
from config.logger import get_logger

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler

from features.device.voice.handlers.helloHandle import handleHelloMessage
from features.device.voice.handlers.abortHandle import handleAbortMessage
from features.device.voice.handlers.wakeup_handle import play_wakeup_response
from features.device.voice.device_mcp import handle_mcp_message
from core.ai.providers.asr.dto.dto import InterfaceType
from features.device.voice.handlers.receiveAudioHandle import startToChat
from features.device.voice.handlers.sendAudioHandle import send_tts_message
from core.utils.util import remove_punctuation_and_length

logger = get_logger(__name__)

MAX_DETECT_TEXT_CHARS = 512  # 单次文本直通/唤醒报文最大字符长度限制 (SEC-26)


async def handle_listen_message(conn: "ConnectionHandler", msg_json: Dict[str, Any]) -> None:
    """处理 LISTEN 客户端拾音状态消息"""
    if "mode" in msg_json:
        conn.client_listen_mode = msg_json["mode"]
        logger.debug(f"客户端拾音模式: {conn.client_listen_mode}")

    state = msg_json.get("state")
    if state == "start":
        conn.reset_audio_states()
    elif state == "stop":
        if conn.asr is None:
            return
        conn.client_voice_stop = True
        if conn.asr.interface_type == InterfaceType.STREAM:
            asyncio.create_task(conn.asr._send_stop_request())
        else:
            if len(conn.asr_audio) > 0:
                asr_audio_task = conn.asr_audio.copy()
                conn.reset_audio_states()
                if len(asr_audio_task) > 0:
                    await conn.asr.handle_voice_stop(conn, asr_audio_task)
    elif state == "detect":
        conn.client_have_voice = False
        conn.reset_audio_states()
        conn.last_activity_time = time.time() * 1000
        raw_text = msg_json.get("text", "")
        original_text = str(raw_text if raw_text is not None else "")[:MAX_DETECT_TEXT_CHARS]
        trace_id = conn.new_trace_id()
        logger.info(
            f"[{trace_id}] [RECV_USER_TEXT] 收到客户端 listen detect 报文: {json.dumps(msg_json, ensure_ascii=False)}"
        )
        _, filtered_text = remove_punctuation_and_length(original_text)

        wakeup_words = conn.session.agent.wakeup_words
        enable_greeting = conn.session.agent.enable_greeting

        # 简单直接的判定规则：文本为空或只要包含任一唤醒词（即使附带其他内容），均判定为唤醒事件
        is_wakeup_hit = (not filtered_text) or any(
            w and (w in filtered_text or w in original_text) for w in wakeup_words
        )

        if is_wakeup_hit and not enable_greeting:
            # 命中唤醒词但禁用了问候语：静默待命，不回复问候
            await send_tts_message(conn, "stop", None)
            conn.client_is_speaking = False
        elif is_wakeup_hit:
            # 命中唤醒词：快速播放预置问候语音（支持磁盘缓存/即时生成，绝不下发 STT 字幕，绝不触发 LLM 对话）
            conn.just_woken_up = True
            await play_wakeup_response(conn)
        else:
            # detect 报文中完全不包含任何唤醒词，才交由全链路对话处理
            conn.just_woken_up = True
            await startToChat(conn, original_text)


async def _handle_abort_dispatch(conn: "ConnectionHandler", msg_json: Dict[str, Any]) -> None:
    await handleAbortMessage(conn)


async def _handle_mcp_dispatch(conn: "ConnectionHandler", msg_json: Dict[str, Any]) -> None:
    """处理前端 MCP 协议控制报文"""
    payload = msg_json.get("payload")
    if isinstance(payload, dict):
        mcp_client = getattr(conn, "mcp_client", None)
        if mcp_client:
            await handle_mcp_message(conn, mcp_client, payload)
        else:
            logger.warning("收到 MCP 控制报文但当前连接未初始化 mcp_client")
    else:
        logger.error("MCP 控制报文缺少 payload 字段或格式错误")


# 集中式文本消息调度表
MESSAGE_HANDLERS = {
    "hello": handleHelloMessage,
    "abort": _handle_abort_dispatch,
    "listen": handle_listen_message,
    "mcp": _handle_mcp_dispatch,
}


async def handleTextMessage(conn: "ConnectionHandler", message: Any) -> None:
    """处理前端文本控制消息入口（兼容原始 JSON 字符串与已解析 dict）"""
    try:
        msg_json = message if isinstance(message, dict) else json.loads(message)
        if isinstance(msg_json, dict):
            msg_type = msg_json.get("type")
            trace_id = getattr(conn, "trace_id", "no-trace")
            logger.info(f"[{trace_id}] [RECV_MSG] 收到前端 {msg_type} 控制报文: {message}")

            handler = MESSAGE_HANDLERS.get(msg_type)
            if handler:
                await handler(conn, msg_json)
            else:
                logger.warning(f"收到未知类型控制消息，已忽略: type={msg_type}")
    except (json.JSONDecodeError, TypeError):
        logger.warning("解析到非 JSON 控制消息，已忽略（禁止原样反射回显）")
