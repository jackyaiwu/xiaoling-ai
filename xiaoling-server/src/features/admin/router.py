from __future__ import annotations

"""
企业管理后台与系统级公共探活路由 (Feature: Admin - Router)
受控后台前缀: /adm
公共探活前缀: /pbl
"""

import os
from typing import Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from config.logger import get_logger
from core.ai.agents.dependencies import AgentRepoDep
from core.schemas import ApiResponse
from core.security.dependencies import AuthorizedUserDep, check_permissions
from core.security.rate_limit import SlidingWindowRateLimiter
from core.settings.dependencies import SettingsRepoDep
from core.utils.util import (
    filter_sensitive_info,
    mask_setting_item,
    restore_masked_secrets,
)
from features.admin.dependencies import AdminServiceDep
from features.admin.schemas import (
    AdminUserCreateRequest,
    AdminUserListResponse,
    AdminUserSingleResponse,
    AdminUserUpdateRequest,
    AgentCreateRequest,
    AgentDeleteResponse,
    AgentListResponse,
    AgentModelsUpdateRequest,
    AgentSingleResponse,
    AgentToolsUpdateRequest,
    AgentTransferDevicesRequest,
    AgentUpdateRequest,
    DeviceBatchCountResponse,
    DeviceBindRequest,
    DeviceBindResponse,
    DeviceIdResponse,
    DeviceListResponse,
    DeviceNotificationListResponse,
    DeviceNotificationResendResponse,
    DeviceReassignRequest,
    DictItemCreateRequest,
    DictItemDeleteResponse,
    DictItemListResponse,
    DictItemSingleResponse,
    DictItemUpdateRequest,
    EndpointListResponse,
    McpToolAgentsUpdateRequest,
    McpToolCreateRequest,
    McpToolDeleteResponse,
    McpToolListResponse,
    McpToolSingleResponse,
    McpToolTestRequest,
    McpToolTestResponse,
    McpToolUpdateRequest,
    ProviderAgentsUpdateRequest,
    ProviderCreateRequest,
    ProviderDeleteResponse,
    ProviderListResponse,
    ProviderSingleResponse,
    ProviderTestRequest,
    ProviderTestResponse,
    ProviderUpdateRequest,
    RoleCreateRequest,
    RoleCreateResponse,
    RoleDeleteResponse,
    RoleListResponse,
    RoleNamesResponse,
    RoleUpdateRequest,
    RoleUpdateResponse,
    RoleUsersResponse,
    RoleUsersUpdateRequest,
    RoleUsersUpdateResponse,
    SettingCreateRequest,
    SettingDeleteResponse,
    SettingListResponse,
    SettingSingleResponse,
    SettingUpdateRequest,
)
from features.device.dependencies import (
    DeviceRegistryDep,
    DeviceServiceDep,
    NotificationRepoDep,
)

logger = get_logger(__name__)

public_router = APIRouter(prefix="/pbl", tags=["Public / 系统探活"])

router = APIRouter(
    prefix="/adm",
    tags=["Admin / 管理后台"],
    dependencies=[Depends(check_permissions)],
)


# ==============================================================================
# 0. 公共健康检查探活 (/pbl/health)
# ==============================================================================
@public_router.get(
    "/health",
    response_class=PlainTextResponse,
    summary="服务公共探活接口",
)
async def public_health_check():
    """公共健康检查探活接口，返回 OK 纯文本，不暴露系统内部敏感组件与数据库拓扑信息"""
    return PlainTextResponse("OK")


# ==============================================================================
# 1. 硬件设备管理 (/adm/devices/*)
# ==============================================================================
@router.get(
    "/devices",
    response_model=ApiResponse[DeviceListResponse],
    summary="查看设备列表",
    description="分页查询已绑定 (bound) 或待绑定 (pending) 的硬件设备清单及其配对码与实时在线状态。",
)
async def list_devices(
    registry: DeviceRegistryDep,
    scope: Literal["bound", "pending"] = Query(
        default="bound", description="查询范围: bound(已绑定设备) | pending(待配对设备)"
    ),
    page: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=20, ge=1, le=200, description="每页条数"),
    search: Optional[str] = Query(
        default=None, description="按名称 / MAC / 客户端标识 / 板型 / 配对码搜索"
    ),
):
    if scope == "pending":
        total, items = await registry.list_pending_devices(
            page=page, size=size, search=search
        )
    else:
        total, items = await registry.list_bound_devices(
            page=page, size=size, search=search
        )
    return ApiResponse.ok(
        data={
            "items": items,
            "total": total,
            "page": page,
            "size": size,
            "require_bind": registry.require_bind,
        }
    )


_device_bind_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=60.0)


@router.post(
    "/devices/bind",
    response_model=ApiResponse[DeviceBindResponse],
    summary="绑定硬件设备",
    description="通过 6 位数字验证码或 MAC 地址绑定新设备，指定关联智能体并解锁在线会话。",
)
async def bind_device(
    payload: DeviceBindRequest,
    registry: DeviceRegistryDep,
    current_user: AuthorizedUserDep,
):
    op_id = current_user.id

    try:
        if payload.bind_code and payload.bind_code.strip():
            if not _device_bind_limiter.allow(f"bind:{op_id}"):
                raise HTTPException(
                    status_code=429,
                    detail="配对码尝试过于频繁，请稍候再试",
                )
            record = await registry.bind_by_code(
                payload.bind_code.strip(),
                name=payload.name,
                agent_id=payload.agent_id,
                is_active=payload.is_active,
                client_id=payload.client_id,
                operator_id=op_id,
            )
            if not record:
                raise HTTPException(
                    status_code=404,
                    detail=f"未找到匹配的 6 位绑定码: {payload.bind_code}",
                )
            return ApiResponse.ok(data={"device": record})

        record = await registry.bind_by_device_id(
            payload.device_id.strip(),
            name=payload.name,
            agent_id=payload.agent_id,
            is_active=payload.is_active,
            client_id=payload.client_id,
            operator_id=op_id,
        )
        return ApiResponse.ok(data={"device": record})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete(
    "/devices/{device_id}",
    response_model=ApiResponse[DeviceIdResponse],
    summary="解绑移除设备",
    description="解绑并物理删除指定硬件设备及其关联的历史对话会话、追踪明细与通知推送记录。【高风险】此操作不可恢复。",
)
async def unbind_device(
    device_id: str,
    registry: DeviceRegistryDep,
    current_user: AuthorizedUserDep,
):
    op_id = current_user.id
    removed = await registry.unbind(device_id, operator_id=op_id)
    if not removed:
        raise HTTPException(status_code=404, detail=f"未找到设备记录: {device_id}")
    return ApiResponse.ok(data={"device_id": device_id})


