from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional
from urllib.parse import urlparse

from openai import APIError, AsyncOpenAI, Timeout

from config.logger import get_logger
from core.ai.providers.llm.openai_compat import THINKING_DISABLED_DOMAINS
from core.ai.providers.registry import register_cloud_protocol_provider
from core.ai.providers.spec import ProviderSpec
from core.ai.providers.vlm.base import BaseVLMProvider

logger = get_logger(__name__)


@register_cloud_protocol_provider("vlm", ("OpenAI",))
class OpenAICompatibleVLM(BaseVLMProvider):
    """
    统一 OpenAI 兼容协议视觉理解大模型提供者 (Core AI Provider: VLM)。
    专用于 /dev/vision 硬件摄像头拍照理解，彻底与文本对话 LLMProvider 解耦。
    """

    def __init__(self, config: Mapping[str, Any] | ProviderSpec) -> None:
        if isinstance(config, ProviderSpec):
            spec = config
        else:
            spec = ProviderSpec.from_dict(config, default_model_type="vlm")

        cfg = spec.config_payload
        self.provider_id = spec.provider_id
        self.model_name = (spec.model_name or str(cfg.get("model_name") or "")).strip()
        self.api_key = spec.api_key
        self.base_url = spec.api_url
        if not self.model_name:
            raise ValueError("VLM 提供商缺少必需的模型名称 (model_name)")
        if not self.api_key:
            raise ValueError("VLM 提供商缺少必需的密钥配置 (api_key)")
        if not self.base_url:
            raise ValueError("VLM 提供商缺少必需的接口地址 (api_url)")

        max_retries = int(cfg.get("max_retries", 1))
        timeout_val = cfg.get("timeout", 60.0)
        custom_timeout = (
            Timeout(float(timeout_val))
            if isinstance(timeout_val, (int, float)) and timeout_val > 0
            else Timeout(60.0)
        )
        self.temperature = (
            round(float(cfg["temperature"]), 2)
            if cfg.get("temperature") not in (None, "")
            else None
        )
        self.max_tokens = (
            int(cfg["max_tokens"]) if cfg.get("max_tokens") not in (None, "") else None
        )
        self.max_completion_tokens = (
            int(cfg["max_completion_tokens"])
            if cfg.get("max_completion_tokens") not in (None, "")
            else None
        )
        self.async_client = AsyncOpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=custom_timeout,
            max_retries=max_retries,
        )

    @classmethod
    def from_spec(cls, spec: ProviderSpec) -> "OpenAICompatibleVLM":
        return cls(spec)

    def _is_reasoning_model(self) -> bool:
        m = self.model_name.lower()
        return m.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4"))

    def _apply_thinking_disabled(self, request_params: Dict[str, Any]) -> None:
        domain = urlparse(self.base_url).netloc
        for disabled_domain, params in THINKING_DISABLED_DOMAINS.items():
            if disabled_domain in domain:
                request_params.setdefault("extra_body", {}).update(params)
                break

    async def analyze_image(
        self,
        question: str,
        image_base64: str,
        *,
        mime_type: str = "image/jpeg",
        system_prompt: Optional[str] = None,
    ) -> str:
        prompt_question = f"{question}(请使用中文回复)"
        messages: List[Dict[str, Any]] = []
        if system_prompt and system_prompt.strip():
            messages.append({"role": "system", "content": system_prompt.strip()})
        messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_question},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{mime_type};base64,{image_base64}"
                        },
                    },
                ],
            }
        )

        request_params: Dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "stream": False,
        }
        is_reasoning = self._is_reasoning_model()
        if self.max_completion_tokens is not None:
            request_params["max_completion_tokens"] = self.max_completion_tokens
        elif self.max_tokens is not None:
            key = "max_completion_tokens" if is_reasoning else "max_tokens"
            request_params[key] = self.max_tokens
        if self.temperature is not None and not (is_reasoning and self.temperature != 1.0):
            request_params["temperature"] = self.temperature
        self._apply_thinking_disabled(request_params)

        try:
            resp = await self.async_client.chat.completions.create(**request_params)
            if resp.choices and len(resp.choices) > 0:
                return resp.choices[0].message.content or ""
            return ""
        except APIError as e:
            logger.error(
                f"VLM 视觉分析请求失败: {e} (status_code={getattr(e, 'status_code', None)})"
            )
            raise

    async def test_connection(self) -> str:
        request_params: Dict[str, Any] = {
            "model": self.model_name,
            "messages": [{"role": "user", "content": "ping"}],
            "stream": False,
        }
        if self._is_reasoning_model():
            request_params["max_completion_tokens"] = 64
        else:
            request_params["max_tokens"] = 16
        self._apply_thinking_disabled(request_params)

        resp = await self.async_client.with_options(
            timeout=15.0, max_retries=0
        ).chat.completions.create(**request_params)
        if not resp or not getattr(resp, "choices", None):
            raise ValueError("上游 VLM 接口未返回有效 choices 响应")
        return f"VLM 模型 {getattr(resp, 'model', None) or self.model_name} 响应正常"

    async def close(self) -> None:
        try:
            await self.async_client.close()
        except Exception as e:
            logger.warning(f"关闭异步 VLM 客户端连接池异常: {e}")
