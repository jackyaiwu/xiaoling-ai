from __future__ import annotations

import audioop
import base64
import json
from typing import Any, AsyncIterator, Dict, List, Mapping, Optional

import websockets

from config.logger import get_logger
from core.ai.providers.registry import register_cloud_brand_provider
from core.ai.providers.s2s.base import BaseS2SProvider, S2SEvent, S2SEventType
from core.ai.providers.spec import ProviderSpec
from core.security.ssrf import validate_outbound_service_url_async

logger = get_logger(__name__)


@register_cloud_brand_provider("s2s", ("OpenAI", "Azure"))
class OpenAIRealtimeS2SProvider(BaseS2SProvider):
    """
    OpenAI / Azure OpenAI Realtime API 原生实时语音大模型提供者。
    封装所有厂商专属 WebSocket 鉴权头、JSON 控制信令与 16kHz <-> 24kHz 有状态连续重采样。
    """

    def __init__(self, config: Mapping[str, Any] | ProviderSpec) -> None:
        if isinstance(config, ProviderSpec):
            spec = config
        else:
            spec = ProviderSpec.from_dict(config, default_model_type="s2s")

        cfg = spec.config_payload
        self.provider_id = spec.provider_id
        self.model_name = spec.model_name or str(cfg.get("model_name") or "")
        self.url = spec.api_url or str(cfg.get("url") or "")
        self.api_key = spec.api_key or str(cfg.get("api_key") or "")
        self.sample_rate = int(cfg.get("sample_rate") or 24000)
        self.client_sample_rate = 16000
        self.voice = str(cfg.get("voice") or "").strip() or None

        self.upstream_ws: Any = None
        self._connected = False
        self._up_ratecv_state: Any = None
        self._down_ratecv_state: Any = None

    @classmethod
    def from_spec(cls, spec: ProviderSpec) -> "OpenAIRealtimeS2SProvider":
        return cls(spec)

    @property
    def is_connected(self) -> bool:
        return (
            self._connected
            and self.upstream_ws is not None
            and not getattr(self.upstream_ws, "closed", False)
        )

    async def _validate_ws_url(self) -> None:
        check_url = self.url.strip()
        if check_url.startswith("wss://"):
            check_url = "https://" + check_url[6:]
        elif check_url.startswith("ws://"):
            check_url = "http://" + check_url[5:]
        await validate_outbound_service_url_async(check_url, strict_dns=False)

    def _build_headers(self) -> Dict[str, str]:
        return {
            "api-key": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
            "OpenAI-Beta": "realtime=v1",
        }

    async def _send_json(self, payload: Dict[str, Any]) -> None:
        if not self.is_connected:
            return
        raw = json.dumps(payload, ensure_ascii=False)
        if hasattr(self.upstream_ws, "send_str"):
            await self.upstream_ws.send_str(raw)
        else:
            await self.upstream_ws.send(raw)

    async def connect(
        self,
        *,
        instructions: str = "",
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        if not self.url or not self.api_key:
            logger.debug("未配置完整的 S2S URL/API Key，保持离线模拟态")
            return

        await self._validate_ws_url()
        self._up_ratecv_state = None
        self._down_ratecv_state = None

        self.upstream_ws = await websockets.connect(
            self.url, additional_headers=self._build_headers()
        )
        self._connected = True
        logger.info(f"成功建立 OpenAI/Azure Realtime S2S 连接: {self.url}")

        session_patch: Dict[str, Any] = {}
        if instructions and instructions.strip():
            session_patch["instructions"] = instructions.strip()
        if self.voice:
            session_patch["voice"] = self.voice
        if tools:
            realtime_tools = []
            for t in tools:
                fn = t.get("function") if isinstance(t, Mapping) else None
                if isinstance(fn, Mapping) and fn.get("name"):
                    realtime_tools.append(
                        {
                            "type": "function",
                            "name": fn["name"],
                            "description": fn.get("description", ""),
                            "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
                        }
                    )
            if realtime_tools:
                session_patch["tools"] = realtime_tools

        if session_patch:
            await self._send_json({"type": "session.update", "session": session_patch})

    async def send_audio(self, pcm_16k: bytes) -> None:
        if not self.is_connected:
            logger.warning("[S2S_UPSTREAM_WARN] 上游 S2S 未连接，音频帧被丢弃")
            return
        pcm_to_send = pcm_16k
        if self.sample_rate != self.client_sample_rate and len(pcm_16k) % 2 == 0:
            pcm_to_send, self._up_ratecv_state = audioop.ratecv(
                pcm_16k,
                2,
                1,
                self.client_sample_rate,
                self.sample_rate,
                self._up_ratecv_state,
            )
        await self._send_json(
            {
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(pcm_to_send).decode("utf-8"),
            }
        )

    async def send_text(self, text: str) -> None:
        if not self.is_connected:
            return
        await self._send_json(
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": text}],
                },
            }
        )
        await self._send_json({"type": "response.create"})

    async def send_tool_output(self, call_id: str, output: str) -> None:
        if not self.is_connected:
            return
        await self._send_json(
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": output,
                },
            }
        )
        await self._send_json({"type": "response.create"})

    async def cancel_response(self) -> None:
        if not self.is_connected:
            return
        self._down_ratecv_state = None
        try:
            await self._send_json({"type": "response.cancel"})
        except Exception as e:
            logger.debug(f"发送 S2S 取消信号忽略异常: {e}")

    async def iter_events(self) -> AsyncIterator[S2SEvent]:
        if not self.upstream_ws:
            return
        try:
            async for raw_msg in self.upstream_ws:
                if isinstance(raw_msg, bytes):
                    raw_msg = raw_msg.decode("utf-8")
                event = json.loads(raw_msg)
                etype = event.get("type", "")

                if etype == "session.created":
                    yield S2SEvent(type=S2SEventType.SESSION_CREATED, raw=event)
                elif etype == "input_audio_buffer.speech_started":
                    yield S2SEvent(type=S2SEventType.SPEECH_STARTED, raw=event)
                elif etype == "input_audio_buffer.speech_stopped":
                    yield S2SEvent(type=S2SEventType.SPEECH_STOPPED, raw=event)
                elif etype == "conversation.item.input_audio_transcription.completed":
                    yield S2SEvent(
                        type=S2SEventType.INPUT_TRANSCRIPT,
                        text=str(event.get("transcript") or ""),
                        raw=event,
                    )
                elif etype in ("response.audio.delta", "response.output_audio.delta"):
                    b64 = event.get("delta", "")
                    if b64:
                        raw_pcm = base64.b64decode(b64)
                        pcm_16k = raw_pcm
                        if (
                            self.sample_rate != self.client_sample_rate
                            and len(raw_pcm) % 2 == 0
                        ):
                            pcm_16k, self._down_ratecv_state = audioop.ratecv(
                                raw_pcm,
                                2,
                                1,
                                self.sample_rate,
                                self.client_sample_rate,
                                self._down_ratecv_state,
                            )
                        yield S2SEvent(
                            type=S2SEventType.AUDIO_DELTA, pcm_16k=pcm_16k, raw=event
                        )
                elif etype in (
                    "response.audio_transcript.delta",
                    "response.output_audio_transcript.delta",
                ):
                    yield S2SEvent(
                        type=S2SEventType.TRANSCRIPT_DELTA,
                        text=str(event.get("delta") or ""),
                        raw=event,
                    )
                elif etype == "response.function_call_arguments.done":
                    yield S2SEvent(
                        type=S2SEventType.TOOL_CALL,
                        call_id=str(event.get("call_id") or ""),
                        tool_name=str(event.get("name") or ""),
                        tool_arguments=str(event.get("arguments") or "{}"),
                        raw=event,
                    )
                elif etype == "response.done":
                    self._down_ratecv_state = None
                    usage = (event.get("response") or {}).get("usage") or {}
                    yield S2SEvent(
                        type=S2SEventType.RESPONSE_DONE,
                        input_tokens=int(usage.get("input_tokens") or 0),
                        output_tokens=int(usage.get("output_tokens") or 0),
                        raw=event,
                    )
                elif etype == "error":
                    yield S2SEvent(
                        type=S2SEventType.ERROR,
                        text=json.dumps(event.get("error") or event, ensure_ascii=False),
                        raw=event,
                    )
        except websockets.ConnectionClosed as cc:
            logger.warning(f"上游 S2S 连接已关闭: {cc}")
        finally:
            self._connected = False

    async def test_connection(self) -> str:
        if not self.url:
            raise ValueError("S2S 缺少必需的 WebSocket 接口地址 (api_url)")
        if not self.api_key:
            raise ValueError("S2S 缺少必需的 API Key")
        await self._validate_ws_url()
        ws = await websockets.connect(
            self.url, additional_headers=self._build_headers(), open_timeout=10.0
        )
        await ws.close()
        return f"Realtime S2S ({self.model_name or 'realtime'}) 握手鉴权成功"

    async def close(self) -> None:
        self._connected = False
        self._up_ratecv_state = None
        self._down_ratecv_state = None
        if self.upstream_ws is not None:
            try:
                await self.upstream_ws.close()
            except Exception:
                pass
            self.upstream_ws = None