@router.post(
    "/devices/{device_id}/reject",
    response_model=ApiResponse[DeviceIdResponse],
    summary="拒绝待配对设备",
    description="拒绝未绑定设备申请，将其在未绑定状态下设置为停用 (inactive) 并清除配对码。",
)
async def reject_pending_device(
    device_id: str,
    registry: DeviceRegistryDep,
    current_user: AuthorizedUserDep,
):
    op_id = current_user.id
    rejected = await registry.reject_device(device_id, operator_id=op_id)
    if not rejected:
        raise HTTPException(status_code=404, detail=f"未找到待配对设备记录: {device_id}")
    return ApiResponse.ok(data={"device_id": device_id})


@router.post(
    "/devices/reassign",
    response_model=ApiResponse[DeviceBatchCountResponse],
    summary="批量调配设备所属智能体",
    description="将选中的多台硬件设备批量重新划拨挂载至目标 AI 智能体。",
)
async def reassign_devices(
    payload: DeviceReassignRequest,
    registry: DeviceRegistryDep,
    current_user: AuthorizedUserDep,
):
    if not payload.device_ids:
        raise HTTPException(status_code=400, detail="请至少选择一台硬件设备")
    if not payload.target_agent_id:
        raise HTTPException(status_code=400, detail="请选择目标智能体")
    op_id = current_user.id
    try:
        count = await registry.reassign_devices(
            payload.device_ids, payload.target_agent_id, operator_id=op_id
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    msg = f"成功将 {count} 台设备转移至目标智能体"
    return ApiResponse.ok(data={"count": count}, message=msg)


@router.post(
    "/devices/transfer-agent",
    response_model=ApiResponse[DeviceBatchCountResponse],
    summary="智能体设备一键全量迁移",
    description="将原智能体下绑定的全部硬件设备一键全量转移至新的目标智能体。",
)
async def transfer_agent_devices(
    payload: AgentTransferDevicesRequest,
    registry: DeviceRegistryDep,
    current_user: AuthorizedUserDep,
):
    if payload.source_agent_id == payload.target_agent_id:
        raise HTTPException(status_code=400, detail="源智能体与目标智能体不能相同")
    op_id = current_user.id
    try:
        count = await registry.transfer_agent_devices(
            payload.source_agent_id, payload.target_agent_id, operator_id=op_id
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    msg = f"成功将 {count} 台设备全部迁移至新智能体"
    return ApiResponse.ok(data={"count": count}, message=msg)


@router.get(
    "/devices/notifications",
    response_model=ApiResponse[DeviceNotificationListResponse],
    summary="查询硬件设备主动通知列表",
    description="分页查询 dev_notifications 表中下发给硬件设备的 MQTT 主动通知记录，支持按设备和状态筛选。",
)
async def list_device_notifications(
    notif_repo: NotificationRepoDep,
    page: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=20, ge=1, le=200, description="每页条数"),
    device_id: Optional[str] = Query(default=None, description="按设备 MAC / ID 筛选"),
    status: Optional[str] = Query(default=None, description="按状态筛选 (pending, sent, failed)"),
):
    total, items = await notif_repo.list_notifications(
        page=page,
        size=size,
        device_id=device_id,
        status=status,
    )
    return ApiResponse.ok(
        data={
            "items": items,
            "total": total,
            "page": page,
            "size": size,
        }
    )


@router.post(
    "/devices/notifications/{notification_id}/resend",
    response_model=ApiResponse[DeviceNotificationResendResponse],
    summary="重新发送硬件设备主动通知",
    description="仅针对发送失败 (failed) 的通知记录触发再次下发，重置状态为 pending 并异步重新投递。",
)
async def resend_device_notification(
    notification_id: str,
    device_service: DeviceServiceDep,
):
    try:
        result = await device_service.resend_notification(notification_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not result:
        raise HTTPException(status_code=404, detail=f"未找到通知记录: #{notification_id}")
    return ApiResponse.ok(data=result)


# ==============================================================================
# 2. AI 智能体与模型服务商治理 (/adm/ai/*)
# ==============================================================================
@router.get(
    "/ai/agents",
    response_model=ApiResponse[AgentListResponse],
    summary="查看智能体列表",
    description="分页查询系统中已配置的 AI 智能体及其关联的模型提供商槽位。",
)
async def list_agents(
    agent_repo: AgentRepoDep,
    page: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=20, ge=1, le=200, description="每页条数"),
    search: Optional[str] = Query(default=None, description="按智能体名称/编码/提示词搜索"),
    active_only: bool = Query(default=False, description="是否仅返回启用项"),
):
    total, items = await agent_repo.list_agents(
        page=page, size=size, search=search, active_only=active_only
    )
    return ApiResponse.ok(
        data={"items": items, "total": total, "page": page, "size": size}
    )


async def _schedule_agent_phrase_prewarm(
    request: Request,
    agent_repo: AgentRepoDep,
    agent_id: Optional[str | int],
) -> None:
    """智能体新建或更新欢迎语/告别语/TTS槽位后，后台异步预热生成磁盘 WAV 缓存"""
    if not agent_id:
        return
    container = getattr(request.app.state, "container", None)
    if container is None:
        return
    skip_warmup = (
        bool(getattr(container.settings.server, "skip_model_warmup", False))
        or os.getenv("VOICEAI_SKIP_MODEL_WARMUP", "0") == "1"
    )
    if skip_warmup:
        return

    try:
        agent_data = await agent_repo.get_agent_with_providers(agent_id=agent_id)
        if not agent_data or agent_data.get("pipeline_type") not in ("local", "cascade"):
            return
        tts_cands = (agent_data.get("model_candidates") or {}).get("tts") or []
        if not tts_cands:
            return
        welcome_msg = str(agent_data.get("welcome_msg") or "").strip()
        ending_msg = str(agent_data.get("ending_msg") or "").strip()
        if not welcome_msg and not ending_msg:
            return

        import asyncio
        import copy
        from core.ai.providers.spec import ProviderSpec
        from features.device.voice.handlers.cached_phrase import (
            prewarm_agent_phrase_caches,
        )

        tts_spec = ProviderSpec.from_dict(
            tts_cands[0],
            default_model_type="tts",
            system_config=container.runtime_config,
            validate_local_path=True,
        )
        cfg_copy = copy.deepcopy(container.runtime_config)
        cfg_copy["tts"] = tts_spec.to_dict()
        asyncio.create_task(
            prewarm_agent_phrase_caches(
                cfg_copy,
                welcome_msg=welcome_msg,
                ending_msg=ending_msg,
            )
        )
    except Exception as prewarm_err:
        logger.debug(f"触发智能体欢迎/告别语异步预热忽略异常: {prewarm_err}")


@router.post(
    "/ai/agents",
    response_model=ApiResponse[AgentSingleResponse],
    summary="新建智能体",
    description="在系统中创建新的 AI 智能体，指定智能体标识、提示词、欢迎语及启用状态。",
)
async def create_agent(
    request: Request,
    payload: AgentCreateRequest,
    agent_repo: AgentRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        icfg = {"welcome_msg": payload.welcome_msg} if payload.welcome_msg else {}
        agent = await agent_repo.create_agent(
            agent_code=payload.agent_code,
            name=payload.name,
            system_prompt=payload.system_prompt,
            interaction_config=icfg,
            is_active=payload.is_active,
            operator_id=current_user.id,
        )
        if isinstance(agent, dict) and agent.get("models"):
            await _schedule_agent_phrase_prewarm(request, agent_repo, agent.get("id"))
        return ApiResponse.ok(data={"agent": agent})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"创建智能体失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=400,
            detail=f"创建智能体失败: {str(e)}",
        )


@router.put(
    "/ai/agents/{agent_id}",
    response_model=ApiResponse[AgentSingleResponse],
    summary="更新智能体信息与状态",
    description="编辑智能体基础信息、系统提示词、开场欢迎语或启用状态。",
)
async def update_agent(
    request: Request,
    agent_id: str,
    payload: AgentUpdateRequest,
    agent_repo: AgentRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        updated = await agent_repo.update_agent(
            agent_id=agent_id,
            agent_code=payload.agent_code,
            name=payload.name,
            system_prompt=payload.system_prompt,
            welcome_msg=payload.welcome_msg,
            is_active=payload.is_active,
            operator_id=current_user.id,
        )
        if not updated:
            raise HTTPException(
                status_code=404,
                detail=f"智能体不存在: id={agent_id}",
            )
        await _schedule_agent_phrase_prewarm(request, agent_repo, agent_id)
        return ApiResponse.ok(data={"agent": updated})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新智能体失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=400,
            detail=f"更新智能体失败: {str(e)}",
        )


@router.put(
    "/ai/agents/{agent_id}/models",
    response_model=ApiResponse[AgentSingleResponse],
    summary="更新智能体关联模型与默认配置",
    description="全量同步指定智能体挂载的模型列表及同模型类别下的默认首选标记。",
)
async def update_agent_models(
    request: Request,
    agent_id: str,
    payload: AgentModelsUpdateRequest,
    agent_repo: AgentRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        updated = await agent_repo.update_agent_models(
            agent_id=agent_id,
            models=[m.model_dump() for m in payload.models],
            operator_id=current_user.id,
        )
        if not updated:
            raise HTTPException(
                status_code=404,
                detail=f"智能体不存在: id={agent_id}",
            )
        await _schedule_agent_phrase_prewarm(request, agent_repo, agent_id)
        return ApiResponse.ok(data={"agent": updated})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新智能体关联模型失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=400,
            detail=f"更新智能体关联模型失败: {str(e)}",
        )


@router.put(
    "/ai/agents/{agent_id}/tools",
    response_model=ApiResponse[AgentSingleResponse],
    summary="更新智能体关联 MCP 工具",
    description="全量同步指定智能体挂载的 MCP 工具 UUID 列表 (ai_agent_mcp)。",
)
async def update_agent_tools(
    agent_id: str,
    payload: AgentToolsUpdateRequest,
    agent_repo: AgentRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        updated = await agent_repo.update_agent_tools(
            agent_id=agent_id,
            tool_ids=payload.tool_ids,
            operator_id=current_user.id,
        )
        if not updated:
            raise HTTPException(
                status_code=404,
                detail=f"智能体不存在: id={agent_id}",
            )
        return ApiResponse.ok(data={"agent": updated})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新智能体关联 MCP 工具失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=400,
            detail=f"更新智能体关联 MCP 工具失败: {str(e)}",
        )


@router.delete(
    "/ai/agents/{agent_id}",
    response_model=ApiResponse[AgentDeleteResponse],
    summary="删除智能体",
    description="从系统中物理删除指定智能体。若有硬件设备绑定、属于系统默认智能体或存在活跃会话，则拒绝删除并提示关联原因。",
)
async def delete_agent(
    agent_id: str,
    agent_repo: AgentRepoDep,
):
    try:
        ok = await agent_repo.delete_agent(agent_id=agent_id)
        if not ok:
            raise HTTPException(
                status_code=404,
                detail=f"智能体不存在或已被删除: id={agent_id}",
            )
        return ApiResponse.ok(data={"agent_id": agent_id})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"删除智能体失败: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail="删除智能体失败")


PROTECTED_SYSTEM_SETTING_KEYS = frozenset({
    "security.jwt_secret",
    "security.device_auth_key",
    "websocket.endpoint",
    "mqtt.endpoint",
    "notify.domain",
    "notify.api_key",
    "auth.default_user_role",
    "auth.microsoft_default_role",
    "azure.tenant_id",
    "azure.client_id",
    "azure.client_secret",
    "device.default_agent_code",
})


def _mask_provider_item(item: Optional[dict]) -> Optional[dict]:
    if not isinstance(item, dict):
        return item
    out = dict(item)
    out["api_key"] = "***" if out.get("api_key") else ""
    if isinstance(out.get("config_payload"), dict):
        out["config_payload"] = filter_sensitive_info(out["config_payload"])
    return out


def _contains_masked_marker(val: object) -> bool:
    if val == "***":
        return True
    if isinstance(val, dict):
        return any(_contains_masked_marker(v) for v in val.values())
    if isinstance(val, list):
        return any(_contains_masked_marker(v) for v in val)
    return False


@router.get(
    "/ai/providers",
    response_model=ApiResponse[ProviderListResponse],
    summary="查看模型提供商库",
    description="分页查询系统中已注册的本地与云端模型服务商列表（敏感密钥字段自动掩码脱敏）。",
)
async def list_providers(
    agent_repo: AgentRepoDep,
    page: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=20, ge=1, le=200, description="每页条数"),
    model_type_id: Optional[str] = Query(
        default=None,
        description="按模型类型字典 UUID 筛选 (sys_dictionaries.id)",
    ),
    active_only: bool = Query(
        default=False,
        description="是否仅返回启用项 (默认 False 返回全量以供管理端维护)",
    ),
    search: Optional[str] = Query(
        default=None, description="按服务商名称/模型名/品牌搜索"
    ),
):
    try:
        call_kwargs = {
            "active_only": active_only,
            "search": search,
            "page": page,
            "size": size,
        }
        if model_type_id is not None:
            call_kwargs["model_type_id"] = model_type_id
        total, items = await agent_repo.list_model_providers(**call_kwargs)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    masked_items = [_mask_provider_item(it) for it in items]
    return ApiResponse.ok(
        data={"items": masked_items, "total": total, "page": page, "size": size}
    )


