from __future__ import annotations

"""JSON-RPC 2.0 MCP 客户端公共基类与工具参数/响应解析辅助工具"""

import asyncio
from concurrent.futures import Future
import json
import re
from typing import Any, Dict, List

from core.utils.util import sanitize_tool_name


class BaseJSONRPCMCPClient:
    """基于 JSON-RPC 2.0 异步消息通道（设备端 MCP / 远端 MCP 接入点）的通用工具注册与 Future 调度基类"""

    def __init__(self) -> None:
        self.tools: Dict[str, Dict[str, Any]] = {}
        self.name_mapping: Dict[str, str] = {}
        self.ready: bool = False
        self.call_results: Dict[int, Future] = {}
        self.next_id: int = 1
        self.lock = asyncio.Lock()
        self._cached_available_tools: List[Dict[str, Any]] | None = None

    def has_tool(self, name: str) -> bool:
        return name in self.tools

    def get_available_tools(self) -> List[Dict[str, Any]]:
        if self._cached_available_tools is not None:
            return self._cached_available_tools

        result: List[Dict[str, Any]] = []
        for tool_name, tool_data in self.tools.items():
            input_schema = tool_data.get("inputSchema") or {}
            function_def = {
                "name": tool_name,
                "description": tool_data["description"],
                "parameters": {
                    "type": input_schema.get("type", "object"),
                    "properties": input_schema.get("properties", {}),
                    "required": input_schema.get("required", []),
                },
            }
            result.append({"type": "function", "function": function_def})

        self._cached_available_tools = result
        return result

    async def is_ready(self) -> bool:
        async with self.lock:
            return self.ready

    async def set_ready(self, status: bool) -> None:
        async with self.lock:
            self.ready = status

    async def add_tool(self, tool_data: dict) -> None:
        async with self.lock:
            sanitized_name = sanitize_tool_name(tool_data["name"])
            self.tools[sanitized_name] = tool_data
            self.name_mapping[sanitized_name] = tool_data["name"]
            self._cached_available_tools = None

    async def get_next_id(self) -> int:
        async with self.lock:
            current_id = self.next_id
            self.next_id += 1
            return current_id

    async def register_call_result_future(self, call_id: int, future: Future) -> None:
        async with self.lock:
            self.call_results[call_id] = future

    async def resolve_call_result(self, call_id: int, result: Any) -> None:
        async with self.lock:
            if call_id in self.call_results:
                future = self.call_results.pop(call_id)
                if not future.done():
                    future.set_result(result)

    async def reject_call_result(self, call_id: int, exception: Exception) -> None:
        async with self.lock:
            if call_id in self.call_results:
                future = self.call_results.pop(call_id)
                if not future.done():
                    future.set_exception(exception)

    async def cleanup_call_result(self, call_id: int) -> None:
        async with self.lock:
            self.call_results.pop(call_id, None)


def parse_mcp_tool_arguments(args: Any) -> Dict[str, Any]:
    """将 LLM 生成的工具调用参数（JSON 字符串或字典）解析并修复为标准 dict"""
    if isinstance(args, dict):
        return args
    if not isinstance(args, str):
        raise ValueError(f"参数类型错误，期望字符串或字典，实际类型: {type(args)}")
    if not args.strip():
        return {}

    try:
        arguments = json.loads(args)
    except json.JSONDecodeError as err:
        json_objects = re.findall(r"\{[^{}]*\}", args)
        if len(json_objects) > 1:
            merged_dict: Dict[str, Any] = {}
            for json_str in json_objects:
                try:
                    obj = json.loads(json_str)
                    if isinstance(obj, dict):
                        merged_dict.update(obj)
                except json.JSONDecodeError:
                    continue
            if merged_dict:
                return merged_dict
            raise ValueError(f"无法解析任何有效的JSON对象: {args}") from err
        raise ValueError(f"参数JSON解析失败: {args}") from err

    if not isinstance(arguments, dict):
        raise ValueError(f"参数必须是字典类型，实际类型: {type(arguments)}")
    return arguments


def unwrap_mcp_call_result(raw_result: Any) -> str:
    """解包 JSON-RPC tools/call 返回结构并提取文本结果"""
    if isinstance(raw_result, dict):
        if raw_result.get("isError") is True:
            error_msg = raw_result.get("error", "工具调用返回错误，但未提供具体错误信息")
            raise RuntimeError(f"工具调用错误: {error_msg}")

        content = raw_result.get("content")
        if isinstance(content, list) and len(content) > 0:
            if isinstance(content[0], dict) and "text" in content[0]:
                return content[0]["text"]
    return str(raw_result)
