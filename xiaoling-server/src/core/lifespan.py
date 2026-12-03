from __future__ import annotations

import asyncio
import os
import secrets
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI

from config.logger import flush_logger, get_logger, init_logging
from config.schema import VoiceAIConfig
from config.settings import get_log_dir, load_typed_config
from core.ai.agents.repository import AgentRepository
from core.container import AppContainer, EmailCodeStore
from core.db import close_db_pool, create_db_pool
from core.security.casbin import create_enforcer
from core.settings.repository import SettingsRepository
from core.utils.gc_manager import get_gc_manager
from core.utils.modules_initialize import initialize_modules
from core.utils.util import check_ffmpeg_installed, get_local_ip
from features.admin.repository import AdminRepository
from features.admin.service import AdminService
from features.device.registry import DeviceRegistry
from features.device.repository import DeviceRepository
from features.user.repository import UserRepository

logger = get_logger(__name__)


def _apply_default_agent_to_runtime(
    settings: VoiceAIConfig,
    runtime_config: dict[str, Any],
    agent_data: dict[str, Any],
) -> None:
    """将数据库中默认智能体的多模态模型候选链 (ai_agent_models) 与交互策略装配至运行时配置"""
    from core.ai.providers.spec import ProviderSpec

    pipeline_type = agent_data.get("pipeline_type", "local")
    raw_by_type: dict[str, Any] = agent_data.get("models_by_type") or {}
    raw_candidates: dict[str, list[dict[str, Any]]] = (
        agent_data.get("model_candidates") or {}
    )

    if pipeline_type in ("local", "cascade"):
        missing = [
            slot.upper()
            for slot in ("vad", "asr", "llm", "tts")
            if slot not in raw_by_type
        ]
        if missing:
            raise RuntimeError(
                f"启动失败：默认智能体 [{agent_data.get('agent_code')}] 模式为 '{pipeline_type}'，"
                f"但缺少必要模型关联: {', '.join(missing)}"
            )
    elif pipeline_type == "s2s":
        if "s2s" not in raw_by_type:
            raise RuntimeError(
                f"启动失败：默认智能体 [{agent_data.get('agent_code')}] 模式为 's2s'，但未关联有效 S2S 模型。"
            )

    resolved_candidates: dict[str, list[dict[str, Any]]] = {}
    for mt in ("vad", "asr", "llm", "tts", "s2s", "vlm"):
        cand_list = raw_candidates.get(mt) or (
            [raw_by_type[mt]] if mt in raw_by_type else []
        )
        if not cand_list:
            continue
        spec_dicts = [
            ProviderSpec.from_dict(
                c,
                default_model_type=mt,
                system_config=runtime_config,
                validate_local_path=True,
            ).to_dict()
            for c in cand_list
        ]
        resolved_candidates[mt] = spec_dicts
        runtime_config[mt] = spec_dicts[0]

    runtime_config["pipeline_type"] = pipeline_type
    runtime_config["model_candidates"] = resolved_candidates

    wakeup_words = agent_data.get("wakeup_words")
    welcome_msg = agent_data.get("welcome_msg")
    ending_msg = agent_data.get("ending_msg")
    exit_commands = agent_data.get("exit_commands")

    if wakeup_words:
        settings.wakeup.words = list(wakeup_words)
        runtime_config.setdefault("wakeup", {})["words"] = settings.wakeup.words
    if welcome_msg:
        settings.wakeup.response = str(welcome_msg)
        runtime_config.setdefault("wakeup", {})["response"] = settings.wakeup.response
    if exit_commands:
        runtime_config["exit_commands"] = list(exit_commands)

    ending_msg_val = str(ending_msg or settings.character.ending_msg)
    settings.character.ending_msg = ending_msg_val
    runtime_config.setdefault("character", {})["ending_msg"] = ending_msg_val

    logger.info(
        f"已从数据库全自动装配默认 Agent [{agent_data.get('agent_code')}] ({pipeline_type}) 运行时组件: "
        f"VAD={(raw_by_type.get('vad') or {}).get('name')}, "
        f"ASR={(raw_by_type.get('asr') or {}).get('name')}, "
        f"LLM={(raw_by_type.get('llm') or {}).get('name')}, "
        f"TTS={(raw_by_type.get('tts') or {}).get('name')}, "
        f"S2S={(raw_by_type.get('s2s') or {}).get('name')}, "
        f"WakeupWords={settings.wakeup.words}, WelcomeMsg='{settings.wakeup.response}', "
        f"EndingMsg='{ending_msg_val}'"
    )


