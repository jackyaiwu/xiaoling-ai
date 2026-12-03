"""设备端MCP客户端支持模块"""

import asyncio
import json
from typing import TYPE_CHECKING

from config.logger import get_logger
from core.ai.tools.base.jsonrpc_mcp_client import (
    parse_mcp_tool_arguments,
    unwrap_mcp_call_result,
)
from core.security.hmac_auth import AuthManager
from core.utils.util import get_vision_url
from .mcp_client import MCPClient

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler

logger = get_logger(__name__)

MAX_DEVICE_MCP_TOOL_PAGES = 10
MAX_DEVICE_MCP_TOOLS = 64


async def send_mcp_message(conn: "ConnectionHandler", payload: dict):
    """Helper to send MCP messages, encapsulating common logic."""
    if not conn.features.get("mcp"):
        logger.warning("客户端不支持MCP，无法发送MCP消息")
        return

    message = json.dumps({"type": "mcp", "payload": payload})

    try:
        await conn.websocket.send(message)
        logger.debug(f"成功发送MCP消息: {message}")
    except Exception as e:
        logger.error(f"发送MCP消息失败: {e}")


async def handle_mcp_message(
    conn: "ConnectionHandler", mcp_client: MCPClient, payload: dict
):
    """处理MCP消息,包括初始化、工具列表和工具调用响应等"""
    logger.debug(f"处理MCP消息: {str(payload)[:100]}")

    if not isinstance(payload, dict):
        logger.error("MCP消息缺少payload字段或格式错误")
        return

    # Handle result
    if "result" in payload:
        result = payload["result"]
        msg_id = int(payload.get("id", 0))

        # Check for tool call response first
        if msg_id in mcp_client.call_results:
            logger.debug(
                f"收到工具调用响应，ID: {msg_id}, 结果: {result}"
            )
            await mcp_client.resolve_call_result(msg_id, result)
            return

        if msg_id == 1:  # mcpInitializeID
            logger.debug("收到MCP初始化响应")
            server_info = result.get("serverInfo")
            if isinstance(server_info, dict):
                name = server_info.get("name")
                version = server_info.get("version")
                logger.debug(
                    f"客户端MCP服务器信息: name={name}, version={version}"
                )

            await asyncio.sleep(1)
            logger.debug("初始化完成，开始请求MCP工具列表")
            await send_mcp_tools_list_request(conn)

            return

        elif msg_id == 2:  # mcpToolsListID
            logger.debug("收到MCP工具列表响应")
            if isinstance(result, dict) and "tools" in result:
                tools_data = result["tools"]
                if not isinstance(tools_data, list):
                    logger.error("工具列表格式错误")
                    return

                logger.info(
                    f"客户端设备支持的工具数量: {len(tools_data)}"
                )

                for i, tool in enumerate(tools_data):
                    if len(mcp_client.tools) >= MAX_DEVICE_MCP_TOOLS:
                        logger.warning(
                            f"客户端 MCP 工具数量已达安全上限 ({MAX_DEVICE_MCP_TOOLS})，截断后续注册"
                        )
                        break
                    if not isinstance(tool, dict):
                        continue

                    name = tool.get("name", "")
                    description = tool.get("description", "")
                    input_schema = {"type": "object", "properties": {}, "required": []}

                    if "inputSchema" in tool and isinstance(tool["inputSchema"], dict):
                        schema = tool["inputSchema"]
                        input_schema["type"] = schema.get("type", "object")
                        input_schema["properties"] = schema.get("properties", {})
                        input_schema["required"] = [
                            s for s in schema.get("required", []) if isinstance(s, str)
                        ]

                    new_tool = {
                        "name": name,
                        "description": description,
                        "inputSchema": input_schema,
                    }
                    await mcp_client.add_tool(new_tool)
                    logger.debug(f"客户端工具 #{i+1}: {name}")

                # 替换所有工具描述中的工具名称
                for tool_data in mcp_client.tools.values():
                    if "description" in tool_data:
                        description = tool_data["description"]
                        # 遍历所有工具名称进行替换
                        for (
                            sanitized_name,
                            original_name,
                        ) in mcp_client.name_mapping.items():
                            description = description.replace(
                                original_name, sanitized_name
                            )
                        tool_data["description"] = description

                next_cursor = result.get("nextCursor", "")
                pages_fetched = int(getattr(mcp_client, "_list_pages_fetched", 0)) + 1
                mcp_client._list_pages_fetched = pages_fetched
                if (
                    next_cursor
                    and pages_fetched < MAX_DEVICE_MCP_TOOL_PAGES
                    and len(mcp_client.tools) < MAX_DEVICE_MCP_TOOLS
                ):
                    logger.debug(
                        f"有更多工具 (page={pages_fetched}/{MAX_DEVICE_MCP_TOOL_PAGES})，nextCursor: {next_cursor}"
                    )
                    await send_mcp_tools_list_continue_request(conn, str(next_cursor)[:256])
                else:
                    if next_cursor and pages_fetched >= MAX_DEVICE_MCP_TOOL_PAGES:
                        logger.warning(
                            f"设备 MCP tools/list 分页轮数超过安全上限 ({MAX_DEVICE_MCP_TOOL_PAGES})，停止继续拉取"
                        )
                    await mcp_client.set_ready(True)
                    logger.debug("所有工具已获取，MCP客户端准备就绪")

                    # 刷新工具缓存，确保MCP工具被包含在函数列表中
                    if hasattr(conn, "func_handler") and conn.func_handler:
                        conn.func_handler.tool_manager.refresh_tools()
                        conn.func_handler.current_support_functions()
            return

    # Handle method calls (requests from the client)
    elif "method" in payload:
        method = payload["method"]
        logger.info(f"收到MCP客户端请求: {method}")

    elif "error" in payload:
        error_data = payload["error"]
        error_msg = error_data.get("message", "未知错误")
        logger.error(f"收到MCP错误响应: {error_msg}")

        msg_id = int(payload.get("id", 0))
        if msg_id in mcp_client.call_results:
            await mcp_client.reject_call_result(
                msg_id, Exception(f"MCP错误: {error_msg}")
            )


