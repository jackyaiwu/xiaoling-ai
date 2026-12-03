import json
import time
import inspect
import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler
from core.utils import textUtils
from core.utils.util import audio_to_data
from core.ai.providers.tts.dto.dto import SentenceType
from core.utils.audioRateController import AudioRateController
from config.logger import get_logger

logger = get_logger(__name__)
# 音频帧时长（毫秒）
AUDIO_FRAME_DURATION = 60
# 预缓冲包数量，直接发送以减少延迟
PRE_BUFFER_COUNT = 5


async def sendAudioMessage(conn: "ConnectionHandler", sentenceType, audios, text, sentence_id=None):
    # 跳过旧句子残留音频
    if sentence_id is not None and sentence_id != conn.sentence_id:
        return

    trace_id = getattr(conn, "trace_id", "no-trace")
    if conn.tts.tts_audio_first_sentence:
        logger.info(f"[{trace_id}] [PROCESS_TTS_AUDIO] 准备开始推流首段语音: '{text}'")
        conn.tts.tts_audio_first_sentence = False

    if sentenceType == SentenceType.FIRST:
        # 同一句子的后续分句：若流控队列仍有待发包则入队顺序发送；若队列已排空（或发生句间断流）则立即发送，避免突发预缓冲帧先于 sentence_start 到达
        rate_controller = getattr(conn, "audio_rate_controller", None)
        if rate_controller and rate_controller.sentence_id == conn.sentence_id:
            rate_controller.check_underrun_and_reset_burst()
            if len(rate_controller.queue) == 0:
                await send_tts_message(conn, "sentence_start", text)
            else:
                rate_controller.add_message(
                    lambda: send_tts_message(conn, "sentence_start", text)
                )
        else:
            # 新句子或流控器未初始化，立即发送
            await send_tts_message(conn, "sentence_start", text)

    await sendAudio(conn, audios)
    # 发送句子开始消息
    if sentenceType is not SentenceType.MIDDLE:
        logger.debug(f"[{trace_id}] 发送音频消息状态: {sentenceType}, {text}")

    # 发送结束消息（如果是最后一个分句）
    if sentenceType == SentenceType.LAST:
        await send_tts_message(conn, "stop", None)
        if conn.close_after_chat:
            await conn.close()


# 前端播放器对末尾不足 6 帧尾包的缓冲超时与 WebAudio 调度安全余量（秒）
CLIENT_TAIL_BUFFER_SEC = 0.45


async def _wait_for_audio_completion(conn: "ConnectionHandler"):
    """
    等待音频队列清空并等待客户端缓冲区及尾包全部播放完成

    Args:
        conn: 连接对象
    """
    rate_controller = getattr(conn, "audio_rate_controller", None)
    if rate_controller:
        send_delay_ms = conn.config.get("tts", {}).get("audio_send_delay", 0)
        logger.debug(
            f"等待音频发送完成，队列中还有 {len(rate_controller.queue)} 个包"
        )
        await rate_controller.queue_empty_event.wait()

        if send_delay_ms > 0:
            # 自定义节奏：等待最后帧在客户端播放完成
            playback_time = 2 * rate_controller.interval_ms / 1000.0
        else:
            # 默认节奏：根据客户端虚拟播放结束时间计算尚未播完的时长，并加上前端 400ms 尾包缓冲超时余量
            remaining_sec = rate_controller.get_remaining_playback_seconds()
            min_wait_sec = (PRE_BUFFER_COUNT + 2) * rate_controller.interval_ms / 1000.0
            playback_time = max(min_wait_sec, remaining_sec + CLIENT_TAIL_BUFFER_SEC)
        await asyncio.sleep(playback_time)

        logger.debug("音频发送完成")


