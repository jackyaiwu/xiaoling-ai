import queue
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from features.admin.service import AdminService
from features.device.voice.handlers import receiveAudioHandle
from features.device.voice.handlers import textHandle
from features.device.voice.pipelines.local_pipeline import LocalPipeline
from features.user.strategies.microsoft import MicrosoftAuthStrategy


@pytest.mark.asyncio
async def test_check_bind_device_calls_audio_to_data_without_conn_kwarg():
    conn = MagicMock()
    conn.session.device.bind_code = "123456"
    conn.tts = MagicMock()
    conn.tts.tts_audio_queue = queue.Queue()

    calls = []

    async def fake_audio_to_data(audio_file_path: str, is_opus: bool = True, use_cache: bool = True):
        calls.append(audio_file_path)
        return [b"opus"]

    with (
        patch.object(receiveAudioHandle, "send_stt_message", new=AsyncMock()),
        patch.object(receiveAudioHandle, "audio_to_data", side_effect=fake_audio_to_data),
    ):
        await receiveAudioHandle.check_bind_device(conn)

    assert calls == [
        "bind_code.wav",
        "bind_code/1.wav",
        "bind_code/2.wav",
        "bind_code/3.wav",
        "bind_code/4.wav",
        "bind_code/5.wav",
        "bind_code/6.wav",
    ]


@pytest.mark.asyncio
async def test_local_pipeline_on_control_message_accepts_dict_without_reparse():
    conn = MagicMock()
    conn.trace_id = "tr-test"
    pipeline = LocalPipeline(conn=conn, config={})
    mock_abort = AsyncMock()

    with patch.dict(textHandle.MESSAGE_HANDLERS, {"abort": mock_abort}):
        await pipeline.on_control_message(conn, {"type": "abort", "reason": "user"})

    mock_abort.assert_awaited_once_with(conn, {"type": "abort", "reason": "user"})


@pytest.mark.asyncio
async def test_admin_create_user_forwards_disabled_status():
    user_repo = MagicMock()
    user_repo.get_user_by_email = AsyncMock(return_value=None)
    user_repo.create_user = AsyncMock(
        return_value={
            "id": "00000000-0000-0000-0000-000000000099",
            "email": "disabled_user@example.com",
            "status": "disabled",
            "created_by": None,
            "updated_by": None,
        }
    )
    enforcer = MagicMock()
    enforcer.add_role_for_user = AsyncMock()
    enforcer.save_policy = AsyncMock()

    svc = AdminService(repo=MagicMock(), user_repo=user_repo, enforcer=enforcer)
    result = await svc.create_user(
        email="disabled_user@example.com",
        password="password123",
        roles=["user"],
        status="disabled",
    )

    assert user_repo.create_user.await_args.kwargs["status"] == "disabled"
    assert result["status"] == "disabled"


@pytest.mark.asyncio
async def test_microsoft_strategy_requires_dynamic_or_env_credentials(monkeypatch):
    monkeypatch.delenv("AZURE_TENANT_ID", raising=False)
    monkeypatch.delenv("AZURE_CLIENT_ID", raising=False)
    monkeypatch.delenv("AZURE_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("VOICEAI_AZURE_CLIENT_SECRET", raising=False)

    empty_repo = MagicMock()
    empty_repo.get_setting = AsyncMock(return_value=None)
    strategy_missing = MicrosoftAuthStrategy(settings_repo=empty_repo)
    with pytest.raises(HTTPException) as exc_info:
        await strategy_missing._get_config()
    assert exc_info.value.status_code == 503

    tenant_uuid = "11111111-2222-3333-4444-555555555555"
    configured_repo = MagicMock()
    configured_repo.get_setting = AsyncMock(
        side_effect=lambda k: {
            "azure.tenant_id": tenant_uuid,
            "azure.client_id": "c-456",
            "azure.client_secret": "s-789",
        }.get(k)
    )
    strategy_ok = MicrosoftAuthStrategy(settings_repo=configured_repo)
    cfg = await strategy_ok._get_config()
    assert cfg["tenant_id"] == tenant_uuid
    assert cfg["client_id"] == "c-456"
    assert cfg["client_secret"] == "s-789"
