from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Type, TypeVar

T = TypeVar("T")

# 云端按接口兼容协议路由注册表: model_type -> protocol_lower -> ProviderClass (用于 LLM / VLM)
CLOUD_PROTOCOL_REGISTRY: Dict[str, Dict[str, Type[Any]]] = {}
CLOUD_PROTOCOL_DISPLAY: Dict[str, List[str]] = {}

# 云端按厂商标识路由注册表: model_type -> brand_lower -> ProviderClass (用于 TTS / ASR / S2S / VAD)
CLOUD_BRAND_REGISTRY: Dict[str, Dict[str, Type[Any]]] = {}
CLOUD_BRAND_DISPLAY: Dict[str, List[str]] = {}

# 本地按引擎标识路由注册表: model_type -> engine_lower -> ProviderClass (用于本地 VAD / ASR / TTS 等)
LOCAL_ENGINE_REGISTRY: Dict[str, Dict[str, Type[Any]]] = {}
LOCAL_ENGINE_DISPLAY: Dict[str, List[str]] = {}


def register_cloud_protocol_provider(
    model_type: str, protocols: Sequence[str]
) -> Callable[[Type[T]], Type[T]]:
    """注册按兼容接口协议 (api_protocol) 分发的云端模型驱动（如 OpenAI / Claude / Gemini）"""
    mt = model_type.strip().lower()

    def _decorator(cls: Type[T]) -> Type[T]:
        bucket = CLOUD_PROTOCOL_REGISTRY.setdefault(mt, {})
        disp = CLOUD_PROTOCOL_DISPLAY.setdefault(mt, [])
        for proto in protocols:
            clean = proto.strip()
            if not clean:
                continue
            bucket[clean.lower()] = cls
            if clean.isascii() and clean not in disp:
                disp.append(clean)
        return cls

    return _decorator


def register_cloud_brand_provider(
    model_type: str, brands: Sequence[str]
) -> Callable[[Type[T]], Type[T]]:
    """注册按厂商标识 (brand_name) 分发的云端模型驱动（如 Azure / Volcengine / Aliyun / OpenAI）"""
    mt = model_type.strip().lower()

    def _decorator(cls: Type[T]) -> Type[T]:
        bucket = CLOUD_BRAND_REGISTRY.setdefault(mt, {})
        disp = CLOUD_BRAND_DISPLAY.setdefault(mt, [])
        for brand in brands:
            clean = brand.strip()
            if not clean:
                continue
            bucket[clean.lower()] = cls
            if clean.isascii() and clean not in disp:
                disp.append(clean)
        return cls

    return _decorator


def register_local_provider(
    model_type: str, engines: Sequence[str]
) -> Callable[[Type[T]], Type[T]]:
    """注册本地离线推理模型驱动（如 silero / sensevoice / melo / sherpa / kokoro）"""
    mt = model_type.strip().lower()

    def _decorator(cls: Type[T]) -> Type[T]:
        bucket = LOCAL_ENGINE_REGISTRY.setdefault(mt, {})
        disp = LOCAL_ENGINE_DISPLAY.setdefault(mt, [])
        for eng in engines:
            clean = eng.strip()
            if not clean:
                continue
            bucket[clean.lower()] = cls
            if clean not in disp:
                disp.append(clean)
        return cls

    return _decorator


def resolve_local_engine_class(
    model_type: str,
    *,
    model_name: str = "",
    model_dir: Optional[str] = None,
    config_payload: Optional[Mapping[str, Any]] = None,
) -> Optional[Type[Any]]:
    """
    解析本地模型对应的驱动类（零 driver_name 数据库列依赖）：
    1. 若 config_payload 显式指定了 "engine"，优先精确匹配；
    2. 否则在 model_name / basename(model_dir) 中按已注册引擎关键字匹配（如 Silero / SenseVoice / Melo）。
    """
    mt = (model_type or "").strip().lower()
    bucket = LOCAL_ENGINE_REGISTRY.get(mt, {})
    if not bucket:
        return None

    if isinstance(config_payload, Mapping):
        explicit_eng = str(config_payload.get("engine") or "").strip().lower()
        if explicit_eng:
            return bucket.get(explicit_eng)

    dir_base = os.path.basename(model_dir.rstrip("/\\")) if model_dir else ""
    haystack = " ".join([model_name or "", dir_base]).lower()
    for eng_key in sorted(bucket.keys(), key=len, reverse=True):
        if eng_key in haystack:
            return bucket[eng_key]
    return None