async def sendAudio(
    conn: "ConnectionHandler", audios, frame_duration=AUDIO_FRAME_DURATION
):
    """
    发送音频包，使用 AudioRateController 进行精确的流量控制

    Args:
        conn: 连接对象
        audios: 单个opus包(bytes) 或 opus包列表
        frame_duration: 帧时长（毫秒），默认使用全局常量AUDIO_FRAME_DURATION
    """
    if audios is None or len(audios) == 0:
        return

    send_delay_ms = conn.config.get("tts", {}).get("audio_send_delay", 0)
    is_single_packet = isinstance(audios, bytes)

    # 初始化或获取内聚流控状态的 RateController
    rate_controller = _get_or_create_rate_controller(
        conn, frame_duration, send_delay_ms
    )

    # 统一转换为列表处理
    audio_list = [audios] if is_single_packet else audios

    trace_id = getattr(conn, "trace_id", "no-trace")
    packet_len = len(audio_list)
    total_bytes = sum(len(p) for p in audio_list if p)
    conn.trace_audio_packet_count = getattr(conn, "trace_audio_packet_count", 0) + packet_len
    conn.trace_audio_bytes = getattr(conn, "trace_audio_bytes", 0) + total_bytes
    conn.total_audio_bytes = getattr(conn, "total_audio_bytes", 0) + total_bytes

    # 捕获 TTS 首包延迟与端到端首音响应总耗时（不含喇叭流控播音时长）
    if hasattr(conn, "session") and hasattr(conn.session, "turn_metrics"):
        tm = conn.session.turn_metrics
        if tm.tts_first_chunk_latency_ms is None:
            if isinstance(getattr(tm, "tts_start_time", None), (int, float)):
                tm.tts_first_chunk_latency_ms = max(
                    0, int((time.monotonic() - tm.tts_start_time) * 1000)
                )
            elif isinstance(getattr(conn, "trace_start_time", None), (int, float)):
                tm.tts_first_chunk_latency_ms = max(
                    0, int((time.time() - conn.trace_start_time) * 1000)
                )
            if tm.tts_first_chunk_latency_ms is not None:
                logger.info(
                    f"[{trace_id}] [TTS_FIRST_CHUNK] TTS 首包音频延迟: {tm.tts_first_chunk_latency_ms}ms"
                )
        if getattr(tm, "total_latency_ms", None) is None:
            if isinstance(getattr(tm, "turn_origin_monotonic", None), (int, float)):
                tm.total_latency_ms = max(
                    0, int((time.monotonic() - tm.turn_origin_monotonic) * 1000)
                )
            elif isinstance(getattr(conn, "trace_start_time", None), (int, float)):
                tm.total_latency_ms = max(
                    0, int((time.time() - conn.trace_start_time) * 1000)
                )

    logger.info(
        f"[{trace_id}] [SEND_AUDIO_DATA] 发送音频数据给前端: {packet_len} 帧Opus包 ({total_bytes} 字节)"
    )

    # 发送音频包
    await _send_audio_with_rate_control(
        conn, audio_list, rate_controller, send_delay_ms
    )


def _get_or_create_rate_controller(
    conn: "ConnectionHandler", frame_duration, send_delay_ms=0
) -> AudioRateController:
    """
    获取或创建内聚流控状态的 AudioRateController

    Args:
        conn: 连接对象
        frame_duration: 帧时长
        send_delay_ms: 自定义发送间隔（毫秒）。

    Returns:
        AudioRateController
    """
    rate_controller = getattr(conn, "audio_rate_controller", None)
    if rate_controller is None:
        rate_controller = AudioRateController(
            frame_duration, send_delay=send_delay_ms
        )
        rate_controller.sentence_id = conn.sentence_id
        conn.audio_rate_controller = rate_controller
        _start_background_sender(conn, rate_controller)
    elif not rate_controller.is_active_for_sentence(conn.sentence_id):
        rate_controller.reset(sentence_id=conn.sentence_id)
        _start_background_sender(conn, rate_controller)

    return rate_controller


def _start_background_sender(conn: "ConnectionHandler", rate_controller: AudioRateController):
    """
    启动后台发送循环任务

    Args:
        conn: 连接对象
        rate_controller: 速率控制器
    """

    async def send_callback(packet):
        # 检查是否应该中止
        if conn.client_abort:
            raise asyncio.CancelledError("客户端已中止")

        conn.last_activity_time = time.time() * 1000
        await _do_send_audio(conn, packet, rate_controller)

    rate_controller.start_sending(send_callback)


