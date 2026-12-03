import re
from config.logger import get_logger

logger = get_logger(__name__)

# FunASR (SenseVoiceSmall) 原生情感标签直接对齐列表（全小写，默认 neutral）
# 官方标签: NEUTRAL, HAPPY, SAD, ANGRY, FEARFUL, DISGUSTED, SURPRISED, EMO_UNKNOWN
ASR_EMOTION_TO_SYSTEM = {
    "NEUTRAL": "neutral",
    "HAPPY": "happy",
    "SAD": "sad",
    "ANGRY": "angry",
    "FEARFUL": "fearful",
    "DISGUSTED": "disgusted",
    "SURPRISED": "surprised",
    "EMO_UNKNOWN": "neutral",
    "UNKNOWN": "neutral",
}

# 声音事件中高优先级的情绪标识（如识别到直接抽泣或大笑）
EVENT_TO_SYSTEM = {
    "Cry": "cry",
    "Laughter": "happy",
}

DEFAULT_EMOTION = "neutral"


def lang_tag_filter(text: str) -> dict:
    """
    解析 FunASR (SenseVoiceSmall) 识别结果，按顺序提取标签和纯文本内容。

    FunASR 输出格式：
    <|语种|><|情绪|><|事件|><|其他选项|>原文
    例如：
    - <|zh|><|SAD|><|Speech|><|withitn|>今天上班好累啊。 -> sad
    - <|zh|><|SAD|><|Cry|><|withitn|>我好难过。 -> cry
    - <|zh|><|NEUTRAL|><|Speech|><|withitn|>今天天气如何。 -> neutral
    - 未知/无标签 -> 默认回落至 neutral

    Returns:
        dict: {
            "content": "纯文本",
            "language": "zh",
            "raw_emotion": "NEUTRAL",
            "emotion": "neutral",  # FunASR 对齐小写情绪名
            "events": ["Speech"]
        }
    """
    # 提取所有标签（按顺序）
    tag_pattern = r"<\|([^|]+)\|>"
    all_tags = re.findall(tag_pattern, text)

    # 移除所有 <|...|> 格式的标签，获取纯文本
    clean_text = re.sub(tag_pattern, "", text).strip()

    if not all_tags:
        return {
            "content": clean_text,
            "language": "zh",
            "raw_emotion": "NEUTRAL",
            "emotion": DEFAULT_EMOTION,
            "events": [],
        }

    language = all_tags[0] if len(all_tags) > 0 else "zh"
    raw_emotion = all_tags[1] if len(all_tags) > 1 else "NEUTRAL"
    events = all_tags[2:] if len(all_tags) > 2 else []

    # 确定系统标准情绪：优先识别声音事件（如哭泣、大笑），其次根据情感标签映射，默认 neutral
    system_emotion = DEFAULT_EMOTION
    event_matched = False
    for event in events:
        if event in EVENT_TO_SYSTEM:
            system_emotion = EVENT_TO_SYSTEM[event]
            event_matched = True
            break

    if not event_matched:
        system_emotion = ASR_EMOTION_TO_SYSTEM.get(raw_emotion.upper(), DEFAULT_EMOTION)

    # 业务场景限定只接收中文与英文：若误判为纯日文假名或非目标语言噪音，直接过滤清洗
    has_chinese = bool(re.search(r"[\u4e00-\u9fa5]", clean_text))
    has_english = bool(re.search(r"[a-zA-Z]{2,}", clean_text))
    has_japanese_kana = bool(re.search(r"[\u3040-\u309f\u30a0-\u30ff]", clean_text))

    if (language in ("ja", "ko") and not (has_chinese or has_english)) or (has_japanese_kana and not (has_chinese or has_english)):
        logger.info(f"[ASR] 过滤日韩假名/噪音误判内容: raw='{text}', clean='{clean_text}', lang='{language}'")
        clean_text = ""

    return {
        "content": clean_text,
        "language": language,
        "raw_emotion": raw_emotion,
        "emotion": system_emotion,
        "events": events,
    }


