from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional

from config.schema import VoiceAIConfig

SUPPORTED_MODEL_TYPES = frozenset({"vad", "asr", "llm", "tts", "vlm", "s2s"})
PROTOCOL_REQUIRED_TYPES = frozenset({"llm", "vlm"})
_SAFE_LOCAL_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._\-]{1,128}$")


def validate_local_model_subdir(base_models_dir: str, model_dir_name: str) -> str:
    """校验本地模型子目录名，阻断 ../ 路径穿越与符号链接逃逸，防止反序列化任意外部文件 (NEW-06)"""
    clean_name = (model_dir_name or "").strip()
    if (
        not clean_name
        or clean_name in (".", "..")
        or ".." in clean_name
        or "/" in clean_name
        or "\\" in clean_name
        or not _SAFE_LOCAL_MODEL_NAME_RE.match(clean_name)
    ):
        raise ValueError(
            f"安全拦截：本地模型目录名称 '{model_dir_name}' 包含非法字符或路径穿越序列"
        )

    real_base = os.path.realpath(os.path.abspath(base_models_dir))
    real_target = os.path.realpath(os.path.join(real_base, clean_name))
    if (
        os.path.commonpath([real_base, real_target]) != real_base
        or real_target == real_base
    ):
        raise ValueError(
            f"安全拦截：本地模型路径越出受控模型根目录 ({model_dir_name})"
        )
    return os.path.join(base_models_dir, clean_name)


def _resolve_storage_dirs(
    system_config: Optional[VoiceAIConfig | Mapping[str, Any]] = None,
    root_dir: Optional[str] = None,
) -> tuple[str, str]:
    if isinstance(system_config, VoiceAIConfig):
        resolved_root = root_dir or system_config.storage.root_dir
        models_dir = str(system_config.storage.models or "models")
        chat_dir = str(system_config.storage.chat or "chat")
    elif isinstance(system_config, Mapping):
        storage_cfg = system_config.get("storage")
        if isinstance(storage_cfg, Mapping):
            resolved_root = root_dir or str(storage_cfg.get("root_dir") or "")
            models_dir = str(storage_cfg.get("models") or "models")
            chat_dir = str(storage_cfg.get("chat") or "chat")
        else:
            resolved_root = root_dir or ""
            models_dir = "models"
            chat_dir = "chat"
    else:
        resolved_root = root_dir or ""
        models_dir = "models"
        chat_dir = "chat"

    base_models_dir = (
        models_dir
        if os.path.isabs(models_dir)
        else os.path.join(resolved_root, models_dir)
    )
    base_chat_dir = (
        chat_dir
        if os.path.isabs(chat_dir)
        else os.path.join(resolved_root, chat_dir)
    )
    return base_models_dir, base_chat_dir


