"""
Pipeline 管道架构模块：支持本地组合 (Local: VAD+ASR+LLM+TTS) 与原生端到端 (S2S: Speech-to-Speech)
"""
from features.device.voice.pipelines.base import BasePipeline
from features.device.voice.pipelines.factory import PipelineFactory
from features.device.voice.pipelines.local_pipeline import LocalPipeline
from features.device.voice.pipelines.s2s_pipeline import S2SPipeline

__all__ = ["BasePipeline", "PipelineFactory", "LocalPipeline", "S2SPipeline"]
