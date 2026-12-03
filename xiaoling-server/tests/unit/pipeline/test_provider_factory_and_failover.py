from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock

import pytest

from core.ai.providers.asr.base import BaseASRProvider
from core.ai.providers.engine_pool import LocalEnginePool
from core.ai.providers.factory import (
    create_llm_provider,
    create_provider,
    create_s2s_provider,
    create_tts_provider,
    create_vlm_provider,
    validate_provider_spec,
)
from core.ai.providers.failover import run_async_with_failover
from core.ai.providers.llm.base import BaseLLMProvider
from core.ai.providers.llm.openai_compat import FailoverLLMProvider, OpenAICompatibleLLM
from core.ai.providers.s2s.openai_realtime import OpenAIRealtimeS2SProvider
from core.ai.providers.spec import ProviderSpec
from core.ai.providers.tts.azure import AzureTTSProvider
from core.ai.providers.tts.base import BaseTTSProvider
from core.ai.providers.vlm.openai_compat import OpenAICompatibleVLM


def test_factory_dispatches_cloud_categories_without_driver_name():
    llm = create_provider(
        {
            "provider_id": "p-llm-1",
            "model_type": "llm",
            "is_local": False,
            "brand_name": "DeepSeek",
            "api_protocol": "OpenAI",
            "model_name": "deepseek-chat",
            "api_url": "https://api.deepseek.com",
            "api_key": "sk-test",
        }
    )
    assert isinstance(llm, OpenAICompatibleLLM)
    assert llm.provider_id == "p-llm-1"

    vlm = create_vlm_provider(
        {
            "provider_id": "p-vlm-1",
            "model_type": "vlm",
            "is_local": False,
            "brand_name": "Azure",
            "api_protocol": "OpenAI",
            "model_name": "gpt-5.6-luna",
            "api_url": "https://example.openai.azure.com/openai/v1",
            "api_key": "sk-vlm",
        }
    )
    assert isinstance(vlm, OpenAICompatibleVLM)
    assert vlm.provider_id == "p-vlm-1"

    tts = create_tts_provider(
        {
            "provider_id": "p-tts-1",
            "model_type": "tts",
            "is_local": False,
            "brand_name": "Azure",
            "model_name": "zh-CN-XiaoxiaoNeural",
            "api_url": "https://eastasia.tts.speech.microsoft.com/cognitiveservices/v1",
            "api_key": "sub-key",
        }
    )
    assert isinstance(tts, AzureTTSProvider)
    assert tts.voice == "zh-CN-XiaoxiaoNeural"

    s2s = create_s2s_provider(
        {
            "provider_id": "p-s2s-1",
            "model_type": "s2s",
            "is_local": False,
            "brand_name": "Azure",
            "model_name": "gpt-realtime-2.1-mini",
            "api_url": "wss://example.openai.azure.com/openai/v1/realtime",
            "api_key": "s2s-key",
        }
    )
    assert isinstance(s2s, OpenAIRealtimeS2SProvider)
    assert s2s.provider_id == "p-s2s-1"


def test_validate_provider_spec_rejects_unimplemented_protocol_brand_and_local_engine():
    with pytest.raises(ValueError, match="暂未内置 LLM 兼容协议"):
        validate_provider_spec(
            {
                "model_type": "llm",
                "is_local": False,
                "brand_name": "Anthropic",
                "api_protocol": "Anthropic",
                "model_name": "claude-sonnet",
                "api_url": "https://api.anthropic.com",
                "api_key": "sk-ant",
            }
        )

    with pytest.raises(ValueError, match="未找到厂商"):
        validate_provider_spec(
            {
                "model_type": "tts",
                "is_local": False,
                "brand_name": "UnknownVendor",
                "model_name": "v1",
                "api_url": "https://tts.example.com",
                "api_key": "sk-tts",
            }
        )

    with pytest.raises(ValueError, match="未找到本地 VAD 模型"):
        validate_provider_spec(
            {
                "name": "unknown_vad_weights",
                "model_type": "vad",
                "is_local": True,
                "model_name": "unknown_vad_weights",
            }
        )


