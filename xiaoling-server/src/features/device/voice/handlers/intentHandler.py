from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler
from features.device.voice.handlers.wakeup_handle import check_wakeup_words
from features.device.voice.handlers.ending_handle import play_ending_response
from features.device.voice.handlers.sendAudioHandle import send_stt_message
from core.utils.util import remove_punctuation_and_length
from config.logger import get_logger

logger = get_logger(__name__)

# 内置基础中英文退出指令兜底集合（大小写不敏感，覆盖常见 ASR 同音/叠词识别抖动）
BUILTIN_EXIT_COMMANDS = {
    "退出", "关闭", "退下", "再见", "再见啦", "拜拜", "拜拜啦",
    "goodbye", "good bye", "gobye", "goododbye", "bye", "byebye", "bye bye", "quit", "exit",
}


async def handle_user_intent(conn: "ConnectionHandler", text: str) -> bool:
    """
    前置快速意图拦截（仅处理直接退出指令与唤醒词快速响应；
    其余意图全部交由 LLM 原生 function_call 处理）。
    """
    if await check_direct_exit(conn, text):
        return True

    if await check_wakeup_words(conn, text):
        return True

    return False


async def check_direct_exit(conn: "ConnectionHandler", text: str) -> bool:
    trace_id = getattr(conn, "trace_id", "no-trace")
    _, clean_text = remove_punctuation_and_length(text)
    if not clean_text:
        return False

    clean_text_lower = clean_text.lower().strip()
    configured_cmds = {
        cmd.lower().strip() for cmd in conn.session.agent.exit_commands if cmd
    }
    all_exit_cmds = configured_cmds | BUILTIN_EXIT_COMMANDS

    if clean_text_lower in all_exit_cmds:
        logger.info(
            f"[{trace_id}] [PROCESS_INTENT] 命中明确的退出指令: '{clean_text}'"
        )
        await send_stt_message(conn, clean_text)
        await play_ending_response(conn)
        return True
    return False
