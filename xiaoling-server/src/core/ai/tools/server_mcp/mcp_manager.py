"""服务端MCP管理器（支持进程级按 Agent + 配置摘要池化复用连接 - NEW-05）"""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any, Dict, List, Optional, Tuple

from mcp.types import LoggingMessageNotificationParams

from config.logger import get_logger
from .mcp_client import ServerMCPClient

logger = get_logger(__name__)


def _compute_config_digest(srv_config: Dict[str, Any]) -> str:
    serialized = json.dumps(srv_config, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]


async def _shared_logging_callback(params: LoggingMessageNotificationParams) -> None:
    logger.info(f"[MCP Server Log - {params.level.upper()}] {params.data}")


class _SharedServerMCPPool:
    """应用进程级 MCP 客户端连接池：按 (agent_scope, server_name, config_digest) 共享长连接，避免每台硬件握手风暴"""

    def __init__(self) -> None:
        self._clients: Dict[Tuple[str, str, str], ServerMCPClient] = {}
        self._key_locks: Dict[Tuple[str, str], asyncio.Lock] = {}
        self._global_lock = asyncio.Lock()

    async def _get_slot_lock(self, agent_scope: str, server_name: str) -> asyncio.Lock:
        slot = (agent_scope, server_name)
        async with self._global_lock:
            lock = self._key_locks.get(slot)
            if lock is None:
                lock = asyncio.Lock()
                self._key_locks[slot] = lock
            return lock

    async def acquire_client(
        self, agent_scope: str, server_name: str, srv_config: Dict[str, Any]
    ) -> ServerMCPClient:
        digest = _compute_config_digest(srv_config)
        full_key = (agent_scope, server_name, digest)

        existing = self._clients.get(full_key)
        if existing is not None and existing.is_healthy:
            return existing

        slot_lock = await self._get_slot_lock(agent_scope, server_name)
        async with slot_lock:
            existing = self._clients.get(full_key)
            if existing is not None and existing.is_healthy:
                return existing

            # 清理同 (agent_scope, server_name) 下因配置变更遗留的旧版本或已失活实例
            stale_keys = [
                k
                for k in list(self._clients.keys())
                if k[0] == agent_scope and k[1] == server_name
            ]
            for sk in stale_keys:
                old_cli = self._clients.pop(sk, None)
                if old_cli is not None:
                    try:
                        await old_cli.cleanup()
                    except Exception:
                        pass

            logger.info(
                f"[MCPPool] 建立共享服务端 MCP 连接: agent={agent_scope}, server={server_name}"
            )
            client = ServerMCPClient(srv_config)
            try:
                await asyncio.wait_for(
                    client.initialize(logging_callback=_shared_logging_callback),
                    timeout=10,
                )
            except Exception:
                await client.cleanup()
                raise

            self._clients[full_key] = client
            return client

    async def force_reconnect(
        self,
        agent_scope: str,
        server_name: str,
        srv_config: Dict[str, Any],
        failed_client: Optional[ServerMCPClient] = None,
    ) -> ServerMCPClient:
        digest = _compute_config_digest(srv_config)
        full_key = (agent_scope, server_name, digest)
        slot_lock = await self._get_slot_lock(agent_scope, server_name)
        async with slot_lock:
            cur = self._clients.get(full_key)
            # 若其他并发协程已经完成重连且当前实例健康，直接复用，避免重复雪崩重连
            if cur is not None and cur is not failed_client and cur.is_healthy:
                return cur
            if cur is not None:
                self._clients.pop(full_key, None)
                try:
                    await cur.cleanup()
                except Exception:
                    pass

            client = ServerMCPClient(srv_config)
            try:
                await asyncio.wait_for(
                    client.initialize(logging_callback=_shared_logging_callback),
                    timeout=10,
                )
            except Exception:
                await client.cleanup()
                raise
            self._clients[full_key] = client
            return client

    async def shutdown_all(self) -> None:
        async with self._global_lock:
            items = list(self._clients.items())
            self._clients.clear()
            self._key_locks.clear()

        if items:
            await asyncio.gather(
                *(client.cleanup() for _, client in items),
                return_exceptions=True,
            )


_GLOBAL_MCP_POOL = _SharedServerMCPPool()


async def shutdown_global_mcp_pool() -> None:
    """应用停机时释放全局共享 MCP 连接池（由 lifespan 调用）"""
    await _GLOBAL_MCP_POOL.shutdown_all()