def test_local_model_resolves_by_model_name_not_display_name(tmp_path):
    """本地模型按 model_name 定位目录与驱动，name 仅作为用户自定义展示名称"""
    spec = validate_provider_spec(
        {
            "name": "本地中文语音识别",
            "model_type": "asr",
            "is_local": True,
            "brand_name": "Local",
            "model_name": "SenseVoiceSmall",
        },
        system_config={"storage": {"root_dir": str(tmp_path)}},
    )
    assert spec.name == "本地中文语音识别"
    assert spec.model_name == "SenseVoiceSmall"
    assert spec.model_dir is not None and spec.model_dir.endswith("SenseVoiceSmall")

    # 仅 name 包含关键字但 model_name 不匹配时，不应误命中驱动
    with pytest.raises(ValueError, match="未找到本地 ASR 模型"):
        validate_provider_spec(
            {
                "name": "SenseVoiceSmall",
                "model_type": "asr",
                "is_local": True,
                "brand_name": "Local",
                "model_name": "custom_unknown_dir",
            },
            system_config={"storage": {"root_dir": str(tmp_path)}},
        )


def test_local_engine_pool_thread_safe_single_initialization():
    pool = LocalEnginePool()
    load_count = 0
    count_lock = threading.Lock()

    def _heavy_loader() -> dict:
        nonlocal load_count
        time.sleep(0.03)
        with count_lock:
            load_count += 1
        return {"weights": "loaded"}

    results: List[dict] = []
    res_lock = threading.Lock()

    def _worker() -> None:
        eng = pool.get_or_load("asr:sensevoice:/models/SenseVoiceSmall", _heavy_loader)
        with res_lock:
            results.append(eng)

    threads = [threading.Thread(target=_worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert load_count == 1
    assert len(results) == 8
    assert all(r is results[0] for r in results)


def test_failover_llm_provider_switches_to_backup_on_primary_failure():
    class _BrokenLLM(BaseLLMProvider):
        provider_id = "llm-primary-broken"

        @classmethod
        def from_spec(cls, spec: ProviderSpec) -> "_BrokenLLM":
            return cls()

        def response(self, session_id: str, dialogue: List[Dict[str, Any]], **kwargs: Any):
            raise RuntimeError("Primary LLM 503 Service Unavailable")
            yield ""  # pragma: no cover

        async def test_connection(self) -> str:
            raise RuntimeError("down")

    class _HealthyBackupLLM(BaseLLMProvider):
        provider_id = "llm-backup-healthy"

        @classmethod
        def from_spec(cls, spec: ProviderSpec) -> "_HealthyBackupLLM":
            return cls()

        def response(self, session_id: str, dialogue: List[Dict[str, Any]], **kwargs: Any):
            yield "来自备选"
            yield "模型的回复"

        def get_and_clear_session_usage(self, session_id: str) -> Dict[str, int]:
            return {"input_tokens": 12, "output_tokens": 8, "total_tokens": 20}

        async def test_connection(self) -> str:
            return "ok"

    failover_llm = FailoverLLMProvider([_BrokenLLM(), _HealthyBackupLLM()])
    assert failover_llm.provider_id == "llm-primary-broken"

    tokens = list(failover_llm.response("sess-1", [{"role": "user", "content": "hi"}]))
    assert "".join(tokens) == "来自备选模型的回复"
    # 自动切换后 provider_id 应更新为实际生成回复的备选模型 ID
    assert failover_llm.provider_id == "llm-backup-healthy"
    assert failover_llm.get_and_clear_session_usage("sess-1")["output_tokens"] == 8

    # 验证 create_llm_provider 传入多候选时自动返回 FailoverLLMProvider
    multi = create_llm_provider(
        {
            "provider_id": "p1",
            "model_type": "llm",
            "is_local": False,
            "api_protocol": "OpenAI",
            "model_name": "m1",
            "api_url": "https://api.openai.com/v1",
            "api_key": "k1",
        },
        candidates=[
            {
                "provider_id": "p1",
                "model_type": "llm",
                "is_local": False,
                "api_protocol": "OpenAI",
                "model_name": "m1",
                "api_url": "https://api.openai.com/v1",
                "api_key": "k1",
            },
            {
                "provider_id": "p2",
                "model_type": "llm",
                "is_local": False,
                "api_protocol": "OpenAI",
                "model_name": "m2",
                "api_url": "https://api.deepseek.com",
                "api_key": "k2",
            },
        ],
    )
    assert isinstance(multi, FailoverLLMProvider)


@pytest.mark.asyncio
async def test_vlm_tts_and_asr_failover_chains(tmp_path):
    # 1. VLM run_async_with_failover 主备切换
    attempts: List[str] = []

    class _MockVLM:
        def __init__(self, spec: ProviderSpec):
            self.spec = spec
            self.closed = False

        async def analyze_image(self, question: str, b64: str) -> str:
            attempts.append(self.spec.name)
            if self.spec.name == "primary-vlm":
                raise RuntimeError("VLM RateLimit 429")
            return f"识别成功({self.spec.name}): {question}"

        async def close(self) -> None:
            self.closed = True

    res = await run_async_with_failover(
        [
            {"name": "primary-vlm", "model_type": "vlm", "is_local": False, "model_name": "v1"},
            {"name": "backup-vlm", "model_type": "vlm", "is_local": False, "model_name": "v2"},
        ],
        lambda spec: _MockVLM(spec),
        lambda prov, _: prov.analyze_image("这是什么", "ZmFrZQ=="),
        task_name="TestVision",
    )
    assert res == "识别成功(backup-vlm): 这是什么"
    assert attempts == ["primary-vlm", "backup-vlm"]

    # 2. TTS BaseTTSProvider fallback 链切换
    class _StubTTS(BaseTTSProvider):
        def __init__(self, should_fail: bool):
            super().__init__({"timeout": 5, "output_dir": str(tmp_path)}, delete_audio_file=True)
            self.should_fail = should_fail
            self.audio_file_type = "pcm"

        @classmethod
        def from_spec(cls, spec: ProviderSpec, *, delete_audio_file: bool = True):
            return cls(False)

        async def text_to_speak(self, text: str, output_file: Optional[str] = None):
            if self.should_fail:
                raise RuntimeError("Primary TTS timeout")
            return b"\x01\x02" * 960

        async def test_connection(self) -> str:
            return "ok"

    primary_tts = _StubTTS(should_fail=True)
    backup_tts = _StubTTS(should_fail=False)
    primary_tts.set_fallbacks([backup_tts])

    import asyncio
    synth = await asyncio.to_thread(
        primary_tts._generate_audio_bytes_with_retry, "你好", "你好"
    )
    assert synth is not None
    assert synth == b"\x01\x02" * 960
    await primary_tts.close()

    # 3. ASR BaseASRProvider fallback 链切换
    class _StubASR(BaseASRProvider):
        def __init__(self, should_fail: bool, reply: str):
            super().__init__()
            self.output_dir = str(tmp_path)
            self.delete_audio_file = True
            self.should_fail = should_fail
            self.reply = reply

        @classmethod
        def from_spec(cls, spec: ProviderSpec, *, delete_audio_file: bool = True):
            return cls(False, "")

        async def speech_to_text(self, opus_data, session_id, artifacts=None):
            if self.should_fail:
                raise RuntimeError("Primary ASR crashed")
            return self.reply, None

        async def test_connection(self) -> str:
            return "ok"

    primary_asr = _StubASR(should_fail=True, reply="")
    backup_asr = _StubASR(should_fail=False, reply="备选ASR转写成功")
    primary_asr.set_fallbacks([backup_asr])

    text, _ = await primary_asr.speech_to_text_wrapper([b"\x00\x01" * 1600], "sess-asr")
    assert text == "备选ASR转写成功"
    await primary_asr.close()
