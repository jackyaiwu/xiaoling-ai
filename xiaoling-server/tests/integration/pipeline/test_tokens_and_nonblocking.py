import asyncio
import uuid
from unittest.mock import MagicMock

import pytest
from openai.types.completion_usage import CompletionUsage

from config.settings import load_typed_config
from core.ai.agents.repository import AgentRepository
from core.ai.chat.repository import ChatRepository
from core.ai.providers.llm.openai_compat import OpenAICompatibleLLM as LLMProvider
from core.db.pool import close_db_pool, create_db_pool
from features.device.voice.orchestrator import ChatOrchestrator


@pytest.fixture
async def db_pool():
    cfg = load_typed_config()
    pool = await create_db_pool(cfg.database)
    yield pool
    await close_db_pool(pool)


@pytest.mark.asyncio
async def test_ai_chat_messages_schema_clean_columns(db_pool):
    """验证 ai_chat_messages 表采用精简通用结构 (model_provider_id, input_tokens, output_tokens, 无 extra_payload)"""
    async with db_pool.acquire() as conn:
        columns = await conn.fetch(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = current_schema() AND table_name = 'ai_chat_messages'
            """
        )
        col_names = [r["column_name"] for r in columns]
        assert "audio_url" not in col_names
        assert "audio_duration_ms" not in col_names
        assert "device_id" not in col_names
        assert "trace_id" not in col_names
        assert "total_tokens" not in col_names
        assert "model_name" not in col_names
        assert "extra_payload" not in col_names
        assert "model_provider_id" in col_names
        assert "input_tokens" in col_names
        assert "output_tokens" in col_names


@pytest.mark.asyncio
async def test_openai_llm_usage_tracking_and_orchestrator_token_persistence(db_pool):
    """验证 LLMProvider 记录并解析 Token 消耗，且 ChatOrchestrator 通过注入的 chat_repo 真实落库"""
    session_id = str(uuid.uuid4())
    test_device = f"TEST:{uuid.uuid4().hex[:8].upper()}"

    agent_repo = AgentRepository(db_pool)
    chat_repo = ChatRepository(db_pool)

    agent = await agent_repo.get_agent_with_providers(agent_code="default-local")
    agent_id = agent["id"]
    llm_provider_id = agent["models_by_type"]["llm"]["provider_id"]

    try:
        async with db_pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO dev_devices (device_id, is_bound, is_active) VALUES ($1, TRUE, TRUE) ON CONFLICT (device_id) DO NOTHING",
                test_device,
            )
        await chat_repo.create_session(
            session_id=session_id,
            device_id=test_device,
            agent_id=agent_id,
        )

        llm = LLMProvider(
            {"model_name": "test-gpt-model", "api_key": "sk-test", "provider_id": llm_provider_id}
        )
        mock_usage = CompletionUsage(prompt_tokens=42, completion_tokens=88, total_tokens=130)
        llm.set_session_usage(session_id, mock_usage)

        cached_usage = llm._session_usages.get(session_id)
        assert cached_usage is not None
        assert cached_usage["input_tokens"] == 42
        assert cached_usage["output_tokens"] == 88
        assert cached_usage["total_tokens"] == 130

        dummy_conn = MagicMock()
        dummy_conn.session_id = session_id
        dummy_conn.device_id = test_device
        dummy_conn.get_trace_id = MagicMock(return_value="tr_test_tokens_123")
        dummy_conn.loop = asyncio.get_running_loop()
        dummy_conn.config = {}
        dummy_conn.dialogue = MagicMock()
        dummy_conn.tts = MagicMock()
        dummy_conn.llm = llm
        dummy_conn.chat_repo = chat_repo

        orchestrator = ChatOrchestrator(dummy_conn)

        orchestrator._save_message_safe(
            role="user",
            content="你好，请介绍一下你自己",
        )

        usage = llm.get_and_clear_session_usage(session_id)
        assert usage["input_tokens"] == 42
        assert usage["output_tokens"] == 88

        orchestrator._save_message_safe(
            role="assistant",
            content="我是语音助手，很高兴为你服务！",
            model_provider_id=llm_provider_id,
            input_tokens=usage["input_tokens"],
            output_tokens=usage["output_tokens"],
        )

        rows = []
        for _ in range(20):
            async with db_pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT * FROM ai_chat_messages WHERE session_id = $1 ORDER BY id ASC",
                    uuid.UUID(session_id),
                )
            if len(rows) == 2:
                break
            await asyncio.sleep(0.05)

        assert len(rows) == 2

        user_msg = rows[0]
        assert user_msg["role"] == "user"
        assert user_msg["input_tokens"] == 0
        assert user_msg["output_tokens"] == 0

        assistant_msg = rows[1]
        assert assistant_msg["role"] == "assistant"
        assert assistant_msg["input_tokens"] == 42
        assert assistant_msg["output_tokens"] == 88
        assert str(assistant_msg["model_provider_id"]) == str(llm_provider_id)
    finally:
        async with db_pool.acquire() as conn:
            await conn.execute("DELETE FROM ai_chat_sessions WHERE session_id = $1", uuid.UUID(session_id))
            await conn.execute("DELETE FROM dev_devices WHERE device_id = $1", test_device)


def test_openai_llm_stream_composite_chunk_usage_not_short_circuited(monkeypatch):
    """验证第三方模型最后一个 Chunk 同时携带 choices 与 usage 时，usage 正常捕获"""
    llm = LLMProvider({"model_name": "third-party-llm", "api_key": "sk-mock"})
    test_session_id = "test-session-composite-chunk"

    choice1 = MagicMock()
    choice1.delta = MagicMock(content="你好，世界！")
    chunk1 = MagicMock()
    chunk1.choices = [choice1]
    chunk1.usage = None

    choice2 = MagicMock()
    choice2.delta = MagicMock(content="")
    chunk2 = MagicMock()
    chunk2.choices = [choice2]
    chunk2.usage = CompletionUsage(prompt_tokens=55, completion_tokens=99, total_tokens=154)

    mock_stream = [chunk1, chunk2]
    mock_create = MagicMock(return_value=mock_stream)
    monkeypatch.setattr(llm.client.chat.completions, "create", mock_create)

    generator = llm.response(test_session_id, [{"role": "user", "content": "hi"}])
    texts = list(generator)
    assert "".join(texts) == "你好，世界！"

    usage = llm.get_and_clear_session_usage(test_session_id)
    assert usage["input_tokens"] == 55
    assert usage["output_tokens"] == 99
    assert usage["total_tokens"] == 154


def test_openai_llm_tools_stream_composite_chunk_usage_not_short_circuited(monkeypatch):
    """验证 response_with_functions 复合 Chunk usage 捕获独立性"""
    llm = LLMProvider({"model_name": "third-party-llm", "api_key": "sk-mock"})
    test_session_id = "test-session-composite-tools"

    choice1 = MagicMock()
    choice1.delta = MagicMock(content="正在查询...", tool_calls=None)
    chunk1 = MagicMock()
    chunk1.choices = [choice1]
    chunk1.usage = None

    choice2 = MagicMock()
    choice2.delta = MagicMock(content=None, tool_calls=[MagicMock(id="call_1")])
    chunk2 = MagicMock()
    chunk2.choices = [choice2]
    chunk2.usage = CompletionUsage(prompt_tokens=120, completion_tokens=30, total_tokens=150)

    mock_stream = [chunk1, chunk2]
    mock_create = MagicMock(return_value=mock_stream)
    monkeypatch.setattr(llm.client.chat.completions, "create", mock_create)

    generator = llm.response_with_functions(
        test_session_id, [{"role": "user", "content": "查天气"}], functions=[{"name": "weather"}]
    )
    items = list(generator)
    assert len(items) == 2
    assert items[0][0] == "正在查询..."
    assert items[1][1] is not None

    usage = llm.get_and_clear_session_usage(test_session_id)
    assert usage["input_tokens"] == 120
    assert usage["output_tokens"] == 30
    assert usage["total_tokens"] == 150
