from __future__ import annotations

import asyncio
import json
import os
import re
import smtplib
import ssl
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import Any, Dict, Optional, Tuple

from config.logger import get_logger
from core.settings.repository import SettingsRepository

logger = get_logger(__name__)

_STRICT_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def _strip_crlf(val: str) -> str:
    return (val or "").replace("\r", "").replace("\n", "").replace("\x00", "").strip()


def _send_mail_sync(
    smtp_config: Dict[str, Any],
    recipient_email: str,
    subject: str,
    html_content: str,
    plain_text: Optional[str] = None,
    timeout: float = 15.0,
) -> None:
    """同步发信底层实现（由 asyncio.to_thread 在工作线程调度，绝不阻塞事件循环）"""
    smtp_server = smtp_config["smtp_server"]
    smtp_port = smtp_config["smtp_port"]
    account = smtp_config["account"]
    password = smtp_config["password"]
    sender_name = smtp_config["sender_name"]
    is_ssl = smtp_config.get("ssl", True)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = Header(_strip_crlf(subject), "utf-8").encode()
    msg["From"] = formataddr((Header(_strip_crlf(sender_name), "utf-8").encode(), _strip_crlf(account)))
    msg["To"] = _strip_crlf(recipient_email)

    if plain_text:
        msg.attach(MIMEText(plain_text, "plain", "utf-8"))
    msg.attach(MIMEText(html_content, "html", "utf-8"))

    if is_ssl:
        with smtplib.SMTP_SSL(smtp_server, smtp_port, timeout=timeout) as server:
            server.login(account, password)
            server.sendmail(account, [recipient_email], msg.as_string())
    else:
        # 非隐式 SSL 端口强制执行 STARTTLS 升级并校验证书，严禁静默降级明文传输 SMTP 授权码 (SEC-27)
        tls_ctx = ssl.create_default_context()
        with smtplib.SMTP(smtp_server, smtp_port, timeout=timeout) as server:
            server.ehlo()
            server.starttls(context=tls_ctx)
            server.ehlo()
            server.login(account, password)
            server.sendmail(account, [recipient_email], msg.as_string())


