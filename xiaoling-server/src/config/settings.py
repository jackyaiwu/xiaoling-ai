from __future__ import annotations

import os
import yaml
from config.schema import VoiceAIConfig


def get_project_dir() -> str:
    """获取 xiaoling-server 项目根目录"""
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if os.path.basename(base) == "src":
        base = os.path.dirname(base)
    return base + "/"


def _resolve_storage_dir(
    config: VoiceAIConfig | dict | None,
    field_name: str,
    default_subdir: str,
    *,
    env_var: str | None = None,
    ensure_exists: bool = False,
    allow_abs_without_root: bool = False,
    missing_error: str | None = None,
) -> str:
    """通用存储子目录解析器（统一处理 VoiceAIConfig / dict / 环境变量，未配置 storage.root_dir 时立即抛出 RuntimeError）"""
    if isinstance(config, VoiceAIConfig):
        attr_val = getattr(config.storage, field_name, default_subdir)
        subdir = (getattr(attr_val, "dir", str(attr_val)) or default_subdir)
        if allow_abs_without_root and os.path.isabs(subdir):
            if ensure_exists:
                os.makedirs(subdir, exist_ok=True)
            return subdir
        if config.storage.root_dir:
            return config.storage.resolve_subdir(subdir, ensure_exists=ensure_exists)
    elif config and isinstance(config, dict):
        storage_cfg = config.get("storage", {})
        root_dir = storage_cfg.get("root_dir")
        raw_cfg = storage_cfg.get(field_name, default_subdir)
        subdir = (
            raw_cfg.get("dir", default_subdir)
            if isinstance(raw_cfg, dict)
            else (raw_cfg or default_subdir)
        )
        if allow_abs_without_root and subdir and os.path.isabs(subdir):
            if ensure_exists:
                os.makedirs(subdir, exist_ok=True)
            return subdir
        if root_dir:
            target = subdir if os.path.isabs(subdir) else os.path.join(root_dir, subdir)
            if ensure_exists:
                os.makedirs(target, exist_ok=True)
            return target

    if env_var:
        env_dir = os.getenv(env_var)
        if env_dir:
            if ensure_exists:
                os.makedirs(env_dir, exist_ok=True)
            return env_dir

    raise RuntimeError(missing_error or f"未配置 storage.root_dir 宿主机存储目录，无法定位 {field_name} 目录")


def get_assets_dir(config: VoiceAIConfig | dict | None = None) -> str:
    """获取静态音频资产目录路径（从 storage.root_dir + storage.assets 拼接获取）"""
    return _resolve_storage_dir(
        config,
        "assets",
        "assets",
        env_var="VOICEAI_ASSETS_DIR",
        missing_error="未配置 storage.root_dir 宿主机存储目录，无法定位 assets 资产目录",
    )


def get_chat_dir(config: VoiceAIConfig | dict | None = None) -> str:
    """获取实时语音对话音频落盘目录路径（从 storage.root_dir + storage.chat 拼接获取）"""
    return _resolve_storage_dir(
        config,
        "chat",
        "chat",
        env_var="VOICEAI_CHAT_DIR",
        ensure_exists=True,
    )


def is_chat_auto_delete(config: VoiceAIConfig | dict | None = None) -> bool:
    """判断实时语音对话音频在推流完成后是否自动清理（严格遵循配置 device.chat_auto_delete，禁止代码隐式兜底）"""
    if isinstance(config, VoiceAIConfig):
        return bool(config.device.chat_auto_delete)
    if config and isinstance(config, dict):
        device_cfg = config.get("device", {})
        if isinstance(device_cfg, dict) and "chat_auto_delete" in device_cfg:
            return bool(device_cfg["chat_auto_delete"])
    raise ValueError("未配置 device.chat_auto_delete！请在配置文件中显式指定。")


def get_notify_dir(config: VoiceAIConfig | dict | None = None) -> str:
    """获取设备主动通知音频落盘目录路径（从 storage.root_dir + storage.notify 拼接获取）"""
    return _resolve_storage_dir(
        config,
        "notify",
        "notify",
        env_var="VOICEAI_NOTIFY_DIR",
        ensure_exists=True,
    )


