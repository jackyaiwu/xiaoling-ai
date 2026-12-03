"""设备端MCP客户端定义"""

from core.ai.tools.base.jsonrpc_mcp_client import BaseJSONRPCMCPClient


class MCPClient(BaseJSONRPCMCPClient):
    """设备端MCP客户端，用于管理MCP状态和工具"""
