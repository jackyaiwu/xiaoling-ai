import json
import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler
from features.device.voice.device_mcp import MCPClient, send_mcp_initialize_message
from config.logger import get_logger

logger = get_logger(__name__)


async def handleHelloMessage(conn: "ConnectionHandler", msg_json):
    """处理hello消息"""
    logger.info(
        f"[HANDSHAKE] [RECV_HELLO] 收到客户端握手请求: {json.dumps(msg_json, ensure_ascii=False)}"
    )
    audio_params = msg_json.get("audio_params")
    if audio_params:
        format = audio_params.get("format")
        logger.debug(f"客户端音频格式: {format}")
        conn.audio_format = format
        conn.welcome_msg["audio_params"] = audio_params
    features = msg_json.get("features")
    if features:
        logger.debug(f"客户端特性: {features}")
        conn.features = features
        if features.get("mcp"):
            logger.debug("客户端支持MCP")
            conn.mcp_client = MCPClient()
        if features.get("aec"):
            logger.debug("客户端启用了服务端AEC")
            conn.client_aec = True

    resp_str = json.dumps(conn.welcome_msg, ensure_ascii=False)
    await conn.websocket.send(resp_str)
    logger.info(
        f"[HANDSHAKE] [SEND_HELLO] 发送服务端握手响应: {resp_str}"
    )

    # 未绑定设备严禁提前下发含 30 天 vision.token 的 MCP initialize 报文 (SEC-25)；待绑定解锁后再补发
    if features and features.get("mcp"):
        if getattr(conn, "need_bind", False):
            conn._pending_mcp_init = True
            logger.info("设备当前处于待配对绑定状态，延后下发 MCP initialize 与视觉凭证")
        else:
            conn._mcp_init_sent = True
            asyncio.create_task(send_mcp_initialize_message(conn))