def get_firmware_dir(config: VoiceAIConfig | dict | None = None) -> str:
    """获取 OTA 固件存储目录路径（从 storage.root_dir + storage.firmware 拼接获取）"""
    return _resolve_storage_dir(
        config,
        "firmware",
        "firmware",
        env_var="VOICEAI_FIRMWARE_DIR",
        ensure_exists=True,
        allow_abs_without_root=True,
    )


def get_log_dir(config: VoiceAIConfig | dict | None = None) -> str:
    """获取日志文件目录路径（从 storage.root_dir + storage.log 拼接获取）"""
    return _resolve_storage_dir(
        config,
        "log",
        "log",
        env_var="VOICEAI_LOG_DIR",
    )


def _load_env_file_if_present(env_file_path: str) -> None:
    """
    轻量加载 .secrets.env 文件至 os.environ（仅当进程环境变量中尚未注入该 Key 时生效）。
    在 Dev (Docker Compose env_file) 与 Prd (AKS Key Vault Secret envFrom) 中，容器启动时已由外部注入 os.environ；
    在 Local 裸机运行时，通过同构的 secrets.env 文件注入 os.environ，从而让三套环境 100% 走同一套环境变量读取逻辑，无任何 local 特殊代码分支。
    """
    if not os.path.isfile(env_file_path):
        return
    with open(env_file_path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            if key and key not in os.environ:
                os.environ[key] = val


def _deep_merge(base: dict, override: dict) -> dict:
    """递归深度合并 override 字典到 base 字典中"""
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def get_config_dir() -> str:
    """获取 xiaoling-server/config 统一配置与机密目录"""
    return os.path.join(get_project_dir(), "config")


def load_typed_config(config_path: str | None = None) -> VoiceAIConfig:
    """
    配置加载与两层合并机制（统一从 config/ 目录读取）：
    1. 基础全量配置：config/config.yaml（Full Set 非机密公共基线）
    2. 环境增量配置：config/config.{APP_ENV}.yaml（当存在对应环境增量文件时自动深度合并覆盖）
    3. 统一机密注入：所有敏感机密（VOICEAI_DB_PASSWORD、VOICEAI_JWT_SECRET 等）统一从 os.environ 读取；
       若进程未由容器编排器预先注入，则自动加载 config/secrets.{APP_ENV}.env（或 config/secrets.local.env）。
    """
    config_dir = get_config_dir()
    yaml_path = config_path or os.path.join(config_dir, "config.yaml")
    raw = {}
    if os.path.exists(yaml_path):
        with open(yaml_path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

    # 确定当前环境（从环境变量 APP_ENV 读取，未设置时默认 local）
    app_env = (os.getenv("APP_ENV") or "local").strip().lower()

    # 统一加载同构机密文件（若容器已通过 AKS Key Vault / Docker Compose env_file 注入则跳过已有键）
    for candidate_secret_file in (
        os.path.join(config_dir, f"secrets.{app_env}.env"),
        os.path.join(config_dir, "secrets.local.env"),
    ):
        _load_env_file_if_present(candidate_secret_file)

    # 自动合并对应环境专属配置（当存在 config/config.{app_env}.yaml 时深度合并覆盖，严禁在代码中按环境自动篡改配置值）
    if not config_path and app_env not in ("local", "default"):
        env_yaml_path = os.path.join(config_dir, f"config.{app_env}.yaml")
        if os.path.exists(env_yaml_path):
            with open(env_yaml_path, "r", encoding="utf-8") as f:
                loaded_env = yaml.safe_load(f) or {}
                if isinstance(loaded_env, dict):
                    _deep_merge(raw, loaded_env)

    typed_cfg = VoiceAIConfig.model_validate(raw)
    return typed_cfg


def load_config(config_path: str | None = None) -> dict:
    """加载标准化运行时配置字典并确保临时目录存在"""
    typed_cfg = load_typed_config(config_path)
    runtime_dict = typed_cfg.to_runtime_dict()

    # 仅创建本地临时会话目录 tmp
    project_dir = get_project_dir()
    os.makedirs(os.path.join(project_dir, "tmp"), exist_ok=True)

    return runtime_dict
