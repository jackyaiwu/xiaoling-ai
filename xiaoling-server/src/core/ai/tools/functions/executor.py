"""服务端内置 Python 函数执行器 (ToolType.FUNCTION)"""

import asyncio
import copy
from typing import Any, Dict

from ..base import ToolDefinition, ToolExecutor, ToolType
from core.ai.tools.register import (
    Action,
    ActionResponse,
    all_function_registry,
    module_func_map,
)


class FunctionExecutor(ToolExecutor):
    """服务端内置 Python 函数执行器（对所有智能体默认加载必装系统控制函数）"""

    def __init__(self, conn: Any):
        self.conn = conn
        self.config = conn.config

    async def execute(
        self, conn: Any, tool_name: str, arguments: Dict[str, Any]
    ) -> ActionResponse:
        func_item = all_function_registry.get(tool_name)
        if not func_item:
            return ActionResponse(
                action=Action.NOTFOUND, response=f"内置函数 {tool_name} 不存在"
            )

        try:
            if hasattr(func_item, "type") and func_item.type is not None:
                func_type = func_item.type
                if func_type.code in (3, 4, 5):  # CHANGE_SYS_PROMPT, SYSTEM_CTL, IOT_CTL
                    result = func_item.func(conn, **arguments)
                else:
                    result = func_item.func(**arguments)
            else:
                result = func_item.func(**arguments)

            if asyncio.iscoroutine(result):
                result = await result

            return result
        except Exception as e:
            return ActionResponse(
                action=Action.ERROR,
                response=str(e),
            )

    def _expand_function_names(self, config_functions: Any) -> list[str]:
        """将模块级别名称展开为具体注册的 @register_function 函数名"""
        if not isinstance(config_functions, list):
            try:
                config_functions = list(config_functions)
            except TypeError:
                return []

        expanded: list[str] = []
        for name in config_functions:
            if name in module_func_map:
                expanded.extend(module_func_map[name])
            else:
                expanded.append(name)
        return expanded

    def _get_function_description_override(self, func_name: str) -> str:
        """读取会话级函数描述覆盖配置（如有）"""
        overrides = self.config.get("functions", {})
        if not isinstance(overrides, dict):
            return ""
        if func_name in overrides and isinstance(overrides[func_name], dict):
            return str(overrides[func_name].get("description") or "")
        for module_name, func_names in module_func_map.items():
            if (
                func_name in func_names
                and module_name in overrides
                and isinstance(overrides[module_name], dict)
            ):
                return str(overrides[module_name].get("description") or "")
        return ""

    def get_tools(self) -> Dict[str, ToolDefinition]:
        """获取当前会话生效的全部内置 Python 函数定义"""
        tools: Dict[str, ToolDefinition] = {}

        necessary_functions = ["handle_exit_intent"]
        config_functions = self._expand_function_names(
            self.config.get("tools", {}).get("functions", [])
        )
        agent_tools = (
            self.conn.session.agent.tools if hasattr(self.conn, "session") else []
        )
        agent_functions = [
            t["tool_name"]
            for t in agent_tools
            if t.get("tool_type") == "function" and t.get("is_enabled", True)
        ]

        all_required_functions = list(
            dict.fromkeys(necessary_functions + config_functions + agent_functions)
        )

        for func_name in all_required_functions:
            func_item = all_function_registry.get(func_name)
            if not func_item:
                continue
            # 深拷贝全局函数描述字典后再局部覆盖，防止并发会话互相篡改全局注册表 (SEC-26)
            desc_copy = copy.deepcopy(func_item.description)
            custom_desc = self._get_function_description_override(func_name)
            if custom_desc and isinstance(desc_copy.get("function"), dict):
                desc_copy["function"]["description"] = custom_desc

            tools[func_name] = ToolDefinition(
                name=func_name,
                description=desc_copy,
                tool_type=ToolType.FUNCTION,
            )

        return tools

    def has_tool(self, tool_name: str) -> bool:
        return tool_name in all_function_registry
