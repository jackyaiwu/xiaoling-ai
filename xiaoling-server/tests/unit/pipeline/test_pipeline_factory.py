"""
测试 Pipeline 工厂与模式选择 (Pipeline Factory & Agent Pipeline Type Tests)
验证根据智能体的 pipeline_type ('local' vs 's2s')，工厂能正确实例化对应管道，且无隐式 config 兜底。
"""
import pytest
from unittest.mock import MagicMock

from features.device.voice.pipelines.base import BasePipeline
from features.device.voice.pipelines.factory import PipelineFactory
from features.device.voice.pipelines.local_pipeline import LocalPipeline
from features.device.voice.pipelines.s2s_pipeline import S2SPipeline


def test_pipeline_factory_creates_local_pipeline():
    """验证当模式指定为 local 时，工厂返回 LocalPipeline 实例，且 mode 为 'local'"""
    mock_conn = MagicMock()
    mock_conn.config = {}
    mock_conn.session.agent.pipeline_type = "local"
    
    pipeline = PipelineFactory.create(mock_conn)
    assert isinstance(pipeline, BasePipeline)
    assert isinstance(pipeline, LocalPipeline)
    assert pipeline.mode == "local"

    # 验证显式传参 mode="local"
    p2 = PipelineFactory.create(mock_conn, mode="local")
    assert p2.mode == "local"

    # 验证不支持的旧名称直接抛出 ValueError
    with pytest.raises(ValueError, match="Unsupported pipeline mode"):
        PipelineFactory.create(mock_conn, mode="cascade")


def test_pipeline_factory_creates_s2s_pipeline():
    """验证当模式指定为 s2s 且提供有效提供商配置时，工厂返回 S2SPipeline 实例"""
    mock_conn = MagicMock()
    mock_conn.config = {
        "s2s": {
            "provider": "openai",
            "openai": {
                "api_key": "sk-mock-test-key",
                "url": "wss://api.openai.com/v1/realtime",
                "voice": "alloy"
            }
        }
    }
    mock_conn.session.agent.pipeline_type = "s2s"
    
    pipeline = PipelineFactory.create(mock_conn)
    assert isinstance(pipeline, BasePipeline)
    assert isinstance(pipeline, S2SPipeline)
    assert pipeline.mode == "s2s"


def test_pipeline_factory_missing_mode_raises_error():
    """验证当未提供任何 pipeline mode 时，拒绝静默兜底并抛出明确异常"""
    mock_conn = MagicMock()
    mock_conn.config = {}
    mock_conn.session.agent.pipeline_type = None
    
    with pytest.raises(ValueError, match="Pipeline mode is not specified"):
        PipelineFactory.create(mock_conn)


def test_pipeline_factory_invalid_mode_raises_error():
    """验证传入非法 mode 时抛出 ValueError"""
    mock_conn = MagicMock()
    mock_conn.config = {}
    mock_conn.pipeline_type = "unsupported_mode"
    
    with pytest.raises(ValueError, match="Unsupported pipeline mode"):
        PipelineFactory.create(mock_conn)


def test_pipeline_factory_s2s_missing_config_raises_error():
    """验证配置为 s2s 但缺失 s2s 提供商配置时抛出清晰的配置异常"""
    mock_conn = MagicMock()
    mock_conn.config = {}
    mock_conn.session.agent.pipeline_type = "s2s"
    
    with pytest.raises(ValueError, match="Missing 's2s' configuration"):
        PipelineFactory.create(mock_conn)