async def _send_audio_with_rate_control(
    conn: "ConnectionHandler", audio_list, rate_controller: AudioRateController, send_delay_ms
):
    """
    使用 rate_controller 发送音频包

    Args:
        conn: 连接对象
        audio_list: 音频包列表
        rate_controller: 速率控制器
        send_delay_ms: 自定义发送间隔（毫秒）。
    """
    rate_controller.check_underrun_and_reset_burst()
    for packet in audio_list:
        if conn.client_abort:
            return

        conn.last_activity_time = time.time() * 1000

        if send_delay_ms > 0:
            # 自定义节奏模式：所有包入队按 send_delay 发（关闭预缓冲）
            rate_controller.add_audio(packet)
        else:
            # 默认节奏模式（60ms/包）：前 N 包（或句间断流恢复后的前 N 包）预缓冲直接发，后续入队由后台任务按 interval_ms 节奏发
            if rate_controller.burst_count < PRE_BUFFER_COUNT:
                await _do_send_audio(conn, packet, rate_controller)
            else:
                rate_controller.add_audio(packet)


async def _do_send_audio(conn: "ConnectionHandler", opus_packet, rate_controller: AudioRateController):
    """
    执行实际的音频发送并更新流控计数
    """
    await conn.websocket.send(opus_packet)
    rate_controller.record_packet_sent()


async def send_tts_message(conn: "ConnectionHandler", state, text=None):
    """发送 TTS 状态消息"""
    if text is None and state == "sentence_start":
        return
    message = {"type": "tts", "state": state, "session_id": conn.session_id}
    if text is not None:
        message["text"] = textUtils.check_emoji(text)

    # 在每轮 start 和 stop 之间，仅第 1 次发送 sentence_start 时添加 emotion 字段
    if state == "start":
        # 新一轮 TTS 开始，重置情绪发送标记
        conn.tts_round_emotion_sent = False
        conn.emotion_sent = False
    elif state == "sentence_start":
        if not getattr(conn, "tts_round_emotion_sent", False):
            emotion = getattr(conn, "current_emotion", None)
            if not emotion:
                emotion = textUtils.extract_emotion(text)
            message["emotion"] = emotion
            conn.tts_round_emotion_sent = True
            conn.emotion_sent = True
        # 后续的 sentence_start（在 stop 之前）坚决不添加 emotion 字段
    elif state == "stop":
        # 本轮 TTS 结束，复位标记
        conn.tts_round_emotion_sent = False
        conn.emotion_sent = False
        conn.current_emotion = None

    trace_id = getattr(conn, "trace_id", "no-trace")

    # TTS播放结束
    if state == "stop":
        # 保存当前的 sentence_id，用于后续判断是否是当前轮次
        current_sentence_id = conn.sentence_id
        # 播放提示音
        tts_notify = conn.config.get("tts", {}).get("enable_stop_notify", False)
        if tts_notify:
            stop_tts_notify_voice = conn.config.get("tts", {}).get(
                "stop_notify_voice", "tts_notify.mp3"
            )
            audios = await audio_to_data(stop_tts_notify_voice, is_opus=True)
            await sendAudio(conn, audios)
        # 等待所有音频包发送完成
        await _wait_for_audio_completion(conn)

        # 检查是否是当前轮次
        if current_sentence_id != conn.sentence_id:
            return

        # 停止音频发送循环（仅在流控器已初始化时调用）
        rate_controller = getattr(conn, "audio_rate_controller", None)
        if rate_controller:
            rate_controller.stop_sending()
        conn.clear_speak_status()

    # 发送消息到客户端
    payload_str = json.dumps(message, ensure_ascii=False)
    await conn.websocket.send(payload_str)

    if state == "start":
        logger.info(
            f"[{trace_id}] [SEND_TTS_START] 发送TTS开始状态给前端: {payload_str}"
        )
    elif state == "sentence_start":
        emotion_tag = f" (emotion={message.get('emotion')})" if "emotion" in message else ""
        logger.info(
            f"[{trace_id}] [SEND_TTS_SENTENCE] 发送TTS语音文本分句{emotion_tag}给前端: {payload_str}"
        )
    elif state == "stop":
        start_time = getattr(conn, "trace_start_time", None)
        if not isinstance(start_time, (int, float)):
            start_time = time.time()
        duration = time.time() - start_time
        packet_count = getattr(conn, "trace_audio_packet_count", 0)
        audio_bytes = getattr(conn, "trace_audio_bytes", 0)
        logger.info(
            f"[{trace_id}] [SEND_TTS_STOP] 发送TTS结束状态给前端: {payload_str}"
        )
        logger.info(
            f"[{trace_id}] [TRACE_FINISHED] ===== 本轮全链路交互全部完成 ===== "
            f"总耗时: {duration:.3f}s | 发送音频总计: {packet_count}帧 ({audio_bytes} 字节)"
        )
        if hasattr(conn, "session"):
            conn.session.total_turns += 1
            conn.session.total_audio_bytes += audio_bytes
        playback_duration_ms = int(duration * 1000)

        metrics = getattr(conn.session, "turn_metrics", None) if hasattr(conn, "session") else None
        vad_latency = metrics.vad_latency_ms if metrics else None
        asr_latency = metrics.asr_latency_ms if metrics else None
        llm_ttft = metrics.llm_first_token_latency_ms if metrics else None
        tts_first_chunk = metrics.tts_first_chunk_latency_ms if metrics else None
        e2e_latency_ms = (
            metrics.total_latency_ms
            if (metrics is not None and isinstance(getattr(metrics, "total_latency_ms", None), int))
            else playback_duration_ms
        )
        raw_msg_id = getattr(metrics, "message_id", None) if metrics else None
        msg_id = (
            str(raw_msg_id)
            if (isinstance(raw_msg_id, (str, int)) and not isinstance(raw_msg_id, bool) and str(raw_msg_id).strip())
            else None
        )
        has_tool_call = getattr(conn, "has_tool_call", False) or (metrics.has_tool_call if metrics else False)
        is_aborted = getattr(conn, "client_abort", False) or (metrics.is_aborted if metrics else False)

        logger.info(
            f"[{trace_id}] [TRACE_METRICS] 阶段指标汇总 | VAD: {vad_latency}ms | ASR: {asr_latency}ms | "
            f"LLM_TTFT: {llm_ttft}ms | TTS_FirstChunk: {tts_first_chunk}ms | "
            f"E2E_Total: {e2e_latency_ms}ms | PlaybackWall: {playback_duration_ms}ms"
        )

        trace_repo = getattr(conn, "trace_repo", None)
        if (
            trace_repo is not None
            and trace_id
            and isinstance(trace_id, str)
            and trace_id != "no-trace"
            and getattr(conn, "session_id", None)
        ):
            if metrics is not None:
                metrics.trace_saved = True
            save_coro = trace_repo.save_trace(
                trace_id=trace_id,
                session_id=conn.session_id,
                message_id=msg_id,
                vad_latency_ms=vad_latency,
                asr_latency_ms=asr_latency,
                llm_first_token_latency_ms=llm_ttft,
                tts_first_chunk_latency_ms=tts_first_chunk,
                total_latency_ms=e2e_latency_ms,
                status="aborted" if is_aborted else "completed",
                tool_calls=list(metrics.tool_calls) if metrics else [],
            )
            if inspect.isawaitable(save_coro):
                asyncio.create_task(save_coro)


