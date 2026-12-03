from __future__ import annotations

import asyncio
import io
import os
import sys
import time
from typing import Any, List, Mapping, Optional, Tuple

import psutil

# 确保全局离线脱机模式，禁止任何模型库联网探活或尝试自动更新
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("MODELSCOPE_OFFLINE", "1")
os.environ.setdefault("FUNASR_OFFLINE", "1")
os.environ.setdefault("HF_DATASETS_OFFLINE", "1")

from config.logger import get_logger
from config.settings import get_project_dir
from core.ai.providers.asr.base import BaseASRProvider
from core.ai.providers.asr.dto.dto import InterfaceType
from core.ai.providers.asr.utils import lang_tag_filter
from core.ai.providers.engine_pool import local_engine_pool
from core.ai.providers.registry import register_local_provider
from core.ai.providers.spec import ProviderSpec

logger = get_logger(__name__)

MAX_RETRIES = 2
RETRY_DELAY = 1.0


class _CaptureOutput:
    def __enter__(self) -> "_CaptureOutput":
        self._output = io.StringIO()
        self._original_stdout = sys.stdout
        sys.stdout = self._output
        return self

    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> None:
        sys.stdout = self._original_stdout
        output = self._output.getvalue()
        self._output.close()
        if output:
            logger.info(output.strip())


def _load_funasr_model(model_dir: str) -> Any:
    if not os.path.isdir(model_dir):
        raise FileNotFoundError(f"SenseVoice 本地模型目录不存在: {model_dir}")
    from funasr import AutoModel

    with _CaptureOutput():
        return AutoModel(
            model=model_dir,
            vad_kwargs={"max_single_segment_time": 30000},
            disable_update=True,
            hub="hf",
        )


@register_local_provider("asr", ("sensevoice", "funasr"))
class SenseVoiceASRProvider(BaseASRProvider):
    """FunASR SenseVoiceSmall 本地语音与情绪识别提供者（享元权重共享 + 异步线程池推理）"""

    def __init__(
        self,
        config: Mapping[str, Any] | ProviderSpec,
        delete_audio_file: bool = True,
    ) -> None:
        super().__init__()
        if isinstance(config, ProviderSpec):
            spec = config
        else:
            spec = ProviderSpec.from_dict(config, default_model_type="asr")

        self.provider_id = spec.provider_id
        cfg = spec.config_payload

        min_mem_bytes = 2 * 1024 * 1024 * 1024
        try:
            total_mem = psutil.virtual_memory().total
            if total_mem < min_mem_bytes:
                logger.error(
                    f"可用内存不足2G，当前仅有 {total_mem / (1024 * 1024):.2f} MB，可能无法启动 FunASR"
                )
        except RuntimeError as e:
            logger.warning(f"获取系统内存信息失败，跳过 FunASR 内存检测: {e}")

        self.interface_type = InterfaceType.LOCAL
        raw_model_dir = spec.model_dir or str(
            cfg.get("model_dir") or "models/SenseVoiceSmall"
        )
        if not os.path.isabs(raw_model_dir):
            raw_model_dir = os.path.join(get_project_dir(), raw_model_dir)
        self.model_dir = raw_model_dir

        raw_output_dir = spec.output_dir or str(cfg.get("output_dir") or "tmp/")
        if not os.path.isabs(raw_output_dir):
            raw_output_dir = os.path.join(get_project_dir(), raw_output_dir)
        self.output_dir = raw_output_dir
        self.language = str(cfg.get("language") or "zh")
        self.delete_audio_file = delete_audio_file

        os.makedirs(self.output_dir, exist_ok=True)
        cache_key = f"asr:sensevoice:{os.path.realpath(self.model_dir)}"
        self.model = local_engine_pool.get_or_load(
            cache_key, lambda: _load_funasr_model(self.model_dir)
        )

    @classmethod
    def from_spec(
        cls, spec: ProviderSpec, *, delete_audio_file: bool = True
    ) -> "SenseVoiceASRProvider":
        return cls(spec, delete_audio_file=delete_audio_file)

    async def speech_to_text(
        self,
        opus_data: List[bytes],
        session_id: str,
        artifacts: Optional[BaseASRProvider.AudioArtifacts] = None,
    ) -> Tuple[Optional[Any], Optional[str]]:
        retry_count = 0
        while retry_count < MAX_RETRIES:
            try:
                if artifacts is None:
                    return "", None

                start_time = time.monotonic()
                result = await asyncio.to_thread(
                    self.model.generate,
                    input=artifacts.pcm_bytes,
                    cache={},
                    language=self.language,
                    use_itn=True,
                    batch_size_s=60,
                )
                text = lang_tag_filter(result[0]["text"])
                logger.debug(
                    f"SenseVoice 识别耗时: {time.monotonic() - start_time:.3f}s | 结果: {text['content']}"
                )
                return text, artifacts.file_path

            except OSError as e:
                retry_count += 1
                if retry_count >= MAX_RETRIES:
                    logger.error(
                        f"SenseVoice 识别失败（已重试 {retry_count} 次）: {e}",
                        exc_info=True,
                    )
                    raise
                logger.warning(
                    f"SenseVoice 识别异常，正在重试（{retry_count}/{MAX_RETRIES}）: {e}"
                )
                await asyncio.sleep(RETRY_DELAY)
            except Exception as e:
                logger.error(f"SenseVoice 识别失败: {e}", exc_info=True)
                raise
        return "", None

    async def test_connection(self) -> str:
        t0 = time.monotonic()
        silence_pcm = b"\x00\x00" * 8000  # 0.5s 16kHz 16-bit PCM
        await asyncio.to_thread(
            self.model.generate,
            input=silence_pcm,
            cache={},
            language=self.language,
            use_itn=True,
            batch_size_s=60,
        )
        cost_ms = (time.monotonic() - t0) * 1000.0
        return f"SenseVoice 本地 ASR 引擎自检正常 ({cost_ms:.1f}ms)"
