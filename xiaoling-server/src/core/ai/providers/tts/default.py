from __future__ import annotations

import os
import uuid
from typing import Any, Mapping, Optional

from config.logger import get_logger
from core.ai.providers.spec import ProviderSpec
from core.ai.providers.tts.base import BaseTTSProvider

logger = get_logger(__name__)


class DefaultTTS(BaseTTSProvider):
    """未绑定或无可用 TTS 配置时的静默占位提供者"""

    def __init__(
        self, config: Mapping[str, Any], delete_audio_file: bool = True
    ) -> None:
        super().__init__(config, delete_audio_file)

    @classmethod
    def from_spec(
        cls, spec: ProviderSpec, *, delete_audio_file: bool = True
    ) -> "DefaultTTS":
        return cls(spec.config_payload, delete_audio_file=delete_audio_file)

    def generate_filename(self, extension: Optional[str] = None) -> str:
        ext = extension or ".wav"
        return os.path.join(self.output_dir, f"{uuid.uuid4()}{ext}")

    async def text_to_speak(
        self, text: str, output_file: Optional[str] = None
    ) -> Optional[bytes]:
        logger.error("无法实例化有效 TTS 服务，请检查智能体模型配置")
        return None

    async def test_connection(self) -> str:
        raise RuntimeError("DefaultTTS 仅为占位驱动，不支持连通性测试")
