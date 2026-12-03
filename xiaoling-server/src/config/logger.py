import os
import sys
import json
import zlib
import socket
import logging
import traceback
from loguru import logger

SERVER_VERSION = "1.6.4-xiaoling"
_logger_initialized = False
_gelf_sink = None

# Python / Loguru 日志级别映射为 Syslog 级别 (RFC 5424)
_SYSLOG_LEVEL_MAP = {
    "TRACE": 7,
    "DEBUG": 7,
    "INFO": 6,
    "SUCCESS": 6,
    "WARNING": 4,
    "ERROR": 3,
    "CRITICAL": 2,
}


class InterceptHandler(logging.Handler):
    """
    将 Python 标准库 logging (Uvicorn / FastAPI / asyncio / FunASR 等)
    统一重定向到 Loguru 集中处理，保证格式统一并全量推送到 Graylog。
    """

    def emit(self, record: logging.LogRecord) -> None:
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        frame, depth = logging.currentframe(), 2
        while frame and frame.f_code.co_filename == logging.__file__:
            frame = frame.f_back
            depth += 1

        # 避免第三方库 (如 torio / torch) 异常链自引用导致 loguru _better_exceptions 递归栈溢出
        exc_str = None
        if record.exc_info and record.exc_info[0] is not None:
            try:
                exc_str = "".join(traceback.format_exception(*record.exc_info))
            except Exception:
                exc_str = None

        msg = record.getMessage()
        if exc_str:
            msg = f"{msg}\n{exc_str}"

        logger.opt(depth=depth).bind(tag=record.name).log(level, msg)


def resolve_host_bypass_local_dns(host: str) -> str:
    """
    智能解析主机真实 IP：
    1. 快速路径：优先使用系统原生 DNS 解析；若解析成功且不是 Fake-IP (198.18.x.x)，毫秒级直出；
    2. 降级路径：若系统 DNS 解析失败或命中 Fake-IP（Clash/Surge 代理劫持），通过公共 DoH (223.5.5.5 / 1.12.12.12) 解析真实 A 记录 IP。
    """
    import ipaddress

    if not host or host == "localhost":
        return "127.0.0.1"
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass

    # 1. 快速路径：系统原生 DNS（仅当不是 Clash/Surge 的 198.18.x.x 假 IP 时直接复用）
    try:
        native_ip = socket.gethostbyname(host)
        if not native_ip.startswith("198.18."):
            return native_ip
    except Exception:
        pass

    # 2. 降级路径：绕过本地代理 Fake-IP 劫持，通过启用完整 TLS 证书校验的公共 DoH 直查 (SEC-14)
    import urllib.request
    import ssl

    ctx = ssl.create_default_context()

    for doh_ip in ("223.5.5.5", "1.12.12.12"):
        try:
            url = f"https://{doh_ip}/resolve?name={host}&type=1"
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=1.0, context=ctx) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                for ans in data.get("Answer", []):
                    if ans.get("type") == 1 and ans.get("data"):
                        ip = ans["data"].strip()
                        if not ip.startswith("198.18."):
                            return ip
        except Exception:
            continue

    return host


