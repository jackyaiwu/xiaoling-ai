from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import ipaddress
import os
from typing import Annotated, Any, AsyncIterator, Optional, TYPE_CHECKING
import asyncpg
import casbin
import httpx
from fastapi import Depends, HTTPException, Request, status
from starlette.requests import HTTPConnection

from config.schema import VoiceAIConfig
from core.container import AppContainer, EmailCodeStore
from core.schemas import SUPPORTED_CLIENT_PLATFORMS

if TYPE_CHECKING:
    from features.device.registry import DeviceRegistry


@dataclass(frozen=True)
class ClientMeta:
    """HTTP 请求客户端上下文元数据"""
    ip: Optional[str] = None
    user_agent: Optional[str] = None
    platform: Optional[str] = None
    app_version: Optional[str] = None
    client_env: Optional[str] = None
    request_id: Optional[str] = None
    timezone: Optional[str] = None
    accept_language: Optional[str] = None


def get_container(conn: HTTPConnection) -> AppContainer:
    """从 ASGI 应用状态提取强类型依赖容器（同时支持 HTTP Request 与 WebSocket）"""
    container: Optional[AppContainer] = getattr(conn.app.state, "container", None)
    if container is None:
        raise RuntimeError("AppContainer is not initialized on app.state.container")
    return container


ContainerDep = Annotated[AppContainer, Depends(get_container)]


def get_settings(container: ContainerDep) -> VoiceAIConfig:
    """注入强类型全局配置模型"""
    return container.settings


SettingsDep = Annotated[VoiceAIConfig, Depends(get_settings)]


def get_runtime_config(container: ContainerDep) -> dict:
    """注入组装后的底层运行时配置字典"""
    return container.runtime_config


RuntimeConfigDep = Annotated[dict, Depends(get_runtime_config)]


def get_db_pool(container: ContainerDep) -> asyncpg.Pool:
    """注入异步 PostgreSQL 连接池（适用于长连接 WebSocket 或后台异步任务）"""
    return container.db_pool


DbPoolDep = Annotated[asyncpg.Pool, Depends(get_db_pool)]


async def get_db_conn(pool: DbPoolDep) -> AsyncIterator[asyncpg.Connection]:
    """注入请求级数据库连接（单次 HTTP 请求内复用同一连接，结束自动归还连接池）"""
    async with pool.acquire() as conn:
        yield conn


DbConnDep = Annotated[asyncpg.Connection, Depends(get_db_conn)]


def get_http_client(container: ContainerDep) -> httpx.AsyncClient:
    """注入全局复用的异步 HTTP 客户端连接池"""
    return container.http_client


HttpClientDep = Annotated[httpx.AsyncClient, Depends(get_http_client)]


def get_enforcer(container: ContainerDep) -> casbin.AsyncEnforcer:
    """注入全局常驻内存的 Casbin 权限执行器"""
    return container.enforcer


EnforcerDep = Annotated[casbin.AsyncEnforcer, Depends(get_enforcer)]


def get_device_registry(container: ContainerDep) -> "DeviceRegistry":
    """注入设备注册与 6 位绑定码管理器"""
    return container.device_registry


def get_email_code_store(container: ContainerDep) -> EmailCodeStore:
    """注入应用级内存邮箱验证码存储"""
    return container.email_code_store


EmailCodeStoreDep = Annotated[EmailCodeStore, Depends(get_email_code_store)]


@lru_cache(maxsize=1)
def _load_trusted_proxy_networks() -> tuple[ipaddress._BaseNetwork, ...]:
    """
    从单一法定数据源 (config.yaml / config.{env}.yaml -> server.trusted_proxies) 加载受信反代 CIDR 网段。
    严格践行单一事实源 (Single Source of Truth) 与零兜底原则，杜绝环境变量与硬编码多重回退。
    """
    from config.settings import load_typed_config

    settings = load_typed_config()
    cidrs = settings.server.trusted_proxies
    if not cidrs:
        raise ValueError(
            "配置缺失: server.trusted_proxies 必须在配置文件中显式配置，严禁隐式兜底。"
        )

    nets: list[ipaddress._BaseNetwork] = []
    for item in cidrs:
        clean = item.strip()
        if not clean or clean == "*":
            continue
        try:
            nets.append(ipaddress.ip_network(clean, strict=False))
        except ValueError as exc:
            raise ValueError(
                f"配置项 server.trusted_proxies 包含非法 CIDR 网段: {item}"
            ) from exc

    return tuple(nets)


