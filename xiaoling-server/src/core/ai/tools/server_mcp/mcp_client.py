"""服务端MCP客户端 (含无沙箱 stdio 环境隔离与远程 URL 防 SSRF 校验 - NEW-05)"""

from __future__ import annotations

from datetime import timedelta
import asyncio
import os
import shutil
import concurrent.futures
from contextlib import AsyncExitStack
from typing import Optional, List, Dict, Any

from mcp import ClientSession, StdioServerParameters, Implementation
from mcp.client.session import SamplingFnT, ElicitationFnT, ListRootsFnT, LoggingFnT, MessageHandlerFnT
from mcp.client.stdio import stdio_client
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.session import ProgressFnT

from config.logger import get_logger
from core.security.ssrf import validate_outbound_service_url_async
from core.utils.util import sanitize_tool_name

logger = get_logger(__name__)

_SAFE_STDIO_ENV_KEYS = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "TZ",
    "NODE_EXTRA_CA_CERTS",
    "SSL_CERT_FILE",
)
_ALLOWED_STDIO_COMMANDS = frozenset({"npx", "uvx", "node", "python", "python3"})


def _is_stdio_mcp_allowed() -> bool:
    """严格遵循配置文件 server.allow_stdio_mcp 或环境变量 VOICEAI_ALLOW_STDIO_MCP=1 决定是否允许本地 stdio MCP 子进程"""
    if os.getenv("VOICEAI_ALLOW_STDIO_MCP", "0").strip() == "1":
        return True
    from config.settings import load_typed_config

    return bool(load_typed_config().server.allow_stdio_mcp)


