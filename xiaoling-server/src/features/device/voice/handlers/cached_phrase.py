from __future__ import annotations

"""唤醒语与告别语共享的按需合成与磁盘 WAV 缓存播报引擎"""

import asyncio
import hashlib
import inspect
import os
import time
import uuid
import weakref
from typing import TYPE_CHECKING, List, Optional

from config.logger import get_logger
from config.settings import get_assets_dir
from core.ai.providers.tts.dto.dto import SentenceType
from core.utils.dialogue import Message
from core.utils.util import audio_to_data, opus_datas_to_wav_bytes
from features.device.voice.handlers.sendAudioHandle import sendAudioMessage, send_tts_message

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler

logger = get_logger(__name__)

# 按当前运行事件循环懒加载互斥锁，避免模块导入期实例化 asyncio.Lock() 跨 loop 绑定风险
_LOOP_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]]" = (
    weakref.WeakKeyDictionary()
)


def _get_subdir_lock(cache_subdir: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    bucket = _LOOP_LOCKS.setdefault(loop, {})
    if cache_subdir not in bucket:
        bucket[cache_subdir] = asyncio.Lock()
    return bucket[cache_subdir]


def _write_bytes_sync(path: str, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)


def get_phrase_cache_file(config: dict, cache_subdir: str, voice: str, text: str) -> str:
    """计算指定资产子目录、音色与回复文本对应的 WAV 缓存文件绝对路径"""
    assets_dir = get_assets_dir(config)
    cache_dir = os.path.join(assets_dir, cache_subdir)
    os.makedirs(cache_dir, exist_ok=True)
    cache_key = hashlib.md5(f"{voice}:{text}".encode("utf-8")).hexdigest()
    return os.path.join(cache_dir, f"{cache_key}.wav")


def resolve_tts_voice_key(tts_provider: object) -> str:
    """提取 TTS 实例的唯一音色标识键，确保预热与运行时缓存路径 100% 一致"""
    return (
        getattr(tts_provider, "voice", "")
        or getattr(tts_provider, "speaker", "")
        or "default"
    )


async def ensure_phrase_opus_packets(
    *,
    config: dict,
    tts_provider: object,
    cache_subdir: str,
    response_text: str,
    log_prefix: str,
    trace_id: str = "prewarm",
    sample_rate: int = 16000,
) -> Optional[List[bytes]]:
    """命中磁盘 WAV 缓存或调用 TTS 合成并落盘缓存，返回 Opus 帧列表"""
    if not response_text or not response_text.strip() or tts_provider is None:
        return None

    voice = resolve_tts_voice_key(tts_provider)
    cache_file = get_phrase_cache_file(config, cache_subdir, voice, response_text)

    if os.path.exists(cache_file) and os.path.getsize(cache_file) > 3000:
        try:
            opus_packets = await audio_to_data(cache_file, use_cache=True)
            if opus_packets:
                logger.info(
                    f"[{trace_id}] [{log_prefix}_CACHE_HIT] 命中预生成音频缓存 [{cache_file}]，零延迟推流: '{response_text}'"
                )
                return opus_packets
        except Exception as e:
            logger.warning(f"[{trace_id}] 读取音频缓存失败: {e}，将重新生成")

    async with _get_subdir_lock(cache_subdir):
        if os.path.exists(cache_file) and os.path.getsize(cache_file) > 3000:
            try:
                opus_packets = await audio_to_data(cache_file, use_cache=True)
                if opus_packets:
                    return opus_packets
            except Exception:
                pass

        logger.info(
            f"[{trace_id}] [{log_prefix}_CACHE_MISS] 未找到音频缓存，正在调用 TTS [{voice}] 合成并储存: '{response_text}'"
        )
        tts_result = await asyncio.to_thread(tts_provider.to_tts, response_text)
        if not tts_result:
            return None

        opus_packets: Optional[List[bytes]] = None
        if isinstance(tts_result, str) and os.path.exists(tts_result):
            opus_packets = await audio_to_data(tts_result, use_cache=False)
        elif isinstance(tts_result, list):
            opus_packets = tts_result

        if opus_packets:
            try:
                wav_bytes = opus_datas_to_wav_bytes(
                    opus_packets, sample_rate=sample_rate
                )
                if len(wav_bytes) > 3000:
                    await asyncio.to_thread(_write_bytes_sync, cache_file, wav_bytes)
                    logger.info(
                        f"[{trace_id}] [{log_prefix}_CACHED] 音频已成功储存至 [{cache_file}]，下次将直接复用"
                    )
                else:
                    logger.warning(
                        f"[{trace_id}] 音频数据过短 ({len(wav_bytes)} bytes <= 3000)，跳过磁盘缓存"
                    )
            except Exception as save_err:
                logger.warning(f"[{trace_id}] 储存缓存音频失败: {save_err}")
        return opus_packets


async def prewarm_agent_phrase_caches(
    runtime_config: dict,
    *,
    tts_provider: object = None,
    welcome_msg: Optional[str] = None,
    ending_msg: Optional[str] = None,
    sample_rate: int = 16000,
) -> None:
    """后台异步预热欢迎语与告别语磁盘 WAV 缓存，消除首客唤醒/告别冷启动等待"""
    phrases = [
        ("wakeup_words", "WAKEUP", (welcome_msg or "").strip()),
        ("ending_words", "ENDING", (ending_msg or "").strip()),
    ]
    pending = [(sub, pfx, txt) for sub, pfx, txt in phrases if txt]
    if not pending:
        return

    owned_tts = False
    tts_inst = tts_provider
    try:
        if tts_inst is None:
            from core.utils.modules_initialize import initialize_tts

            tts_inst = await asyncio.to_thread(initialize_tts, runtime_config)
            owned_tts = True

        voice = resolve_tts_voice_key(tts_inst)
        for cache_subdir, log_prefix, phrase_text in pending:
            cache_file = get_phrase_cache_file(
                runtime_config, cache_subdir, voice, phrase_text
            )
            if os.path.exists(cache_file) and os.path.getsize(cache_file) > 3000:
                continue
            await ensure_phrase_opus_packets(
                config=runtime_config,
                tts_provider=tts_inst,
                cache_subdir=cache_subdir,
                response_text=phrase_text,
                log_prefix=log_prefix,
                trace_id="prewarm",
                sample_rate=sample_rate,
            )
    except Exception as e:
        logger.warning(f"[PHRASE_PREWARM] 预热欢迎/告别语音频缓存忽略异常: {e}")
    finally:
        if owned_tts and tts_inst is not None and hasattr(tts_inst, "close"):
            try:
                await tts_inst.close()
            except Exception:
                pass


async def play_cached_phrase(
    conn: "ConnectionHandler",
    *,
    response_text: str,
    cache_subdir: str,
    log_prefix: str,
    emotion: str,
    close_after_chat: bool = False,
) -> bool:
    """等待 TTS 就绪、命中或合成 WAV 缓存、推流音频并同步持久化会话消息与 Trace 关联"""
    tm = getattr(conn.session, "turn_metrics", None) if hasattr(conn, "session") else None
    if not conn.trace_id or (tm is not None and getattr(tm, "trace_saved", False)):
        trace_id = conn.new_trace_id()
        tm = getattr(conn.session, "turn_metrics", None) if hasattr(conn, "session") else None
    else:
        trace_id = conn.trace_id

    start_time = time.time()
    while time.time() - start_time < 3:
        if conn.tts:
            break
        await asyncio.sleep(0.1)

    if not conn.tts:
        if close_after_chat:
            logger.warning(f"[{trace_id}] TTS 组件未就绪，直接断开连接")
            await conn.close()
        else:
            logger.warning(f"[{trace_id}] TTS 组件未就绪，跳过语音播放")
        return False

    if tm is not None and tm.tts_start_time is None:
        tm.tts_start_time = time.monotonic()

    opus_packets = await ensure_phrase_opus_packets(
        config=conn.config,
        tts_provider=conn.tts,
        cache_subdir=cache_subdir,
        response_text=response_text,
        log_prefix=log_prefix,
        trace_id=trace_id,
        sample_rate=getattr(conn, "sample_rate", None) or 16000,
    )

    if not opus_packets:
        logger.error(f"[{trace_id}] [{log_prefix}] 回复音频生成失败")
        if close_after_chat:
            await conn.close()
        return False

    conn.client_abort = False
    if close_after_chat:
        conn.close_after_chat = True
    conn.sentence_id = str(uuid.uuid4().hex)
    conn.emotion_sent = False
    conn.tts_round_emotion_sent = False
    conn.current_emotion = emotion

    conn.dialogue.put(Message(role="assistant", content=response_text))

    chat_repo = getattr(conn, "chat_repo", None)
    trace_repo = getattr(conn, "trace_repo", None)
    session_id = getattr(conn, "session_id", None)

    async def _persist_and_link() -> None:
        try:
            msg_id = await chat_repo.save_message(
                session_id=str(session_id),
                role="assistant",
                content=response_text,
            )
            if (
                isinstance(msg_id, (str, int))
                and not isinstance(msg_id, bool)
                and str(msg_id).strip()
            ):
                msg_id_str = str(msg_id)
                if tm is not None and getattr(tm, "trace_id", None) == trace_id:
                    tm.message_id = msg_id_str
                if (
                    trace_repo is not None
                    and trace_id
                    and isinstance(trace_id, str)
                    and trace_id != "no-trace"
                    and (
                        tm is None
                        or getattr(tm, "trace_id", None) != trace_id
                        or getattr(tm, "trace_saved", False) is True
                    )
                ):
                    maybe_coro = trace_repo.save_trace(
                        trace_id=trace_id,
                        session_id=str(session_id),
                        message_id=msg_id_str,
                    )
                    if inspect.isawaitable(maybe_coro):
                        await maybe_coro
        except Exception as db_err:
            logger.warning(f"[{trace_id}] 异步保存缓存短语消息记录异常: {db_err}")

    if chat_repo is not None and session_id:
        asyncio.create_task(_persist_and_link())

    await send_tts_message(conn, "start")
    await sendAudioMessage(conn, SentenceType.FIRST, opus_packets, response_text)
    await sendAudioMessage(conn, SentenceType.LAST, [], None)

    return True
