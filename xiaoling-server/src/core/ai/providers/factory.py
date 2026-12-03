from __future__ import annotations

from typing import Any, List, Mapping, Optional, Sequence, Type

# 导入各分类内置实现以完成装饰器自动注册
from core.ai.providers.asr.base import BaseASRProvider
from core.ai.providers.asr.sensevoice import SenseVoiceASRProvider  # noqa: F401
from core.ai.providers.llm.base import BaseLLMProvider
from core.ai.providers.llm.openai_compat import (  # noqa: F401
    FailoverLLMProvider,
    OpenAICompatibleLLM,
)
from core.ai.providers.registry import (
    CLOUD_BRAND_DISPLAY,
    CLOUD_BRAND_REGISTRY,
    CLOUD_PROTOCOL_DISPLAY,
    CLOUD_PROTOCOL_REGISTRY,
    LOCAL_ENGINE_DISPLAY,
    resolve_local_engine_class,
)
from core.ai.providers.s2s.base import BaseS2SProvider
from core.ai.providers.s2s.openai_realtime import OpenAIRealtimeS2SProvider  # noqa: F401
from core.ai.providers.spec import (
    PROTOCOL_REQUIRED_TYPES,
    SUPPORTED_MODEL_TYPES,
    ProviderSpec,
)
from core.ai.providers.tts.azure import AzureTTSProvider  # noqa: F401
from core.ai.providers.tts.base import BaseTTSProvider
from core.ai.providers.tts.melo import MeloTTSProvider  # noqa: F401
from core.ai.providers.vad.base import BaseVADProvider
from core.ai.providers.vad.silero import SileroVADProvider  # noqa: F401
from core.ai.providers.vlm.base import BaseVLMProvider
from core.ai.providers.vlm.openai_compat import OpenAICompatibleVLM  # noqa: F401


def get_supported_cloud_protocols(model_type: str) -> List[str]:
    return list(CLOUD_PROTOCOL_DISPLAY.get(model_type.strip().lower(), []))


def get_supported_cloud_brands(model_type: str) -> List[str]:
    return list(CLOUD_BRAND_DISPLAY.get(model_type.strip().lower(), []))


def get_supported_local_engines(model_type: str) -> List[str]:
    return list(LOCAL_ENGINE_DISPLAY.get(model_type.strip().lower(), []))


def _resolve_provider_class(spec: ProviderSpec) -> Type[Any]:
    mt = spec.model_type.strip().lower()
    if mt not in SUPPORTED_MODEL_TYPES:
        raise ValueError(
            f"不支持的模型类型 [{spec.model_type}]，当前已支持: {', '.join(sorted(SUPPORTED_MODEL_TYPES))}"
        )

    if spec.is_local:
        cls = resolve_local_engine_class(
            mt,
            model_name=spec.model_name,
            model_dir=spec.model_dir,
            config_payload=spec.config_payload,
        )
        if cls is None:
            supported_local = get_supported_local_engines(mt)
            hint = (
                f"已支持本地引擎标识: {', '.join(supported_local)}（可通过模型标识包含关键字或在 config_payload 指定 \"engine\"）"
                if supported_local
                else f"当前后端暂未内置 [{mt.upper()}] 类别的本地离线驱动"
            )
            raise ValueError(
                f"未找到本地 {mt.upper()} 模型 [{spec.model_name or spec.name or '未命名'}] 对应的驱动实现；{hint}"
            )
        return cls

    if mt in PROTOCOL_REQUIRED_TYPES:
        proto = (spec.api_protocol or "").strip()
        if not proto:
            raise ValueError(f"{mt.upper()} 云端模型必须指定兼容接口协议 (api_protocol)")
        cls = CLOUD_PROTOCOL_REGISTRY.get(mt, {}).get(proto.lower())
        if cls is None:
            raise ValueError(
                f"当前后端暂未内置 {mt.upper()} 兼容协议 [{proto}] 的驱动，已支持: "
                f"{', '.join(get_supported_cloud_protocols(mt))}"
            )
        return cls

    brand = (spec.brand_name or "").strip()
    if not brand:
        raise ValueError(f"{mt.upper()} 云端模型必须指定所属厂商 (brand_name)")
    cls = CLOUD_BRAND_REGISTRY.get(mt, {}).get(brand.lower())
    if cls is None:
        supported_brands = get_supported_cloud_brands(mt)
        hint = (
            f"已支持厂商: {', '.join(supported_brands)}"
            if supported_brands
            else f"当前后端暂未内置云端 {mt.upper()} 厂商驱动"
        )
        raise ValueError(f"未找到厂商 [{brand}] 对应的云端 {mt.upper()} 驱动；{hint}")
    return cls


def validate_provider_spec(
    raw: ProviderSpec | Mapping[str, Any],
    *,
    system_config: Any = None,
) -> ProviderSpec:
    """在保存或测试模型配置时前置校验是否有已注册的底层 Provider 驱动"""
    spec = (
        raw
        if isinstance(raw, ProviderSpec)
        else ProviderSpec.from_dict(raw, system_config=system_config)
    )
    _resolve_provider_class(spec)
    return spec


