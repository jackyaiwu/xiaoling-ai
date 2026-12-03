import time
import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler
from core.utils.util import audio_to_data
from features.device.voice.handlers.abortHandle import handleAbortMessage
from features.device.voice.handlers.intentHandler import handle_user_intent
from features.device.voice.handlers.sendAudioHandle import send_stt_message, SentenceType
from features.device.voice.handlers.ending_handle import play_ending_response
from config.logger import get_logger

logger = get_logger(__name__)


async def handleAudioMessage(conn: "ConnectionHandler", pcm_frame):
    have_voice = conn.vad.is_vad(conn, pcm_frame)
    if getattr(conn, "just_woken_up", False):
        have_voice = False
        if not getattr(conn, "vad_resume_task", None) or conn.vad_resume_task.done():
            conn.vad_resume_task = asyncio.create_task(resume_vad_detection(conn))
        return

    if conn.client_aec and have_voice:
        if conn.client_is_speaking and conn.client_listen_mode != "manual":
            await handleAbortMessage(conn)

    await no_voice_close_connect(conn, have_voice)
    await conn.asr.receive_audio(conn, pcm_frame, have_voice)


async def resume_vad_detection(conn: "ConnectionHandler"):
    await asyncio.sleep(2)
    conn.just_woken_up = False


async def startToChat(conn: "ConnectionHandler", text: str):
    trace_id = getattr(conn, "trace_id", None)
    if not trace_id:
        trace_id = conn.new_trace_id()
    actual_text = text
    logger.info(
        f"[{trace_id}] [RECV_USER_INPUT] ===== 收到用户信息，启动全链路交互 ===== 文本: '{actual_text}'"
    )

    if conn.need_bind:
        await check_bind_device(conn)
        return

    if conn.client_is_speaking and conn.client_listen_mode != "manual":
        await handleAbortMessage(conn)

    intent_handled = await handle_user_intent(conn, actual_text)
    if intent_handled:
        return

    await send_stt_message(conn, actual_text)
    # 准备开始新会话，重置打断标记
    conn.client_abort = False
    conn.executor.submit(conn.chat, actual_text)


async def no_voice_close_connect(conn: "ConnectionHandler", have_voice: bool):
    if have_voice:
        conn.last_activity_time = time.time() * 1000
        return
    if conn.last_activity_time > 0.0:
        no_voice_time = time.time() * 1000 - conn.last_activity_time
        idle_timeout = conn.session.device.idle_timeout
        if (
            not conn.close_after_chat
            and no_voice_time > 1000 * idle_timeout
        ):
            # 立即更新活动时间戳并锁定 close_after_chat，防止静音帧重入
            conn.last_activity_time = time.time() * 1000
            conn.client_abort = False
            conn.close_after_chat = True
            trace_id = getattr(conn, "trace_id", "no-trace")
            logger.info(
                f"[{trace_id}] 会话超过 {idle_timeout} 秒未检测到声音，触发超时告别"
            )
            await play_ending_response(conn)


async def check_bind_device(conn: "ConnectionHandler"):
    """播报 6 位数字设备绑定码语音提示"""
    bind_code = conn.session.device.bind_code
    if bind_code:
        if len(bind_code) != 6:
            logger.error(f"无效的绑定码格式: {bind_code}")
            text = "绑定码格式错误，请检查配置。"
            await send_stt_message(conn, text)
            return

        text = f"请登录控制面板，输入{bind_code}，绑定设备。"
        await send_stt_message(conn, text)

        music_path = "bind_code.wav"
        opus_packets = await audio_to_data(music_path)
        conn.tts.tts_audio_queue.put((SentenceType.FIRST, opus_packets, text))

        for i in range(6):
            try:
                digit = bind_code[i]
                num_path = f"bind_code/{digit}.wav"
                num_packets = await audio_to_data(num_path)
                conn.tts.tts_audio_queue.put((SentenceType.MIDDLE, num_packets, None))
            except Exception as e:
                logger.error(f"播放数字音频失败: {e}")
                continue
        conn.tts.tts_audio_queue.put((SentenceType.LAST, [], None))
    else:
        conn.client_abort = False
        text = "没有找到该设备的版本信息，请正确配置 OTA地址，然后重新编译固件。"
        await send_stt_message(conn, text)
        music_path = "bind_not_found.wav"
        opus_packets = await audio_to_data(music_path)
        conn.tts.tts_audio_queue.put((SentenceType.LAST, opus_packets, text))
