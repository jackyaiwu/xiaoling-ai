import os
import copy
import json
import uuid
import time
import queue
import asyncio
import threading
import traceback
import opuslib_next

from typing import Dict, Any, Optional
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from config.settings import is_chat_auto_delete
from core.ai.providers.factory import (
    create_asr_provider,
    create_llm_provider,
    create_tts_provider,
    create_vad_provider,
)
from core.ai.providers.tts.default import DefaultTTS
from core.utils.dialogue import Dialogue
from core.ai.providers.asr.dto.dto import InterfaceType
from features.device.voice.handlers.textHandle import handleTextMessage
from core.ai.tools.unified_tool_handler import UnifiedToolHandler
from core.ai.tools.functions import auto_import_functions
from core.security.hmac_auth import AuthenticationError
from config.logger import get_logger
from config.schema import VoiceAIConfig
from core.dependencies import extract_client_ip
from core.utils.prompt_manager import PromptManager
from core.utils.uuid_util import uuid7_str
from features.device.registry import DeviceRegistry
from features.device.repository import DeviceRepository, resolve_active_agent_for_device
from core.ai.agents.repository import AgentRepository
from core.ai.chat.repository import ChatRepository
from core.ai.traces.repository import TraceRepository
from core.ai.tools.base import ToolType
from features.device.voice.device_mcp import DeviceMCPExecutor
from features.device.voice.handlers.receiveAudioHandle import handleAudioMessage, startToChat
from features.device.voice.handlers.sendAudioHandle import sendAudioMessage, send_display_message
from features.device.voice.orchestrator import ChatOrchestrator
from features.device.voice.session import DeviceProfile, AgentRuntimeProfile, SessionContext

logger = get_logger(__name__)

auto_import_functions()

_SHARED_EXECUTOR = None
_EXECUTOR_LOCK = threading.Lock()


def get_shared_executor(max_workers: int = 20) -> ThreadPoolExecutor:
    """获取全局共享工作线程池，避免每连接创建独立线程池导致线程暴涨"""
    global _SHARED_EXECUTOR
    if _SHARED_EXECUTOR is None:
        with _EXECUTOR_LOCK:
            if _SHARED_EXECUTOR is None:
                _SHARED_EXECUTOR = ThreadPoolExecutor(
                    max_workers=max_workers,
                    thread_name_prefix="voiceai-worker",
                )
    return _SHARED_EXECUTOR


