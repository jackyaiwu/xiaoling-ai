"""
结束与告别意图快速响应管理模块 (Ending Words Handler)
对称于 wakeup_handle，支持从 Agent 动态加载 ending_msg，支持音频按需生成与自动磁盘持久化缓存。
用于无声超时自动挂断与用户主动退出场景，完全规避 LLM 生成开销与延迟，实现零 LLM 消耗与优雅告别。
"""

from typing import TYPE_CHECKING

from features.device.voice.handlers.cached_phrase import (
    get_phrase_cache_file,
    play_cached_phrase,
)

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler


def get_ending_cache_file(config: dict, voice: str, text: str) -> str:
    """计算当前音色与结束回复文本对应的缓存音频文件绝对路径"""
    return get_phrase_cache_file(config, "ending_words", voice, text)


async def play_ending_response(conn: "ConnectionHandler") -> bool:
    """触发结束告别语推流，并在播报完毕后优雅断开连接（共享 cached_phrase 引擎）"""
    return await play_cached_phrase(
        conn,
        response_text=conn.session.agent.ending_msg,
        cache_subdir="ending_words",
        log_prefix="ENDING",
        emotion="sad",
        close_after_chat=True,
    )