class EmailService:
    """通用异步邮件投递服务（支持强类型 MailConfig 与 SettingsRepository 注入）"""

    def __init__(
        self,
        settings_repo: Optional[SettingsRepository] = None,
        settings: Any = None,
    ):
        self.settings_repo = settings_repo
        if settings is None and settings_repo is None:
            try:
                from config.settings import load_typed_config
                settings = load_typed_config()
            except Exception:
                settings = None
        self.settings = settings

    async def get_smtp_config(self) -> Dict[str, Any]:
        mail_cfg = getattr(self.settings, "mail", None)
        if mail_cfg is not None:
            smtp_server = str(mail_cfg.smtp_server or "").strip()
            smtp_port = int(mail_cfg.smtp_port or 465)
            account = str(mail_cfg.account or "").strip()
            sender_name = str(mail_cfg.sender_name or "AI小灵硬件平台").strip()
            ssl_enabled = bool(mail_cfg.ssl)
            password = str(
                os.getenv("VOICEAI_SMTP_PASSWORD")
                or os.getenv("SMTP_PASSWORD")
                or ""
            ).strip()
            if not smtp_server or not smtp_port:
                raise ValueError("未配置 SMTP 邮件服务器地址或端口 (mail.smtp_server / mail.smtp_port)")
            if not password:
                raise ValueError("未配置 SMTP 邮件密码 (必须由 Key Vault 或环境变量 VOICEAI_SMTP_PASSWORD 注入)")
            return {
                "smtp_server": smtp_server,
                "smtp_port": smtp_port,
                "account": account,
                "password": password,
                "sender_name": sender_name,
                "ssl": ssl_enabled,
            }

        # 兼容未注入强类型 settings 的历史/单测模式
        db_cfg = await self.settings_repo.get_setting("smtp.config") if self.settings_repo else {}
        cfg: Dict[str, Any] = {}
        if isinstance(db_cfg, str):
            try:
                cfg = json.loads(db_cfg)
            except Exception:
                cfg = {}
        elif isinstance(db_cfg, dict):
            cfg = db_cfg

        ssl_env = os.getenv("SMTP_SSL")
        ssl_enabled = (
            cfg.get("ssl", True)
            if ssl_env is None
            else ssl_env.lower() in ("true", "1")
        )

        smtp_server = str(cfg.get("smtp_server") or os.getenv("SMTP_SERVER") or "").strip()
        raw_port = cfg.get("smtp_port") or os.getenv("SMTP_PORT")
        smtp_port = int(raw_port) if raw_port else 0
        account = str(cfg.get("account") or os.getenv("SMTP_ACCOUNT") or "").strip()
        password = str(
            cfg.get("password")
            or os.getenv("VOICEAI_SMTP_PASSWORD")
            or os.getenv("SMTP_PASSWORD")
            or ""
        ).strip()
        sender_name = str(cfg.get("sender_name") or os.getenv("SMTP_SENDER_NAME") or "").strip()

        if not smtp_server or not smtp_port:
            raise ValueError(
                "未配置 SMTP 邮件服务器地址或端口 (请在 mail 配置段或环境变量 SMTP_SERVER / SMTP_PORT 中显式配置)"
            )

        return {
            "smtp_server": smtp_server,
            "smtp_port": smtp_port,
            "account": account,
            "password": password,
            "sender_name": sender_name,
            "ssl": ssl_enabled,
        }

    async def send_email(
        self,
        recipient_email: str,
        subject: str,
        html_content: str,
        plain_text: Optional[str] = None,
        timeout: float = 15.0,
    ) -> Tuple[bool, str]:
        raw_recipient = recipient_email or ""
        if any(c in raw_recipient for c in ("\r", "\n", "\x00")):
            err_msg = "安全拦截：收件人邮箱包含非法换行或控制字符"
            logger.warning(f"[EmailService] {err_msg}")
            return False, err_msg

        clean_email = raw_recipient.strip().lower()
        if not clean_email or len(clean_email) > 254 or not _STRICT_EMAIL_RE.match(clean_email):
            err_msg = f"收件人邮箱格式无效: '{clean_email}'"
            logger.warning(f"[EmailService] {err_msg}")
            return False, err_msg
        subject = _strip_crlf(subject)

        try:
            smtp_cfg = await self.get_smtp_config()
            if not smtp_cfg.get("account") or not smtp_cfg.get("password"):
                err_msg = "SMTP 账号凭证未配置，无法发送邮件"
                logger.error(f"[EmailService] {err_msg}")
                return False, err_msg

            logger.info(
                f"[EmailService] 开始异步投递邮件: to={clean_email}, "
                f"server={smtp_cfg['smtp_server']}:{smtp_cfg['smtp_port']}, subject='{subject}'"
            )

            await asyncio.to_thread(
                _send_mail_sync,
                smtp_config=smtp_cfg,
                recipient_email=clean_email,
                subject=subject,
                html_content=html_content,
                plain_text=plain_text,
                timeout=timeout,
            )

            logger.info(f"[EmailService] 邮件投递成功: to={clean_email}, subject='{subject}'")
            return True, "邮件发送成功"
        except smtplib.SMTPAuthenticationError as auth_err:
            err_msg = f"SMTP 认证鉴权失败 (请检查授权码): {auth_err}"
            logger.error(f"[EmailService] {err_msg}")
            return False, err_msg
        except smtplib.SMTPConnectError as conn_err:
            err_msg = f"SMTP 服务器连接失败: {conn_err}"
            logger.error(f"[EmailService] {err_msg}")
            return False, err_msg
        except (smtplib.SMTPException, OSError, asyncio.TimeoutError) as net_err:
            err_msg = f"SMTP 网络交互异常: {net_err}"
            logger.error(f"[EmailService] {err_msg}")
            return False, err_msg
        except Exception as e:
            err_msg = f"邮件投递未知异常: {e}"
            logger.error(f"[EmailService] {err_msg}", exc_info=True)
            return False, err_msg