@router.post(
    "/ai/providers/test",
    response_model=ApiResponse[ProviderTestResponse],
    summary="测试模型服务商连接",
    description="在不修改数据库的前提下，对云端或本地模型配置执行连通性与鉴权探活验证。",
)
async def test_provider_connection(
    payload: ProviderTestRequest,
    agent_repo: AgentRepoDep,
):
    try:
        result = await agent_repo.test_model_provider_connection(
            provider_id=payload.provider_id,
            is_local=payload.is_local,
            name=payload.name,
            model_type_id=payload.model_type_id,
            provider_brand_id=payload.provider_brand_id,
            api_protocol_id=payload.api_protocol_id,
            model_name=payload.model_name,
            api_url=payload.api_url,
            api_key=payload.api_key,
            config_payload=payload.config_payload,
        )
        return ApiResponse.ok(data=result)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.warning(f"模型服务商连接测试未通过: {e}")
        raise HTTPException(status_code=400, detail=f"连接测试未通过: {e}")


@router.post(
    "/ai/providers",
    response_model=ApiResponse[ProviderSingleResponse],
    summary="新建模型服务商",
    description="注册新的云端或本地 AI 模型实例。",
)
async def create_provider(
    payload: ProviderCreateRequest,
    agent_repo: AgentRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        provider = await agent_repo.create_model_provider(
            name=payload.name,
            model_type_id=payload.model_type_id,
            provider_brand_id=payload.provider_brand_id,
            api_protocol_id=payload.api_protocol_id,
            model_name=payload.model_name,
            is_local=payload.is_local,
            api_url=payload.api_url,
            api_key=payload.api_key,
            config_payload=payload.config_payload,
            is_active=payload.is_active,
            operator_id=current_user.id,
        )
        return ApiResponse.ok(data={"provider": _mask_provider_item(provider)})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"新建模型提供商失败: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail="新建模型提供商失败，请检查配置参数")


@router.put(
    "/ai/providers/{provider_id}",
    response_model=ApiResponse[ProviderSingleResponse],
    summary="更新模型服务商",
    description="修改模型服务商的名称、部署模式、厂商、模型标识、配置参数或启停状态（未改动的 '***' 掩码密钥自动保留数据库原值）。",
)
async def update_provider(
    provider_id: str,
    payload: ProviderUpdateRequest,
    agent_repo: AgentRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        clean_api_key: Optional[str] = None
        if payload.api_key is not None and payload.api_key.strip() not in ("", "***"):
            clean_api_key = payload.api_key.strip()

        updated = await agent_repo.update_model_provider(
            provider_id=provider_id,
            name=payload.name,
            model_type_id=payload.model_type_id,
            provider_brand_id=payload.provider_brand_id,
            api_protocol_id=payload.api_protocol_id,
            model_name=payload.model_name,
            is_local=payload.is_local,
            api_url=payload.api_url,
            api_key=clean_api_key,
            config_payload=payload.config_payload,
            is_active=payload.is_active,
            operator_id=current_user.id,
        )
        if not updated:
            raise HTTPException(status_code=404, detail=f"目标服务商不存在: id={provider_id}")
        return ApiResponse.ok(data={"provider": _mask_provider_item(updated)})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新模型提供商失败: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail="更新模型提供商失败，请检查配置参数")


@router.put(
    "/ai/providers/{provider_id}/agents",
    response_model=ApiResponse[ProviderSingleResponse],
    summary="配置模型关联的智能体列表",
    description="反向全量同步指定模型提供商关联的智能体列表 (ai_agent_models)，自动维护各智能体同类别的默认主模型标记。",
)
async def update_provider_agents(
    provider_id: str,
    payload: ProviderAgentsUpdateRequest,
    agent_repo: AgentRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        updated = await agent_repo.update_provider_agents(
            provider_id=provider_id,
            agent_ids=payload.agent_ids,
            operator_id=current_user.id,
        )
        if not updated:
            raise HTTPException(status_code=404, detail=f"目标服务商不存在: id={provider_id}")
        return ApiResponse.ok(data={"provider": _mask_provider_item(updated)})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新模型关联智能体失败: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail="更新模型关联智能体失败")


@router.delete(
    "/ai/providers/{provider_id}",
    response_model=ApiResponse[ProviderDeleteResponse],
    summary="删除模型服务商",
    description="删除指定模型服务商。若有智能体正在引用该提供商，则拒绝删除并提示关联智能体。",
)
async def delete_provider(
    provider_id: str,
    agent_repo: AgentRepoDep,
):
    try:
        ok = await agent_repo.delete_model_provider(provider_id=provider_id)
        if not ok:
            raise HTTPException(status_code=404, detail=f"目标服务商不存在或已被删除: id={provider_id}")
        return ApiResponse.ok(data={"provider_id": provider_id})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"删除模型提供商失败: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail="删除模型提供商失败")


def _mask_mcp_tool_item(item: Optional[dict]) -> Optional[dict]:
    if not isinstance(item, dict):
        return item
    out = dict(item)
    out["auth_token"] = "***" if out.get("auth_token") else ""
    if isinstance(out.get("config_payload"), dict):
        out["config_payload"] = filter_sensitive_info(out["config_payload"])
    return out


@router.get(
    "/ai/mcp-tools",
    response_model=ApiResponse[McpToolListResponse],
    summary="查看 MCP 工具库",
    description="分页查询系统中已注册的 MCP 外部工具实例列表（敏感鉴权字段自动脱敏掩码）。",
)
async def list_mcp_tools(
    agent_repo: AgentRepoDep,
    page: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=20, ge=1, le=200, description="每页条数"),
    transport: Optional[str] = Query(
        default=None,
        description="按传输协议筛选: streamable-http, sse, stdio",
    ),
    active_only: bool = Query(
        default=False,
        description="是否仅返回启用项",
    ),
    search: Optional[str] = Query(
        default=None, description="按工具名称/端点地址/传输协议搜索"
    ),
):
    try:
        total, items = await agent_repo.list_mcp_tools(
            transport=transport,
            active_only=active_only,
            search=search,
            page=page,
            size=size,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    masked_items = [_mask_mcp_tool_item(it) for it in items]
    return ApiResponse.ok(
        data={"items": masked_items, "total": total, "page": page, "size": size}
    )


@router.post(
    "/ai/mcp-tools/test",
    response_model=ApiResponse[McpToolTestResponse],
    summary="测试 MCP 工具连接",
    description="在不修改数据库的前提下，对 MCP 服务端点执行协议握手并拉取可用工具列表。",
)
async def test_mcp_tool(
    payload: McpToolTestRequest,
    agent_repo: AgentRepoDep,
):
    try:
        result = await agent_repo.test_mcp_tool_connection(
            tool_id=payload.tool_id,
            transport=payload.transport,
            endpoint_url=payload.endpoint_url,
            auth_token=payload.auth_token,
            config_payload=payload.config_payload,
        )
        return ApiResponse.ok(data=result)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.warning(f"MCP 工具连接测试未通过: {e}")
        raise HTTPException(status_code=400, detail=f"MCP 连接测试未通过: {e}")


@router.post(
    "/ai/mcp-tools",
    response_model=ApiResponse[McpToolSingleResponse],
    summary="新建 MCP 工具",
    description="注册新的 MCP 服务端点实例，供多个 AI 智能体按需多对多挂载复用。",
)
async def create_mcp_tool(
    payload: McpToolCreateRequest,
    agent_repo: AgentRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        tool = await agent_repo.create_mcp_tool(
            name=payload.name,
            transport=payload.transport,
            endpoint_url=payload.endpoint_url,
            auth_token=payload.auth_token,
            config_payload=payload.config_payload,
            is_active=payload.is_active,
            operator_id=current_user.id,
        )
        return ApiResponse.ok(data={"tool": _mask_mcp_tool_item(tool)})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"新建 MCP 工具失败: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail="新建 MCP 工具失败，请检查配置参数")


@router.put(
    "/ai/mcp-tools/{tool_id}",
    response_model=ApiResponse[McpToolSingleResponse],
    summary="更新 MCP 工具",
    description="修改 MCP 工具的名称、传输协议、端点地址、鉴权密钥或启停状态（传 '***' 自动保留数据库原密钥）。",
)
async def update_mcp_tool(
    tool_id: str,
    payload: McpToolUpdateRequest,
    agent_repo: AgentRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        updated = await agent_repo.update_mcp_tool(
            tool_id=tool_id,
            name=payload.name,
            transport=payload.transport,
            endpoint_url=payload.endpoint_url,
            auth_token=payload.auth_token,
            config_payload=payload.config_payload,
            is_active=payload.is_active,
            operator_id=current_user.id,
        )
        if not updated:
            raise HTTPException(status_code=404, detail=f"目标 MCP 工具不存在: id={tool_id}")
        return ApiResponse.ok(data={"tool": _mask_mcp_tool_item(updated)})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新 MCP 工具失败: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail="更新 MCP 工具失败，请检查配置参数")


@router.put(
    "/ai/mcp-tools/{tool_id}/agents",
    response_model=ApiResponse[McpToolSingleResponse],
    summary="配置 MCP 工具关联的智能体列表",
    description="反向全量同步指定 MCP 工具关联的智能体列表 (ai_agent_mcp)。",
)
async def update_mcp_tool_agents(
    tool_id: str,
    payload: McpToolAgentsUpdateRequest,
    agent_repo: AgentRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        updated = await agent_repo.update_mcp_tool_agents(
            tool_id=tool_id,
            agent_ids=payload.agent_ids,
            operator_id=current_user.id,
        )
        if not updated:
            raise HTTPException(status_code=404, detail=f"目标 MCP 工具不存在: id={tool_id}")
        return ApiResponse.ok(data={"tool": _mask_mcp_tool_item(updated)})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新 MCP 工具关联智能体失败: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail="更新 MCP 工具关联智能体失败")


@router.delete(
    "/ai/mcp-tools/{tool_id}",
    response_model=ApiResponse[McpToolDeleteResponse],
    summary="删除 MCP 工具",
    description="删除指定 MCP 工具。若有智能体正在引用该工具，则拒绝删除并提示关联智能体。",
)
async def delete_mcp_tool(
    tool_id: str,
    agent_repo: AgentRepoDep,
):
    try:
        ok = await agent_repo.delete_mcp_tool(tool_id=tool_id)
        if not ok:
            raise HTTPException(status_code=404, detail=f"目标 MCP 工具不存在或已被删除: id={tool_id}")
        return ApiResponse.ok(data={"tool_id": tool_id})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"删除 MCP 工具失败: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail="删除 MCP 工具失败")


# ==============================================================================
# 3. 系统动态配置治理 (/adm/settings)
# ==============================================================================
@router.get(
    "/settings",
    response_model=ApiResponse[SettingListResponse],
    summary="查看系统配置列表",
    description="分页查询 sys_settings 表中的全局动态配置字典（敏感密钥与密码字段自动脱敏掩码）。",
)
async def list_system_settings(
    settings_repo: SettingsRepoDep,
    page: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=20, ge=1, le=200, description="每页条数"),
    search: Optional[str] = Query(default=None, description="按配置键或说明模糊搜索"),
):
    total, items = await settings_repo.list_settings(page=page, size=size, search=search)
    masked_items = [mask_setting_item(it) for it in items]
    return ApiResponse.ok(
        data={"items": masked_items, "total": total, "page": page, "size": size}
    )


@router.post(
    "/settings",
    response_model=ApiResponse[SettingSingleResponse],
    summary="新增系统配置项",
    description="向 sys_settings 表中新增一条动态配置项。",
)
async def create_system_setting(
    payload: SettingCreateRequest,
    settings_repo: SettingsRepoDep,
    current_user: AuthorizedUserDep,
):
    clean_key = payload.key.strip()
    if not clean_key:
        raise HTTPException(status_code=400, detail="配置键 (key) 不能为空")
    existing = await settings_repo.get_setting(clean_key, active_only=False)
    if existing is not None:
        raise HTTPException(status_code=400, detail=f"配置键 [{clean_key}] 已存在")
    op_id = current_user.id
    created = await settings_repo.upsert_setting(
        key=clean_key,
        value=payload.value,
        description=payload.description,
        is_active=payload.is_active,
        operator_id=op_id,
    )
    return ApiResponse.ok(data={"setting": mask_setting_item(created)})


@router.put(
    "/settings/{key}",
    response_model=ApiResponse[SettingSingleResponse],
    summary="更新系统配置项",
    description="修改 sys_settings 表中的指定动态配置项（核心键禁止重命名，未改动的 '***' 掩码自动回填原值）。",
)
async def update_system_setting(
    key: str,
    payload: SettingUpdateRequest,
    request: Request,
    settings_repo: SettingsRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        clean_old = key.strip()
        new_key = payload.new_key.strip() if payload.new_key else clean_old
        if clean_old in PROTECTED_SYSTEM_SETTING_KEYS and new_key != clean_old:
            raise HTTPException(
                status_code=400,
                detail=f"系统核心配置项 [{clean_old}] 禁止重命名配置键",
            )

        merged_val = payload.value
        if _contains_masked_marker(merged_val):
            existing_val = await settings_repo.get_setting(clean_old, active_only=False)
            if existing_val is not None:
                merged_val = restore_masked_secrets(merged_val, existing_val)

        if new_key in ("security.jwt_secret", "security.device_auth_key"):
            if payload.is_active is False:
                raise HTTPException(
                    status_code=400,
                    detail=f"核心安全密钥 [{new_key}] 禁止停用",
                )
            if merged_val is not None:
                clean_secret = str(merged_val).strip()
                if len(clean_secret) < 32 or clean_secret == "voiceai_default_secret_key_2026":
                    raise HTTPException(
                        status_code=400,
                        detail=f"安全密钥 [{new_key}] 长度必须不少于 32 字符且严禁使用默认弱口令",
                    )
                sibling_key = (
                    "security.device_auth_key"
                    if new_key == "security.jwt_secret"
                    else "security.jwt_secret"
                )
                sibling_val = await settings_repo.get_setting(sibling_key, active_only=False)
                if sibling_val is not None and str(sibling_val).strip() == clean_secret:
                    raise HTTPException(
                        status_code=400,
                        detail="security.jwt_secret 与 security.device_auth_key 严禁设置相同的值",
                    )
                merged_val = clean_secret

        op_id = current_user.id
        updated = await settings_repo.update_setting_with_key(
            old_key=clean_old,
            new_key=new_key,
            value=merged_val,
            description=payload.description,
            is_active=payload.is_active,
            operator_id=op_id,
        )

        # 若未通过环境变量强制锁定，则将更新后的双域密钥实时同步至进程内存容器 (SEC-03)
        container = getattr(getattr(request.app, "state", None), "container", None)
        if container is not None and merged_val is not None:
            if new_key == "security.jwt_secret" and not os.getenv("VOICEAI_JWT_SECRET", "").strip():
                container.settings.server.jwt_secret = str(merged_val).strip()
                container.runtime_config.setdefault("server", {})["jwt_secret"] = str(merged_val).strip()
            elif new_key == "security.device_auth_key" and not os.getenv("VOICEAI_DEVICE_AUTH_KEY", "").strip():
                container.settings.server.device_auth_key = str(merged_val).strip()
                container.runtime_config.setdefault("server", {})["device_auth_key"] = str(merged_val).strip()

        return ApiResponse.ok(data={"setting": mask_setting_item(updated)})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete(
    "/settings/{key}",
    response_model=ApiResponse[SettingDeleteResponse],
    summary="删除系统配置项",
    description="从 sys_settings 表中删除指定动态配置项（系统核心配置键禁止物理删除）。",
)
async def delete_system_setting(
    key: str,
    settings_repo: SettingsRepoDep,
):
    clean_key = key.strip()
    if clean_key in PROTECTED_SYSTEM_SETTING_KEYS:
        raise HTTPException(
            status_code=400,
            detail=f"系统核心配置项 [{clean_key}] 禁止物理删除，如需停用请修改 is_active 状态",
        )
    deleted = await settings_repo.delete_setting(clean_key)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"未找到配置项: {clean_key}")
    return ApiResponse.ok(data={"deleted_key": clean_key})


# ==============================================================================
# 4. Casbin RBAC 角色与权限治理 (/adm/endpoints, /adm/roles, /adm/users)
# ==============================================================================
@router.get(
    "/endpoints",
    response_model=ApiResponse[EndpointListResponse],
    summary="查询受控接口清单",
    description="分页查询全系统已扫描注册的受控 API 端点元数据列表，供权限分配时勾选。",
)
async def list_endpoints(
    admin_service: AdminServiceDep,
    page: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=200, ge=1, le=500, description="每页条数"),
):
    data = await admin_service.list_api_endpoints(page=page, size=size)
    return ApiResponse.ok(data=data)