def _sanitize_ip_address(raw_ip: Optional[str]) -> Optional[str]:
    """严格校验并规范化 IPv4/IPv6 地址 (<= 45 字符)，过滤伪造的非法文本与端口后缀 (SEC-15)"""
    if not raw_ip or not isinstance(raw_ip, str):
        return None
    cand = raw_ip.strip()
    if not cand or len(cand) > 64:
        return None
    # 剥离可能附带的 IPv4:port 或 [IPv6]:port
    if cand.startswith("[") and "]" in cand:
        cand = cand[1 : cand.index("]")]
    elif cand.count(":") == 1 and "." in cand:
        cand = cand.split(":", 1)[0]

    if len(cand) > 45:
        return None
    try:
        parsed = ipaddress.ip_address(cand)
        if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped:
            return str(parsed.ipv4_mapped)
        return str(parsed)
    except ValueError:
        return None


def _is_trusted_proxy_peer(peer_host: Optional[str]) -> bool:
    if not peer_host:
        return True
    clean_peer = peer_host.strip().lower()
    if clean_peer in ("unknown", "localhost"):
        return True
    if clean_peer == "testclient":
        return os.getenv("APP_ENV", "local").strip().lower() not in ("prd", "prod")

    from config.settings import load_typed_config

    if "*" in load_typed_config().server.trusted_proxies:
        return True

    sanitized = _sanitize_ip_address(peer_host)
    if not sanitized:
        return False
    ip_obj = ipaddress.ip_address(sanitized)
    return any(ip_obj in net for net in _load_trusted_proxy_networks())


def extract_client_ip(headers: Any, fallback_host: Optional[str] = None) -> Optional[str]:
    """
    统一安全提取真实客户端 IP (SEC-15 & TASK-1538)：
    1. 仅当直连对端 (fallback_host) 位于受信反向代理网段 (本机/Docker/VPC 内网反代) 时才采信 X-Forwarded-For / X-Real-IP；
       若直连对端是公网不可信 IP，则直接忽略伪造的转发头，阻断绕过频控与污染审计日志。
    2. 严格校验提取出的 IP 符合合法 IPv4/IPv6 格式且长度 <= 45。
    """
    clean_fallback = _sanitize_ip_address(fallback_host)
    if not _is_trusted_proxy_peer(fallback_host):
        return clean_fallback or (fallback_host[:45] if fallback_host else None)

    forwarded = headers.get("x-forwarded-for") if headers else None
    if forwarded and isinstance(forwarded, str):
        for hop in forwarded.split(","):
            valid_hop = _sanitize_ip_address(hop)
            if valid_hop:
                return valid_hop

    real_ip = headers.get("x-real-ip") if headers else None
    if real_ip and isinstance(real_ip, str):
        valid_real = _sanitize_ip_address(real_ip)
        if valid_real:
            return valid_real

    if clean_fallback:
        return clean_fallback
    if fallback_host in ("unknown", "testclient"):
        return fallback_host
    return None


def extract_client_platform(headers: Any) -> Optional[str]:
    """从全局请求头 X-Client-Platform 提取并校验客户端平台枚举"""
    raw = headers.get("x-client-platform") if headers else None
    if not raw or not raw.strip():
        return None
    platform = raw.strip().lower()
    if platform not in SUPPORTED_CLIENT_PLATFORMS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"不支持的客户端平台 X-Client-Platform: {raw.strip()}",
        )
    return platform


def _extract_clean_header(headers: Any, name: str, max_len: int = 64) -> Optional[str]:
    """安全提取并裁剪可选请求头，超长截断防日志污染"""
    raw = headers.get(name) if headers else None
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    return cleaned[:max_len] if cleaned else None


def _extract_primary_language(headers: Any) -> Optional[str]:
    """从 Accept-Language 提取首选语言标签 (如 'zh-CN,zh;q=0.9' -> 'zh-CN')"""
    raw = _extract_clean_header(headers, "accept-language", max_len=128)
    if not raw:
        return None
    primary = raw.split(",")[0].split(";")[0].strip().replace("_", "-")
    return primary[:32] if primary else None


def get_client_meta(request: Request) -> ClientMeta:
    """统一提取客户端真实 IP、平台、版本、运行环境、链路追踪 ID、时区与语言偏好"""
    fallback = request.client.host if request.client else None
    headers = request.headers
    req_id = _extract_clean_header(headers, "x-request-id", max_len=64) or getattr(
        request.state, "request_id", None
    )
    client_env = _extract_clean_header(headers, "x-client-env", max_len=32)
    return ClientMeta(
        ip=extract_client_ip(headers, fallback),
        user_agent=_extract_clean_header(headers, "user-agent", max_len=256),
        platform=extract_client_platform(headers),
        app_version=_extract_clean_header(headers, "x-app-version", max_len=64),
        client_env=client_env.lower() if client_env else None,
        request_id=req_id,
        timezone=_extract_clean_header(headers, "x-timezone", max_len=64),
        accept_language=_extract_primary_language(headers),
    )


ClientMetaDep = Annotated[ClientMeta, Depends(get_client_meta)]