class GraylogGelfSink:
    """
    轻量级、零外部依赖的标准 GELF 1.1 (Graylog Extended Log Format) Sink。
    内置 daemon 线程与 SimpleQueue 异步发送队列，确保无论是 UDP 还是 TCP 均零阻塞主事件循环。
    支持 UDP (zlib 压缩) 与 TCP (Null-byte 分隔帧) 传输。
    """

    def __init__(
        self,
        host: str,
        port: int = 12201,
        protocol: str = "udp",
        env: str = "dev",
        facility: str = "voiceai-server",
    ):
        import queue
        import threading

        self.host = host
        self.port = int(port)
        self.protocol = (protocol or "udp").lower()
        self.env = env
        self.facility = facility
        self.hostname = socket.gethostname()
        self._target_ip: str | None = None
        self._udp_sock = (
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            if self.protocol == "udp"
            else None
        )
        self._queue: "queue.Queue[bytes]" = queue.Queue(maxsize=10000)
        self._worker = threading.Thread(target=self._send_loop, daemon=True)
        self._worker.start()

    def _get_target_ip(self) -> str:
        if not self._target_ip:
            self._target_ip = resolve_host_bypass_local_dns(self.host)
        return self._target_ip

    def _send_raw(self, raw_bytes: bytes) -> None:
        try:
            target_ip = self._get_target_ip()
            if self.protocol == "tcp":
                with socket.create_connection(
                    (target_ip, self.port), timeout=2.0
                ) as sock:
                    sock.sendall(raw_bytes + b"\x00")
            else:
                compressed = zlib.compress(raw_bytes)
                if self._udp_sock:
                    self._udp_sock.sendto(compressed, (target_ip, self.port))
        except Exception:
            pass

    def _send_loop(self) -> None:
        while True:
            raw_bytes = self._queue.get()
            try:
                self._send_raw(raw_bytes)
            finally:
                self._queue.task_done()

    def flush(self, timeout: float = 1.0) -> None:
        """等待队列中的日志发送完毕"""
        self._queue.join()

    def build_gelf_payload(self, record: dict) -> dict:
        level_name = record["level"].name
        syslog_level = _SYSLOG_LEVEL_MAP.get(level_name, 6)
        msg_text = record["message"] or ""

        full_message = msg_text
        if record.get("exception"):
            exc_type, exc_val, exc_tb = record["exception"]
            if exc_type or exc_val:
                full_message = "".join(
                    traceback.format_exception(exc_type, exc_val, exc_tb)
                )

        payload = {
            "version": "1.1",
            "host": self.hostname,
            "short_message": msg_text[:250] if msg_text else "empty_log",
            "full_message": full_message,
            "timestamp": record["time"].timestamp(),
            "level": syslog_level,
            "_project": "xiaoling-server",
            "_level_name": level_name,
            "_env": self.env,
            "_facility": self.facility,
            "_version": SERVER_VERSION,
            "_logger": record["name"],
            "_tag": record["extra"].get("tag", record["name"]),
            "_selected_module": record["extra"].get(
                "selected_module", build_module_string()
            ),
            "_file": record["file"].path,
            "_line": record["line"],
            "_function": record["function"],
        }
        # 动态映射 extra 业务上下文，保证与本地文件日志业务上下文 100% 对齐一致
        extra = record.get("extra", {})
        for k, v in extra.items():
            if k in ("tag", "selected_module") or str(k).startswith("_"):
                continue
            valid_key = f"_{k}"
            try:
                if isinstance(v, (str, int, float, bool)):
                    payload[valid_key] = v
                else:
                    payload[valid_key] = str(v)
            except Exception:
                pass
        return payload

    def __call__(self, message):
        try:
            record = message.record
            payload = self.build_gelf_payload(record)
            raw_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._queue.put_nowait(raw_bytes)
        except Exception:
            # 日志传输异常静默忽略，防止影响语音主业务
            pass


def build_module_string(selected_module=None):
    """固定技术栈标识字符串: SileroVAD + FunASR + OpenAI + AzureTTS + NoMem + FuncCall"""
    return "SiFuOpAzNoFu"


def formatter(record):
    """为没有 tag 的日志添加默认值"""
    record["extra"].setdefault("tag", record["name"])
    record["extra"].setdefault("selected_module", build_module_string())
    record["selected_module"] = record["extra"]["selected_module"]
    return True


def graylog_filter(record: dict) -> bool:
    """
    Graylog GELF Sink 专用过滤器：
    1. 为缺失 tag 的日志填充默认元数据；
    2. 严格过滤高频健康检查与探活访问日志（如 /pbl/health、/health），防止海量探活 200 日志刷屏 Graylog。
    """
    formatter(record)
    msg = record.get("message") or ""
    extra = record.get("extra", {})
    tag = str(extra.get("tag") or record.get("name") or "")

    # 过滤健康检查探活的高频访问日志 (无论 uvicorn.access 还是常规探活输出)
    if "/pbl/health" in msg or (tag.startswith("uvicorn") and "/health" in msg):
        return False
    return True


def file_log_formatter(record: dict) -> str:
    """
    生成标准易读的单行文本日志格式，并保留动态业务上下文（extra）与完整异常堆栈。
    基础格式：YYYY-MM-DD HH:mm:ss.SSS [版本_模块][Tag] - 级别 - 消息 [k1=v1, k2=v2]
    """
    extra = record.get("extra", {})
    extra_items = [
        f"{k}={v}"
        for k, v in extra.items()
        if k not in ("tag", "selected_module") and not str(k).startswith("_")
    ]
    extra_str = " [" + ", ".join(extra_items) + "]" if extra_items else ""
    return (
        "{time:YYYY-MM-DD HH:mm:ss.SSS} "
        f"[{SERVER_VERSION}_{{extra[selected_module]}}][{{extra[tag]}}] - "
        "{level} - {message}"
        f"{extra_str}\n{{exception}}"
    )


