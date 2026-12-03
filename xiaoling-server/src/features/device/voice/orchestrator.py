import time
import json
import re
import uuid
import inspect
import asyncio
from typing import Dict, Any, Optional
from core.utils.util import (
    extract_json_from_string,
    get_system_error_response,
)
from core.utils.dialogue import Message
from core.ai.providers.tts.dto.dto import ContentType, TTSMessageDTO, SentenceType
from core.ai.tools.register import Action, ActionResponse
from core.utils import textUtils
from config.logger import get_logger

logger = get_logger(__name__)

# direct_answer 虚拟工具定义
# 不是真实工具，是路由机制：将"调不调工具"的二选一变为"调哪个"的多选，防止小模型误触发真实工具
DIRECT_ANSWER_TOOL = {
    "type": "function",
    "function": {
        "name": "direct_answer",
        "description": "当用户的请求不匹配其他任何工具时，可用此选项直接回复。将回复内容写在response参数里。",
        "parameters": {
            "type": "object",
            "properties": {
                "response": {
                    "type": "string",
                    "description": "你回复用户的完整内容",
                },
            },
            "required": ["response"],
        },
    },
}


class ChatOrchestrator:
    """
    大模型多轮对话编排器 (Chat Orchestrator)
    
    职责：
    1. 编排多轮对话流式推理（LLM Stream Handling）
    2. 工具调用路由与并发执行（Tool Calling & Parallel Execution）
    3. direct_answer 虚拟工具流式提前播报与表情抽取
    4. 历史消息维护与 Few-shot 示例注入
    """

    def __init__(self, conn):
        self.conn = conn

    @property
    def config(self) -> Dict[str, Any]:
        return self.conn.config

    @property
    def dialogue(self):
        return self.conn.dialogue

    @property
    def tts(self):
        return self.conn.tts

    @property
    def llm(self):
        return self.conn.llm

    @property
    def func_handler(self):
        return getattr(self.conn, "func_handler", None)

    @property
    def loop(self):
        return self.conn.loop

    def _resolve_llm_provider_id(self) -> Optional[str]:
        pid = getattr(self.llm, "provider_id", None)
        if pid is not None:
            return str(pid)
        if hasattr(self.conn, "session") and hasattr(self.conn.session, "agent"):
            aid_pid = getattr(self.conn.session.agent, "llm_provider_id", None)
            return str(aid_pid) if aid_pid is not None else None
        return None

    def _save_message_safe(
        self,
        role: str,
        content: str,
        model_provider_id: Optional[str] = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ):
        """线程安全地异步提交聊天消息入库任务 (ai_chat_messages)，并将 assistant 消息 ID 回填关联至 ai_traces"""
        try:
            chat_repo = getattr(self.conn, "chat_repo", None)
            if chat_repo is None:
                return
            session_id = getattr(self.conn, "session_id", None)
            if not session_id:
                return
            captured_trace_id = self.conn.get_trace_id()
            trace_repo = getattr(self.conn, "trace_repo", None)
            tm = (
                getattr(self.conn.session, "turn_metrics", None)
                if hasattr(self.conn, "session")
                else None
            )

            async def _persist_and_link() -> None:
                msg_id = await chat_repo.save_message(
                    session_id=session_id,
                    role=role,
                    content=content,
                    model_provider_id=model_provider_id,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
                if (
                    role == "assistant"
                    and isinstance(msg_id, (str, int))
                    and not isinstance(msg_id, bool)
                    and str(msg_id).strip()
                ):
                    msg_id_str = str(msg_id)
                    if tm is not None and getattr(tm, "trace_id", None) == captured_trace_id:
                        tm.message_id = msg_id_str
                    if (
                        trace_repo is not None
                        and captured_trace_id
                        and isinstance(captured_trace_id, str)
                        and captured_trace_id != "no-trace"
                        and (
                            tm is None
                            or getattr(tm, "trace_id", None) != captured_trace_id
                            or getattr(tm, "trace_saved", False) is True
                        )
                    ):
                        maybe_coro = trace_repo.save_trace(
                            trace_id=captured_trace_id,
                            session_id=session_id,
                            message_id=msg_id_str,
                        )
                        if inspect.isawaitable(maybe_coro):
                            await maybe_coro

            coro = _persist_and_link()
            loop = getattr(self.conn, "loop", None)
            if loop and loop.is_running():
                asyncio.run_coroutine_threadsafe(coro, loop)
            else:
                try:
                    current_loop = asyncio.get_running_loop()
                    current_loop.create_task(coro)
                except RuntimeError:
                    coro.close()
        except Exception as e:
            logger.debug(f"保存聊天消息至数据库失败: {e}")

    def inject_tool_call_fewshot(self):
        """注入工具调用 few-shot 示例到对话历史（由配置 tools.enable_fewshot 控制，默认关闭以减少 Token 消耗与上下文污染）"""
        if getattr(self.conn, "intent_type", "function_call") != "function_call":
            return
        if not self.config.get("tools", {}).get("enable_fewshot", False):
            return
        if not self.func_handler:
            return

        tools = self.func_handler.get_functions()
        if not tools:
            return

        tool_names = {t.get("function", {}).get("name") for t in tools}

        da_tc_id = "fewshot_da_001"
        self.dialogue.put(
            Message(role="user", content="给我讲个故事吧", is_temporary=True)
        )
        self.dialogue.put(
            Message(
                role="assistant",
                tool_calls=[
                    {
                        "id": da_tc_id,
                        "function": {
                            "arguments": '{"response": "好呀，你想听什么类型的呀？童话、冒险还是搞笑的？选一个我给你开讲~"}',
                            "name": "direct_answer",
                        },
                        "type": "function",
                        "index": 0,
                    }
                ],
                is_temporary=True,
            )
        )
        self.dialogue.put(
            Message(
                role="tool",
                tool_call_id=da_tc_id,
                content="已直接回复",
                is_temporary=True,
            )
        )

        if "handle_exit_intent" in tool_names:
            tc_id = "fewshot_exit_001"
            self.dialogue.put(
                Message(role="user", content="拜拜", is_temporary=True)
            )
            self.dialogue.put(
                Message(
                    role="assistant",
                    tool_calls=[
                        {
                            "id": tc_id,
                            "function": {
                                "arguments": '{"say_goodbye": "再见，下次再聊~"}',
                                "name": "handle_exit_intent",
                            },
                            "type": "function",
                            "index": 0,
                        }
                    ],
                    is_temporary=True,
                )
            )
            self.dialogue.put(
                Message(
                    role="tool",
                    tool_call_id=tc_id,
                    content="退出意图已处理",
                    is_temporary=True,
                )
            )
            self.dialogue.put(
                Message(
                    role="assistant",
                    content="再见，下次再聊~",
                    is_temporary=True,
                )
            )

        logger.debug("已注入工具调用 few-shot 示例")

    def prepare_chat_functions(self, depth: int, force_final_answer: bool):
        """准备本轮对话可调用的工具列表，首轮自动附加 direct_answer 虚拟工具"""
        functions = None
        if (
            getattr(self.conn, "intent_type", "function_call") == "function_call"
            and self.func_handler is not None
            and not force_final_answer
        ):
            functions = list(self.func_handler.get_functions())
            if functions is not None and depth == 0:
                functions.append(DIRECT_ANSWER_TOOL)
        return functions

    def process_llm_stream(
        self,
        llm_responses,
        functions,
        current_sentence_id: str,
        *,
        llm_step_start_time: Optional[float] = None,
        depth: int = 0,
    ):
        """流式解析 LLM 输出，提前流式推流 direct_answer 文本或普通文本，并捕获情绪"""
        tool_call_flag = False
        tool_calls_list = []
        content_arguments = ""
        emotion_flag = True
        response_message = []
        stream_error = False
        step_ttft_captured = False

        try:
            for response in llm_responses:
                if self.conn.client_abort:
                    break

                # 捕获 LLM 首字延迟 (TTFT)，多轮工具递归调用时累加本轮大模型推理首字耗时
                if not step_ttft_captured and hasattr(self.conn, "session") and hasattr(self.conn.session, "turn_metrics"):
                    tm = self.conn.session.turn_metrics
                    if isinstance(llm_step_start_time, (int, float)):
                        step_ms = max(0, int((time.monotonic() - llm_step_start_time) * 1000))
                        prev_ms = tm.llm_first_token_latency_ms if isinstance(tm.llm_first_token_latency_ms, int) else 0
                        tm.llm_first_token_latency_ms = prev_ms + step_ms
                        step_ttft_captured = True
                        trace_id = self.conn.get_trace_id()
                        logger.info(
                            f"[{trace_id}] [LLM_TTFT] 首字延迟 (depth={depth}): {step_ms}ms (累计: {tm.llm_first_token_latency_ms}ms)"
                        )
                    elif tm.llm_first_token_latency_ms is None and isinstance(tm.llm_start_time, (int, float)):
                        tm.llm_first_token_latency_ms = max(0, int((time.monotonic() - tm.llm_start_time) * 1000))
                        step_ttft_captured = True
                        trace_id = self.conn.get_trace_id()
                        logger.info(
                            f"[{trace_id}] [LLM_TTFT] 首字延迟: {tm.llm_first_token_latency_ms}ms"
                        )
                if (
                    getattr(self.conn, "intent_type", "function_call") == "function_call"
                    and functions is not None
                ):
                    content, tools_call = response
                    if content is not None and len(content) > 0:
                        content_arguments += content

                    if not tool_call_flag and content_arguments.startswith(
                        "<tool_call>"
                    ):
                        tool_call_flag = True

                    if tools_call is not None and len(tools_call) > 0:
                        tool_call_flag = True
                        self.merge_tool_calls(tool_calls_list, tools_call)

                    _DA_STREAM_BUFFER = 5
                    for tc in tool_calls_list:
                        if tc["name"] == "direct_answer" and tc.get("arguments"):
                            da_text = self.extract_direct_answer_response(
                                tc["arguments"]
                            )
                            if emotion_flag and self._try_capture_emotion(da_text):
                                emotion_flag = False

                            sent_len = tc.get("_da_sent", 0)
                            if da_text and len(da_text) > sent_len:
                                safe_end = max(
                                    sent_len, len(da_text) - _DA_STREAM_BUFFER
                                )
                                if safe_end > sent_len:
                                    new_part = da_text[sent_len:safe_end]
                                    new_part = self.clean_response_garbage(new_part)
                                    if new_part:
                                        tc["_da_sent"] = safe_end
                                        self.tts.tts_text_queue.put(
                                            TTSMessageDTO(
                                                sentence_id=current_sentence_id,
                                                sentence_type=SentenceType.MIDDLE,
                                                content_type=ContentType.TEXT,
                                                content_detail=new_part,
                                            )
                                        )
                else:
                    content = response

                if emotion_flag and self._try_capture_emotion(content):
                    emotion_flag = False

                if content is not None and len(content) > 0:
                    if not tool_call_flag:
                        response_message.append(content)
                        self.tts.tts_text_queue.put(
                            TTSMessageDTO(
                                sentence_id=current_sentence_id,
                                sentence_type=SentenceType.MIDDLE,
                                content_type=ContentType.TEXT,
                                content_detail=content,
                            )
                        )

            if emotion_flag:
                fallback_text = ""
                for tc in tool_calls_list:
                    if tc.get("name") == "direct_answer" and tc.get("arguments"):
                        fallback_text = self.extract_direct_answer_response(
                            tc["arguments"]
                        )
                        if fallback_text:
                            break
                if not fallback_text:
                    fallback_text = "".join(response_message)
                self._try_capture_emotion(fallback_text)
                emotion_flag = False
        except Exception as e:
            logger.error(f"LLM stream processing error: {e}")
            self.tts.tts_text_queue.put(
                TTSMessageDTO(
                    sentence_id=current_sentence_id,
                    sentence_type=SentenceType.MIDDLE,
                    content_type=ContentType.TEXT,
                    content_detail=get_system_error_response(self.config),
                )
            )
            stream_error = True

        return (
            response_message,
            tool_call_flag,
            tool_calls_list,
            content_arguments,
            stream_error,
        )

    def _try_capture_emotion(self, text: str | None) -> bool:
        """若文本非空，则在尚未设定情绪且客户端开启 emoji 时提取情绪，并返回是否已消费本轮首次情绪捕获"""
        if not text or not text.strip():
            return False
        if not getattr(self.conn, "current_emotion", None) and (self.conn.features or {}).get("emoji", True):
            self.conn.current_emotion = textUtils.extract_emotion(text)
        return True

    def resolve_raw_tool_calls(
        self, tool_calls_list: list, content_arguments: str, response_message: list
    ) -> list:
        """兜底解析 XML/JSON 文本中的原生工具调用"""
        if len(tool_calls_list) == 0 and content_arguments:
            a = extract_json_from_string(content_arguments)
            if a is not None:
                try:
                    content_arguments_json = json.loads(a)
                    tool_calls_list.append(
                        {
                            "id": str(uuid.uuid4().hex),
                            "name": content_arguments_json["name"],
                            "arguments": json.dumps(
                                content_arguments_json["arguments"],
                                ensure_ascii=False,
                            ),
                        }
                    )
                except Exception:
                    response_message.append(a)
            else:
                response_message.append(content_arguments)
        return tool_calls_list

    def handle_direct_answer_calls(
        self, tool_calls_list: list, current_sentence_id: str, depth: int
    ) -> list:
        """处理 direct_answer 虚拟工具：结算剩余文本并写入历史，返回过滤后的真实工具列表"""
        direct_answer_calls = [
            tc for tc in tool_calls_list if tc["name"] == "direct_answer"
        ]
        real_tool_calls = [
            tc for tc in tool_calls_list if tc["name"] != "direct_answer"
        ]

        if direct_answer_calls:
            logger.debug("模型选择 direct_answer，流式已播报，写入对话历史")
            for tc in direct_answer_calls:
                da_response = self.extract_direct_answer_response(
                    tc.get("arguments", "{}")
                )
                if da_response:
                    sent_len = tc.get("_da_sent", 0)
                    remaining = da_response[sent_len:]
                    if remaining:
                        remaining = self.clean_response_garbage(remaining)
                        if remaining:
                            self.tts.tts_text_queue.put(
                                TTSMessageDTO(
                                    sentence_id=current_sentence_id,
                                    sentence_type=SentenceType.MIDDLE,
                                    content_type=ContentType.TEXT,
                                    content_detail=remaining,
                                )
                            )
                    da_response = self.clean_response_garbage(da_response)
                    self.dialogue.put(
                        Message(role="assistant", content=da_response)
                    )
                    usage = {}
                    if hasattr(self.llm, "get_and_clear_session_usage"):
                        usage = self.llm.get_and_clear_session_usage(self.conn.session_id)
                    self._save_message_safe(
                        role="assistant",
                        content=da_response,
                        model_provider_id=self._resolve_llm_provider_id(),
                        input_tokens=usage.get("input_tokens", 0),
                        output_tokens=usage.get("output_tokens", 0),
                    )
                    trace_id = self.conn.get_trace_id()
                    logger.info(
                        f"[{trace_id}] [PROCESS_LLM_DONE] 大模型本轮回复文本就绪: '{da_response}'"
                    )

            if not real_tool_calls:
                if depth == 0:
                    self.tts.tts_text_queue.put(
                        TTSMessageDTO(
                            sentence_id=current_sentence_id,
                            sentence_type=SentenceType.LAST,
                            content_type=ContentType.ACTION,
                        )
                    )
                return []

        return real_tool_calls

    def execute_tool_calls(
        self,
        tool_calls_list: list,
        current_sentence_id: str,
        depth: int,
        streamed_text: str = "",
    ):
        """并发调度工具调用并处理返回结果"""
        trace_id = self.conn.get_trace_id()
        logger.info(
            f"[{trace_id}] [PROCESS_TOOL_CALLS] 触发 {len(tool_calls_list)} 个工具调用"
        )
        futures_with_data = []
        self.conn.has_tool_call = True
        for tool_call_data in tool_calls_list:
            logger.info(
                f"[{trace_id}] [PROCESS_TOOL_REQ] 工具请求: name={tool_call_data['name']}, id={tool_call_data['id']}, arguments={tool_call_data['arguments']}"
            )
            future = asyncio.run_coroutine_threadsafe(
                self.func_handler.handle_llm_function_call(
                    self.conn, tool_call_data
                ),
                self.loop,
            )
            futures_with_data.append((future, tool_call_data))

        tool_call_timeout = int(self.config.get("tools", {}).get("timeout", 30))
        tool_results = []
        call_start_ts = time.monotonic()
        for future, tool_call_data in futures_with_data:
            try:
                result = future.result(timeout=tool_call_timeout)
                elapsed_ms = int((time.monotonic() - call_start_ts) * 1000)
                tool_results.append((result, tool_call_data))
                if hasattr(self.conn, "session") and hasattr(self.conn.session, "turn_metrics"):
                    self.conn.session.turn_metrics.has_tool_call = True
                    self.conn.session.turn_metrics.tool_calls.append(
                        {
                            "name": tool_call_data["name"],
                            "arguments": tool_call_data.get("arguments"),
                            "status": "error" if getattr(result, "action", None) == Action.ERROR else "success",
                            "latency_ms": elapsed_ms,
                        }
                    )
                logger.info(
                    f"[{trace_id}] [PROCESS_TOOL_RESP] 工具返回: name={tool_call_data['name']}, action={getattr(result, 'action', '')}, result={getattr(result, 'result', '')}"
                )
            except Exception as e:
                elapsed_ms = int((time.monotonic() - call_start_ts) * 1000)
                logger.error(
                    f"[{trace_id}] [PROCESS_TOOL_ERROR] 工具调用超时或异常: {tool_call_data['name']}, 错误: {e}"
                )
                if hasattr(self.conn, "session") and hasattr(self.conn.session, "turn_metrics"):
                    self.conn.session.turn_metrics.has_tool_call = True
                    self.conn.session.turn_metrics.tool_calls.append(
                        {
                            "name": tool_call_data["name"],
                            "arguments": tool_call_data.get("arguments"),
                            "status": "error",
                            "latency_ms": elapsed_ms,
                        }
                    )
                tool_results.append(
                    (
                        ActionResponse(
                            action=Action.ERROR,
                            result="哎呀，网络遇到点问题，请稍后再试下！",
                        ),
                        tool_call_data,
                    )
                )

        if tool_results:
            self.handle_function_result(
                tool_results,
                depth=depth,
                streamed_text=streamed_text,
                current_sentence_id=current_sentence_id,
            )

    def chat(self, query: Optional[str], depth: int = 0):
        """执行大模型对话交互（支持深度嵌套与工具自反馈）"""
        current_sentence_id = None
        trace_id = self.conn.get_trace_id()

        if query is not None:
            logger.info(
                f"[{trace_id}] [PROCESS_LLM_START] 大模型开始处理对话 (depth={depth}): '{query}'"
            )

        if depth == 0:
            self.conn.client_abort = False
            self.conn.has_tool_call = False
            self.conn.emotion_sent = False
            current_sentence_id = str(uuid.uuid4().hex)
            self.conn.sentence_id = current_sentence_id
            self.dialogue.put(Message(role="user", content=query))
            if query:
                self._save_message_safe(role="user", content=query)
            self.tts.tts_text_queue.put(
                TTSMessageDTO(
                    sentence_id=current_sentence_id,
                    sentence_type=SentenceType.FIRST,
                    content_type=ContentType.ACTION,
                )
            )
        else:
            current_sentence_id = self.conn.sentence_id

        MAX_DEPTH = 5
        force_final_answer = False

        if depth >= MAX_DEPTH:
            logger.debug(
                f"已达到最大工具调用深度 {MAX_DEPTH}，将强制基于现有信息回答"
            )
            force_final_answer = True
            self.dialogue.put(
                Message(
                    role="user",
                    content="[系统提示] 已达到最大工具调用次数限制，请你基于目前已经获取的所有信息，直接给出最终答案。不要再尝试调用任何工具。",
                )
            )

        functions = self.prepare_chat_functions(depth, force_final_answer)

        # 记录当前递归层级 LLM 请求发起时间戳用于度量 TTFT
        step_llm_start = time.monotonic()
        if hasattr(self.conn, "session") and hasattr(self.conn.session, "turn_metrics"):
            tm = self.conn.session.turn_metrics
            if tm.llm_start_time is None:
                tm.llm_start_time = step_llm_start

        try:
            dialogue_messages = self.dialogue.get_llm_dialogue()
            if (
                getattr(self.conn, "intent_type", "function_call") == "function_call"
                and functions is not None
            ):
                llm_responses = self.llm.response_with_functions(
                    self.conn.session_id,
                    dialogue_messages,
                    functions=functions,
                )
            else:
                llm_responses = self.llm.response(
                    self.conn.session_id,
                    dialogue_messages,
                )
        except Exception as e:
            logger.error(f"LLM 处理出错 {query}: {e}")
            return None

        (
            response_message,
            tool_call_flag,
            tool_calls_list,
            content_arguments,
            stream_error,
        ) = self.process_llm_stream(
            llm_responses,
            functions,
            current_sentence_id,
            llm_step_start_time=step_llm_start,
            depth=depth,
        )

        if stream_error:
            if depth == 0:
                self.tts.tts_text_queue.put(
                    TTSMessageDTO(
                        sentence_id=current_sentence_id,
                        sentence_type=SentenceType.LAST,
                        content_type=ContentType.ACTION,
                    )
                )
            return

        if tool_call_flag:
            tool_calls_list = self.resolve_raw_tool_calls(
                tool_calls_list, content_arguments, response_message
            )
            if tool_calls_list:
                real_tool_calls = self.handle_direct_answer_calls(
                    tool_calls_list, current_sentence_id, depth
                )
                if not real_tool_calls:
                    return

                streamed_text = "".join(response_message)
                if streamed_text:
                    self.dialogue.put(
                        Message(role="assistant", content=streamed_text)
                    )
                    response_message.clear()

                self.execute_tool_calls(
                    real_tool_calls,
                    current_sentence_id,
                    depth=depth,
                    streamed_text=streamed_text,
                )

        if len(response_message) > 0:
            text_buff = "".join(response_message)
            self.dialogue.put(Message(role="assistant", content=text_buff))

            usage = {}
            if hasattr(self.llm, "get_and_clear_session_usage"):
                usage = self.llm.get_and_clear_session_usage(self.conn.session_id)
            input_tokens = usage.get("input_tokens", 0)
            output_tokens = usage.get("output_tokens", 0)

            self._save_message_safe(
                role="assistant",
                content=text_buff,
                model_provider_id=self._resolve_llm_provider_id(),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
            logger.info(
                f"[{trace_id}] [PROCESS_LLM_DONE] 大模型本轮回复文本就绪: '{text_buff}' (tokens: in={input_tokens}, out={output_tokens})"
            )

        if depth == 0:
            self.tts.tts_text_queue.put(
                TTSMessageDTO(
                    sentence_id=current_sentence_id,
                    sentence_type=SentenceType.LAST,
                    content_type=ContentType.ACTION,
                )
            )
            logger.debug(
                json.dumps(
                    self.dialogue.get_llm_dialogue(), indent=4, ensure_ascii=False
                )
            )

        return True

    def _enqueue_cached_ending_or_tts(
        self, text: str, current_sentence_id: Optional[str]
    ) -> None:
        """退出工具未提前流式播报文本时，优先命中 ending_words 磁盘 WAV 缓存零延迟推流"""
        target_sid = current_sentence_id or getattr(self.conn, "sentence_id", None)
        loop = getattr(self.conn, "loop", None)
        if loop and loop.is_running() and self.tts is not None:
            try:
                from features.device.voice.handlers.cached_phrase import (
                    ensure_phrase_opus_packets,
                )

                tm = (
                    getattr(self.conn.session, "turn_metrics", None)
                    if hasattr(self.conn, "session")
                    else None
                )
                if tm is not None and tm.tts_start_time is None:
                    tm.tts_start_time = time.monotonic()

                future = asyncio.run_coroutine_threadsafe(
                    ensure_phrase_opus_packets(
                        config=self.config,
                        tts_provider=self.tts,
                        cache_subdir="ending_words",
                        response_text=text,
                        log_prefix="ENDING",
                        trace_id=self.conn.get_trace_id(),
                        sample_rate=getattr(self.conn, "sample_rate", None) or 16000,
                    ),
                    loop,
                )
                opus_packets = future.result(timeout=15)
                if opus_packets:
                    self.tts.tts_audio_queue.put(
                        (SentenceType.FIRST, list(opus_packets), text, target_sid)
                    )
                    return
            except Exception as cache_err:
                logger.debug(f"读取/合成退出语音频缓存回退至流式 TTS: {cache_err}")

        self.tts.tts_one_sentence(
            self.conn, ContentType.TEXT, content_detail=text, sentence_id=target_sid
        )

    def handle_function_result(
        self,
        tool_results,
        depth,
        streamed_text="",
        current_sentence_id: Optional[str] = None,
    ):
        """处理工具执行结果并决定是否发起二次 LLM 递归调用"""
        need_llm_tools = []
        record_tools = []

        for result, tool_call_data in tool_results:
            if result.action in [
                Action.RESPONSE,
                Action.NOTFOUND,
                Action.ERROR,
            ]:
                text = result.response if result.response else result.result
                usage = {}
                if hasattr(self.llm, "get_and_clear_session_usage"):
                    usage = self.llm.get_and_clear_session_usage(self.conn.session_id)
                input_tokens = usage.get("input_tokens", 0)
                output_tokens = usage.get("output_tokens", 0)

                if tool_call_data.get("name") == "handle_exit_intent":
                    if streamed_text and streamed_text.strip():
                        trace_id = self.conn.get_trace_id()
                        logger.info(
                            f"[{trace_id}] [EXIT_DEDUP] 本轮已流式播报告别语 '{streamed_text.strip()}'，跳过重复合成 ending_msg"
                        )
                        self._save_message_safe(
                            role="assistant",
                            content=streamed_text.strip(),
                            model_provider_id=self._resolve_llm_provider_id(),
                            input_tokens=input_tokens,
                            output_tokens=output_tokens,
                        )
                        continue
                    self._enqueue_cached_ending_or_tts(text, current_sentence_id)
                    self.dialogue.put(Message(role="assistant", content=text))
                    self._save_message_safe(
                        role="assistant",
                        content=text,
                        model_provider_id=self._resolve_llm_provider_id(),
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                    )
                    continue

                if streamed_text and text in streamed_text:
                    logger.debug(
                        f"Skipping duplicate TTS for tool {tool_call_data['name']}, already streamed"
                    )
                else:
                    self.tts.tts_one_sentence(
                        self.conn, ContentType.TEXT, content_detail=text
                    )
                self.dialogue.put(Message(role="assistant", content=text))

                self._save_message_safe(
                    role="assistant",
                    content=text,
                    model_provider_id=self._resolve_llm_provider_id(),
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
            elif result.action == Action.REQLLM:
                need_llm_tools.append((result, tool_call_data))
            elif result.action == Action.RECORD:
                record_tools.append((result, tool_call_data))

        if record_tools:
            all_tool_calls = [
                {
                    "id": tool_call_data["id"],
                    "function": {
                        "arguments": (
                            "{}"
                            if tool_call_data["arguments"] == ""
                            else tool_call_data["arguments"]
                        ),
                        "name": tool_call_data["name"],
                    },
                    "type": "function",
                    "index": idx,
                }
                for idx, (_, tool_call_data) in enumerate(record_tools)
            ]
            self.dialogue.put(Message(role="assistant", tool_calls=all_tool_calls))

            for result, tool_call_data in record_tools:
                text = result.result or ""
                self.dialogue.put(
                    Message(
                        role="tool",
                        tool_call_id=(
                            str(uuid.uuid4())
                            if tool_call_data["id"] is None
                            else tool_call_data["id"]
                        ),
                        content=text,
                    )
                )
                if text:
                    self._save_message_safe(role="tool", content=text)

            response_parts = []
            for result, _ in record_tools:
                resp = result.response or result.result
                if resp:
                    response_parts.append(resp)
            if response_parts:
                self.dialogue.put(
                    Message(role="assistant", content="，".join(response_parts))
                )

        if need_llm_tools:
            all_tool_calls = [
                {
                    "id": tool_call_data["id"],
                    "function": {
                        "arguments": (
                            "{}"
                            if tool_call_data["arguments"] == ""
                            else tool_call_data["arguments"]
                        ),
                        "name": tool_call_data["name"],
                    },
                    "type": "function",
                    "index": idx,
                }
                for idx, (_, tool_call_data) in enumerate(need_llm_tools)
            ]
            self.dialogue.put(Message(role="assistant", tool_calls=all_tool_calls))

            for result, tool_call_data in need_llm_tools:
                text = result.result
                if text is not None and len(text) > 0:
                    self.dialogue.put(
                        Message(
                            role="tool",
                            tool_call_id=(
                                str(uuid.uuid4())
                                if tool_call_data["id"] is None
                                else tool_call_data["id"]
                            ),
                            content=text,
                        )
                    )
                    self._save_message_safe(role="tool", content=text)

            self.chat(None, depth=depth + 1)

    @staticmethod
    def extract_direct_answer_response(arguments_str: str) -> str:
        """从 direct_answer 工具参数中解析提取 response 字符串"""
        if not arguments_str:
            return ""
        try:
            data = json.loads(arguments_str)
            if isinstance(data, dict) and "response" in data:
                return data["response"]
        except (json.JSONDecodeError, TypeError):
            pass
        marker = '"response": "'
        idx = arguments_str.find(marker)
        if idx < 0:
            marker = '"response":"'
            idx = arguments_str.find(marker)
        if idx < 0:
            return ""
        start = idx + len(marker)
        raw = arguments_str[start:]
        if raw.endswith('"}'):
            raw = raw[:-2]
        elif raw.endswith('"'):
            raw = raw[:-1]
        raw = raw.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
        return raw

    @staticmethod
    def clean_response_garbage(text: str) -> str:
        """清洗 direct_answer 参数抽取时遗留的 JSON 残留字符"""
        if not text:
            return text
        _garbage_chars = frozenset('")\'}）')
        lines = text.split("\n")
        cleaned = []
        for line in lines:
            stripped = line.strip()
            if (
                stripped
                and len(stripped) <= 8
                and all(c in _garbage_chars for c in stripped)
            ):
                continue
            cleaned.append(line)
        result = "\n".join(cleaned)
        # 仅剥除行尾孤立的 JSON 引号或大括号闭合残留 ("} 或 ")，不包含方括号以免误伤
        result = re.sub(r'["\'}]+$', "", result.rstrip()).rstrip()
        return result

    @staticmethod
    def merge_tool_calls(tool_calls_list: list, tools_call: list):
        """流式合并 ChoiceDeltaToolCall 数据块"""
        for tool_call in tools_call:
            tool_index = getattr(tool_call, "index", None)
            if tool_index is None:
                if tool_call.function.name:
                    tool_index = len(tool_calls_list)
                else:
                    tool_index = len(tool_calls_list) - 1 if tool_calls_list else 0

            if tool_index >= len(tool_calls_list):
                tool_calls_list.append({"id": "", "name": "", "arguments": ""})

            if tool_call.id:
                tool_calls_list[tool_index]["id"] = tool_call.id
            if tool_call.function.name:
                tool_calls_list[tool_index]["name"] = tool_call.function.name
            if tool_call.function.arguments:
                tool_calls_list[tool_index]["arguments"] += (
                    tool_call.function.arguments
                )
