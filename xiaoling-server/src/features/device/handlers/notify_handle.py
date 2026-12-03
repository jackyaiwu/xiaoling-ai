from __future__ import annotations

"""
设备主动通知异步合成与 MQTT 下发模块 (Feature: Device - Notification Handler)
"""

import asyncio
import os
import tempfile
from typing import Any, Optional

from config.logger import get_logger
from config.schema import VoiceAIConfig
from config.settings import get_notify_dir
from core.settings.repository import SettingsRepository
from features.device.mqtt import publish_mqtt_notification
from features.device.repository import NotificationRepository

logger = get_logger(__name__)


def _read_header(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read(4)


async def synthesize_notification_opus(
    tts_engine: Any,
    text: str,
    target_opus_path: str,
) -> bool:
    """
    使用 TTS 引擎合成文本，并通过 ffmpeg 转换为标准单声道 16kHz Ogg Opus 音频文件。
    """
    if not tts_engine:
        logger.error("[NOTIFY_TTS] 未配置或未就绪 TTS 引擎，无法合成通知音频")
        return False

    os.makedirs(os.path.dirname(os.path.abspath(target_opus_path)), exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".tmp", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        if asyncio.iscoroutinefunction(getattr(tts_engine, "text_to_speak", None)):
            await tts_engine.text_to_speak(text, tmp_path)
        elif hasattr(tts_engine, "text_to_speak"):
            await asyncio.to_thread(tts_engine.text_to_speak, text, tmp_path)
        else:
            logger.error(f"[NOTIFY_TTS] TTS 引擎不支持 text_to_speak 接口: {type(tts_engine)}")
            return False

        if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
            logger.error(f"[NOTIFY_TTS] TTS 生成文件为空: {tmp_path}")
            return False

        header = await asyncio.to_thread(_read_header, tmp_path)
        if (
            header in (b"RIFF", b"OggS")
            or header.startswith(b"ID3")
            or (len(header) >= 2 and header[:2] == b"\xff\xfb")
        ):
            cmd_input = ["-i", tmp_path]
        else:
            cmd_input = ["-f", "s16le", "-ar", "16000", "-ac", "1", "-i", tmp_path]

        cmd = [
            "ffmpeg",
            "-y",
            *cmd_input,
            "-c:a",
            "libopus",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-b:a",
            "32k",
            "-vbr",
            "on",
            target_opus_path,
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            logger.error(
                f"[NOTIFY_TTS] ffmpeg 转换 Opus 失败: {stderr.decode('utf-8', errors='ignore')}"
            )
            return False

        logger.info(
            f"[NOTIFY_TTS] 成功生成通知 Opus 音频: {target_opus_path} ({os.path.getsize(target_opus_path)} bytes)"
        )
        return True
    except Exception as e:
        logger.error(f"[NOTIFY_TTS] 合成通知音频过程异常: {e}", exc_info=True)
        return False
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


async def dispatch_notification_async(
    *,
    settings: VoiceAIConfig,
    settings_repo: SettingsRepository,
    notif_repo: NotificationRepository,
    tts_engine: Any,
    mqtt_broker: Any,
    notification_id: str,
    device_id: str,
    message: str,
    category: Optional[str] = "general",
) -> None:
    """
    后台异步通知投递流程（纯显式依赖，无 app 全局状态耦合）：
    1. 从 sys_settings 读取 notify.domain（未配置立即 Fail-Fast 并标记 failed）
    2. 调用 TTS 合成 Opus 音频并落盘至静态资源目录
    3. 拼接公开 URL 并通过内嵌 MQTT Broker 下发 notify 指令
    4. 更新数据库状态为 sent / failed
    """
    logger.info(
        f"[DISPATCH_NOTIFY] 开始后台处理通知 #{notification_id} -> {device_id} (category={category}): '{message}'"
    )

    try:
        db_domain = (
            await settings_repo.get_setting("notify.domain")
            if settings_repo is not None
            else None
        )
        domain = str(
            db_domain
            or getattr(getattr(settings, "endpoints", None), "notify_base_url", "")
            or ""
        ).strip().rstrip("/")
        if not domain:
            err_msg = "未配置主动通知对外音频域名 (endpoints.notify_base_url / notify.domain)，请在配置文件中配置"
            logger.error(f"[DISPATCH_NOTIFY] 通知 #{notification_id} 投递失败：{err_msg}")
            await notif_repo.mark_failed(notification_id)
            raise RuntimeError(err_msg)

        audio_dir = get_notify_dir(settings)
        audio_file = f"notify_{notification_id}.opus"
        target_opus_path = os.path.join(audio_dir, audio_file)

        synth_ok = await synthesize_notification_opus(tts_engine, message, target_opus_path)
        if not synth_ok:
            logger.error(f"[DISPATCH_NOTIFY] 通知 #{notification_id} 音频合成失败，标记为 failed")
            await notif_repo.mark_failed(notification_id)
            return

        if not mqtt_broker:
            logger.error(f"[DISPATCH_NOTIFY] 通知 #{notification_id} 投递失败：未启动嵌入式 MQTT Broker")
            await notif_repo.mark_failed(notification_id)
            return

        audio_url = f"{domain}/{audio_file}"
        sent_ok = await publish_mqtt_notification(
            broker=mqtt_broker,
            device_id=device_id,
            audio_url=audio_url,
            message=message,
        )

        if sent_ok:
            await notif_repo.mark_sent(notification_id, audio_file)
            logger.info(f"[DISPATCH_NOTIFY] 通知 #{notification_id} 成功下发至设备 {device_id} (MQTT)")
        else:
            await notif_repo.mark_failed(notification_id)
            logger.error(f"[DISPATCH_NOTIFY] 通知 #{notification_id} 下发 MQTT 失败，已标记为 failed")
    except RuntimeError:
        raise
    except Exception as exc:
        logger.error(
            f"[DISPATCH_NOTIFY] 通知 #{notification_id} 后台处理未预期异常，标记为 failed: {exc}",
            exc_info=True,
        )
        await notif_repo.mark_failed(notification_id)
