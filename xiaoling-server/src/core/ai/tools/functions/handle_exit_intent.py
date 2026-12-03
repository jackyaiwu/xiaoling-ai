from core.ai.tools.register import register_function, FunctionActionType, ActionResponse, Action
from config.logger import get_logger
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any as ConnectionHandler

logger = get_logger(__name__)

handle_exit_intent_function_desc = {
    "type": "function",
    "function": {
        "name": "handle_exit_intent",
        "description": "当用户想结束对话或需要退出系统时调用",
        "parameters": {
            "type": "object",
            "properties": {
                "say_goodbye": {
                    "type": "string",
                    "description": "和用户友好结束对话的告别语",
                }
            },
            "required": ["say_goodbye"],
        },
    },
}


@register_function(
    "handle_exit_intent", handle_exit_intent_function_desc, FunctionActionType.SYSTEM_CTL
)
def handle_exit_intent(conn: "ConnectionHandler", say_goodbye: str | None = None):
    # 处理退出意图：统一强制采用当前会话 Agent 规范配置的 ending_msg，保持全系统告别语一致
    try:
        say_goodbye = conn.session.agent.ending_msg or "再见啦，有需要随时叫我哦"
        if not conn.close_after_chat:
            conn.close_after_chat = True
        logger.info(f"退出意图已处理 (统一采用 ending_msg): {say_goodbye}")
        return ActionResponse(
            action=Action.RESPONSE, result="退出意图已处理", response=say_goodbye
        )
    except Exception as e:
        logger.error(f"处理退出意图错误: {e}")
        return ActionResponse(
            action=Action.NONE, result="退出意图处理失败", response=""
        )
