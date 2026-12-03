from __future__ import annotations

import asyncio
import math
import os
import queue
import re
import threading
import time
import traceback
import uuid
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Callable, List, Mapping, Optional, Sequence

from config.logger import get_logger
from core.ai.providers.spec import ProviderSpec
from core.ai.providers.tts.dto.dto import (
    ContentType,
    InterfaceType,
    SentenceType,
    TTSMessageDTO,
)
from core.utils import opus_encoder_utils, textUtils
from core.utils.tts import MarkdownCleaner, convert_percentage_to_range
from core.utils.util import audio_bytes_to_data_stream, audio_to_data_stream

logger = get_logger(__name__)

MAX_TTS_RETRY = 3


class BaseTTSProvider(ABC):
    """
    语音合成 (TTS) 统一抽象基类（支持本地与云端驱动、会话级流式分句编解码及主备自动 Failover）。
    新增任意 TTS 模型仅需继承本类并实现 `from_spec`、`text_to_speak` 与 `test_connection`。
    """

    provider_id: Optional[str] = None
    TTS_PARAM_CONFIG: list = []

    def __init__(
        self, config: Mapping[str, Any], delete_audio_file: bool = True
    ) -> None:
        self.interface_type = InterfaceType.NON_STREAM
        self.conn: Any = None
        self.delete_audio_file = delete_audio_file
        self.audio_file_type = "wav"
        self.output_dir = str(config.get("output_dir") or "tmp/")
        if self.output_dir:
            try:
                os.makedirs(self.output_dir, exist_ok=True)
            except OSError:
                self.output_dir = "tmp/output"
                os.makedirs(self.output_dir, exist_ok=True)
        self.timeout = float(config.get("timeout", 15))
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("timeout must be a positive finite number")

        self.tts_text_queue: queue.Queue = queue.Queue(maxsize=256)
        self.tts_audio_queue: queue.Queue = queue.Queue(maxsize=1500)
        self.tts_audio_first_sentence = True
        self.current_sentence_id: Optional[str] = None
        self.opus_encoder: Any = None
        self.tts_priority_thread: Optional[threading.Thread] = None
        self.audio_play_priority_thread: Optional[threading.Thread] = None
        self._closed_event = threading.Event()
        self._fallback_providers: List["BaseTTSProvider"] = []
        self._last_synth_file_type: Optional[str] = None

        raw_words = config.get("correct_words", [])
        self.correct_words = {}
        if isinstance(raw_words, list):
            for item in raw_words:
                if isinstance(item, str):
                    parts = item.split("|", 1)
                    if len(parts) == 2:
                        self.correct_words[parts[0]] = parts[1]

        if self.correct_words:
            sorted_keys = sorted(self.correct_words.keys(), key=len, reverse=True)
            pattern_str = "|".join(re.escape(k) for k in sorted_keys)
            self._correct_words_pattern: Optional[re.Pattern] = re.compile(pattern_str)
        else:
            self._correct_words_pattern = None

        self.tts_text_buff: List[str] = []
        self.punctuations = ("。", "？", "?", "！", "!", "；", ";", "：")
        self.first_sentence_punctuations = (
            "，",
            "~",
            "、",
            ",",
            "。",
            "？",
            "?",
            "！",
            "!",
            "；",
            ";",
            "：",
        )
        self.tts_stop_request = False
        self.processed_chars = 0
        self.is_first_sentence = True

    @classmethod
    @abstractmethod
    def from_spec(
        cls, spec: ProviderSpec, *, delete_audio_file: bool = True
    ) -> "BaseTTSProvider":
        """根据标准化 ProviderSpec 构建实例"""

    def set_fallbacks(self, fallbacks: Sequence["BaseTTSProvider"]) -> None:
        self._fallback_providers = list(fallbacks)

    def warmup(self) -> None:
        """执行模型预热（由本地离线 TTS 提供商按需重写）"""
        return None

    def generate_filename(self, extension: Optional[str] = None) -> str:
        if extension is None:
            extension = (
                f".{self.audio_file_type}"
                if getattr(self, "audio_file_type", None)
                else ".wav"
            )
        return os.path.join(
            self.output_dir,
            f"tts-{datetime.now().date()}@{uuid.uuid4().hex}{extension}",
        )

    def handle_opus(self, opus_data: bytes) -> None:
        logger.debug(f"推送数据到队列里面帧数～～ {len(opus_data)}")
        self.tts_audio_queue.put(
            (SentenceType.MIDDLE, opus_data, None, self.current_sentence_id)
        )

    def _prepare_tts_text(self, text: str) -> str:
        cleaned = MarkdownCleaner.clean_markdown(text)
        if self._correct_words_pattern:
            cleaned = self._correct_words_pattern.sub(
                lambda m: self.correct_words[m.group(0)], cleaned
            )
        return cleaned

    def _invoke_provider_speak(
        self,
        provider: "BaseTTSProvider",
        text: str,
        output_file: Optional[str] = None,
    ) -> Any:
        coro = provider.text_to_speak(text, output_file)
        loop = getattr(self.conn, "loop", None) if self.conn else None
        if loop is not None and loop.is_running():
            future = asyncio.run_coroutine_threadsafe(coro, loop)
            return future.result(timeout=provider.timeout + 5)
        return asyncio.run(coro)

    def _run_text_to_speak(self, text: str, output_file: Optional[str] = None) -> Any:
        return self._invoke_provider_speak(self, text, output_file)

    def _generate_audio_bytes_with_retry(
        self, clean_text: str, original_text: str
    ) -> Optional[bytes]:
        """带重试与主备自动 Failover 地合成内存音频字节流"""
        self._last_synth_file_type = self.audio_file_type
        chain: List[BaseTTSProvider] = [self, *self._fallback_providers]
        for idx, cand in enumerate(chain):
            if idx > 0:
                logger.warning(
                    f"[TTS_FAILOVER] 主 TTS 合成失败，自动切换备选 TTS ({idx + 1}/{len(chain)}): "
                    f"{cand.__class__.__name__}"
                )
            attempts = MAX_TTS_RETRY if idx == 0 else 2
            remaining = attempts
            while remaining > 0:
                try:
                    audio_bytes = self._invoke_provider_speak(cand, clean_text, None)
                    if audio_bytes:
                        self._last_synth_file_type = cand.audio_file_type
                        logger.info(
                            f"语音生成成功: {original_text} ({cand.__class__.__name__}，重试{attempts - remaining}次)"
                        )
                        return audio_bytes
                    remaining -= 1
                except Exception as e:
                    logger.warning(
                        f"语音生成失败 ({cand.__class__.__name__} 第{attempts - remaining + 1}次): {original_text}，错误: {e}"
                    )
                    remaining -= 1

        logger.error(f"语音生成失败: {original_text}，全部候选 TTS 均未能返回音频")
        return None

    def _generate_audio_file_with_retry(
        self, clean_text: str, original_text: str
    ) -> Optional[str]:
        """带重试与主备自动 Failover 地合成音频文件"""
        chain: List[BaseTTSProvider] = [self, *self._fallback_providers]
        for idx, cand in enumerate(chain):
            if idx > 0:
                logger.warning(
                    f"[TTS_FAILOVER] 主 TTS 文件合成失败，切换备选 TTS ({idx + 1}/{len(chain)}): "
                    f"{cand.__class__.__name__}"
                )
            tmp_file = cand.generate_filename()
            attempts = MAX_TTS_RETRY if idx == 0 else 2
            remaining = attempts
            while not os.path.exists(tmp_file) and remaining > 0:
                try:
                    self._invoke_provider_speak(cand, clean_text, tmp_file)
                except Exception as e:
                    logger.warning(
                        f"语音生成失败 ({cand.__class__.__name__} 第{attempts - remaining + 1}次): {original_text}，错误: {e}"
                    )
                    if os.path.exists(tmp_file):
                        os.remove(tmp_file)
                    remaining -= 1

            if remaining > 0 and os.path.exists(tmp_file):
                logger.info(
                    f"语音生成成功: {original_text}:{tmp_file}，重试{attempts - remaining}次"
                )
                return tmp_file

        logger.error(f"语音生成失败: {original_text}，全部候选 TTS 均未能生成文件")
        return None

    def _resolve_sample_rate(self) -> int:
        sr = getattr(self.conn, "sample_rate", None) if self.conn is not None else None
        return int(sr) if isinstance(sr, int) and sr > 0 else 16000

    def to_tts_stream(
        self, text: str, opus_handler: Optional[Callable[[bytes], None]] = None
    ) -> None:
        original_text = text
        clean_text = self._prepare_tts_text(text)
        use_batch_queue = opus_handler is None or opus_handler == self.handle_opus
        target_sr = self._resolve_sample_rate()

        if self.delete_audio_file:
            audio_bytes = self._generate_audio_bytes_with_retry(clean_text, original_text)
            if audio_bytes:
                file_type = self._last_synth_file_type or self.audio_file_type
                if use_batch_queue:
                    opus_frames: List[bytes] = []
                    audio_bytes_to_data_stream(
                        audio_bytes,
                        file_type=file_type,
                        is_opus=True,
                        callback=opus_frames.append,
                        sample_rate=target_sr,
                        opus_encoder=self.opus_encoder,
                    )
                    self.tts_audio_queue.put(
                        (
                            SentenceType.FIRST,
                            opus_frames,
                            original_text,
                            self.current_sentence_id,
                        )
                    )
                else:
                    self.tts_audio_queue.put(
                        (
                            SentenceType.FIRST,
                            None,
                            original_text,
                            self.current_sentence_id,
                        )
                    )
                    audio_bytes_to_data_stream(
                        audio_bytes,
                        file_type=file_type,
                        is_opus=True,
                        callback=opus_handler,
                        sample_rate=target_sr,
                        opus_encoder=self.opus_encoder,
                    )
            return None

        try:
            tmp_file = self._generate_audio_file_with_retry(clean_text, original_text)
            if tmp_file:
                if use_batch_queue:
                    opus_frames = []
                    self._process_audio_file_stream(
                        tmp_file, callback=opus_frames.append
                    )
                    self.tts_audio_queue.put(
                        (
                            SentenceType.FIRST,
                            opus_frames,
                            original_text,
                            self.current_sentence_id,
                        )
                    )
                else:
                    self.tts_audio_queue.put(
                        (
                            SentenceType.FIRST,
                            None,
                            original_text,
                            self.current_sentence_id,
                        )
                    )
                    self._process_audio_file_stream(tmp_file, callback=opus_handler)
        except Exception as e:
            logger.error(f"Failed to generate TTS file: {e}")
        return None

    def to_tts(self, text: str) -> Any:
        original_text = text
        clean_text = self._prepare_tts_text(text)
        target_sr = self._resolve_sample_rate()

        if self.delete_audio_file:
            audio_bytes = self._generate_audio_bytes_with_retry(clean_text, original_text)
            if audio_bytes:
                file_type = self._last_synth_file_type or self.audio_file_type
                audio_datas: List[bytes] = []
                audio_bytes_to_data_stream(
                    audio_bytes,
                    file_type=file_type,
                    is_opus=True,
                    callback=lambda data: audio_datas.append(data),
                    sample_rate=target_sr,
                )
                return audio_datas
            return None

        try:
            return self._generate_audio_file_with_retry(clean_text, original_text)
        except Exception as e:
            logger.error(f"Failed to generate TTS file: {e}")
            return None

    @abstractmethod
    async def text_to_speak(
        self, text: str, output_file: Optional[str] = None
    ) -> Optional[bytes]:
        """将文本合成为音频字节流（或写入 output_file）"""

    @abstractmethod
    async def test_connection(self) -> str:
        """执行连通性鉴权或本地引擎合成自检"""

    def audio_to_pcm_data_stream(
        self, audio_file_path: str, callback: Optional[Callable[[Any], Any]] = None
    ) -> Any:
        return audio_to_data_stream(
            audio_file_path,
            is_opus=False,
            callback=callback,
            sample_rate=self._resolve_sample_rate(),
            opus_encoder=None,
        )

    def audio_to_opus_data_stream(
        self, audio_file_path: str, callback: Optional[Callable[[Any], Any]] = None
    ) -> Any:
        return audio_to_data_stream(
            audio_file_path,
            is_opus=True,
            callback=callback,
            sample_rate=self._resolve_sample_rate(),
            opus_encoder=self.opus_encoder,
        )

    def tts_one_sentence(
        self,
        conn: Any,
        content_type: ContentType,
        content_detail: Optional[str] = None,
        content_file: Optional[str] = None,
        sentence_id: Optional[str] = None,
    ) -> None:
        if not sentence_id:
            if conn.sentence_id:
                sentence_id = conn.sentence_id
            else:
                sentence_id = str(uuid.uuid4().hex)
                conn.sentence_id = sentence_id
        segments = re.split(r"([。！？!?；;\n])", content_detail or "")
        for seg in segments:
            self.tts_text_queue.put(
                TTSMessageDTO(
                    sentence_id=sentence_id,
                    sentence_type=SentenceType.MIDDLE,
                    content_type=content_type,
                    content_detail=seg,
                    content_file=content_file,
                )
            )

    async def open_audio_channels(self, conn: Any) -> None:
        self.conn = conn
        self._closed_event.clear()

        if self.opus_encoder is None:
            self.opus_encoder = opus_encoder_utils.OpusEncoderUtils(
                sample_rate=conn.sample_rate, channels=1, frame_size_ms=60
            )

        if self.tts_priority_thread is None or not self.tts_priority_thread.is_alive():
            self.tts_priority_thread = threading.Thread(
                target=self.tts_text_priority_thread, daemon=True
            )
            self.tts_priority_thread.start()

        if (
            self.audio_play_priority_thread is None
            or not self.audio_play_priority_thread.is_alive()
        ):
            self.audio_play_priority_thread = threading.Thread(
                target=self._audio_play_priority_thread, daemon=True
            )
            self.audio_play_priority_thread.start()

    def _should_stop_threads(self) -> bool:
        return self._closed_event.is_set() or (
            self.conn is not None and self.conn.stop_event.is_set()
        )

    def tts_text_priority_thread(self) -> None:
        while not self._should_stop_threads():
            try:
                message = self.tts_text_queue.get(timeout=0.5)
                if self._should_stop_threads():
                    break
                if self.conn.client_abort:
                    logger.info("收到打断信息，跳过当前TTS文本处理")
                    continue
                if message.sentence_id != self.conn.sentence_id:
                    continue
                if message.sentence_type == SentenceType.FIRST:
                    self.current_sentence_id = message.sentence_id
                    self.tts_stop_request = False
                    self.processed_chars = 0
                    self.tts_text_buff = []
                    self.is_first_sentence = True
                    self.tts_audio_first_sentence = True
                    if self.opus_encoder is not None:
                        self.opus_encoder.reset_state()
                elif ContentType.TEXT == message.content_type:
                    self.tts_text_buff.append(message.content_detail)
                    segment_text = self._get_segment_text()
                    if segment_text:
                        trace_id = getattr(self.conn, "trace_id", "no-trace")
                        logger.info(
                            f"[{trace_id}] [PROCESS_TTS_SYNTH] 送入语音合成分句: '{segment_text}'"
                        )
                        if hasattr(self.conn, "session") and hasattr(
                            self.conn.session, "turn_metrics"
                        ):
                            tm = self.conn.session.turn_metrics
                            if tm.tts_start_time is None:
                                tm.tts_start_time = time.monotonic()
                        self.to_tts_stream(segment_text, opus_handler=self.handle_opus)
                elif ContentType.FILE == message.content_type:
                    self._process_remaining_text_stream(opus_handler=self.handle_opus)
                    tts_file = message.content_file
                    if tts_file and os.path.exists(tts_file):
                        self._process_audio_file_stream(
                            tts_file, callback=self.handle_opus
                        )
                if message.sentence_type == SentenceType.LAST:
                    self._process_remaining_text_stream(opus_handler=self.handle_opus)
                    self.tts_audio_queue.put(
                        (
                            message.sentence_type,
                            [],
                            message.content_detail,
                            message.sentence_id,
                        )
                    )

            except queue.Empty:
                continue
            except Exception as e:
                logger.error(
                    f"处理TTS文本失败: {e}, 类型: {type(e).__name__}, 堆栈: {traceback.format_exc()}"
                )
                continue

    def _audio_play_priority_thread(self) -> None:
        while not self._should_stop_threads():
            text = None
            try:
                try:
                    item = self.tts_audio_queue.get(timeout=0.1)
                    if len(item) == 4:
                        sentence_type, audio_datas, text, sentence_id = item
                    else:
                        sentence_type, audio_datas, text = item
                        sentence_id = None
                except queue.Empty:
                    if self._should_stop_threads():
                        break
                    continue

                if self._should_stop_threads():
                    break
                if self.conn.client_abort:
                    logger.debug("收到打断信号，跳过当前音频数据")
                    continue

                on_tts_audio = getattr(self.conn, "on_tts_audio", None)
                if on_tts_audio is not None:
                    coro = on_tts_audio(sentence_type, audio_datas, text, sentence_id)
                else:
                    from features.device.voice.handlers.sendAudioHandle import (
                        sendAudioMessage,
                    )

                    coro = sendAudioMessage(
                        self.conn, sentence_type, audio_datas, text, sentence_id
                    )
                future = asyncio.run_coroutine_threadsafe(coro, self.conn.loop)
                future.result()

            except Exception as e:
                logger.error(f"audio_play_priority_thread: {text} {e}")

    async def close(self) -> None:
        self._closed_event.set()
        if hasattr(self, "ws") and self.ws:
            await self.ws.close()
        if self.opus_encoder is not None and hasattr(self.opus_encoder, "close"):
            try:
                self.opus_encoder.close()
            except Exception:
                pass
            self.opus_encoder = None
        for fb in self._fallback_providers:
            try:
                await fb.close()
            except Exception:
                pass

    def _get_segment_text(self) -> Optional[str]:
        full_text = "".join(self.tts_text_buff)
        current_text = full_text[self.processed_chars :]
        if not current_text:
            return None

        punctuations_to_use = (
            self.first_sentence_punctuations
            if self.is_first_sentence
            else self.punctuations
        )

        earliest_pos = -1
        for punct in punctuations_to_use:
            pos = current_text.find(punct)
            if pos != -1 and (earliest_pos == -1 or pos < earliest_pos):
                earliest_pos = pos

        if earliest_pos != -1:
            segment_text_raw = current_text[: earliest_pos + 1]
            self.processed_chars += len(segment_text_raw)
            if self.is_first_sentence:
                self.is_first_sentence = False
            segment_text = textUtils.clean_text_for_tts(segment_text_raw)
            return segment_text if segment_text else None
        if self.tts_stop_request and current_text:
            segment_text = textUtils.clean_text_for_tts(current_text)
            self.processed_chars += len(current_text)
            self.is_first_sentence = True
            return segment_text if segment_text else None
        return None

    def _process_audio_file_stream(
        self, tts_file: str, callback: Callable[[Any], Any]
    ) -> None:
        if self.conn and getattr(self.conn, "audio_format", "opus") == "pcm":
            self.audio_to_pcm_data_stream(tts_file, callback=callback)
        else:
            self.audio_to_opus_data_stream(tts_file, callback=callback)

        if (
            self.delete_audio_file
            and tts_file is not None
            and os.path.exists(tts_file)
            and tts_file.startswith(self.output_dir)
        ):
            os.remove(tts_file)

    def _process_remaining_text_stream(
        self, opus_handler: Optional[Callable[[bytes], None]] = None
    ) -> bool:
        full_text = "".join(self.tts_text_buff)
        remaining_text = full_text[self.processed_chars :]
        if remaining_text:
            self.processed_chars = len(full_text)
            segment_text = textUtils.clean_text_for_tts(remaining_text)
            if segment_text:
                self.to_tts_stream(segment_text, opus_handler=opus_handler)
                return True
        return False

    def _apply_percentage_params(self, config: Mapping[str, Any]) -> None:
        for (
            config_key,
            attr_name,
            min_val,
            max_val,
            base_val,
            transform,
        ) in self.TTS_PARAM_CONFIG:
            if config_key in config:
                val = convert_percentage_to_range(
                    config[config_key], min_val, max_val, base_val
                )
                setattr(self, attr_name, transform(val) if transform else val)
