from __future__ import annotations

from typing import Any, Dict

from config.logger import get_logger
from config.settings import is_chat_auto_delete
from core.ai.providers.asr.base import BaseASRProvider
from core.ai.providers.factory import (
    create_asr_provider,
    create_llm_provider,
    create_tts_provider,
    create_vad_provider,
)
from core.ai.providers.tts.base import BaseTTSProvider

logger = get_logger(__name__)


def initialize_modules(
    config: Dict[str, Any],
    init_vad: bool = False,
    init_asr: bool = False,
    init_llm: bool = False,
    init_tts: bool = False,
) -> Dict[str, Any]:
    """基于统一 ProviderFactory 初始化核心 AI 组件（零硬编码驱动依赖，支持多候选主备容灾）"""
    modules: Dict[str, Any] = {}
    candidates_map = config.get("model_candidates") or {}

    if init_tts and config.get("tts"):
        tts_instance = initialize_tts(config)
        modules["tts"] = tts_instance
        logger.info(f"初始化组件: tts 成功 ({tts_instance.__class__.__name__})")

    if init_llm and config.get("llm"):
        llm_cfg = config["llm"]
        llm_cands = candidates_map.get("llm")
        llm_instance = create_llm_provider(
            llm_cfg, candidates=llm_cands, system_config=config
        )
        modules["llm"] = llm_instance
        logger.info(f"初始化组件: llm 成功 ({llm_instance.__class__.__name__})")

    if init_vad and config.get("vad"):
        vad_instance = create_vad_provider(config["vad"], system_config=config)
        modules["vad"] = vad_instance
        logger.info(f"初始化组件: vad 成功 ({vad_instance.__class__.__name__})")

    if init_asr and config.get("asr"):
        asr_instance = initialize_asr(config)
        modules["asr"] = asr_instance
        logger.info(f"初始化组件: asr 成功 ({asr_instance.__class__.__name__})")

    return modules


def initialize_tts(config: Dict[str, Any]) -> BaseTTSProvider:
    tts_cfg = config.get("tts") or {}
    if not tts_cfg:
        raise ValueError("缺少 TTS 模型运行时配置")
    auto_delete = is_chat_auto_delete(config)
    candidates_map = config.get("model_candidates") or {}
    return create_tts_provider(
        tts_cfg,
        candidates=candidates_map.get("tts"),
        delete_audio_file=auto_delete,
        system_config=config,
    )


def initialize_asr(config: Dict[str, Any]) -> BaseASRProvider:
    asr_cfg = config.get("asr") or {}
    if not asr_cfg:
        raise ValueError("缺少 ASR 模型运行时配置")
    auto_delete = is_chat_auto_delete(config)
    candidates_map = config.get("model_candidates") or {}
    asr_inst = create_asr_provider(
        asr_cfg,
        candidates=candidates_map.get("asr"),
        delete_audio_file=auto_delete,
        system_config=config,
    )
    logger.info("ASR 模块初始化完成")
    return asr_inst
