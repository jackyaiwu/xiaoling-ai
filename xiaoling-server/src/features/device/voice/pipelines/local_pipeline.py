"""
本地组合管道 (LocalPipeline: VAD + ASR + LLM + TTS)
完整封箱多模型串联流水线，负责本地组件交互与数据分发。
"""
from typing import Dict, Any, TYPE_CHECKING
from features.device.voice.pipelines.base import BasePipeline
from config.logger import get_logger

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler

logger = get_logger(__name__)


class LocalPipeline(BasePipeline):
    """
    本地组合交互管道 (原 Cascade 模式)：
    数据流向: Opus -> PCM -> VAD (如SileroVAD) -> ASR (如SenseVoice) -> 意图拦截 -> ChatOrchestrator(LLM/MCP) -> TTS -> Opus
    """

    @property
    def mode(self) -> str:
        return "local"

    async def on_connect(self, conn: "ConnectionHandler") -> None:
        """连接建立，触发原有本地多模块组件后台初始化"""
        if hasattr(conn, "_background_initialize"):
            await conn._background_initialize()

    async def on_audio_frame(self, conn: "ConnectionHandler", pcm_frame: bytes) -> None:
        """接收客户端 PCM 帧并非阻塞投递到 ASR 有界消费队列"""
        if conn.vad is None or conn.asr is None:
            return
        if hasattr(conn, "enqueue_asr_pcm_frame"):
            conn.enqueue_asr_pcm_frame(pcm_frame)
        elif hasattr(conn, "asr_audio_queue"):
            conn.asr_audio_queue.put_nowait(pcm_frame)

    async def on_control_message(self, conn: "ConnectionHandler", msg_json: Dict[str, Any]) -> None:
        """分发文本控制信令"""
        from features.device.voice.handlers.textHandle import handleTextMessage
        await handleTextMessage(conn, msg_json)

    async def on_client_abort(self, conn: "ConnectionHandler") -> None:
        """响应客户端打断"""
        from features.device.voice.handlers.abortHandle import handleAbortMessage
        await handleAbortMessage(conn)

    async def close(self) -> None:
        """本地组件资源随 ConnectionHandler.close() 统一释放"""
        pass
