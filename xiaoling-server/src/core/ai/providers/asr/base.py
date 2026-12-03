from __future__ import annotations

import asyncio
import os
import queue
import shutil
import threading
import time
import traceback
import uuid
import wave
from abc import ABC, abstractmethod
from typing import Any, List, NamedTuple, Optional, Sequence, Tuple

from config.logger import get_logger
from core.ai.providers.asr.dto.dto import InterfaceType
from core.ai.providers.spec import ProviderSpec
from core.utils.util import remove_punctuation_and_length

logger = get_logger(__name__)

MAX_ASR_UTTERANCE_FRAMES = 1000  # 单句最大累积约 60 秒 (60ms/帧)，防止持续静音/长按导致内存膨胀 (SEC-26)


class BaseASRProvider(ABC):
    """实时/分段语音识别 (ASR) 统一异步抽象基类（支持本地与云端驱动及主备自动 Failover）"""

    provider_id: Optional[str] = None

    def __init__(self) -> None:
        self.interface_type = InterfaceType.NON_STREAM
        self.output_dir: str = "tmp/"
        self.delete_audio_file: bool = True
        self._fallback_providers: List["BaseASRProvider"] = []

    @classmethod
    @abstractmethod
    def from_spec(
        cls, spec: ProviderSpec, *, delete_audio_file: bool = True
    ) -> "BaseASRProvider":
        """根据标准化 ProviderSpec 构建实例"""

    def set_fallbacks(self, fallbacks: Sequence["BaseASRProvider"]) -> None:
        self._fallback_providers = list(fallbacks)

    async def open_audio_channels(self, conn: Any) -> None:
        existing_thread = getattr(conn, "asr_priority_thread", None)
        if existing_thread is None or not existing_thread.is_alive():
            conn.asr_priority_thread = threading.Thread(
                target=self.asr_text_priority_thread, args=(conn,), daemon=True
            )
            conn.asr_priority_thread.start()

    def asr_text_priority_thread(self, conn: Any) -> None:
        while not conn.stop_event.is_set():
            try:
                message = conn.asr_audio_queue.get(timeout=1)
                handler = getattr(conn, "on_audio_message", None)
                if handler is None:
                    from features.device.voice.handlers.receiveAudioHandle import (
                        handleAudioMessage,
                    )

                    coro = handleAudioMessage(conn, message)
                else:
                    coro = handler(message)
                future = asyncio.run_coroutine_threadsafe(coro, conn.loop)
                future.result()
            except queue.Empty:
                continue
            except Exception as e:
                logger.error(f"处理ASR音频失败: {e}, 堆栈: {traceback.format_exc()}")
                continue

    async def receive_audio(
        self, conn: Any, pcm_frame: bytes, audio_have_voice: bool
    ) -> None:
        if len(conn.asr_audio) < MAX_ASR_UTTERANCE_FRAMES:
            conn.asr_audio.append(pcm_frame)
        elif conn.client_listen_mode != "manual":
            conn.client_voice_stop = True

        if conn.client_listen_mode != "manual":
            if not audio_have_voice and not conn.client_have_voice:
                conn.asr_audio = conn.asr_audio[-10:]
                return

            if (
                conn.asr.interface_type != InterfaceType.STREAM
                and conn.client_voice_stop
                and not getattr(conn, "_is_processing_asr", False)
            ):
                conn._is_processing_asr = True
                pcm_bytes = b"".join(conn.asr_audio)
                conn.reset_audio_states()
                try:
                    if len(pcm_bytes) > 1920 * 15:
                        await self.handle_voice_stop(conn, [pcm_bytes])
                finally:
                    conn._is_processing_asr = False

    async def handle_voice_stop(
        self, conn: Any, asr_audio_task: List[bytes]
    ) -> None:
        """处理语音停止并调用底层 ASR 识别（自动兼容主备切换）"""
        try:
            total_start_time = time.monotonic()
            asr_result = await self.speech_to_text_wrapper(
                asr_audio_task, conn.session_id
            )

            if isinstance(asr_result, Exception):
                logger.error(f"ASR识别失败: {asr_result}")
                raw_text: Any = ""
            else:
                raw_text, _ = asr_result

            if isinstance(raw_text, dict):
                user_emotion = (raw_text.get("emotion") or "neutral").lower()
                conn.current_emotion = user_emotion
                if raw_text.get("language"):
                    logger.info(f"识别语言: {raw_text['language']}")
                logger.info(
                    f"[ASR_USER_EMOTION] 捕获用户人声情绪: {user_emotion} (原始标签: {raw_text.get('raw_emotion', 'none')})"
                )
                if raw_text.get("content"):
                    logger.info(f"识别文本: {raw_text['content']}")
                enhanced_text = raw_text.get("content", "")
                content_for_length_check = enhanced_text
            else:
                if raw_text:
                    logger.info(f"识别文本: {raw_text}")
                enhanced_text = raw_text or ""
                content_for_length_check = enhanced_text

            total_time = time.monotonic() - total_start_time
            logger.debug(f"ASR处理耗时: {total_time:.3f}s")

            text_len, _ = remove_punctuation_and_length(content_for_length_check)
            if text_len > 0:
                vad_ms = getattr(conn, "last_vad_latency_ms", None)
                conn.last_vad_latency_ms = None
                asr_ms = int(total_time * 1000)
                pre_stage_sec = (
                    asr_ms + (vad_ms if isinstance(vad_ms, int) else 0)
                ) / 1000.0
                trace_id = conn.new_trace_id()
                conn.trace_start_time = time.time() - pre_stage_sec
                if hasattr(conn, "session") and hasattr(conn.session, "turn_metrics"):
                    tm = conn.session.turn_metrics
                    tm.asr_latency_ms = asr_ms
                    if isinstance(vad_ms, int):
                        tm.vad_latency_ms = vad_ms
                    tm.turn_origin_monotonic = time.monotonic() - pre_stage_sec
                user_emo_str = (
                    f" [情绪: {conn.current_emotion}]"
                    if getattr(conn, "current_emotion", None)
                    else ""
                )
                logger.info(
                    f"[{trace_id}] [RECV_USER_VOICE] 用户语音识别完成: '{enhanced_text}'{user_emo_str} (ASR耗时: {total_time:.3f}s)"
                )
                on_asr_result = getattr(conn, "on_asr_result", None)
                if on_asr_result is not None:
                    await on_asr_result(enhanced_text)
                else:
                    from features.device.voice.handlers.receiveAudioHandle import (
                        startToChat,
                    )

                    await startToChat(conn, enhanced_text)
        except Exception as e:
            logger.error(f"处理语音停止失败: {e}")
            logger.debug(f"异常详情: {traceback.format_exc()}")

    async def close(self) -> None:
        for fb in self._fallback_providers:
            try:
                await fb.close()
            except Exception:
                pass

    class AudioArtifacts(NamedTuple):
        pcm_frames: List[bytes]
        pcm_bytes: bytes
        file_path: Optional[str]
        temp_path: Optional[str] = None

    def save_audio_to_file(self, pcm_data: List[bytes], session_id: str) -> str:
        module_name = self.__class__.__name__.lower()
        os.makedirs(self.output_dir, exist_ok=True)
        file_name = f"asr_{module_name}_{session_id}_{uuid.uuid4()}.wav"
        file_path = os.path.join(self.output_dir, file_name)
        with wave.open(file_path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"".join(pcm_data))
        return file_path

    async def speech_to_text_wrapper(
        self, pcm_data: List[bytes], session_id: str
    ) -> Tuple[Optional[Any], Optional[str]]:
        file_path: Optional[str] = None
        try:
            combined_pcm_data = b"".join(pcm_data)
            if not getattr(self, "delete_audio_file", True):
                free_space = await asyncio.to_thread(
                    lambda: shutil.disk_usage(self.output_dir).free
                )
                if free_space < len(combined_pcm_data) * 2:
                    raise OSError("磁盘空间不足")
                file_path = await asyncio.to_thread(
                    self.save_audio_to_file, pcm_data, session_id
                )

            artifacts = (
                None
                if len(combined_pcm_data) == 0
                else BaseASRProvider.AudioArtifacts(
                    pcm_frames=pcm_data,
                    pcm_bytes=combined_pcm_data,
                    file_path=file_path,
                    temp_path=None,
                )
            )

            chain: List[BaseASRProvider] = [self, *self._fallback_providers]
            last_err: Optional[Exception] = None
            for idx, candidate in enumerate(chain):
                try:
                    text, _ = await candidate.speech_to_text(
                        pcm_data, session_id, artifacts
                    )
                    return text, file_path
                except Exception as cand_err:
                    last_err = cand_err
                    if idx + 1 < len(chain):
                        logger.warning(
                            f"[ASR_FAILOVER] 主 ASR ({candidate.__class__.__name__}) 识别异常，切换备选 ASR: {cand_err}"
                        )
            if last_err is not None:
                logger.error(f"全部 ASR 候选识别失败: {last_err}")
            return None, None
        except Exception as e:
            logger.error(f"语音识别失败: {e}")
            return None, None
        finally:
            try:
                if (
                    getattr(self, "delete_audio_file", True)
                    and file_path
                    and os.path.exists(file_path)
                ):
                    await asyncio.to_thread(os.remove, file_path)
            except Exception as e:
                logger.error(f"文件清理失败: {e}")

    @abstractmethod
    async def speech_to_text(
        self,
        opus_data: List[bytes],
        session_id: str,
        artifacts: Optional[AudioArtifacts] = None,
    ) -> Tuple[Optional[Any], Optional[str]]:
        """将单句音频转换为文本（或包含情绪/语言标签的字典）"""

    @abstractmethod
    async def test_connection(self) -> str:
        """执行连通性或本地算子推理探活校验"""
