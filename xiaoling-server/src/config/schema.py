from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator, model_validator

_TENANT_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


class AuthConfig(BaseModel):
    enabled: bool = False
    expire_seconds: Optional[int] = 2592000


class DeviceBindConfig(BaseModel):
    """设备注册与 6 位绑定码配置（设备数据统一由 PostgreSQL dev_devices 表管理）"""
    enabled: bool = False
    prompt_interval: int = 60


class DeviceConfig(BaseModel):
    """设备接入、鉴权、绑定、会话生命周期与协议配置"""
    idle_timeout: int = 120
    chat_auto_delete: bool = True
    bind: DeviceBindConfig = Field(default_factory=DeviceBindConfig)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    client_protocol: Dict[str, Any] = Field(
        default_factory=lambda: {
            "type": "hello",
            "version": 1,
            "transport": "websocket",
            "audio_params": {
                "format": "opus",
                "sample_rate": 16000,
                "channels": 1,
                "frame_duration": 60,
            },
        }
    )


class ServerConfig(BaseModel):
    """服务端网络监听、安全开关与 CORS 策略（纯服务端属性，由 config.yaml / config.{env}.yaml 显式配置）"""
    ip: str = "0.0.0.0"
    port: int = 8010
    timezone_offset: str = "+8"
    enable_docs: bool = True
    allow_localhost_ssrf: bool = False
    allow_stdio_mcp: bool = False
    skip_model_warmup: bool = False
    forwarded_allow_ips: str = "*"
    cors_origin_regex: str = ""
    cors_allowed_origins: List[str] = Field(default_factory=list)
    trusted_proxies: List[str] = Field(
        default_factory=list,
        description="受信任的反向代理 CIDR 网段列表 (Single Source of Truth，必须由 config.yaml / config.{env}.yaml 显式配置)",
    )

    # 运行时内存密钥装配占位（统一由 lifespan 仅从 os.environ 环境变量注入，YAML 中严禁存放明文）
    jwt_secret: str = ""
    device_auth_key: str = ""
    auth_key: str = ""

    @model_validator(mode="before")
    @classmethod
    def _override_from_env(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if not data.get("jwt_secret"):
                jwt_val = (
                    os.getenv("VOICEAI_JWT_SECRET")
                    or os.getenv("SECURITY_JWT_SECRET")
                    or os.getenv("JWT_SECRET")
                )
                if jwt_val and jwt_val.strip():
                    data["jwt_secret"] = jwt_val.strip()
            if not data.get("device_auth_key"):
                dev_val = (
                    os.getenv("VOICEAI_DEVICE_AUTH_KEY")
                    or os.getenv("SECURITY_DEVICE_AUTH_KEY")
                    or os.getenv("DEVICE_AUTH_KEY")
                )
                if dev_val and dev_val.strip():
                    data["device_auth_key"] = dev_val.strip()
        return data

    @property
    def effective_jwt_secret(self) -> str:
        """用户端 JWT 签名密钥（若显式设置了 auth_key 则优先兼容单测，否则使用 jwt_secret）"""
        return self.auth_key or self.jwt_secret

    @property
    def effective_device_auth_key(self) -> str:
        """硬件端 WebSocket / OTA / Vision HMAC 鉴权密钥（若显式设置了 auth_key 则优先兼容单测，否则使用 device_auth_key）"""
        return self.auth_key or self.device_auth_key

    @field_validator("timezone_offset", mode="before")
    @classmethod
    def normalize_timezone_offset(cls, v: Any) -> str:
        if isinstance(v, (int, float)):
            return f"+{int(v)}" if v > 0 else str(int(v))
        return str(v)

    @property
    def timezone_offset_minutes(self) -> int:
        try:
            return int(self.timezone_offset) * 60
        except ValueError:
            return 480


class EndpointsConfig(BaseModel):
    """硬件对外网络网关映射端点（供 OTA 下发与 ESP32 主动通知拉流访问）"""
    websocket_url: str
    notify_base_url: str
    vision_url: str = ""

    @model_validator(mode="before")
    @classmethod
    def _override_from_env(cls, data: Any) -> Any:
        if isinstance(data, dict):
            env_map = {
                "websocket_url": ("VOICEAI_WEBSOCKET_URL",),
                "notify_base_url": ("VOICEAI_NOTIFY_BASE_URL",),
                "vision_url": ("VOICEAI_VISION_URL",),
            }
            for field, env_keys in env_map.items():
                for k in env_keys:
                    val = os.getenv(k)
                    if val is not None and str(val).strip():
                        data[field] = str(val).strip()
                        break
        return data

    @model_validator(mode="after")
    def _validate_endpoints(self) -> EndpointsConfig:
        for f in ("websocket_url", "notify_base_url"):
            val = getattr(self, f)
            if not val or not str(val).strip():
                raise ValueError(f"启动校验失败：未配置 endpoints.{f}！必须在配置文件中显式提供。")
        return self


class MailConfig(BaseModel):
    """全系统统一 SMTP 邮件投递基础设施配置（密码由 VOICEAI_SMTP_PASSWORD 注入）"""
    smtp_server: str
    smtp_port: int = 465
    ssl: bool = True
    account: str
    sender_name: str = "小灵智能硬件平台"

    @model_validator(mode="after")
    def _validate_mail(self) -> MailConfig:
        if not self.smtp_server or not str(self.smtp_server).strip():
            raise ValueError("启动校验失败：未配置 mail.smtp_server！必须在配置文件中显式提供。")
        if not self.account or not str(self.account).strip():
            raise ValueError("启动校验失败：未配置 mail.account！必须在配置文件中显式提供。")
        return self


class AzureAuthConfig(BaseModel):
    """Microsoft Entra ID 企业 SSO 客户端应用基础设施配置（未启用 SSO 时允许留空）"""
    tenant_id: str = ""
    client_id: str = ""
    redirect_uris: List[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_azure(self) -> AzureAuthConfig:
        clean_tenant = str(self.tenant_id or "").strip()
        clean_client = str(self.client_id or "").strip()
        if not clean_tenant and not clean_client:
            return self
        if not _TENANT_UUID_RE.match(clean_tenant):
            raise ValueError(
                f"启动校验失败：azure_auth.tenant_id 必须为合法的企业专属单租户 UUID (当前: '{clean_tenant}')！"
            )
        if not clean_client:
            raise ValueError("启动校验失败：未配置 azure_auth.client_id！必须在配置文件中显式提供。")
        return self


class AuthConfig(BaseModel):
    """管理台身份认证方式策略开关配置（至少需启用一种登录方式）"""
    password_enabled: bool = True
    microsoft_enabled: bool = True

    @model_validator(mode="after")
    def _validate_auth(self) -> AuthConfig:
        if not self.password_enabled and not self.microsoft_enabled:
            raise ValueError(
                "启动校验失败：auth.password_enabled 与 auth.microsoft_enabled 不能同时为 false，至少需启用一种管理台登录方式！"
            )
        return self


class MQTTConfig(BaseModel):
    """嵌入式与外部 MQTT 广播信令网关配置"""
    enabled: bool = False
    port: int = 2883
    bind: str = "0.0.0.0"
    external_endpoint: str = "127.0.0.1:2883"

    @model_validator(mode="before")
    @classmethod
    def _override_from_env(cls, data: Any) -> Any:
        if isinstance(data, dict):
            enabled_env = os.getenv("VOICEAI_MQTT_ENABLED")
            if enabled_env is not None and str(enabled_env).strip():
                data["enabled"] = str(enabled_env).strip().lower() in ("1", "true", "yes", "on")
            ext_env = os.getenv("VOICEAI_MQTT_EXTERNAL_ENDPOINT")
            if ext_env is not None and str(ext_env).strip():
                data["external_endpoint"] = str(ext_env).strip()
        return data

    @property
    def endpoint(self) -> str:
        """向后兼容属性"""
        return self.external_endpoint

    @model_validator(mode="after")
    def _validate_mqtt(self) -> MQTTConfig:
        if self.enabled:
            if not self.external_endpoint or not str(self.external_endpoint).strip():
                raise ValueError("启动校验失败：已启用 MQTT (mqtt.enabled=True)，但未配置 mqtt.external_endpoint！")
        return self


class GraylogConfig(BaseModel):
    """Graylog (GELF) 远程日志推送配置"""
    enabled: bool = False
    host: str = ""
    port: int = 12201
    protocol: str = "udp"
    env: str = "local"
    facility: str = "xiaoling-server"

    @model_validator(mode="after")
    def _validate_graylog(self) -> GraylogConfig:
        if self.enabled:
            if not self.host or not self.host.strip():
                raise ValueError("启动校验失败：已启用 Graylog (log.graylog.enabled=True)，但未配置 log.graylog.host！")
            if not self.port:
                raise ValueError("启动校验失败：已启用 Graylog (log.graylog.enabled=True)，但未配置 log.graylog.port！")
        return self


class LogConfig(BaseModel):
    log_level: str = "INFO"
    stdout: bool = True
    file_enabled: bool = True
    graylog: GraylogConfig = Field(default_factory=GraylogConfig)


class StorageSubdirStr(str):
    """存储子目录字符串类型：支持 str 与 .dir 属性读取"""

    @property
    def dir(self) -> str:
        return str(self)


def _coerce_storage_subdir(val: Any, default_dir: str) -> StorageSubdirStr:
    if isinstance(val, StorageSubdirStr):
        return val
    if isinstance(val, str):
        return StorageSubdirStr(val or default_dir)
    if isinstance(val, dict):
        return StorageSubdirStr(str(val.get("dir") or default_dir))
    dir_attr = getattr(val, "dir", None)
    if isinstance(dir_attr, str):
        return StorageSubdirStr(dir_attr or default_dir)
    return StorageSubdirStr(default_dir)


class StorageConfig(BaseModel):
    """小灵硬件平台存储与静态资源资产目录配置 (统一定义 root_dir + 单层扁平子目录名)"""
    root_dir: str
    chat: Any = Field(default_factory=lambda: StorageSubdirStr("chat"))
    notify: Any = Field(default_factory=lambda: StorageSubdirStr("notify"))
    firmware: Any = Field(default_factory=lambda: StorageSubdirStr("firmware"))
    models: Any = Field(default_factory=lambda: StorageSubdirStr("models"))
    assets: Any = Field(default_factory=lambda: StorageSubdirStr("assets"))
    mcp: Any = Field(default_factory=lambda: StorageSubdirStr("mcp"))
    log: Any = Field(default_factory=lambda: StorageSubdirStr("log"))

    @model_validator(mode="before")
    @classmethod
    def _resolve_root_dir_env(cls, data: Any) -> Any:
        if isinstance(data, dict):
            env_root = os.getenv("VOICEAI_STORAGE_ROOT_DIR") or os.getenv("STORAGE_ROOT_DIR")
            if env_root and env_root.strip():
                data["root_dir"] = env_root.strip()
            root_val = data.get("root_dir")
            if not root_val or not str(root_val).strip():
                raise ValueError(
                    "启动校验失败：未配置 storage.root_dir 宿主机通用存储根目录！必须在配置文件 (config.yaml) 或环境变量 (STORAGE_ROOT_DIR) 中显式提供。"
                )
        return data

    @field_validator(
        "chat",
        "notify",
        "firmware",
        "models",
        "assets",
        "mcp",
        "log",
        mode="before",
    )
    @classmethod
    def _normalize_subdir(cls, v: Any, info: Any) -> StorageSubdirStr:
        defaults = {
            "chat": "chat",
            "notify": "notify",
            "firmware": "firmware",
            "models": "models",
            "assets": "assets",
            "mcp": "mcp",
            "log": "log",
        }
        return _coerce_storage_subdir(v, defaults.get(info.field_name, ""))

    def resolve_subdir(self, sub_dir: str, ensure_exists: bool = False) -> str:
        target = sub_dir if os.path.isabs(sub_dir) else os.path.join(self.root_dir, sub_dir)
        if ensure_exists:
            real_target = os.path.realpath(target) if os.path.islink(target) else target
            os.makedirs(real_target, exist_ok=True)
        return target


class DatabaseConfig(BaseModel):
    """PostgreSQL 数据库连接与连接池配置（默认独立 Schema: xiaoling）"""
    host: str
    port: int = 5432
    user: str
    password: str = ""
    database: str
    schema_name: str = "xiaoling"
    min_pool_size: int = 2
    max_pool_size: int = 10

    @model_validator(mode="before")
    @classmethod
    def _override_from_env(cls, data: Any) -> Any:
        if isinstance(data, dict):
            env_map = {
                "host": ("VOICEAI_DB_HOST", "DB_HOST", "DATABASE_HOST"),
                "port": ("VOICEAI_DB_PORT", "DB_PORT", "DATABASE_PORT"),
                "user": ("VOICEAI_DB_USER", "DB_USER", "DATABASE_USER"),
                "password": ("VOICEAI_DB_PASSWORD", "DB_PASSWORD", "DATABASE_PASSWORD"),
                "database": ("VOICEAI_DB_NAME", "DB_NAME", "DATABASE_NAME"),
                "schema_name": ("VOICEAI_DB_SCHEMA", "DB_SCHEMA", "DATABASE_SCHEMA"),
            }
            for field, env_keys in env_map.items():
                for k in env_keys:
                    val = os.getenv(k)
                    if val is not None and str(val).strip():
                        data[field] = int(val) if field == "port" else str(val).strip()
                        break
            if not data.get("password") or not str(data.get("password")).strip():
                raise ValueError(
                    "启动校验失败：未配置数据库密码 (database.password)！必须在 secret 文件、环境变量 DB_PASSWORD 或配置中显式提供，严禁使用默认值。"
                )
            if not data.get("host") or not str(data.get("host")).strip():
                raise ValueError(
                    "启动校验失败：未配置数据库地址 (database.host)！必须在配置文件或环境变量 DB_HOST 中显式提供。"
                )
            if not data.get("user") or not str(data.get("user")).strip():
                raise ValueError(
                    "启动校验失败：未配置数据库用户 (database.user)！必须在配置文件或环境变量 DB_USER 中显式提供。"
                )
            if not data.get("database") or not str(data.get("database")).strip():
                raise ValueError(
                    "启动校验失败：未配置数据库名称 (database.database)！必须在配置文件或环境变量 DB_NAME 中显式提供。"
                )
        return data


class CharacterConfig(BaseModel):
    """智能体人设与控制指令配置（轻量运行时模型）"""
    prompt: str = ""
    ending_msg: str = "再见啦，有需要随时叫我哦"
    exit_commands: List[str] = Field(default_factory=lambda: ["退出", "关闭"])


class WakeupConfig(BaseModel):
    """唤醒与问候交互配置（轻量运行时模型）"""
    enable_greeting: bool = True
    enable_cache: bool = True
    response: str = "在呢，请随时吩咐我"
    words: List[str] = Field(
        default_factory=lambda: ["你好小智", "嘿你好呀", "你好小志", "小爱同学", "小智"]
    )


class ToolsConfig(BaseModel):
    """内置函数与工具调用配置（轻量运行时模型）"""
    timeout: int = 30
    functions: List[str] = Field(default_factory=lambda: ["handle_exit_intent"])


class SileroVADConfig(BaseModel):
    type: str = "silero"
    threshold: float = 0.5
    threshold_low: float = 0.2
    model_dir: str = ""
    min_silence_duration_ms: int = 500


class FunASRConfig(BaseModel):
    type: str = "fun_local"
    model_dir: str = ""
    output_dir: str = "output"
    language: str = "auto"


class OpenAILLMConfig(BaseModel):
    type: str = "openai"
    model_name: str = ""
    url: str = ""
    api_key: str = ""
    temperature: float = 1.0
    max_completion_tokens: int = 500
    top_p: float = 1.0
    frequency_penalty: float = 0.0


class TTSConfig(BaseModel):
    type: str = "azure"
    subscription_key: str = ""
    region: str = "eastasia"
    voice: str = "zh-CN-XiaoxiaoNeural"
    model_dir: str = ""
    device: str = "cpu"
    language: str = "ZH"
    speaker: str = "ZH"
    speed: float = 1.0
    output_format: str = "raw-16khz-16bit-mono-pcm"
    format: str = "pcm"
    output_dir: str = "output"
    volume: int = 50
    rate: int = 0
    pitch: int = 0
    timeout: int = 15
    audio_send_delay: int = 0
    enable_stop_notify: bool = False
    stop_notify_voice: str = "assets/tts_notify.mp3"


AzureTTSConfig = TTSConfig


class VoiceAIConfig(BaseModel):
    """XiaoLing 小灵强类型配置模型（纯净智能硬件语音网关配置）"""
    server: ServerConfig = Field(default_factory=ServerConfig)
    endpoints: EndpointsConfig = Field(
        default_factory=lambda: EndpointsConfig(
            websocket_url="ws://localhost:8010/dev/ws",
            notify_base_url="http://127.0.0.1:8010/pbl/notify",
        )
    )
    database: DatabaseConfig = Field(
        default_factory=lambda: DatabaseConfig(
            host="localhost",
            user="xiaoling",
            password="",
            database="xiaoling",
            schema_name="xiaoling",
        )
    )
    storage: StorageConfig = Field(
        default_factory=lambda: StorageConfig(
            root_dir="./storage"
        )
    )
    log: LogConfig = Field(default_factory=LogConfig)
    mqtt: MQTTConfig = Field(default_factory=MQTTConfig)
    device: DeviceConfig = Field(default_factory=DeviceConfig)
    mail: MailConfig = Field(
        default_factory=lambda: MailConfig(
            smtp_server="smtp.example.com",
            account="noreply@example.com",
            sender_name="小灵智能硬件平台",
        )
    )
    azure_auth: AzureAuthConfig = Field(
        default_factory=lambda: AzureAuthConfig(
            tenant_id="",
            client_id="",
        )
    )
    auth: AuthConfig = Field(default_factory=AuthConfig)

    @model_validator(mode="after")
    def _validate_auth_cross_rules(self) -> VoiceAIConfig:
        if not self.auth.password_enabled and self.auth.microsoft_enabled:
            if not str(self.azure_auth.tenant_id or "").strip() or not str(self.azure_auth.client_id or "").strip():
                raise ValueError(
                    "启动校验失败：已禁用邮箱密码登录 (auth.password_enabled=false)，但未配置 azure_auth.tenant_id 与 azure_auth.client_id！"
                )
        return self

    # 运行时 Agent 动态装配容器
    character: CharacterConfig = Field(default_factory=CharacterConfig)
    wakeup: WakeupConfig = Field(default_factory=WakeupConfig)
    tools: ToolsConfig = Field(default_factory=ToolsConfig)

    # 本地模型槽位
    vad: SileroVADConfig = Field(default_factory=SileroVADConfig)
    asr: FunASRConfig = Field(default_factory=FunASRConfig)
    llm: OpenAILLMConfig = Field(default_factory=OpenAILLMConfig)
    tts: AzureTTSConfig = Field(default_factory=AzureTTSConfig)

    def to_runtime_dict(self) -> Dict[str, Any]:
        """转换为单一小写规范键的运行时配置字典"""
        return self.model_dump()
