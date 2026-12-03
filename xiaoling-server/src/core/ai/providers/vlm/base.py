from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from core.ai.providers.spec import ProviderSpec


class BaseVLMProvider(ABC):
    """多模态视觉理解模型 (VLM) 统一纯异步抽象基类"""

    provider_id: Optional[str] = None

    @classmethod
    @abstractmethod
    def from_spec(cls, spec: ProviderSpec) -> "BaseVLMProvider":
        """根据标准化 ProviderSpec 构建实例"""

    @abstractmethod
    async def analyze_image(
        self,
        question: str,
        image_base64: str,
        *,
        mime_type: str = "image/jpeg",
        system_prompt: Optional[str] = None,
    ) -> str:
        """对图片进行纯异步视觉问答分析"""

    @abstractmethod
    async def test_connection(self) -> str:
        """执行轻量级连通性与鉴权校验"""

    async def close(self) -> None:
        """释放底层连接池"""
        return None
