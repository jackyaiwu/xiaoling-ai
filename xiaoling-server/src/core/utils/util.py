import re
import os
import json
import copy
import wave
import socket
import asyncio
import subprocess
import numpy as np
import opuslib_next
from io import BytesIO
from pydub import AudioSegment
from typing import Callable, Any
from config.logger import get_logger

logger = get_logger(__name__)


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Connect to Google's DNS servers
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
        return local_ip
    except Exception as e:
        return "127.0.0.1"


def remove_punctuation_and_length(text):
    # 全角符号和半角符号的Unicode范围
    full_width_punctuations = (
        "！＂＃＄％＆＇（）＊＋，－。／：；＜＝＞？＠［＼］＾＿｀｛｜｝～"
    )
    half_width_punctuations = r'!"#$%&\'()*+,-./:;<=>?@[\]^_`{|}~'
    space = " "  # 半角空格
    full_width_space = "　"  # 全角空格

    # 去除全角和半角符号以及空格
    result = "".join(
        [
            char
            for char in text
            if char not in full_width_punctuations
            and char not in half_width_punctuations
            and char not in space
            and char not in full_width_space
        ]
    )

    if result == "Yeah":
        return 0, ""
    return len(result), result


def check_ffmpeg_installed() -> bool:
    """
    检查当前环境中是否已正确安装并可执行 ffmpeg。

    Returns:
        bool: 如果 ffmpeg 正常可用，返回 True；否则抛出 ValueError 异常。

    Raises:
        ValueError: 当检测到 ffmpeg 未安装或依赖缺失时，抛出详细的提示信息。
    """
    try:
        # 尝试执行 ffmpeg 命令
        result = subprocess.run(
            ["ffmpeg", "-version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=True,  # 非零退出码会触发 CalledProcessError
        )

        output = (result.stdout + result.stderr).lower()
        if "ffmpeg version" in output:
            return True

        # 如果未检测到版本信息，也视为异常情况
        raise ValueError("未检测到有效的 ffmpeg 版本输出。")

    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        # 提取错误输出
        stderr_output = ""
        if isinstance(e, subprocess.CalledProcessError):
            stderr_output = (e.stderr or "").strip()
        else:
            stderr_output = str(e).strip()

        # 构建基础错误提示
        error_msg = [
            "❌ 检测到 ffmpeg 无法正常运行。\n",
            "建议您：",
            "1. 确认已正确激活 conda 环境；",
            "2. 查阅项目安装文档，了解如何在 conda 环境中安装 ffmpeg。\n",
        ]

        # 🎯 针对具体错误信息提供额外提示
        if "libiconv.so.2" in stderr_output:
            error_msg.append("⚠️ 发现缺少依赖库：libiconv.so.2")
            error_msg.append("解决方法：在当前 conda 环境中执行：")
            error_msg.append("   conda install -c conda-forge libiconv\n")
        elif (
            "no such file or directory" in stderr_output
            and "ffmpeg" in stderr_output.lower()
        ):
            error_msg.append("⚠️ 系统未找到 ffmpeg 可执行文件。")
            error_msg.append("解决方法：在当前 conda 环境中执行：")
            error_msg.append("   conda install -c conda-forge ffmpeg\n")
        else:
            error_msg.append("错误详情：")
            error_msg.append(stderr_output or "未知错误。")

        # 抛出详细异常信息
        raise ValueError("\n".join(error_msg)) from e


def extract_json_from_string(input_string):
    """提取字符串中的 JSON 部分"""
    pattern = r"(\{.*\})"
    match = re.search(pattern, input_string, re.DOTALL)  # 添加 re.DOTALL
    if match:
        return match.group(1)  # 返回提取的 JSON 字符串
    return None


def resolve_audio_file_path(path: str, config: dict | None = None) -> str:
    """
    自动将音频资源路径解析为绝对路径：
    1. 若已是有效绝对路径或当前工作目录下存在，直接返回；
    2. 优先在 assets_dir 配置目录下寻找（支持直接文件名或带 config/assets 前缀路径）；
    3. 兜底回退到本地项目根目录寻找。
    """
    if not path:
        return path
    if os.path.isabs(path) and os.path.exists(path):
        return path
    if os.path.exists(path):
        return os.path.abspath(path)

    from config.settings import get_assets_dir
    assets_dir = get_assets_dir(config)

    clean_path = path[len("config/assets/") :] if path.startswith("config/assets/") else path
    candidate = os.path.join(assets_dir, clean_path)
    if os.path.exists(candidate):
        return candidate

    raise FileNotFoundError(f"静态音频资产文件不存在: {candidate} (请检查宿主机 storage 挂载目录)")


def trim_pcm_silence(
    raw_data: bytes,
    sample_rate: int = 16000,
    threshold: int = 80,
    keep_silence_ms: int = None,
    leading_silence_ms: int = 80,
    trailing_silence_ms: int = 100,
    fade_in_ms: int = 10,
    fade_out_ms: int = 15,
) -> bytes:
    """
    自动裁剪 16-bit 小端单声道 PCM 音频首尾的多余静音，保留自然呼吸气口并施加平滑淡入淡出包络。
    - threshold=80：保护句首清辅音（如 s/sh/x/h/q/t）微弱气流起音与句尾鼻音自然衰减；
    - leading_silence_ms=80：保留至少 1 个完整 60ms Opus 帧的静音前导供编码器预热；
    - trailing_silence_ms=100：保留充足尾音余量，防止句尾收音被截断；
    - 在裁剪边界的静音垫片区内施加 10ms 线性淡入与 15ms 线性淡出，消除阶跃爆音（Click/Pop）。
    """
    if not raw_data or len(raw_data) < 2:
        return raw_data
    even_len = len(raw_data) & ~1
    samples = np.frombuffer(raw_data[:even_len], dtype=np.int16)
    active_indices = np.where(np.abs(samples) > threshold)[0]
    if active_indices.size == 0:
        return raw_data

    lead_ms = keep_silence_ms if keep_silence_ms is not None else leading_silence_ms
    trail_ms = keep_silence_ms if keep_silence_ms is not None else trailing_silence_ms
    lead_pad = int(sample_rate * lead_ms / 1000)
    trail_pad = int(sample_rate * trail_ms / 1000)

    first_active = int(active_indices[0])
    last_active = int(active_indices[-1])
    start_sample = max(0, first_active - lead_pad)
    end_sample = min(len(samples), last_active + 1 + trail_pad)

    trimmed = samples[start_sample:end_sample].copy()

    # 仅在发生前向裁剪且存在前置垫片时，对前置垫片起始段做线性淡入（不损伤有效人声）
    actual_lead_pad = first_active - start_sample
    fade_in_samples = min(int(sample_rate * fade_in_ms / 1000), actual_lead_pad)
    if start_sample > 0 and fade_in_samples > 1:
        ramp_in = np.linspace(0.0, 1.0, fade_in_samples, dtype=np.float32)
        trimmed[:fade_in_samples] = (trimmed[:fade_in_samples].astype(np.float32) * ramp_in).astype(np.int16)

    # 仅在发生后向裁剪且存在后置垫片时，对后置垫片末尾段做线性淡出（平滑归零）
    actual_trail_pad = end_sample - (last_active + 1)
    fade_out_samples = min(int(sample_rate * fade_out_ms / 1000), actual_trail_pad)
    if end_sample < len(samples) and fade_out_samples > 1:
        ramp_out = np.linspace(1.0, 0.0, fade_out_samples, dtype=np.float32)
        trimmed[-fade_out_samples:] = (trimmed[-fade_out_samples:].astype(np.float32) * ramp_out).astype(np.int16)

    return trimmed.tobytes()


def audio_to_data_stream(
    audio_file_path, is_opus=True, callback: Callable[[Any], Any] = None, sample_rate=16000, opus_encoder=None
) -> None:
    audio_file_path = resolve_audio_file_path(audio_file_path)
    # 获取文件后缀名
    file_type = os.path.splitext(audio_file_path)[1]
    if file_type:
        file_type = file_type.lstrip(".")

    if file_type and file_type.lower() in ("pcm", "raw"):
        with open(audio_file_path, "rb") as f:
            raw_data = trim_pcm_silence(f.read(), sample_rate=sample_rate)
    else:
        # 读取音频文件，-nostdin 参数：不要从标准输入读取数据，否则FFmpeg会阻塞
        audio = AudioSegment.from_file(
            audio_file_path, format=file_type, parameters=["-nostdin"]
        )
        # 转换为单声道/指定采样率/16位小端编码（确保与编码器匹配）
        audio = audio.set_channels(1).set_frame_rate(sample_rate).set_sample_width(2)
        # 获取原始PCM数据（16位小端）
        raw_data = audio.raw_data

    pcm_to_data_stream(raw_data, is_opus, callback, sample_rate, opus_encoder)


async def audio_to_data(
    audio_file_path: str, is_opus: bool = True, use_cache: bool = True
) -> list[bytes]:
    """
    将音频文件转换为Opus/PCM编码的帧列表
    Args:
        audio_file_path: 音频文件路径
        is_opus: 是否进行Opus编码
        use_cache: 是否使用缓存
    """
    audio_file_path = resolve_audio_file_path(audio_file_path)
    from core.utils.cache.manager import cache_manager
    from core.utils.cache.config import CacheType

    # 生成缓存键，包含文件路径和编码类型
    cache_key = f"{audio_file_path}:{is_opus}"

    # 尝试从缓存获取结果
    if use_cache:
        cached_result = cache_manager.get(CacheType.AUDIO_DATA, cache_key)
        if cached_result is not None:
            return cached_result

    def _sync_audio_to_data():
        # 获取文件后缀名
        file_type = os.path.splitext(audio_file_path)[1]
        if file_type:
            file_type = file_type.lstrip(".")
        # 读取音频文件，-nostdin 参数：不要从标准输入读取数据，否则FFmpeg会阻塞
        audio = AudioSegment.from_file(
            audio_file_path, format=file_type, parameters=["-nostdin"]
        )

        # 转换为单声道/16kHz采样率/16位小端编码（确保与编码器匹配）
        audio = audio.set_channels(1).set_frame_rate(16000).set_sample_width(2)

        # 获取原始PCM数据（16位小端）
        raw_data = audio.raw_data

        # 初始化Opus编码器
        encoder = opuslib_next.Encoder(16000, 1, opuslib_next.APPLICATION_AUDIO)

        # 编码参数
        frame_duration = 60  # 60ms per frame
        frame_size = int(16000 * frame_duration / 1000)  # 960 samples/frame

        datas = []
        # 按帧处理所有音频数据（包括最后一帧可能补零）
        for i in range(0, len(raw_data), frame_size * 2):  # 16bit=2bytes/sample
            # 获取当前帧的二进制数据
            chunk = raw_data[i : i + frame_size * 2]

            # 如果最后一帧不足，补零
            if len(chunk) < frame_size * 2:
                chunk += b"\x00" * (frame_size * 2 - len(chunk))

            if is_opus:
                # 转换为numpy数组处理
                np_frame = np.frombuffer(chunk, dtype=np.int16)
                # 编码Opus数据
                frame_data = encoder.encode(np_frame.tobytes(), frame_size)
            else:
                frame_data = chunk if isinstance(chunk, bytes) else bytes(chunk)

            datas.append(frame_data)

        return datas

    loop = asyncio.get_running_loop()
    # 在单独的线程中执行同步的音频处理操作
    result = await loop.run_in_executor(None, _sync_audio_to_data)

    # 将结果存入缓存，使用配置中定义的TTL（10分钟）
    if use_cache:
        cache_manager.set(CacheType.AUDIO_DATA, cache_key, result)

    return result


def audio_bytes_to_data_stream(
    audio_bytes, file_type, is_opus, callback: Callable[[Any], Any], sample_rate=16000, opus_encoder=None
) -> None:
    """
    直接用音频二进制数据转为opus/pcm数据，支持 pcm/raw 原生直通（免 ffmpeg 子进程）及 wav、mp3
    """
    normalized_type = (file_type or "").lower().lstrip(".")
    if normalized_type in ("pcm", "raw"):
        raw_data = trim_pcm_silence(audio_bytes, sample_rate=sample_rate)
    else:
        audio = AudioSegment.from_file(
            BytesIO(audio_bytes), format=file_type, parameters=["-nostdin"]
        )
        audio = audio.set_channels(1).set_frame_rate(sample_rate).set_sample_width(2)
        raw_data = trim_pcm_silence(audio.raw_data, sample_rate=sample_rate)
    pcm_to_data_stream(raw_data, is_opus, callback, sample_rate, opus_encoder)


def pcm_to_data_stream(raw_data, is_opus=True, callback: Callable[[Any], Any] = None, sample_rate=16000, opus_encoder=None):
    """
    将PCM数据流式编码为Opus或直接输出PCM

    Args:
        raw_data: PCM原始数据
        is_opus: 是否编码为Opus
        callback: 回调函数
        sample_rate: 采样率
        opus_encoder: OpusEncoderUtils对象(推荐提供以保持编码器状态连续)
    """
    using_temp_encoder = False
    if is_opus and opus_encoder is None:
        encoder = opuslib_next.Encoder(sample_rate, 1, opuslib_next.APPLICATION_AUDIO)
        using_temp_encoder = True

    # 编码参数
    frame_duration = 60  # 60ms per frame
    frame_size = int(sample_rate * frame_duration / 1000)  # samples/frame

    # 按帧处理所有音频数据（包括最后一帧可能补零）
    for i in range(0, len(raw_data), frame_size * 2):  # 16bit=2bytes/sample
        # 获取当前帧的二进制数据
        chunk = raw_data[i : i + frame_size * 2]

        # 如果最后一帧不足，补零
        if len(chunk) < frame_size * 2:
            chunk += b"\x00" * (frame_size * 2 - len(chunk))

        if is_opus:
            if using_temp_encoder:
                # 使用临时编码器（仅用于独立音频场景）
                np_frame = np.frombuffer(chunk, dtype=np.int16)
                frame_data = encoder.encode(np_frame.tobytes(), frame_size)
                callback(frame_data)
            else:
                # 使用外部编码器（TTS流式场景,保持状态连续）
                is_last = (i + frame_size * 2 >= len(raw_data))
                opus_encoder.encode_pcm_to_opus_stream(chunk, end_of_stream=is_last, callback=callback)
        else:
            # PCM模式,直接输出
            frame_data = chunk if isinstance(chunk, bytes) else bytes(chunk)
            callback(frame_data)


def opus_datas_to_wav_bytes(opus_datas, sample_rate=16000, channels=1):
    """
    将opus帧列表解码为wav字节流
    """
    decoder = opuslib_next.Decoder(sample_rate, channels)
    try:
        pcm_datas = []

        frame_duration = 60  # ms
        frame_size = int(sample_rate * frame_duration / 1000)  # 960

        for opus_frame in opus_datas:
            # 解码为PCM（返回bytes，2字节/采样点）
            pcm = decoder.decode(opus_frame, frame_size)
            pcm_datas.append(pcm)

        pcm_bytes = b"".join(pcm_datas)

        # 写入wav字节流
        wav_buffer = BytesIO()
        with wave.open(wav_buffer, "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(2)  # 16bit
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)
        return wav_buffer.getvalue()
    finally:
        if decoder is not None:
            try:
                del decoder
            except Exception:
                pass


_NON_SENSITIVE_TOKEN_KEYS = frozenset({
    "tokens",
    "max_tokens",
    "max_completion_tokens",
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "prompt_tokens",
    "completion_tokens",
    "token_type",
    "token_limit",
})

_SENSITIVE_SUBSTRINGS = (
    "api_key",
    "apikey",
    "personal_access_token",
    "access_token",
    "refresh_token",
    "callback_token",
    "secret",
    "password",
    "passwd",
    "passcode",
    "subscription_key",
    "auth_key",
    "access_key",
    "app_key",
    "aes_key",
    "private_key",
    "authorization",
    "email_code",
)


def is_sensitive_key_name(key: str) -> bool:
    """判断配置字段名或 sys_settings 键名是否属于敏感凭据 (SEC-01)"""
    if not key:
        return False
    low = str(key).strip().lower()
    leaf = low.rsplit(".", 1)[-1]
    if leaf in _NON_SENSITIVE_TOKEN_KEYS or low in _NON_SENSITIVE_TOKEN_KEYS:
        return False
    if leaf.endswith("_tokens"):
        return False
    if any(pat in low for pat in _SENSITIVE_SUBSTRINGS):
        return True
    if leaf == "token" or leaf.endswith("_token") or leaf.startswith("token_"):
        return True
    return False


def filter_sensitive_info(config: dict) -> dict:
    """
    递归过滤字典/嵌套 JSON 字符串中的敏感密钥字段，统一掩码为 '***' (SEC-01)
    """
    def _filter_dict(d: dict) -> dict:
        filtered = {}
        for k, v in d.items():
            if is_sensitive_key_name(k):
                filtered[k] = "***" if v not in (None, "") else v
            elif isinstance(v, dict):
                filtered[k] = _filter_dict(v)
            elif isinstance(v, list):
                filtered[k] = [_filter_dict(i) if isinstance(i, dict) else i for i in v]
            elif isinstance(v, str):
                try:
                    json_data = json.loads(v)
                    if isinstance(json_data, dict):
                        filtered[k] = json.dumps(
                            _filter_dict(json_data), ensure_ascii=False
                        )
                    else:
                        filtered[k] = v
                except (json.JSONDecodeError, TypeError):
                    filtered[k] = v
            else:
                filtered[k] = v
        return filtered

    return _filter_dict(copy.deepcopy(config))


def mask_setting_item(item: dict) -> dict:
    """对单条 sys_settings 返回记录执行敏感值脱敏（兼容标量密钥与嵌套 JSON 配置字典）"""
    masked = copy.deepcopy(item)
    key = str(masked.get("key") or "")
    val = masked.get("value")
    if isinstance(val, dict):
        masked["value"] = filter_sensitive_info(val)
    elif isinstance(val, str):
        stripped = val.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    masked["value"] = json.dumps(
                        filter_sensitive_info(parsed), ensure_ascii=False
                    )
                    return masked
            except (json.JSONDecodeError, TypeError):
                pass
        if is_sensitive_key_name(key) and val != "":
            masked["value"] = "***"
    elif val is not None and is_sensitive_key_name(key):
        masked["value"] = "***"
    return masked


def restore_masked_secrets(incoming: Any, existing: Any) -> Any:
    """
    当管理员在前端编辑配置未改动已脱敏字段（提交值仍为 '***'）时，
    自动从数据库原记录回填真实密钥，防止 '***' 覆盖破坏线上真实凭证。
    """
    if existing is None:
        return incoming
    if incoming == "***":
        return copy.deepcopy(existing)
    if isinstance(incoming, dict) and isinstance(existing, dict):
        merged = {}
        for k, v in incoming.items():
            if k in existing:
                merged[k] = restore_masked_secrets(v, existing[k])
            else:
                merged[k] = v
        return merged
    if isinstance(incoming, list) and isinstance(existing, list):
        return [
            restore_masked_secrets(v, existing[idx]) if idx < len(existing) else v
            for idx, v in enumerate(incoming)
        ]
    return incoming


def get_vision_url(config: Any) -> str:
    """获取多模态视觉分析接口 URL（支持 VoiceAIConfig 与运行时字典，支持从 websocket_url 自动推导）"""
    from urllib.parse import urlparse
    from config.schema import VoiceAIConfig

    if isinstance(config, VoiceAIConfig):
        endpoints_cfg = getattr(config, "endpoints", None)
        vision_url = str(getattr(endpoints_cfg, "vision_url", "") or "").strip()
        ws_url = str(getattr(endpoints_cfg, "websocket_url", "") or "").strip()
        port = int(getattr(config.server, "port", 8010))
    else:
        endpoints_cfg = config.get("endpoints") if isinstance(config, dict) else {}
        if not isinstance(endpoints_cfg, dict):
            endpoints_cfg = {}
        server_cfg = config.get("server") if isinstance(config, dict) else {}
        if not isinstance(server_cfg, dict):
            server_cfg = {}
        vision_url = str(endpoints_cfg.get("vision_url") or "").strip()
        ws_url = str(endpoints_cfg.get("websocket_url") or "").strip()
        port = int(server_cfg.get("port", 8010))

    if "你的" in vision_url:
        return f"http://{get_local_ip()}:{port}/dev/vision"
    if vision_url:
        return vision_url
    if ws_url:
        parsed = urlparse(ws_url)
        if parsed.scheme in ("ws", "wss") and parsed.netloc:
            http_scheme = "https" if parsed.scheme == "wss" else "http"
            return f"{http_scheme}://{parsed.netloc}/dev/vision"
    return ""


def is_valid_image_file(file_data: bytes) -> bool:
    """
    检查文件数据是否为有效的图片格式

    Args:
        file_data: 文件的二进制数据

    Returns:
        bool: 如果是有效的图片格式返回True，否则返回False
    """
    # 常见图片格式的魔数（文件头）
    image_signatures = (
        b"\xff\xd8\xff",      # JPEG
        b"\x89PNG\r\n\x1a\n", # PNG
        b"GIF87a",            # GIF
        b"GIF89a",            # GIF
        b"BM",                # BMP
        b"II*\x00",           # TIFF (little-endian)
        b"MM\x00*",           # TIFF (big-endian)
    )

    for signature in image_signatures:
        if file_data.startswith(signature):
            return True

    # WEBP 必须同时校验 RIFF 容器头与字节偏移 8..12 的 'WEBP' 子魔数（防止 WAV/AVI 音频文件绕过 SEC-07）
    if len(file_data) >= 12 and file_data[:4] == b"RIFF" and file_data[8:12] == b"WEBP":
        return True

    return False


def sanitize_tool_name(name: str) -> str:
    """Sanitize tool names for OpenAI compatibility."""
    # 支持中文、英文字母、数字、下划线和连字符
    return re.sub(r"[^a-zA-Z0-9_\-\u4e00-\u9fff]", "_", name)


def get_system_error_response(config: dict) -> str:
    """获取系统错误时的回复

    Args:
        config: 配置字典

    Returns:
        str: 系统错误时的回复
    """
    return config.get("system_error_response", "主人，小灵现在有点忙，我们稍后再试吧。")