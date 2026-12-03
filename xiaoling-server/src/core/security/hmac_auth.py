import base64
import hashlib
import hmac
import time

MAX_CLOCK_SKEW_SECONDS = 300


def _validate_identity_field(val: str, field_name: str) -> str:
    """校验签名身份字段非空、长度合规且不含分隔符与控制字符，杜绝 '|' 拼接碰撞 (SEC-09)"""
    if not isinstance(val, str):
        raise ValueError(f"{field_name} must be a string")
    cleaned = val.strip()
    if not cleaned or len(cleaned) > 128:
        raise ValueError(f"invalid {field_name} length")
    if "|" in cleaned or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in cleaned):
        raise ValueError(f"{field_name} contains forbidden characters")
    return cleaned


class AuthenticationError(Exception):
    """设备 HMAC 认证异常"""

    pass


class AuthManager:
    """
    设备端统一授权认证管理器（HMAC-SHA256 签名）
    支持 WebSocket / MQTT 三元组 token 与 Vision / MCP 设备 token。
    """

    def __init__(self, secret_key: str, expire_seconds: int = 60 * 60 * 24 * 30):
        if not expire_seconds or expire_seconds < 0:
            self.expire_seconds = 60 * 60 * 24 * 30
        else:
            self.expire_seconds = expire_seconds
        self.secret_key = secret_key

    def _sign(self, content: str) -> str:
        sig = hmac.new(
            self.secret_key.encode("utf-8"), content.encode("utf-8"), hashlib.sha256
        ).digest()
        return base64.urlsafe_b64encode(sig).decode("utf-8").rstrip("=")

    def generate_token(self, client_id: str, username: str) -> str:
        safe_cid = _validate_identity_field(client_id, "client_id")
        safe_user = _validate_identity_field(username, "username")
        ts = int(time.time())
        content = f"{len(safe_cid)}:{safe_cid}|{len(safe_user)}:{safe_user}|{ts}"
        signature = self._sign(content)
        return f"{signature}.{ts}"

    def verify_token(self, token: str, client_id: str, username: str) -> bool:
        try:
            if not token or not client_id or not username:
                return False
            safe_cid = _validate_identity_field(str(client_id), "client_id")
            safe_user = _validate_identity_field(str(username), "username")
            parts = token.split(".")
            if len(parts) != 2:
                return False
            sig_part, ts_str = parts
            if not ts_str.isdigit():
                return False
            ts = int(ts_str)
            now = int(time.time())
            if ts > now + MAX_CLOCK_SKEW_SECONDS:
                return False
            if now - ts > self.expire_seconds:
                return False

            expected_sig = self._sign(
                f"{len(safe_cid)}:{safe_cid}|{len(safe_user)}:{safe_user}|{ts}"
            )
            return hmac.compare_digest(sig_part, expected_sig)
        except Exception:
            return False

    def generate_device_token(self, device_id: str) -> str:
        safe_dev = _validate_identity_field(device_id, "device_id")
        ts = int(time.time())
        content = f"{len(safe_dev)}:{safe_dev}|{ts}"
        signature = self._sign(content)
        encoded_device = (
            base64.urlsafe_b64encode(safe_dev.encode("utf-8")).decode("utf-8").rstrip("=")
        )
        return f"{signature}.{ts}.{encoded_device}"

    def verify_device_token(self, token: str) -> tuple[bool, str | None]:
        try:
            if not token:
                return False, None
            parts = token.split(".")
            if len(parts) != 3:
                return False, None
            sig_part, ts_str, encoded_device = parts
            if not ts_str.isdigit():
                return False, None
            ts = int(ts_str)
            now = int(time.time())
            if ts > now + MAX_CLOCK_SKEW_SECONDS:
                return False, None
            if now - ts > self.expire_seconds:
                return False, None

            pad_len = 4 - (len(encoded_device) % 4)
            if pad_len < 4:
                encoded_device += "=" * pad_len
            device_id = base64.urlsafe_b64decode(encoded_device.encode("utf-8")).decode("utf-8")
            safe_dev = _validate_identity_field(device_id, "device_id")

            expected_sig = self._sign(f"{len(safe_dev)}:{safe_dev}|{ts}")
            if not hmac.compare_digest(sig_part, expected_sig):
                return False, None

            return True, safe_dev
        except Exception:
            return False, None
