from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Mapping, Optional

import numpy as np
import onnxruntime

from config.logger import get_logger
from config.settings import get_project_dir
from core.ai.providers.engine_pool import local_engine_pool
from core.ai.providers.registry import register_local_provider
from core.ai.providers.spec import ProviderSpec
from core.ai.providers.vad.base import BaseVADProvider

logger = get_logger(__name__)


def _load_silero_onnx_session(model_path: str) -> onnxruntime.InferenceSession:
    if not os.path.exists(model_path):
        raise FileNotFoundError(f"SileroVAD 本地 ONNX 模型文件不存在: {model_path}")
    opts = onnxruntime.SessionOptions()
    opts.inter_op_num_threads = 1
    opts.intra_op_num_threads = 1
    return onnxruntime.InferenceSession(
        model_path, providers=["CPUExecutionProvider"], sess_options=opts
    )


@register_local_provider("vad", ("silero",))
class SileroVADProvider(BaseVADProvider):
    """基于 ONNX Runtime 的本地低延迟 SileroVAD 提供者（共享只读计算图 + 单会话隔离隐状态）"""

    def __init__(
        self,
        config: Mapping[str, Any] | ProviderSpec,
        *,
        provider_id: Optional[str] = None,
    ) -> None:
        if isinstance(config, ProviderSpec):
            spec = config
        else:
            spec = ProviderSpec.from_dict(config, default_model_type="vad")

        self.provider_id = provider_id or spec.provider_id
        cfg = spec.config_payload

        raw_model_dir = spec.model_dir or str(cfg.get("model_dir") or "models/snakers4_silero-vad")
        if not os.path.isabs(raw_model_dir):
            raw_model_dir = os.path.join(get_project_dir(), raw_model_dir)
        self.model_dir = raw_model_dir
        self.model_path = os.path.join(
            raw_model_dir, "src", "silero_vad", "data", "silero_vad.onnx"
        )

        cache_key = f"vad:silero:{os.path.realpath(self.model_path)}"
        self.session: onnxruntime.InferenceSession = local_engine_pool.get_or_load(
            cache_key, lambda: _load_silero_onnx_session(self.model_path)
        )

        threshold = cfg.get("threshold", 0.5)
        threshold_low = cfg.get("threshold_low", 0.2)
        min_silence_duration_ms = cfg.get("min_silence_duration_ms", 500)

        self.vad_threshold = float(threshold) if threshold not in (None, "") else 0.5
        self.vad_threshold_low = float(threshold_low) if threshold_low not in (None, "") else 0.2
        self.silence_threshold_ms = (
            int(min_silence_duration_ms) if min_silence_duration_ms not in (None, "") else 500
        )
        self.frame_window_threshold = 3
        logger.info(
            f"SileroVAD 就绪: dir={self.model_dir}, threshold={self.vad_threshold}, "
            f"silence_ms={self.silence_threshold_ms}"
        )

    @classmethod
    def from_spec(cls, spec: ProviderSpec) -> "SileroVADProvider":
        return cls(spec)

    def _init_connection_state(self, conn: Any) -> None:
        if getattr(conn, "_vad_state", None) is None:
            conn._vad_state = np.zeros((2, 1, 128), dtype=np.float32)
        if getattr(conn, "_vad_context", None) is None:
            conn._vad_context = np.zeros((1, 64), dtype=np.float32)

    def release_conn_resources(self, conn: Any) -> None:
        conn._vad_state = None
        conn._vad_context = None

    def is_vad(self, conn: Any, pcm_frame: bytes) -> bool:
        if conn.client_listen_mode == "manual":
            return True

        try:
            self._init_connection_state(conn)
            conn.client_audio_buffer.extend(pcm_frame)

            client_have_voice = False
            while len(conn.client_audio_buffer) >= 512 * 2:
                chunk = bytes(conn.client_audio_buffer[: 512 * 2])
                del conn.client_audio_buffer[: 512 * 2]

                audio_int16 = np.frombuffer(chunk, dtype=np.int16)
                audio_float32 = audio_int16.astype(np.float32) / 32768.0
                audio_input = np.concatenate(
                    [conn._vad_context, audio_float32.reshape(1, -1)], axis=1
                ).astype(np.float32)

                ort_inputs = {
                    "input": audio_input,
                    "state": conn._vad_state,
                    "sr": np.array(16000, dtype=np.int64),
                }
                out, state = self.session.run(None, ort_inputs)

                conn._vad_state = state
                conn._vad_context = audio_input[:, -64:]
                speech_prob = float(out.item())

                if speech_prob >= self.vad_threshold:
                    is_voice = True
                elif speech_prob <= self.vad_threshold_low:
                    is_voice = False
                else:
                    is_voice = conn.last_is_voice

                conn.last_is_voice = is_voice
                conn.client_voice_window.append(is_voice)
                client_have_voice = (
                    conn.client_voice_window.count(True) >= self.frame_window_threshold
                )

                if conn.client_have_voice and not client_have_voice:
                    stop_duration = time.time() * 1000 - conn.vad_last_voice_time
                    if stop_duration >= self.silence_threshold_ms:
                        conn.client_voice_stop = True
                        conn.last_vad_latency_ms = int(stop_duration)
                if client_have_voice:
                    conn.client_have_voice = True
                    conn.vad_last_voice_time = time.time() * 1000

            return client_have_voice
        except Exception as e:
            logger.error(f"SileroVAD 音频帧处理异常: {e}")
            return False

    async def test_connection(self) -> str:
        def _probe() -> float:
            t0 = time.monotonic()
            dummy_in = np.zeros((1, 512 + 64), dtype=np.float32)
            dummy_state = np.zeros((2, 1, 128), dtype=np.float32)
            out, _ = self.session.run(
                None,
                {
                    "input": dummy_in,
                    "state": dummy_state,
                    "sr": np.array(16000, dtype=np.int64),
                },
            )
            _ = float(out.item())
            return (time.monotonic() - t0) * 1000.0

        cost_ms = await asyncio.to_thread(_probe)
        return f"SileroVAD 本地 ONNX 引擎自检正常 ({cost_ms:.2f}ms)"
