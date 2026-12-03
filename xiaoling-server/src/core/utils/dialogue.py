import uuid
from datetime import datetime
from typing import Dict, List


class Message:
    def __init__(
        self,
        role: str,
        content: str = None,
        uniq_id: str = None,
        tool_calls=None,
        tool_call_id=None,
        is_temporary=False,
    ):
        self.uniq_id = uniq_id if uniq_id is not None else str(uuid.uuid4())
        self.role = role
        self.content = content
        self.tool_calls = tool_calls
        self.tool_call_id = tool_call_id
        self.is_temporary = is_temporary


class Dialogue:
    def __init__(self, max_messages: int = 40):
        self.dialogue: List[Message] = []
        self.max_messages: int = max_messages

    def put(self, message: Message):
        self.dialogue.append(message)

    def getMessages(self, m: Message, dialogue: List[Dict]):
        if m.tool_calls is not None:
            dialogue.append({"role": m.role, "tool_calls": m.tool_calls})
        elif m.role == "tool":
            dialogue.append(
                {
                    "role": m.role,
                    "tool_call_id": (
                        str(uuid.uuid4()) if m.tool_call_id is None else m.tool_call_id
                    ),
                    "content": m.content,
                }
            )
        else:
            dialogue.append({"role": m.role, "content": m.content})

    def update_system_message(self, new_content: str):
        """更新或添加系统消息"""
        system_msg = next((msg for msg in self.dialogue if msg.role == "system"), None)
        if system_msg:
            system_msg.content = new_content
        else:
            self.put(Message(role="system", content=new_content))

    def _ensure_tool_calls_complete(self, messages: List[Message]) -> List[Message]:
        """确保所有 tool_calls 都有对应的 tool 响应，防止被打断后悬空 tool_calls 导致上游 400 错误"""
        pending_tool_calls = set()
        result = []

        for msg in messages:
            result.append(msg)
            if msg.role == "assistant" and msg.tool_calls:
                for tc in msg.tool_calls:
                    tc_id = (
                        tc.get("id") if isinstance(tc, dict) else getattr(tc, "id", None)
                    )
                    if tc_id:
                        pending_tool_calls.add(tc_id)
            elif msg.role == "tool" and msg.tool_call_id:
                pending_tool_calls.discard(msg.tool_call_id)

        for missing_id in pending_tool_calls:
            result.append(
                Message(
                    role="tool",
                    content='{"status": "interrupted", "message": "动作已取消/被打断"}',
                    tool_call_id=missing_id,
                )
            )

        return result

    def get_llm_dialogue(self) -> List[Dict[str, str]]:
        dialogue: List[Dict] = []

        system_message = next(
            (msg for msg in self.dialogue if msg.role == "system"), None
        )
        if system_message:
            full_prompt = system_message.content.replace(
                "{{current_time}}", datetime.now().strftime("%H:%M")
            )
            dialogue.append({"role": "system", "content": full_prompt})

        non_system_messages = [m for m in self.dialogue if m.role != "system"]
        fewshot_messages = [m for m in non_system_messages if m.is_temporary]
        for m in self._ensure_tool_calls_complete(fewshot_messages):
            self.getMessages(m, dialogue)

        actual_messages = [m for m in non_system_messages if not m.is_temporary]
        if self.max_messages and len(actual_messages) > self.max_messages:
            actual_messages = actual_messages[-self.max_messages :]
            while actual_messages and actual_messages[0].role == "tool":
                actual_messages.pop(0)

        for m in self._ensure_tool_calls_complete(actual_messages):
            self.getMessages(m, dialogue)

        return dialogue
