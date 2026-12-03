from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, Generator, List, Optional, Tuple

from core.ai.providers.spec import ProviderSpec


class BaseLLMProvider(ABC):
    """大语言模型对话与工具调用统一抽象基类"""

    provider_id: Optional[str] = None

    @classmethod
    @abstractmethod
    def from_spec(cls, spec: ProviderSpec) -> "BaseLLMProvider":
        """根据标准化 ProviderSpec 构建实例"""

    @abstractmethod
    def response(
        self, session_id: str, dialogue: List[Dict[str, Any]], **kwargs: Any
    ) -> Generator[str, None, None]:
        """流式生成对话回复 token"""

    def response_with_functions(
        self,
        session_id: str,
        dialogue: List[Dict[str, Any]],
        functions: Optional[List[Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> Generator[Tuple[str, Optional[Any]], None, None]:
        """流式生成对话回复与 Tool Calls"""
        for token in self.response(session_id, dialogue, **kwargs):
            yield token, None

    def get_and_clear_session_usage(self, session_id: str) -> Dict[str, int]:
        return {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}

    @abstractmethod
    async def test_connection(self) -> str:
        """执行轻量级连通性、密钥鉴权与模型标识探活校验"""

    async def close(self) -> None:
        """异步释放底层连接池"""
        return None
