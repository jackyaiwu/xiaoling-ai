from __future__ import annotations

"""
硬件设备与数字人终端统一通道路由 (Feature: Device - Router)
统一前缀: /dev
承载 OTA 探测与升级 (/dev/ota)、主动通知 (/dev/notify)、全双工语音流 (/dev/ws) 与视觉理解 (/dev/vision)。
"""

import hmac
import json
import os
from typing import Optional

from fastapi import APIRouter, Body, Header, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from config.logger import get_logger
from core.ai.agents.repository import AgentRepository
from core.ai.chat.repository import ChatRepository
from core.ai.traces.repository import TraceRepository
from core.dependencies import ContainerDep, extract_client_ip
from core.schemas import ApiResponse
from core.security.cors import is_ws_origin_allowed
from core.security.rate_limit import SlidingWindowRateLimiter
from core.settings.dependencies import SettingsRepoDep
from features.device.auth import verify_ws_auth
from features.device.dependencies import DeviceRegistryDep, DeviceServiceDep
from features.device.repository import DeviceRepository
from features.device.vision import vision_router
from features.device.voice.connection import ConnectionHandler
from features.device.voice.ws_adapter import FastAPIWebSocketAdapter

logger = get_logger(__name__)
router = APIRouter(prefix="/dev", tags=["Device / 硬件设备与语音通道"])
router.include_router(vision_router)


class ApplicationInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    version: Optional[str] = Field(default="1.0.0", description="当前固件版本号")


class BoardInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: Optional[str] = Field(default=None, description="开发板大类标识 (如 bread-compact-wifi-lcd)")
    name: Optional[str] = Field(default=None, description="开发板精确构建名称 (如 bread-compact-wifi-lcd-240x240)")


class OtaCheckRequest(BaseModel):
    """设备上电探测最小必需模型 (extra='ignore' 无感兼容 ESP32 固件上报的扩展硬件诊断字段)"""

    model_config = ConfigDict(extra="ignore")

    application: Optional[ApplicationInfo] = Field(
        default_factory=ApplicationInfo, description="当前固件应用版本信息"
    )
    board: Optional[BoardInfo] = Field(
        default_factory=BoardInfo, description="开发板型号信息"
    )


class DeviceNotifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="目标设备唯一标识符 (MAC 地址或设备 ID)",
    )
    message: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="需要设备语音播报并显示的内容 (兼做字幕，最长 500 字符)",
    )
    category: Optional[str] = Field(
        default="general",
        max_length=32,
        description="可选业务分类标签，如 general, alarm, reminder, system",
    )


class DeviceNotifyResponse(BaseModel):
    notification_id: str = Field(..., description="通知任务记录 UUID")
    device_id: str = Field(..., description="目标设备唯一标识符")
    category: str = Field(..., description="通知业务分类标签")
    status: str = Field(..., description="投递状态 (pending)")


@router.get(
    "/ota",
    response_class=PlainTextResponse,
    summary="OTA 状态探测",
    description="硬件设备上电前置探测接口，验证 OTA 基础通信链路连通性。",
)
async def ota_get(service: DeviceServiceDep):
    try:
        websocket_url = await service.probe_ota_endpoint()
        return PlainTextResponse(
            f"OTA接口运行正常，向设备发送的websocket地址是：{websocket_url}"
        )
    except RuntimeError as e:
        logger.error(str(e))
        return PlainTextResponse("OTA接口异常: 未配置 websocket.endpoint", status_code=500)
    except Exception as e:
        logger.error(f"OTA GET请求异常: {e}")
        return PlainTextResponse("OTA接口异常", status_code=500)


MAX_OTA_BODY_BYTES = 64 * 1024
_FORBIDDEN_ID_CHARS = set("|/#+\r\n\t\x00")


def _validate_device_header_value(raw_val: Optional[str]) -> Optional[str]:
    if not raw_val:
        return None
    cleaned = str(raw_val).strip()
    if not cleaned or len(cleaned) > 64:
        return None
    if any(ch in _FORBIDDEN_ID_CHARS or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in cleaned):
        return None
    return cleaned


