import re
from config.logger import get_logger

logger = get_logger(__name__)
# 核心情绪与 Emoji 映射定义（全小写，默认 neutral）
EMOTION_TO_EMOJI = {
    "neutral": "😐",    # 中性/平静
    "happy": "😊",      # 开心
    "sad": "😔",        # 伤心
    "angry": "😠",      # 生气
    "fearful": "😨",    # 恐惧
    "disgusted": "🤢",  # 厌恶
    "surprised": "😲",  # 惊讶
    "cry": "😭",        # 哭泣
}

# 正向查找字典 Emoji -> Emotion
EMOJI_MAP = {emoji: emotion for emotion, emoji in EMOTION_TO_EMOJI.items()}

# 供 Prompt 注入与校验的白名单列表（单一真实数据源）
EMOJI_LIST = list(EMOJI_MAP.keys())
EMOJI_List = EMOJI_LIST

# 默认兜底情绪与表情（FunASR 对齐：neutral）
DEFAULT_EMOTION = "neutral"
EMOJI_RANGES = [
    (0x1F600, 0x1F64F),
    (0x1F300, 0x1F5FF),
    (0x1F680, 0x1F6FF),
    (0x1F900, 0x1F9FF),
    (0x1FA70, 0x1FAFF),
    (0x2600, 0x26FF),
    (0x2700, 0x27BF),
]


def is_leading_strip_char(char: str) -> bool:
    """检查字符是否为句首需要剔除的悬挂标点、空白或表情"""
    leading_strip_punctuations = {
        "，", ",", "。", ".", "！", "!", "？", "?", "；", ";", "：", ":", "、", 
        "~", "—", "-", ")", "）", "]", "】", "}", "”", '"', "’", "'"
    }
    return char.isspace() or char in leading_strip_punctuations or is_emoji(char)


def clean_text_for_tts(text: str) -> str:
    """
    针对 TTS 语音合成的文本专用清洗逻辑：
    1. 去除句首悬挂标点、表情与空白（例如上一句遗留下来的逗号或孤立标点）
    2. 去除句身及末尾的 Emoji 表情
    3. 规范化连续重复标点（如 '？？？' -> '？'，'！！！' -> '！'）
    4. 严格保留句末合法的语气与断句标点（如 '？'、'！'、'。'、'，'、'；'、'~'）
    5. 校验发音有效性：若去除后无实际可朗读字符（仅纯标点或空白），返回空字符串
    """
    if not text:
        return ""

    # 先去除所有 Emoji 表情
    text = check_emoji(text)
    if not text:
        return ""

    # 去除句首空白与悬挂标点
    start = 0
    while start < len(text) and is_leading_strip_char(text[start]):
        start += 1
    text = text[start:]
    if not text:
        return ""

    # 去除句末空白
    text = text.rstrip()
    if not text:
        return ""

    # 规范化连续的相同标点（例如 '？？？' -> '？'，'。。。' -> '。'，'!!!' -> '!'）
    text = re.sub(r'([？?！!。，,；;~])\1+', r'\1', text)

    # 检查是否包含至少一个可发音字符（中文、字母、数字）
    # 如果整句话只有标点符号（如单独一个 "？" 或 "……"），直接返回空避免 TTS 合成无效空音频
    has_pronounceable = any(
        c.isalnum() or ('\u4e00' <= c <= '\u9fff') for c in text
    )
    if not has_pronounceable:
        return ""

    return text


def get_string_no_punctuation_or_emoji(s):
    """去除字符串首尾的空格、标点符号和表情符号"""
    chars = list(s)
    # 处理开头的字符
    start = 0
    while start < len(chars) and is_punctuation_or_emoji(chars[start]):
        start += 1
    # 处理结尾的字符
    end = len(chars) - 1
    while end >= start and is_punctuation_or_emoji(chars[end]):
        end -= 1
    return "".join(chars[start : end + 1])


def is_punctuation_or_emoji(char):
    """检查字符是否为空格、指定标点或表情符号"""
    # 定义需要去除的中英文标点（包括全角/半角）
    punctuation_set = {
        "，",
        ",",  # 中文逗号 + 英文逗号
        "。",
        ".",  # 中文句号 + 英文句号
        "！",
        "!",  # 中文感叹号 + 英文感叹号
        "“",
        "”",
        '"',  # 中文双引号 + 英文引号
        "：",
        ":",  # 中文冒号 + 英文冒号
        "-",
        "－",  # 英文连字符 + 中文全角横线
        "、",  # 中文顿号
        "[",
        "]",  # 方括号
        "【",
        "】",  # 中文方括号
    }
    if char.isspace() or char in punctuation_set:
        return True
    return is_emoji(char)


def extract_emotion(text: str) -> str:
    """
    从文本前缀提取情绪标识（1对1）
    未匹配到表情时返回默认情绪 DEFAULT_EMOTION ("neutral")
    """
    if text:
        for char in text[:10]:
            if char in EMOJI_MAP:
                return EMOJI_MAP[char]
    return DEFAULT_EMOTION


def is_emoji(char):
    """检查字符是否为emoji表情"""
    code_point = ord(char)
    return any(start <= code_point <= end for start, end in EMOJI_RANGES)


def check_emoji(text):
    """去除文本中的所有emoji表情"""
    return "".join(char for char in text if not is_emoji(char) and char != "\n")