@dataclass(frozen=True)
class ProviderSpec:
    """跨 6 大模型类别 (VAD/ASR/LLM/TTS/VLM/S2S) 的统一标准化模型运行时规格"""

    model_type: str
    is_local: bool = False
    provider_id: Optional[str] = None
    name: str = ""
    brand_name: Optional[str] = None
    api_protocol: Optional[str] = None
    model_name: str = ""
    api_url: str = ""
    api_key: str = ""
    config_payload: Dict[str, Any] = field(default_factory=dict)
    model_dir: Optional[str] = None
    output_dir: Optional[str] = None
    is_default: bool = True

    @classmethod
    def from_dict(
        cls,
        raw: Mapping[str, Any],
        *,
        default_model_type: Optional[str] = None,
        system_config: Optional[VoiceAIConfig | Mapping[str, Any]] = None,
        root_dir: Optional[str] = None,
        validate_local_path: bool = False,
    ) -> "ProviderSpec":
        if isinstance(raw, ProviderSpec):
            return raw

        mt = str(raw.get("model_type") or default_model_type or "").strip().lower()
        if not mt:
            raise ValueError("ProviderSpec 缺少必需的 model_type")

        raw_cfg = raw.get("config_payload")
        payload: Dict[str, Any] = dict(raw_cfg) if isinstance(raw_cfg, Mapping) else {}

        # 兼容直接传入单层运行时配置字典（如单元测试或静态 config["llm"] / config["tts"]）
        if not raw_cfg:
            reserved = {
                "id",
                "provider_id",
                "name",
                "model_type",
                "model_type_id",
                "provider_brand_id",
                "brand_name",
                "api_protocol_id",
                "api_protocol",
                "model_name",
                "is_local",
                "api_url",
                "api_key",
                "config_payload",
                "is_active",
                "is_default",
                "created_at",
                "created_by",
                "updated_at",
                "updated_by",
            }
            for k, v in raw.items():
                if k not in reserved:
                    payload.setdefault(k, v)

        if "is_local" in raw and raw["is_local"] is not None:
            is_local = bool(raw["is_local"])
        else:
            # 静态配置字典自动识别：含 model_dir 或无云端地址的 vad/asr/melo 视为本地模型
            has_model_dir = bool(raw.get("model_dir") or payload.get("model_dir"))
            has_cloud_creds = bool(
                raw.get("api_url")
                or raw.get("url")
                or raw.get("api_key")
                or raw.get("subscription_key")
            )
            is_local = has_model_dir or (mt in ("vad", "asr") and not has_cloud_creds)

        raw_pid = raw.get("provider_id") if raw.get("provider_id") is not None else raw.get("id")
        provider_id = str(raw_pid).strip() if raw_pid is not None and str(raw_pid).strip() else None

        name = str(raw.get("name") or "").strip()
        model_name = str(
            raw.get("model_name")
            or payload.get("model_name")
            or payload.get("voice")
            or ""
        ).strip()

        brand_raw = raw.get("brand_name") or payload.get("brand_name") or payload.get("provider")
        brand_name = str(brand_raw).strip() if brand_raw else None

        proto_raw = raw.get("api_protocol") or payload.get("api_protocol")
        api_protocol = str(proto_raw).strip() if proto_raw else None
        if not is_local and mt in PROTOCOL_REQUIRED_TYPES and not api_protocol:
            api_protocol = "OpenAI"
        if not is_local and mt == "tts" and not brand_name:
            if raw.get("subscription_key") or payload.get("subscription_key") or payload.get("region"):
                brand_name = "Azure"
        if not is_local and mt == "s2s" and not brand_name:
            brand_name = "OpenAI"

        api_url = str(
            raw.get("api_url")
            or payload.get("api_url")
            or payload.get("url")
            or payload.get("base_url")
            or ""
        ).strip()
        if not api_url and not is_local and mt == "tts" and (brand_name or "").lower() == "azure":
            region = str(payload.get("region") or "eastasia").strip()
            api_url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"

        api_key = str(
            raw.get("api_key")
            or payload.get("api_key")
            or payload.get("subscription_key")
            or ""
        ).strip()

        base_models_dir, base_chat_dir = _resolve_storage_dirs(
            system_config=system_config, root_dir=root_dir
        )

        model_dir: Optional[str] = None
        if is_local:
            explicit_mdir = raw.get("model_dir") or payload.get("model_dir")
            if explicit_mdir and str(explicit_mdir).strip():
                raw_mdir = str(explicit_mdir).strip()
                if validate_local_path and (system_config is not None or root_dir is not None):
                    real_base = os.path.realpath(os.path.abspath(base_models_dir))
                    candidate = (
                        raw_mdir
                        if os.path.isabs(raw_mdir)
                        else os.path.join(real_base, raw_mdir)
                    )
                    real_target = os.path.realpath(candidate)
                    if os.path.commonpath([real_base, real_target]) != real_base:
                        raise ValueError(
                            f"安全拦截：model_dir '{raw_mdir}' 越出受控模型根目录"
                        )
                    model_dir = candidate
                else:
                    model_dir = (
                        raw_mdir
                        if os.path.isabs(raw_mdir) or not base_models_dir
                        else os.path.join(base_models_dir, raw_mdir)
                    )
            elif model_name:
                if validate_local_path and (system_config is not None or root_dir is not None):
                    model_dir = validate_local_model_subdir(base_models_dir, model_name)
                elif base_models_dir:
                    model_dir = os.path.join(base_models_dir, model_name)

        output_dir = str(
            raw.get("output_dir")
            or payload.get("output_dir")
            or (base_chat_dir if base_chat_dir else "tmp/")
        ).strip()

        return cls(
            model_type=mt,
            is_local=is_local,
            provider_id=provider_id,
            name=name,
            brand_name=brand_name,
            api_protocol=api_protocol,
            model_name=model_name,
            api_url=api_url,
            api_key=api_key,
            config_payload=payload,
            model_dir=model_dir,
            output_dir=output_dir,
            is_default=bool(raw.get("is_default", True)),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "name": self.name,
            "model_type": self.model_type,
            "is_local": self.is_local,
            "brand_name": self.brand_name,
            "api_protocol": self.api_protocol,
            "model_name": self.model_name,
            "api_url": self.api_url,
            "api_key": self.api_key,
            "config_payload": dict(self.config_payload),
            "model_dir": self.model_dir,
            "output_dir": self.output_dir,
            "is_default": self.is_default,
        }