@router.post(
    "/ota",
    summary="OTA 设备注册与配置下发",
    description="处理设备开机上电注册，下发 WebSocket 网关、MQTT 主题及固件升级版本校验。",
)
async def ota_post(
    request: Request,
    service: DeviceServiceDep,
    registry: DeviceRegistryDep,
    device_id: Optional[str] = Header(
        default=None,
        alias="Device-Id",
        description="设备唯一标识符 (MAC 地址，如 AA:BB:CC:DD:EE:FF)",
    ),
    client_id: Optional[str] = Header(
        default=None,
        alias="Client-Id",
        description="客户端类型/唯一标识符 (如 xiaoling-esp32)",
    ),
    payload: Optional[OtaCheckRequest] = Body(
        default=None,
        description="设备上电状态与硬件诊断载荷",
    ),
):
    safe_device_id = _validate_device_header_value(device_id)
    safe_client_id = _validate_device_header_value(client_id)
    if not safe_device_id or not safe_client_id:
        return JSONResponse(
            {"success": False, "message": "Missing or invalid device-id / client-id"},
            status_code=400,
        )

    cl_header = request.headers.get("content-length")
    if cl_header:
        try:
            if int(cl_header) > MAX_OTA_BODY_BYTES:
                return JSONResponse(
                    {"success": False, "message": "OTA payload too large"},
                    status_code=413,
                )
        except ValueError:
            return JSONResponse(
                {"success": False, "message": "Invalid Content-Length"},
                status_code=400,
            )

    if payload is None:
        chunks = bytearray()
        async for chunk in request.stream():
            chunks.extend(chunk)
            if len(chunks) > MAX_OTA_BODY_BYTES:
                return JSONResponse(
                    {"success": False, "message": "OTA payload too large"},
                    status_code=413,
                )
        if chunks:
            try:
                payload = OtaCheckRequest.model_validate(
                    json.loads(bytes(chunks).decode("utf-8"))
                )
            except Exception:
                payload = OtaCheckRequest()
        else:
            payload = OtaCheckRequest()

    raw_board_name = _validate_device_header_value(
        payload.board.name if (payload and payload.board) else None
    )
    raw_board_type = _validate_device_header_value(
        payload.board.type if (payload and payload.board) else None
    )
    if raw_board_name == "Unknown":
        raw_board_name = None
    if raw_board_type == "Unknown":
        raw_board_type = None
    device_model = raw_board_name or raw_board_type or "Unknown"
    device_version = (
        payload.application.version
        if (payload.application and payload.application.version)
        else "Unknown"
    )

    try:
        # 前置准入校验：必须先确认设备未被停用且 Client-Id 合法，通过后才签发 WebSocket HMAC Token (SEC-09)
        client_ip = extract_client_ip(
            request.headers,
            request.client.host if request.client else "unknown",
        )
        is_bound, bind_code = await registry.check_or_prepare_device(
            device_id=safe_device_id,
            client_id=safe_client_id,
            client_ip=client_ip,
            board_type=device_model,
        )
        if not is_bound and bind_code == "DEVICE_DISABLED":
            return JSONResponse({"success": False, "message": "设备已被管理员停用"}, status_code=403)
        if not is_bound and bind_code == "INVALID_CLIENT_ID":
            return JSONResponse(
                {"success": False, "message": f"未授权的客户端标识 (Client-Id: {safe_client_id})"},
                status_code=403,
            )

        data = await service.build_ota_config(
            device_id=safe_device_id,
            client_id=safe_client_id,
            device_model=device_model,
            device_version=device_version,
            board_family=raw_board_type,
        )

        if not is_bound and bind_code:
            data["activation"] = {
                "code": bind_code,
                "message": f"请登录控制面板绑定设备\n{bind_code}",
                "challenge": safe_device_id,
                "timeout_ms": 300000,
            }

        return JSONResponse(data)
    except LookupError as e:
        logger.error(f"OTA 配置缺失: {e}")
        return JSONResponse({"success": False, "message": "OTA 服务配置未就绪"}, status_code=500)
    except Exception as e:
        logger.error(f"OTA POST处理异常: {e}")
        return JSONResponse({"success": False, "message": "request error."}, status_code=500)


@router.post(
    "/ota/activate",
    summary="设备快速检查激活状态",
    description="硬件设备与数字人配网绑定阶段周期性轮询此接口。若设备未绑定返回 202，已绑定返回 200。",
)
async def ota_activate(
    request: Request,
    registry: DeviceRegistryDep,
    device_id: Optional[str] = Header(
        default=None,
        alias="Device-Id",
        description="设备唯一标识符 (MAC 地址)",
    ),
    client_id: Optional[str] = Header(
        default=None,
        alias="Client-Id",
        description="客户端标识符",
    ),
):
    safe_device_id = _validate_device_header_value(device_id)
    if not safe_device_id:
        return Response(status_code=202)

    safe_client_id = _validate_device_header_value(client_id) if client_id else None
    client_ip = extract_client_ip(
        request.headers,
        request.client.host if request.client else "unknown",
    )
    is_bound, _ = await registry.check_or_prepare_device(
        device_id=safe_device_id,
        client_id=safe_client_id,
        client_ip=client_ip,
    )
    if not is_bound:
        return Response(status_code=202)

    return JSONResponse(
        {"success": True, "message": "activated", "is_bound": True},
        status_code=200,
    )


_ota_download_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=60.0)


@router.get(
    "/ota/download/{filename}",
    summary="OTA 固件下载",
    description="为硬件设备提供二进制固件安全下载通道。",
)
async def ota_download(filename: str, request: Request, service: DeviceServiceDep):
    client_ip = extract_client_ip(
        request.headers,
        request.client.host if request.client else "unknown",
    )
    if not _ota_download_limiter.allow(client_ip or "unknown"):
        raise HTTPException(status_code=429, detail="固件下载请求过于频繁，请稍后再试")

    try:
        file_real, fname = service.resolve_firmware_file(filename)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid filename")
    except PermissionError:
        raise HTTPException(status_code=403, detail="forbidden")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="file not found")

    return FileResponse(
        path=file_real,
        filename=fname,
        media_type="application/octet-stream",
    )