@router.get(
    "/roles",
    response_model=ApiResponse[RoleListResponse],
    summary="分页查询角色列表",
    description="分页查询系统中已配置的角色及其绑定的 API 权限端点明细。",
)
async def list_roles(
    admin_service: AdminServiceDep,
    page: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=20, ge=1, le=100, description="每页条数"),
    search: Optional[str] = Query(default=None, description="搜索角色编码、名称或描述"),
):
    data = await admin_service.list_roles(page=page, size=size, search=search)
    return ApiResponse.ok(data=data)


@router.get(
    "/roles/names",
    response_model=ApiResponse[RoleNamesResponse],
    summary="获取角色名称列表",
    description="获取当前系统中全部可用角色的纯名称集合，供下拉选择框使用。",
)
async def list_role_names(admin_service: AdminServiceDep):
    names = await admin_service.get_role_names()
    return ApiResponse.ok(data={"roles": names})


@router.post(
    "/roles",
    response_model=ApiResponse[RoleCreateResponse],
    summary="创建角色并授权",
    description="新建自定义权限角色，并为其绑定指定的受控 API 端点权限策略。",
)
async def create_role(
    payload: RoleCreateRequest,
    admin_service: AdminServiceDep,
    current_user: AuthorizedUserDep,
):
    try:
        op_id = current_user.id
        await admin_service.create_role(
            role_code=payload.role_code,
            role_name=payload.role_name,
            description=payload.description,
            endpoint_ids=payload.endpoint_ids,
            operator_id=op_id,
        )
        return ApiResponse.ok(
            data={
                "role_code": payload.role_code,
                "role_name": payload.role_name,
            }
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put(
    "/roles/{role_code}",
    response_model=ApiResponse[RoleUpdateResponse],
    summary="修改角色权限配置",
    description="全量更新指定角色的 API 权限端点列表及元数据，即时同步生效至 Casbin Enforcer。",
)
async def update_role(
    role_code: str,
    payload: RoleUpdateRequest,
    admin_service: AdminServiceDep,
    current_user: AuthorizedUserDep,
):
    try:
        op_id = current_user.id
        await admin_service.update_role(
            role_code=role_code,
            role_name=payload.role_name,
            description=payload.description,
            endpoint_ids=payload.endpoint_ids,
            operator_id=op_id,
        )
        return ApiResponse.ok(data={"role_code": role_code})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete(
    "/roles/{role_code}",
    response_model=ApiResponse[RoleDeleteResponse],
    summary="删除权限角色",
    description="删除指定角色及其名下全部权限策略规则 (p) 与用户角色绑定关系 (g)。系统内置角色禁止删除。【高风险】",
)
async def delete_role(role_code: str, admin_service: AdminServiceDep):
    try:
        await admin_service.delete_role(role_code=role_code)
        return ApiResponse.ok(data={"deleted_role": role_code})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get(
    "/roles/{role_code}/users",
    response_model=ApiResponse[RoleUsersResponse],
    summary="查询角色关联用户穿梭框数据",
    description="获取当前角色已关联的用户 ID 列表与全部可分配用户明细，供角色关联用户穿梭框使用。",
)
async def list_role_users(role_code: str, admin_service: AdminServiceDep):
    try:
        data = await admin_service.list_role_users(role_code=role_code)
        return ApiResponse.ok(data=data)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put(
    "/roles/{role_code}/users",
    response_model=ApiResponse[RoleUsersUpdateResponse],
    summary="批量保存角色关联用户列表",
    description="全量更新指定角色的关联用户集合（支持添加与移除，保存时一次性同步 Casbin g 规则）。",
)
async def update_role_users(
    role_code: str,
    payload: RoleUsersUpdateRequest,
    admin_service: AdminServiceDep,
    current_user: AuthorizedUserDep,
):
    try:
        data = await admin_service.update_role_users(
            role_code=role_code,
            user_ids=payload.user_ids,
            operator_id=current_user.id,
        )
        return ApiResponse.ok(data=data)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get(
    "/users",
    response_model=ApiResponse[AdminUserListResponse],
    summary="查询用户列表与角色矩阵",
    description="分页查询系统用户列表，附带每个用户关联的 Casbin 角色与状态。",
)
async def list_admin_users(
    admin_service: AdminServiceDep,
    page: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=20, ge=1, le=100, description="每页条数"),
    search: Optional[str] = Query(default=None, description="按邮箱搜索"),
    status: Optional[str] = Query(default=None, description="按账号状态筛选 (active/disabled)"),
):
    call_kwargs = {"page": page, "size": size, "search": search}
    if status is not None:
        call_kwargs["status"] = status
    result = await admin_service.list_users(**call_kwargs)
    return ApiResponse.ok(data=result)