def _as_spec(
    raw: ProviderSpec | Mapping[str, Any],
    default_type: str,
    system_config: Any = None,
) -> ProviderSpec:
    if isinstance(raw, ProviderSpec):
        return raw
    return ProviderSpec.from_dict(
        raw, default_model_type=default_type, system_config=system_config
    )


def create_vad_provider(
    provider: ProviderSpec | Mapping[str, Any],
    *,
    system_config: Any = None,
) -> BaseVADProvider:
    spec = _as_spec(provider, "vad", system_config=system_config)
    cls = _resolve_provider_class(spec)
    return cls.from_spec(spec)


def create_asr_provider(
    provider: ProviderSpec | Mapping[str, Any],
    *,
    candidates: Optional[Sequence[ProviderSpec | Mapping[str, Any]]] = None,
    delete_audio_file: bool = True,
    system_config: Any = None,
) -> BaseASRProvider:
    all_specs = (
        [_as_spec(c, "asr", system_config=system_config) for c in candidates]
        if candidates
        else [_as_spec(provider, "asr", system_config=system_config)]
    )
    primary_spec = all_specs[0]
    primary_cls = _resolve_provider_class(primary_spec)
    primary_inst: BaseASRProvider = primary_cls.from_spec(
        primary_spec, delete_audio_file=delete_audio_file
    )
    if len(all_specs) > 1:
        fallbacks: List[BaseASRProvider] = []
        for fb_spec in all_specs[1:]:
            fb_cls = _resolve_provider_class(fb_spec)
            fallbacks.append(
                fb_cls.from_spec(fb_spec, delete_audio_file=delete_audio_file)
            )
        primary_inst.set_fallbacks(fallbacks)
    return primary_inst


def create_llm_provider(
    provider: ProviderSpec | Mapping[str, Any],
    *,
    candidates: Optional[Sequence[ProviderSpec | Mapping[str, Any]]] = None,
    system_config: Any = None,
) -> BaseLLMProvider:
    all_specs = (
        [_as_spec(c, "llm", system_config=system_config) for c in candidates]
        if candidates
        else [_as_spec(provider, "llm", system_config=system_config)]
    )
    instances: List[BaseLLMProvider] = []
    for spec in all_specs:
        cls = _resolve_provider_class(spec)
        instances.append(cls.from_spec(spec))
    if len(instances) == 1:
        return instances[0]
    return FailoverLLMProvider(instances)


def create_vlm_provider(
    provider: ProviderSpec | Mapping[str, Any],
    *,
    system_config: Any = None,
) -> BaseVLMProvider:
    spec = _as_spec(provider, "vlm", system_config=system_config)
    cls = _resolve_provider_class(spec)
    return cls.from_spec(spec)


def create_tts_provider(
    provider: ProviderSpec | Mapping[str, Any],
    *,
    candidates: Optional[Sequence[ProviderSpec | Mapping[str, Any]]] = None,
    delete_audio_file: bool = True,
    system_config: Any = None,
) -> BaseTTSProvider:
    all_specs = (
        [_as_spec(c, "tts", system_config=system_config) for c in candidates]
        if candidates
        else [_as_spec(provider, "tts", system_config=system_config)]
    )
    primary_spec = all_specs[0]
    primary_cls = _resolve_provider_class(primary_spec)
    primary_inst: BaseTTSProvider = primary_cls.from_spec(
        primary_spec, delete_audio_file=delete_audio_file
    )
    if len(all_specs) > 1:
        fallbacks: List[BaseTTSProvider] = []
        for fb_spec in all_specs[1:]:
            fb_cls = _resolve_provider_class(fb_spec)
            fallbacks.append(
                fb_cls.from_spec(fb_spec, delete_audio_file=delete_audio_file)
            )
        primary_inst.set_fallbacks(fallbacks)
    return primary_inst


def create_s2s_provider(
    provider: ProviderSpec | Mapping[str, Any],
    *,
    system_config: Any = None,
) -> BaseS2SProvider:
    spec = _as_spec(provider, "s2s", system_config=system_config)
    cls = _resolve_provider_class(spec)
    return cls.from_spec(spec)


def create_provider(
    provider: ProviderSpec | Mapping[str, Any],
    *,
    system_config: Any = None,
) -> Any:
    """跨 6 大模型类别的通用工厂入口（用于管理后台连通性测试等通用调度）"""
    spec = (
        provider
        if isinstance(provider, ProviderSpec)
        else ProviderSpec.from_dict(provider, system_config=system_config)
    )
    mt = spec.model_type.strip().lower()
    if mt == "vad":
        return create_vad_provider(spec, system_config=system_config)
    if mt == "asr":
        return create_asr_provider(spec, system_config=system_config)
    if mt == "llm":
        return create_llm_provider(spec, system_config=system_config)
    if mt == "vlm":
        return create_vlm_provider(spec, system_config=system_config)
    if mt == "tts":
        return create_tts_provider(spec, system_config=system_config)
    if mt == "s2s":
        return create_s2s_provider(spec, system_config=system_config)
    raise ValueError(f"不支持的模型类型: {spec.model_type}")