@router.post(
    "/notify",
    response_model=ApiResponse[DeviceNotifyResponse],
    summary="下发设备主动通知",
    description="供外部业务系统向指定已绑定设备广播主动语音通知并下发 TTS 音频流（需携带 X-Notify-Api-Key 密钥鉴权）。",
)
async def send_device_notification(
    payload: DeviceNotifyRequest,
    service: DeviceServiceDep,
    registry: DeviceRegistryDep,
    container: ContainerDep,
    x_notify_api_key: Optional[str] = Header(
        default=None,
        alias="X-Notify-Api-Key",
        description="外部业务系统主动通知调用密钥",
    ),
):
    expected_key = (os.getenv("VOICEAI_NOTIFY_API_KEY") or "").strip()
    if not expected_key:
        raise HTTPException(
            status_code=503,
            detail="服务端尚未配置主动通知调用密钥 (环境变量 VOICEAI_NOTIFY_API_KEY)",
        )

    # 统一转为 UTF-8 bytes 常量时间比较，彻底避免请求头含非 ASCII 字符引发 TypeError 500 (SEC-06)
    provided_bytes = (x_notify_api_key or "").strip().encode("utf-8")
    expected_bytes = expected_key.encode("utf-8")
    if not provided_bytes or not hmac.compare_digest(provided_bytes, expected_bytes):
        raise HTTPException(
            status_code=401,
            detail="无效或缺失的通知调用密钥 (X-Notify-Api-Key)",
        )

    safe_device_id = _validate_device_header_value(payload.device_id)
    if not safe_device_id:
        raise HTTPException(
            status_code=400,
            detail="非法的目标设备标识 (device_id 禁含通配符或控制字符)",
        )

    clean_msg = payload.message.strip() if payload.message else ""
    if not clean_msg:
        raise HTTPException(status_code=400, detail="Notification message cannot be empty")

    # 仅允许向已绑定且处于启用状态的合法设备投递通知 (SEC-06)
    if registry.require_bind and getattr(container, "db_pool", None) is not None:
        dev_repo = DeviceRepository(container.db_pool)
        dev_record = await dev_repo.get_device(safe_device_id)
        if (
            not dev_record
            or not dev_record.get("is_bound")
            or not dev_record.get("is_active", True)
        ):
            raise HTTPException(
                status_code=403,
                detail=f"目标设备 [{safe_device_id}] 不存在、尚未绑定或已被停用，拒绝下发通知",
            )

    data = await service.submit_notification(
        device_id=safe_device_id,
        message=clean_msg,
        category=(payload.category or "general").strip() or "general",
    )
    return ApiResponse.ok(data=DeviceNotifyResponse(**data))


@router.websocket("/ws")
async def dev_ws_endpoint(
    websocket: WebSocket,
    container: ContainerDep,
):
    """小灵全双工流式语音交互 WebSocket 主入口 (/dev/ws)"""
    origin = websocket.headers.get("origin")
    if not is_ws_origin_allowed(origin):
        logger.warning(f"拦截非受信 Origin 的 /dev/ws 连接尝试: origin={origin!r}")
        await websocket.close(code=1008)
        return

    await websocket.accept()
    adapter = FastAPIWebSocketAdapter(websocket)

    device_id = adapter.headers.get("device-id")
    if not device_id:
        await adapter.send("端口正常，如需测试连接，请携带 device-id 参数")
        await adapter.close()
        return

    is_ok, err_msg = verify_ws_auth(container.settings, adapter.headers)
    if not is_ok:
        logger.warning(f"WebSocket 鉴权失败 ({device_id}): {err_msg}")
        await adapter.send("认证失败")
        await adapter.close()
        return

    handler = ConnectionHandler(
        container.runtime_config,
        container.vad,
        container.asr,
        container.llm,
        device_registry=container.device_registry,
        device_repo=DeviceRepository(container.db_pool),
        agent_repo=AgentRepository(container.db_pool),
        chat_repo=ChatRepository(container.db_pool),
        trace_repo=TraceRepository(container.db_pool),
    )
    container.active_connections.add(handler)
    try:
        await handler.handle_connection(adapter)
    except Exception as e:
        logger.error(f"处理连接时出错: {e}")
    finally:
        container.active_connections.discard(handler)
        await adapter.close()


notify_media_router = APIRouter(prefix="/pbl/notify", tags=["Device / 公开通知音频"])


@notify_media_router.get(
    "/{filename}",
    response_class=FileResponse,
    summary="公开主动通知音频下载 (供硬件拉取)",
    description="供 ESP32 等硬件设备拉取主动通知 TTS 合成音频。",
)
async def download_notify_audio(
    filename: str,
    service: DeviceServiceDep,
):
    try:
        file_real, safe_name, media_type = service.resolve_notify_file(filename)
    except ValueError:
        raise HTTPException(status_code=400, detail="非法的文件名称或不支持的音频格式")
    except PermissionError:
        raise HTTPException(status_code=403, detail="禁止访问指定文件")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="主动通知音频不存在或已清理")

    return FileResponse(
        path=file_real,
        filename=safe_name,
        media_type=media_type,
    )



