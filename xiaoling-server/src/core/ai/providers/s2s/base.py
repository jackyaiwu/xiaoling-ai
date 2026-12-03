from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, AsyncIterator, Dict, List, Optional

from core.ai.providers.spec import ProviderSpec


class S2SEventType(str, Enum):
    """跨厂商统一的原生端到端语音大模型 (S2S) 上游事件枚举"""

    SESSION_CREATED = "session_created"
    SPEECH_STARTED = "speech_started"
    SPEECH_STOPPED = "speech_stopped"
    INPUT_TRANSCRIPT = "input_transcript"
    AUDIO_DELTA = "audio_delta"
    TRANSCRIPT_DELTA = "transcript_delta"
    TOOL_CALL = "tool_call"
    RESPONSE_DONE = "response_done"
    ERROR = "error"


@dataclass
class S2SEvent:
    """跨厂商标准化 S2S 流式事件载体（音频统一归一化为客户端 16kHz 16-bit 单声道 PCM）"""

    type: S2SEventType
    text: str = ""
    pcm_16k: bytes = b""
    call_id: str = ""
    tool_name: str = ""
    tool_arguments: str = "{}"
    input_tokens: int = 0
    output_tokens: int = 0
    raw: Dict[str, Any] = field(default_factory=dict)


class BaseS2SProvider(ABC):
    """端到端实时语音交互模型 (Speech-to-Speech) 统一纯异步抽象基类"""

    provider_id: Optional[str] = None

    @property
    @abstractmethod
    def is_connected(self) -> bool:
        """当前上游实时语音长连接是否处于活跃就绪态"""

    @classmethod
    @abstractmethod
    def from_spec(cls, spec: ProviderSpec) -> "BaseS2SProvider":
        """根据标准化 ProviderSpec 构建实例"""

    @abstractmethod
    async def connect(
        self,
        *,
        instructions: str = "",
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """建立上游全双工实时语音连接并注入人设指令与工具集"""

    @abstractmethod
    async def send_audio(self, pcm_16k: bytes) -> None:
        """发送客户端 16kHz 16-bit 单声道 PCM 音频帧至上游（驱动内部自动处理必要的采样率转换）"""

    @abstractmethod
    async def send_text(self, text: str) -> None:
        """发送文本意图并触发原生语音回复"""

    @abstractmethod
    async def send_tool_output(self, call_id: str, output: str) -> None:
        """回传本地/MCP 工具调用结果并触发继续回复"""

    @abstractmethod
    async def cancel_response(self) -> None:
        """触发全双工实时打断 (Barge-in)，通知上游立即停止当前生成"""

    @abstractmethod
    def iter_events(self) -> AsyncIterator[S2SEvent]:
        """持续异步产出标准化的 S2SEvent 事件流"""

    @abstractmethod
    async def test_connection(self) -> str:
        """执行实时语音 WebSocket 握手与鉴权探活验证"""

    @abstractmethod
    async def close(self) -> None:
        """关闭上游长连接并释放重采样状态资源"""
