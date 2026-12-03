from enum import Enum
from config.logger import get_logger

logger = get_logger(__name__)


class FunctionActionType(Enum):
    NONE = (1, "调用完工具后，不做其他操作")
    WAIT = (2, "调用工具，等待函数返回")
    CHANGE_SYS_PROMPT = (3, "修改系统提示词，切换角色性格或职责")
    SYSTEM_CTL = (
        4,
        "系统控制，影响正常的对话流程，如退出会话等，需要传递 conn 参数",
    )
    IOT_CTL = (5, "IOT设备控制，需要传递 conn 参数")
    MCP_CLIENT = (6, "MCP客户端")

    def __init__(self, code, message):
        self.code = code
        self.message = message


class Action(Enum):
    ERROR = (-1, "错误")
    NOTFOUND = (0, "没有找到函数")
    NONE = (1, "啥也不干")
    RESPONSE = (2, "直接回复")
    REQLLM = (3, "调用函数后再请求llm生成回复")
    RECORD = (4, "记录工具调用到对话历史，不调用LLM")

    def __init__(self, code, message):
        self.code = code
        self.message = message


class ActionResponse:
    def __init__(self, action: Action, result=None, response=None):
        self.action = action  # 动作类型
        self.result = result  # 动作产生的结果
        self.response = response  # 直接回复的内容


class FunctionItem:
    def __init__(self, name, description, func, type):
        self.name = name
        self.description = description
        self.func = func
        self.type = type


# 全局内置函数注册字典
all_function_registry = {}
# 模块名 -> 函数名列表映射
module_func_map = {}


def register_function(name, desc, type=None):
    """注册内置 Python 函数到函数注册字典的装饰器"""

    def decorator(func):
        all_function_registry[name] = FunctionItem(name, desc, func, type)
        module_name = func.__module__.split(".")[-1]
        module_func_map.setdefault(module_name, []).append(name)
        logger.debug(f"函数 '{name}' 已加载，可以注册使用")
        return func

    return decorator
