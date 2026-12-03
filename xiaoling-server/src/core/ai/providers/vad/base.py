from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Optional

from core.ai.providers.spec import ProviderSpec


class BaseVADProvider(ABC):
    """语音活动检测 (VAD) 统一抽象基类"""

    provider_id: Optional[str] = None

    @classmethod
    @abstractmethod
    def from_spec(cls, spec: ProviderSpec) -> "BaseVADProvider":
        """根据标准化 ProviderSpec 构建实例"""

    @abstractmethod
    def is_vad(self, conn: Any, pcm_frame: bytes) -> bool:
        """检测单帧 PCM 音频数据中的人声活动"""

    def release_conn_resources(self, conn: Any) -> None:
        """释放绑定在单连接会话上的流式隐状态"""
        return None

    @abstractmethod
    async def test_connection(self) -> str:
        """执行模型权重完整性与轻量推理自检，返回诊断摘要"""

    async def close(self) -> None:
        """释放资源"""
        return None