@router.post(
    "/users",
    response_model=ApiResponse[AdminUserSingleResponse],
    summary="创建用户并分配角色",
    description="创建新用户账号，设置密码及初始角色与状态。",
)
async def create_admin_user(
    payload: AdminUserCreateRequest,
    admin_service: AdminServiceDep,
    current_user: AuthorizedUserDep,
):
    try:
        op_id = current_user.id
        user = await admin_service.create_user(
            email=payload.email,
            password=payload.password,
            roles=payload.roles,
            status=payload.status,
            operator_id=op_id,
        )
        return ApiResponse.ok(data={"user": user})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put(
    "/users/{user_id}",
    response_model=ApiResponse[AdminUserSingleResponse],
    summary="修改用户信息与角色",
    description="修改指定用户的状态、赋予的角色列表或重置密码。",
)
async def update_admin_user(
    user_id: str,
    payload: AdminUserUpdateRequest,
    admin_service: AdminServiceDep,
    current_user: AuthorizedUserDep,
):
    try:
        op_id = current_user.id
        user = await admin_service.update_user(
            user_id=user_id,
            status=payload.status,
            roles=payload.roles,
            password=payload.password,
            operator_id=op_id,
        )
        return ApiResponse.ok(data={"user": user})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ==============================================================================
# 5. 通用极简数据字典治理 (/adm/dict/items)
# ==============================================================================
@router.get(
    "/dict/items",
    response_model=ApiResponse[DictItemListResponse],
    summary="查询通用数据字典项",
    description="分页查询指定分类编码的字典项列表，按 item_code 字典序升序排列。",
)
async def list_dict_items(
    settings_repo: SettingsRepoDep,
    page: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=20, ge=1, le=200, description="每页条数"),
    type: Optional[str] = Query(
        default=None,
        description="字典分类编码 (如: ai_provider_brand, ai_model_slot)；为空则返回全部",
    ),
    active_only: bool = Query(default=True, description="是否仅返回启用项"),
    search: Optional[str] = Query(default=None, description="按分类编码或字典项标识模糊搜索"),
):
    total, items = await settings_repo.list_dict_items(
        dict_type=type,
        active_only=active_only,
        search=search,
        page=page,
        size=size,
    )
    return ApiResponse.ok(
        data={"items": items, "total": total, "page": page, "size": size}
    )


