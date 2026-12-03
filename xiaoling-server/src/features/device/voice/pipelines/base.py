"""
管道抽象基类 (BasePipeline)
定义交互管道的统一接口契约，规范 Cascade 与 S2S 模式的生命周期与数据分发。
"""
from abc import ABC, abstractmethod
from typing import Dict, Any, TYPE_CHECKING
from config.logger import get_logger

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler

logger = get_logger(__name__)


class BasePipeline(ABC):
    """
    交互管道统一抽象基类：
    负责连接建立、实时音频帧处理、控制信令响应、全双工打断与资源释放。
    """

    def __init__(self, conn: "ConnectionHandler", config: Dict[str, Any]):
        self.conn = conn
        self.config = config

    @property
    @abstractmethod
    def mode(self) -> str:
        """返回当前管道模式标识 ('local' 或 's2s')"""
        pass

    @abstractmethod
    async def on_connect(self, conn: "ConnectionHandler") -> None:
        """当 WebSocket 连接建立握手成功后触发初始化"""
        pass

    @abstractmethod
    async def on_audio_frame(self, conn: "ConnectionHandler", pcm_frame: bytes) -> None:
        """处理来自客户端的 16kHz 16-bit 单声道 PCM 音频帧"""
        pass

    @abstractmethod
    async def on_control_message(self, conn: "ConnectionHandler", msg_json: Dict[str, Any]) -> None:
        """处理来自客户端的 JSON 控制信令 (如 hello, listen, abort 等)"""
        pass

    @abstractmethod
    async def on_client_abort(self, conn: "ConnectionHandler") -> None:
        """处理客户端主动打断事件 (Barge-in / Abort)"""
        pass

    @abstractmethod
    async def close(self) -> None:
        """释放管道所占用的所有网络连接、线程池任务与音频缓冲区"""
        pass
