"""工具系统的类型定义"""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Optional


class ToolType(Enum):
    """工具执行器类型枚举"""

    FUNCTION = "function"  # 服务端内置 Python 函数 (@register_function)
    SERVER_MCP = "server_mcp"  # 服务端 MCP 工具 (ai_mcp)
    DEVICE_MCP = "device_mcp"  # 设备端硬件自上报 MCP 工具


@dataclass
class ToolDefinition:
    """工具定义"""

    name: str  # 工具名称
    description: Dict[str, Any]  # 工具描述（OpenAI 函数调用格式）
    tool_type: ToolType  # 工具类型
    parameters: Optional[Dict[str, Any]] = None  # 额外参数