def _build_sanitized_stdio_env(extra_env: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """构造最小化子进程环境变量（严禁将宿主机全量 os.environ 中的数据库密码/JWT密钥透传给外部 MCP 进程）"""
    clean_env: Dict[str, str] = {}
    for k in _SAFE_STDIO_ENV_KEYS:
        val = os.environ.get(k)
        if val is not None:
            clean_env[k] = val
    if isinstance(extra_env, dict):
        for k, v in extra_env.items():
            key_str = str(k).strip()
            if key_str and v is not None:
                clean_env[key_str] = str(v)
    return clean_env


class ServerMCPClient:
    """服务端MCP客户端，用于连接和管理MCP服务"""

    def __init__(self, config: Dict[str, Any]):
        self.config = config

        self._worker_task: Optional[asyncio.Task] = None
        self._ready_evt = asyncio.Event()
        self._shutdown_evt = asyncio.Event()
        self._init_error: Optional[BaseException] = None

        self.session: Optional[ClientSession] = None
        self.tools: List = []
        self.tools_dict: Dict[str, Any] = {}
        self.name_mapping: Dict[str, str] = {}

    @property
    def is_healthy(self) -> bool:
        return (
            self._worker_task is not None
            and not self._worker_task.done()
            and self.session is not None
            and not self._shutdown_evt.is_set()
        )

    async def initialize(
        self,
        read_timeout_seconds: timedelta | None = None,
        sampling_callback: SamplingFnT | None = None,
        elicitation_callback: ElicitationFnT | None = None,
        list_roots_callback: ListRootsFnT | None = None,
        logging_callback: LoggingFnT | None = None,
        message_handler: MessageHandlerFnT | None = None,
        client_info: Implementation | None = None,
    ):
        """初始化MCP客户端连接"""
        if self._worker_task:
            return

        self._init_error = None
        self._worker_task = asyncio.create_task(
            self._worker(
                read_timeout_seconds=read_timeout_seconds,
                sampling_callback=sampling_callback,
                elicitation_callback=elicitation_callback,
                list_roots_callback=list_roots_callback,
                logging_callback=logging_callback,
                message_handler=message_handler,
                client_info=client_info,
            ),
            name="ServerMCPClientWorker",
        )
        await self._ready_evt.wait()
        if self._init_error is not None:
            err = self._init_error
            self._worker_task = None
            raise err

        logger.info(
            f"服务端MCP客户端已连接，可用工具: {[name for name in self.name_mapping.values()]}"
        )

    async def cleanup(self):
        """清理MCP客户端资源"""
        if not self._worker_task:
            return

        self._shutdown_evt.set()
        try:
            await asyncio.wait_for(self._worker_task, timeout=3.0)
        except (asyncio.TimeoutError, Exception) as e:
            if self._worker_task and not self._worker_task.done():
                self._worker_task.cancel()
            logger.debug(f"服务端MCP客户端关闭超时或忽略异常: {e}")
        finally:
            self._worker_task = None
            self.session = None

    def has_tool(self, name: str) -> bool:
        return name in self.tools_dict

    def get_available_tools(self) -> List[Dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": tool.description,
                    "parameters": tool.inputSchema,
                },
            }
            for name, tool in self.tools_dict.items()
        ]

    async def call_tool(
        self,
        name: str,
        arguments: dict,
        read_timeout_seconds: timedelta | None = None,
        progress_callback: ProgressFnT | None = None,
        *,
        meta: dict[str, Any] | None = None,
    ) -> Any:
        if not self.session or not self._worker_task:
            raise RuntimeError("服务端MCP客户端未初始化")

        real_name = self.name_mapping.get(name, name)
        loop = self._worker_task.get_loop()
        coro = self.session.call_tool(
            real_name,
            arguments=arguments,
            read_timeout_seconds=read_timeout_seconds,
            progress_callback=progress_callback,
            meta=meta,
        )

        if loop is asyncio.get_running_loop():
            return await coro

        fut: concurrent.futures.Future = asyncio.run_coroutine_threadsafe(coro, loop)
        return await asyncio.wrap_future(fut)

    async def _worker(
        self,
        read_timeout_seconds: timedelta | None = None,
        sampling_callback: SamplingFnT | None = None,
        elicitation_callback: ElicitationFnT | None = None,
        list_roots_callback: ListRootsFnT | None = None,
        logging_callback: LoggingFnT | None = None,
        message_handler: MessageHandlerFnT | None = None,
        client_info: Implementation | None = None,
    ):
        """MCP客户端工作协程"""
        async with AsyncExitStack() as stack:
            try:
                if "command" in self.config and self.config["command"]:
                    if not _is_stdio_mcp_allowed():
                        raise PermissionError(
                            "安全拦截：非本地环境默认禁止执行无沙箱 stdio 子进程 MCP 服务，请改用远程 HTTP/SSE MCP 端点"
                        )
                    raw_cmd = str(self.config["command"]).strip()
                    cmd_base = os.path.basename(raw_cmd)
                    if cmd_base not in _ALLOWED_STDIO_COMMANDS:
                        raise PermissionError(
                            f"安全拦截：stdio MCP 命令 '{raw_cmd}' 不在受控可执行程序白名单中"
                        )
                    resolved_cmd = shutil.which(raw_cmd) if raw_cmd == cmd_base else raw_cmd
                    if not resolved_cmd:
                        raise FileNotFoundError(f"未找到可执行命令: {raw_cmd}")

                    raw_args = self.config.get("args", [])
                    if not isinstance(raw_args, list) or not all(
                        isinstance(a, str) for a in raw_args
                    ):
                        raise ValueError("stdio MCP args 必须为字符串数组")

                    env = _build_sanitized_stdio_env(self.config.get("env"))
                    params = StdioServerParameters(
                        command=resolved_cmd,
                        args=raw_args,
                        env=env,
                    )
                    stdio_r, stdio_w = await stack.enter_async_context(
                        stdio_client(params)
                    )
                    read_stream, write_stream = stdio_r, stdio_w

                elif "url" in self.config and self.config["url"]:
                    target_url = await validate_outbound_service_url_async(
                        str(self.config["url"]),
                        strict_dns=True,
                    )
                    headers = dict(self.config.get("headers", {}))
                    if "API_ACCESS_TOKEN" in self.config:
                        headers["Authorization"] = f"Bearer {self.config['API_ACCESS_TOKEN']}"
                        logger.warning(
                            "正在使用旧配置 API_ACCESS_TOKEN，建议直接设置在 headers.Authorization 中"
                        )

                    transport_type = self.config.get("transport", "sse")
                    if transport_type in ("streamable-http", "http"):
                        http_r, http_w, _ = await stack.enter_async_context(
                            streamablehttp_client(
                                url=target_url,
                                headers=headers,
                                timeout=self.config.get("timeout", 30),
                                sse_read_timeout=self.config.get("sse_read_timeout", 60 * 5),
                                terminate_on_close=self.config.get("terminate_on_close", True),
                            )
                        )
                        read_stream, write_stream = http_r, http_w
                    else:
                        sse_r, sse_w = await stack.enter_async_context(
                            sse_client(
                                url=target_url,
                                headers=headers,
                                timeout=self.config.get("timeout", 5),
                                sse_read_timeout=self.config.get("sse_read_timeout", 60 * 5),
                            )
                        )
                        read_stream, write_stream = sse_r, sse_w

                else:
                    raise ValueError("MCP客户端配置必须包含有效的 'command' 或 'url'")

                self.session = await stack.enter_async_context(
                    ClientSession(
                        read_stream=read_stream,
                        write_stream=write_stream,
                        read_timeout_seconds=read_timeout_seconds,
                        sampling_callback=sampling_callback,
                        elicitation_callback=elicitation_callback,
                        list_roots_callback=list_roots_callback,
                        logging_callback=logging_callback,
                        message_handler=message_handler,
                        client_info=client_info,
                    )
                )
                await self.session.initialize()

                # 分页拉取工具列表（设置最大分页轮数防恶意上游无限循环 SEC-26）
                all_tools = []
                cursor: Optional[str] = None
                for _ in range(10):
                    page_res = await self.session.list_tools(cursor=cursor) if cursor else await self.session.list_tools()
                    all_tools.extend(page_res.tools or [])
                    next_cursor = getattr(page_res, "nextCursor", None)
                    if not next_cursor or next_cursor == cursor:
                        break
                    cursor = str(next_cursor)

                self.tools = all_tools
                for t in self.tools:
                    sanitized = sanitize_tool_name(t.name)
                    self.tools_dict[sanitized] = t
                    self.name_mapping[sanitized] = t.name

                self._ready_evt.set()
                await self._shutdown_evt.wait()

            except Exception as e:
                self._init_error = e
                logger.error(f"服务端MCP客户端工作协程错误: {e}")
                self._ready_evt.set()
                return
