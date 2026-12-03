from __future__ import annotations

import asyncio
import os
import xml.sax.saxutils as saxutils
from typing import Mapping, Optional, Any

import httpx

from config.logger import get_logger
from core.ai.providers.registry import register_cloud_brand_provider
from core.ai.providers.spec import ProviderSpec
from core.ai.providers.tts.base import BaseTTSProvider

logger = get_logger(__name__)


@register_cloud_brand_provider("tts", ("Azure",))
class AzureTTSProvider(BaseTTSProvider):
    """Azure Cognitive Services Speech TTS 提供者（纯异步非阻塞 httpx 连接池复用实现）"""

    TTS_PARAM_CONFIG = [
        ("ttsVolume", "volume", 0, 100, 50, int),
        ("ttsRate", "speech_rate", -100, 100, 0, int),
        ("ttsPitch", "pitch_rate", -100, 100, 0, int),
    ]

    def __init__(
        self,
        config: Mapping[str, Any] | ProviderSpec,
        delete_audio_file: bool = True,
    ) -> None:
        if isinstance(config, ProviderSpec):
            spec = config
            base_cfg: dict = dict(spec.config_payload)
            if spec.output_dir:
                base_cfg.setdefault("output_dir", spec.output_dir)
        else:
            spec = ProviderSpec.from_dict(config, default_model_type="tts")
            base_cfg = dict(config)

        super().__init__(base_cfg, delete_audio_file)
        self.provider_id = spec.provider_id
        cfg = spec.config_payload

        self.subscription_key = spec.api_key or str(cfg.get("subscription_key") or "")
        self.region = str(cfg.get("region") or "eastasia")
        self.api_url = (
            spec.api_url
            or str(cfg.get("api_url") or "")
            or f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices/v1"
        )
        self.voice = str(
            cfg.get("voice") or spec.model_name or "zh-CN-XiaoxiaoNeural"
        )

        self.output_format = str(
            cfg.get("output_format") or "raw-16khz-16bit-mono-pcm"
        )
        default_format = "pcm" if "pcm" in self.output_format.lower() else "mp3"
        self.audio_file_type = str(cfg.get("format") or default_format)

        volume = cfg.get("volume", 50)
        self.volume = int(volume) if volume not in (None, "") else 50

        speech_rate = cfg.get("rate", 0)
        self.speech_rate = int(speech_rate) if speech_rate not in (None, "") else 0

        pitch_rate = cfg.get("pitch", 0)
        self.pitch_rate = int(pitch_rate) if pitch_rate not in (None, "") else 0

        self._apply_percentage_params(cfg)

        self.azure_rate = f"{self.speech_rate:+}%"
        self.azure_volume = f"{self.volume:+}%"
        self.azure_pitch = f"{self.pitch_rate:+}Hz"

        self._http_client: Optional[httpx.AsyncClient] = None
        self._http_client_loop: Optional[asyncio.AbstractEventLoop] = None

        if not self.subscription_key or not self.subscription_key.strip():
            logger.warning(
                "配置警告: Azure TTS 的 api_key 为空，语音合成接口可能无法正常调用"
            )

    @classmethod
    def from_spec(
        cls, spec: ProviderSpec, *, delete_audio_file: bool = True
    ) -> "AzureTTSProvider":
        return cls(spec, delete_audio_file=delete_audio_file)

    def _build_ssml(self, text: str) -> str:
        escaped_text = saxutils.escape(text)
        lang = "-".join(self.voice.split("-")[:2]) if "-" in self.voice else "zh-CN"
        return (
            f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' "
            f"xmlns:mstts='https://www.w3.org/2001/mstts' xml:lang='{lang}'>"
            f"<voice name='{self.voice}'>"
            f"<prosody rate='{self.azure_rate}' pitch='{self.azure_pitch}' volume='{self.azure_volume}'>"
            f"{escaped_text}"
            f"</prosody>"
            f"</voice>"
            f"</speak>"
        )

    async def _get_http_client(self) -> httpx.AsyncClient:
        current_loop = asyncio.get_running_loop()
        if (
            self._http_client is None
            or self._http_client.is_closed
            or self._http_client_loop is not current_loop
        ):
            if self._http_client is not None and not self._http_client.is_closed:
                try:
                    await self._http_client.aclose()
                except Exception:
                    pass
            self._http_client = httpx.AsyncClient(timeout=self.timeout)
            self._http_client_loop = current_loop
        return self._http_client

    async def text_to_speak(
        self, text: str, output_file: Optional[str] = None
    ) -> Optional[bytes]:
        headers = {
            "Ocp-Apim-Subscription-Key": self.subscription_key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": self.output_format,
            "User-Agent": "xiaoling-server",
        }
        ssml = self._build_ssml(text)

        client = await self._get_http_client()
        response = await client.post(
            self.api_url,
            content=ssml.encode("utf-8"),
            headers=headers,
        )
        if response.status_code == 200:
            if output_file:
                def _write_output(path: str, data: bytes) -> None:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "wb") as audio_file:
                        audio_file.write(data)

                await asyncio.to_thread(_write_output, output_file, response.content)
                return None
            return response.content

        error_msg = (
            f"Azure Speech TTS请求失败: {response.status_code} - {response.text}"
        )
        logger.error(error_msg)
        raise RuntimeError(error_msg)

    async def test_connection(self) -> str:
        if not self.subscription_key:
            raise ValueError("Azure TTS 缺少必需的 API Key")
        data = await self.text_to_speak("你好", None)
        if not data:
            raise ValueError("Azure TTS 返回空音频流")
        return f"Azure TTS ({self.voice}) 语音合成连通正常 ({len(data)} bytes)"

    async def close(self) -> None:
        if self._http_client is not None and not self._http_client.is_closed:
            try:
                await self._http_client.aclose()
            except Exception:
                pass
        self._http_client = None
        self._http_client_loop = None
        await super().close()
