"""
管道工厂类 (PipelineFactory)
负责根据智能体配置的 pipeline_type ('local' 或 's2s') 实例化对应的管道实现。
"""
from typing import Optional, TYPE_CHECKING
from features.device.voice.pipelines.base import BasePipeline
from features.device.voice.pipelines.local_pipeline import LocalPipeline
from features.device.voice.pipelines.s2s_pipeline import S2SPipeline
from config.logger import get_logger

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler

logger = get_logger(__name__)


class PipelineFactory:
    """管道工厂：支持 local (本地组合) 与 s2s (原生端到端) 的动态切换与生命周期装配"""

    @staticmethod
    def create(conn: "ConnectionHandler", mode: Optional[str] = None) -> BasePipeline:
        target_mode = mode or (conn.session.agent.pipeline_type if hasattr(conn, "session") else None)
        if not target_mode:
            raise ValueError("Pipeline mode is not specified. Expected 'local' or 's2s'.")

        target_mode = str(target_mode).lower().strip()

        if target_mode == "local":
            logger.info(f"[{getattr(conn, 'session_id', 'no-id')}] [PIPELINE] 启用本地多模块组合模式 (Local: VAD+ASR+LLM+TTS)")
            return LocalPipeline(conn, conn.config)

        elif target_mode == "s2s":
            agent_s2s_cfg = (
                getattr(conn.session.agent, "s2s_config", None)
                if hasattr(conn, "session")
                else None
            )
            if "s2s" not in conn.config and not agent_s2s_cfg:
                raise ValueError("Missing 's2s' configuration block when pipeline.mode is set to 's2s'")
            logger.info(f"[{getattr(conn, 'session_id', 'no-id')}] [PIPELINE] 启用原生端到端模式 (S2S: Speech-to-Speech)")
            return S2SPipeline(conn, conn.config)

        else:
            raise ValueError(f"Unsupported pipeline mode: '{target_mode}'. Expected 'local' or 's2s'.")
