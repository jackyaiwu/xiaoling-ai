"""
原生端到端语音管道 (S2SPipeline: Speech-to-Speech)
专职负责：
1. 通过统一 ProviderFactory 实例化并管理 BaseS2SProvider（彻底解耦具体厂商 WebSocket 协议与重采样细节，支持多候选主备容灾）；
2. 下行 16kHz PCM -> 60ms Opus 切片编码与设备端状态机流控；
3. 全双工实时打断 (Barge-in) 与 MCP 工具调用桥接；
4. 会话聊天消息持久化与 TurnMetrics 全链路耗时归档。
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import TYPE_CHECKING, Any, Dict, List, Optional

import opuslib_next

from config.logger import get_logger
from core.ai.providers.factory import create_s2s_provider
from core.ai.providers.s2s.base import BaseS2SProvider, S2SEventType
from features.device.voice.handlers.sendAudioHandle import send_tts_message
from features.device.voice.pipelines.base import BasePipeline

if TYPE_CHECKING:
    from features.device.voice.connection import ConnectionHandler

logger = get_logger(__name__)


class S2SPipeline(BasePipeline):
    """原生端到端流式语音管道（厂商协议由 BaseS2SProvider 插件化承载）"""

    def __init__(self, conn: "ConnectionHandler", config: Dict[str, Any]):
        super().__init__(conn, config)
        self._candidates = self._resolve_s2s_candidates(conn, config)
        primary_spec = self._candidates[0]
        self.provider = str(primary_spec.get("brand_name") or "openai")
        self.provider_cfg = dict(primary_spec)
        self.s2s_provider: BaseS2SProvider = create_s2s_provider(
            primary_spec, system_config=config
        )

        self.sample_rate = int(
            (primary_spec.get("config_payload") or {}).get(
                "sample_rate", primary_spec.get("sample_rate", 24000)
            )
        )
        self.client_sample_rate = 16000
        self._listen_upstream_task: Optional[asyncio.Task] = None
        self._connect_lock = asyncio.Lock()
        self._encoder: Optional[opuslib_next.Encoder] = None
        self._pcm_output_buffer = bytearray()
        self._is_connected = False
        self._recv_audio_frame_count = 0
        self._tts_started = False
        self._text_buffer = ""
        self._full_response_text = ""
        self._s2s_turn_start_ts: Optional[float] = None

    @staticmethod
    def _resolve_s2s_candidates(
        conn: "ConnectionHandler", config: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        if hasattr(conn, "session") and hasattr(conn.session, "agent"):
            agent = conn.session.agent
            if hasattr(agent, "get_candidates"):
                cands = agent.get_candidates("s2s")
                if isinstance(cands, list) and cands:
                    return list(cands)
            agent_s2s_cfg = getattr(agent, "s2s_config", None)
            if isinstance(agent_s2s_cfg, dict) and agent_s2s_cfg:
                return [dict(agent_s2s_cfg)]

        s2s_cfg = config.get("s2s", {})
        if not isinstance(s2s_cfg, dict) or not s2s_cfg:
            raise ValueError("Missing 's2s' configuration block in config")

        # 标准化 ProviderSpec dict（含 model_type=='s2s' 或 api_url）
        if s2s_cfg.get("model_type") == "s2s" or s2s_cfg.get("api_url"):
            rt_cands = (config.get("model_candidates") or {}).get("s2s")
            if isinstance(rt_cands, list) and rt_cands:
                return list(rt_cands)
            return [dict(s2s_cfg)]

        provider_name = str(s2s_cfg.get("provider") or "openai")
        nested = s2s_cfg.get(provider_name)
        if not isinstance(nested, dict) or not nested:
            raise ValueError(f"Missing configuration for s2s provider '{provider_name}'")
        merged = dict(nested)
        merged.setdefault("brand_name", provider_name)
        merged.setdefault("model_type", "s2s")
        merged.setdefault("is_local", False)
        return [merged]

    @property
    def upstream_ws(self) -> Any:
        return getattr(self.s2s_provider, "upstream_ws", None)

    @upstream_ws.setter
    def upstream_ws(self, ws: Any) -> None:
        setattr(self.s2s_provider, "upstream_ws", ws)
        self._is_connected = ws is not None and not getattr(ws, "closed", False)
        if hasattr(self.s2s_provider, "_connected"):
            setattr(self.s2s_provider, "_connected", self._is_connected)

    @property
    def mode(self) -> str:
        return "s2s"

    def _begin_s2s_turn_trace(self) -> Optional[str]:
        self._s2s_turn_start_ts = time.monotonic()
        if self.conn and hasattr(self.conn, "new_trace_id"):
            self.conn.client_abort = False
            return self.conn.new_trace_id()
        return None

    def _ensure_active_s2s_turn_trace(self) -> Optional[str]:
        if not self.conn:
            return None
        tm = (
            getattr(self.conn.session, "turn_metrics", None)
            if hasattr(self.conn, "session")
            else None
        )
        cur_tid = getattr(self.conn, "trace_id", None)
        if (
            not cur_tid
            or cur_tid == "no-trace"
            or (tm is not None and getattr(tm, "trace_saved", False))
        ):
            return self._begin_s2s_turn_trace()
        if self._s2s_turn_start_ts is None:
            self._s2s_turn_start_ts = (
                getattr(tm, "turn_origin_monotonic", None) or time.monotonic()
            )
        return cur_tid

    async def _ensure_upstream_connected(self, conn: "ConnectionHandler") -> None:
        if getattr(conn, "need_bind", False):
            return
        if self._is_connected and self.s2s_provider.is_connected:
            return
        async with self._connect_lock:
            if not self._is_connected or not self.s2s_provider.is_connected:
                await self._connect_upstream()

    async def on_connect(self, conn: "ConnectionHandler") -> None:
        if getattr(conn, "need_bind", False):
            logger.info(
                f"[{getattr(conn, 'session_id', 'no-id')}] [S2S] 设备尚未绑定，延后建立上游 S2S 连接"
            )
            return
        await self._connect_upstream()

    async def on_audio_frame(self, conn: "ConnectionHandler", pcm_frame: bytes) -> None:
        if not pcm_frame:
            return
        await self._ensure_upstream_connected(conn)
        self._recv_audio_frame_count += 1
        if self._recv_audio_frame_count % 30 == 1:
            logger.debug(
                f"[{getattr(conn, 'session_id', 'no-id')}] [S2S_AUDIO_INPUT] 转发音频帧 "
                f"(累计 {self._recv_audio_frame_count} 帧, 每帧 {len(pcm_frame)} 字节)"
            )
        await self.send_audio_to_upstream(pcm_frame)

    async def on_control_message(
        self, conn: "ConnectionHandler", msg_json: Dict[str, Any]
    ) -> None:
        msg_type = msg_json.get("type")
        if msg_type == "ping":
            if conn.websocket and not conn.websocket.closed:
                await conn.websocket.send(json.dumps({"type": "pong"}))
        elif msg_type == "abort":
            await self.on_client_abort(conn)
        elif msg_type == "listen":
            if msg_json.get("state") == "detect" and "text" in msg_json:
                await self._ensure_upstream_connected(conn)
                await self.send_text_to_upstream(msg_json["text"])
        elif msg_type == "hello":
            welcome_msg = {
                "type": "hello",
                "version": 1,
                "transport": "websocket",
                "audio_params": {
                    "format": "opus",
                    "sample_rate": self.client_sample_rate,
                    "channels": 1,
                    "frame_duration": 60,
                },
                "session_id": conn.session_id,
            }
            if conn.websocket and not conn.websocket.closed:
                await conn.websocket.send(json.dumps(welcome_msg))

    async def on_client_abort(self, conn: "ConnectionHandler") -> None:
        conn.client_is_speaking = False
        conn.client_abort = True
        tm = (
            getattr(conn.session, "turn_metrics", None)
            if hasattr(conn, "session")
            else None
        )
        if tm is not None:
            tm.is_aborted = True
        self._pcm_output_buffer.clear()
        self._text_buffer = ""
        if self._tts_started:
            self._tts_started = False
            if conn.websocket and not conn.websocket.closed:
                await send_tts_message(conn, "stop")
        else:
            trace_id = getattr(conn, "trace_id", None)
            trace_repo = getattr(conn, "trace_repo", None)
            if (
                trace_repo is not None
                and trace_id
                and trace_id != "no-trace"
                and getattr(conn, "session_id", None)
                and (tm is None or not getattr(tm, "trace_saved", False))
            ):
                e2e_ms = None
                if tm is not None and isinstance(
                    getattr(tm, "total_latency_ms", None), int
                ):
                    e2e_ms = tm.total_latency_ms
                elif isinstance(self._s2s_turn_start_ts, (int, float)):
                    e2e_ms = max(
                        0, int((time.monotonic() - self._s2s_turn_start_ts) * 1000)
                    )
                if tm is not None:
                    tm.trace_saved = True
                raw_msg_id = getattr(tm, "message_id", None) if tm else None
                msg_id_val = (
                    str(raw_msg_id)
                    if (
                        isinstance(raw_msg_id, (str, int))
                        and not isinstance(raw_msg_id, bool)
                        and str(raw_msg_id).strip()
                    )
                    else None
                )
                asyncio.create_task(
                    trace_repo.save_trace(
                        trace_id=trace_id,
                        session_id=conn.session_id,
                        message_id=msg_id_val,
                        vad_latency_ms=tm.vad_latency_ms if tm else None,
                        asr_latency_ms=tm.asr_latency_ms if tm else None,
                        llm_first_token_latency_ms=tm.llm_first_token_latency_ms if tm else None,
                        tts_first_chunk_latency_ms=tm.tts_first_chunk_latency_ms if tm else None,
                        total_latency_ms=e2e_ms,
                        status="aborted",
                        tool_calls=list(tm.tool_calls) if tm else [],
                    )
                )
        await self.cancel_upstream_response()
        logger.info(
            f"[{getattr(conn, 'session_id', 'no-id')}] [S2S_BARGE_IN] 触发全双工打断，已停止本地推流"
        )

    async def send_audio_to_upstream(self, pcm_frame: bytes) -> None:
        await self.s2s_provider.send_audio(pcm_frame)

    async def send_text_to_upstream(self, text: str) -> None:
        if self.s2s_provider.is_connected:
            self._begin_s2s_turn_trace()
            await self.s2s_provider.send_text(text)

    async def cancel_upstream_response(self) -> None:
        await self.s2s_provider.cancel_response()

    async def dispatch_audio_to_client(self, pcm_16k_bytes: bytes) -> None:
        """将已归一化为 16kHz 的流式 PCM 累加切片为 60ms Opus 帧并推回客户端"""
        if not pcm_16k_bytes:
            return
        try:
            self._pcm_output_buffer.extend(pcm_16k_bytes)
            opus_frames = self._extract_opus_frames_from_buffer()
            for frame in opus_frames:
                if self.conn and self.conn.websocket:
                    if getattr(self.conn.websocket, "closed", False) is True:
                        continue
                    if getattr(self.conn, "client_abort", False) is True:
                        continue
                    self.conn.client_is_speaking = True
                    if hasattr(self.conn, "session") and hasattr(
                        self.conn.session, "turn_metrics"
                    ):
                        tm = self.conn.session.turn_metrics
                        if tm.tts_first_chunk_latency_ms is None and isinstance(
                            self._s2s_turn_start_ts, (int, float)
                        ):
                            first_audio_ms = max(
                                0,
                                int(
                                    (time.monotonic() - self._s2s_turn_start_ts) * 1000
                                ),
                            )
                            tm.tts_first_chunk_latency_ms = first_audio_ms
                            if tm.total_latency_ms is None:
                                tm.total_latency_ms = first_audio_ms
                    self.conn.trace_audio_packet_count = (
                        getattr(self.conn, "trace_audio_packet_count", 0) + 1
                    )
                    self.conn.trace_audio_bytes = (
                        getattr(self.conn, "trace_audio_bytes", 0) + len(frame)
                    )
                    await self.conn.websocket.send(frame)
        except Exception as e:
            logger.error(f"[DISPATCH_AUDIO_ERROR] 音频分发异常: {e}", exc_info=True)

    def _extract_opus_frames_from_buffer(self) -> List[bytes]:
        if self._encoder is None:
            self._encoder = opuslib_next.Encoder(
                self.client_sample_rate, 1, opuslib_next.APPLICATION_AUDIO
            )
        frame_size = int(self.client_sample_rate * 0.06)
        frame_bytes = frame_size * 2

        opus_packets: List[bytes] = []
        while len(self._pcm_output_buffer) >= frame_bytes:
            chunk = bytes(self._pcm_output_buffer[:frame_bytes])
            del self._pcm_output_buffer[:frame_bytes]
            opus_packets.append(self._encoder.encode(chunk, frame_size))
        return opus_packets

    async def _connect_upstream(self) -> None:
        """建立与上游 S2S 的长连接通道（支持多候选主备自动 Failover）"""
        sys_prompt = ""
        if hasattr(self.conn, "session") and hasattr(self.conn.session, "agent"):
            sys_prompt = str(
                getattr(self.conn.session.agent, "system_prompt", "") or ""
            ).strip()

        tools = None
        if hasattr(self.conn, "func_handler") and self.conn.func_handler:
            tools = self.conn.func_handler.get_functions()

        total = len(self._candidates)
        for idx, cand_cfg in enumerate(self._candidates):
            try:
                if idx > 0:
                    await self.s2s_provider.close()
                    self.s2s_provider = create_s2s_provider(
                        cand_cfg, system_config=self.config
                    )
                await self.s2s_provider.connect(instructions=sys_prompt, tools=tools)
                self._is_connected = self.s2s_provider.is_connected
                if self._is_connected:
                    self._listen_upstream_task = asyncio.create_task(
                        self._listen_upstream_loop()
                    )
                return
            except Exception as e:
                if idx + 1 < total:
                    logger.warning(
                        f"[S2S_FAILOVER] 主 S2S 连接异常 ({idx + 1}/{total})，切换备选 S2S: {e}"
                    )
                else:
                    logger.error(f"连接上游 S2S 异常: {e}")

    async def _listen_upstream_loop(self) -> None:
        """消费 BaseS2SProvider 产出的标准化 S2SEvent 流"""
        try:
            async for evt in self.s2s_provider.iter_events():
                if evt.type == S2SEventType.SESSION_CREATED:
                    logger.info("[S2S_SESSION_CREATED] 上游会话已就绪")

                elif evt.type == S2SEventType.SPEECH_STARTED:
                    logger.info(
                        f"[{getattr(self.conn, 'session_id', 'no-id')}] [S2S_SERVER_VAD] 云端检测到用户开始说话"
                    )

                elif evt.type == S2SEventType.SPEECH_STOPPED:
                    self._begin_s2s_turn_trace()
                    logger.info(
                        f"[{getattr(self.conn, 'session_id', 'no-id')}] [S2S_SERVER_VAD] 云端检测到用户说话停止"
                    )

                elif evt.type == S2SEventType.INPUT_TRANSCRIPT:
                    transcript = evt.text
                    if transcript and self.conn and self.conn.websocket:
                        if hasattr(self.conn, "session") and hasattr(
                            self.conn.session, "turn_metrics"
                        ):
                            tm = self.conn.session.turn_metrics
                            if tm.asr_latency_ms is None and isinstance(
                                self._s2s_turn_start_ts, (int, float)
                            ):
                                tm.asr_latency_ms = max(
                                    0,
                                    int(
                                        (time.monotonic() - self._s2s_turn_start_ts)
                                        * 1000
                                    ),
                                )
                        stt_event = {
                            "type": "stt",
                            "text": transcript,
                            "session_id": getattr(self.conn, "session_id", "no-id"),
                        }
                        await self.conn.websocket.send(json.dumps(stt_event))
                        chat_repo = getattr(self.conn, "chat_repo", None)
                        if chat_repo is not None and getattr(
                            self.conn, "session_id", None
                        ):
                            asyncio.create_task(
                                chat_repo.save_message(
                                    session_id=self.conn.session_id,
                                    role="user",
                                    content=transcript,
                                )
                            )

                elif evt.type == S2SEventType.AUDIO_DELTA:
                    if evt.pcm_16k:
                        self._ensure_active_s2s_turn_trace()
                        if not self._tts_started:
                            self._tts_started = True
                            if self.conn and self.conn.websocket:
                                await send_tts_message(self.conn, "start")
                        await self.dispatch_audio_to_client(evt.pcm_16k)

                elif evt.type == S2SEventType.TRANSCRIPT_DELTA:
                    text_delta = evt.text
                    if text_delta:
                        self._ensure_active_s2s_turn_trace()
                        if hasattr(self.conn, "session") and hasattr(
                            self.conn.session, "turn_metrics"
                        ):
                            tm = self.conn.session.turn_metrics
                            if tm.llm_first_token_latency_ms is None and isinstance(
                                self._s2s_turn_start_ts, (int, float)
                            ):
                                tm.llm_first_token_latency_ms = max(
                                    0,
                                    int(
                                        (time.monotonic() - self._s2s_turn_start_ts)
                                        * 1000
                                    ),
                                )
                        self._full_response_text += text_delta
                    if text_delta and self.conn and self.conn.websocket:
                        self._text_buffer += text_delta
                        split_chars = "，。！？；\n,!?;~"
                        while True:
                            idx = -1
                            for ch in split_chars:
                                pos = self._text_buffer.find(ch)
                                if pos != -1 and (idx == -1 or pos < idx):
                                    idx = pos
                            if idx == -1:
                                break
                            sentence = self._text_buffer[: idx + 1].strip()
                            self._text_buffer = self._text_buffer[idx + 1 :]
                            if sentence:
                                if not getattr(self.conn, "current_emotion", None):
                                    self.conn.current_emotion = "neutral"
                                await send_tts_message(
                                    self.conn, "sentence_start", sentence
                                )

                elif evt.type == S2SEventType.RESPONSE_DONE:
                    remaining = self._text_buffer.strip()
                    if remaining and self.conn and self.conn.websocket:
                        self._text_buffer = ""
                        if not getattr(self.conn, "current_emotion", None):
                            self.conn.current_emotion = "neutral"
                        await send_tts_message(self.conn, "sentence_start", remaining)

                    captured_trace_id = (
                        getattr(self.conn, "trace_id", None) if self.conn else None
                    )
                    tm = (
                        getattr(self.conn.session, "turn_metrics", None)
                        if (self.conn and hasattr(self.conn, "session"))
                        else None
                    )
                    trace_repo = (
                        getattr(self.conn, "trace_repo", None) if self.conn else None
                    )
                    session_id = (
                        getattr(self.conn, "session_id", None) if self.conn else None
                    )

                    if self._tts_started:
                        self._tts_started = False
                        if self.conn and self.conn.websocket:
                            await send_tts_message(self.conn, "stop")
                    elif (
                        trace_repo is not None
                        and captured_trace_id
                        and captured_trace_id != "no-trace"
                        and session_id
                        and (tm is None or not getattr(tm, "trace_saved", False))
                    ):
                        e2e_ms = (
                            tm.total_latency_ms
                            if (
                                tm is not None
                                and isinstance(
                                    getattr(tm, "total_latency_ms", None), int
                                )
                            )
                            else (
                                max(
                                    0,
                                    int(
                                        (time.monotonic() - self._s2s_turn_start_ts)
                                        * 1000
                                    ),
                                )
                                if isinstance(self._s2s_turn_start_ts, (int, float))
                                else None
                            )
                        )
                        is_aborted = bool(
                            getattr(self.conn, "client_abort", False)
                            or (tm.is_aborted if tm else False)
                        )
                        if tm is not None:
                            tm.trace_saved = True
                        asyncio.create_task(
                            trace_repo.save_trace(
                                trace_id=captured_trace_id,
                                session_id=session_id,
                                vad_latency_ms=tm.vad_latency_ms if tm else None,
                                asr_latency_ms=tm.asr_latency_ms if tm else None,
                                llm_first_token_latency_ms=tm.llm_first_token_latency_ms if tm else None,
                                tts_first_chunk_latency_ms=tm.tts_first_chunk_latency_ms if tm else None,
                                total_latency_ms=e2e_ms,
                                status="aborted" if is_aborted else "completed",
                                tool_calls=list(tm.tool_calls) if tm else [],
                            )
                        )

                    full_resp = self._full_response_text.strip() or remaining
                    self._full_response_text = ""
                    chat_repo = (
                        getattr(self.conn, "chat_repo", None) if self.conn else None
                    )
                    if full_resp and chat_repo is not None and session_id:
                        s2s_pid = self.s2s_provider.provider_id or (
                            getattr(self.conn.session.agent, "s2s_provider_id", None)
                            if hasattr(self.conn, "session")
                            else None
                        )

                        async def _persist_s2s_assistant(
                            _sid=session_id,
                            _resp=full_resp,
                            _pid=s2s_pid,
                            _in_tok=evt.input_tokens,
                            _out_tok=evt.output_tokens,
                            _tid=captured_trace_id,
                            _tm=tm,
                            _trepo=trace_repo,
                            _crepo=chat_repo,
                        ) -> None:
                            msg_id = await _crepo.save_message(
                                session_id=_sid,
                                role="assistant",
                                content=_resp,
                                model_provider_id=_pid,
                                input_tokens=_in_tok,
                                output_tokens=_out_tok,
                            )
                            if (
                                isinstance(msg_id, (str, int))
                                and not isinstance(msg_id, bool)
                                and str(msg_id).strip()
                            ):
                                msg_id_str = str(msg_id)
                                if (
                                    _tm is not None
                                    and getattr(_tm, "trace_id", None) == _tid
                                ):
                                    _tm.message_id = msg_id_str
                                if (
                                    _trepo is not None
                                    and _tid
                                    and _tid != "no-trace"
                                ):
                                    await _trepo.save_trace(
                                        trace_id=_tid,
                                        session_id=_sid,
                                        message_id=msg_id_str,
                                    )

                        asyncio.create_task(_persist_s2s_assistant())

                elif evt.type == S2SEventType.TOOL_CALL:
                    await self._handle_upstream_tool_call(
                        evt.call_id, evt.tool_name, evt.tool_arguments
                    )

                elif evt.type == S2SEventType.ERROR:
                    logger.error(f"[S2S_ERROR] 上游返回错误事件: {evt.text}")
                    if self.conn:
                        err_tid = getattr(self.conn, "trace_id", None)
                        err_trepo = getattr(self.conn, "trace_repo", None)
                        err_sid = getattr(self.conn, "session_id", None)
                        err_tm = (
                            getattr(self.conn.session, "turn_metrics", None)
                            if hasattr(self.conn, "session")
                            else None
                        )
                        if (
                            err_trepo is not None
                            and err_tid
                            and err_tid != "no-trace"
                            and err_sid
                        ):
                            if err_tm is not None:
                                err_tm.trace_saved = True
                            e2e_err_ms = (
                                max(
                                    0,
                                    int(
                                        (time.monotonic() - self._s2s_turn_start_ts)
                                        * 1000
                                    ),
                                )
                                if isinstance(self._s2s_turn_start_ts, (int, float))
                                else None
                            )
                            asyncio.create_task(
                                err_trepo.save_trace(
                                    trace_id=err_tid,
                                    session_id=err_sid,
                                    total_latency_ms=e2e_err_ms,
                                    status="failed",
                                    tool_calls=list(err_tm.tool_calls) if err_tm else [],
                                )
                            )
        except Exception as e:
            logger.error(f"上游 S2S 接收循环异常: {e}", exc_info=True)
        finally:
            self._is_connected = False

    async def _handle_upstream_tool_call(
        self, call_id: str, func_name: str, arguments: str
    ) -> None:
        self._ensure_active_s2s_turn_trace()
        if hasattr(self.conn, "func_handler") and self.conn.func_handler:
            call_data = {"name": func_name, "id": call_id, "arguments": arguments}
            t0 = time.monotonic()
            res = await self.conn.func_handler.handle_llm_function_call(
                self.conn, call_data
            )
            elapsed_ms = max(0, int((time.monotonic() - t0) * 1000))
            if hasattr(self.conn, "session") and hasattr(
                self.conn.session, "turn_metrics"
            ):
                from core.ai.tools.register import Action

                tm = self.conn.session.turn_metrics
                tm.has_tool_call = True
                tm.tool_calls.append(
                    {
                        "name": func_name,
                        "arguments": arguments,
                        "status": (
                            "error"
                            if (res is None or getattr(res, "action", None) == Action.ERROR)
                            else "success"
                        ),
                        "latency_ms": elapsed_ms,
                    }
                )
            await self.s2s_provider.send_tool_output(
                call_id, str(res.result if res else "")
            )

    async def _disconnect_upstream(self) -> None:
        if self._listen_upstream_task and not self._listen_upstream_task.done():
            self._listen_upstream_task.cancel()
        await self.s2s_provider.close()
        self._is_connected = False

    async def close(self) -> None:
        await self._disconnect_upstream()
        self._encoder = None
        self._is_connected = False
        self._tts_started = False
        self._pcm_output_buffer.clear()
        self._text_buffer = ""
        self._full_response_text = ""
        logger.debug("S2SPipeline 资源已完全安全释放并归零")