@router.post(
    "/dict/items",
    response_model=ApiResponse[DictItemSingleResponse],
    summary="新建数据字典项",
    description="向指定分类添加新的下拉枚举项，支持即时扩充。",
)
async def create_dict_item(
    payload: DictItemCreateRequest,
    settings_repo: SettingsRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        op_id = current_user.id
        item = await settings_repo.create_dict_item(
            dict_type=payload.dict_type,
            item_code=payload.item_code,
            is_active=payload.is_active,
            operator_id=op_id,
        )
        return ApiResponse.ok(data={"item": item})
    except Exception as e:
        logger.error(f"新建字典项失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=400,
            detail=f"新建字典项失败: {str(e)}",
        )


@router.put(
    "/dict/items/{item_id}",
    response_model=ApiResponse[DictItemSingleResponse],
    summary="更新数据字典项",
    description="更新字典项的标识名称或启停状态。",
)
async def update_dict_item(
    item_id: str,
    payload: DictItemUpdateRequest,
    settings_repo: SettingsRepoDep,
    current_user: AuthorizedUserDep,
):
    try:
        op_id = current_user.id
        updated = await settings_repo.update_dict_item(
            item_id=item_id,
            item_code=payload.item_code,
            is_active=payload.is_active,
            operator_id=op_id,
        )
        if not updated:
            raise HTTPException(
                status_code=404,
                detail=f"目标字典项不存在: id={item_id}",
            )
        return ApiResponse.ok(data={"item": updated})
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新字典项失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=400,
            detail=f"更新字典项失败: {str(e)}",
        )


@router.delete(
    "/dict/items/{item_id}",
    response_model=ApiResponse[DictItemDeleteResponse],
    summary="删除数据字典项",
    description="删除指定的字典项；若已被模型服务商引用则拒绝删除。",
)
async def delete_dict_item(
    item_id: str,
    settings_repo: SettingsRepoDep,
):
    try:
        ok = await settings_repo.delete_dict_item(item_id=item_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(
            status_code=404,
            detail=f"目标字典项不存在或已被删除: id={item_id}",
        )
    return ApiResponse.ok(data={"item_id": item_id})
