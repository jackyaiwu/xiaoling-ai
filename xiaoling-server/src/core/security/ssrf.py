from __future__ import annotations

"""
core/security/ssrf.py
云原生 VPC 友好的出站服务 URL 安全校验器 (NEW-05)

设计原则：
1. 严格限制协议为 http / https，拦截 file / gopher / dict / ftp 等危险协议；
2. 全环境无条件拦截云厂商实例元数据端点（阿里云 100.100.100.200、AWS/Azure/通用链路本地 169.254.0.0/16、fd00:ec2::254）；
3. 全环境无条件拦截数据库与基础设施敏感端口（PostgreSQL 5432、Redis 6379、MySQL 3306、SSH 22、MQTT 1883/2883、Docker 2375/2376 等）；
4. 非 local 环境拦截本机回环 (127.0.0.0/8, ::1, 0.0.0.0, localhost) 及宿主机 docker0 默认网桥网关 (172.17.0.1)；
5. 正常放行同 VPC 专有网络内网业务互通网段 (10.0.0.0/8, 192.168.0.0/16, 172.16.0.0/12 除宿主机网关外) 的常规 HTTP/HTTPS 服务端口。
"""

import asyncio
import ipaddress
import os
import socket
from typing import Optional
from urllib.parse import urlparse

FORBIDDEN_OUTBOUND_SCHEMES_ALLOWLIST = frozenset({"http", "https"})

FORBIDDEN_INFRA_PORTS = frozenset({
    22,     # SSH
    23,     # Telnet
    25,     # SMTP
    3306,   # MySQL
    5432,   # PostgreSQL
    6379,   # Redis
    1883,   # MQTT
    2883,   # Embedded MQTT
    2375,   # Docker Daemon HTTP
    2376,   # Docker Daemon TLS
    11211,  # Memcached
    27017,  # MongoDB
})

# 云厂商元数据网段（全环境绝对封禁）
_METADATA_NETWORKS = (
    ipaddress.ip_network("100.100.100.200/32"),  # 阿里云 ECS 元数据服务
    ipaddress.ip_network("169.254.0.0/16"),      # AWS / Azure / GCP / 链路本地元数据
    ipaddress.ip_network("fd00:ec2::254/128"),   # AWS IPv6 元数据
    ipaddress.ip_network("fe80::/10"),           # IPv6 Link-Local
)

# 宿主机容器网桥网关（非 local 环境封禁，防探测宿主机内部监听服务）
_DOCKER_GATEWAY_IPS = frozenset({
    ipaddress.ip_address("172.17.0.1"),
})

_LOCALHOST_NAMES = frozenset({
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "host.docker.internal",
})


def _resolve_allow_localhost(allow_localhost: Optional[bool]) -> bool:
    if allow_localhost is not None:
        return allow_localhost
    from config.settings import load_typed_config

    return bool(load_typed_config().server.allow_localhost_ssrf)


def _validate_ip_object(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_localhost: bool,
) -> None:
    # 处理 IPv4-mapped IPv6 (如 ::ffff:169.254.169.254 或 ::ffff:127.0.0.1)
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    for net in _METADATA_NETWORKS:
        if ip_obj in net:
            raise ValueError(f"安全拦截：禁止连接云实例元数据或链路本地地址 ({ip_obj})")

    if ip_obj.is_multicast:
        raise ValueError(f"安全拦截：禁止连接组播地址 ({ip_obj})")

    if not allow_localhost:
        if ip_obj.is_loopback or ip_obj.is_unspecified:
            raise ValueError(f"安全拦截：非本地环境禁止连接本机回环或未指定地址 ({ip_obj})")
        if ip_obj in _DOCKER_GATEWAY_IPS:
            raise ValueError(f"安全拦截：禁止连接宿主机容器网桥网关 ({ip_obj})")


def validate_outbound_service_url_syntax(
    raw_url: str,
    *,
    allow_localhost: Optional[bool] = None,
) -> tuple[str, str, int, bool]:
    """
    校验出站 URL 语法、协议、端口与字面量 IP。
    返回: (clean_url, hostname, effective_port, is_literal_ip)
    """
    clean_url = (raw_url or "").strip()
    if not clean_url:
        raise ValueError("服务 URL 不能为空")

    parsed = urlparse(clean_url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in FORBIDDEN_OUTBOUND_SCHEMES_ALLOWLIST:
        raise ValueError(f"安全拦截：不支持的 URL 协议 '{scheme}'（仅允许 http / https）")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise ValueError("URL 缺少有效主机名 (hostname)")

    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError(f"URL 端口格式非法: {exc}") from exc

    if port in FORBIDDEN_INFRA_PORTS or port <= 0 or port > 65535:
        raise ValueError(f"安全拦截：禁止连接基础设施敏感端口 ({port})")

    local_ok = _resolve_allow_localhost(allow_localhost)
    if hostname in _LOCALHOST_NAMES and not local_ok:
        raise ValueError(f"安全拦截：非本地环境禁止配置本机主机名 ({hostname})")

    try:
        ip_obj = ipaddress.ip_address(hostname)
        _validate_ip_object(ip_obj, allow_localhost=local_ok)
        return clean_url, hostname, port, True
    except ValueError as exc:
        if str(exc).startswith("安全拦截："):
            raise
        return clean_url, hostname, port, False


async def validate_outbound_service_url_async(
    raw_url: str,
    *,
    allow_localhost: Optional[bool] = None,
    strict_dns: bool = True,
) -> str:
    """
    异步非阻塞校验出站服务 URL（含异步 DNS 解析防域名重绑定指向元数据/回环地址）。
    """
    clean_url, hostname, port, is_literal_ip = validate_outbound_service_url_syntax(
        raw_url, allow_localhost=allow_localhost
    )
    if is_literal_ip:
        return clean_url

    local_ok = _resolve_allow_localhost(allow_localhost)
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        if strict_dns:
            raise ValueError(f"无法解析目标服务域名 [{hostname}]: {exc}") from exc
        return clean_url

    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        ip_str = sockaddr[0]
        ip_obj = ipaddress.ip_address(ip_str)
        _validate_ip_object(ip_obj, allow_localhost=local_ok)

    return clean_url
