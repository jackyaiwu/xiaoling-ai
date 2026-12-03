"""统一工具处理器（Core AI Tools：服务端内置函数 + 服务端 MCP + 设备端 MCP）"""

import json
from typing import Any, Awaitable, Callable, Dict, List, Optional

from config.logger import get_logger
from core.ai.tools.base import ToolExecutor, ToolType
from core.ai.tools.functions import FunctionExecutor, auto_import_functions
from core.ai.tools.register import Action, ActionResponse
from core.ai.tools.server_mcp import ServerMCPExecutor
from core.ai.tools.unified_tool_manager import ToolManager

logger = get_logger(__name__)


class UnifiedToolHandler:
    """统一工具处理器（内置 Python 函数 + 服务端 MCP + 设备端 MCP 执行器）"""

    def __init__(
        self,
        conn: Any,
        extra_executors: Optional[Dict[ToolType, ToolExecutor]] = None,
        display_callback: Optional[Callable[[Any, str], Awaitable[None]]] = None,
    ):
        self.conn = conn
        self.config = conn.config
        self._display_callback = display_callback

        self.tool_manager = ToolManager(conn)

        self.function_executor = FunctionExecutor(conn)
        self.server_mcp_executor = ServerMCPExecutor(conn)

        self.tool_manager.register_executor(
            ToolType.FUNCTION, self.function_executor
        )
        self.tool_manager.register_executor(
            ToolType.SERVER_MCP, self.server_mcp_executor
        )

        self.device_mcp_executor: Optional[ToolExecutor] = None
        if extra_executors:
            for tool_type, executor in extra_executors.items():
                self.tool_manager.register_executor(tool_type, executor)
                if tool_type == ToolType.DEVICE_MCP:
                    self.device_mcp_executor = executor

        self.finish_init = False

    async def _initialize(self):
        try:
            auto_import_functions()
            await self.server_mcp_executor.initialize()

            self.finish_init = True
            self.current_support_functions()
        except Exception as e:
            logger.error(f"统一工具处理器初始化失败: {e}")

    def get_functions(self) -> List[Dict[str, Any]]:
        return self.tool_manager.get_function_descriptions()

    def current_support_functions(self) -> List[str]:
        func_names = self.tool_manager.get_supported_tool_names()
        logger.info(f"当前支持的函数列表: {func_names}")
        return func_names

    def has_tool(self, tool_name: str) -> bool:
        return self.tool_manager.has_tool(tool_name)

    async def handle_llm_function_call(
        self, conn: Any, function_call_data: Dict[str, Any]
    ) -> Optional[ActionResponse]:
        try:
            function_name = function_call_data["name"]
            arguments = function_call_data.get("arguments", {})
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments) if arguments else {}
                except json.JSONDecodeError:
                    return ActionResponse(
                        action=Action.ERROR,
                        response="无法解析函数参数",
                    )

            if self._display_callback is not None:
                try:
                    await self._display_callback(self.conn, f"% {function_name}")
                except Exception:
                    pass

            return await self.tool_manager.execute_tool(function_name, arguments)
        except Exception as e:
            logger.error(f"处理function call错误: {e}")
            return ActionResponse(action=Action.ERROR, response=str(e))

    async def cleanup(self):
        try:
            await self.server_mcp_executor.cleanup()
        except Exception as e:
            logger.error(f"工具处理器清理失败: {e}")