async def send_stt_message(conn: "ConnectionHandler", text):
    """发送 STT 状态消息"""
    # 解析JSON格式，提取实际的用户说话内容
    display_text = text
    try:
        # 尝试解析JSON格式
        if text.strip().startswith("{") and text.strip().endswith("}"):
            parsed_data = json.loads(text)
            if isinstance(parsed_data, dict) and "content" in parsed_data:
                display_text = parsed_data["content"]
    except (json.JSONDecodeError, TypeError):
        display_text = text
    stt_text = textUtils.get_string_no_punctuation_or_emoji(display_text)
    payload = {"type": "stt", "text": stt_text, "session_id": conn.session_id}
    payload_str = json.dumps(payload, ensure_ascii=False)
    await conn.websocket.send(payload_str)
    trace_id = getattr(conn, "trace_id", "no-trace")
    logger.info(
        f"[{trace_id}] [SEND_STT] 发送文字确认给前端: {payload_str}"
    )
    await send_tts_message(conn, "start")
    # 发送start消息后客户端状态会处于说话中状态，同步服务端状态
    conn.client_is_speaking = True


async def send_display_message(conn: "ConnectionHandler", text):
    """发送纯显示消息"""
    message = {
        "type": "stt",
        "text": text,
        "session_id": conn.session_id
    }
    await conn.websocket.send(json.dumps(message))
