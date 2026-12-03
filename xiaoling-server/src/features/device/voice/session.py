"""
连接层面向对象 (OOP) 领域模型 (Device Voice Session Domain Models)
定义会话生命周期、设备连接属性与智能体运行时画像等强类型领域实体。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.ai.providers.spec import ProviderSpec


@dataclass
class DeviceProfile:
    """设备连接与硬件端点领域模型"""

    device_id: str = "unknown_device"
    client_id: Optional[str] = None
    client_ip: str = "unknown"
    is_bound: bool = True
    bind_code: Optional[str] = None
    idle_timeout: int = 120
    bind_prompt_interval: int = 60
    sample_rate: int = 16000
    audio_format: str = "opus"
    features: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_config_and_headers(
        cls,
        config: Dict[str, Any],
        headers: Optional[Dict[str, str]] = None,
        client_ip: str = "unknown",
        is_bound: bool = True,
        bind_code: Optional[str] = None,
    ) -> "DeviceProfile":
        headers = headers or {}
        dev_cfg = config.get("device", {}) if isinstance(config, dict) else {}
        bind_cfg = dev_cfg.get("bind", {}) if isinstance(dev_cfg, dict) else {}
        protocol_cfg = dev_cfg.get("client_protocol", {}) if isinstance(dev_cfg, dict) else {}
        audio_params = protocol_cfg.get("audio_params", {}) if isinstance(protocol_cfg, dict) else {}

        device_id = headers.get("device-id") or "unknown_device"
        client_id = headers.get("client-id", device_id)
        idle_timeout = int(dev_cfg.get("idle_timeout", 120))
        bind_prompt_interval = int(bind_cfg.get("prompt_interval", 60))
        sample_rate = int(audio_params.get("sample_rate", 16000))
        audio_format = str(audio_params.get("format", "opus"))

        return cls(
            device_id=device_id,
            client_id=client_id,
            client_ip=client_ip,
            is_bound=is_bound,
            bind_code=bind_code,
            idle_timeout=idle_timeout,
            bind_prompt_interval=bind_prompt_interval,
            sample_rate=sample_rate,
            audio_format=audio_format,
        )


@dataclass
class AgentRuntimeProfile:
    """设备关联的智能体运行时人设与 6 大模型候选池领域模型（零 driver_name 耦合）"""

    agent_id: Optional[str] = None
    agent_code: Optional[str] = None
    pipeline_type: str = "local"
    models_by_type: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    model_candidates: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    llm_provider_id: Optional[str] = None
    llm_config: Optional[Dict[str, Any]] = None
    s2s_provider_id: Optional[str] = None
    s2s_config: Optional[Dict[str, Any]] = None
    tts_provider_id: Optional[str] = None
    tts_config: Optional[Dict[str, Any]] = None
    vad_config: Optional[Dict[str, Any]] = None
    asr_config: Optional[Dict[str, Any]] = None
    system_prompt: str = ""
    welcome_msg: str = "在呢，请随时吩咐我"
    wakeup_words: List[str] = field(default_factory=list)
    ending_msg: str = "再见啦，有需要随时叫我哦"
    exit_commands: List[str] = field(default_factory=lambda: ["退出", "关闭"])
    tools: List[Dict[str, Any]] = field(default_factory=list)
    mcp_servers: Dict[str, Any] = field(default_factory=dict)
    enable_greeting: bool = True

    def get_candidates(self, model_type: str) -> List[Dict[str, Any]]:
        mt = model_type.strip().lower()
        cands = self.model_candidates.get(mt)
        if cands:
            return list(cands)
        single = getattr(self, f"{mt}_config", None) or self.models_by_type.get(mt)
        return [single] if isinstance(single, dict) and single else []

    @classmethod
    def from_db_record(
        cls,
        agent_data: Dict[str, Any],
        tools: Optional[List[Dict[str, Any]]] = None,
        default_config: Optional[Dict[str, Any]] = None,
    ) -> "AgentRuntimeProfile":
        cfg = default_config or {}
        wakeup_cfg = cfg.get("wakeup", {}) if isinstance(cfg, dict) else {}
        character_cfg = cfg.get("character", {}) if isinstance(cfg, dict) else {}

        raw_aid = agent_data.get("id")
        agent_id = str(raw_aid) if raw_aid is not None else None
        agent_code = agent_data.get("agent_code")
        pipeline_type = agent_data.get("pipeline_type") or cfg.get("pipeline_type", "local")

        raw_candidates = agent_data.get("model_candidates") or {}
        resolved_candidates: Dict[str, List[Dict[str, Any]]] = {}
        resolved_by_type: Dict[str, Dict[str, Any]] = {}

        for mt, cand_list in raw_candidates.items():
            norm_mt = str(mt).strip().lower()
            norm_list: List[Dict[str, Any]] = []
            for item in cand_list or []:
                spec = ProviderSpec.from_dict(
                    item,
                    default_model_type=norm_mt,
                    system_config=default_config,
                    validate_local_path=True,
                )
                spec_dict = spec.to_dict()
                norm_list.append(spec_dict)
                if norm_mt not in resolved_by_type or spec.is_default:
                    resolved_by_type[norm_mt] = spec_dict
            if norm_list:
                resolved_candidates[norm_mt] = norm_list

        # 若测试桩仅传了 models_by_type 而未传 model_candidates，自动补齐
        for mt, item in (agent_data.get("models_by_type") or {}).items():
            norm_mt = str(mt).strip().lower()
            if norm_mt not in resolved_by_type and isinstance(item, dict):
                spec = ProviderSpec.from_dict(
                    item,
                    default_model_type=norm_mt,
                    system_config=default_config,
                    validate_local_path=True,
                )
                spec_dict = spec.to_dict()
                resolved_by_type[norm_mt] = spec_dict
                resolved_candidates[norm_mt] = [spec_dict]

        llm_primary = resolved_by_type.get("llm")
        s2s_primary = resolved_by_type.get("s2s")
        tts_primary = resolved_by_type.get("tts")
        vad_primary = resolved_by_type.get("vad")
        asr_primary = resolved_by_type.get("asr")

        system_prompt = agent_data.get("system_prompt") or character_cfg.get("prompt", "")
        welcome_msg = str(
            agent_data.get("welcome_msg")
            or wakeup_cfg.get("response")
            or "在呢，请随时吩咐我"
        )
        wakeup_words = list(
            agent_data.get("wakeup_words")
            or wakeup_cfg.get("words")
            or []
        )
        ending_msg = str(
            agent_data.get("ending_msg")
            or character_cfg.get("ending_msg")
            or "再见啦，有需要随时叫我哦"
        )
        exit_commands = list(
            agent_data.get("exit_commands")
            or character_cfg.get("exit_commands")
            or ["退出", "关闭"]
        )

        tool_list = tools or []
        mcp_servers = {
            t["tool_name"]: (t.get("config_payload") or {})
            for t in tool_list
            if t.get("tool_type") == "mcp" and t.get("is_enabled", True)
        }
        enable_greeting = bool(
            agent_data["enable_greeting"]
            if "enable_greeting" in agent_data
            else wakeup_cfg.get("enable_greeting", True)
        )

        return cls(
            agent_id=agent_id,
            agent_code=agent_code,
            pipeline_type=pipeline_type,
            models_by_type=resolved_by_type,
            model_candidates=resolved_candidates,
            llm_provider_id=llm_primary.get("provider_id") if llm_primary else None,
            llm_config=llm_primary,
            s2s_provider_id=s2s_primary.get("provider_id") if s2s_primary else None,
            s2s_config=s2s_primary,
            tts_provider_id=tts_primary.get("provider_id") if tts_primary else None,
            tts_config=tts_primary,
            vad_config=vad_primary,
            asr_config=asr_primary,
            system_prompt=system_prompt,
            welcome_msg=welcome_msg,
            wakeup_words=wakeup_words,
            ending_msg=ending_msg,
            exit_commands=exit_commands,
            tools=tool_list,
            mcp_servers=mcp_servers,
            enable_greeting=enable_greeting,
        )

    @classmethod
    def from_config(cls, config: Dict[str, Any]) -> "AgentRuntimeProfile":
        if not isinstance(config, dict):
            return cls()
        character_cfg = config.get("character", {}) or {}
        wakeup_cfg = config.get("wakeup", {}) or {}
        pipeline_cfg = config.get("pipeline", {}) or {}
        pipeline_type = config.get("pipeline_type") or pipeline_cfg.get("mode", "local")
        mcp_cfg = config.get("mcp", {}) or {}
        mcp_servers = mcp_cfg.get("servers", {}) if isinstance(mcp_cfg, dict) else {}
        rt_candidates = config.get("model_candidates") or {}

        return cls(
            pipeline_type=str(pipeline_type),
            model_candidates={
                k: list(v) for k, v in rt_candidates.items() if isinstance(v, list)
            },
            llm_config=config.get("llm") if isinstance(config.get("llm"), dict) else None,
            s2s_config=config.get("s2s") if isinstance(config.get("s2s"), dict) else None,
            tts_config=config.get("tts") if isinstance(config.get("tts"), dict) else None,
            vad_config=config.get("vad") if isinstance(config.get("vad"), dict) else None,
            asr_config=config.get("asr") if isinstance(config.get("asr"), dict) else None,
            system_prompt=str(character_cfg.get("prompt") or ""),
            welcome_msg=str(wakeup_cfg.get("response") or "在呢，请随时吩咐我"),
            wakeup_words=list(wakeup_cfg.get("words") or []),
            ending_msg=str(character_cfg.get("ending_msg") or "再见啦，有需要随时叫我哦"),
            exit_commands=list(
                config.get("exit_commands")
                or character_cfg.get("exit_commands")
                or ["退出", "关闭"]
            ),
            mcp_servers=dict(mcp_servers) if isinstance(mcp_servers, dict) else {},
            enable_greeting=bool(wakeup_cfg.get("enable_greeting", True)),
        )


@dataclass
class TurnMetrics:
    """单轮对话全链路延迟度量与工具调用状态追踪"""

    trace_id: Optional[str] = None
    turn_start_time: float = field(default_factory=time.time)
    turn_origin_monotonic: Optional[float] = field(default_factory=time.monotonic)
    message_id: Optional[str] = None
    vad_latency_ms: Optional[int] = None
    asr_latency_ms: Optional[int] = None
    llm_first_token_latency_ms: Optional[int] = None
    tts_first_chunk_latency_ms: Optional[int] = None
    total_latency_ms: Optional[int] = None
    llm_start_time: Optional[float] = None
    tts_start_time: Optional[float] = None
    has_tool_call: bool = False
    is_aborted: bool = False
    trace_saved: bool = False
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)

    def reset(self, trace_id: Optional[str] = None) -> None:
        self.trace_id = trace_id
        self.turn_start_time = time.time()
        self.turn_origin_monotonic = time.monotonic()
        self.message_id = None
        self.vad_latency_ms = None
        self.asr_latency_ms = None
        self.llm_first_token_latency_ms = None
        self.tts_first_chunk_latency_ms = None
        self.total_latency_ms = None
        self.llm_start_time = None
        self.tts_start_time = None
        self.has_tool_call = False
        self.is_aborted = False
        self.trace_saved = False
        self.tool_calls.clear()


@dataclass
class SessionContext:
    """单一 WebSocket 连接会话上下文聚合根"""

    session_id: str
    device: DeviceProfile = field(default_factory=DeviceProfile)
    agent: AgentRuntimeProfile = field(default_factory=AgentRuntimeProfile)
    trace_id: Optional[str] = None
    turn_metrics: TurnMetrics = field(default_factory=TurnMetrics)
    created_at: float = field(default_factory=time.time)
    total_turns: int = 0
    total_audio_bytes: int = 0
