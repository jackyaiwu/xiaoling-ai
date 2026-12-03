import pytest
from config.settings import load_config
from core.ai.providers.llm.openai_compat import OpenAICompatibleLLM
from core.ai.providers.tts.azure import AzureTTSProvider
from core.ai.tools.functions import auto_import_functions
from core.ai.tools.register import all_function_registry


@pytest.mark.asyncio
async def test_openai_llm_provider_initialization():
    cfg = load_config()
    llm = OpenAICompatibleLLM(cfg["llm"])
    assert llm.model_name == cfg["llm"]["model_name"]
    assert llm.client is not None
    assert llm.async_client is not None
    assert llm.max_retries == 2
    await llm.close()


@pytest.mark.asyncio
async def test_openai_llm_provider_close():
    cfg = load_config()
    llm = OpenAICompatibleLLM(cfg["llm"])
    await llm.close()


def test_openai_llm_provider_streaming_mock(monkeypatch):
    from unittest.mock import MagicMock

    cfg = load_config()
    llm = OpenAICompatibleLLM(cfg["llm"])

    # 模拟 Chunk 对象
    chunk1 = MagicMock()
    chunk1.choices = [MagicMock(delta=MagicMock(content="你好"))]
    chunk1.usage = None

    chunk2 = MagicMock()
    chunk2.choices = [MagicMock(delta=MagicMock(content="，世界！"))]
    chunk2.usage = None

    usage_chunk = MagicMock()
    usage_chunk.choices = []
    usage_chunk.usage = MagicMock(prompt_tokens=10, completion_tokens=5, total_tokens=15)

    mock_stream = MagicMock()
    mock_stream.__iter__.return_value = [chunk1, chunk2, usage_chunk]
    mock_stream.__enter__.return_value = mock_stream
    mock_stream.__exit__.return_value = None

    monkeypatch.setattr(llm.client.chat.completions, "create", MagicMock(return_value=mock_stream))

    result = list(llm.response("test-session", [{"role": "user", "content": "hello"}]))
    assert "".join(result) == "你好，世界！"


def test_azure_tts_ssml_generation():
    cfg = load_config()
    tts = AzureTTSProvider(cfg["tts"], delete_audio_file=True)
    ssml = tts._build_ssml("你好，欢迎使用小智！")
    assert "<speak" in ssml
    assert tts.voice in ssml
    assert "你好，欢迎使用小智！" in ssml


def test_functions_auto_import_without_hass():
    auto_import_functions()
    assert "handle_exit_intent" in all_function_registry
    assert "change_role" not in all_function_registry
    assert "get_weather" not in all_function_registry
    assert "get_lunar" not in all_function_registry
    assert "play_music" not in all_function_registry
    assert "get_news_from_chinanews" not in all_function_registry
    assert "hass_get_state" not in all_function_registry


def test_tts_provider_dynamic_switch_and_melo():
    import os
    from core.utils.modules_initialize import initialize_tts
    from core.ai.providers.tts.melo import MeloTTSProvider

    cfg = load_config()

    # 1. 云端 Azure TTS 分发
    azure_cfg = cfg.copy()
    azure_cfg["tts"] = {
        "model_type": "tts",
        "is_local": False,
        "brand_name": "Azure",
        "model_name": "zh-CN-XiaoxiaoNeural",
        "api_url": "https://eastasia.tts.speech.microsoft.com/cognitiveservices/v1",
        "api_key": "mock-key",
    }
    azure_tts = initialize_tts(azure_cfg)
    assert isinstance(azure_tts, AzureTTSProvider)

    # 2. 本地 MeloTTS 分发
    pytest.importorskip("melo")
    from config.settings import get_project_dir
    model_path = os.path.join(get_project_dir(), "models/MeloTTS-Chinese")
    if not os.path.exists(model_path):
        pytest.skip("Local MeloTTS-Chinese model weights not found on this machine")

    melo_cfg = cfg.copy()
    melo_cfg["tts"] = {
        "name": "MeloTTS-Chinese",
        "model_type": "tts",
        "is_local": True,
        "model_dir": "models/MeloTTS-Chinese",
    }
    melo_tts = initialize_tts(melo_cfg)
    assert isinstance(melo_tts, MeloTTSProvider)
    assert melo_tts.model is not None
    assert melo_tts.speaker_id == 1