class ServerMCPManager:
    """管理单个设备会话可见的服务端 MCP 工具集（底层委托 _GLOBAL_MCP_POOL 按 Agent 复用连接）"""

    def __init__(self, conn) -> None:
        self.conn = conn
        self.clients: Dict[str, ServerMCPClient] = {}
        self.tools: List[Dict[str, Any]] = []
        self._init_lock = asyncio.Lock()

    def _resolve_agent_scope(self) -> str:
        if hasattr(self.conn, "session") and getattr(self.conn.session, "agent", None):
            aid = getattr(self.conn.session.agent, "agent_id", None)
            acode = getattr(self.conn.session.agent, "agent_code", None)
            if aid is not None:
                return f"agent:{aid}"
            if acode:
                return f"code:{acode}"
        return "default"

    def load_config(self) -> Dict[str, Any]:
        """加载当前 Agent 专属的 MCP 服务配置（纯按智能体动态隔离，无本地文件兜底）"""
        if hasattr(self.conn, "session") and getattr(self.conn.session, "agent", None):
            return self.conn.session.agent.mcp_servers or {}
        if hasattr(self.conn, "agent_mcp_servers"):
            return self.conn.agent_mcp_servers or {}
        return {}

    async def _init_server(self, name: str, srv_config: Dict[str, Any]) -> None:
        agent_scope = self._resolve_agent_scope()
        try:
            client = await _GLOBAL_MCP_POOL.acquire_client(agent_scope, name, srv_config)
            async with self._init_lock:
                self.clients[name] = client
                self.tools.extend(client.get_available_tools())
        except asyncio.TimeoutError:
            logger.error(f"Failed to initialize MCP server {name}: Timeout")
        except Exception as e:
            logger.error(f"Failed to initialize MCP server {name}: {e}")

    async def initialize_servers(self) -> None:
        config = self.load_config()
        tasks = []
        for name, srv_config in config.items():
            if not isinstance(srv_config, dict) or (
                not srv_config.get("command") and not srv_config.get("url")
            ):
                logger.warning(
                    f"Skipping server {name}: neither command nor url specified"
                )
                continue
            tasks.append(self._init_server(name, srv_config))

        if tasks:
            await asyncio.gather(*tasks)

        if hasattr(self.conn, "func_handler") and self.conn.func_handler:
            if hasattr(self.conn.func_handler, "tool_manager"):
                self.conn.func_handler.tool_manager.refresh_tools()
            self.conn.func_handler.current_support_functions()

    def get_all_tools(self) -> List[Dict[str, Any]]:
        return self.tools

    def is_mcp_tool(self, tool_name: str) -> bool:
        for tool in self.tools:
            if (
                tool.get("function") is not None
                and tool["function"].get("name") == tool_name
            ):
                return True
        return False

    async def execute_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Any:
        logger.info(f"执行服务端MCP工具 {tool_name}")

        max_retries = 2
        retry_interval = 1.0

        client_name = None
        target_client = None
        for name, client in self.clients.items():
            if client.has_tool(tool_name):
                client_name = name
                target_client = client
                break

        if not target_client or not client_name:
            raise ValueError(f"工具 {tool_name} 在任意MCP服务中未找到")

        agent_scope = self._resolve_agent_scope()
        for attempt in range(max_retries):
            try:
                return await target_client.call_tool(
                    tool_name, arguments, progress_callback=self.progress_callback
                )
            except Exception as e:
                if attempt == max_retries - 1:
                    raise
                logger.warning(
                    f"执行工具 {tool_name} 失败 (尝试 {attempt + 1}/{max_retries}): {e}"
                )
                config = self.load_config()
                if client_name in config:
                    try:
                        target_client = await _GLOBAL_MCP_POOL.force_reconnect(
                            agent_scope,
                            client_name,
                            config[client_name],
                            failed_client=target_client,
                        )
                        self.clients[client_name] = target_client
                    except Exception as reconnect_error:
                        logger.error(
                            f"Failed to reconnect MCP client {client_name}: {reconnect_error}"
                        )
                await asyncio.sleep(retry_interval)

    async def cleanup_all(self) -> None:
        """解除当前设备连接对共享 MCP 客户端的引用（底层长连接由 _GLOBAL_MCP_POOL 跨会话复用，停机时统一关闭）"""
        self.clients.clear()
        self.tools.clear()

    async def progress_callback(
        self, progress: float, total: float | None, message: str | None
    ) -> None:
        logger.info(f"[Progress {progress}/{total}]: {message}")
