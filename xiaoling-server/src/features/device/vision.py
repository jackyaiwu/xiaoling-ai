from __future__ import annotations

"""
设备端摄像头拍照视觉分析子模块 (Feature: Device - Vision)
端点: /dev/vision
基于设备硬件 MAC / HMAC Token 鉴权，通过统一 ProviderFactory + 主备自动 Failover 调用 VLM 模型。
"""

import base64
from collections import deque
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse

from config.logger import get_logger
from core.ai.agents.repository import AgentRepository
from core.ai.providers.factory import create_vlm_provider
from core.ai.providers.failover import run_async_with_failover
from core.ai.tools.register import Action
from core.dependencies import ContainerDep, RuntimeConfigDep, SettingsDep
from core.utils.util import get_vision_url, is_valid_image_file
from features.device.auth import verify_vision_token
from features.device.repository import DeviceRepository, resolve_active_agent_for_device

logger = get_logger(__name__)
MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_QUESTION_CHARS = 500
VISION_RATE_LIMIT_PER_MIN = 15
_vision_rate_buckets: Dict[str, deque] = {}
vision_router = APIRouter()


def _check_vision_rate_limit(device_id: str) -> bool:
    now = time.monotonic()
    q = _vision_rate_buckets.get(device_id)
    if q is None:
        if len(_vision_rate_buckets) >= 5000:
            _vision_rate_buckets.pop(next(iter(_vision_rate_buckets)), None)
        q = deque()
        _vision_rate_buckets[device_id] = q
    while q and (now - q[0]) > 60.0:
        q.popleft()
    if len(q) >= VISION_RATE_LIMIT_PER_MIN:
        return False
    q.append(now)
    return True


@vision_router.get(
    "/vision",
    response_class=PlainTextResponse,
    summary="视觉服务探活",
    description="多模态视觉理解服务运行状态探测。",
)
async def vision_get(settings: SettingsDep):
    try:
        vision_explain = get_vision_url(settings)
        if vision_explain and vision_explain != "null":
            message = f"Vision 接口运行正常，视觉解释接口地址是：{vision_explain}"
        else:
            message = "Vision 接口运行不正常，请检查配置文件中的【endpoints.vision_url】设置"
        return PlainTextResponse(message)
    except Exception as e:
        logger.error(f"Vision GET请求异常: {e}")
        return JSONResponse(
            {"success": False, "message": "服务器内部错误"}, status_code=500
        )


@vision_router.post(
    "/vision",
    summary="多模态图片解释",
    description="接收摄像头拍摄的图片 (file) 与提问 (question)，基于设备关联 Agent 的 VLM 模型列表进行多模态分析（支持主备自动切换）。",
)
async def vision_post(
    request: Request,
    settings: SettingsDep,
    runtime_config: RuntimeConfigDep,
    container: ContainerDep,
    question: Optional[str] = Form(default=None, description="针对拍摄画面的提问文本"),
    file: Optional[UploadFile] = File(default=None, description="摄像头抓拍的图像文件"),
):
    try:
        is_valid, token_device_id = verify_vision_token(settings, request.headers)
        if not is_valid:
            return JSONResponse(
                {"success": False, "message": "无效的认证token或token已过期"},
                status_code=401,
            )

        device_id = request.headers.get("device-id", "")
        if device_id != token_device_id:
            return JSONResponse(
                {"success": False, "message": "设备ID与token不匹配"},
                status_code=400,
            )

        if not _check_vision_rate_limit(device_id):
            return JSONResponse(
                {"success": False, "message": "视觉请求过于频繁，请稍后再试"},
                status_code=429,
            )

        cl_header = request.headers.get("content-length")
        if cl_header:
            try:
                if int(cl_header) > MAX_FILE_SIZE + 65536:
                    return JSONResponse(
                        {
                            "success": False,
                            "message": f"图片大小超过限制，最大允许{MAX_FILE_SIZE // (1024 * 1024)}MB",
                        },
                        status_code=413,
                    )
            except ValueError:
                return JSONResponse(
                    {"success": False, "message": "非法的 Content-Length 请求头"},
                    status_code=400,
                )

        clean_question = (question.strip() if question else "")[:MAX_QUESTION_CHARS]
        if not clean_question:
            return JSONResponse(
                {"success": False, "message": "缺少问题字段 (question)"},
                status_code=400,
            )

        if file is None:
            return JSONResponse(
                {"success": False, "message": "缺少图片文件 (file) 或图片数据为空"},
                status_code=400,
            )

        buf = bytearray()
        while True:
            chunk = await file.read(65536)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > MAX_FILE_SIZE:
                return JSONResponse(
                    {
                        "success": False,
                        "message": f"图片大小超过限制，最大允许{MAX_FILE_SIZE // (1024 * 1024)}MB",
                    },
                    status_code=413,
                )

        image_data = bytes(buf)
        if not image_data:
            return JSONResponse(
                {"success": False, "message": "缺少图片文件 (file) 或图片数据为空"},
                status_code=400,
            )
        if not is_valid_image_file(image_data):
            return JSONResponse(
                {
                    "success": False,
                    "message": "不支持的文件格式，请上传有效的图片文件（支持JPEG、PNG、GIF、BMP、TIFF、WEBP格式）",
                },
                status_code=400,
            )

        image_base64 = base64.b64encode(image_data).decode("utf-8")

        vlm_candidates: List[Dict[str, Any]] = []
        if getattr(container, "db_pool", None) is not None:
            try:
                dev_repo = DeviceRepository(container.db_pool)
                agent_repo = AgentRepository(container.db_pool)
                agent_data = await resolve_active_agent_for_device(
                    device_id, dev_repo, agent_repo
                )
                if agent_data:
                    cands = (agent_data.get("model_candidates") or {}).get("vlm") or []
                    vlm_candidates = list(cands)
            except Exception as db_err:
                logger.debug(f"从数据库读取设备关联 VLM 候选配置跳过: {db_err}")

        if not vlm_candidates:
            rt_cands = (runtime_config.get("model_candidates") or {}).get("vlm")
            if rt_cands:
                vlm_candidates = list(rt_cands)
            elif runtime_config.get("vlm"):
                vlm_candidates = [runtime_config["vlm"]]

        if not vlm_candidates:
            return JSONResponse(
                {"success": False, "message": "当前设备关联的智能体未配置可用的 VLM 视觉模型"},
                status_code=503,
            )

        result = await run_async_with_failover(
            vlm_candidates,
            lambda spec: create_vlm_provider(spec, system_config=runtime_config),
            lambda prov, _: prov.analyze_image(clean_question, image_base64),
            task_name="DeviceVision",
            close_after_call=True,
        )

        return JSONResponse(
            {
                "success": True,
                "action": Action.RESPONSE.name,
                "response": result,
            }
        )
    except Exception as e:
        logger.error(f"Vision POST请求异常: {e}", exc_info=True)
        return JSONResponse(
            {"success": False, "message": "处理视觉请求时发生服务器内部错误"},
            status_code=500,
        )
