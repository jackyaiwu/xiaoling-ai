from __future__ import annotations

import contextlib
from typing import Any, Dict, Generator, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlparse

from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    OpenAI,
    RateLimitError,
    Timeout,
)

from config.logger import get_logger
from core.ai.providers.llm.base import BaseLLMProvider
from core.ai.providers.registry import register_cloud_protocol_provider
from core.ai.providers.spec import ProviderSpec

logger = get_logger(__name__)

THINKING_DISABLED_DOMAINS = {
    "aliyuncs.com": {"enable_thinking": False},
    "deepseek.com": {"thinking": {"type": "disabled"}},
    "bigmodel.cn": {"thinking": {"type": "disabled"}},
    "moonshot.cn": {"thinking": {"type": "disabled"}},
    "volces.com": {"thinking": {"type": "disabled"}},
}


@register_cloud_protocol_provider("llm", ("OpenAI",))
class OpenAICompatibleLLM(BaseLLMProvider):
    """
    统一 OpenAI 兼容协议大模型提供者 (Core AI Provider: LLM)。
    适用于 OpenAI、Azure、DeepSeek、通义千问、火山方舟、智谱、MiniMax 等所有标准 /chat/completions 兼容服务商。
    """

    def __init__(self, config: Mapping[str, Any] | ProviderSpec) -> None:
        if isinstance(config, ProviderSpec):
            spec = config
        else:
            spec = ProviderSpec.from_dict(config, default_model_type="llm")

        cfg = spec.config_payload
        self.provider_id: Optional[str] = spec.provider_id
        if not isinstance(config, ProviderSpec) and "model_name" in config:
            self.model_name: str = str(config["model_name"])
        else:
            self.model_name = spec.model_name or str(cfg.get("model_name") or "deepseek-chat")
        self.api_key: str = spec.api_key
        self.base_url: str = spec.api_url or "https://api.deepseek.com"
        self.max_retries: int = int(cfg.get("max_retries", 2))
        self.max_context_turns: int = int(cfg.get("max_context_turns") or 10)

        timeout_config = cfg.get("timeout")
        if isinstance(timeout_config, Mapping):
            custom_timeout = Timeout(
                pool=float(timeout_config.get("pool", 2.0)),
                connect=float(timeout_config.get("connect", 3.0)),
                write=float(timeout_config.get("write", 5.0)),
                read=float(timeout_config.get("read", 60.0)),
            )
        elif isinstance(timeout_config, (int, float)) and timeout_config > 0:
            custom_timeout = Timeout(float(timeout_config))
        else:
            custom_timeout = Timeout(300.0)

        param_defaults = {
            "max_tokens": int,
            "max_completion_tokens": int,
            "temperature": lambda x: round(float(x), 2),
            "top_p": lambda x: round(float(x), 2),
            "frequency_penalty": lambda x: round(float(x), 2),
        }
        for param, converter in param_defaults.items():
            value = cfg.get(param)
            try:
                setattr(
                    self,
                    param,
                    converter(value) if value not in (None, "") else None,
                )
            except (ValueError, TypeError):
                setattr(self, param, None)

        if not self.api_key:
            logger.warning("配置警告: LLM 的 api_key 为空，大模型接口可能无法正常调用")

        self.client: OpenAI = OpenAI(
            api_key=self.api_key or "sk-placeholder",
            base_url=self.base_url,
            timeout=custom_timeout,
            max_retries=self.max_retries,
        )
        self.async_client: AsyncOpenAI = AsyncOpenAI(
            api_key=self.api_key or "sk-placeholder",
            base_url=self.base_url,
            timeout=custom_timeout,
            max_retries=self.max_retries,
        )
        self._session_usages: Dict[str, Dict[str, int]] = {}

    @classmethod
    def from_spec(cls, spec: ProviderSpec) -> "OpenAICompatibleLLM":
        return cls(spec)

    def set_session_usage(self, session_id: str, usage_info: Any) -> None:
        if not session_id or not usage_info:
            return
        input_tokens = (
            getattr(usage_info, "prompt_tokens", None)
            or getattr(usage_info, "input_tokens", None)
            or 0
        )
        output_tokens = (
            getattr(usage_info, "completion_tokens", None)
            or getattr(usage_info, "output_tokens", None)
            or 0
        )
        total_tokens = getattr(usage_info, "total_tokens", 0) or (
            input_tokens + output_tokens
        )
        self._session_usages[session_id] = {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
        }

    def get_and_clear_session_usage(self, session_id: str) -> Dict[str, int]:
        return self._session_usages.pop(
            session_id,
            {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        )

    async def close(self) -> None:
        try:
            await self.async_client.close()
        except Exception as e:
            logger.warning(f"关闭异步 OpenAI 客户端连接池异常: {e}")
        try:
            self.client.close()
        except Exception as e:
            logger.warning(f"关闭同步 OpenAI 客户端连接池异常: {e}")

    @staticmethod
    def normalize_dialogue(dialogue: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [
            {**msg, "content": msg.get("content", "")}
            if ("role" in msg and "content" not in msg)
            else msg
            for msg in dialogue
        ]

    def _apply_thinking_disabled(self, request_params: Dict[str, Any]) -> None:
        domain = urlparse(self.base_url or "").netloc
        for disabled_domain, params in THINKING_DISABLED_DOMAINS.items():
            if disabled_domain in domain:
                request_params.setdefault("extra_body", {}).update(params)
                break

    def _is_reasoning_model(self) -> bool:
        m = (self.model_name or "").lower()
        return m.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4"))

    def _build_optional_params(self, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        params: Dict[str, Any] = {}
        is_reasoning = self._is_reasoning_model()
        max_comp = kwargs.get("max_completion_tokens", self.max_completion_tokens)
        max_tok = kwargs.get("max_tokens", self.max_tokens)
        if max_comp is not None:
            params["max_completion_tokens"] = max_comp
        elif max_tok is not None:
            if is_reasoning:
                params["max_completion_tokens"] = max_tok
            else:
                params["max_tokens"] = max_tok

        for key in ("temperature", "top_p", "frequency_penalty"):
            val = kwargs.get(key, getattr(self, key, None))
            if val is not None:
                if is_reasoning and key == "temperature" and float(val) != 1.0:
                    continue
                params[key] = val
        return params

    def response(
        self, session_id: str, dialogue: List[Dict[str, Any]], **kwargs: Any
    ) -> Generator[str, None, None]:
        dialogue = self.normalize_dialogue(dialogue)
        request_params: Dict[str, Any] = {
            "model": self.model_name,
            "messages": dialogue,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        request_params.update(self._build_optional_params(kwargs))
        self._apply_thinking_disabled(request_params)

        raw_stream = None
        try:
            raw_stream = self.client.chat.completions.create(**request_params)
            stream_ctx = (
                raw_stream
                if hasattr(raw_stream, "__enter__")
                else contextlib.nullcontext(raw_stream)
            )
            with stream_ctx as stream:
                is_active = True
                for chunk in stream:
                    if getattr(chunk, "choices", None) and len(chunk.choices) > 0:
                        delta = chunk.choices[0].delta
                        content = getattr(delta, "content", "") if delta else ""
                        if content:
                            if "<think>" in content:
                                is_active = False
                                content = content.split("<think>")[0]
                            if "</think>" in content:
                                is_active = True
                                content = content.split("</think>")[-1]
                            if is_active and content:
                                yield content

                    if getattr(chunk, "usage", None) is not None:
                        usage_info = chunk.usage
                        self.set_session_usage(session_id, usage_info)
                        logger.info(
                            f"[{session_id}] Token 消耗：输入 {getattr(usage_info, 'prompt_tokens', '未知')}，"
                            f"输出 {getattr(usage_info, 'completion_tokens', '未知')}"
                        )
        except (
            AuthenticationError,
            RateLimitError,
            APITimeoutError,
            APIConnectionError,
            APIError,
        ) as e:
            logger.error(f"[{session_id}] OpenAI 兼容接口请求异常: {e}")
            raise
        finally:
            if (
                raw_stream is not None
                and hasattr(raw_stream, "close")
                and not hasattr(raw_stream, "__enter__")
            ):
                raw_stream.close()

    def response_with_functions(
        self,
        session_id: str,
        dialogue: List[Dict[str, Any]],
        functions: Optional[List[Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> Generator[Tuple[str, Optional[Any]], None, None]:
        dialogue = self.normalize_dialogue(dialogue)
        request_params: Dict[str, Any] = {
            "model": self.model_name,
            "messages": dialogue,
            "stream": True,
            "tools": functions,
            "stream_options": {"include_usage": True},
        }
        request_params.update(self._build_optional_params(kwargs))
        self._apply_thinking_disabled(request_params)

        raw_stream = None
        try:
            raw_stream = self.client.chat.completions.create(**request_params)
            stream_ctx = (
                raw_stream
                if hasattr(raw_stream, "__enter__")
                else contextlib.nullcontext(raw_stream)
            )
            with stream_ctx as stream:
                for chunk in stream:
                    if getattr(chunk, "choices", None) and len(chunk.choices) > 0:
                        delta = chunk.choices[0].delta
                        content = getattr(delta, "content", "") or ""
                        tool_calls = getattr(delta, "tool_calls", None)
                        yield content, tool_calls

                    if getattr(chunk, "usage", None) is not None:
                        usage_info = chunk.usage
                        self.set_session_usage(session_id, usage_info)
                        logger.info(
                            f"[{session_id}] Token 消耗：输入 {getattr(usage_info, 'prompt_tokens', '未知')}，"
                            f"输出 {getattr(usage_info, 'completion_tokens', '未知')}"
                        )
        except (
            AuthenticationError,
            RateLimitError,
            APITimeoutError,
            APIConnectionError,
            APIError,
        ) as e:
            logger.error(f"[{session_id}] OpenAI Tools 请求异常: {e}")
            raise
        finally:
            if (
                raw_stream is not None
                and hasattr(raw_stream, "close")
                and not hasattr(raw_stream, "__enter__")
            ):
                raw_stream.close()

    async def test_connection(self) -> str:
        if not self.api_key:
            raise ValueError("LLM 提供商缺少必需的密钥配置 (api_key)")
        if not self.base_url:
            raise ValueError("LLM 提供商缺少必需的接口地址 (api_url)")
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
            raise ValueError("上游接口未返回有效 choices 响应")
        return f"LLM 模型 {getattr(resp, 'model', None) or self.model_name} 响应正常"


class FailoverLLMProvider(BaseLLMProvider):
    """
    多候选主备自动切换 LLM 包装器：
    当主 LLM 在首包产出前发生超时、限流或 5xx 异常时，无感切换至下一个备选 LLM，
    并动态更新 provider_id 以准确记录本次回复的实际模型来源。
    """

    def __init__(self, providers: Sequence[BaseLLMProvider]) -> None:
        if not providers:
            raise ValueError("FailoverLLMProvider 至少需要 1 个候选 LLM 实例")
        self._providers: List[BaseLLMProvider] = list(providers)
        self._active: BaseLLMProvider = self._providers[0]
        self.provider_id = self._active.provider_id

    @classmethod
    def from_spec(cls, spec: ProviderSpec) -> "FailoverLLMProvider":
        return cls([OpenAICompatibleLLM.from_spec(spec)])

    def response(
        self, session_id: str, dialogue: List[Dict[str, Any]], **kwargs: Any
    ) -> Generator[str, None, None]:
        last_err: Optional[Exception] = None
        total = len(self._providers)
        for idx, cand in enumerate(self._providers):
            emitted = False
            try:
                for token in cand.response(session_id, dialogue, **kwargs):
                    if not emitted:
                        emitted = True
                        self._active = cand
                        self.provider_id = cand.provider_id
                    yield token
                self._active = cand
                self.provider_id = cand.provider_id
                return
            except Exception as err:
                last_err = err
                if emitted or idx + 1 >= total:
                    raise
                logger.warning(
                    f"[{session_id}] [LLM_FAILOVER] 候选 LLM ({idx + 1}/{total}) 首包前异常，自动切换备选: {err}"
                )
        if last_err is not None:
            raise last_err

    def response_with_functions(
        self,
        session_id: str,
        dialogue: List[Dict[str, Any]],
        functions: Optional[List[Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> Generator[Tuple[str, Optional[Any]], None, None]:
        last_err: Optional[Exception] = None
        total = len(self._providers)
        for idx, cand in enumerate(self._providers):
            emitted = False
            try:
                for content, tool_calls in cand.response_with_functions(
                    session_id, dialogue, functions=functions, **kwargs
                ):
                    if not emitted and (content or tool_calls):
                        emitted = True
                        self._active = cand
                        self.provider_id = cand.provider_id
                    yield content, tool_calls
                self._active = cand
                self.provider_id = cand.provider_id
                return
            except Exception as err:
                last_err = err
                if emitted or idx + 1 >= total:
                    raise
                logger.warning(
                    f"[{session_id}] [LLM_FAILOVER] 候选 LLM Tools ({idx + 1}/{total}) 首包前异常，自动切换备选: {err}"
                )
        if last_err is not None:
            raise last_err

    def get_and_clear_session_usage(self, session_id: str) -> Dict[str, int]:
        return self._active.get_and_clear_session_usage(session_id)

    async def test_connection(self) -> str:
        return await self._providers[0].test_connection()

    async def close(self) -> None:
        for p in self._providers:
            try:
                await p.close()
            except Exception:
                pass