def init_logging(config: dict | None = None, force_reinit: bool = False):
    """
    初始化全局 loguru logger（纯非阻塞、仅在启动阶段执行单次单例配置，杜绝重新构建）：
    - 环境开关彻底解耦：本地文件输出 (file_enabled) 与远程 Graylog 推送 (graylog.enabled) 完全独立；
    - 支持本地调试单写文件、线上只推 Graylog、或多环境同时双写（本地落盘 + Graylog）；
    - 保留标准易读文本日志行，业务额外上下文（如 trace_id / session_id）两边 100% 对齐。
    """
    global _logger_initialized

    if _logger_initialized and not force_reinit and config is None:
        return logger

    if config is None:
        try:
            from config.settings import load_typed_config
            config = load_typed_config()
        except Exception:
            config = {"log": {"file_enabled": False}}

    if hasattr(config, "model_dump"):
        config_dict = config.model_dump()
    else:
        config_dict = config or {}

    log_config = config_dict.get("log", {})
    mod_str = build_module_string()
    logger.configure(extra={"selected_module": mod_str})

    log_format = log_config.get(
        "log_format",
        "<green>{time:YYMMDD HH:mm:ss}</green>[{version}_{extra[selected_module]}][<light-blue>{extra[tag]}</light-blue>]-<level>{level}</level>-<light-green>{message}</light-green>",
    ).replace("{version}", SERVER_VERSION)

    log_level = log_config.get("log_level", "INFO")

    logger.remove()

    graylog_cfg = log_config.get("graylog", {})
    env_name = str(graylog_cfg.get("env", "local")).lower()

    # 1. 控制台输出（严格遵循配置 log.stdout，禁止按 env_name 自动切换）
    stdout_enabled = bool(log_config.get("stdout", True))
    if stdout_enabled:
        logger.add(
            sys.stdout,
            format=log_format,
            level=log_level,
            filter=formatter,
            colorize=True,
            backtrace=True,
            diagnose=False,
        )

    # 2. 本地日志文件输出（严格遵循配置 log.file_enabled）
    file_enabled = bool(log_config.get("file_enabled", True))

    if file_enabled:
        from config.settings import get_log_dir
        log_dir_path = get_log_dir(config)

        try:
            os.makedirs(log_dir_path, exist_ok=True)
            log_file_path = os.path.join(log_dir_path, "voiceai.log")

            logger.add(
                log_file_path,
                format=file_log_formatter,
                level=log_level,
                filter=formatter,
                rotation="00:00",       # 每天午夜轮转归档
                retention="14 days",    # 保留 14 天历史日志
                encoding="utf-8",
                enqueue=True,           # 异步队列写入，绝不阻塞主事件循环
                backtrace=True,
                diagnose=False,
            )
        except Exception as e:
            print(f"[Warning] 初始化本地日志文件失败: {e}", file=sys.stderr)

    # 3. 远程 Graylog，挂载异步队列 GELF Sink（严格遵循配置 log.graylog.enabled 与 host，禁止按环境名自动开启或猜测域名）
    graylog_enabled = bool(graylog_cfg.get("enabled", False))
    if graylog_enabled:
        global _gelf_sink
        host = str(graylog_cfg.get("host") or "").strip()
        if not host:
            raise ValueError("已启用 Graylog (log.graylog.enabled=True)，但未配置 log.graylog.host！")
        gelf_sink = GraylogGelfSink(
            host=host,
            port=int(graylog_cfg.get("port", 12201)),
            protocol=str(graylog_cfg.get("protocol", "udp")).lower(),
            env=env_name,
            facility=str(graylog_cfg.get("facility", "voiceai-server")),
        )
        logger.add(
            gelf_sink,
            level=log_level,
            filter=graylog_filter,
            enqueue=False,
            backtrace=True,
            diagnose=False,
        )
        _gelf_sink = gelf_sink

    # 4. 统一接管 Python 标准库 logging (root 与 uvicorn)
    logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)
    for _log_name in ("uvicorn", "uvicorn.error", "uvicorn.access", "fastapi"):
        _std_log = logging.getLogger(_log_name)
        _std_log.handlers = [InterceptHandler()]
        _std_log.propagate = False

    _logger_initialized = True
    return logger


def get_logger(name: str | None = None):
    """
    获取全局 logger 单例。
    若指定 name（如 __name__），返回预绑定 tag 属性的 logger 实例。
    业务模块顶层统一声明：logger = get_logger(__name__)
    函数内部直接调用：logger.info(...) / logger.error(...)。
    """
    if not _logger_initialized:
        init_logging()
    if name:
        return logger.bind(tag=name)
    return logger


def flush_logger(timeout: float = 1.0) -> None:
    """等待异步日志 Sink 发送完毕（用于服务优雅退出时保证最后几条日志完整送达）"""
    global _gelf_sink
    if _gelf_sink:
        try:
            _gelf_sink.flush(timeout=timeout)
        except Exception:
            pass
    try:
        logger.complete()
    except Exception:
        pass