class ConnectionHandler:
    """
    单个设备 WebSocket 连接会话控制器（精简架构版）：
    专职负责：
    1. WebSocket 网络 I/O 监听与 Opus 二进制帧解码；
    2. 本地设备绑定码鉴权与在线解锁状态流转；
    3. 本地 VAD 活性检测、ASR 识别通道与 TTS 播报通道生命周期管理；
    4. 会话全链路 Trace ID 与超时关闭；
    
    大模型多轮推理与工具调用调度已解耦至 ChatOrchestrator。
    """

    def __init__(
        self,
        config: Dict[str, Any],
        _vad,
        _asr,
        _llm,
        *,
        device_registry: Optional[DeviceRegistry] = None,
        device_repo: Optional[DeviceRepository] = None,
        agent_repo: Optional[AgentRepository] = None,
        chat_repo: Optional[ChatRepository] = None,
        trace_repo: Optional[TraceRepository] = None,
    ):
        self.config = config
        self.device_registry = device_registry or DeviceRegistry(
            VoiceAIConfig.model_validate(config)
        )
        self.device_repo = device_repo
        self.agent_repo = agent_repo
        self.chat_repo = chat_repo
        self.trace_repo = trace_repo

        # 核心会话上下文与领域模型 (SessionContext)
        self.session = SessionContext(
            session_id=uuid7_str(),
            device=DeviceProfile.from_config_and_headers(config, headers={}),
            agent=AgentRuntimeProfile.from_config(config),
        )

        # 握手就绪事件与绑定提示节流
        self.bind_completed_event = asyncio.Event()
        self.last_bind_prompt_time = 0.0

        # 网络传输对象与协议握手载荷
        self.websocket = None
        self.headers = None
        self.welcome_msg = None

        # 客户端交互状态机
        self.client_abort = False
        self.client_is_speaking = False
        self.client_listen_mode = "auto"
        self.client_aec = False
        self.just_woken_up = False
        self.close_after_chat = False
        self.vad_resume_task = None

        # 异步事件循环与共享执行池
        self.loop = None
        self.stop_event = threading.Event()
        self.executor = get_shared_executor()
        self._init_lock = threading.Lock()
        self._full_components_initializing = False

        # AI 核心管道组件
        self.vad = None
        self.asr = None
        self.tts = None
        self._asr = _asr
        self._vad = _vad
        self._default_llm = _llm
        self._custom_llm = None
        self.llm = _llm
        self._registered_device_id: Optional[str] = None

        # VAD 音频切片与能量窗口
        self.client_audio_buffer = bytearray()
        self.client_have_voice = False
        self.client_voice_window = deque(maxlen=5)
        self.first_activity_time = 0.0
        self.last_activity_time = 0.0
        self.vad_last_voice_time = 0.0
        self.client_voice_stop = False
        self.last_is_voice = False
        self._vad_state = None
        self._vad_context = None

        # ASR 有界队列与 Opus 解码器 (SEC-26: 限制单会话内存缓冲，防止音频洪泛 OOM)
        self.asr_audio = []
        self.asr_audio_queue = queue.Queue(maxsize=500)
        self.asr_priority_thread = None
        self._is_processing_asr = False
        self._connection_opus_decoder = opuslib_next.Decoder(16000, 1)
        self._connection_opus_decoder_sr = 16000
        self._chat_session_created = False
        self._pending_mcp_init = False
        self._mcp_init_sent = False

        # 对话记忆与提示词编排
        max_messages = int(self.config.get("dialogue", {}).get("max_messages", 20))
        self.dialogue = Dialogue(max_messages=max_messages)
        self.prompt_manager = PromptManager(self.config)
        self.chat_orchestrator = ChatOrchestrator(self)

        # TTS 流控、音素与情绪
        self.audio_rate_controller = None
        self.sentence_id = None
        self.current_emotion = None
        self.emotion_sent = False
        self.tts_round_emotion_sent = False

        # 工具与超时调度
        self.func_handler = None
        self.mcp_client = None
        self.timeout_task = None

        # 管道策略实例
        from features.device.voice.pipelines.factory import PipelineFactory
        try:
            self.pipeline = PipelineFactory.create(self, mode=self.session.agent.pipeline_type)
        except Exception as e:
            logger.debug(f"初始化管道异常 (后续在握手时按需重试): {e}")
            self.pipeline = None

    # ==================== 核心领域模型快捷访问 ====================
    @property
    def session_id(self) -> str:
        return self.session.session_id

    @session_id.setter
    def session_id(self, val: str):
        self.session.session_id = val

    @property
    def device_id(self) -> str:
        return self.session.device.device_id

    @device_id.setter
    def device_id(self, val: str):
        self.session.device.device_id = val

    @property
    def trace_id(self) -> Optional[str]:
        return self.session.trace_id

    @trace_id.setter
    def trace_id(self, val: Optional[str]):
        self.session.trace_id = val

    @property
    def need_bind(self) -> bool:
        return not self.session.device.is_bound

    @need_bind.setter
    def need_bind(self, val: bool):
        self.session.device.is_bound = not val

    @property
    def bind_code(self) -> Optional[str]:
        return self.session.device.bind_code

    @bind_code.setter
    def bind_code(self, val: Optional[str]):
        self.session.device.bind_code = val

    @property
    def device(self) -> DeviceProfile:
        return self.session.device

    @property
    def agent(self) -> AgentRuntimeProfile:
        return self.session.agent

    @property
    def metrics(self):
        return self.session.turn_metrics

    @property
    def features(self) -> Dict[str, Any]:
        return self.session.device.features

    @features.setter
    def features(self, val: Dict[str, Any]):
        self.session.device.features = val or {}

    @property
    def sample_rate(self) -> int:
        return self.session.device.sample_rate

    @sample_rate.setter
    def sample_rate(self, val: int):
        self.session.device.sample_rate = val

    async def handle_connection(self, ws):
        """处理单一设备 WebSocket 握手与主数据收发循环"""
        try:
            self.loop = asyncio.get_running_loop()

            self.headers = dict(ws.request.headers)
            client_ip = extract_client_ip(
                self.headers,
                ws.remote_address[0] if ws.remote_address else "unknown",
            )
            redacted_headers = {
                k: (
                    "Bearer ***"
                    if k.lower() in ("authorization", "proxy-authorization")
                    else ("***" if k.lower() in ("cookie", "x-notify-api-key") else v)
                )
                for k, v in self.headers.items()
            }
            logger.info(
                f"{client_ip} conn - Headers: {redacted_headers}"
            )

            raw_dev_id = (self.headers.get("device-id") or "").strip()
            if not raw_dev_id or raw_dev_id == "unknown_device":
                logger.warning(f"拦截缺失有效 Device-Id 的 WebSocket 连接 ({client_ip})")
                raise AuthenticationError("Missing valid device-id")
            device_id = raw_dev_id
            raw_cid = self.headers.get("client-id")
            client_id = str(raw_cid).strip() if raw_cid and str(raw_cid).strip() else None

            self.websocket = ws

            # 1. 前置执行数据库准入与绑定状态校验（严禁在校验通过前写入 _active_connections 导致被拒句柄永久泄漏 NEW-08）
            is_bound, bind_code = await self.device_registry.check_or_prepare_device(
                device_id=device_id,
                client_id=client_id,
                client_ip=client_ip,
            )

            if bind_code == "DEVICE_DISABLED":
                logger.warning(f"设备 [{device_id}] 已被停用 (is_active=False)，拒绝建立连接")
                raise AuthenticationError(f"Device [{device_id}] is disabled")
            if bind_code == "INVALID_CLIENT_ID":
                logger.warning(f"设备 [{device_id}] Client-Id [{client_id}] 未在白名单字典中或与登记值不符，拒绝建立连接")
                raise AuthenticationError(f"Unauthorized Client-Id: [{client_id}]")

            # 2. 准入校验通过后，更新强类型 DeviceProfile 并正式注册活跃连接句柄
            self.session.device = DeviceProfile.from_config_and_headers(
                config=self.config,
                headers=self.headers,
                client_ip=client_ip,
                is_bound=is_bound,
                bind_code=bind_code,
            )
            self._registered_device_id = device_id
            self.device_registry.register_active_connection(device_id, self)
            self.bind_completed_event.set()

            # 动态载入数据库中该设备绑定的 Agent 人设、欢迎语与退出指令并持久化会话
            if self.device_repo and self.agent_repo:
                try:
                    agent_data = await resolve_active_agent_for_device(
                        device_id,
                        self.device_repo,
                        self.agent_repo,
                        auto_register_bound=is_bound,
                    )
                    if agent_data:
                        current_agent_id = agent_data.get("id")
                        agent_tools = []
                        if current_agent_id:
                            agent_tools = await self.agent_repo.get_agent_tools(current_agent_id)

                        from features.device.voice.pipelines.factory import PipelineFactory

                        self.session.agent = AgentRuntimeProfile.from_db_record(
                            agent_data=agent_data,
                            tools=agent_tools,
                            default_config=self.config,
                        )
                        await self._apply_agent_llm()

                        new_pipeline_type = self.session.agent.pipeline_type
                        if self.pipeline is None or self.pipeline.mode != new_pipeline_type:
                            self.pipeline = PipelineFactory.create(self, mode=new_pipeline_type)

                        logger.info(
                            f"设备 [{device_id}] 成功挂载数据库 Agent [{agent_data.get('agent_code')}] "
                            f"(pipeline: {self.session.agent.pipeline_type}, tools: {len(self.session.agent.tools)}, "
                            f"mcp: {list(self.session.agent.mcp_servers.keys())})"
                        )

                    # 未绑定设备不提前创建空 chat_sessions 记录，防匿名探测污染数据库 (SEC-25)
                    if self.chat_repo is not None and not self.need_bind and not self._chat_session_created:
                        self._chat_session_created = True
                        asyncio.create_task(
                            self.chat_repo.create_session(
                                session_id=self.session_id,
                                device_id=device_id,
                                agent_id=self.session.agent.agent_id,
                            )
                        )
                except Exception as e:
                    logger.warning(f"从数据库加载设备 Agent 或创建会话失败: {e}")

            # 初始化活动时间戳
            self.first_activity_time = time.time() * 1000
            self.last_activity_time = time.time() * 1000

            # 启动超时检查任务
            self.timeout_task = asyncio.create_task(self._check_timeout())

            self.welcome_msg = copy.deepcopy(
                self.config.get("device", {}).get("client_protocol", {})
            )
            self.welcome_msg["session_id"] = self.session_id

            self.sample_rate = self.welcome_msg["audio_params"]["sample_rate"]
            logger.info(
                f"配置输出音频采样率为: {self.sample_rate}"
            )

            # 连接并装配当前交互管道 (未绑定设备严禁提前建立付费 S2S 上游连接 NEW-13)
            if self.pipeline:
                if not self.need_bind:
                    await self.pipeline.on_connect(self)
            else:
                asyncio.create_task(self._background_initialize())

            try:
                async for message in self.websocket:
                    await self._route_message(message)
            except Exception as ws_closed:
                logger.info(f"客户端断开连接: {ws_closed}")

        except AuthenticationError as e:
            logger.error(f"Authentication failed: {str(e)}")
            return
        except Exception as e:
            stack_trace = traceback.format_exc()
            logger.error(
                f"Connection error: {str(e)}-{stack_trace}"
            )
            return
        finally:
            try:
                if self._registered_device_id:
                    self.device_registry.unregister_active_connection(
                        self._registered_device_id, self
                    )
                    self._registered_device_id = None
            except Exception:
                pass
            try:
                await self.close(ws)
            except Exception as close_error:
                logger.error(
                    f"最终关闭连接时出错: {close_error}"
                )

    async def _discard_message_with_bind_prompt(self):
        """丢弃消息并检查是否需要播放绑定提示"""
        current_time = time.time()
        if current_time - self.last_bind_prompt_time >= self.session.device.bind_prompt_interval:
            self.last_bind_prompt_time = current_time
            from features.device.voice.handlers.receiveAudioHandle import check_bind_device

            asyncio.create_task(check_bind_device(self))

    async def _route_message(self, message):
        """主消息路由分发"""
        if not self.bind_completed_event.is_set():
            try:
                await asyncio.wait_for(self.bind_completed_event.wait(), timeout=1)
            except asyncio.TimeoutError:
                await self._discard_message_with_bind_prompt()
                return

        if self.need_bind:
            # 允许 hello 握手先通过以便客户端建立音频通道播报绑定码
            if isinstance(message, str):
                try:
                    data = json.loads(message)
                    if data.get("type") == "hello":
                        await handleTextMessage(self, message)
                        return
                except Exception:
                    pass
            await self._discard_message_with_bind_prompt()
            return

        if self.pipeline and self.pipeline.mode == "s2s":
            # 原生 S2S 模式：纯异步音频直通与信令分发，跳过传统 VAD/ASR 级联检查
            if isinstance(message, str):
                try:
                    msg_json = json.loads(message)
                except Exception:
                    msg_json = {"type": "raw", "data": message}
                await self.pipeline.on_control_message(self, msg_json)
            elif isinstance(message, bytes):
                pcm_frame = self._decode_opus_packet(message)
                if pcm_frame:
                    await self.pipeline.on_audio_frame(self, pcm_frame)
            return

        # 经典 Cascade 模式：
        # 如果之前处于未绑定状态（仅初始化了 TTS），而在线解锁后收到了新消息，动态补全组件初始化
        if self.vad is None or self.asr is None:
            if not getattr(self, "_full_components_initializing", False):
                self._full_components_initializing = True
                if self.executor:
                    self.executor.submit(self._initialize_components)

        if isinstance(message, str):
            if self.pipeline:
                try:
                    msg_json = json.loads(message)
                    await self.pipeline.on_control_message(self, msg_json)
                except Exception:
                    await handleTextMessage(self, message)
            else:
                await handleTextMessage(self, message)
        elif isinstance(message, bytes):
            if self.vad is None or self.asr is None:
                return

            pcm_frame = self._decode_opus_packet(message)
            if pcm_frame:
                if self.pipeline:
                    await self.pipeline.on_audio_frame(self, pcm_frame)
                else:
                    self.enqueue_asr_pcm_frame(pcm_frame)

    def enqueue_asr_pcm_frame(self, pcm_frame: bytes) -> None:
        """非阻塞有界入队：队列满时丢弃最老一帧，绝不阻塞 asyncio 主事件循环 (SEC-26)"""
        try:
            self.asr_audio_queue.put_nowait(pcm_frame)
        except queue.Full:
            try:
                self.asr_audio_queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self.asr_audio_queue.put_nowait(pcm_frame)
            except queue.Full:
                pass

    def _decode_opus_packet(self, opus_packet: bytes) -> Optional[bytes]:
        """解码 Opus 音频帧至 PCM 字节"""
        try:
            if not opus_packet or len(opus_packet) < 3:
                return None
            target_sr = self.sample_rate or 16000
            if (
                not hasattr(self, "_connection_opus_decoder")
                or self._connection_opus_decoder is None
                or getattr(self, "_connection_opus_decoder_sr", None) != target_sr
            ):
                self._connection_opus_decoder = opuslib_next.Decoder(target_sr, 1)
                self._connection_opus_decoder_sr = target_sr
            frame_size = int(target_sr * 0.06)
            return self._connection_opus_decoder.decode(opus_packet, frame_size)
        except Exception as e:
            logger.debug(f"Opus解码失败: {e}")
            return None

    async def _background_initialize(self):
        """在后台线程池初始化组件（完全不阻塞主循环）"""
        try:
            if not self.need_bind:
                self._full_components_initializing = True
            if self.executor:
                self.executor.submit(self._initialize_components)
        except Exception as e:
            logger.error(f"后台初始化失败: {e}")

    async def _apply_agent_llm(self) -> None:
        """根据当前挂载的 AgentRuntimeProfile 切换专属 LLMProvider（含多候选主备容灾）并安全释放旧专属实例"""
        llm_cands = self.session.agent.get_candidates("llm")
        old_custom = self._custom_llm
        if llm_cands:
            try:
                new_llm = create_llm_provider(
                    llm_cands[0],
                    candidates=llm_cands,
                    system_config=self.config,
                )
                self._custom_llm = new_llm
                self.llm = new_llm
            except Exception as llm_err:
                logger.warning(f"初始化 Agent 专属 LLMProvider 失败，回退默认 LLM: {llm_err}")
                self._custom_llm = None
                self.llm = self._default_llm
        else:
            self._custom_llm = None
            self.llm = self._default_llm

        if old_custom is not None and old_custom is not self._custom_llm:
            try:
                if hasattr(old_custom, "close"):
                    await old_custom.close()
            except Exception:
                pass

    def handle_device_bound(self):
        """当设备通过绑定码或控制台在线绑定/修改成功时，秒级刷新状态并触发完整组件初始化"""
        self.need_bind = False
        self.bind_code = None
        self.session.device.is_bound = True
        self.session.device.bind_code = None
        if hasattr(self, "bind_completed_event"):
            self.bind_completed_event.set()
        self.reload_agent_runtime()

    def reload_agent_runtime(self):
        """当在线设备绑定的智能体发生变更（绑定/修改/划拨/迁移）时，实时热切换 Agent 配置与工具集 (NEW-08)"""
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(
                self._reload_agent_and_init_components(force_agent_refresh=True), self.loop
            )
        else:
            self._full_components_initializing = True
            if self.executor:
                self.executor.submit(self._initialize_components, True)

    async def _reload_agent_and_init_components(self, *, force_agent_refresh: bool = False):
        """从数据库重新载入绑定的专属 Agent，并按需刷新 LLM / TTS / Prompt / MCP 工具"""
        old_handler = getattr(self, "func_handler", None) if force_agent_refresh else None
        try:
            device_id = self.session.device.device_id
            if self.device_repo and self.agent_repo and device_id:
                agent_data = await resolve_active_agent_for_device(
                    device_id,
                    self.device_repo,
                    self.agent_repo,
                )
                if agent_data:
                    agent_tools = await self.agent_repo.get_agent_tools(agent_data.get("id"))
                    self.session.agent = AgentRuntimeProfile.from_db_record(
                        agent_data=agent_data,
                        tools=agent_tools,
                        default_config=self.config,
                    )
                    await self._apply_agent_llm()
                    logger.info(
                        f"设备 [{device_id}] 在线刷新成功，已挂载专属 Agent [{agent_data.get('agent_code')}]"
                    )
        except Exception as e:
            logger.warning(f"在线重载设备 Agent 失败: {e}")

        if old_handler is not None:
            try:
                await old_handler.cleanup()
            except Exception as clean_err:
                logger.debug(f"热更新清理旧工具处理器忽略异常: {clean_err}")

        # 若设备刚从待绑定状态在线解锁：补建 chat_sessions 会话并补发延后的 MCP initialize (SEC-25)
        if not self.need_bind:
            if (
                self.chat_repo is not None
                and not getattr(self, "_chat_session_created", False)
                and self.session.device.device_id
            ):
                self._chat_session_created = True
                asyncio.create_task(
                    self.chat_repo.create_session(
                        session_id=self.session_id,
                        device_id=self.session.device.device_id,
                        agent_id=self.session.agent.agent_id,
                    )
                )
            if getattr(self, "_pending_mcp_init", False) and not getattr(self, "_mcp_init_sent", False):
                self._pending_mcp_init = False
                self._mcp_init_sent = True
                from features.device.voice.device_mcp import MCPClient, send_mcp_initialize_message

                if self.mcp_client is None:
                    self.mcp_client = MCPClient()
                asyncio.create_task(send_mcp_initialize_message(self))

        self._full_components_initializing = True
        if self.executor:
            self.executor.submit(self._initialize_components, force_agent_refresh)

    def _initialize_components(self, force_agent_refresh: bool = False):
        """组件初始化流水线：TTS -> ASR -> Tools -> Fewshot（支持 force_agent_refresh 热切换智能体）"""
        with self._init_lock:
            try:
                need_new_tts = (
                    self.tts is None
                    or (isinstance(self.tts, DefaultTTS) and not self.need_bind)
                    or (force_agent_refresh and not self.need_bind)
                )
                if need_new_tts:
                    old_tts = self.tts
                    self.tts = self._initialize_tts()
                    if old_tts is not None and old_tts is not self.tts:
                        try:
                            if hasattr(old_tts, "tts_priority_thread"):
                                old_tts.tts_priority_thread = None
                            if self.loop and self.loop.is_running() and hasattr(old_tts, "close"):
                                asyncio.run_coroutine_threadsafe(old_tts.close(), self.loop)
                        except Exception:
                            pass
                    if self.loop and self.loop.is_running():
                        asyncio.run_coroutine_threadsafe(
                            self.tts.open_audio_channels(self), self.loop
                        )
                elif self.tts is not None and not getattr(self.tts, "tts_priority_thread", None):
                    if self.loop and self.loop.is_running():
                        asyncio.run_coroutine_threadsafe(
                            self.tts.open_audio_channels(self), self.loop
                        )

                if self.need_bind:
                    self.bind_completed_event.set()
                    return

                already_initialized = self.vad is not None and self.asr is not None
                if already_initialized and not force_agent_refresh:
                    return

                if self.session.agent.system_prompt:
                    prompt = self.prompt_manager.get_quick_prompt(self.session.agent.system_prompt)
                    self.change_system_prompt(prompt)
                    logger.info(
                        f"快速初始化组件: prompt成功 {prompt[:50]}..."
                    )

                if not already_initialized or force_agent_refresh:
                    if self.vad is None or force_agent_refresh:
                        self.vad = self._initialize_vad()
                    if self.asr is None or force_agent_refresh:
                        self.asr = self._initialize_asr()

                    if self.asr is not None and self.loop and self.loop.is_running():
                        asyncio.run_coroutine_threadsafe(
                            self.asr.open_audio_channels(self), self.loop
                        )

                self._initialize_tools()
                self._init_prompt_enhancement()
                self.chat_orchestrator.inject_tool_call_fewshot()

            except Exception as e:
                logger.error(f"实例化组件失败: {e}")

    def _init_prompt_enhancement(self):
        enhanced_prompt = self.prompt_manager.build_enhanced_prompt(
            self.session.agent.system_prompt,
            self.session.device.device_id,
            self.session.device.client_ip,
        )
        if enhanced_prompt:
            self.change_system_prompt(enhanced_prompt)
            logger.debug("系统提示词已增强更新")

    def _initialize_vad(self):
        if os.getenv("VOICEAI_SKIP_MODEL_WARMUP", "0") == "1" and self._vad is not None:
            return self._vad
        vad_cands = self.session.agent.get_candidates("vad")
        if vad_cands:
            try:
                return create_vad_provider(vad_cands[0], system_config=self.config)
            except Exception as e:
                logger.warning(f"初始化 Agent VAD 失败，回退默认 VAD: {e}")
        if self._vad is not None:
            return self._vad
        rt_vad = self.config.get("vad")
        if rt_vad and os.getenv("VOICEAI_SKIP_MODEL_WARMUP", "0") != "1":
            return create_vad_provider(rt_vad, system_config=self.config)
        return None

    def _initialize_tts(self):
        tts = None
        try:
            auto_delete = is_chat_auto_delete(self.config)
            tts_cands = self.session.agent.get_candidates("tts")
            if tts_cands:
                tts = create_tts_provider(
                    tts_cands[0],
                    candidates=tts_cands,
                    delete_audio_file=auto_delete,
                    system_config=self.config,
                )
            elif self.config.get("tts"):
                rt_cands = (self.config.get("model_candidates") or {}).get("tts")
                tts = create_tts_provider(
                    self.config["tts"],
                    candidates=rt_cands,
                    delete_audio_file=auto_delete,
                    system_config=self.config,
                )
        except Exception as e:
            logger.warning(f"初始化 TTS 服务失败，降级使用 DefaultTTS: {e}")

        if tts is None:
            tts = DefaultTTS(self.config, delete_audio_file=True)

        return tts

    def _initialize_asr(self):
        if os.getenv("VOICEAI_SKIP_MODEL_WARMUP", "0") == "1":
            return self._asr
        auto_delete = is_chat_auto_delete(self.config)
        asr_cands = self.session.agent.get_candidates("asr")
        if asr_cands:
            try:
                return create_asr_provider(
                    asr_cands[0],
                    candidates=asr_cands,
                    delete_audio_file=auto_delete,
                    system_config=self.config,
                )
            except Exception as e:
                logger.warning(f"初始化 Agent ASR 失败，回退默认 ASR: {e}")
        if (
            self._asr is not None
            and hasattr(self._asr, "interface_type")
            and self._asr.interface_type == InterfaceType.LOCAL
        ):
            return self._asr
        if self.config.get("asr"):
            rt_cands = (self.config.get("model_candidates") or {}).get("asr")
            return create_asr_provider(
                self.config["asr"],
                candidates=rt_cands,
                delete_audio_file=auto_delete,
                system_config=self.config,
            )
        return self._asr

    def _initialize_tools(self):
        """初始化统一工具处理器（原生插件、服务端 MCP 与设备端 MCP）"""
        self.func_handler = UnifiedToolHandler(
            self,
            extra_executors={ToolType.DEVICE_MCP: DeviceMCPExecutor(self)},
            display_callback=send_display_message,
        )

        if hasattr(self, "loop") and self.loop:
            asyncio.run_coroutine_threadsafe(
                self.func_handler._initialize(), self.loop
            )

    async def on_audio_message(self, message):
        return await handleAudioMessage(self, message)

    async def on_asr_result(self, text: str):
        return await startToChat(self, text)

    async def on_tts_audio(self, sentence_type, audio_datas, text, sentence_id=None):
        return await sendAudioMessage(self, sentence_type, audio_datas, text, sentence_id)

    def change_system_prompt(self, prompt: str):
        self.session.agent.system_prompt = prompt
        self.dialogue.update_system_message(prompt)

    # -------------------------------------------------------------
    # 大模型对话与工具调用代理方法（无缝兼容历史接口）
    # -------------------------------------------------------------
    def chat(self, query: Optional[str] = None, depth: int = 0):
        """代理至 ChatOrchestrator 执行对话"""
        return self.chat_orchestrator.chat(query, depth)

    def clear_speak_status(self):
        """重置设备当前讲话与情绪推流状态"""
        self.client_is_speaking = False
        self.emotion_sent = False
        self.tts_round_emotion_sent = False
        self.current_emotion = None
        logger.debug("清除服务端讲话状态")

    async def close(self, ws=None):
        """释放当前连接的所有软硬件与网络资源"""
        try:
            if (
                hasattr(self, "vad")
                and self.vad
                and hasattr(self.vad, "release_conn_resources")
            ):
                self.vad.release_conn_resources(self)

            if hasattr(self, "_connection_opus_decoder"):
                try:
                    delattr(self, "_connection_opus_decoder")
                except Exception:
                    pass

            self.client_audio_buffer.clear()

            if self.vad_resume_task and not self.vad_resume_task.done():
                self.vad_resume_task.cancel()
                self.vad_resume_task = None

            if self.timeout_task and not self.timeout_task.done():
                self.timeout_task.cancel()
                try:
                    await self.timeout_task
                except asyncio.CancelledError:
                    pass
                self.timeout_task = None

            if hasattr(self, "func_handler") and self.func_handler:
                try:
                    await self.func_handler.cleanup()
                except Exception as cleanup_error:
                    logger.error(
                        f"清理工具处理器时出错: {cleanup_error}"
                    )

            if hasattr(self, "pipeline") and self.pipeline:
                try:
                    await self.pipeline.close()
                except Exception as pipeline_error:
                    logger.debug(f"清理交互管道时出错: {pipeline_error}")

            if self.stop_event:
                self.stop_event.set()

            self.clear_queues()

            target_ws = ws or self.websocket
            if target_ws:
                try:
                    await target_ws.close()
                except Exception as ws_error:
                    logger.debug(f"关闭WebSocket连接时忽略异常: {ws_error}")

            if self._custom_llm is not None:
                try:
                    if hasattr(self._custom_llm, "close_async"):
                        await self._custom_llm.close_async()
                except Exception:
                    pass
                self._custom_llm = None

            if self.tts:
                await self.tts.close()
            if self.asr:
                await self.asr.close()

            # 会话生命周期完结入库（仅针对已通过准入校验的连接）
            if self.chat_repo is not None and getattr(self, "session_id", None) and self._registered_device_id:
                try:
                    close_reason = "normal"
                    if getattr(self, "close_after_chat", False):
                        close_reason = "agent_exit"
                    elif getattr(self, "stop_event", None) and self.stop_event.is_set():
                        close_reason = "timeout"
                    asyncio.create_task(
                        self.chat_repo.finish_session(
                            session_id=self.session_id,
                            close_reason=close_reason,
                        )
                    )
                except Exception as finish_err:
                    logger.debug(f"完结会话持久化记录失败: {finish_err}")

            # 释放连接引用的共享线程池（全局复用，不执行 shutdown）
            self.executor = None
            logger.info("连接资源已释放")
        except Exception as e:
            logger.error(f"关闭连接时出错: {e}")
        finally:
            if self.stop_event:
                self.stop_event.set()

    def clear_queues(self):
        """清空所有任务队列 (包含 ASR 与 TTS 音频/文本队列)"""
        queues_to_clear = [self.asr_audio_queue]
        if self.tts:
            if hasattr(self.tts, "tts_text_queue") and self.tts.tts_text_queue:
                queues_to_clear.append(self.tts.tts_text_queue)
            if hasattr(self.tts, "tts_audio_queue") and self.tts.tts_audio_queue:
                queues_to_clear.append(self.tts.tts_audio_queue)

        for q in queues_to_clear:
            if not q:
                continue
            while not q.empty():
                try:
                    q.get_nowait()
                except queue.Empty:
                    break

        if hasattr(self, "audio_rate_controller") and self.audio_rate_controller:
            self.audio_rate_controller.reset()
            logger.debug("已重置音频流控器")

    def new_trace_id(self) -> str:
        """生成并绑定本轮对话的全链路 Trace ID (UUIDv7)，并重置统计指标"""
        self.trace_id = uuid7_str()
        self.trace_start_time = time.time()
        self.trace_audio_packet_count = 0
        self.trace_audio_bytes = 0
        if hasattr(self, "session") and hasattr(self.session, "turn_metrics"):
            self.session.turn_metrics.reset(self.trace_id)
        return self.trace_id

    def get_trace_id(self) -> str:
        """获取当前链路的 Trace ID，未分配时兜底返回 no-trace"""
        return getattr(self, "trace_id", None) or "no-trace"

    def reset_audio_states(self):
        """重置所有音频相关状态(VAD + ASR)"""
        self.client_audio_buffer.clear()
        self.client_have_voice = False
        self.client_voice_stop = False
        self.client_voice_window.clear()
        self.last_is_voice = False
        self.vad_last_voice_time = 0.0
        self.asr_audio.clear()
        logger.debug("All audio states reset.")

    async def _check_timeout(self):
        """检查连接超时"""
        try:
            while not self.stop_event.is_set():
                last_activity_time = self.last_activity_time
                if self.need_bind:
                    last_activity_time = self.first_activity_time

                if last_activity_time > 0.0:
                    current_time = time.time() * 1000
                    timeout_seconds = self.session.device.idle_timeout + 60
                    if (
                        current_time - last_activity_time
                        > timeout_seconds * 1000
                    ):
                        if not self.stop_event.is_set():
                            logger.info("连接超时，准备关闭")
                            self.stop_event.set()
                            try:
                                await self.close(self.websocket)
                            except Exception as close_error:
                                logger.error(
                                    f"超时关闭连接时出错: {close_error}"
                                )
                        break
                await asyncio.sleep(10)
        except Exception as e:
            logger.error(f"超时检查任务出错: {e}")
        finally:
            logger.info("超时检查任务已退出")