async def send_mcp_initialize_message(conn: "ConnectionHandler"):
    """发送MCP初始化消息（仅限已绑定准入设备，防止未绑定设备获取 30 天视觉凭证 - SEC-25）"""
    if getattr(conn, "need_bind", False):
        logger.warning("拒绝向未绑定设备下发 MCP initialize 与 vision.token")
        return

    vision_url = get_vision_url(conn.config)

    # 使用独立的硬件 HMAC 密钥生成视觉抓拍设备 Token (SEC-03)
    server_cfg = conn.config.get("server", {})
    dev_secret = server_cfg.get("device_auth_key") or server_cfg.get("auth_key", "")
    auth = AuthManager(dev_secret)
    token = auth.generate_device_token(conn.headers.get("device-id", ""))

    vision = {
        "url": vision_url,
        "token": token,
    }

    payload = {
        "jsonrpc": "2.0",
        "id": 1,  # mcpInitializeID
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {
                "roots": {"listChanged": True},
                "sampling": {},
                "vision": vision,
            },
            "clientInfo": {
                "name": "XiaolingClient",
                "version": "1.0.0",
            },
        },
    }
    logger.debug("发送MCP初始化消息")
    await send_mcp_message(conn, payload)


async def send_mcp_tools_list_request(conn: "ConnectionHandler"):
    """发送MCP工具列表请求"""
    payload = {
        "jsonrpc": "2.0",
        "id": 2,  # mcpToolsListID
        "method": "tools/list",
    }
    logger.debug("发送MCP工具列表请求")
    await send_mcp_message(conn, payload)


async def send_mcp_tools_list_continue_request(conn: "ConnectionHandler", cursor: str):
    """发送带有cursor的MCP工具列表请求"""
    payload = {
        "jsonrpc": "2.0",
        "id": 2,  # mcpToolsListID (same ID for continuation)
        "method": "tools/list",
        "params": {"cursor": cursor},
    }
    logger.info(f"发送带cursor的MCP工具列表请求: {cursor}")
    await send_mcp_message(conn, payload)


async def call_mcp_tool(
    conn: "ConnectionHandler",
    mcp_client: MCPClient,
    tool_name: str,
    args: str = "{}",
    timeout: int = 30,
):
    """
    调用指定的工具，并等待响应
    """
    if not await mcp_client.is_ready():
        raise RuntimeError("MCP客户端尚未准备就绪")

    if not mcp_client.has_tool(tool_name):
        raise ValueError(f"工具 {tool_name} 不存在")

    tool_call_id = await mcp_client.get_next_id()
    result_future = asyncio.Future()
    await mcp_client.register_call_result_future(tool_call_id, result_future)

    try:
        arguments = parse_mcp_tool_arguments(args)
    except ValueError as e:
        logger.error(f"参数JSON解析失败: {e}, 原始参数: {args}")
        raise

    actual_name = mcp_client.name_mapping.get(tool_name, tool_name)
    payload = {
        "jsonrpc": "2.0",
        "id": tool_call_id,
        "method": "tools/call",
        "params": {"name": actual_name, "arguments": arguments},
    }

    logger.info(f"发送客户端mcp工具调用请求: {actual_name}，参数: {args}")
    await send_mcp_message(conn, payload)

    try:
        raw_result = await asyncio.wait_for(result_future, timeout=timeout)
        logger.info(
            f"客户端mcp工具调用 {actual_name} 成功，原始结果: {raw_result}"
        )
        return unwrap_mcp_call_result(raw_result)
    except asyncio.TimeoutError:
        await mcp_client.cleanup_call_result(tool_call_id)
        raise TimeoutError("工具调用请求超时")
    except Exception:
        await mcp_client.cleanup_call_result(tool_call_id)
        raise