_WEAK_SECRET_VALUES = frozenset({
    "",
    "voiceai_default_secret_key_2026",
    "changeme",
    "secret",
    "password",
    "default",
})
_MIN_SECRET_LENGTH = 32


def _is_strong_secret(val: str) -> bool:
    clean = (val or "").strip()
    return len(clean) >= _MIN_SECRET_LENGTH and clean.lower() not in _WEAK_SECRET_VALUES


async def _resolve_and_bootstrap_security_secrets(
    settings: VoiceAIConfig,
    runtime_config: dict[str, Any],
    settings_repo: Optional[Any] = None,
    dynamic_settings: Optional[dict[str, Any]] = None,
) -> None:
    """
    双域物理隔离安全装配 (SEC-03 / Cloud-Native):
    将用户 JWT 密钥与硬件 HMAC 密钥彻底物理隔离。
    单一事实源与零兜底铁律：
      统一从 Key Vault / secrets.{env}.env 注入的 os.environ 环境变量读取；
      若未提供或长度不足，严格执行 Fail-Fast 抛出 RuntimeError，严禁在 DB 中保存或多层兜底。
    """
    d_settings = dynamic_settings or {}

    # 1. 解析用户端 JWT 签名密钥
    env_jwt = (
        os.getenv("VOICEAI_JWT_SECRET")
        or os.getenv("SECURITY_JWT_SECRET")
        or str(d_settings.get("security.jwt_secret") or "")
    ).strip()
    if not env_jwt:
        raise RuntimeError(
            "启动失败：未检测到用户端 JWT 签名密钥 (VOICEAI_JWT_SECRET)！"
            f"请在 Key Vault 或 config/secrets.{{env}}.env 中配置 >={_MIN_SECRET_LENGTH} 字符的强密钥。"
        )
    if not _is_strong_secret(env_jwt):
        raise RuntimeError(
            f"启动失败：环境变量 VOICEAI_JWT_SECRET 长度不足 {_MIN_SECRET_LENGTH} 字符或使用了弱默认密钥。"
        )
    jwt_secret = env_jwt
    jwt_source = "env:VOICEAI_JWT_SECRET" if os.getenv("VOICEAI_JWT_SECRET") else "sec_bootstrap"

    # 2. 解析硬件端 HMAC 鉴权密钥
    env_dev = (
        os.getenv("VOICEAI_DEVICE_AUTH_KEY")
        or os.getenv("SECURITY_DEVICE_AUTH_KEY")
        or str(d_settings.get("security.device_auth_key") or "")
    ).strip()
    if not env_dev:
        raise RuntimeError(
            "启动失败：未检测到硬件端 HMAC 鉴权密钥 (VOICEAI_DEVICE_AUTH_KEY)！"
            f"请在 Key Vault 或 config/secrets.{{env}}.env 中配置 >={_MIN_SECRET_LENGTH} 字符的强密钥。"
        )
    if not _is_strong_secret(env_dev):
        raise RuntimeError(
            f"启动失败：环境变量 VOICEAI_DEVICE_AUTH_KEY 长度不足 {_MIN_SECRET_LENGTH} 字符或使用了弱默认密钥。"
        )
    if env_dev == jwt_secret:
        raise RuntimeError(
            "启动失败：VOICEAI_DEVICE_AUTH_KEY 严禁与用户端 JWT 密钥 (VOICEAI_JWT_SECRET) 相同。"
        )
    device_auth_key = env_dev
    dev_source = "env:VOICEAI_DEVICE_AUTH_KEY" if os.getenv("VOICEAI_DEVICE_AUTH_KEY") else "sec_bootstrap"

    settings.server.jwt_secret = jwt_secret
    settings.server.device_auth_key = device_auth_key
    server_rt = runtime_config.setdefault("server", {})
    server_rt["jwt_secret"] = jwt_secret
    server_rt["device_auth_key"] = device_auth_key
    logger.info(
        f"[Security] 双域密钥隔离就绪: jwt_secret({jwt_source}), device_auth_key({dev_source})"
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI 应用生命周期与依赖注入容器装配器：
    1. 加载强类型配置 VoiceAIConfig，执行基础设施 Fail-Fast 校验；
    2. 创建 PostgreSQL 连接池、共享 httpx.AsyncClient 连接池与 Casbin Enforcer；
    3. 同步受控 API 端点并从数据库预热默认 Agent 与 DeviceRegistry；
    4. 预热本地语音模型（VAD / ASR / LLM / TTS）并按需启动内嵌 MQTT Broker；
    5. 封装为强类型 AppContainer 挂载至 app.state.container，停机时逆序优雅释放。
    """
    check_ffmpeg_installed()
    settings = load_typed_config()
    init_logging(settings, force_reinit=True)

    if not settings.storage.root_dir.strip():
        err_msg = "启动失败：未配置 storage.root_dir 宿主机通用挂载根目录，请在配置文件中指定。"
        logger.error(err_msg)
        raise RuntimeError(err_msg)

    runtime_config = settings.to_runtime_dict()
    logger.info("服务端 MCP 工具采用 Per-Agent 动态隔离架构，按连接从数据库 ai_mcp / ai_agent_mcp 表注入")

    db_pool = await create_db_pool(settings.database)
    http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=8.0),
        limits=httpx.Limits(
            max_connections=100,
            max_keepalive_connections=20,
            keepalive_expiry=30.0,
        ),
        transport=httpx.AsyncHTTPTransport(retries=2),
    )
    mqtt_broker = None
    gc_manager = get_gc_manager(interval_seconds=300)

    # 启动时自动收敛异常中断遗留的陈旧孤儿 active 会话，避免锁死智能体删除
    try:
        async with db_pool.acquire(timeout=5.0) as cleanup_conn:
            await cleanup_conn.execute(
                """
                UPDATE ai_chat_sessions
                SET status = 'closed'
                WHERE status = 'active'
                  AND last_message_at < NOW() - INTERVAL '30 minutes'
                """
            )
    except Exception as sess_err:
        logger.warning(f"[Lifespan] 收敛陈旧活跃对话会话警告: {sess_err}")

    try:
        settings_repo = SettingsRepository(db_pool)
        agent_repo = AgentRepository(db_pool)
        device_repo = DeviceRepository(db_pool)
        admin_repo = AdminRepository(db_pool)
        user_repo = UserRepository(db_pool)

        enforcer = await create_enforcer(db_pool)
        admin_service = AdminService(
            repo=admin_repo,
            user_repo=user_repo,
            enforcer=enforcer,
        )
        try:
            await admin_service.sync_api_endpoints(app)
            await admin_service.init_default_admin_rules()
        except Exception as casbin_err:
            logger.warning(f"[Casbin] 启动同步受控 API 端点警告: {casbin_err}")

        dynamic_settings = await settings_repo.get_all_settings()
        logger.info(f"数据库连接就绪，已加载动态业务配置 (sys_settings: {len(dynamic_settings)} 项)")

        await _resolve_and_bootstrap_security_secrets(
            settings=settings,
            runtime_config=runtime_config,
        )

        websocket_url = settings.endpoints.websocket_url
        if not websocket_url or not str(websocket_url).strip():
            err_msg = (
                "启动失败：未在配置文件中配置硬件 WebSocket 连接地址 (endpoints.websocket_url)。"
            )
            logger.error(err_msg)
            raise RuntimeError(err_msg)

        if settings.mqtt.enabled:
            mqtt_endpoint = settings.mqtt.external_endpoint
            if not mqtt_endpoint or not str(mqtt_endpoint).strip():
                err_msg = (
                    "启动失败：启用 MQTT 时必须在配置文件中配置硬件网关端点 (mqtt.external_endpoint)。"
                )
                logger.error(err_msg)
                raise RuntimeError(err_msg)

        default_device_agent_code = str(
            dynamic_settings.get("device.default_agent_code") or ""
        ).strip()
        if not default_device_agent_code:
            err_msg = (
                "启动失败：未在 sys_settings 表中配置硬件默认智能体编码 (device.default_agent_code)。"
            )
            logger.error(err_msg)
            raise RuntimeError(err_msg)
        agent_data = await agent_repo.get_agent_with_providers(
            agent_code=default_device_agent_code
        )
        if not agent_data:
            raise RuntimeError(
                f"启动失败：数据库中未找到硬件默认智能体 (agent_code='{default_device_agent_code}')。"
            )
        _apply_default_agent_to_runtime(settings, runtime_config, agent_data)

        device_registry = DeviceRegistry(settings, repo=device_repo)

        skip_warmup = (
            bool(settings.server.skip_model_warmup)
            or os.getenv("VOICEAI_SKIP_MODEL_WARMUP", "0") == "1"
        )
        if skip_warmup:
            logger.info("检测到 skip_model_warmup=True，跳过重型模型预热")
            modules = initialize_modules(
                runtime_config,
                init_vad=False,
                init_asr=False,
                init_llm=True,
                init_tts=False,
            )
        else:
            logger.info("正在执行核心 AI 模块 (VAD / ASR / LLM / MeloTTS) 预热与初始化...")
            loop = asyncio.get_running_loop()
            modules = await loop.run_in_executor(
                None,
                initialize_modules,
                runtime_config,
                True,  # SileroVAD
                True,  # FunASR (SenseVoiceSmall)
                True,  # OpenAILLM
                True,  # TTS (含 MeloTTS 本地模型加载与预热)
            )
            # 显式校验并执行 TTS 模块预热
            tts_module = modules.get("tts")
            if tts_module and hasattr(tts_module, "warmup"):
                await loop.run_in_executor(None, tts_module.warmup)
            if tts_module:
                from features.device.voice.handlers.cached_phrase import (
                    prewarm_agent_phrase_caches,
                )

                asyncio.create_task(
                    prewarm_agent_phrase_caches(
                        runtime_config,
                        tts_provider=tts_module,
                        welcome_msg=settings.wakeup.response,
                        ending_msg=settings.character.ending_msg,
                    )
                )

        if settings.mqtt.enabled:
            from features.device.mqtt import start_embedded_mqtt_broker

            mqtt_broker = await start_embedded_mqtt_broker(settings)

        container = AppContainer(
            settings=settings,
            runtime_config=runtime_config,
            db_pool=db_pool,
            http_client=http_client,
            device_registry=device_registry,
            enforcer=enforcer,
            email_code_store=EmailCodeStore(pool=db_pool),
            vad=modules.get("vad"),
            asr=modules.get("asr"),
            llm=modules.get("llm"),
            tts=modules.get("tts"),
            mqtt_broker=mqtt_broker,
        )
        app.state.container = container

        await gc_manager.start()

        local_ip = get_local_ip()
        port = settings.server.port
        logger.info(f"Websocket地址是\t{websocket_url}")
        logger.info(f"OTA接口是\t\thttp://{local_ip}:{port}/dev/ota")
        logger.info(f"视觉分析接口是\thttp://{local_ip}:{port}/dev/vision")
        logger.info(f"管理与绑定接口是\thttp://{local_ip}:{port}/adm/devices")
        logger.info(f"OpenAPI文档地址\thttp://{local_ip}:{port}/docs")
        logger.info(f"本地文件日志落盘\t{get_log_dir(settings)}/voiceai.log")

        yield
    finally:
        logger.info("正在关闭服务，清理活跃会话与资源...")
        await gc_manager.stop()
        if mqtt_broker:
            try:
                await mqtt_broker.shutdown()
                logger.info("[MQTT] 嵌入式 MQTT Broker 已安全关闭")
            except Exception as e:
                logger.warning(f"[MQTT] 关闭 MQTT Broker 异常: {e}")

        container_ref: AppContainer | None = getattr(app.state, "container", None)
        if container_ref and container_ref.active_connections:
            await asyncio.gather(
                *(conn.close() for conn in list(container_ref.active_connections)),
                return_exceptions=True,
            )

        if container_ref and container_ref.llm and hasattr(container_ref.llm, "close_async"):
            try:
                await container_ref.llm.close_async()
            except Exception:
                pass

        from core.ai.tools.server_mcp.mcp_manager import shutdown_global_mcp_pool

        await shutdown_global_mcp_pool()
        await http_client.aclose()
        await close_db_pool(db_pool)
        logger.info("XiaoLing Server 已优雅停机。")
        flush_logger(timeout=0.5)
