"""
唤醒词快速响应与语音回复管理模块 (Wakeup Words Handler)
支持从 Agent 动态加载唤醒词与回复文本，支持音频按需生成与自动磁盘持久化缓存。
"""

from typing import TYPE_CHECKING

from core.utils.util import remove_punctuation_and_length
from features.device.voice.handlers.cached_phrase import (
    get_phrase_cache_file,
    play_cached_phrase,
)

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler


def get_wakeup_cache_file(config: dict, voice: str, text: str) -> str:
    """计算当前音色与回复文本对应的缓存音频文件绝对路径"""
    return get_phrase_cache_file(config, "wakeup_words", voice, text)


async def play_wakeup_response(conn: "ConnectionHandler") -> bool:
    """命中唤醒词时快速推流回复（共享 cached_phrase 引擎）"""
    return await play_cached_phrase(
        conn,
        response_text=conn.session.agent.welcome_msg,
        cache_subdir="wakeup_words",
        log_prefix="WAKEUP",
        emotion="happy",
        close_after_chat=False,
    )


async def check_wakeup_words(conn: "ConnectionHandler", text: str) -> bool:
    """
    检查文本是否命中唤醒词列表。若命中，则播放唤醒回复并返回 True（拦截后续 STT 与 LLM 会话）。
    """
    _, filtered_text = remove_punctuation_and_length(text)
    wakeup_words = conn.session.agent.wakeup_words

    is_hit = (not filtered_text) or (filtered_text in wakeup_words)
    if not is_hit:
        return False

    conn.just_woken_up = True
    return await play_wakeup_response(conn)
